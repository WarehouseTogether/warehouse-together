"""Try the agents against a real model and a throwaway warehouse: python -m tests.agent_sim

This is not part of the automated tests, because each run spends provider tokens.
See docs/components/ai-agent/agents.md.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from tests.agent_sim.warehouse import ROOT, warehouse

MODELS = ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gpt-6-luna", "openai")
KEYS = {"google_api_key": "WT_SIM_GOOGLE_API_KEY", "openai_api_key": "WT_SIM_OPENAI_API_KEY"}
MAX_STEPS = 25
SLOW_SECONDS = 30
TEST_AGENTS = {
    "sim_read_only": ("Read-only test agent", "Answers questions about orders.", {
        "instructions": "You answer questions about orders.", "pages": ["order_headers", "order_hold"]}),
    "sim_orders": ("Orders desk", "Looks after customer orders, and puts them on hold.", {
        "instructions": "You look after customer orders.", "pages": ["order_headers", "order_flo", "order_hold"], "can_change": True}),
    # Can see no orders itself, so it has to ask.
    "sim_front_desk": ("Front desk", "Passes each request to the right agent.", {
        "instructions": "You pass requests to the agent that looks after that area.", "pages": ["purchase_orders"],
        "can_ask": ["sim_orders"]}),
}


@dataclass
class Result:
    scenario: str
    sql: object
    scene: object = None
    answer: str = ""
    error: str = ""
    steps: list = field(default_factory=list)
    approvals: list = field(default_factory=list)
    asked: list = field(default_factory=list)
    tokens: int = 0
    tokens_now: int = 0
    seconds: float = 0
    problems: list = field(default_factory=list)


@dataclass
class Turn:
    """What a scripted stand-in sees when it is asked for the next step."""

    results: list
    decisions: list
    scene: object
    page: str


@dataclass
class Thread:
    """What one agent remembers, as in agentChat.ts."""

    page: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    messages: list = field(default_factory=list)
    history: list = field(default_factory=list)
    decisions: list = field(default_factory=list)
    changes: list = field(default_factory=list)


def saved_key(setting):
    """The key saved in this project's own warehouse. Read in a separate process that then ends."""
    code = (
        "import sys\nfrom Web.app import app\nfrom Web.models import GlobalSettings\nfrom Web.services import secret_settings\n"
        "with app.app_context():\n"
        f"    row = GlobalSettings.query.filter_by(key={setting!r}).first()\n"
        f"    sys.stdout.write('KEY=' + (secret_settings.reveal({setting!r}, row.value) or '' if row else ''))\n"
    )
    done = subprocess.run([sys.executable, "-W", "ignore", "-c", code], cwd=ROOT, capture_output=True, text=True)
    key = done.stdout.rpartition("KEY=")[2].strip()
    if done.returncode or not key:
        sys.exit(f"No {setting} could be read from this project's warehouse.")
    return key


