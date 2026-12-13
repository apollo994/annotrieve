#!/usr/bin/env python3
"""Step 2: BUSCO on the protein set of one annotation, written by prepare_proteins.py.

Usage:
    python run_busco_proteins.py <annotation_id> <busco_lineage> [--cpu N] [--force]

Reads proteins/<annotation_id>.faa and writes
    results/<annotation_id>_<lineage>/BUSCO_<annotation_id>.tsv     summary row
    results/<annotation_id>_<lineage>/busco_<lineage>/              BUSCO output
<busco_lineage> is a lineage name or the path to a downloaded lineage folder (then --offline).

A run that already has its summary is skipped unless --force. A BUSCO folder left by an
interrupted run is overwritten. No network access: a missing protein set is an error.
"""

import argparse
import csv
import logging
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent                      # paper/analyses/busco
PROTEINS_DIR = HERE / "proteins"
RESULTS_DIR = HERE / "results"

logger = logging.getLogger(__name__)

BUSCO_HEADER = ["annotation_id", "lineage", "busco_count", "complete",
                "single", "duplicated", "fragmented", "missing"]


def run(cmd, step, stdout=None, cwd=None):
    """Run a command, exit with its stderr on failure."""
    logger.info(f"{step}: {' '.join(str(c) for c in cmd)}")
    result = subprocess.run(cmd, stdout=stdout, stderr=subprocess.PIPE, text=True, cwd=cwd)
    if result.returncode != 0:
        sys.exit(f"{step} failed (exit code {result.returncode}):\n{result.stderr}")
    return result


def run_busco(proteins, lineage, outdir, cpu, force):
    """Run BUSCO in protein mode. Returns the BUSCO output folder."""
    lineage_is_dir = Path(lineage).is_dir()
    if lineage_is_dir:
        lineage = str(Path(lineage).resolve())  # BUSCO runs from outdir
    lineage_name = Path(lineage).name if lineage_is_dir else lineage
    out_name = f"busco_{lineage_name}"

    cmd = ["busco", "-m", "protein", "-i", str(proteins), "-l", lineage,
           "--cpu", str(cpu), "--out_path", str(outdir), "-o", out_name]
    if lineage_is_dir:
        cmd.append("--offline")
    if force:
        cmd.append("-f")
    run(cmd, "busco", cwd=outdir)
    return outdir / out_name


def parse_busco_results(busco_dir):
    """Parse the BUSCO short summary (same fields as BUSCO-tracker)."""
    summary_files = list(busco_dir.glob("short_summary.*.txt"))
    if not summary_files:
        sys.exit(f"BUSCO summary file not found in {busco_dir}")
    content = summary_files[0].read_text()

    def find(pattern, cast):
        m = re.search(pattern, content, re.IGNORECASE)
        return cast(m.group(1)) if m else "NA"

    return {
        "lineage": find(r"lineage dataset is: (\S+)", str),
        "busco_count": find(r"(\d+)\s+total BUSCO", int),
        "complete": find(r"C:(\d+(?:\.\d+)?)%", float),
        "single": find(r"S:(\d+(?:\.\d+)?)%", float),
        "duplicated": find(r"D:(\d+(?:\.\d+)?)%", float),
        "fragmented": find(r"F:(\d+(?:\.\d+)?)%", float),
        "missing": find(r"M:(\d+(?:\.\d+)?)%", float),
    }


def finish(outdir, annotation_id, busco_dir):
    """Write the summary TSV."""
    results = parse_busco_results(busco_dir)
    busco_tsv = outdir / f"BUSCO_{annotation_id}.tsv"
    with open(busco_tsv, "w", newline="") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(BUSCO_HEADER)
        writer.writerow([annotation_id] + [results[k] for k in BUSCO_HEADER[1:]])

    logger.info(f"Done: {results}")
    logger.info(f"Summary written to {busco_tsv}")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("annotation_id", help="Annotrieve annotation ID")
    parser.add_argument("lineage", help="BUSCO lineage name or path to a lineage folder")
    parser.add_argument("--cpu", type=int, default=8, help="BUSCO threads (default: 8)")
    parser.add_argument("--force", action="store_true", help="run again even if the summary exists")
    args = parser.parse_args()

    if shutil.which("busco") is None:
        sys.exit("busco not found on PATH")
    proteins = PROTEINS_DIR / f"{args.annotation_id}.faa"
    if not proteins.exists():
        sys.exit(f"{proteins} not found: run prepare_proteins.py for this annotation first")

    outdir = RESULTS_DIR / f"{args.annotation_id}_{Path(args.lineage).name}"
    summary = outdir / f"BUSCO_{args.annotation_id}.tsv"
    if summary.exists() and not args.force:
        logger.info(f"{summary} exists: skipped")
        return
    outdir.mkdir(parents=True, exist_ok=True)

    busco_dir = run_busco(proteins, args.lineage, outdir, args.cpu, force=True)
    finish(outdir, args.annotation_id, busco_dir)


if __name__ == "__main__":
    main()
