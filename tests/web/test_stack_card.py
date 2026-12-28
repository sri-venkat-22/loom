import threading
import unittest

from fastapi.testclient import TestClient

from loom import stack_advisor
from loom.phases import STACK_DOC
from loom.utils import GitTemporaryDirectory
from loom.web.backend.app import create_app
from loom.web.backend.session import WebSession
from loom.web.backend.webio import WebIO


class TestStackCardWeb(unittest.TestCase):
    def test_stack_ask_emits_card_and_returns_selected_stack(self):
        session = WebSession(interrupt=lambda: None)
        session.started = True
        io = WebIO(pretty=False, session=session)

        catalog = stack_advisor.load_catalog()
        candidates, dropped = stack_advisor.filter_stacks(
            catalog, {"app_type": "web-static", "persistence": "no"}
        )
        ranking = stack_advisor.fallback_ranking(
            candidates, {"app_type": "web-static", "priority": "speed"}
        )

        result = []

        def ask_thread():
            result.append(stack_advisor.ask_stack_choice(io, ranking, dropped))

        thread = threading.Thread(target=ask_thread)
        thread.start()

        # Wait for the ask event to be recorded
        ask_msg = None
        for _ in range(100):
            asks = [m for m in session.history if m["type"] == "ask"]
            if asks:
                ask_msg = asks[0]
                break
            threading.Event().wait(0.02)

        self.assertIsNotNone(ask_msg)
        self.assertEqual(ask_msg["kind"], "stack")
        self.assertEqual(ask_msg["stack"]["recommendation"], "static-react")
        self.assertTrue(any(c["value"] == "other" for c in ask_msg["choices"]))

        choice_value = ask_msg["choices"][0]["value"]
        session.answer(ask_msg["ask_id"], choice_value)
        thread.join(5)
        self.assertEqual(result, ["static-react"])

    def test_api_serves_saved_stack_document(self):
        with GitTemporaryDirectory() as root:
            session = WebSession(interrupt=lambda: None)
            io = WebIO(pretty=False, session=session)
            io.root = root
            stack_advisor.write_stack_doc(
                root,
                "# Tech Stack Decision\n\n**Selected stack:** `static-react`\n",
            )
            client = TestClient(
                create_app(session, allowed_hosts=["localhost"], io=io),
                base_url="http://localhost",
            )
            resp = client.get(f"/api/file?path={STACK_DOC}")
            self.assertEqual(resp.status_code, 200)
            self.assertIn("static-react", resp.json()["text"])

    def test_other_stack_inline_note_passes_through_web_prompt(self):
        session = WebSession(interrupt=lambda: None)
        session.started = True
        io = WebIO(pretty=False, session=session)

        catalog = stack_advisor.load_catalog()
        candidates, dropped = stack_advisor.filter_stacks(catalog, {"app_type": "web-static"})
        ranking = stack_advisor.fallback_ranking(candidates, {"app_type": "web-static"})

        result = []

        def ask_thread():
            result.append(stack_advisor.ask_stack_choice(io, ranking, dropped))

        thread = threading.Thread(target=ask_thread)
        thread.start()

        ask_msg = None
        for _ in range(100):
            asks = [m for m in session.history if m["type"] == "ask"]
            if asks:
                ask_msg = asks[0]
                break
            threading.Event().wait(0.02)

        self.assertIsNotNone(ask_msg)
        session.answer(ask_msg["ask_id"], "other\nGo + HTMX")
        thread.join(5)
        self.assertEqual(result, ["other"])
        self.assertEqual(io.stack_note, "Go + HTMX")
