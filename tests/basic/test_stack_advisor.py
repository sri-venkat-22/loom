import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from loom import stack_advisor
from loom.io import InputOutput
from loom.orchestrator import Orchestrator, ProjectState, TransitionError
from loom.phases import PHASES_BY_KEY, STACK_DOC
from loom.project_templates import copy_skeleton, find_templates, load_template
from loom.utils import GitTemporaryDirectory


def make_coder(root, io=None):
    coder = MagicMock()
    coder.root = root
    coder.io = io or InputOutput(yes=True, pretty=False, fancy_input=False)
    coder.repo = None
    coder.project_settings = dict(stack_advisor=True)
    coder.main_model = MagicMock()
    coder.main_model.name = "fake/model"
    coder.main_model.extra_params = {}
    coder.main_model.info = {"supports_function_calling": True}
    return coder


def valid_ranking_json(rec="static-react", options=None):
    opts = options or [
        {
            "name": "static-react",
            "pros": ["Fast global CDN", "Zero backend"],
            "cons": ["No server DB"],
            "best_fit": "Client-side web apps",
            "hosting_limits": "Unlimited bandwidth, 500 builds/mo",
            "score": 1,
        },
        {
            "name": "fastapi-react",
            "pros": ["Full backend API"],
            "cons": ["Free tier sleeps after 15m"],
            "best_fit": "Apps needing a database",
            "hosting_limits": "750 free hours/mo",
            "score": 2,
        },
    ]
    return json.dumps(
        {
            "recommendation": rec,
            "reason": f"{rec} fits the stated requirements best.",
            "options": opts,
        }
    )


class TestCatalog(unittest.TestCase):
    def test_every_catalog_entry_has_all_fields_and_valid_template(self):
        catalog = stack_advisor.load_catalog()
        templates = find_templates(Path.cwd())
        names = {entry["name"] for entry in catalog}
        self.assertTrue({"python-cli", "fastapi-react", "ml-pipeline", "static-react"} <= names)
        for entry in catalog:
            for field in stack_advisor.REQUIRED_FIELDS:
                self.assertIn(field, entry)
            if entry["template"] is not None:
                self.assertIn(entry["template"], templates)
            self.assertIsInstance(entry["card_needed"], bool)
            self.assertTrue(entry["last_checked"])

    def test_invalid_catalog_entry_raises(self):
        with self.assertRaises(stack_advisor.StackAdvisorError):
            stack_advisor.validate_catalog([{"name": "broken"}])

        good = stack_advisor.load_catalog()[0]
        bad_tmpl = dict(good, name="bad", template="does-not-exist")
        with self.assertRaises(stack_advisor.StackAdvisorError):
            stack_advisor.validate_catalog([bad_tmpl])

        with self.assertRaises(stack_advisor.StackAdvisorError):
            stack_advisor.validate_catalog([good, dict(good)])


