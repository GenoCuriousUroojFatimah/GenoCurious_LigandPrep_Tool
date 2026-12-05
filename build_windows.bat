@echo off
REM Builds "GenoCurious Ligand Prep Tool.exe" into the dist folder (run from this folder).
pip install pyinstaller PySide6
pyinstaller --noconfirm --onefile --windowed ^
  --name "GenoCurious Ligand Prep Tool" ^
  --icon assets\icon.ico ^
  --add-data "prep_ligands.py;." ^
  ligprep_gui.py
echo.
echo Done. Your app is in dist\GenoCurious Ligand Prep Tool.exe
pause
