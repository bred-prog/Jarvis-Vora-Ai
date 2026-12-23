"""Evidence ledger and source-aware metric-grounding checks."""
import re
from datetime import datetime, timezone

GROUNDING_SYSTEM_RULE = """
Use these sections on audit, SEO, analytics, and finance responses:
1. Verified Findings: cite only verified evidence IDs [S1], [S2], etc.
2. Assumptions & Inference: no metrics, currency, or invented numbers.
3. Gaps / NOT VERIFIED: explicitly list unavailable or unconfigured sources.
Never invent traffic, revenue, conversion rates, confidence percentages,
or broken-link counts. A 403, 429, timeout, bot block, or non-200 fetch
is a gap — never proof of a broken link.
""".strip()

_METRIC_RE = re.compile(
    r"(?P<currency>\$\s*\d[\d,]*(?:\.\d+)?)"
    r"|(?P<pct>\b\d[\d,]*(?:\.\d+)?\s*%)"
    r"|(?P<sales>\b\d[\d,]*(?:\.\d+)?\s*(?:orders?|sales?|conversions?|conv\.?)\b)"
    r"|(?P<traffic>\b\d[\d,]*(?:\.\d+)?\s*(?:visits?|visitors?|sessions?|users?|page\s*views?|views?)\b)"
    r"|(?P<seo>\b\d[\d,]*(?:\.\d+)?\s*(?:clicks?|impressions?|broken\s+(?:urls?|links?|pages?))\b)",
    re.IGNORECASE,
)

_UNIT_SINGULAR_RE = re.compile(
    r"(visit|visitor|session|user|order|sale|click|impression|pageview|view|conversion|url|link|page)s$"
)


def _normalize(raw):
    cleaned = re.sub(r"[\s,]+", "", raw).lower().rstrip(".")
    return _UNIT_SINGULAR_RE.sub(r"\1", cleaned)


def _extract_tokens(text):
    tokens = []
    for match in _METRIC_RE.finditer(text):
        raw = match.group().strip()
        tokens.append((_normalize(raw), raw, match.lastgroup))
    return tokens


def build_evidence_ledger(records):
    """Separate verified HTTP 200 evidence (S#) from unavailable gaps (G#)."""
    ledger = {"records": [], "gaps": []}
    for record in records:
        status = record.get("status")
        base = {
            "url": record.get("url"),
            "fetched_utc": record.get("fetched_utc") or datetime.now(timezone.utc).isoformat(),
            "status": status,
            "excerpts": record.get("excerpts") or [],
        }
        if status == 200 and not record.get("bot_block"):
            base["id"] = f"S{len(ledger['records']) + 1}"
            ledger["records"].append(base)
        else:
            blocked = record.get("bot_block") or status in (None, 403, 429) or (isinstance(status, int) and status >= 500)
            base["id"] = f"G{len(ledger['gaps']) + 1}"
            base["classification"] = "blocked_or_unavailable" if blocked else "http_non_200"
            base["reason"] = record.get("error") or "Fetch unavailable"
            ledger["gaps"].append(base)
    return ledger


def _source_gate_blocked(kind, missing):
    if kind in ("currency", "sales") and "sales" in missing:
        return "sales"
    if kind == "traffic" and ("ga4" in missing or "analytics" in missing):
        return "ga4"
    if kind == "seo" and "search_console" in missing:
        return "search_console"
    return None


def validate_grounded_output(text, evidence, unconfigured_sources=()):
    """Flag unsupported or source-blocked metrics without false positives across sources."""
    issues = []
    supported = set()
    for record in evidence.get("records", []):
        excerpts = record.get("excerpts", [])
        if isinstance(excerpts, str):
            excerpts = [excerpts]
        for excerpt in excerpts:
            for norm, _, _ in _extract_tokens(str(excerpt)):
                supported.add(norm)
    missing = {str(s).strip().lower() for s in unconfigured_sources if s}
    seen_blocked = set()
    for norm, raw, kind in _extract_tokens(text):
        key = (norm, kind)
        if key in seen_blocked:
            continue
        blocked_source = _source_gate_blocked(kind, missing)
        if blocked_source:
            issues.append(f"Source '{blocked_source}' is unconfigured; cannot report {raw}.")
            seen_blocked.add(key)
        elif norm not in supported:
            issues.append(f"Unsupported metric: {raw}")
            seen_blocked.add(key)
    if missing and "NOT VERIFIED" not in text.upper():
        issues.append(
            "Missing NOT VERIFIED label for: " + ", ".join(sorted(missing))
        )
    gaps = list(evidence.get("gaps", []))
    gaps.extend({"source": s, "status": "not_configured"} for s in sorted(missing))
    return {"valid": not issues, "issues": issues, "gaps": gaps}


def grounding_warning(result):
    if result.get("valid"):
        return ""
    sample = "; ".join(result.get("issues", [])[:4])
    return (
        "\n\n**NOT VERIFIED — grounding warning:** "
        f"Flagged items: {sample}. Do not rely on unverified figures."
    )
