"""Write the commands of the two-step lineage-specific BUSCO run, for the runs that have no result yet.

1. LINEAGES maps a taxid to the closest BUSCO odb12 lineage.
2. A run is one annotation and one lineage: every datafreeze annotation (annotations.csv) whose
   taxon lineage contains a LINEAGES taxid, unless it has no eukaryota BUSCO (busco.complete
   empty): without it there is nothing to compare the lineage-specific result with. Nested taxa
   give one run each: a primate runs with primates_odb12 and with mammalia_odb12.
3. Runs that already have results/<annotation_id>_<lineage>/BUSCO_<annotation_id>.tsv are done.
   For the others two command files are written, one command per line, run from this folder:
     commands_proteins.txt  step 1, one line per assembly: prepare_proteins.py with the
                            annotations on it that have no proteins/<annotation_id>.faa yet
     commands_busco.txt     step 2, one line per run: run_busco_proteins.py

Running it again after a submission lists only what is still missing. --all ignores results/ and
proteins/ and writes every command, as in an empty folder: a rerun from scratch.

--sample N picks N assemblies spread over source databases and lineages (a pilot), from runs that
have no results folder at all, so it never collides with runs still in progress elsewhere.

Usage:
    python build_commands.py
    python build_commands.py --all
    python build_commands.py --sample 20 --prefix pilot_
"""

import argparse
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent                      # paper/analyses/busco
FREEZE_DIR = HERE.parents[1] / "datafreeze_261210"
PROTEINS_DIR = HERE / "proteins"
RESULTS_DIR = HERE / "results"

# taxid -> (taxon name, closest odb12 lineage)
LINEAGES = {
    "40674": ("Mammalia", "mammalia_odb12"),
    "9443": ("Primates", "primates_odb12"),
    "37572": ("Papilionoidea", "papilionoidea_odb12"),
    "4070": ("Solanaceae", "solanales_odb12"),
    "4930": ("Saccharomyces", "saccharomycetes_odb12"),
}

LINEAGES_DIR = "/no_backup/rg/references/busco_downloads/lineages"
ENV = "busco-annotrieve"
CPU = 8  # = --cpus-per-task of the BUSCO step


def all_runs():
    """One row per run: annotation_id, lineage, assembly_accession, database."""
    annotations = pd.read_csv(FREEZE_DIR / "annotations.csv", dtype=str,
                              usecols=["annotation_id", "taxid", "taxon_lineage", "busco.complete",
                                       "assembly_accession", "source_file_info.database"])
    no_busco = annotations["busco.complete"].isna()
    print(f"{no_busco.sum():,} of {len(annotations):,} annotations without eukaryota BUSCO (ignored)")
    annotations = annotations[~no_busco]
    lineage_taxids = annotations["taxon_lineage"].str.split(";")
    runs = []
    for taxid, (name, lineage) in LINEAGES.items():
        under = lineage_taxids.map(lambda taxids: taxid in taxids) | (annotations["taxid"] == taxid)
        print(f"{name} ({taxid}) -> {lineage}: {under.sum():,} annotations")
        runs.append(annotations.loc[under, ["annotation_id", "assembly_accession", "source_file_info.database"]]
                    .assign(lineage=lineage))
    return (pd.concat(runs, ignore_index=True).rename(columns={"source_file_info.database": "database"})
            .sort_values(["lineage", "annotation_id"], ignore_index=True))


def sample_assemblies(runs, n, seed=0):
    """``n`` assemblies, taken in turn from each (database, lineage) group."""
    queues = [list(group["assembly_accession"].drop_duplicates().sample(frac=1, random_state=seed))
              for _, group in runs.groupby(["database", "lineage"])]
    picked = []
    while len(picked) < n and any(queues):
        for queue in queues:
            while queue and queue[0] in picked:
                queue.pop(0)
            if queue and len(picked) < n:
                picked.append(queue.pop(0))
    return picked


def activate(env):
    return f"source ~/miniconda3/etc/profile.d/conda.sh && conda activate {env} && "


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--lineages-dir", default=LINEAGES_DIR,
                        help=f"folder of the downloaded BUSCO lineages (default {LINEAGES_DIR})")
    parser.add_argument("--env", default=ENV, help=f"conda env with BUSCO (default {ENV})")
    parser.add_argument("--cpu", type=int, default=CPU, help=f"BUSCO threads per run (default {CPU})")
    parser.add_argument("--sample", type=int, help="only this many assemblies (a pilot)")
    parser.add_argument("--prefix", default="", help="prefix of the two command files")
    parser.add_argument("--all", action="store_true",
                        help="ignore existing results and proteins: every command, as in an empty folder")
    args = parser.parse_args()

    def exists(path):
        return path.exists() and not args.all

    runs = all_runs()
    done = [exists(RESULTS_DIR / f"{a}_{l}" / f"BUSCO_{a}.tsv")
            for a, l in zip(runs["annotation_id"], runs["lineage"])]
    todo = runs[~pd.Series(done, index=runs.index)]
    print(f"{len(runs):,} runs: {sum(done):,} done, {len(todo):,} to do")

    if args.sample:
        fresh = [not exists(RESULTS_DIR / f"{a}_{l}") for a, l in zip(todo["annotation_id"], todo["lineage"])]
        picked = sample_assemblies(todo[fresh], args.sample)
        todo = todo[todo["assembly_accession"].isin(picked)]
        print(f"sample: {len(picked)} assemblies, {len(todo)} runs")
        print(todo.groupby(["database", "lineage"]).size().to_string())

    need = todo.drop_duplicates("annotation_id")
    need = need[[not exists(PROTEINS_DIR / f"{a}.faa") for a in need["annotation_id"]]]
    proteins = [f"{activate(args.env)}python prepare_proteins.py {asm} {' '.join(sorted(group['annotation_id']))}"
                for asm, group in need.groupby("assembly_accession")]
    busco = [f"{activate(args.env)}python run_busco_proteins.py {a} {Path(args.lineages_dir) / l} --cpu {args.cpu}"
             for a, l in zip(todo["annotation_id"], todo["lineage"])]

    for name, commands, what in ((f"{args.prefix}commands_proteins.txt", proteins,
                                  f"{len(need):,} annotations on {len(proteins):,} assemblies"),
                                 (f"{args.prefix}commands_busco.txt", busco, f"{len(busco):,} runs")):
        (HERE / name).write_text("".join(f"{c}\n" for c in commands))
        print(f"Wrote {name}: {what}")


if __name__ == "__main__":
    main()
