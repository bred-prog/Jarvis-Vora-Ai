"""Read-only daily reporting digest with bounded snapshots, sitemap diffs, and CLI."""
import argparse
import json
import os
import re
import subprocess
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from jarvis.google_reporting import ga4_run_report, gsc_search_analytics
from jarvis.grounding import build_evidence_ledger

SITES = ("simplyvora.com", "www.dailydrivehq.com")
SITEMAP_CANDIDATES = {
    "simplyvora.com": (
        "https://simplyvora.com/sitemap_index.xml",
        "https://simplyvora.com/sitemap.xml",
    ),
    "www.dailydrivehq.com": ("https://www.dailydrivehq.com/sitemap.xml",),
}
_DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.json$")
_MAX_SITEMAP_BYTES = 5_000_000


def _commit():
    configured = os.getenv("JARVIS_COMMIT_SHA", "").strip()
    if configured:
        return configured
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL, text=True, timeout=2,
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


def _http_get_xml(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "JarvisVoraDigest/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(_MAX_SITEMAP_BYTES + 1)
            if len(body) > _MAX_SITEMAP_BYTES:
                return resp.status, None, "Sitemap exceeded 5MB cap", False
            return resp.status, body.decode("utf-8", errors="replace"), None, False
    except urllib.error.HTTPError as exc:
        return exc.code, None, f"HTTP {exc.code}", exc.code in (403, 429, 503)
    except Exception as exc:
        return None, None, str(exc), False


def fetch_sitemap_urls(site, *, max_sitemaps=10, timeout=15):
    """Fetch sitemap URLs read-only; classify blocks/errors as gaps, never broken links."""
    candidates = SITEMAP_CANDIDATES.get(site, (f"https://{site}/sitemap.xml",))
    last = {"url": candidates[0], "status": None, "urls": [], "bot_block": False, "error": "No sitemap fetched"}
    for url in candidates:
        status, body, err, bot_block = _http_get_xml(url, timeout=timeout)
        if status != 200 or not body:
            last = {"url": url, "status": status, "urls": [], "bot_block": bot_block, "error": err}
            continue
        try:
            root = ET.fromstring(body)
        except ET.ParseError as exc:
            last = {"url": url, "status": 200, "urls": [], "bot_block": True, "error": f"Invalid XML: {exc}"}
            continue
        kind = root.tag.rsplit("}", 1)[-1]
        locs = [el.text.strip() for el in root.iter() if el.tag.rsplit("}", 1)[-1] == "loc" and el.text]
        if kind == "urlset":
            return {"url": url, "status": 200, "urls": sorted(set(locs)), "bot_block": False, "error": None}
        if kind == "sitemapindex":
            found = set()
            errors = []
            for child_url in locs[:max_sitemaps]:
                cs, cb, ce, cblk = _http_get_xml(child_url, timeout=timeout)
                if cs != 200 or not cb:
                    errors.append(f"{child_url}: {ce or cs}")
                    continue
                try:
                    croot = ET.fromstring(cb)
                    found.update(el.text.strip() for el in croot.iter() if el.tag.rsplit("}", 1)[-1] == "loc" and el.text)
                except ET.ParseError as exc:
                    errors.append(f"{child_url}: invalid XML ({exc})")
            return {
                "url": url,
                "status": 200,
                "urls": sorted(found),
                "bot_block": False,
                "error": "; ".join(errors) if errors else None,
            }
    return last


def diff_sitemaps(current_urls, previous_urls):
    if previous_urls is None:
        return {"new_urls": None, "removed_urls": None, "baseline_available": False}
    prev, curr = set(previous_urls), set(current_urls)
    return {
        "new_urls": sorted(curr - prev),
        "removed_urls": sorted(prev - curr),
        "baseline_available": True,
    }


def load_previous_snapshot(data_dir, before_date=None):
    out_dir = Path(data_dir)
    if not out_dir.exists():
        return None
    matches = []
    for path in out_dir.iterdir():
        m = _DATE_FILE_RE.match(path.name) if path.is_file() else None
        if m and (before_date is None or m.group(1) < before_date):
            matches.append((m.group(1), path))
    if not matches:
        return None
    try:
        return json.loads(sorted(matches)[-1][1].read_text(encoding="utf-8"))
    except Exception:
        return None


def _gaps(results, crawl_records):
    gaps = []
    for site, sources in results.items():
        for source in ("search_console", "analytics"):
            value = sources[source]
            if value["status"] != "connected":
                gaps.append({"site": site, "source": source, "status": value["status"], "error": value.get("error")})
        gaps.append({"site": site, "source": "sales", "status": "not_configured", "error": "No verified checkout feed is configured."})
    gaps.extend(crawl_records.get("gaps", []))
    return gaps


def build_daily_digest(
    *,
    sites=SITES,
    gsc_reader=gsc_search_analytics,
    ga4_reader=ga4_run_report,
    sitemap_fetcher=None,
    previous_snapshot=None,
    digest_date_utc=None,
):
    """Build a read-only digest; never publishes or mutates external resources."""
    date_str = digest_date_utc or datetime.now(timezone.utc).date().isoformat()
    results, raw_records = {}, []
    for site in sites:
        gsc = gsc_reader(site)
        ga4 = ga4_reader(site)
        crawl = {"status": "not_run", "urls_seen": None, "urls": [], "new_urls": None, "removed_urls": None, "baseline_available": False, "error": "Sitemap fetch not requested."}
        if sitemap_fetcher is not None:
            fetched = sitemap_fetcher(site)
            raw_records.append({
                "url": fetched.get("url") or f"https://{site}/sitemap.xml",
                "status": fetched.get("status"),
                "bot_block": fetched.get("bot_block", False),
                "error": fetched.get("error"),
                "excerpts": [f"{len(fetched.get('urls', []))} sitemap URLs"] if fetched.get("status") == 200 else [],
            })
            if fetched.get("status") == 200 and not fetched.get("bot_block"):
                prev_urls = None
                if previous_snapshot:
                    prev_site = previous_snapshot.get("sites", {}).get(site, {})
                    prev_crawl = prev_site.get("crawl_summary", {})
                    if prev_crawl.get("status") == 200:
                        prev_urls = prev_crawl.get("urls")
                diff = diff_sitemaps(fetched.get("urls", []), prev_urls)
                crawl = {"status": 200, "urls_seen": len(fetched.get("urls", [])), "urls": list(fetched.get("urls", [])), **diff, "error": fetched.get("error")}
            else:
                crawl = {"status": "gap", "urls_seen": None, "urls": [], "new_urls": None, "removed_urls": None, "baseline_available": False, "error": fetched.get("error") or f"HTTP {fetched.get('status')}"}
        results[site] = {"search_console": gsc, "analytics": ga4, "sales": _sales(), "crawl_summary": crawl}
    ledger = build_evidence_ledger(raw_records)
    gsc_states = [v["search_console"]["status"] for v in results.values()]
    ga4_states = [v["analytics"]["status"] for v in results.values()]
    return {
        "digest_date_utc": date_str,
        "generated_by_commit": _commit(),
        "read_only": True,
        "sources_status": {"search_console": _combined_status(gsc_states), "ga4": _combined_status(ga4_states), "sales": "not_configured"},
        "sites": results,
        "evidence_ledger": ledger,
        "research_findings": [],
        "proposed_actions": [],
        "gaps": _gaps(results, ledger),
    }


def render_digest_markdown(digest):
    lines = [
        f"# Jarvis Daily Digest — {digest['digest_date_utc']}",
        f"- **Mode:** Read-only (`read_only: {digest['read_only']}`)",
        f"- **Sources:** `search_console={digest['sources_status']['search_console']}` · `ga4={digest['sources_status']['ga4']}` · `sales=NOT VERIFIED`",
        "",
        "| Site | Sitemap | GSC | GA4 | Sales |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for site, data in digest["sites"].items():
        c = data["crawl_summary"]
        new_txt = "no baseline" if not c.get("baseline_available") else f"{len(c['new_urls'])} new / {len(c['removed_urls'])} removed"
        sm = f"{c['urls_seen']} URLs ({new_txt})" if c["status"] == 200 else f"NOT VERIFIED ({c['status']})"
        gsc = f"{data['search_console']['clicks']} clicks" if data["search_console"]["status"] == "connected" else "NOT VERIFIED"
        ga4 = f"{data['analytics']['sessions']} sessions" if data["analytics"]["status"] == "connected" else "NOT VERIFIED"
        lines.append(f"| `{site}` | {sm} | {gsc} | {ga4} | NOT VERIFIED |")
    lines.extend(["", "## Gaps / NOT VERIFIED"])
    for gap in digest.get("gaps", []):
        lines.append(f"- `{gap.get('site') or gap.get('url')}` ({gap.get('source') or gap.get('classification')}): {gap.get('error') or gap.get('reason') or gap.get('status')}")
    return "\n".join(lines) + "\n"


def save_digest_snapshot(digest, data_dir=None, keep=30):
    """Persist one dated JSON + Markdown snapshot and keep only the latest N days."""
    keep = max(1, int(keep))
    out_dir = Path(data_dir or os.getenv("JARVIS_DATA_DIR", "/data/digests"))
    out_dir.mkdir(parents=True, exist_ok=True)
    date_str = digest["digest_date_utc"]
    json_path, md_path = out_dir / f"{date_str}.json", out_dir / f"{date_str}.md"
    for target, content in ((json_path, json.dumps(digest, indent=2) + "\n"), (md_path, render_digest_markdown(digest))):
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, target)
    dated = sorted(p for p in out_dir.iterdir() if p.is_file() and _DATE_FILE_RE.match(p.name))
    for old_json in dated[:-keep]:
        old_json.unlink(missing_ok=True)
        (out_dir / f"{old_json.stem}.md").unlink(missing_ok=True)
    return json_path, md_path


def main(argv=None):
    parser = argparse.ArgumentParser(description="Jarvis read-only daily digest runner.")
    parser.add_argument("--save", action="store_true", help="Save dated JSON + Markdown snapshots.")
    parser.add_argument("--markdown", action="store_true", help="Print Markdown summary to stdout.")
    parser.add_argument("--no-sitemaps", action="store_true", help="Skip live sitemap fetches.")
    parser.add_argument("--data-dir", default=None, help="Override JARVIS_DATA_DIR.")
    parser.add_argument("--keep", type=int, default=30, help="Max daily snapshots to keep.")
    args = parser.parse_args(argv)
    date_str = datetime.now(timezone.utc).date().isoformat()
    data_dir = args.data_dir or os.getenv("JARVIS_DATA_DIR", "/data/digests")
    prev = load_previous_snapshot(data_dir, before_date=date_str) if args.save else None
    fetcher = None if args.no_sitemaps else fetch_sitemap_urls
    digest = build_daily_digest(sitemap_fetcher=fetcher, previous_snapshot=prev, digest_date_utc=date_str)
    if args.save:
        save_digest_snapshot(digest, data_dir=data_dir, keep=args.keep)
    if args.markdown:
        print(render_digest_markdown(digest), end="")
    else:
        print(json.dumps({"digest_date_utc": date_str, "read_only": True, "sources_status": digest["sources_status"], "saved": args.save}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