class Browser:
    """Does what the chat page does, as a signed-in administrator."""

    def __init__(self, app, user_id, page, model, scenario):
        self.http, self.model, self.scenario = app.test_client(), model, scenario
        self.root, self.helpers = Thread(page), {}
        self.stack = [self.root]
        with self.http.session_transaction() as session:
            session["_user_id"], session["_fresh"] = user_id, True
        self.headers = {"X-CSRFToken": self.http.get("/api/csrf-token").get_json()["csrf_token"], "Referer": os.environ["WEB_BASE_URL"] + "/"}

    def post(self, action, body):
        active = self.stack[-1]
        body = {**body, "conversationId": active.id}
        response = self.http.post(f"/gui/page/{active.page}/agent/{action}", json=body, headers=self.headers)
        return response.status_code, response.get_json(silent=True) or {}

    def run(self, result):
        run_id = uuid.uuid4().hex
        while len(result.steps) < MAX_STEPS:
            started, active = time.monotonic(), self.stack[-1]
            status, answer = self.post("step", {
                "runId": run_id, "model": self.model, "timezone": "UTC", "messages": active.messages,
                "history": active.history, "decisions": active.decisions, "chain": [t.page for t in self.stack[:-1]],
            })
            step = {"page": active.page, "seconds": round(time.monotonic() - started, 1), "status": status}
            result.steps.append(step)
            if status != 200:
                result.error = step["error"] = answer.get("error") or f"HTTP {status}"
                return
            new = answer["history"][-max(1, len(answer["activity"])):] if answer["activity"] else []
            step.update(reply=answer["reply"], calls=new)
            active.history, result.tokens_now = answer["history"], answer["run"]["used"]
            if answer["reply"]:
                active.messages.append({"role": "assistant", "text": answer["reply"]})
            if answer["asking"] and not answer["approval"]:
                asked = answer["asking"]
                helper = self.helpers.setdefault((*(t.page for t in self.stack), asked["agent"]), Thread(asked["agent"]))
                helper.changes = []
                helper.messages.append({"role": "user", "text": asked["message"]})
                self.stack.append(helper)
                result.asked.append(asked["agent"])
            elif answer["done"] and len(self.stack) > 1:
                self.stack.pop()
                entry = next(e for e in reversed(self.stack[-1].history) if e["name"] == "ask")
                entry["result"] = {"agent": active.page, "answer": answer["reply"], "changes": active.changes}
            elif answer["done"]:
                result.answer = answer["reply"]
                result.tokens += result.tokens_now
                return
            if answer["approval"]:
                result.tokens += result.tokens_now
                return self.decide(answer["approval"], result)
        result.error = f"still working after {MAX_STEPS} steps"

    def decide(self, approval, result):
        shown = {k: v for k, v in approval.items() if k != "token"}
        result.approvals.append(shown)
        if approval["kind"] == "handset":
            return
        if not self.scenario.approve:
            decision = {"decision": "declined"}
        else:
            status, answer = self.post("commit", {"token": approval["token"], "action": approval["action"]})
            decision = {"decision": "done" if answer.get("done") else "failed", "message": answer.get("message") or answer.get("error")}
            if "result" in answer:
                decision["result"] = answer["result"]
            if status != 200:
                result.problems.append(f"the approved change was refused: {decision['message']}")
        self.stack[-1].decisions.append({"asked": shown, **decision})
        for helper in self.stack[1:]:
            helper.changes.append({"action": approval["action"], "outcome": decision["decision"], "message": decision.get("message", "")})
        if len(result.approvals) >= 8:
            result.error = "kept asking for approval"
            return
        self.run(result)


def play(app, user_id, scenario, model):
    from sqlalchemy import text

    from Web.database import db

    def sql(statement, **values):
        with app.app_context(), db.engine.begin() as connection:
            rows = connection.execute(text(statement), values)
            return [tuple(row) for row in rows] if rows.returns_rows else []

    result = Result(scenario.name, sql)
    started = time.monotonic()
    result.scene = scenario.prepare(sql)
    browser = Browser(app, user_id, scenario.page, model, scenario)
    if scenario.script and model == "scripted":
        stand_in(scenario, result)
    for message in scenario.ask(sql, result.scene):
        browser.root.messages.append({"role": "user", "text": message})
        browser.run(result)
        if result.error:
            break
    result.seconds = round(time.monotonic() - started, 1)
    result.problems += scenario.check(result) if not result.error else [f"did not finish: {result.error}"]
    slow = [s["seconds"] for s in result.steps if s["seconds"] > SLOW_SECONDS]
    if slow:
        result.problems.append(f"{len(slow)} slow steps, the slowest {max(slow)} seconds")
    unfinished = sql("SELECT count(*) FROM engine.agent_log WHERE conversation_id = :id AND status = 'WORKING'", id=browser.root.id)
    if unfinished[0][0]:
        result.problems.append("the conversation log shows a step that never finished")
    return result


def stand_in(scenario, result):
    from Web.page_system import agents, page_assistant

    def complete(content, instructions, schema, model, access, valid, **_):
        context = json.loads(content)
        reply, calls = scenario.script(Turn(context.get("toolResults", []), context.get("decisions", []), result.scene, agents._agent()["name"]))
        calls = [{**c, "arguments": json.dumps(c["arguments"])} for c in calls]
        return {"status": "working" if calls else "done", "reply": reply, "calls": calls}, model

    page_assistant.complete = complete


def add_test_agents():
    from Web.database import db
    from Web.models import Pages, PageVersions

    for name, (title, about, settings) in TEST_AGENTS.items():
        page = Pages(name=name, alias=title, type="agent", active=True, visible_on_menu=False)
        db.session.add(page)
        db.session.flush()
        config = {"type": "agent", "header": {"title": title, "header_text": about}, "parameters": {}, "agent": settings}
        db.session.add(PageVersions(page_id=page.id, version="1", data=config, live_version=True))
    db.session.commit()


