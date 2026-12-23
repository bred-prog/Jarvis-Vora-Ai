"""Server-side helpers wiring read-only GSC/GA4 status and grounding into Flask routes."""
import os
import re

from jarvis.daily_digest import SITES, load_previous_snapshot
from jarvis.google_reporting import (
    ga4_run_report,
    gsc_search_analytics,
    parse_json_env,
    parse_mapping_env,
)
from jarvis.grounding import (
    GROUNDING_SYSTEM_RULE,
    build_evidence_ledger,
    grounding_warning,
    validate_grounded_output,
)

_GROUNDED_RE = re.compile(
    r"\b(?:audit|seo|traffic|sessions?|users?|visitors?|page\s*views?|views?|"
    r"gsc|ga4|search\s+console|google\s+analytics|analytics|clicks?|impressions?|"
    r"ctr|rankings?|sitemap|crawl|broken\s+(?:links?|urls?|pages?)|canonical|"
    r"index(?:ed|ing)?|404|revenue|sales?|orders?|conversions?|conv\.?|profit|"
    r"finance|financial|earnings?|monetiz\w*|pricing|margin|burn\s+rate|roi)\b",
    re.IGNORECASE,
)


def is_grounded_request(message, route=""):
    if route in {"url_diagnosis", "web_research"}:
        return True
    return bool(_GROUNDED_RE.search(message or ""))


def _select_sites(message):
    text = (message or "").lower()
    picked = []
    if "simplyvora" in text:
        picked.append("simplyvora.com")
    if "dailydrivehq" in text:
        picked.append("www.dailydrivehq.com")
    return tuple(picked) if picked else SITES


def _env_config_status(cred_var, map_var, site):
    try:
        creds = parse_json_env(cred_var)
        mapping = parse_mapping_env(map_var)
    except Exception:
        return "error"
    if not creds or not mapping:
        return "not_configured"
    return "configured" if site.strip().lower() in mapping else "not_configured"


def reporting_status(data_dir=None):
    """Lightweight, secret-free status for /status (no live Google API requests)."""
    target_dir = data_dir or os.getenv("JARVIS_DATA_DIR", "/data/digests")
    snapshot = load_previous_snapshot(target_dir)
    snap_date = snapshot.get("digest_date_utc") if isinstance(snapshot, dict) else None
    snap_sites = snapshot.get("sites", {}) if isinstance(snapshot, dict) else {}
    sites_out = {}
    for site in SITES:
        snap_site = snap_sites.get(site, {}) if isinstance(snap_sites, dict) else {}
        gsc_snap = snap_site.get("search_console", {}).get("status", "no_snapshot")
        ga4_snap = snap_site.get("analytics", {}).get("status", "no_snapshot")
        sites_out[site] = {
            "search_console": {
                "config_status": _env_config_status("GSC_CREDENTIALS_JSON", "GSC_SITE_MAP", site),
                "last_digest_status": gsc_snap,
            },
            "ga4": {
                "config_status": _env_config_status("GA4_CREDENTIALS_JSON", "GA4_PROPERTY_MAP", site),
                "last_digest_status": ga4_snap,
            },
            "sales": {
                "config_status": "not_configured",
                "last_digest_status": "not_configured",
            },
        }
    return {
        "read_only": True,
        "grounding_enabled": True,
        "last_digest_date_utc": snap_date,
        "sites": sites_out,
    }


def _format_gsc_excerpt(site, res):
    parts = [f"{site} Search Console ({res.get('start_date')} to {res.get('end_date')}):"]
    if res.get("clicks") is not None:
        parts.append(f"{res['clicks']} clicks")
    if res.get("impressions") is not None:
        parts.append(f"{res['impressions']} impressions")
    if res.get("ctr") is not None:
        parts.append(f"{float(res['ctr']) * 100:.2f}% CTR")
    if res.get("position") is not None:
        parts.append(f"position {float(res['position']):.1f}")
    return ", ".join(parts)


def _format_ga4_excerpt(site, res):
    parts = [f"{site} GA4 ({res.get('start_date')} to {res.get('end_date')}):"]
    if res.get("sessions") is not None:
        parts.append(f"{res['sessions']} sessions")
    if res.get("totalUsers") is not None:
        parts.append(f"{res['totalUsers']} users")
    if res.get("engagedSessions") is not None:
        parts.append(f"{res['engagedSessions']} engaged sessions")
    if res.get("screenPageViews") is not None:
        pv = res["screenPageViews"]
        parts.append(f"{pv} pageviews, {pv} views")
    return ", ".join(parts)


def prepare_grounding_context(
    message, *, route="", is_owner=False, gsc_reader=None, ga4_reader=None
):
    """Collect read-only evidence and build the grounding prompt block for one chat turn."""
    gsc_fn = gsc_reader or gsc_search_analytics
    ga4_fn = ga4_reader or ga4_run_report
    target_sites = _select_sites(message)
    records = []
    gsc_connected = False
    ga4_connected = False
    if is_owner:
        for site in target_sites:
            try:
                gsc = gsc_fn(site)
            except Exception as exc:
                gsc = {"status": "error", "error": str(exc)}
            if gsc.get("status") == "connected":
                gsc_connected = True
                records.append({
                    "url": f"gsc://{site}",
                    "status": 200,
                    "excerpts": [_format_gsc_excerpt(site, gsc)],
                })
            else:
                records.append({
                    "url": f"gsc://{site}",
                    "status": None,
                    "error": f"{gsc.get('status')}: {gsc.get('error') or 'unavailable'}",
                })
            try:
                ga4 = ga4_fn(site)
            except Exception as exc:
                ga4 = {"status": "error", "error": str(exc)}
            if ga4.get("status") == "connected":
                ga4_connected = True
                records.append({
                    "url": f"ga4://{site}",
                    "status": 200,
                    "excerpts": [_format_ga4_excerpt(site, ga4)],
                })
            else:
                records.append({
                    "url": f"ga4://{site}",
                    "status": None,
                    "error": f"{ga4.get('status')}: {ga4.get('error') or 'unavailable'}",
                })
    else:
        records.append({
            "url": "owner-analytics://restricted",
            "status": None,
            "error": "Private analytics require owner access.",
        })
    unconfigured = ["sales"]
    if not gsc_connected:
        unconfigured.append("search_console")
    if not ga4_connected:
        unconfigured.append("ga4")
    evidence = build_evidence_ledger(records)
    lines = [GROUNDING_SYSTEM_RULE, "", "Verified Evidence Ledger (read-only):"]
    if evidence["records"]:
        for rec in evidence["records"]:
            lines.append(f"- [{rec['id']}] {'; '.join(rec['excerpts'])}")
    else:
        lines.append("- None available for this turn.")
    lines.append("")
    lines.append("Gaps / NOT VERIFIED:")
    lines.append("- sales: NOT VERIFIED (no verified checkout feed configured)")
    for gap in evidence["gaps"]:
        lines.append(f"- [{gap['id']}] {gap['url']}: NOT VERIFIED ({gap['reason']})")
    return {
        "active": True,
        "prompt_block": "\n".join(lines),
        "evidence": evidence,
        "unconfigured_sources": sorted(unconfigured),
    }


def verify_grounded_reply(text, grounding_ctx):
    report = validate_grounded_output(
        text or "",
        grounding_ctx["evidence"],
        grounding_ctx["unconfigured_sources"],
    )
    warning = grounding_warning(report)
    return {"text": (text or "") + warning, "warning": warning, "report": report}
