"""Test podmiany plików przez aktualizator (bez internetu)."""
import io
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import aktualizuj  # noqa: E402


def test_apply_zip_keeps_user_files():
    root = Path(tempfile.mkdtemp())
    (root / ".env").write_text("ANTHROPIC_API_KEY=moj")
    (root / "dane").mkdir()
    (root / "dane" / "notatka.md").write_text("moje")
    (root / "start.bat").write_text("stary")
    (root / "asystent").mkdir()
    (root / "asystent" / "gui.py").write_text("stary")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("kkornak-asystent-abc123/asystent/gui.py", "nowy")
        z.writestr("kkornak-asystent-abc123/asystent/nowy.py", "x")
        z.writestr("kkornak-asystent-abc123/start.bat", "nowy start")
        z.writestr("kkornak-asystent-abc123/.env", "ZLE")
        z.writestr("kkornak-asystent-abc123/dane/notatka.md", "ZLE")
        z.writestr("kkornak-asystent-abc123/../poza.txt", "ZLE")
    changed = aktualizuj.apply_zip(buf.getvalue(), root)
    assert (root / "asystent" / "gui.py").read_text() == "nowy"
    assert (root / "asystent" / "nowy.py").exists()
    assert (root / ".env").read_text() == "ANTHROPIC_API_KEY=moj"
    assert (root / "dane" / "notatka.md").read_text() == "moje"
    assert (root / "start.bat").read_text() == "stary"
    assert (root / "start.bat.new").read_text() == "nowy start"
    assert not (root.parent / "poza.txt").exists()
    assert "start.bat" in changed


if __name__ == "__main__":
    test_apply_zip_keeps_user_files()
    print("OK test_apply_zip_keeps_user_files")