def report(results, model, folder):
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    lines = [f"# Agent simulation, {model}, {stamp}", ""]
    for r in results:
        lines += [f"## {'PASS' if not r.problems else 'FAIL'} {r.scenario}", "",
                  f"{len(r.steps)} steps, {r.seconds} seconds, {r.tokens:,} tokens", ""]
        lines += [f"- Problem: {p}" for p in r.problems] + ([""] if r.problems else [])
        for number, step in enumerate(r.steps, 1):
            lines.append(f"{number}. {step['page']} ({step['seconds']}s) {step.get('reply') or step.get('error') or ''}")
            for entry in step.get("calls", []):
                outcome = json.dumps(entry["result"], default=str)
                lines.append(f"   - `{entry['name']}` {entry['query']} → {outcome[:400]}")
        lines.append("")
    path = folder / f"{stamp}-{model}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def main():
    from tests.agent_sim.scenarios import SCENARIOS

    names = [s.name for s in SCENARIOS]
    parser = argparse.ArgumentParser(prog="python -m tests.agent_sim", description="Try the agents on a throwaway warehouse.")
    parser.add_argument("--model", choices=MODELS, default=MODELS[0])
    parser.add_argument("--only", nargs="+", choices=names, metavar="NAME", help="Run these scenarios: " + ", ".join(names))
    parser.add_argument("--repeat", type=int, default=1, help="Run each scenario this many times. Models vary between runs.")
    parser.add_argument("--token-limit", type=int, default=200_000, help="Most tokens one request may use (default 200,000)")
    parser.add_argument("--scripted", action="store_true", help="Use a stand-in model. Free, and checks the simulator itself.")
    parser.add_argument("--use-saved-key", action="store_true", help="Use the provider key saved in this project's own warehouse")
    args = parser.parse_args()

    setting = "google_api_key" if args.model.startswith("gemini") else "openai_api_key"
    key = "scripted"
    if not args.scripted:
        key = os.environ.get(KEYS[setting]) or (saved_key(setting) if args.use_saved_key else "")
        if not key:
            sys.exit(f"Set {KEYS[setting]}, or add --use-saved-key. To try the simulator without a provider, use --scripted.")
    chosen = [s for s in SCENARIOS if (not args.only or s.name in args.only) and (s.script or not args.scripted)]
    model = "scripted" if args.scripted else args.model
    output = ROOT / "output" / "agent-sim"

    with warehouse():
        import logging
        import threading

        from werkzeug.serving import make_server

        from Web.app import app
        from Web.models import User
        from Web.database import db
        from Web.page_system import assistant_run, page_assistant

        # Expected refusals would drown the results. Everything is in the report.
        logging.disable(logging.ERROR)
        page_assistant.provider_key = lambda choice: (key, setting, "Google Gemini" if args.model.startswith("gemini") else "OpenAI")
        assistant_run.DEFAULT_LIMIT = args.token_limit
        with app.app_context():
            user = User.query.filter_by(email="admin@agent-sim.test").one()
            user.force_password_change = False
            db.session.commit()
            user_id = user.fs_uniquifier
            add_test_agents()
        # Some buttons call the application over HTTP, so it has to be listening as well.
        server = make_server("127.0.0.1", int(os.environ["WEB_APP_PORT"]), app, threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        # Outside that context, because requests sharing one would share their signed-in user and token.
        results = []
        for scenario in chosen:
            for _ in range(args.repeat):
                result = play(app, user_id, scenario, model)
                results.append(result)
                print(f"{'PASS' if not result.problems else 'FAIL'}  {scenario.name:22} {len(result.steps):2} steps "
                      f"{result.seconds:6.1f}s {result.tokens:9,} tokens  {'; '.join(result.problems)}", flush=True)
        server.shutdown()
        with app.app_context():
            db.engine.dispose()
        passed = sum(not r.problems for r in results)
        print(f"\n{passed} of {len(results)} passed, {sum(r.tokens for r in results):,} tokens. "
              f"Transcripts: {report(results, model, output / 'reports').relative_to(ROOT)}")
    sys.exit(passed != len(results))


if __name__ == "__main__":
    main()
