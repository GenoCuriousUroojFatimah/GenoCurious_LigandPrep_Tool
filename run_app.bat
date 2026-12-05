@echo off
REM Opens the GenoCurious Ligand Prep Tool window (no black console window).
cd /d "%~dp0"
where pythonw >nul 2>nul && (start "" pythonw ligprep_gui.py & exit /b)
where pyw >nul 2>nul && (start "" pyw ligprep_gui.py & exit /b)
python ligprep_gui.py
pause