class TestFiltering(unittest.TestCase):
    def setUp(self):
        self.catalog = stack_advisor.load_catalog()

    def test_drops_card_needed_by_default(self):
        paid = dict(
            self.catalog[0],
            name="paid-stack",
            template=None,
            card_needed=True,
        )
        candidates, dropped = stack_advisor.filter_stacks(
            self.catalog + [paid], {"app_type": "web-static"}
        )
        self.assertNotIn("paid-stack", [c["name"] for c in candidates])
        reasons = {d["name"]: d["reason"] for d in dropped}
        self.assertIn("card", reasons["paid-stack"])

    def test_persistence_drops_static_react(self):
        candidates, dropped = stack_advisor.filter_stacks(
            self.catalog, {"app_type": "web-fullstack", "persistence": "yes"}
        )
        names = [c["name"] for c in candidates]
        self.assertIn("fastapi-react", names)
        self.assertIn("node-express-react", names)
        dropped_names = {d["name"] for d in dropped}
        self.assertIn("static-react", dropped_names)
        self.assertIn("static-html", dropped_names)

    def test_static_todo_keeps_web_options_and_drops_cli_ml(self):
        candidates, dropped = stack_advisor.filter_stacks(
            self.catalog, {"app_type": "web-static", "persistence": "no"}
        )
        names = [c["name"] for c in candidates]
        self.assertIn("static-react", names)
        self.assertIn("fastapi-react", names)
        self.assertNotIn("python-cli", names)
        self.assertNotIn("ml-pipeline", names)

    def test_language_filter_excludes_mismatch(self):
        candidates, dropped = stack_advisor.filter_stacks(
            self.catalog, {"app_type": "web-static", "languages": "typescript"}
        )
        names = [c["name"] for c in candidates]
        self.assertEqual(names, ["static-react", "node-express-react"])
        dropped_names = {d["name"] for d in dropped}
        self.assertIn("fastapi-react", dropped_names)
        self.assertIn("static-html", dropped_names)
        self.assertIn("python-cli", dropped_names)
        self.assertIn("ml-pipeline", dropped_names)

    def test_ml_pipeline_requirement(self):
        candidates, _ = stack_advisor.filter_stacks(
            self.catalog, {"app_type": "ml-pipeline", "languages": "python"}
        )
        self.assertEqual([c["name"] for c in candidates], ["ml-pipeline"])

    def test_widen_candidates_adds_compatible_free_alternative(self):
        reqs = {"app_type": "web-static", "languages": "typescript", "persistence": "no"}
        only_static = [e for e in self.catalog if e["name"] == "static-react"]
        dropped = [
            {"name": e["name"], "reason": "filtered"}
            for e in self.catalog
            if e["name"] != "static-react"
        ]
        widened, remaining_dropped = stack_advisor.widen_candidates(
            self.catalog, list(only_static), dropped, reqs, min_count=2
        )
        names = [c["name"] for c in widened]
        self.assertGreaterEqual(len(names), 2)
        self.assertLessEqual(len(names), stack_advisor.MAX_OPTIONS)
        self.assertIn("static-react", names)
        self.assertNotIn("ml-pipeline", names)
        for name in names:
            self.assertNotIn(name, [d["name"] for d in remaining_dropped])

    def test_widen_candidates_never_breaks_persistence_or_card_rules(self):
        paid = dict(
            self.catalog[0],
            name="paid-api",
            app_type="web-fullstack",
            supports_persistence=True,
            template=None,
            card_needed=True,
        )
        reqs = {"app_type": "web-fullstack", "persistence": "yes", "languages": "python"}
        strict, dropped = stack_advisor.filter_stacks(self.catalog + [paid], reqs)
        widened, _ = stack_advisor.widen_candidates(
            self.catalog + [paid], strict, dropped, reqs, min_count=2
        )
        names = [c["name"] for c in widened]
        self.assertNotIn("paid-api", names)
        self.assertNotIn("static-react", names)
        self.assertNotIn("static-html", names)


class TestPRDExtraction(unittest.TestCase):
    def test_skips_answered_questions(self):
        prd = (
            "A single-user static site to-do app built with React and TypeScript. "
            "No backend and localStorage only. We want to ship quickly as an MVP."
        )
        found = stack_advisor.extract_from_prd(prd)
        self.assertEqual(found["app_type"], "web-static")
        self.assertEqual(found["expected_users"], "personal")
        self.assertEqual(found["languages"], "typescript")
        self.assertEqual(found["persistence"], "no")
        self.assertEqual(found["priority"], "speed")

        io = MagicMock()
        reqs = stack_advisor.gather_requirements(io, prd)
        io.choice_ask.assert_not_called()
        self.assertEqual(reqs["app_type"], "web-static")


