"""Combine the lineage-specific BUSCO summaries into one TSV.

Reads every results/<annotation_id>_<lineage>/BUSCO_<annotation_id>.tsv (one header and one row,
written by run_busco_proteins.py) and writes their rows, sorted by lineage and annotation_id, under one
header to busco_lineage_specific.tsv in this folder.

Usage:
    python combine_results.py
    python combine_results.py -o other.tsv
"""

import argparse
import csv
from pathlib import Path

HERE = Path(__file__).resolve().parent                      # paper/analyses/busco
RESULTS_DIR = HERE / "results"
OUTPUT = HERE / "busco_lineage_specific.tsv"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-o", "--output", type=Path, default=OUTPUT, help=f"output TSV (default {OUTPUT.name})")
    args = parser.parse_args()

    header, rows = None, []
    for path in sorted(RESULTS_DIR.glob("*/BUSCO_*.tsv")):
        with open(path, newline="") as f:
            lines = list(csv.reader(f, delimiter="\t"))
        if len(lines) != 2:
            raise SystemExit(f"{path}: expected a header and one row, found {len(lines)} lines")
        if header is None:
            header = lines[0]
        elif lines[0] != header:
            raise SystemExit(f"{path}: header {lines[0]} differs from {header}")
        rows.append(lines[1])
    if header is None:
        raise SystemExit(f"no BUSCO_*.tsv found in {RESULTS_DIR}")

    lineage, annotation = header.index("lineage"), header.index("annotation_id")
    rows.sort(key=lambda row: (row[lineage], row[annotation]))
    with open(args.output, "w", newline="") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    print(f"Wrote {len(rows):,} rows to {args.output}")


if __name__ == "__main__":
    main()
