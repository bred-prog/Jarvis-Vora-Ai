"""Read-only daily reporting digest for Jarvis."""
import os
import subprocess
from datetime import datetime, timezone

from jarvis.google_reporting import ga4_run_report, gsc_search_analytics

SITES = ("simplyvora.com", "www.dailydrivehq.com")


def _commit():
    configured = os.getenv("JARVIS_COMMIT_SHA", "").strip()
    if configured:
        return configured
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
        ).strip()
    except Exception:
        return None


def _sales():
    return {
        "status": "not_configured",
        "orders": None,
        "revenue": None,
        "currency": None,
        "error": "No verified checkout feed is configured.",
    }


def _combined_status(states):
    if states and all(s == "connected" for s in states):
        return "connected"
    if not states or all(s == "not_configured" for s in states):
        return "not_configured"
    if "error" in states:
        return "error"
    return "partial"


def _gaps(results):
    gaps = []
    for site, sources in results.items():
        for source in ("search_console", "analytics"):
            value = sources[source]
            if value["status"] != "connected":
                gaps.append({
                    "site": site,
                    "source": source,
                    "status": value["status"],
                    "error": value.get("error"),
                })
        gaps.append({
            "site": site,
            "source": "sales",
            "status": "not_configured",
            "error": "No verified checkout feed is configured.",
        })
    return gaps


def build_daily_digest(
    *,
    sites=SITES,
    gsc_reader=gsc_search_analytics,
    ga4_reader=ga4_run_report,
):
    """Build a read-only digest; never mutates external resources."""
    results = {
        site: {
            "search_console": gsc_reader(site),
            "analytics": ga4_reader(site),
            "sales": _sales(),
        }
        for site in sites
    }
    gsc_states = [v["search_console"]["status"] for v in results.values()]
    ga4_states = [v["analytics"]["status"] for v in results.values()]
    return {
        "digest_date_utc": datetime.now(timezone.utc).date().isoformat(),
        "generated_by_commit": _commit(),
        "read_only": True,
        "sources_status": {
            "search_console": _combined_status(gsc_states),
            "ga4": _combined_status(ga4_states),
            "sales": "not_configured",
        },
        "sites": results,
        "research_findings": [],
        "proposed_actions": [],
        "gaps": _gaps(results),
    }
