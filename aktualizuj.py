"""Automatyczna aktualizacja z GitHuba. Uruchamiana przez start.bat przed startem aplikacji.

- Sprawdza najnowszą wersję (commit) w repozytorium z ustawienia ASYSTENT_REPO (np. kkornak/asystent).
- Jeśli jest nowsza, pobiera ją i podmienia pliki programu.
- NIE rusza: .env (ustawienia i klucze), .venv (pakiety), dane/ (notatki, zadania, logi).
- Działa bez internetu: wtedy po prostu nic nie robi.
- Dla prywatnego repozytorium potrzebny jest GITHUB_TOKEN w .env (token tylko do odczytu).

Kody wyjścia: 0 = bez zmian / pominięto, 10 = zaktualizowano, 11 = zaktualizowano też start.bat.
Używa wyłącznie biblioteki standardowej.
"""
from __future__ import annotations

import io
import json
import shutil
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION_FILE = ROOT / ".wersja"
DEFAULT_REPO = "miloszhax/asystent"
BRANCH = "main"
KEEP = {".env", ".venv", "dane", ".wersja", ".git", "diagnoza.txt"}
SELF_UPDATING = {"start.bat"}  # tych nie da się podmienić w trakcie działania - zapisujemy obok jako .new


def read_env() -> dict:
    env = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def _get(url: str, token: str | None, timeout: float, accept: str = "application/vnd.github+json") -> bytes:
    headers = {"Accept": accept, "User-Agent": "asystent-updater", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
        return r.read()


def latest_sha(repo: str, token: str | None) -> str:
    data = json.loads(_get(f"https://api.github.com/repos/{repo}/commits/{BRANCH}", token, 5))
    return data["sha"]


def download(repo: str, sha: str, token: str | None) -> bytes:
    return _get(f"https://api.github.com/repos/{repo}/zipball/{sha}", token, 120, accept="application/vnd.github+json")


def apply_zip(data: bytes, root: Path = ROOT) -> list[str]:
    """Rozpakowuje archiwum GitHuba (z jednym folderem nadrzędnym) na pliki programu. Zwraca zmienione pliki."""
    changed = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        prefix = names[0].split("/", 1)[0] + "/" if names else ""
        for name in names:
            rel = name[len(prefix):] if name.startswith(prefix) else name
            if not rel or rel.split("/", 1)[0] in KEEP or ".." in Path(rel).parts:
                continue
            content = z.read(name)
            target = root / rel
            if rel in SELF_UPDATING:
                if target.exists() and target.read_bytes() == content:
                    continue
                target = root / (rel + ".new")
            elif target.exists() and target.read_bytes() == content:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_bytes(content)
            tmp.replace(target)
            changed.append(rel)
    # usuwamy stare skompilowane pliki, żeby nie mieszały się wersje
    for cache in root.glob("**/__pycache__"):
        if ".venv" not in cache.parts:
            shutil.rmtree(cache, ignore_errors=True)
    return changed


def main() -> int:
    try:  # pomiar czasu startu (plik może jeszcze nie istnieć przed pierwszą aktualizacją)
        sys.path.insert(0, str(ROOT))
        from asystent import czasy

        czasy.mark_start()
        stoper = czasy.Stoper("aktualizacja")
    except Exception:
        stoper = None
    code = _main()
    if stoper:
        stoper.zapisz({0: "bez zmian", 10: "zaktualizowano", 11: "zaktualizowano start.bat"}.get(code, str(code)))
    return code


def _main() -> int:
    env = read_env()
    if env.get("ASYSTENT_AKTUALIZACJE", "1").lower() in ("0", "nie", "false", "off"):
        return 0
    repo = env.get("ASYSTENT_REPO") or DEFAULT_REPO
    if not repo:
        return 0
    token = env.get("GITHUB_TOKEN") or None
    try:
        sha = latest_sha(repo, token)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            print(f"Aktualizacje: brak dostępu do {repo} (repozytorium prywatne? sprawdź GITHUB_TOKEN w .env).")
        return 0
    except Exception:
        return 0  # brak internetu itp. - uruchamiamy to, co jest
    current = VERSION_FILE.read_text().strip() if VERSION_FILE.exists() else ""
    if sha == current:
        return 0
    print(f"Pobieram aktualizację asystenta ({sha[:7]})...")
    try:
        changed = apply_zip(download(repo, sha, token))
    except Exception as e:
        print(f"Aktualizacja nie powiodła się ({e}) - uruchamiam obecną wersję.")
        return 0
    VERSION_FILE.write_text(sha)
    print(f"Zaktualizowano ({len(changed)} plików).")
    return 11 if any(c in SELF_UPDATING for c in changed) else 10


if __name__ == "__main__":
    sys.exit(main())
