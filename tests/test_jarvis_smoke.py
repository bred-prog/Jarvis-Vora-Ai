import ast
import json
import os
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_server_helpers():
    """Extract pure helper functions from jarvis/server.py without importing Flask/requests."""
    src = (ROOT / "jarvis" / "server.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    targets = {"_is_deep_request", "_apply_reasoning_options", "_build_chat_messages", "_sse_event"}
    ns = {"os": os, "json": json, "DEEP_KEYWORDS": ("audit", "debug", "reason")}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in targets:
            exec(compile(ast.Module(body=[node], type_ignores=[]), "jarvis/server.py", "exec"), ns)
    missing = targets - set(ns)
    if missing:
        raise AssertionError(f"Missing helpers in jarvis/server.py: {sorted(missing)}")
    return ns


def _load_integrations_registry():
    """Import IntegrationsRegistry, stubbing requests only if absent in the test env."""
    if "requests" not in sys.modules:
        stub = types.ModuleType("requests")
        stub.RequestException = Exception
        stub.get = lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("offline test"))
        stub.post = lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("offline test"))
        sys.modules["requests"] = stub
    from jarvis.integrations import IntegrationsRegistry
    return IntegrationsRegistry()


def _load_sitemap_parser():
    """Extract _strip_ns and _parse_sitemap_xml bound to a lightweight helper instance."""
    src = (ROOT / "jarvis" / "web_intelligence.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    import xml.etree.ElementTree as ET
    ns = {"ET": ET}
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "WebIntelligence":
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name in {"_strip_ns", "_parse_sitemap_xml"}:
                    exec(
                        compile(ast.Module(body=[item], type_ignores=[]), "jarvis/web_intelligence.py", "exec"),
                        ns,
                    )
    helper = types.SimpleNamespace()
    helper._strip_ns = staticmethod(ns["_strip_ns"]).__func__
    helper._parse_sitemap_xml = types.MethodType(ns["_parse_sitemap_xml"], helper)
    return helper


class JarvisSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = _load_server_helpers()
        cls.sitemap = _load_sitemap_parser()
        cls.integrations = _load_integrations_registry()

    def test_sse_utf8_framing_preserves_punctuation(self):
        text = "19 × 23 = 437 — “reset” & non‑breaking"
        framed = self.srv["_sse_event"]("delta", {"text": text})
        self.assertTrue(framed.startswith("event: delta\ndata: "))
        self.assertTrue(framed.endswith("\n\n"))
        payload = json.loads(framed.split("data: ", 1)[1].strip())
        self.assertEqual(payload["text"], text)

    def test_groq_reasoning_effort_and_openrouter_isolation(self):
        old_env = {k: os.environ.get(k) for k in ("JARVIS_GROQ_FAST_EFFORT", "JARVIS_GROQ_DEEP_EFFORT")}
        try:
            os.environ.pop("JARVIS_GROQ_FAST_EFFORT", None)
            os.environ.pop("JARVIS_GROQ_DEEP_EFFORT", None)

            fast = self.srv["_apply_reasoning_options"](
                {"model": "openai/gpt-oss-20b"}, "Groq", "openai/gpt-oss-20b", False
            )
            deep = self.srv["_apply_reasoning_options"](
                {"model": "openai/gpt-oss-120b"}, "Groq", "openai/gpt-oss-120b", True
            )
            or_payload = self.srv["_apply_reasoning_options"](
                {"model": "nvidia/nemotron-3-ultra-550b-a55b:free"},
                "OpenRouter",
                "nvidia/nemotron-3-ultra-550b-a55b:free",
                True,
            )

            self.assertEqual(fast["reasoning_effort"], "low")
            self.assertIs(fast["include_reasoning"], False)
            self.assertEqual(deep["reasoning_effort"], "high")
            self.assertIs(deep["include_reasoning"], False)
            self.assertNotIn("reasoning_effort", or_payload)
            self.assertNotIn("include_reasoning", or_payload)
        finally:
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_deep_request_routing(self):
        is_deep = self.srv["_is_deep_request"]
        self.assertFalse(is_deep("hi", route="general_help", mode="auto"))
        self.assertTrue(is_deep("audit site", route="url_diagnosis", mode="auto"))
        self.assertTrue(is_deep("hi", route="general_help", mode="deep"))

    def test_build_chat_messages_bounds_history(self):
        history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(30)]
        history.append({"role": "system", "content": "ignore"})
        msgs = self.srv["_build_chat_messages"]("SYS", "latest", history)
        self.assertEqual(msgs[0], {"role": "system", "content": "SYS"})
        self.assertEqual(msgs[-1], {"role": "user", "content": "latest"})
        self.assertLessEqual(len(msgs), 22)
        self.assertGreater(len(msgs), 2)
        self.assertTrue(all(m.get("role") in {"system", "user", "assistant"} for m in msgs))

    def test_sitemap_index_and_urlset_parsing(self):
        index_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <sitemap><loc>https://simplyvora.com/post-sitemap.xml</loc></sitemap>
        </sitemapindex>"""
        children, urls = self.sitemap._parse_sitemap_xml(index_xml)
        self.assertEqual(children, ["https://simplyvora.com/post-sitemap.xml"])
        self.assertEqual(urls, [])

        urlset_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <url><loc>https://simplyvora.com/shop/</loc></url>
          <url><loc>https://simplyvora.com/blog/</loc></url>
        </urlset>"""
        children2, urls2 = self.sitemap._parse_sitemap_xml(urlset_xml)
        self.assertEqual(children2, [])
        self.assertEqual(urls2, ["https://simplyvora.com/shop/", "https://simplyvora.com/blog/"])

    def test_approval_gates_block_unapproved_writes(self):
        reg = self.integrations
        draft = reg.blogger_draft_post("Test", "<p>Body</p>", approved=False)
        branch = reg.github_create_branch("feat/test", approved=False)
        pr = reg.github_open_upgrade_pr("feat/test", "Title", "Body", approved=False)

        for result in (draft, branch, pr):
            self.assertFalse(result["success"])
            self.assertIn("approval", result["error"].lower())


    def test_google_reporting_unconfigured_fallbacks(self):
        import os
        from jarvis.google_reporting import (
            gsc_search_analytics, ga4_run_report, GSC_METRICS, GA4_METRICS,
        )
        keys = (
            "GSC_CREDENTIALS_JSON", "GSC_SITE_MAP",
            "GA4_CREDENTIALS_JSON", "GA4_PROPERTY_MAP",
        )
        old = {k: os.environ.pop(k, None) for k in keys}
        try:
            for res, metrics in (
                (gsc_search_analytics("simplyvora.com"), GSC_METRICS),
                (ga4_run_report("simplyvora.com"), GA4_METRICS),
            ):
                self.assertEqual(res["status"], "not_configured")
                for m in metrics:
                    self.assertIsNone(res[m])
                self.assertTrue(res["error"])
        finally:
            for k, v in old.items():
                if v is not None:
                    os.environ[k] = v

    def test_google_reporting_mapping_and_credential_json_parsing(self):
        import os
        from jarvis.google_reporting import (
            parse_json_env, parse_mapping_env, gsc_search_analytics,
        )
        old = {k: os.environ.get(k) for k in ("GSC_SITE_MAP", "GSC_CREDENTIALS_JSON")}
        try:
            os.environ["GSC_SITE_MAP"] = '{"simplyvora.com":"sc-domain:simplyvora.com"}'
            os.environ["GSC_CREDENTIALS_JSON"] = '{"type":"service_account","client_email":"test@example.com"}'
            self.assertEqual(parse_mapping_env("GSC_SITE_MAP")["simplyvora.com"], "sc-domain:simplyvora.com")
            self.assertEqual(parse_json_env("GSC_CREDENTIALS_JSON")["type"], "service_account")
            os.environ["GSC_SITE_MAP"] = "not-json"
            with self.assertRaises(ValueError):
                parse_mapping_env("GSC_SITE_MAP")
            self.assertEqual(gsc_search_analytics("simplyvora.com")["status"], "error")
            os.environ["GSC_SITE_MAP"] = '["not","an","object"]'
            with self.assertRaises(ValueError):
                parse_mapping_env("GSC_SITE_MAP")
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_daily_digest_is_read_only_and_sales_unconfigured(self):
        from jarvis.daily_digest import build_daily_digest, _combined_status
        gsc = lambda site: {"status": "not_configured", "clicks": None, "impressions": None, "ctr": None, "position": None, "error": "test"}
        ga4 = lambda site: {"status": "not_configured", "sessions": None, "totalUsers": None, "engagedSessions": None, "screenPageViews": None, "error": "test"}
        self.assertEqual(_combined_status(["connected", "not_configured"]), "partial")
        self.assertEqual(_combined_status(["connected", "error"]), "error")
        d = build_daily_digest(gsc_reader=gsc, ga4_reader=ga4)
        self.assertIs(d["read_only"], True)
        self.assertEqual(set(d["sites"]), {"simplyvora.com", "www.dailydrivehq.com"})
        for s in d["sites"].values():
            self.assertEqual(s["sales"]["status"], "not_configured")
            self.assertIsNone(s["sales"]["orders"])
            self.assertIsNone(s["sales"]["revenue"])

    def test_existing_runtime_write_methods_default_to_approval_required(self):
        import inspect
        reg = self.integrations
        for fn in (reg.blogger_draft_post, reg.github_create_branch, reg.github_open_upgrade_pr):
            self.assertIs(inspect.signature(fn).parameters["approved"].default, False)


    def test_grounding_blocks_simplyvora_fabrications(self):
        from jarvis.grounding import build_evidence_ledger, validate_grounded_output, grounding_warning
        ledger = build_evidence_ledger([
            {"url": "https://simplyvora.com/", "status": 403, "bot_block": True, "error": "blocked"},
        ])
        self.assertEqual(ledger["records"], [])
        self.assertEqual(ledger["gaps"][0]["id"], "G1")
        self.assertEqual(ledger["gaps"][0]["classification"], "blocked_or_unavailable")
        bad = "Monthly traffic is 2,000 visits and $5,000 revenue (1.2% conv.) with 18 broken URLs."
        res = validate_grounded_output(bad, ledger, ["sales", "search_console", "ga4"])
        self.assertFalse(res["valid"])
        joined = " ".join(res["issues"])
        for needle in ("$5,000", "2,000 visits", "1.2%", "18 broken URLs", "NOT VERIFIED"):
            self.assertIn(needle, joined)
        self.assertIn("NOT VERIFIED", grounding_warning(res))

    def test_grounding_allows_verified_gsc_when_sales_unconfigured(self):
        from jarvis.grounding import build_evidence_ledger, validate_grounded_output
        ledger = build_evidence_ledger([
            {"url": "https://searchconsole.googleapis.com/x", "status": 200, "excerpts": ["8 clicks, 140 impressions"]},
        ])
        self.assertEqual(ledger["records"][0]["id"], "S1")
        ok_text = "Verified Findings [S1]: 8 clicks and 140 impressions. Sales: NOT VERIFIED."
        res = validate_grounded_output(ok_text, ledger, ["sales"])
        self.assertTrue(res["valid"], res["issues"])

    def test_daily_digest_snapshot_diff_and_rotation(self):
        import tempfile
        from pathlib import Path
        from jarvis.daily_digest import build_daily_digest, load_previous_snapshot, save_digest_snapshot
        gsc = lambda site: {"status": "not_configured", "clicks": None, "impressions": None, "ctr": None, "position": None, "error": "test"}
        ga4 = lambda site: {"status": "not_configured", "sessions": None, "totalUsers": None, "engagedSessions": None, "screenPageViews": None, "error": "test"}
        with tempfile.TemporaryDirectory() as tmp:
            d1 = build_daily_digest(gsc_reader=gsc, ga4_reader=ga4, digest_date_utc="2026-12-20",
                sitemap_fetcher=lambda s: {"url": f"https://{s}/sitemap.xml", "status": 200, "urls": [f"https://{s}/", f"https://{s}/old/"], "bot_block": False, "error": None})
            save_digest_snapshot(d1, data_dir=tmp, keep=30)
            self.assertFalse(d1["sites"]["simplyvora.com"]["crawl_summary"]["baseline_available"])
            prev = load_previous_snapshot(tmp, before_date="2026-12-21")
            d2 = build_daily_digest(gsc_reader=gsc, ga4_reader=ga4, digest_date_utc="2026-12-21", previous_snapshot=prev,
                sitemap_fetcher=lambda s: {"url": f"https://{s}/sitemap.xml", "status": 200, "urls": [f"https://{s}/", f"https://{s}/new/"], "bot_block": False, "error": None})
            save_digest_snapshot(d2, data_dir=tmp, keep=30)
            cs = d2["sites"]["simplyvora.com"]["crawl_summary"]
            self.assertEqual(cs["new_urls"], ["https://simplyvora.com/new/"])
            self.assertEqual(cs["removed_urls"], ["https://simplyvora.com/old/"])
            for day in range(1, 36):
                snap = dict(d1, digest_date_utc=f"2026-01-{day:02d}")
                save_digest_snapshot(snap, data_dir=tmp, keep=30)
            self.assertEqual(len(list(Path(tmp).glob("*.json"))), 30)
            self.assertEqual(len(list(Path(tmp).glob("*.md"))), 30)


    def test_server_grounding_status_and_chat_gate(self):
        import json, tempfile
        from pathlib import Path
        from jarvis import server_grounding as sg

        self.assertTrue(sg.is_grounded_request("Audit simplyvora.com revenue and SEO"))
        self.assertTrue(sg.is_grounded_request("hello", route="url_diagnosis"))
        self.assertFalse(sg.is_grounded_request("Write a quick thank-you note", route="general_help"))

        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "2026-12-22.json").write_text(json.dumps({
                "digest_date_utc": "2026-12-22",
                "sites": {"simplyvora.com": {
                    "search_console": {"status": "connected"},
                    "analytics": {"status": "not_configured"},
                }},
            }), encoding="utf-8")
            st = sg.reporting_status(data_dir=tmp)
            self.assertTrue(st["read_only"])
            self.assertEqual(st["last_digest_date_utc"], "2026-12-22")
            self.assertEqual(st["sites"]["simplyvora.com"]["search_console"]["last_digest_status"], "connected")
            self.assertEqual(st["sites"]["simplyvora.com"]["sales"]["config_status"], "not_configured")

        guest_ctx = sg.prepare_grounding_context("Audit simplyvora.com traffic", is_owner=False)
        self.assertEqual(guest_ctx["evidence"]["records"], [])
        self.assertIn("search_console", guest_ctx["unconfigured_sources"])
        self.assertIn("ga4", guest_ctx["unconfigured_sources"])

        gsc_ok = lambda site: {"status": "connected", "start_date": "2026-12-20", "end_date": "2026-12-20",
                               "clicks": 8, "impressions": 140, "ctr": 0.0571, "position": 12.4, "error": None}
        ga4_ok = lambda site: {"status": "connected", "start_date": "2026-12-20", "end_date": "2026-12-20",
                               "sessions": 5, "totalUsers": 28, "engagedSessions": 12, "screenPageViews": 70, "error": None}
        owner_ctx = sg.prepare_grounding_context(
            "Audit simplyvora.com", is_owner=True, gsc_reader=gsc_ok, ga4_reader=ga4_ok
        )
        ok = sg.verify_grounded_reply(
            "Verified Findings [S1][S2]: 8 clicks, 140 impressions, 5 sessions, 28 users. Sales: NOT VERIFIED.",
            owner_ctx,
        )
        self.assertTrue(ok["report"]["valid"], ok["report"]["issues"])
        bad = sg.verify_grounded_reply("Estimated $5,000 revenue and 2,000 visits.", owner_ctx)
        self.assertFalse(bad["report"]["valid"])
        self.assertIn("NOT VERIFIED", bad["warning"])

        src = Path("jarvis/server.py").read_text(encoding="utf-8")
        self.assertIn("reporting_status", src)
        self.assertIn("prepare_grounding_context", src)
        self.assertIn("verify_grounded_reply", src)


if __name__ == "__main__":
    unittest.main()
