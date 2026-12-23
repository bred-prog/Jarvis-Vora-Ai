"""Read-only Google Search Console and GA4 reporting helpers.

Credentials and property mappings come strictly from env vars.
Google auth libraries are imported lazily so offline imports work.
"""
import json
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

GSC_METRICS = ("clicks", "impressions", "ctr", "position")
GA4_METRICS = (
    "sessions", "totalUsers", "engagedSessions", "screenPageViews",
)


def _empty(metrics, status="not_configured", error=None):
    return {
        "status": status,
        "start_date": None,
        "end_date": None,
        **{name: None for name in metrics},
        "error": error,
    }


def parse_json_env(name):
    """Parse a JSON object environment variable."""
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} contains invalid JSON.") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{name} must contain a JSON object.")
    return value


def parse_mapping_env(name):
    """Parse a domain-to-property JSON mapping."""
    mapping = parse_json_env(name)
    if mapping is None:
        return {}
    if not all(
        isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip()
        for k, v in mapping.items()
    ):
        raise ValueError(f"{name} must map non-empty strings to non-empty strings.")
    return {k.strip().lower(): v.strip() for k, v in mapping.items()}


def _credentials(info, scopes):
    try:
        from google.oauth2 import service_account
        from google.oauth2.credentials import Credentials
    except ImportError as exc:
        raise RuntimeError(
            "Google reporting dependency missing; install google-auth."
        ) from exc
    cred_type = info.get("type")
    if cred_type == "service_account":
        return service_account.Credentials.from_service_account_info(
            info, scopes=scopes
        )
    if cred_type == "authorized_user":
        return Credentials.from_authorized_user_info(info, scopes=scopes)
    raise ValueError("Credential JSON must be service_account or authorized_user.")


def _authorized_session(credentials):
    try:
        from google.auth.transport.requests import AuthorizedSession
    except ImportError as exc:
        raise RuntimeError(
            "Google reporting transport missing; install google-auth."
        ) from exc
    return AuthorizedSession(credentials)


def _date_range(lag_days):
    day = datetime.now(timezone.utc).date() - timedelta(days=lag_days)
    iso = day.isoformat()
    return iso, iso


def gsc_search_analytics(site, *, dimensions=None, row_limit=1000, lag_days=3):
    """Read Search Console Search Analytics totals (defaults to 3-day lag)."""
    result = _empty(GSC_METRICS)
    try:
        mapping = parse_mapping_env("GSC_SITE_MAP")
        info = parse_json_env("GSC_CREDENTIALS_JSON")
        if not info or not mapping:
            result["error"] = "GSC credentials or site mapping are not configured."
            return result
        prop_url = mapping.get(site.strip().lower())
        if not prop_url:
            result["error"] = f"No GSC property mapping exists for {site}."
            return result
        creds = _credentials(info, ["https://www.googleapis.com/auth/webmasters.readonly"])
        start_date, end_date = _date_range(lag_days)
        payload = {
            "startDate": start_date,
            "endDate": end_date,
            "rowLimit": max(1, min(int(row_limit), 25000)),
        }
        if dimensions:
            payload["dimensions"] = list(dimensions)
        url = (
            "https://searchconsole.googleapis.com/webmasters/v3/sites/"
            + quote(prop_url, safe="")
            + "/searchAnalytics/query"
        )
        with _authorized_session(creds) as session:
            resp = session.post(url, json=payload, timeout=20)
            resp.raise_for_status()
            rows = resp.json().get("rows", [])
        if not rows:
            totals = {"clicks": 0, "impressions": 0, "ctr": 0.0, "position": 0.0}
        else:
            impr = sum(float(r.get("impressions", 0)) for r in rows)
            clicks = sum(float(r.get("clicks", 0)) for r in rows)
            totals = {
                "clicks": int(round(clicks)),
                "impressions": int(round(impr)),
                "ctr": clicks / impr if impr else 0.0,
                "position": (
                    sum(float(r.get("position", 0)) * float(r.get("impressions", 0)) for r in rows)
                    / impr if impr else 0.0
                ),
            }
        return {"status": "connected", "start_date": start_date, "end_date": end_date, **totals, "error": None}
    except Exception as exc:
        return _empty(GSC_METRICS, "error", str(exc))


def ga4_run_report(site, *, lag_days=1):
    """Read GA4 Data API metrics for one mapped property."""
    result = _empty(GA4_METRICS)
    try:
        mapping = parse_mapping_env("GA4_PROPERTY_MAP")
        info = parse_json_env("GA4_CREDENTIALS_JSON")
        if not info or not mapping:
            result["error"] = "GA4 credentials or property mapping are not configured."
            return result
        prop_id = mapping.get(site.strip().lower())
        if not prop_id:
            result["error"] = f"No GA4 property mapping exists for {site}."
            return result
        if not prop_id.isdigit():
            raise ValueError("GA4 property IDs must contain digits only.")
        creds = _credentials(info, ["https://www.googleapis.com/auth/analytics.readonly"])
        start_date, end_date = _date_range(lag_days)
        url = (
            "https://analyticsdata.googleapis.com/v1beta/properties/"
            + prop_id + ":runReport"
        )
        payload = {
            "dateRanges": [{"startDate": start_date, "endDate": end_date}],
            "metrics": [{"name": name} for name in GA4_METRICS],
        }
        with _authorized_session(creds) as session:
            resp = session.post(url, json=payload, timeout=20)
            resp.raise_for_status()
            data = resp.json()
        rows = data.get("rows", [])
        if not rows:
            values = {name: 0 for name in GA4_METRICS}
        else:
            headers = [h.get("name") for h in data.get("metricHeaders", [])]
            raw = rows[0].get("metricValues", [])
            parsed = {
                name: int(float(raw[i]["value"])) if i < len(raw) else None
                for i, name in enumerate(headers)
                if name in GA4_METRICS
            }
            values = {name: parsed.get(name) for name in GA4_METRICS}
        return {"status": "connected", "start_date": start_date, "end_date": end_date, **values, "error": None}
    except Exception as exc:
        return _empty(GA4_METRICS, "error", str(exc))
