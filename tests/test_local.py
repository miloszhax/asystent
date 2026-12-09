"""Testy darmowego silnika (Ollama/Gemini) na podstawionym kliencie OpenAI - bez sieci i ekranu."""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["ASYSTENT_DATA_DIR"] = tempfile.mkdtemp()
os.environ["ASYSTENT_STEROWANIE_KOMPUTEREM"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402
from openai import OpenAI  # noqa: E402
from openai.types.chat import ChatCompletion  # noqa: E402

from asystent import local_agent as L  # noqa: E402


def completion(content=None, calls=None):
    msg = {"role": "assistant", "content": content}
    if calls:
        msg["tool_calls"] = [{"id": f"c{i}", "type": "function",
                              "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(calls)]
    return {"id": "x", "object": "chat.completion", "created": 0, "model": "qwen3-vl:8b",
            "choices": [{"index": 0, "finish_reason": "tool_calls" if calls else "stop", "message": msg}]}


class FakeUI:
    def __init__(self, answer=True):
        self.logs, self.answer = [], answer

    def log(self, t, k="info"):
        self.logs.append((k, t))

    def confirm(self, a, r):
        return self.answer

    def confirm_actions(self, d):
        return self.answer


class FakeComputer:
    screen_w, screen_h, img_w, img_h, scale = 2560, 1440, 1920, 1080, 0.75

    def __init__(self):
        self.calls = []

    def _grab(self, region=None):
        from PIL import Image
        return Image.new("RGB", (self.screen_w, self.screen_h), "white")

    def run(self, name, inp):
        self.calls.append((name, inp))
        return "OK"


def make(responses, ui=None):
    bodies = []
    queue = list(responses)

    def handler(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json=queue.pop(0))

    client = OpenAI(base_url="http://localhost:11434/v1", api_key="ollama",
                    http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    a = L.LocalAgent(ui or FakeUI(), client=client)
    a.computer = FakeComputer()
    a.tools = [L._fn(t) for t in L.SCREEN_TOOLS + L.WEB_TOOLS + L.CUSTOM_TOOLS]
    return a, bodies


def test_screenshot_then_click_element_and_point():
    a, bodies = make([
        completion(calls=[("screenshot", {})]),
        completion(calls=[("click", {"element": 1}), ("click", {"x": 500, "y": 500, "button": "double"})]),
        completion("Kliknąłem."),
    ])
    a.elements = []
    orig = L.list_elements
    L.list_elements = lambda w, h: [{"id": 1, "name": "OK", "type": "Button", "rect": (100, 100, 200, 140)}]
    try:
        assert a.run("kliknij OK") == "Kliknąłem."
    finally:
        L.list_elements = orig
    c = a.computer.calls
    assert c[0] == ("left_click", {"coordinate": [150 * 0.75, 120 * 0.75]})
    assert c[1] == ("double_click", {"coordinate": [960.0, 540.0]})
    # zrzut trafił do modelu jako obraz w wiadomości użytkownika, lista elementów w wyniku narzędzia
    second = bodies[1]["messages"]
    assert any(m["role"] == "tool" and '1: Button "OK"' in m["content"] for m in second)
    assert second[-1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    # przy kolejnym zrzucie stary obraz jest usuwany - tu został tylko jeden
    third = bodies[2]["messages"]
    assert sum(isinstance(m["content"], list) for m in third) == 1
    assert bodies[0]["tools"][0]["function"]["name"] == "screenshot"


def test_bad_json_and_unknown_element():
    a, bodies = make([
        {**completion(calls=[("click", {"element": 99})])},
        completion("Nie znalazłem."),
    ])
    a.run("kliknij")
    tool = [m for m in bodies[1]["messages"] if m["role"] == "tool"][0]
    assert "Nie ma elementu" in tool["content"]


def test_confirmation_and_search(monkeypatch=None):
    L.web_search = lambda q: "1. Kurs EUR 4,25"
    a, bodies = make([
        completion(calls=[("web_search", {"query": "kurs euro"}),
                          ("request_confirmation", {"action": "Wyślę maila", "reason": "test"})]),
        completion("Kurs 4,25."),
    ], FakeUI(answer=False))
    assert a.run("kurs") == "Kurs 4,25."
    tools = [m["content"] for m in bodies[1]["messages"] if m["role"] == "tool"]
    assert tools[0].startswith("1. Kurs") and tools[1].startswith("NIE")


def test_supervision_denies():
    L.config.CONFIRM_ALL_ACTIONS = True
    try:
        a, bodies = make([completion(calls=[("press_keys", {"keys": "win"})]), completion("OK.")], FakeUI(False))
        a.run("start")
        assert a.computer.calls == []
    finally:
        L.config.CONFIRM_ALL_ACTIONS = False


def test_connection_error_rolls_back():
    def handler(req):
        raise httpx.ConnectError("nope")

    client = OpenAI(base_url="http://localhost:11434/v1", api_key="x", max_retries=0,
                    http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    ui = FakeUI()
    a = L.LocalAgent(ui, client=client)
    a.run("hej")
    assert len(a.messages) == 1 and any("Ollam" in t for k, t in ui.logs)


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("OK", n)