class TestModelRanking(unittest.TestCase):
    def test_retries_once_on_malformed_json_then_succeeds(self):
        catalog = stack_advisor.load_catalog()
        candidates, _ = stack_advisor.filter_stacks(catalog, {"app_type": "web-static"})
        replies = iter(["not json at all", valid_ranking_json("static-react")])
        calls = []

        def fake_call(messages):
            calls.append(len(messages))
            return next(replies)

        ranking = stack_advisor.rank_with_model(
            None, "A to-do site", "", candidates, {"app_type": "web-static"}, call_model=fake_call
        )
        self.assertEqual(len(calls), 2)
        self.assertEqual(ranking["recommendation"], "static-react")
        self.assertTrue(ranking["options"][0]["recommended"])

    def test_fails_with_readable_message_after_retry_exhausted(self):
        catalog = stack_advisor.load_catalog()
        candidates, _ = stack_advisor.filter_stacks(catalog, {"app_type": "web-static"})

        with self.assertRaises(stack_advisor.StackAdvisorError) as ctx:
            stack_advisor.rank_with_model(
                None,
                "A to-do site",
                "",
                candidates,
                {"app_type": "web-static"},
                call_model=lambda _msgs: "{invalid",
            )
        self.assertIn("2 attempts", str(ctx.exception))

    def test_allows_custom_model_proposed_stacks_and_drops_card_required(self):
        catalog = stack_advisor.load_catalog()
        candidates, _ = stack_advisor.filter_stacks(catalog, {"app_type": "web-static"})
        payload = json.dumps(
            {
                "recommendation": "go-htmx",
                "reason": "Go + HTMX fits a lightweight hypermedia app best.",
                "options": [
                    {
                        "name": "go-htmx",
                        "language": "go",
                        "app_type": "web-fullstack",
                        "hosting_target": "Render (free tier)",
                        "hosting_limits": "750 free hours/mo",
                        "card_needed": False,
                        "pros": ["Tiny binary", "Minimal JS"],
                        "cons": ["Needs Go installed"],
                        "best_fit": "Simple server-rendered apps",
                        "score": 1,
                    },
                    {
                        "name": "static-react",
                        "pros": ["Zero backend"],
                        "cons": ["No server DB"],
                        "best_fit": "Static client apps",
                        "hosting_limits": "Unlimited bandwidth",
                        "score": 2,
                    },
                    {
                        "name": "paid-cloud-pro",
                        "language": "typescript",
                        "card_needed": True,
                        "pros": ["Managed"],
                        "cons": ["Requires card"],
                        "best_fit": "Paid apps",
                        "score": 3,
                    },
                ],
            }
        )
        ranking = stack_advisor.rank_with_model(
            None,
            "A habit tracker",
            "",
            candidates,
            {"app_type": "web-fullstack"},
            call_model=lambda _msgs: payload,
        )
        names = [o["name"] for o in ranking["options"]]
        self.assertEqual(names, ["go-htmx", "static-react"])
        self.assertNotIn("paid-cloud-pro", names)
        go_opt = ranking["options"][0]
        self.assertFalse(go_opt["tested"])
        self.assertIsNone(go_opt["template"])
        self.assertEqual(go_opt["last_checked"], "unverified")
        self.assertTrue(any("template" in c.lower() for c in go_opt["cons"]))
        react_opt = ranking["options"][1]
        self.assertTrue(react_opt["tested"])
        self.assertEqual(react_opt["template"], "static-react")


class TestStackStateAndOrchestrator(unittest.TestCase):
    def test_choice_persists_across_reload_and_feeds_design_building(self):
        with GitTemporaryDirectory() as root:
            io = InputOutput(yes=None, pretty=False, fancy_input=False)
            io.choice_ask = MagicMock(return_value="1 static-react")
            coder = make_coder(root, io)
            orch = Orchestrator(coder)
            orch.new_project("A static to-do web app")

            prd_path = Path(root) / PHASES_BY_KEY["planning"].document
            prd_path.parent.mkdir(parents=True, exist_ok=True)
            prd_path.write_text(
                (
                    "A single-user static site to-do app using React and TypeScript, "
                    "no database, localStorage only, ship quickly as an MVP.\n"
                ),
                encoding="utf-8",
            )

            # Only pass candidates returned by widen_candidates (up to 3 options)
            reqs = {
                "app_type": "web-static",
                "expected_users": "personal",
                "languages": "typescript",
                "persistence": "no",
                "priority": "speed",
            }
            strict, dropped = stack_advisor.filter_stacks(stack_advisor.load_catalog(), reqs)
            widened, _ = stack_advisor.widen_candidates(
                stack_advisor.load_catalog(), strict, dropped, reqs, min_count=2
            )
            mock_opts = [
                {
                    "name": c["name"],
                    "pros": list(c["pros"]),
                    "cons": list(c["cons"]),
                    "best_fit": "Test fit",
                    "hosting_limits": c["free_limits"],
                    "score": i + 1,
                }
                for i, c in enumerate(widened)
            ]
            ok = orch.choose_stack(
                call_model=lambda _msgs: valid_ranking_json("static-react", options=mock_opts)
            )
            self.assertTrue(ok)
            self.assertTrue((Path(root) / STACK_DOC).is_file())
            self.assertEqual(orch.template.name, "static-react")

            # Reload from SQLite
            reloaded_state = ProjectState.load(root)
            self.assertEqual(reloaded_state.data["stack"]["name"], "static-react")
            self.assertEqual(reloaded_state.data["template"]["name"], "static-react")

            # Design & Building task messages include 2a-tech-stack.md
            orch2 = Orchestrator(make_coder(root))
            self.assertIn(STACK_DOC, orch2.task_message(PHASES_BY_KEY["design"]))
            self.assertIn(STACK_DOC, orch2.task_message(PHASES_BY_KEY["building"]))
            self.assertIn("static-react", orch2.task_message(PHASES_BY_KEY["design"]))

            # Decision recorded in project memory
            decisions = orch2.memory.decisions()
            self.assertTrue(any("static-react" in d["text"] for d in decisions))

    def test_changing_stack_marks_design_and_later_phases_stale(self):
        with GitTemporaryDirectory() as root:
            coder = make_coder(root)
            orch = Orchestrator(coder)
            orch.new_project("A web app")
            orch.set_stack("static-react")

            # Advance Idea, Planning, Design, Building to approved/review
            state = orch.state
            for key in ("idea", "planning", "design"):
                state.start(key)
                state.finish(key)
                state.approve(key)
            state.start("building")
            state.finish("building")
            state.save()

            orch.set_stack("fastapi-react", note="Need a database now")
            reloaded = ProjectState.load(root)
            self.assertEqual(reloaded.data["stack"]["name"], "fastapi-react")
            self.assertEqual(reloaded.data["template"]["name"], "fastapi-react")
            self.assertEqual(reloaded.status("design"), "pending")
            self.assertTrue(reloaded.phase_data("design").get("stale"))
            self.assertEqual(reloaded.status("building"), "pending")
            self.assertTrue(reloaded.phase_data("building").get("stale"))
            self.assertEqual(reloaded.status("planning"), "approved")

    def test_other_stack_warns_and_clears_template(self):
        with GitTemporaryDirectory() as root:
            io = MagicMock()
            io.yes = None
            coder = make_coder(root, io)
            orch = Orchestrator(coder)
            orch.new_project("Custom Go service")
            orch.set_stack("other", note="Go + HTMX")

            text = (Path(root) / STACK_DOC).read_text(encoding="utf-8")
            selected, tmpl = stack_advisor.read_stack_choice(text)
            self.assertEqual(selected, "other")
            self.assertIsNone(tmpl)
            self.assertIn("no tested Loom template", text)
            io.tool_warning.assert_called()


