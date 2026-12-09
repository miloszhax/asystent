@echo off
chcp 65001 >nul
cd /d "%~dp0"
set OUT=diagnoza.txt
echo Zbieram informacje, chwileczke...
> "%OUT%" echo ===== DIAGNOZA ASYSTENTA %DATE% %TIME% =====
>>"%OUT%" echo Folder: %CD%
>>"%OUT%" ver
>>"%OUT%" echo.
>>"%OUT%" echo ===== Python w systemie =====
>>"%OUT%" 2>&1 where python
>>"%OUT%" 2>&1 py -0p
>>"%OUT%" 2>&1 python --version
>>"%OUT%" echo.
>>"%OUT%" echo ===== Srodowisko .venv =====
if exist ".venv\Scripts\python.exe" (
  >>"%OUT%" 2>&1 ".venv\Scripts\python.exe" --version
  >>"%OUT%" 2>&1 ".venv\Scripts\python.exe" -m pip list --disable-pip-version-check
) else (
  >>"%OUT%" echo BRAK .venv\Scripts\python.exe
)
>>"%OUT%" echo.
>>"%OUT%" echo ===== Ollama =====
>>"%OUT%" 2>&1 where ollama
if exist ".venv\Scripts\python.exe" >>"%OUT%" 2>&1 ".venv\Scripts\python.exe" -c "import przygotuj as p; print('Znaleziona Ollama:', p.find_ollama_exe())"
>>"%OUT%" 2>&1 ollama --version
>>"%OUT%" 2>&1 ollama list
>>"%OUT%" 2>&1 curl -s -m 5 http://localhost:11434/api/version
>>"%OUT%" echo.
>>"%OUT%" 2>&1 curl -s -m 5 http://localhost:11434/api/tags
>>"%OUT%" echo.
>>"%OUT%" echo.
>>"%OUT%" echo ===== Ustawienia .env (bez kluczy) =====
if exist ".env" (
  >>"%OUT%" 2>&1 findstr /v /i "KEY" .env
) else (
  >>"%OUT%" echo BRAK pliku .env
)
>>"%OUT%" echo.
>>"%OUT%" echo ===== Test importu aplikacji =====
if exist ".venv\Scripts\python.exe" (
  >>"%OUT%" 2>&1 ".venv\Scripts\python.exe" -c "import asystent.config as c, asystent.gui, asystent.local_agent; print('Import OK, dostawca:', c.PROVIDER, 'model:', c.MODEL)"
)
>>"%OUT%" echo.
>>"%OUT%" echo ===== Ostatni blad startu =====
if exist "dane\logi\blad_startu.txt" (
  >>"%OUT%" type "dane\logi\blad_startu.txt"
) else (
  >>"%OUT%" echo brak
)
>>"%OUT%" echo.
>>"%OUT%" echo ===== Bledy w trakcie dzialania =====
if exist "dane\logi\bledy.txt" (
  >>"%OUT%" type "dane\logi\bledy.txt"
) else (
  >>"%OUT%" echo brak
)
echo Gotowe. Otwieram plik %OUT% - wyslij go (albo zrob zrzut ekranu).
start "" notepad "%OUT%"
