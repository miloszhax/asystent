@echo off
cd /d "%~dp0"
echo Tworze skrot "Asystent" na pulpicie...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Asystent.lnk')); $s.TargetPath='%~dp0start.bat'; $s.WorkingDirectory='%~dp0'; $s.WindowStyle=7; if (Test-Path '%~dp0asystent.ico') { $s.IconLocation='%~dp0asystent.ico,0' }; $s.Save(); Write-Output ('Gotowe: ' + (Join-Path $d 'Asystent.lnk'))"
if errorlevel 1 (
  echo Nie udalo sie utworzyc skrotu.
) else (
  if not exist dane mkdir dane
  echo ok> dane\.skrot_na_pulpicie
)
echo.
pause
