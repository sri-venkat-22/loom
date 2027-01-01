import json
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from loom.commands import Commands
from loom.io import InputOutput
from loom.usage import (
    ESTIMATE_LABEL,
    check_limit_before,
    format_usage_report,
    guard_usage,
    load_limits,
    next_day_reset,
    next_month_reset,
    record_deploy_usage,
    record_model_usage,
    record_stitch_usage,
    summarize_usage,
)
from loom.web.backend.api import make_router


class TestUsageMeter(unittest.TestCase):
    def test_parallel_workers_counts_add_up_without_loss(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "usage.db"
            now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
            errors = []

            def worker(idx):
                try:
                    for _ in range(10):
                        record_model_usage(
                            "openrouter/demo:free",
                            prompt_tokens=10,
                            completion_tokens=5,
                            cost=0.001,
                            now=now,
                            db_path=db,
                        )
                    record_stitch_usage(generations=1, now=now, db_path=db)
                    record_deploy_usage("pages", deploys=1, now=now, db_path=db)
                except Exception as err:
                    errors.append(err)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertEqual(errors, [])
            summary = summarize_usage(now=now, db_path=db)
            self.assertEqual(summary["estimate_label"], ESTIMATE_LABEL)
            row = summary["models"][0]
            self.assertEqual(row["day_requests"], 40)
            self.assertEqual(row["month_requests"], 40)
            self.assertEqual(row["day_tokens"], 600)
            self.assertEqual(row["month_tokens"], 600)
            self.assertEqual(summary["stitch"]["month_generations"], 4)
            pages = next(d for d in summary["deploys"] if d["target"] == "pages")
            self.assertEqual(pages["month_deploys"], 4)

    def test_daily_and_monthly_resets_use_exact_utc_dates(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "usage.db"
            prev_month = datetime(2026, 11, 30, 23, 59, tzinfo=timezone.utc)
            prev_day = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
            today = datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc)

            record_model_usage(
                "gemini/gemini-2.5-flash", prompt_tokens=100, now=prev_month, db_path=db
            )
            record_model_usage(
                "gemini/gemini-2.5-flash", prompt_tokens=200, now=prev_day, db_path=db
            )
            record_model_usage("gemini/gemini-2.5-flash", prompt_tokens=300, now=today, db_path=db)
            record_stitch_usage(generations=3, now=prev_month, db_path=db)
            record_stitch_usage(generations=2, now=today, db_path=db)

            summary = summarize_usage(now=today, db_path=db)
            self.assertEqual(next_day_reset(today), "2027-01-01")
            self.assertEqual(next_month_reset(today), "2027-01-01")
            self.assertEqual(summary["day_resets"], "2027-01-01")
            self.assertEqual(summary["month_resets"], "2027-01-01")

            row = summary["models"][0]
            self.assertEqual(row["day_requests"], 1)
            self.assertEqual(row["day_tokens"], 300)
            self.assertEqual(row["month_requests"], 2)
            self.assertEqual(row["month_tokens"], 500)
            self.assertEqual(summary["stitch"]["month_generations"], 2)

    def test_warnings_at_80_and_100_percent(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "usage.db"
            now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
            limits = {
                "last_checked": "2026-12-31",
                "models": {
                    "openrouter/*:free": {"daily_requests": 10, "monthly_requests": 100},
                    "default": {},
                },
                "stitch": {"monthly_generations": 5},
                "deploys": {"pages": {"monthly_deploys": 5}},
            }
            for _ in range(7):
                record_model_usage("openrouter/test:free", now=now, db_path=db)

            level, msg = check_limit_before(
                "model", "openrouter/test:free", delta=1, now=now, db_path=db, limits=limits
            )
            self.assertEqual(level, "warn")
            self.assertIn("80%", msg)

            io = InputOutput(yes=None, pretty=False, fancy_input=False)
            io.tool_warning = MagicMock()
            io.confirm_ask = MagicMock(return_value=False)
            # At 80%, warns and proceeds without prompting confirmation
            self.assertTrue(
                guard_usage(
                    io, "model", "openrouter/test:free", delta=1, now=now, db_path=db, limits=limits
                )
            )
            io.tool_warning.assert_called_once()
            io.confirm_ask.assert_not_called()

            # Push to 9/10; next request hits 10/10 (100%) -> asks before proceeding
            record_model_usage("openrouter/test:free", requests=2, now=now, db_path=db)
            summary = summarize_usage(now=now, db_path=db, limits=limits)
            self.assertTrue(any("90%" in w for w in summary["warnings"]))

            io.tool_warning.reset_mock()
            self.assertFalse(
                guard_usage(
                    io, "model", "openrouter/test:free", delta=1, now=now, db_path=db, limits=limits
                )
            )
            io.tool_warning.assert_called_once()
            io.confirm_ask.assert_called_once()

            io.confirm_ask.return_value = True
            self.assertTrue(
                guard_usage(
                    io, "model", "openrouter/test:free", delta=1, now=now, db_path=db, limits=limits
                )
            )

    def test_limits_override_merges_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            override = Path(tmp) / "usage-limits.yml"
            override.write_text("stitch:\n  monthly_generations: 42\n", encoding="utf-8")
            cfg = load_limits(override_path=override)
            self.assertEqual(cfg["stitch"]["monthly_generations"], 42)
            self.assertIn("last_checked", cfg)
            self.assertIn("pages", cfg["deploys"])

    def test_cmd_usage_and_api_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "usage.db"
            now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
            record_stitch_usage(generations=3, now=now, db_path=db)
            summary = summarize_usage(now=now, db_path=db)
            text = format_usage_report(
                summary, session_sections=[("This session", [("cost", "$0.01")])]
            )
            self.assertIn("Local estimates", text)
            self.assertIn("Stitch: 3/", text)
            self.assertIn("Limits last checked:", text)

            io = InputOutput(yes=None, pretty=False, fancy_input=False)
            io.tool_output = MagicMock()
            coder = MagicMock()
            coder.root = tmp
            coder.main_model.name = "openrouter/test:free"
            coder.total_cost = 0.0
            coder.total_tokens_sent = 0
            coder.total_tokens_received = 0
            coder.session = None
            cmds = Commands(io, coder)
            with patch("loom.usage.summarize_usage", return_value=summary):
                cmds.cmd_usage("--json")
            parsed = json.loads(io.tool_output.call_args[0][0])
            self.assertEqual(parsed["stitch"]["month_generations"], 3)

            # FastAPI /api/usage endpoint
            web_io = MagicMock()
            web_io.root = tmp
            app = FastAPI()
            app.include_router(make_router(web_io))
            client = TestClient(app)
            with patch("loom.usage.summarize_usage", return_value=summary):
                resp = client.get("/api/usage")
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertEqual(data["estimate_label"], ESTIMATE_LABEL)
            self.assertEqual(data["stitch"]["month_generations"], 3)
