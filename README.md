# GenoCurious Ligand Prep Tool

**by Urooj Fatimah** uroojfatimah74@gmail.com

A light-blue and navy desktop app that turns a big SDF library of compounds into docking-ready
**3D PDB** and **PDBQT** files. It uses **RDKit** and **Meeko** (no Open Babel) and runs the
heavy work inside **WSL**, so you get a normal Windows window with a Linux chemistry engine behind it.

## What it does

For every compound in your SDF the tool:

1. reads the record and picks a name (title line, or a name property such as `Name` / `Drug Name` / `ID`)
2. optionally keeps only the largest fragment (removes salts and counterions)
3. builds 3D coordinates with ETKDGv3 for 2D inputs (3D inputs keep their coordinates)
4. adds hydrogens (no energy minimisation)
5. checks that atoms, bonds and assigned stereocentres did not change
6. writes `sdf/`, `pdb/` and `pdbqt/` files (PDBQT via Meeko, Gasteiger charges)

Each compound runs in its own process with a time limit, so one stubborn molecule cannot freeze a
run of thousands. You can stop and later **resume**.

## Highlights

- Detects the Linux distributions installed in your WSL automatically and shows the release
  (for example *Ubuntu-22.04 - Ubuntu 22.04.3 LTS*). The WSL default is pre-selected.
- **Add Ubuntu / distro...** button installs a new distribution (`wsl --install`) from inside the app.
- One-click **Check environment** and **Set up environment** (creates the conda env with RDKit, scipy, gemmi, numpy and Meeko).
- Live progress bar, speed, ETA, a per-compound results table and a "show only failures" filter.
- Output: `summary.csv`, `failed.csv`, `run_info.txt` plus the three structure folders.

## Requirements

| Where | What |
|-------|------|
| Windows 10/11 | Python 3.9+ and `pip install PySide6` |
| WSL | An installed distribution (Ubuntu recommended) and Miniconda |

The conda environment is built for you by the app. Default name: `ligprep`.

## WSL Download
If you are unable to download WSL then watch this youtube tutorial **https://www.youtube.com/watch?v=gTf32sX9ci0&t=85s**

## Sample data included

The `examples/` folder comes with **two sample files of FDA-approved drugs**, so you can test the
tool straight away without searching for a library. Use one of them as your **Library (SDF)** in
the app (see step 8 below).

## Download from GitHub (no Git needed)

You do **not** need Git or a GitHub account. Choose one way:

**Option A - download everything (easiest)**

1. Open this repository's page on GitHub.
2. Click the green **Code** button, then **Download ZIP**.
3. Open your Downloads folder, right-click the ZIP and choose **Extract All...**
4. Move the extracted folder somewhere simple, for example `C:\GenoCurious-Ligand-Prep-Tool`.

**Option B - download only the files you need**

Open each file on GitHub, click the **Download raw file** icon (top right of the file view), and save
all of them **into the same folder**:

| File | Needed? |
|------|---------|
| `ligprep_gui.py` | **Yes** - the app |
| `prep_ligands.py` | **Yes** - the worker, must sit next to `ligprep_gui.py` |
| `requirements.txt` | Yes - installs PySide6 |
| `examples/` (the two FDA-approved drug files) | Optional - for testing |
| `assets/`, `build_windows.bat` | Optional - only to build a `.exe` |

## Step-by-step install and run on Windows (no Git)

Follow the steps in order. Steps 2 to 4 are done only once.

### 1. Check that WSL and Ubuntu are installed

Open the **Start menu**, type **PowerShell**, right-click it and choose **Run as administrator**. Then run:

```powershell
wsl --install -d Ubuntu
```

Restart Windows if it asks, open **Ubuntu** from the Start menu and create your Linux username and
password. (If you already have Ubuntu, skip this. You can also add one later from inside the app
with **Add Ubuntu / distro...**.)

### 2. Install Miniconda inside Ubuntu

Open **Ubuntu** from the Start menu and run:

```bash
wget https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh
bash Miniconda3-latest-Linux-x86_64.sh
```

Press Enter / type `yes` to accept the defaults. Then close and reopen Ubuntu.

### 3. Install Python on Windows

Download Python 3.9 or newer from <https://www.python.org/downloads/> and run the installer.
**Tick "Add python.exe to PATH"** on the first screen, then click **Install Now**.

### 4. Download and extract the project

Do the "Download from GitHub" section above (Download ZIP and extract it, for example to `C:\GenoCurious-Ligand-Prep-Tool`).

### 5. Open PowerShell in the project folder and install PySide6

1. Open the extracted folder in File Explorer.
2. Click the address bar at the top, type `powershell` and press Enter. A PowerShell window opens in that folder.
3. Run:

```powershell
pip install -r requirements.txt
```

### 6. Start the app

```powershell
python ligprep_gui.py
```

The **GenoCurious Ligand Prep Tool** window opens. For next time, you only need to repeat this step.

### 7. First-time setup inside the app

