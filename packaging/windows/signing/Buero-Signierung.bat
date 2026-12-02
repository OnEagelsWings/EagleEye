@echo off
rem EagleEye - neuestes Setup aus GitHub holen und mit dem Buero-Zertifikat signieren (Doppelklick).
rem Beim ersten Mal wird das Buero-Zertifikat auf diesem Rechner erzeugt; der Schluessel verlaesst ihn nie.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Buero-Release-signieren.ps1" %*
echo.
pause
