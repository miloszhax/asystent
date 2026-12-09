"""Testy: dzielenie mowy na wypowiedzi, polecenia głosowe, notatki."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["ASYSTENT_DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from asystent import notes  # noqa: E402
from asystent.tools import run_custom_tool  # noqa: E402
from asystent.voice import SAMPLE_RATE, Segmenter  # noqa: E402

BLOCK = int(SAMPLE_RATE * 0.03)
rng = np.random.default_rng(0)


def blocks(level, seconds):
    return [rng.normal(0, level, BLOCK).astype("float32") for _ in range(int(seconds / 0.03))]


def run(seg, stream):
    out = []
    for b in stream:
        r = seg.feed(b)
        if r is not None:
            out.append(r)
    return out


def test_segmenter_splits_two_utterances_and_ignores_clicks():
    seg = Segmenter()
    stream = (blocks(0.003, 1.0) + blocks(0.1, 1.2) + blocks(0.003, 1.0)   # wypowiedź 1
              + blocks(0.1, 0.06) + blocks(0.003, 1.0)                      # krótkie stuknięcie - pomijamy
              + blocks(0.1, 2.0) + blocks(0.003, 1.0))                      # wypowiedź 2
    out = run(seg, stream)
    assert len(out) == 2
    assert 1.2 <= len(out[0]) / SAMPLE_RATE <= 2.5


def test_segmenter_max_length():
    seg = Segmenter(max_speech=3.0)
    out = run(seg, blocks(0.003, 0.5) + blocks(0.1, 7.0))
    assert len(out) == 2


def test_routes():
    r = notes.route
    assert r("Stop.", False) == ("stop", "")
    assert r("Zanotuj: kupić mleko", False) == ("note", "Kupić mleko")
    assert r("Zacznij dyktowanie", False) == ("dictation_on", "")
    assert r("Ala ma kota.", True) == ("note", "Ala ma kota.")
    assert r("Koniec dyktowania.", True) == ("dictation_off", "")
    assert r("Nowa notatka zakupy", False) == ("new_note", "Zakupy")
    assert r("Jaka będzie pogoda jutro?", False) == ("ask", "Jaka będzie pogoda jutro?")
    assert r("Notatkami zajmę się później", False)[0] == "ask"


def test_notes_files_and_read_tool():
    p = notes.new_note("zakupy")
    notes.append(p, "mleko")
    notes.append(p, "chleb")
    assert notes.read(p) == "mleko chleb"
    p2 = notes.new_note("zakupy")
    assert p2.name == "zakupy (2).md"
    notes.log_conversation("Ty", "cześć")
    assert "cześć" in notes.read(notes.conversation_log_path())
    text, err = run_custom_tool("read_note", {"filename": "zakupy"}, None)
    assert not err and "mleko chleb" in text
    text, err = run_custom_tool("read_note", {}, None)
    assert "zakupy.md" in text


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("OK", n)
