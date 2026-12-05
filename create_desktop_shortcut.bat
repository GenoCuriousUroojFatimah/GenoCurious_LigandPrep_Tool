@echo off
REM Puts a "GenoCurious Ligand Prep Tool" shortcut with the app icon on your Desktop.
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath(Desktop)+\GenoCurious Ligand Prep Tool.lnk); $s.TargetPath=%~dp0run_app.bat; $s.WorkingDirectory=%~dp0; $s.IconLocation=%~dp0assets\icon.ico; $s.WindowStyle=7; $s.Save()"
echo Done. Look for "GenoCurious Ligand Prep Tool" on your Desktop.
pause