class TestTemplatesGenerateAndPass(unittest.TestCase):
    def test_all_builtin_templates_copy_skeleton_cleanly(self):
        for name in ("static-react", "fastapi-react", "python-cli", "ml-pipeline"):
            with tempfile.TemporaryDirectory() as tmp:
                tmpl = load_template(tmp, name)
                written, skipped = copy_skeleton(tmpl, tmp)
                self.assertTrue(written, f"{name} wrote no files")
                self.assertEqual(skipped, [])
                if name == "python-cli":
                    res = subprocess.run(
                        [sys.executable, "-m", "pytest", "-q"],
                        cwd=tmp,
                        capture_output=True,
                        text=True,
                        timeout=60,
                    )
                    self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                elif name == "ml-pipeline":
                    res = subprocess.run(
                        [sys.executable, "-m", "pytest", "-q"],
                        cwd=tmp,
                        capture_output=True,
                        text=True,
                        timeout=60,
                    )
                    output = res.stdout + res.stderr
                    # Skip cleanly if optional ML packages aren't installed in this venv
                    missing_ml = any(
                        f"No module named '{pkg}'" in output
                        for pkg in ("sklearn", "pandas", "joblib")
                    )
                    if not missing_ml:
                        self.assertEqual(res.returncode, 0, output)
                elif name == "static-react":
                    self.assertTrue((Path(tmp) / "package.json").is_file())
                    self.assertTrue((Path(tmp) / "src" / "App.test.tsx").is_file())
                    if shutil.which("npm"):
                        # Smoke-check JSON validity without requiring network install
                        pkg = json.loads((Path(tmp) / "package.json").read_text())
                        self.assertIn("build", pkg["scripts"])
                        self.assertIn("test", pkg["scripts"])

    def test_empty_stack_set_raises(self):
        with GitTemporaryDirectory() as root:
            orch = Orchestrator(make_coder(root))
            orch.new_project("Idea")
            with self.assertRaises(TransitionError):
                orch.set_stack("   ")

    def test_custom_stack_set_works_outside_catalog(self):
        with GitTemporaryDirectory() as root:
            io = MagicMock()
            io.yes = None
            orch = Orchestrator(make_coder(root, io))
            orch.new_project("Mobile habit app")
            orch.set_stack("flutter-sqlite", note="Cross-platform mobile app")
            self.assertEqual(orch.state.data["stack"]["name"], "flutter-sqlite")
            self.assertIsNone(orch.state.data["stack"]["template"])
            text = (Path(root) / STACK_DOC).read_text(encoding="utf-8")
            self.assertIn("**Tested preset:** no", text)
            self.assertIn("Cross-platform mobile app", text)
