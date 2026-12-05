#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GenoCurious Ligand Prep Tool by Urooj Fatimah
PySide6 desktop front end for the RDKit + Meeko ligand preparation pipeline.

Runs on Windows (talks to WSL) or inside WSL/Linux (WSLg). Keep this file and
prep_ligands.py in the same folder. The GUI sends prep_ligands.py into WSL
(~/.psyde6/) every run, so there is nothing to copy by hand.

Windows side needs:  pip install PySide6
WSL side needs:      Miniconda + a conda env (default name: ligprep) with
                     Python 3.11, RDKit, Meeko, scipy, gemmi, numpy
                     (the "Set up environment" button builds it for you).
"""
import math
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QProcess, QRectF, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QBrush, QColor, QDesktopServices, QFont, QIcon, QLinearGradient,
                           QPainter, QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget, QMainWindow,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSpinBox,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

APP_NAME = "GenoCurious Ligand Prep Tool"
AUTHOR = "Urooj Fatimah"
APP_TITLE = "GenoCurious Ligand Prep Tool by Urooj Fatimah"
# when frozen with PyInstaller the data files live in sys._MEIPASS
BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
WORKER_FILE = BASE_DIR / "prep_ligands.py"
IS_WINDOWS = os.name == "nt"
NO_WINDOW = 0x08000000

# ----------------------------------------------------------------------------
# bash script templates (sent to "bash -l" through stdin, so no quoting problems
# with wsl.exe). @NAME@ placeholders are filled in by Python.
# ----------------------------------------------------------------------------
PREAMBLE = r'''
CB="@CB@"
if [ ! -f "$CB/etc/profile.d/conda.sh" ]; then
  CB="$(conda info --base 2>/dev/null)"
fi
if [ ! -f "$CB/etc/profile.d/conda.sh" ]; then
  echo "ERROR: conda.sh not found. Set the Conda base folder (for example \$HOME/miniconda3)."
  exit 3
fi
source "$CB/etc/profile.d/conda.sh"
export PYTHONIOENCODING=utf-8
'''

CHECK_TEMPLATE = PREAMBLE + r'''
conda activate "@ENV@" || { echo "ERROR: conda environment '@ENV@' was not found. Use Set up environment."; exit 4; }
python - <<'PSYDE_PY'
import importlib, sys
from importlib.metadata import version
print("ENV python", sys.version.split()[0])
bad = 0
for mod, dist in [("rdkit", "rdkit"), ("meeko", "meeko"), ("numpy", "numpy"), ("scipy", "scipy"), ("gemmi", "gemmi")]:
    try:
        m = importlib.import_module(mod)
        try:
            v = version(dist)
        except Exception:
            v = getattr(m, "__version__", "?")
        print("ENV OK %s %s" % (mod, v))
    except Exception as e:
        bad += 1
        print("ENV MISSING %s (%s: %s)" % (mod, type(e).__name__, e))
try:
    from meeko import MoleculePreparation, PDBQTWriterLegacy
    MoleculePreparation()
    print("ENV OK meeko API (MoleculePreparation, PDBQTWriterLegacy)")
except Exception as e:
    bad += 1
    print("ENV MISSING meeko API (%s: %s)" % (type(e).__name__, e))
sys.exit(1 if bad else 0)
PSYDE_PY
'''

SETUP_TEMPLATE = PREAMBLE + r'''
if conda env list | awk '{print $1}' | grep -qx "@ENV@"; then
  echo "Environment '@ENV@' exists, updating packages."
  conda activate "@ENV@" || exit 4
  conda install -y -c conda-forge rdkit scipy gemmi numpy pip || exit 5
else
  echo "Creating environment '@ENV@' (Python 3.11)."
  conda create -y -n "@ENV@" -c conda-forge python=3.11 rdkit scipy gemmi numpy pip || exit 5
  conda activate "@ENV@" || exit 4
fi
echo "Installing Meeko @MEEKO@ with the environment's own pip."
python -m pip install --no-deps "meeko==@MEEKO@" || exit 6
python -c "import meeko" 2>/dev/null || python -m pip install --force-reinstall --no-deps "meeko==@MEEKO@"
python -c "import rdkit, meeko, scipy, gemmi, numpy; print('Setup finished, all imports work.')"
'''

RUN_TEMPLATE = PREAMBLE + r'''
conda activate "@ENV@" || { echo "ERROR: conda environment '@ENV@' was not found. Use Set up environment."; exit 4; }
mkdir -p "$HOME/.psyde6"
cat > "$HOME/.psyde6/prep_ligands.py" <<'PSYDE_EOF'
@WORKER@
PSYDE_EOF
python "$HOME/.psyde6/prep_ligands.py" @ARGS@ < /dev/null
'''

STOP_SCRIPT = 'mkdir -p "$HOME/.psyde6"\ntouch "$HOME/.psyde6/STOP"\n'



# ----------------------------------------------------------------------------
# theme: dark blue + light blue
# ----------------------------------------------------------------------------
PLUM = "#16407a"        # dark blue (names kept from the first version of the theme)
PLUM_DARK = "#0b2447"   # navy
ROSE = "#2f80d1"        # bright blue accent
ROSE_LIGHT = "#9ecbf5"  # light blue
BLUSH = "#f2f8ff"       # window background
PETAL = "#d6e9fb"
LILAC = "#dcebfb"
BORDER = "#b9d6f2"
INK = "#14304f"

STYLE = """
* { font-family: "Segoe UI", "Ubuntu", "Noto Sans", sans-serif; font-size: 10pt; color: %(ink)s; }
QMainWindow, QWidget#body { background: %(blush)s; }
QLabel { background: transparent; }
QGroupBox {
    background: #ffffff; border: 1.5px solid %(border)s; border-radius: 12px;
    margin-top: 16px; padding: 12px 10px 8px 10px; font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin; left: 14px; padding: 2px 10px;
    background: %(plum)s; color: #ffffff; border-radius: 9px;
}
QLineEdit, QComboBox, QSpinBox {
    background: #ffffff; border: 1.5px solid %(border)s; border-radius: 8px;
    padding: 4px 8px; min-height: 22px; selection-background-color: %(rose)s;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border: 1.5px solid %(rose)s; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox QAbstractItemView {
    background: #ffffff; border: 1.5px solid %(border)s;
    selection-background-color: %(petal)s; selection-color: %(ink)s;
}
QPushButton {
    background: %(rose)s; color: #ffffff; border: none; border-radius: 9px;
    padding: 6px 16px; font-weight: 600;
}
QPushButton:hover { background: #4a97e0; }
QPushButton:pressed { background: #1f66b0; }
QPushButton:disabled { background: #d5e2f0; color: #93a8be; }
QPushButton#start { background: %(plum)s; font-size: 11pt; padding: 8px 18px; }
QPushButton#start:hover { background: #1f5299; }
QPushButton#start:disabled { background: #c3d1e3; color: #8a9db5; }
QPushButton#soft { background: %(lilac)s; color: %(plum)s; }
QPushButton#soft:hover { background: #c6dcf5; }
QPushButton#soft:disabled { background: #e6eef7; color: #9db0c4; }
QCheckBox { spacing: 8px; background: transparent; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 5px; border: 1.5px solid %(rose)s; background: #ffffff; }
QCheckBox::indicator:checked { background: %(rose)s; image: none; }
QProgressBar {
    background: %(petal)s; border: none; border-radius: 9px; height: 18px;
    text-align: center; color: %(plum)s; font-weight: 600;
}
QProgressBar::chunk { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(rose)s, stop:1 #16407a); border-radius: 9px; }
QTabWidget::pane { border: 1.5px solid %(border)s; border-radius: 10px; background: #ffffff; top: -1px; }
QTabBar::tab {
    background: %(petal)s; color: %(plum)s; padding: 7px 22px; margin-right: 4px;
    border-top-left-radius: 9px; border-top-right-radius: 9px; font-weight: 600;
}
QTabBar::tab:selected { background: %(plum)s; color: #ffffff; }
QPlainTextEdit { background: #fafdff; border: none; border-radius: 8px; padding: 6px; }
QTableWidget {
    background: #ffffff; alternate-background-color: #eaf4ff; border: none;
    gridline-color: %(petal)s; selection-background-color: %(rose)s; selection-color: #ffffff;
}
QHeaderView::section {
    background: %(petal)s; color: %(plum)s; border: none; border-right: 1px solid #ffffff;
    padding: 6px; font-weight: 700;
}
QScrollBar:vertical { background: %(blush)s; width: 14px; margin: 2px; border-radius: 7px; }
QScrollBar::handle:vertical { background: %(rose)s; border-radius: 6px; min-height: 36px; }
QScrollBar::handle:vertical:hover { background: %(plum)s; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QListWidget { background: #ffffff; border: 1.5px solid %(border)s; border-radius: 8px; }
QListWidget::item { padding: 6px; }
QListWidget::item:selected { background: %(rose)s; color: #ffffff; }
QToolTip { background: %(plum)s; color: #ffffff; border: none; padding: 4px; }
""" % dict(ink=INK, blush=BLUSH, border=BORDER, plum=PLUM, rose=ROSE, petal=PETAL, lilac=LILAC)


def _blend(c1, c2, t):
    t = max(0.0, min(1.0, t))
    return QColor(int(c1.red() + (c2.red() - c1.red()) * t), int(c1.green() + (c2.green() - c1.green()) * t),
                  int(c1.blue() + (c2.blue() - c1.blue()) * t), int(c1.alpha() + (c2.alpha() - c1.alpha()) * t))


def _hexagon(cx, cy, r, start=90):
    return [(cx + r * math.cos(math.radians(start + 60 * k)), cy + r * math.sin(math.radians(start + 60 * k)))
            for k in range(6)]


def _build_molecules():
    """Tiny 2D drawings (x right, y up, bond length 1): benzene, aspirin, an amino-hydroxy quinoline."""
    ring = _hexagon(0, 0, 1.0)
    benzene = ([(x, y, "") for x, y in ring],
               [(0, 1, 2), (1, 2, 1), (2, 3, 2), (3, 4, 1), (4, 5, 2), (5, 0, 1)])

    # r0..r5 at 90,150,210,270,330,30 degrees
    asp_atoms = [(x, y, "") for x, y in ring] + [
        (0, 2, ""), (-0.866, 2.5, "O"), (0.866, 2.5, "OH"),            # 6,7,8  carboxylic acid
        (-1.732, 1.0, "O"), (-2.598, 0.5, ""), (-2.598, -0.5, "O"),    # 9,10,11 acetyl ester
        (-3.464, 1.0, "")]                                             # 12 methyl
    asp_bonds = [(0, 1, 2), (1, 2, 1), (2, 3, 2), (3, 4, 1), (4, 5, 2), (5, 0, 1),
                 (0, 6, 1), (6, 7, 2), (6, 8, 1), (1, 9, 1), (9, 10, 1), (10, 11, 2), (10, 12, 1)]
    aspirin = (asp_atoms, asp_bonds)

    h = 0.866
    q_atoms = [(h, .5, ""), (0, 1, ""), (-h, .5, ""), (-h, -.5, ""), (0, -1, ""), (h, -.5, ""),   # 0-5 ring A
               (2 * h + h, .5, ""), (2 * h, 1, "N"), (2 * h, -1, ""), (3 * h, -.5, ""),            # 6 B0, 7 N, 8 B4, 9 B5
               (-2 * h, 1.0, "OH"), (4 * h, -1.0, "NH2")]
    q_bonds = [(5, 0, 2), (1, 2, 2), (3, 4, 2), (6, 7, 2), (8, 9, 2),
               (0, 1, 1), (2, 3, 1), (4, 5, 1), (7, 0, 1), (5, 8, 1), (9, 6, 1),
               (2, 10, 1), (9, 11, 1)]
    return benzene, aspirin, (q_atoms, q_bonds)


MOLECULES = _build_molecules()


def draw_molecule(p, mol, ox, oy, s, color, lw=2.2, font_pt=9):
    atoms, bonds = mol
    pts = [(ox + x * s, oy - y * s) for x, y, _ in atoms]
    pen = QPen(color, lw)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    for i, j, order in bonds:
        (x1, y1), (x2, y2) = pts[i], pts[j]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy) or 1.0
        ux, uy = dx / length, dy / length
        a = 0.0 if not atoms[i][2] else 0.34 * s * max(1, len(atoms[i][2]) * 0.6)
        b = 0.0 if not atoms[j][2] else 0.34 * s * max(1, len(atoms[j][2]) * 0.6)
        ax, ay, bx, by = x1 + ux * a, y1 + uy * a, x2 - ux * b, y2 - uy * b
        if order == 1:
            p.drawLine(QPointF(ax, ay), QPointF(bx, by))
        else:
            nx, ny = -uy * 0.07 * s, ux * 0.07 * s
            p.drawLine(QPointF(ax + nx, ay + ny), QPointF(bx + nx, by + ny))
            p.drawLine(QPointF(ax - nx, ay - ny), QPointF(bx - nx, by - ny))
    f = QFont("Segoe UI", font_pt)
    f.setBold(True)
    p.setFont(f)
    for (x, y), (_, _, label) in zip(pts, atoms):
        if label:
            p.drawText(QRectF(x - 20, y - 11, 40, 22), Qt.AlignmentFlag.AlignCenter, label)


def draw_helix(p, x0, x1, yc, amp, period, c_back, c_front, width, rungs=0, rung_color=None):
    """A 3D-looking ribbon helix (protein alpha helix when rungs=0, DNA when rungs>0)."""
    if x1 - x0 < 10:
        return
    k = 2 * math.pi / period
    step = 2.0
    segs = []
    n = int((x1 - x0) / step)
    for i in range(n):
        xa, xb = x0 + i * step, x0 + (i + 1) * step
        for phase in (0.0, math.pi):
            ya, yb = yc + amp * math.sin(k * (xa - x0) + phase), yc + amp * math.sin(k * (xb - x0) + phase)
            depth = math.cos(k * (xa - x0) + phase)
            segs.append((depth, xa, ya, xb, yb, 0))
        if rungs and i % rungs == 0:
            ya = yc + amp * math.sin(k * (xa - x0))
            yb = yc + amp * math.sin(k * (xa - x0) + math.pi)
            segs.append((0.0, xa, ya, xa, yb, 1))
    segs.sort(key=lambda t: t[0])
    for depth, xa, ya, xb, yb, kind in segs:
        t = (depth + 1) / 2
        if kind:
            pen = QPen(rung_color or c_back, max(1.0, width * 0.35))
        else:
            pen = QPen(_blend(c_back, c_front, t), width * (0.55 + 0.65 * t))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(QPointF(xa, ya), QPointF(xb, yb))


def draw_beta_arrow(p, x, y, w, h, color, pointing_right=True):
    body, head = w * 0.68, w * 0.32
    if pointing_right:
        pts = [(x, y + h * 0.25), (x + body, y + h * 0.25), (x + body, y), (x + w, y + h / 2),
               (x + body, y + h), (x + body, y + h * 0.75), (x, y + h * 0.75)]
    else:
        pts = [(x + w, y + h * 0.25), (x + head, y + h * 0.25), (x + head, y), (x, y + h / 2),
               (x + head, y + h), (x + head, y + h * 0.75), (x + w, y + h * 0.75)]
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(color))
    p.drawPolygon(QPolygonF([QPointF(a, b) for a, b in pts]))


class Banner(QWidget):
    """Plum-to-rose header with the title, drifting benzene rings, a protein helix and beta strands."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(146)

    def paintEvent(self, _ev):
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        g = QLinearGradient(0, 0, w, 0)
        g.setColorAt(0.0, QColor(PLUM_DARK))
        g.setColorAt(0.55, QColor("#1f66b0"))
        g.setColorAt(1.0, QColor("#6fb3ee"))
        p.fillRect(self.rect(), QBrush(g))

        # faint benzene rings in the background
        ghost = QColor(255, 255, 255, 34)
        for fx, fy, sc in ((0.04, 0.78, 26), (0.30, 0.18, 20), (0.47, 0.88, 22), (0.70, 0.12, 24), (0.93, 0.80, 28)):
            draw_molecule(p, MOLECULES[0], w * fx, h * fy, sc, ghost, lw=2.0)

        # protein: alpha helix + beta strands in the middle
        hx0, hx1 = min(560, w * 0.48), w - 360
        if hx1 - hx0 > 120:
            draw_helix(p, hx0, hx1, h * 0.36, 17, 46, QColor("#bfe0ff"), QColor("#ffffff"), 7)
            ax = hx0 + 6
            for i, c in enumerate(("#bfe0ff", "#9ccbf5", "#dcecff")):
                draw_beta_arrow(p, ax + i * 3, h * 0.66 + i * 13, min(150, hx1 - hx0 - 12), 11, QColor(c), i % 2 == 0)

        # small molecules on the right
        white = QColor("#ffffff")
        draw_molecule(p, MOLECULES[1], w - 250, h * 0.66, 17, white, lw=2.2)
        draw_molecule(p, MOLECULES[2], w - 185, h * 0.50, 17, QColor("#e3f1ff"), lw=2.2)
        draw_molecule(p, MOLECULES[0], w - 62, h * 0.40, 21, white, lw=2.4)

        # title block
        p.setPen(QColor("#ffffff"))
        f = QFont("Georgia", 22)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(26, 14, 560, 44), Qt.AlignmentFlag.AlignVCenter, "GenoCurious Ligand Prep Tool")
        f2 = QFont("Georgia", 13)
        f2.setItalic(True)
        p.setFont(f2)
        p.setPen(QColor("#cfe6ff"))
        p.drawText(QRectF(28, 58, 560, 28), Qt.AlignmentFlag.AlignVCenter, "by " + AUTHOR)
        f3 = QFont("Segoe UI", 9)
        p.setFont(f3)
        p.setPen(QColor("#e3f0ff"))
        p.drawText(QRectF(28, 94, 560, 40), Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                   "SDF library  ->  3D PDB + PDBQT   |   RDKit + Meeko   |   runs in WSL, no Open Babel")
        p.end()


class Footer(QWidget):
    """Thin DNA strip along the bottom."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(40)

    def paintEvent(self, _ev):
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(PETAL))
        draw_helix(p, 8, w - 8, h / 2, 11, 56, QColor(ROSE_LIGHT), QColor(PLUM), 4, rungs=7, rung_color=QColor("#a9cdef"))
        p.end()


def make_app_icon():
    """Pink rounded tile with a benzene ring and a little helix, drawn in code (no image files needed)."""
    icon = QIcon()
    for size in (256, 128, 64, 32):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        g = QLinearGradient(0, 0, size, size)
        g.setColorAt(0, QColor(PLUM))
        g.setColorAt(1, QColor("#4aa3ea"))
        p.setBrush(QBrush(g))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.22, size * 0.22)
        draw_molecule(p, MOLECULES[0], size * 0.5, size * 0.44, size * 0.27, QColor("#ffffff"), lw=max(1.5, size / 24))
        draw_helix(p, size * 0.16, size * 0.84, size * 0.84, size * 0.05, size * 0.22, QColor("#bfe0ff"), QColor("#ffffff"),
                   max(1.5, size / 28))
        p.end()
        icon.addPixmap(pm)
    return icon


def launcher(distro):
    if IS_WINDOWS:
        args = ["-d", distro] if distro else []
        return "wsl.exe", args + ["--", "bash", "-l"]
    return "bash", ["-l"]


def _wsl_text(args, timeout=20):
    """Run wsl.exe and decode its output (wsl.exe itself prints UTF-16, Linux commands print UTF-8)."""
    out = subprocess.run(["wsl.exe"] + args, capture_output=True, timeout=timeout,
                         creationflags=NO_WINDOW).stdout
    text = out.decode("utf-16-le", "ignore") if b"\x00" in out else out.decode("utf-8", "ignore")
    return text.replace("\x00", "").replace("\ufeff", "")


def detect_distros():
    """All installed WSL distributions with their Linux release, e.g.
    [{"name": "Ubuntu-22.04", "default": True, "state": "Running", "version": "2",
      "pretty": "Ubuntu 22.04.3 LTS"}, ...]. Empty list when WSL / distros are missing."""
    if not IS_WINDOWS:
        return []
    try:
        text = _wsl_text(["-l", "-v"])
    except Exception:
        return []
    found = []
    for ln in text.splitlines():
        if not ln.strip():
            continue
        is_default = ln.lstrip().startswith("*")
        parts = ln.replace("*", " ", 1).split()
        # data rows look like: NAME STATE VERSION (the header row has no numeric version)
        if len(parts) < 3 or not parts[-1].isdigit():
            continue
        name = parts[0]
        if name.lower().startswith("docker-desktop"):
            continue
        found.append({"name": name, "default": is_default, "state": parts[1],
                      "version": parts[-1], "pretty": ""})
    for d in found:
        d["pretty"] = _distro_release(d["name"])
    return found


def _distro_release(name):
    """PRETTY_NAME from /etc/os-release inside the distro ('' if it cannot be read)."""
    for cmd in (["--exec", "cat", "/etc/os-release"], ["--", "cat", "/etc/os-release"]):
        try:
            text = _wsl_text(["-d", name] + cmd, timeout=40)
        except Exception:
            continue
        m = re.search(r'^PRETTY_NAME="?([^"\n]+)"?', text, re.M)
        if m:
            return m.group(1).strip()
    return ""


def online_distros():
    """Distributions Microsoft offers for installation (wsl --list --online)."""
    names = []
    try:
        text = _wsl_text(["-l", "-o"])
        for ln in text.splitlines():
            parts = ln.strip().split(None, 1)
            low = ln.lower()
            if len(parts) < 2 or "wsl" in low or low.startswith(("the ", "name")):
                continue
            names.append((parts[0], parts[1].strip()))
    except Exception:
        pass
    if not names:
        names = [("Ubuntu", "Ubuntu"), ("Ubuntu-24.04", "Ubuntu 24.04 LTS"),
                 ("Ubuntu-22.04", "Ubuntu 22.04 LTS"), ("Ubuntu-20.04", "Ubuntu 20.04 LTS"),
                 ("Debian", "Debian GNU/Linux")]
    return names


def path_expr(p):
    """Bash expression for a path typed on Windows or WSL."""
    p = p.strip().strip('"')
    if IS_WINDOWS and not p.startswith("/"):
        return '"$(wslpath -a %s)"' % shlex.quote(p)
    return shlex.quote(p)


def fill(template, **kw):
    for k, v in kw.items():
        if k != "WORKER":
            template = template.replace("@%s@" % k, v)
    if "WORKER" in kw:
        template = template.replace("@WORKER@", kw["WORKER"])
    return template


class ScriptRunner(QObject):
    """Runs one bash script (fed through stdin) in WSL / Linux and streams its output."""
    line = Signal(str)
    done = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        if IS_WINDOWS:
            try:
                def modifier(args):
                    args.flags |= NO_WINDOW
                self.proc.setCreateProcessArgumentsModifier(modifier)
            except Exception:
                pass
        self.proc.started.connect(self._on_started)
        self.proc.readyReadStandardOutput.connect(self._on_read)
        self.proc.finished.connect(self._on_finished)
        self.proc.errorOccurred.connect(self._on_error)
        self._buf = ""
        self._script = ""
        self._ended = False

    def start(self, distro, script):
        self._buf = ""
        self._ended = False
        self._script = script
        prog, args = launcher(distro)
        self.proc.start(prog, args)

    def running(self):
        return self.proc.state() != QProcess.ProcessState.NotRunning

    def kill(self):
        self.proc.kill()

    def _on_started(self):
        self.proc.write(self._script.encode("utf-8"))
        self.proc.closeWriteChannel()

    def _on_read(self):
        self._buf += bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        *lines, self._buf = self._buf.split("\n")
        for ln in lines:
            self.line.emit(ln.rstrip("\r"))

    def _on_finished(self, code, _status):
        if self._buf:
            self.line.emit(self._buf.rstrip("\r"))
            self._buf = ""
        if not self._ended:
            self._ended = True
            self.done.emit(int(code))

    def _on_error(self, err):
        if err == QProcess.ProcessError.FailedToStart and not self._ended:
            self._ended = True
            self.line.emit("ERROR: could not start %s. Is WSL installed?" % ("wsl.exe" if IS_WINDOWS else "bash"))
            self.done.emit(-1)


class MainWindow(QMainWindow):
    distros_found = Signal(list)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.setWindowIcon(make_app_icon())
        self.resize(1180, 860)
        self.settings = QSettings("GenoCurious", "LigandPrepTool")
        self._distro_meta = {}
        self._scanning = False
        self.runner = ScriptRunner(self)
        self.runner.line.connect(self.on_line)
        self.runner.done.connect(self.on_done)
        self.stopper = None
        self.mode = None          # "run" | "check" | "setup"
        self.env_ok = None
        self.env_lines = []
        self.total = 0
        self.n_done = 0
        self.n_ok = 0
        self.n_bad = 0
        self.t0 = 0.0
        self._build_ui()
        self._load_settings()
        self.refresh_distros()
        self.log("Welcome to the GenoCurious Ligand Prep Tool by Urooj Fatimah.")
        self.log("Ready. 1) Check or set up the environment, 2) pick the SDF and output folder, "
                 "3) run a test with Limit = 5, 4) run the whole library.")

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        # everything except the footer scrolls up and down, so nothing gets squeezed on small screens
        content = QWidget()
        content.setObjectName("body")
        content_lay = QVBoxLayout(content)
        content_lay.setContentsMargins(0, 0, 0, 0)
        content_lay.setSpacing(0)
        content_lay.addWidget(Banner())
        inner = QWidget()
        inner.setObjectName("body")
        root = QVBoxLayout(inner)
        root.setContentsMargins(16, 6, 16, 14)
        root.setSpacing(12)
        content_lay.addWidget(inner, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        outer.addWidget(Footer())

        # files
        gb = QGroupBox("Input and output")
        g = QGridLayout(gb)
        self.ed_in = QLineEdit()
        self.ed_in.setPlaceholderText(r"C:\data\fda_approved.sdf   (or a WSL path such as /home/user/fda_approved.sdf)")
        self.ed_out = QLineEdit()
        self.ed_out.setPlaceholderText(r"C:\data\ligands   (output subfolders: sdf, pdb, pdbqt)")
        b1, b2 = QPushButton("Browse..."), QPushButton("Browse...")
        b1.clicked.connect(self.browse_in)
        b2.clicked.connect(self.browse_out)
        g.addWidget(QLabel("Library (SDF)"), 0, 0)
        g.addWidget(self.ed_in, 0, 1)
        g.addWidget(b1, 0, 2)
        g.addWidget(QLabel("Output folder"), 1, 0)
        g.addWidget(self.ed_out, 1, 1)
        g.addWidget(b2, 1, 2)
        gb.setMinimumHeight(120)
        root.addWidget(gb)

        # environment
        ge = QGroupBox("Linux in WSL and conda environment")
        e = QGridLayout(ge)
        e.setVerticalSpacing(8)
        self.cb_distro = QComboBox()
        self.cb_distro.setEditable(True)
        self.cb_distro.setToolTip("Installed WSL distributions are detected automatically.\n"
                                  "You can also type a distribution name yourself.")
        self.cb_distro.currentIndexChanged.connect(self.update_distro_info)
        self.cb_distro.editTextChanged.connect(self.update_distro_info)
        b_ref = QPushButton("Refresh")
        b_ref.setObjectName("soft")
        b_ref.clicked.connect(self.refresh_distros)
        self.btn_add_distro = QPushButton("Add Ubuntu / distro...")
        self.btn_add_distro.setObjectName("soft")
        self.btn_add_distro.clicked.connect(self.add_distro)
        self.ed_conda = QLineEdit("$HOME/miniconda3")
        self.ed_env = QLineEdit("ligprep")
        self.ed_meeko = QLineEdit("0.8.0")
        self.btn_check = QPushButton("Check environment")
        self.btn_setup = QPushButton("Set up environment")
        self.btn_check.clicked.connect(self.check_env)
        self.btn_setup.clicked.connect(self.setup_env)
        self.lbl_distro = QLabel("Detecting installed Linux distributions ...")
        self.lbl_env = QLabel("Environment not checked yet")
        e.addWidget(QLabel("WSL distro"), 0, 0)
        e.addWidget(self.cb_distro, 0, 1)
        e.addWidget(b_ref, 0, 2)
        e.addWidget(self.btn_add_distro, 0, 3, 1, 2)
        e.addWidget(self.lbl_distro, 1, 0, 1, 5)
        e.addWidget(QLabel("Conda base"), 2, 0)
        e.addWidget(self.ed_conda, 2, 1, 1, 2)
        e.addWidget(QLabel("Env name"), 2, 3)
        e.addWidget(self.ed_env, 2, 4)
        e.addWidget(QLabel("Meeko version"), 3, 0)
        e.addWidget(self.ed_meeko, 3, 1, 1, 2)
        e.addWidget(self.btn_check, 4, 0, 1, 2)
        e.addWidget(self.btn_setup, 4, 3, 1, 2)
        e.addWidget(self.lbl_env, 5, 0, 1, 5)
        e.setColumnStretch(1, 1)
        e.setColumnStretch(4, 1)
        if not IS_WINDOWS:
            self.cb_distro.setEnabled(False)
            b_ref.setEnabled(False)
            self.btn_add_distro.setEnabled(False)
        ge.setMinimumHeight(300)
        root.addWidget(ge)

        # options
        go = QGroupBox("Options")
        o = QGridLayout(go)
        self.sp_limit = QSpinBox()
        self.sp_limit.setRange(0, 10_000_000)
        self.sp_limit.setSpecialValueText("all")
        self.sp_jobs = QSpinBox()
        self.sp_jobs.setRange(1, 64)
        self.sp_jobs.setValue(max(1, min(8, (os.cpu_count() or 2) // 2)))
        self.sp_timeout = QSpinBox()
        self.sp_timeout.setRange(5, 3600)
        self.sp_timeout.setValue(60)
        self.sp_timeout.setSuffix(" s")
        self.sp_seed = QSpinBox()
        self.sp_seed.setRange(-1, 2_000_000_000)
        self.sp_seed.setValue(42)
        self.ed_namefield = QLineEdit()
        self.ed_namefield.setPlaceholderText("auto (title line, then Name / Drug Name / ID ...)")
        self.chk_keep = QCheckBox("Keep largest fragment (remove salts and counterions)")
        self.chk_keep.setChecked(True)
        self.chk_force3d = QCheckBox("Rebuild 3D even if the SDF is already 3D")
        self.chk_metals = QCheckBox("Skip metal-containing compounds")
        self.chk_resume = QCheckBox("Resume (skip compounds already prepared)")
        o.addWidget(QLabel("Process first N (test run)"), 0, 0)
        o.addWidget(self.sp_limit, 0, 1)
        o.addWidget(QLabel("Parallel compounds"), 0, 2)
        o.addWidget(self.sp_jobs, 0, 3)
        o.addWidget(QLabel("Time limit per compound"), 1, 0)
        o.addWidget(self.sp_timeout, 1, 1)
        o.addWidget(QLabel("ETKDG seed"), 1, 2)
        o.addWidget(self.sp_seed, 1, 3)
        o.addWidget(QLabel("Name property"), 2, 0)
        o.addWidget(self.ed_namefield, 2, 1, 1, 3)
        o.addWidget(self.chk_keep, 3, 0, 1, 4)
        o.addWidget(self.chk_force3d, 4, 0, 1, 2)
        o.addWidget(self.chk_metals, 4, 2, 1, 2)
        o.addWidget(self.chk_resume, 5, 0, 1, 4)
        go.setMinimumHeight(290)
        root.addWidget(go)

        # run row
        row = QHBoxLayout()
        self.btn_start = QPushButton("Start preparation")
        self.btn_start.setObjectName("start")
        self.btn_start.setMinimumHeight(40)
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setEnabled(False)
        self.btn_open = QPushButton("Open output folder")
        self.btn_open.setObjectName("soft")
        self.btn_start.clicked.connect(self.start_run)
        self.btn_stop.clicked.connect(self.stop_run)
        self.btn_open.clicked.connect(self.open_output)
        row.addWidget(self.btn_start, 2)
        row.addWidget(self.btn_stop, 1)
        row.addWidget(self.btn_open, 1)
        root.addLayout(row)

        self.bar = QProgressBar()
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        self.lbl_stats = QLabel("Idle")
        root.addWidget(self.bar)
        root.addWidget(self.lbl_stats)

        # log + results
        self.tabs = QTabWidget()
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMaximumBlockCount(8000)
        mono = QFont("Consolas" if IS_WINDOWS else "Monospace")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.txt_log.setFont(mono)
        self.tabs.addTab(self.txt_log, "Log")

        res = QWidget()
        rl = QVBoxLayout(res)
        self.chk_failed_only = QCheckBox("Show only compounds that did not pass")
        self.chk_failed_only.toggled.connect(self.apply_filter)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["#", "Name", "Status", "Input", "Time (s)", "Message"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)
        for i, w in enumerate([60, 260, 80, 60, 70]):
            self.table.setColumnWidth(i, w)
        rl.addWidget(self.chk_failed_only)
        rl.addWidget(self.table)
        self.tabs.addTab(res, "Compounds")

        self.tabs.setMinimumHeight(300)
        root.addWidget(self.tabs, 1)

    # ------------------------------------------------------------- settings
    def _load_settings(self):
        s = self.settings
        self.ed_in.setText(s.value("input", ""))
        self.ed_out.setText(s.value("output", ""))
        self.ed_conda.setText(s.value("conda", "$HOME/miniconda3"))
        self.ed_env.setText(s.value("env", "ligprep"))
        self.ed_meeko.setText(s.value("meeko", "0.8.0"))
        self._saved_distro = s.value("distro", "")
        self.sp_jobs.setValue(int(s.value("jobs", self.sp_jobs.value())))
        self.sp_timeout.setValue(int(s.value("timeout", 60)))
        self.sp_seed.setValue(int(s.value("seed", 42)))
        self.ed_namefield.setText(s.value("namefield", ""))

    def _save_settings(self):
        s = self.settings
        s.setValue("input", self.ed_in.text())
        s.setValue("output", self.ed_out.text())
        s.setValue("conda", self.ed_conda.text())
        s.setValue("env", self.ed_env.text())
        s.setValue("meeko", self.ed_meeko.text())
        s.setValue("distro", self._distro())
        s.setValue("jobs", self.sp_jobs.value())
        s.setValue("timeout", self.sp_timeout.value())
        s.setValue("seed", self.sp_seed.value())
        s.setValue("namefield", self.ed_namefield.text())

    def closeEvent(self, ev):
        if self.runner.running():
            if QMessageBox.question(self, "Quit", "A job is still running. Stop it and quit?") != QMessageBox.StandardButton.Yes:
                ev.ignore()
                return
            self.runner.kill()
        self._save_settings()
        ev.accept()

    # -------------------------------------------------------------- helpers
    def refresh_distros(self):
        """Detect installed WSL distros (with their Ubuntu / Linux release) in the background."""
        if not IS_WINDOWS:
            self.lbl_distro.setText("Running inside Linux / WSL: this system is used directly.")
            return
        if self._scanning:
            return
        self._scanning = True
        self.cb_distro.setEnabled(False)
        self.lbl_distro.setText("Detecting installed Linux distributions ...")
        self.distros_found.connect(self._fill_distros, Qt.ConnectionType.SingleShotConnection)
        threading.Thread(target=lambda: self.distros_found.emit(detect_distros()), daemon=True).start()

    def _fill_distros(self, found):
        self._scanning = False
        saved = getattr(self, "_saved_distro", "")
        self._distro_meta = {d["name"]: d for d in found}
        self.cb_distro.blockSignals(True)
        self.cb_distro.clear()
        for d in found:
            label = d["name"]
            if d["pretty"]:
                label += "   -   " + d["pretty"]
            if d["default"]:
                label += "   (default)"
            self.cb_distro.addItem(label, d["name"])
        pick = self.cb_distro.findData(saved) if saved else -1
        if pick < 0:   # no saved choice: the WSL default distro, else the first Ubuntu, else the first one
            pick = next((i for i, d in enumerate(found) if d["default"]), -1)
            if pick < 0 or (found[pick]["pretty"] and "ubuntu" not in found[pick]["pretty"].lower()
                            and any("ubuntu" in d["name"].lower() for d in found)):
                pick = next((i for i, d in enumerate(found) if "ubuntu" in d["name"].lower()), max(pick, 0))
        if found:
            self.cb_distro.setCurrentIndex(pick)
        elif saved:
            self.cb_distro.setEditText(saved)
        self.cb_distro.blockSignals(False)
        self.cb_distro.setEnabled(True)
        self.update_distro_info()
        if found:
            self.log("Found %d Linux distribution(s) in WSL: %s" % (len(found), ", ".join(d["name"] for d in found)))
        else:
            self.log("No WSL distribution found. Click 'Add Ubuntu / distro...' to install one.", "#c0392b")

    def update_distro_info(self, *_):
        if not IS_WINDOWS:
            return
        name = self._distro()
        d = self._distro_meta.get(name)
        if d:
            self.lbl_distro.setText("Using %s  (%s, WSL %s, %s)" % (d["pretty"] or d["name"], d["name"], d["version"],
                                                                     d["state"].lower()))
        elif name:
            self.lbl_distro.setText("Using '%s' (typed by hand, not in the detected list)" % name)
        elif not self._scanning:
            self.lbl_distro.setText("No WSL distribution detected. Use 'Add Ubuntu / distro...' to install one.")

    def add_distro(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Add a Linux distribution to WSL")
        dlg.setMinimumWidth(460)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("Pick a distribution to install with WSL. A console window opens and asks you to\n"
                             "create a Linux username and password. Click Refresh here when it is done."))
        lst = QListWidget()
        installed = set(self._distro_meta)
        for name, friendly in online_distros():
            lst.addItem("%s   -   %s%s" % (name, friendly, "   (installed)" if name in installed else ""))
        for i in range(lst.count()):
            lst.item(i).setData(Qt.ItemDataRole.UserRole, lst.item(i).text().split()[0])
        lst.setCurrentRow(next((i for i in range(lst.count()) if lst.item(i).text().startswith("Ubuntu")), 0))
        lay.addWidget(lst)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Install")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted or not lst.currentItem():
            return
        name = lst.currentItem().data(Qt.ItemDataRole.UserRole)
        try:
            subprocess.Popen(["cmd.exe", "/c", "start", "", "wsl.exe", "--install", "-d", name])
            self.log("Installing '%s' in a separate console. Finish the user setup there, then click Refresh." % name)
        except Exception as exc:
            QMessageBox.warning(self, "Could not start the installer",
                                "Run this in a Windows terminal instead:\n\n  wsl --install -d %s\n\n(%s)" % (name, exc))

    def _distro(self):
        if not IS_WINDOWS:
            return ""
        t = self.cb_distro.currentText().strip()
        i = self.cb_distro.findText(t)
        if i >= 0 and self.cb_distro.itemData(i):
            return self.cb_distro.itemData(i)
        return t

    def _base_kw(self):
        return dict(CB=self.ed_conda.text().strip().replace('"', "") or "$HOME/miniconda3",
                    ENV=self.ed_env.text().strip() or "ligprep",
                    MEEKO=self.ed_meeko.text().strip() or "0.8.0")

    def log(self, text, color=None):
        if color:
            self.txt_log.appendHtml('<span style="color:%s">%s</span>' % (
                color, text.replace("&", "&amp;").replace("<", "&lt;").replace(" ", "&nbsp;")))
        else:
            self.txt_log.appendPlainText(text)

    def browse_in(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select SDF library", self.ed_in.text(),
                                           "SDF files (*.sdf *.sd);;All files (*)")
        if p:
            self.ed_in.setText(os.path.normpath(p) if IS_WINDOWS else p)

    def browse_out(self):
        p = QFileDialog.getExistingDirectory(self, "Select output folder", self.ed_out.text())
        if p:
            self.ed_out.setText(os.path.normpath(p) if IS_WINDOWS else p)

    def open_output(self):
        p = self.ed_out.text().strip()
        if not p:
            return
        if IS_WINDOWS and p.startswith("/"):
            p = "\\\\wsl.localhost\\%s%s" % (self._distro() or "Ubuntu", p.replace("/", "\\"))
        QDesktopServices.openUrl(QUrl.fromLocalFile(p))

    def _set_busy(self, mode):
        busy = mode is not None
        self.mode = mode
        for w in (self.btn_check, self.btn_setup, self.btn_start):
            w.setEnabled(not busy)
        self.btn_stop.setEnabled(mode == "run")

    # ------------------------------------------------------- environment ops
    def check_env(self):
        self.env_lines = []
        self.lbl_env.setText("Checking environment ...")
        self.log("---- Environment check ----")
        self._set_busy("check")
        self.runner.start(self._distro(), fill(CHECK_TEMPLATE, **self._base_kw()))

    def setup_env(self):
        kw = self._base_kw()
        if QMessageBox.question(self, "Set up environment",
                                "This creates (or updates) the conda environment '%s' in WSL and installs "
                                "RDKit, scipy, gemmi, numpy and Meeko %s. It needs internet access and can "
                                "take several minutes. Continue?" % (kw["ENV"], kw["MEEKO"])) != QMessageBox.StandardButton.Yes:
            return
        self.log("---- Environment setup ----")
        self.lbl_env.setText("Setting up environment ...")
        self._set_busy("setup")
        self.runner.start(self._distro(), fill(SETUP_TEMPLATE, **kw))

    # ------------------------------------------------------------- the run
    def start_run(self):
        inp, out = self.ed_in.text().strip(), self.ed_out.text().strip()
        if not inp or not out:
            QMessageBox.warning(self, "Missing paths", "Choose the SDF library and an output folder.")
            return
        if (not IS_WINDOWS or not inp.startswith("/")) and not os.path.isfile(inp):
            QMessageBox.warning(self, "Input not found", "The SDF file does not exist:\n%s" % inp)
            return
        if not WORKER_FILE.is_file():
            QMessageBox.critical(self, "Worker missing", "prep_ligands.py must sit next to this program:\n%s" % WORKER_FILE)
            return
        if self.env_ok is False:
            QMessageBox.warning(self, "Environment", "The last environment check failed. Run Set up environment first.")
            return
        self._save_settings()

        args = ["-i", path_expr(inp), "-o", path_expr(out),
                "--jobs", str(self.sp_jobs.value()), "--timeout", str(self.sp_timeout.value()),
                "--seed", str(self.sp_seed.value()), "--limit", str(self.sp_limit.value()),
                "--stop-file", '"$HOME/.psyde6/STOP"']
        if self.ed_namefield.text().strip():
            args += ["--name-field", shlex.quote(self.ed_namefield.text().strip())]
        if not self.chk_keep.isChecked():
            args.append("--keep-all-fragments")
        if self.chk_force3d.isChecked():
            args.append("--force-3d")
        if self.chk_metals.isChecked():
            args.append("--skip-metals")
        if self.chk_resume.isChecked():
            args.append("--resume")

        script = fill(RUN_TEMPLATE, WORKER=WORKER_FILE.read_text(encoding="utf-8"),
                      ARGS=" ".join(args), **self._base_kw())

        self.table.setRowCount(0)
        self.total = self.n_done = self.n_ok = self.n_bad = 0
        self.bar.setRange(0, 0)  # busy until TOTAL arrives
        self.lbl_stats.setText("Starting ...")
        self.t0 = time.time()
        self.log("---- Ligand preparation ----")
        self._set_busy("run")
        self.runner.start(self._distro(), script)

    def stop_run(self):
        if self.mode != "run":
            return
        self.log("Stop requested. Finishing running compounds ...")
        self.btn_stop.setEnabled(False)
        self.stopper = ScriptRunner(self)
        self.stopper.start(self._distro(), STOP_SCRIPT)
        QTimer.singleShot(20000, self._force_kill)

    def _force_kill(self):
        if self.mode == "run" and self.runner.running():
            self.log("Worker did not stop in time, killing it.")
            self.runner.kill()

    # --------------------------------------------------------- output parsing
    def on_line(self, line):
        if self.mode == "run":
            if line.startswith("RESULT\t"):
                self.add_result(line.split("\t"))
                return
            if line.startswith("PROGRESS "):
                try:
                    _, d, t = line.split()
                    self.n_done, self.total = int(d), int(t)
                except ValueError:
                    return
                self.update_progress()
                return
            if line.startswith("TOTAL "):
                try:
                    self.total = int(line.split()[1])
                    self.bar.setRange(0, max(1, self.total))
                except ValueError:
                    pass
                return
            if line.startswith("DONE "):
                self.log(line, "#1e8449")
                return
        elif self.mode == "check" and line.startswith("ENV "):
            self.env_lines.append(line)
        low = line.lower()
        self.log(line, "#c0392b" if (low.startswith("error") or "missing" in low) else None)

    def add_result(self, p):
        if len(p) < 7:
            return
        _, idx, name, status, dim, secs, msg = p[:7]
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, v in enumerate([idx, name, status, dim, secs, msg]):
            it = QTableWidgetItem(v)
            if status != "ok":
                it.setForeground(QBrush(QColor("#c0392b")))
            self.table.setItem(r, c, it)
        if status == "ok":
            self.n_ok += 1
        else:
            self.n_bad += 1
            self.log("%s  #%s %s: %s" % (status.upper(), idx, name, msg), "#c0392b")
        if self.chk_failed_only.isChecked() and status == "ok":
            self.table.setRowHidden(r, True)

    def apply_filter(self):
        only = self.chk_failed_only.isChecked()
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 2)
            self.table.setRowHidden(r, bool(only and it and it.text() == "ok"))

    def update_progress(self):
        if self.total:
            self.bar.setRange(0, self.total)
            self.bar.setValue(min(self.n_done, self.total))
        el = max(time.time() - self.t0, 0.001)
        rate = self.n_done / el
        eta = ((self.total - self.n_done) / rate) if rate > 0 and self.total else 0
        self.lbl_stats.setText("%d / %d   |   ok %d   |   not ok %d   |   %.1f compounds/s   |   ETA %s"
                               % (self.n_done, self.total, self.n_ok, self.n_bad, rate, self._fmt(eta)))

    @staticmethod
    def _fmt(sec):
        sec = int(sec)
        return "%d:%02d:%02d" % (sec // 3600, (sec % 3600) // 60, sec % 60)

    def on_done(self, code):
        mode = self.mode
        self._set_busy(None)
        if mode == "run":
            self.bar.setRange(0, max(1, self.total))
            self.bar.setValue(min(self.n_done, self.total))
            self.update_progress()
            self.log("Finished (exit code %d). Results: summary.csv, failed.csv and run_info.txt in the output folder." % code,
                     "#1e8449" if code == 0 else "#c0392b")
            self.tabs.setCurrentIndex(1 if self.n_bad else 0)
        elif mode == "check":
            ok = code == 0 and not any("MISSING" in l for l in self.env_lines)
            self.env_ok = ok
            want = self.ed_meeko.text().strip()
            have = next((l.split()[3] for l in self.env_lines if l.startswith("ENV OK meeko ") and len(l.split()) > 3
                         and l.split()[3] != "API"), "")
            if ok:
                note = "Environment OK"
                if want and have and want != have:
                    note += " (Meeko %s installed, field says %s)" % (have, want)
                self.lbl_env.setText(note)
            else:
                self.lbl_env.setText("Environment problem: see the log, then use Set up environment")
        elif mode == "setup":
            self.env_ok = None
            self.lbl_env.setText("Setup finished with exit code %d. Run Check environment to confirm." % code)
            self.log("Setup finished (exit code %d)." % code, "#1e8449" if code == 0 else "#c0392b")


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(APP_NAME)
    app.setStyleSheet(STYLE)
    app.setWindowIcon(make_app_icon())
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
