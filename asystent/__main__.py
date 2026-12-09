"""Uruchamianie:
  python -m asystent                 - okno aplikacji (domyślnie)
  python -m asystent --konsola       - rozmowa w konsoli (bez okna)
  python -m asystent --zadanie "..." - jednorazowe zadanie bez nadzoru (np. z Harmonogramu zadań Windows)
"""
import argparse
import sys
from datetime import datetime


class ConsoleUI:
    def __init__(self, interactive: bool):
        self.interactive = interactive

    def log(self, text, kind="info"):
        prefix = {"assistant": "Asystent: ", "error": "[BŁĄD] ", "action": "  · "}.get(kind, "")
        print(prefix + text.strip(), flush=True)

    def confirm(self, action, reason):
        if not self.interactive:
            return False
        ans = input(f"\n⚠ {action}\nPowód: {reason}\nZgoda? [t/N]: ").strip().lower()
        return ans in ("t", "tak", "y", "yes")

    def confirm_actions(self, descriptions):
        return self.confirm("Wykonam:\n" + "\n".join(descriptions), "tryb nadzoru")


def main():
    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="asystent")
    p.add_argument("--konsola", action="store_true", help="rozmowa w konsoli")
    p.add_argument("--zadanie", help="wykonaj jedno polecenie bez nadzoru i zakończ")
    p.add_argument("--pozwol-ryzykowne", action="store_true",
                   help="w trybie --zadanie zgadzaj się na akcje wymagające zgody")
    args = p.parse_args()

    if args.zadanie:
        from . import config
        from .local_agent import create_agent

        agent = create_agent(ConsoleUI(False), unattended=True, allow_risky=args.pozwol_ryzykowne)
        reply = agent.run(args.zadanie)
        path = config.LOG_DIR / f"{datetime.now():%Y-%m-%d_%H%M}_zadanie.md"
        path.write_text(f"Polecenie: {args.zadanie}\n\n{reply}\n", encoding="utf-8")
        print(f"\nWynik zapisany: {path}")
        return
    if args.konsola:
        from .local_agent import create_agent

        agent = create_agent(ConsoleUI(True))
        print("Asystent (konsola). 'nowa' = nowa rozmowa, 'koniec' = wyjście, Ctrl+C = zatrzymaj.")
        while True:
            try:
                text = input("\nTy: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if text.lower() in ("koniec", "exit", "quit"):
                break
            if text.lower() == "nowa":
                agent.reset()
                continue
            if text:
                try:
                    agent.run(text)
                except KeyboardInterrupt:
                    agent.stop()
        return
    from .gui import App

    App().run()


def _report_crash() -> None:
    """Zapisuje błąd startu do pliku i pokazuje okienko - żeby aplikacja nigdy nie znikała bez słowa."""
    import traceback
    from pathlib import Path

    tb = traceback.format_exc()
    base = Path(__file__).resolve().parent.parent
    log_dir = base / "dane" / "logi"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        path = log_dir / "blad_startu.txt"
        path.write_text(f"{datetime.now():%Y-%m-%d %H:%M:%S}\n{tb}", encoding="utf-8")
    except Exception:
        path = None
    print(tb, file=sys.stderr)
    last = tb.strip().splitlines()[-1] if tb.strip() else "nieznany błąd"
    hint = ""
    if "ModuleNotFoundError" in last or "ImportError" in last:
        hint = "\n\nBrakuje pakietu. Uruchom ponownie start.bat - doinstaluje brakujące pakiety."
    msg = f"Asystent nie mógł się uruchomić:\n\n{last}{hint}"
    if path:
        msg += f"\n\nSzczegóły zapisano w:\n{path}\n(wyślij ten plik, jeśli potrzebujesz pomocy)"
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, msg, "Asystent - błąd", 0x10)
        else:
            print(msg, file=sys.stderr)
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    except (SystemExit, KeyboardInterrupt):
        raise
    except BaseException:
        _report_crash()
        sys.exit(1)
