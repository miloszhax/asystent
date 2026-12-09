"""Testy bez klucza API i bez ekranu: pętla agenta na podstawionym kliencie, harmonogram, klawisze."""
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

os.environ["ASYSTENT_DATA_DIR"] = tempfile.mkdtemp()
os.environ["ASYSTENT_STEROWANIE_KOMPUTEREM"] = "0"
os.environ["ASYSTENT_DOSTAWCA"] = "claude"
os.environ.setdefault("ANTHROPIC_API_KEY", "test")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anthropic.types.beta import BetaMessage  # noqa: E402

from asystent import agent as agent_mod, scheduler  # noqa: E402
from asystent.computer import parse_combo  # noqa: E402


def msg(content, stop="tool_use"):
    return BetaMessage.model_validate({
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "content": content, "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    })


class FakeUI:
    def __init__(self, answer=True):
        self.logs, self.answer = [], answer

    def log(self, text, kind="info"):
        self.logs.append((kind, text))

    def confirm(self, action, reason):
        return self.answer

    def confirm_actions(self, d):
        return self.answer


class FakeComputer:
    img_w, img_h = 1920, 1080

    def __init__(self):
        self.calls = []

    def run(self, name, inp):
        self.calls.append((name, inp))
        if name == "left_click" and inp.get("coordinate") == [9999, 9999]:
            raise RuntimeError("poza ekranem")
        if name == "screenshot":
            return [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}}]
        return "OK"


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.beta = self
        self.messages = self

    def create(self, **kw):
        self.requests.append({**kw, "messages": list(kw["messages"])})
        return self.responses.pop(0)


def make_agent(responses, ui=None):
    a = agent_mod.Agent(ui or FakeUI())
    a.client = FakeClient(responses)
    a.computer = FakeComputer()
    a.tools = a._build_tools()
    return a


def test_computer_batch_halts_after_failure_and_echoes_toolset():
    r1 = msg([
        {"type": "text", "text": "Klikam."},
        {"type": "tool_use", "id": "t1", "name": "screenshot", "input": {}, "toolset_name": "computer"},
        {"type": "tool_use", "id": "t2", "name": "left_click", "input": {"coordinate": [9999, 9999]}, "toolset_name": "computer"},
        {"type": "tool_use", "id": "t3", "name": "type", "input": {"text": "zażółć"}, "toolset_name": "computer"},
    ])
    r2 = msg([{"type": "text", "text": "Gotowe."}], stop="end_turn")
    a = make_agent([r1, r2])
    out = a.run("zrób coś")
    assert out == "Gotowe."
    results = a.messages[2]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2", "t3"]
    assert all(r["toolset_name"] == "computer" for r in results)
    assert results[0]["content"][0]["type"] == "image"
    assert results[1]["is_error"] and "poza ekranem" in results[1]["content"]
    assert results[2]["content"] == agent_mod.COMPUTER_HALT_TEXT
    assert [c[0] for c in a.computer.calls] == ["screenshot", "left_click"]
    req = a.client.requests[0]
    assert {"type": "computer_toolset_20260801"} in req["tools"]
    assert req["thinking"] == {"type": "adaptive"}
    assert req["fallbacks"] == "default"
    # historia tylko dopisywana: druga prośba zaczyna się od pierwszej
    assert a.client.requests[1]["messages"][:1] == a.client.requests[0]["messages"]


def test_confirmation_denied_unattended():
    r1 = msg([{"type": "tool_use", "id": "c1", "name": "request_confirmation",
               "input": {"action": "Wyślę maila", "reason": "test"}}])
    r2 = msg([{"type": "text", "text": "Nie wysłałem."}], stop="end_turn")
    a = make_agent([r1, r2])
    a.unattended = True
    a.run("wyślij maila")
    res = a.messages[2]["content"][0]
    assert res["content"].startswith("NIE") and "toolset_name" not in res


def test_supervision_mode_denies_batch():
    agent_mod.config.CONFIRM_ALL_ACTIONS = True
    try:
        r1 = msg([{"type": "tool_use", "id": "t1", "name": "left_click", "input": {"coordinate": [1, 1]},
                   "toolset_name": "computer"}])
        r2 = msg([{"type": "text", "text": "OK, nie klikam."}], stop="end_turn")
        a = make_agent([r1, r2], FakeUI(answer=False))
        a.run("kliknij")
        assert a.computer.calls == []
        assert a.messages[2]["content"][0]["is_error"]
    finally:
        agent_mod.config.CONFIRM_ALL_ACTIONS = False


def test_stop_closes_history():
    r1 = msg([{"type": "tool_use", "id": "t1", "name": "wait", "input": {"duration": 1}, "toolset_name": "computer"}])
    a = make_agent([r1])
    orig = a._execute

    def ex(tu):
        a.stop_event.set()
        return orig(tu)

    a._execute = ex
    a.run("czekaj")
    roles = [m["role"] for m in a.messages]
    assert roles == ["user", "assistant", "user", "assistant"]


def test_pause_turn_continues():
    r1 = msg([{"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "kurs euro"}}], stop="pause_turn")
    r2 = msg([{"type": "text", "text": "4,25 zł"}], stop="end_turn")
    a = make_agent([r1, r2])
    assert a.run("kurs euro") == "4,25 zł"
    assert len(a.client.requests) == 2


def test_schedule_tool_and_tick():
    from asystent.tools import run_custom_tool

    text, err = run_custom_tool("schedule_task", {"title": "Euro", "prompt": "sprawdź kurs", "kind": "daily",
                                                   "time": "08:00"}, lambda a, b: True)
    assert not err and "codziennie o 08:00" in text
    tasks = scheduler.load_tasks()
    ran = []
    s = scheduler.Scheduler(ran.append, lambda: False)
    nxt = datetime.fromisoformat(tasks[0]["next_run"])
    s.tick(nxt)
    assert ran and ran[0]["id"] == tasks[0]["id"]
    assert datetime.fromisoformat(scheduler.load_tasks()[0]["next_run"]) > nxt
    t = scheduler.add_task("x", "interval", minutes=5)
    assert scheduler.delete_task(t["id"])


def test_keys():
    assert parse_combo("ctrl+shift+Return") == ["ctrl", "shift", "enter"]
    assert parse_combo("super") == ["win"]
    assert parse_combo("alt+Tab") == ["alt", "tab"]
    assert parse_combo("Page_Down") == ["pagedown"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("OK", name)
