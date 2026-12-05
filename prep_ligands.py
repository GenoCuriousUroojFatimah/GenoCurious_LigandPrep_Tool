#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
prep_ligands.py
Ligand preparation without Open Babel (RDKit + Meeko).

Input : one multi-structure SDF (2D or 3D, thousands of records)
Output: <out>/sdf/*.sdf, <out>/pdb/*.pdb, <out>/pdbqt/*.pdbqt,
        <out>/summary.csv, <out>/failed.csv, <out>/run_info.txt

Per compound:
  1. read the record (names taken from the title line or a name property)
  2. keep the largest fragment (salts / counterions removed), optional
  3. 2D structures -> 3D with ETKDGv3, 3D structures keep their coordinates
  4. add hydrogens, no energy minimisation
  5. check that atoms, bonds and assigned stereocentres are unchanged
  6. write SDF and PDB
  7. write PDBQT with Meeko (Gasteiger charges, polar H kept, nonpolar H merged)

Every compound runs in its own forked process with a time limit, so one
hard 3D build cannot freeze the whole run. Run inside WSL / Linux.
"""
import argparse
import csv
import datetime
import hashlib
import multiprocessing as mp
import os
import platform
import re
import sys
import time
from importlib import metadata

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import rdkit
from rdkit import Chem, RDLogger
from rdkit.Chem import AllChem

RDLogger.DisableLog("rdApp.*")

try:
    from meeko import MoleculePreparation, PDBQTWriterLegacy
except Exception as exc:  # pragma: no cover
    print("ERROR: Meeko could not be imported: %s: %s" % (type(exc).__name__, exc), flush=True)
    sys.exit(2)

COLUMNS = ["index", "name", "file", "status", "input_dim", "fragments_in",
           "heavy_atoms", "net_charge", "torsions", "seconds", "smiles", "message"]

NAME_FIELDS = ["Name", "NAME", "name", "Drug Name", "DRUG_NAME", "Drug_Name",
               "Compound Name", "Compound_Name", "Product Name", "Title", "TITLE",
               "ID", "Catalog ID", "Catalog_ID", "Catalog Number"]

# elements treated as non-metals / metalloids; anything else is flagged as metal-containing
NONMETALS = {1, 2, 5, 6, 7, 8, 9, 10, 14, 15, 16, 17, 18, 32, 33, 34, 35, 36, 52, 53, 54, 85, 86}


def emit(*parts):
    print(*parts, flush=True)


def pkg_version(dist):
    try:
        return metadata.version(dist)
    except Exception:
        return "unknown"


class PrepError(Exception):
    pass


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def one_line(text, limit=300):
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text[:limit]


def safe_name(name):
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._-")
    return s[:60] or "unnamed"


def get_name(mol, idx, name_field):
    keys = []
    if name_field:
        keys.append(name_field)
    keys.append("_Name")
    keys.extend(NAME_FIELDS)
    for key in keys:
        try:
            if mol.HasProp(key):
                value = mol.GetProp(key).strip()
                if value:
                    return value.splitlines()[0].strip()
        except Exception:
            continue  # unreadable property value, try the next field
    return "cpd%d" % idx


def ensure_utf8(src, out_dir):
    """SDF files from vendors often hold Latin-1 / Windows-1252 characters.
    RDKit needs valid UTF-8, so such a file is converted line by line into a clean copy."""
    bad = 0
    with open(src, "rb") as fh:
        for line in fh:
            try:
                line.decode("utf-8")
            except UnicodeDecodeError:
                bad += 1
    if bad == 0:
        return src, 0
    clean = os.path.join(out_dir, "input_utf8.sdf")
    with open(src, "rb") as fin, open(clean, "wb") as fout:
        for line in fin:
            try:
                line.decode("utf-8")
                fout.write(line)
            except UnicodeDecodeError:
                fout.write(line.decode("cp1252", errors="replace").encode("utf-8"))
    return clean, bad


def input_dim(mol):
    """3D when the z coordinates are not all equal, otherwise 2D (or 'none')."""
    if mol.GetNumConformers() == 0:
        return "none"
    conf = mol.GetConformer()
    zs = [conf.GetAtomPosition(i).z for i in range(mol.GetNumAtoms())]
    if zs and (max(zs) - min(zs)) > 1e-3:
        return "3D"
    return "2D"


def signature(mol, n):
    """Element, charge and bond list of the first n atoms (H added later are appended)."""
    atoms = tuple((a.GetAtomicNum(), a.GetFormalCharge()) for a in mol.GetAtoms() if a.GetIdx() < n)
    bonds = []
    for b in mol.GetBonds():
        i, j = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        if i < n and j < n:
            bonds.append((min(i, j), max(i, j), str(b.GetBondType())))
    return atoms, tuple(sorted(bonds))


def cip_labels(mol, from_3d=False):
    m = Chem.Mol(mol)
    if from_3d:
        Chem.AssignStereochemistryFrom3D(m)
    else:
        Chem.AssignStereochemistry(m, cleanIt=True, force=True)
    return {a.GetIdx(): a.GetProp("_CIPCode") for a in m.GetAtoms() if a.HasProp("_CIPCode")}


def embed_3d(mol_h, seed):
    params = AllChem.ETKDGv3()
    params.randomSeed = seed
    params.useRandomCoords = False
    if AllChem.EmbedMolecule(mol_h, params) == 0:
        return True
    params.useRandomCoords = True
    return AllChem.EmbedMolecule(mol_h, params) == 0


def make_pdbqt(mol):
    prep = MoleculePreparation()  # Gasteiger charges, nonpolar H merged, polar H kept
    setups = prep.prepare(mol)
    if not setups:
        raise PrepError("Meeko returned no molecule setup")
    result = PDBQTWriterLegacy.write_string(setups[0])
    if isinstance(result, tuple):
        text, ok = result[0], result[1]
        err = result[2] if len(result) > 2 else ""
        if not ok:
            raise PrepError("Meeko PDBQT writer: %s" % one_line(err))
    else:
        text = result
    if "ROOT" not in text or "ATOM" not in text:
        raise PrepError("Meeko produced an empty PDBQT")
    return text


# ----------------------------------------------------------------------------
# one compound (runs in a child process)
# ----------------------------------------------------------------------------
def process_compound(row, mol, args):
    frags = Chem.GetMolFrags(mol, asMols=True, sanitizeFrags=False)
    row["fragments_in"] = len(frags)
    if args.keep_largest:
        parent = max(frags, key=lambda m: m.GetNumHeavyAtoms())
    else:
        parent = mol
    dim = input_dim(parent)
    row["input_dim"] = dim

    try:
        Chem.SanitizeMol(parent)
    except Exception as exc:
        raise PrepError("sanitization failed: %s" % one_line(exc))

    odd = sorted({a.GetSymbol() for a in parent.GetAtoms() if a.GetAtomicNum() not in NONMETALS})
    if odd and args.skip_metals:
        raise PrepError("metal-containing, skipped (%s)" % ",".join(odd))

    if dim == "3D":
        Chem.AssignStereochemistryFrom3D(parent)
    else:
        if parent.GetNumConformers():
            Chem.AssignChiralTypesFromBondDirs(parent)
        Chem.AssignStereochemistry(parent, cleanIt=True, force=True)

    n0 = parent.GetNumAtoms()
    ref_sig = signature(parent, n0)
    ref_cip = cip_labels(parent)
    row["heavy_atoms"] = parent.GetNumHeavyAtoms()
    row["net_charge"] = Chem.GetFormalCharge(parent)
    try:
        row["smiles"] = Chem.MolToSmiles(Chem.RemoveHs(parent))
    except Exception:
        row["smiles"] = ""

    if dim == "3D" and not args.force_3d:
        mol_h = Chem.AddHs(parent, addCoords=True)
    else:
        work = Chem.Mol(parent)
        work.RemoveAllConformers()
        mol_h = Chem.AddHs(work)
        if not embed_3d(mol_h, args.seed):
            raise PrepError("3D embedding failed")

    if signature(mol_h, n0) != ref_sig:
        raise PrepError("atom/bond check failed: structure changed during preparation")
    new_cip = cip_labels(mol_h, from_3d=True)
    for idx, label in ref_cip.items():
        if new_cip.get(idx) != label:
            raise PrepError("stereochemistry check failed at atom %d" % idx)

    stem = row["file"]
    for key in list(mol_h.GetPropNames(includePrivate=True, includeComputed=True)):
        try:
            mol_h.ClearProp(key)
        except Exception:
            pass
    mol_h.SetProp("_Name", row["name"])
    mol_h.SetProp("source_index", str(row["index"]))
    writer = Chem.SDWriter(os.path.join(args.output, "sdf", stem + ".sdf"))
    writer.write(mol_h)
    writer.close()
    Chem.MolToPDBFile(mol_h, os.path.join(args.output, "pdb", stem + ".pdb"))

    pdbqt = make_pdbqt(mol_h)
    with open(os.path.join(args.output, "pdbqt", stem + ".pdbqt"), "w") as fh:
        fh.write(pdbqt)
    m = re.search(r"TORSDOF\s+(\d+)", pdbqt)
    row["torsions"] = m.group(1) if m else ""

    row["status"] = "ok"
    if odd:
        row["message"] = "contains non-organic element(s): %s" % ",".join(odd)


def child_main(conn, row, mol, args):
    RDLogger.DisableLog("rdApp.*")
    t0 = time.time()
    try:
        process_compound(row, mol, args)
    except PrepError as exc:
        row["status"] = "failed"
        row["message"] = one_line(exc)
    except Exception as exc:
        row["status"] = "failed"
        row["message"] = one_line("%s: %s" % (type(exc).__name__, exc))
    row["seconds"] = round(time.time() - t0, 2)
    try:
        conn.send(row)
    finally:
        conn.close()


# ----------------------------------------------------------------------------
# bookkeeping
# ----------------------------------------------------------------------------
def new_row(idx, name, stem):
    row = {c: "" for c in COLUMNS}
    row.update(index=idx, name=name, file=stem, status="failed")
    return row


def append_summary(path, row):
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow({c: row.get(c, "") for c in COLUMNS})


def read_summary(path):
    rows = {}
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                try:
                    rows[int(r["index"])] = r
                except Exception:
                    pass
    return rows


def finalize_tables(out):
    summary = os.path.join(out, "summary.csv")
    rows = read_summary(summary)
    ordered = [rows[k] for k in sorted(rows)]
    with open(summary, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        for r in ordered:
            w.writerow({c: r.get(c, "") for c in COLUMNS})
    with open(os.path.join(out, "failed.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["index", "name", "status", "message", "smiles"])
        for r in ordered:
            if r.get("status") != "ok":
                w.writerow([r.get("index"), r.get("name"), r.get("status"), r.get("message"), r.get("smiles")])
    n_ok = sum(1 for r in ordered if r.get("status") == "ok")
    return len(ordered), n_ok, len(ordered) - n_ok


def count_records(path):
    n = 0
    with open(path, "rb") as fh:
        for line in fh:
            if line.startswith(b"$$$$"):
                n += 1
    return n


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_run_info(args, total, n_rows, n_ok, n_failed, elapsed, stopped):
    lines = [
        "Ligand preparation run",
        "Date            : %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "Host            : %s" % platform.platform(),
        "Python          : %s" % platform.python_version(),
        "RDKit           : %s" % rdkit.__version__,
        "Meeko           : %s" % pkg_version("meeko"),
        "Input SDF       : %s" % args.input,
        "Input SHA-256   : %s" % sha256_of(args.input),
        "Records in SDF  : %d" % args.total_records,
        "Records targeted: %d" % total,
        "Options         : keep_largest_fragment=%s force_3d=%s skip_metals=%s seed=%d "
        "timeout=%ds jobs=%d limit=%d name_field=%s resume=%s"
        % (args.keep_largest, args.force_3d, args.skip_metals, args.seed,
           args.timeout, args.jobs, args.limit, args.name_field or "auto", args.resume),
        "3D method       : ETKDGv3 (2D input only), no energy minimisation",
        "PDBQT           : Meeko, Gasteiger charges, nonpolar H merged, polar H kept",
        "Rows in summary : %d   ok: %d   not ok: %d" % (n_rows, n_ok, n_failed),
        "Elapsed (s)     : %.1f" % elapsed,
        "Stopped early   : %s" % ("yes" if stopped else "no"),
    ]
    with open(os.path.join(args.output, "run_info.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------
def parse_args():
    p = argparse.ArgumentParser(description="SDF -> 3D SDF/PDB/PDBQT with RDKit + Meeko (no Open Babel)")
    p.add_argument("-i", "--input", required=True, help="input SDF (may hold thousands of structures)")
    p.add_argument("-o", "--output", required=True, help="output folder")
    p.add_argument("--limit", type=int, default=0, help="only the first N records (0 = all)")
    p.add_argument("--jobs", type=int, default=2, help="parallel compounds")
    p.add_argument("--timeout", type=int, default=60, help="seconds allowed per compound (covers the 3D build)")
    p.add_argument("--seed", type=int, default=42, help="ETKDG random seed")
    p.add_argument("--name-field", default="", help="SDF property that holds the compound name")
    p.add_argument("--keep-all-fragments", dest="keep_largest", action="store_false",
                   help="do not strip salts / counterions")
    p.add_argument("--force-3d", action="store_true", help="rebuild 3D even when the input is already 3D")
    p.add_argument("--skip-metals", action="store_true", help="skip metal-containing compounds")
    p.add_argument("--resume", action="store_true", help="skip compounds already prepared in the output folder")
    p.add_argument("--stop-file", default="", help="stop cleanly when this file appears")
    p.set_defaults(keep_largest=True)
    return p.parse_args()


def main():
    args = parse_args()
    if os.name == "nt":
        emit("ERROR: run this script inside WSL / Linux, not in Windows Python.")
        return 2
    args.input = os.path.abspath(args.input)
    args.output = os.path.abspath(args.output)
    if not os.path.isfile(args.input):
        emit("ERROR: input file not found: %s" % args.input)
        return 2
    for sub in ("sdf", "pdb", "pdbqt"):
        os.makedirs(os.path.join(args.output, sub), exist_ok=True)
    if args.stop_file and os.path.exists(args.stop_file):
        os.remove(args.stop_file)

    summary_path = os.path.join(args.output, "summary.csv")
    if args.resume:
        old = read_summary(summary_path)
        done = {i for i, r in old.items()
                if r.get("status") == "ok"
                and os.path.exists(os.path.join(args.output, "pdbqt", r.get("file", "") + ".pdbqt"))}
    else:
        done = set()
        for f in ("summary.csv", "failed.csv"):
            fp = os.path.join(args.output, f)
            if os.path.exists(fp):
                os.remove(fp)

    read_path, n_bad_lines = ensure_utf8(args.input, args.output)
    if n_bad_lines:
        emit("INFO %d line(s) held non-UTF-8 characters; a converted copy was written to %s" % (n_bad_lines, read_path))
    args.total_records = count_records(read_path)
    total = args.total_records
    if args.limit > 0:
        total = min(total, args.limit)
    width = max(4, len(str(max(total, 1))))
    emit("INFO RDKit %s | Meeko %s | Python %s" % (rdkit.__version__, pkg_version("meeko"), platform.python_version()))
    emit("INFO records in SDF: %d, targeted: %d, jobs: %d, timeout: %ds" % (args.total_records, total, args.jobs, args.timeout))
    emit("TOTAL %d" % total)

    suppl = Chem.SDMolSupplier(read_path, sanitize=False, removeHs=False, strictParsing=False)
    ctx = mp.get_context("fork")
    t_start = time.time()
    state = {"done": 0, "stopped": False}

    def record(row):
        append_summary(summary_path, row)
        state["done"] += 1
        emit("\t".join(["RESULT", str(row["index"]), one_line(row["name"]).replace("\t", " "),
                        row["status"], str(row["input_dim"]), str(row["seconds"]),
                        one_line(row["message"]).replace("\t", " ")]))
        emit("PROGRESS %d %d" % (state["done"], total))

    def items():
        for idx, mol in enumerate(suppl, 1):
            if args.limit > 0 and idx > args.limit:
                return
            yield idx, mol

    it = items()
    exhausted = False
    running = []  # [proc, conn, start, row]
    try:
        while True:
            if args.stop_file and os.path.exists(args.stop_file):
                state["stopped"] = True
                break

            while not exhausted and len(running) < max(1, args.jobs):
                try:
                    idx, mol = next(it)
                except StopIteration:
                    exhausted = True
                    break
                if mol is None:
                    row = new_row(idx, "", "%0*d_unreadable" % (width, idx))
                    row["message"] = "SDF record could not be parsed"
                    record(row)
                    continue
                name = get_name(mol, idx, args.name_field)
                stem = "%0*d_%s" % (width, idx, safe_name(name))
                row = new_row(idx, name, stem)
                if idx in done:
                    state["done"] += 1
                    emit("PROGRESS %d %d" % (state["done"], total))
                    continue
                parent_conn, child_conn = ctx.Pipe(duplex=False)
                proc = ctx.Process(target=child_main, args=(child_conn, row, mol, args))
                proc.start()
                child_conn.close()
                running.append([proc, parent_conn, time.time(), row])

            if not running and exhausted:
                break

            for entry in list(running):
                proc, conn, started, row = entry
                result = None
                if conn.poll():
                    try:
                        result = conn.recv()
                    except EOFError:
                        result = None
                    proc.join(5)
                    if result is None:
                        row["message"] = "worker process ended without a result"
                        result = row
                elif not proc.is_alive():
                    if conn.poll():
                        continue
                    row["message"] = "worker process crashed (exit code %s)" % proc.exitcode
                    result = row
                elif time.time() - started > args.timeout:
                    proc.terminate()
                    proc.join(5)
                    if proc.is_alive():
                        proc.kill()
                        proc.join()
                    row["status"] = "timeout"
                    row["seconds"] = round(time.time() - started, 2)
                    row["message"] = "no result within %d s (3D build too hard or structure too large)" % args.timeout
                    result = row
                if result is not None:
                    running.remove(entry)
                    conn.close()
                    record(result)
            time.sleep(0.02)
    except KeyboardInterrupt:
        state["stopped"] = True
    finally:
        for proc, conn, _, _ in running:
            if proc.is_alive():
                proc.terminate()
                proc.join(5)

    n_rows, n_ok, n_failed = finalize_tables(args.output)
    write_run_info(args, total, n_rows, n_ok, n_failed, time.time() - t_start, state["stopped"])
    if state["stopped"]:
        emit("STOPPED by user. Use Resume to continue from where it stopped.")
    emit("DONE ok=%d failed=%d rows=%d" % (n_ok, n_failed, n_rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
