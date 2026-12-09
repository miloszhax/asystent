@echo off
chcp 65001 >nul
title Asystent
cd /d "%~dp0"
if exist "start.bat.new" ( move /y "start.bat.new" "start.bat" >nul & start "" cmd /c "%~f0" & exit /b )
echo ==========================================
echo   ASYSTENT - uruchamianie
echo ==========================================
echo.

rem ---- 1. Srodowisko Pythona (.venv) ----
if exist ".venv\Scripts\python.exe" goto venv_ok
echo [1/3] Tworze srodowisko Pythona (tylko za pierwszym razem)...
set PYEXE=
for %%v in (3.12 3.11 3.13 3.10) do (
  if not defined PYEXE (
    py -%%v --version >nul 2>nul && set PYEXE=py -%%v
  )
)
if not defined PYEXE (
  py -3 --version >nul 2>nul && set PYEXE=py -3
)
if not defined PYEXE (
  python --version >nul 2>nul && set PYEXE=python
)
if not defined PYEXE (
  echo.
  echo BLAD: nie znalazlem Pythona.
  echo Zainstaluj Pythona 3.12 ze strony https://www.python.org/downloads/
  echo i przy instalacji zaznacz "Add python.exe to PATH". Potem uruchom start.bat ponownie.
  start "" https://www.python.org/downloads/
  goto fail
)
echo Uzywam: %PYEXE%
%PYEXE% -m venv .venv
if errorlevel 1 (
  echo BLAD: nie udalo sie utworzyc srodowiska .venv.
  goto fail
)
:venv_ok

rem ---- Aktualizacja z internetu (nie rusza .env, .venv ani dane) ----
".venv\Scripts\python.exe" aktualizuj.py
if errorlevel 11 ( move /y "start.bat.new" "start.bat" >nul & start "" cmd /c "%~f0" & exit /b )

rem ---- 2. Pakiety, ustawienia, Ollama i model ----
echo [2/3] Sprawdzam pakiety i model AI...
".venv\Scripts\python.exe" przygotuj.py
if errorlevel 1 goto fail

rem ---- 3. Start aplikacji ----
echo.
echo [3/3] Uruchamiam asystenta. To czarne okno mozesz zminimalizowac,
echo       ale go NIE zamykaj - zamknie tez asystenta.
echo.
".venv\Scripts\python.exe" -m asystent
if errorlevel 1 (
  echo.
  echo Asystent zakonczyl sie bledem. Szczegoly: dane\logi\blad_startu.txt
  echo Jesli nie wiesz, co dalej - uruchom diagnoza.bat i wyslij plik diagnoza.txt.
  goto fail
)
exit /b 0

:fail
rem okno moglo byc zminimalizowane (skrot na pulpicie) - pokazujemy komunikat
powershell -NoProfile -Command "Add-Type -AssemblyName System.Windows.Forms; [void][System.Windows.Forms.MessageBox]::Show('Asystent nie wystartowal. Szczegoly sa w czarnym oknie na pasku zadan.','Asystent')" >nul 2>nul
echo.
echo Nacisnij dowolny klawisz, aby zamknac to okno...
pause >nul
exit /b 1