1. Under **WSL distro**, check that your Ubuntu is selected (click **Refresh** if the list is empty).
2. Click **Set up environment** (needs internet, takes a few minutes). It builds the conda environment with RDKit and Meeko.
It builds the chemistry toolbox the app needs inside your Ubuntu (WSL), once. It never changes anything on Windows itself.
When you click it, the app first asks you to confirm. Then, inside the selected distro, it:
Creates a conda environment called ligprep (the Env name box) with Python 3.11. If an environment with that name already exists, it updates it instead.
Installs the libraries from conda-forge: RDKit, scipy, gemmi, numpy and pip.
Installs Meeko at the version in the Meeko version box (0.8.0) using pip.
Tests that everything imports, then prints "Setup finished, all imports work." in the log.
Requirements: it needs Miniconda already installed in Ubuntu, at the path in Conda base ($HOME/miniconda3). It also needs internet, and it can take several minutes. The log tab shows progress, so wait for the finish message.
When to click it: once, the first time. After that you don't need it again unless you want to update the packages.
Check environment: this is the safe button. It only looks for the ligprep environment and the libraries, and installs nothing. You can click it first to see whether setup is needed, and click it again after setup to confirm.
If it fails with "conda.sh not found", Miniconda isn't installed in Ubuntu yet. Step 2 of the README covers that. 
3. Click **Check environment** and wait for the green all-clear.

### 8. Try the sample FDA-approved drug files

1. Next to **Library (SDF)** click **Browse** and pick one of the files from the `examples` folder.
2. Next to **Output folder** click **Browse** and choose (or create) an empty folder, for example `C:\ligands_out`.
3. Set **Process first N** to `5` for a quick test.
4. Click **Start preparation**.
5. When it finishes, click **Open output folder**. You will find the `sdf`, `pdb` and `pdbqt` folders and `summary.csv`.
6. *1891 FDA approved drugs library* by **Chem Div** and *3199 FDA aaproved drugs library* by **Selleckchem**

### 9. Run your own library

Choose your own SDF as the **Library (SDF)**, set **Process first N** back to `0` (all compounds) and click **Start preparation**. 

### Open the app next time (double-click, no commands)

- Double-click **`run_app.bat`** in the project folder. The app window opens.
- Double-click **`create_desktop_shortcut.bat`** once to get a **GenoCurious Ligand Prep Tool** shortcut with the app icon on your Desktop, then use that.
- Python must be installed (step 3) and `pip install -r requirements.txt` done once (step 5).

> The `dist` folder does **not** exist after downloading. It is only created if you build the `.exe`
> yourself (next section). Until then, start the app with `run_app.bat` or `python ligprep_gui.py`.

### Optional - make a double-click app (.exe)

In the project folder, double-click `build_windows.bat`. When it finishes you will find
`dist\GenoCurious Ligand Prep Tool.exe`, which you can run like any other Windows program.

## Options

| Option | Meaning |
|--------|---------|
| Process first N | Test run on the first N compounds (0 = all) |
| Parallel compounds | Number of compounds prepared at the same time |
| Time limit per compound | Seconds before a compound is given up on |
| ETKDG seed | Random seed for reproducible 3D builds |
| Name property | SDF property that holds the compound name (auto-detected if empty) |
| Keep largest fragment | Removes salts and counterions |
| Rebuild 3D | Rebuild coordinates even if the SDF is already 3D |
| Skip metal-containing compounds | Leaves out metal complexes |
| Resume | Skips compounds that are already prepared |

## Build a standalone Windows app (optional)

```powershell
build_windows.bat
```

This creates `dist\GenoCurious Ligand Prep Tool.exe` with PyInstaller.

## Folder layout

```
GenoCurious-Ligand-Prep-Tool/
  ligprep_gui.py        the desktop app (PySide6)
  prep_ligands.py       the worker that runs inside WSL (RDKit + Meeko)
  examples/             two sample FDA-approved drug files
  assets/               app icon
  run_app.bat           double-click to open the app
  create_desktop_shortcut.bat   Desktop shortcut with the icon
  build_windows.bat     builds the .exe
  requirements.txt
  README.md
  .gitignore
```

## Troubleshooting

- **No distribution listed**: install one with **Add Ubuntu / distro...**, finish the user setup, then click **Refresh**. You can also type a distribution name into the box by hand.
- **"conda.sh not found"**: set **Conda base** to your Miniconda folder, for example `$HOME/miniconda3`.
- **"environment 'ligprep' was not found"**: click **Set up environment**.
- **Windows path vs WSL path**: both work (`C:\data\library.sdf` or `/home/me/library.sdf`).

## Credits

Built with [RDKit](https://www.rdkit.org/), [Meeko](https://github.com/forlilab/Meeko) and [PySide6](https://doc.qt.io/qtforpython-6/).

Made with curiosity by **Urooj Fatimah** - GenoCurious.

## License

Add the license of your choice here (for example MIT) before publishing.
