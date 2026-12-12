"""Table 1: annotations, assemblies and species in Annotrieve by source.

Data (datafreeze): annotations.csv, ncbi_genbank_assemblies.csv and taxons.csv.

Counting follows figures 1 and 2:
- Annotations: one per annotation record.
- Assemblies: distinct accessions without the GCA_/GCF_ prefix or the version (utils.accession_key),
  so the GenBank and RefSeq copies of an assembly, and its versions, count once.
- Species: the species NCBI assigns to the assembly (ncbi_genbank_assemblies.species_taxid, which
  merges subspecies, strains, breeds and cultivars into their species), as in figure 1. Assemblies
  missing from NCBI's current GenBank list take the species from the Annotrieve taxonomy: the
  first ancestor ranked species (or "organism", Annotrieve's rank for annotated taxa), else the
  annotated taxon itself.
- All sources: the same counts over every source, each assembly or species counted once.

Output: figures/tables/table_01_annotation_sources.tsv

Usage:
    python table_01_annotation_sources.py
"""

import argparse
from pathlib import Path

import pandas as pd

import utils

NAME = "table_01_annotation_sources"
SOURCE = "source_file_info.database"
ROWS = {  # annotations.csv source -> table row, in table order
    "GenBank": "NCBI GenBank",
    "Ensembl": "Ensembl",
    "RefSeq": "NCBI RefSeq",
    "CommunityRegistry": "Community Registry",
}
ALL = "All sources"


def species_from_taxonomy(taxids):
    """``{taxid: species taxid}`` from the Annotrieve taxonomy, for taxa NCBI's list cannot place."""
    taxons = utils.load("taxons", ["taxid", "rank", "parent_id", "scientific_name"]).set_index("taxid")
    species = {}
    for taxid in taxids:
        node = taxons.at[taxid, "parent_id"]
        species[taxid] = taxid
        while node in taxons.index and node != taxons.at[node, "parent_id"]:
            if taxons.at[node, "rank"] in ("species", "organism"):
                species[taxid] = node
                break
            node = taxons.at[node, "parent_id"]
        name = lambda t: taxons.at[t, "scientific_name"]
        print(f"  not in NCBI's list: {name(taxid)} [{taxid}] -> {name(species[taxid])} [{species[taxid]}]")
    return species


def load():
    annotations = utils.load("annotations", ["annotation_id", "assembly_accession", "taxid", SOURCE])
    annotations["assembly"] = utils.accession_key(annotations["assembly_accession"])
    ncbi = utils.load("ncbi_genbank_assemblies", ["assembly_accession", "species_taxid"])
    ncbi_species = dict(zip(utils.accession_key(ncbi["assembly_accession"]), ncbi["species_taxid"]))
    annotations["species"] = annotations["assembly"].map(ncbi_species)
    missing = annotations["species"].isna()
    print(f"{annotations.loc[missing, 'assembly'].nunique()} annotated assemblies not in NCBI's GenBank list:")
    fallback = species_from_taxonomy(annotations.loc[missing, "taxid"].unique())
    annotations.loc[missing, "species"] = annotations.loc[missing, "taxid"].map(fallback)
    return annotations


def table(annotations):
    def counts(frame):
        return pd.Series({"Annotations": frame["annotation_id"].nunique(),
                          "Assemblies": frame["assembly"].nunique(),
                          "Species": frame["species"].nunique()})
    rows = {label: counts(annotations[annotations[SOURCE] == source]) for source, label in ROWS.items()}
    rows[ALL] = counts(annotations)
    return pd.DataFrame(rows).T.rename_axis("Source")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--outdir", type=Path, default=utils.FIGURES_DIR / "tables",
                        help="output directory (default figures/tables/)")
    args = parser.parse_args()
    result = table(load())
    print(result.to_string(formatters={c: "{:,}".format for c in result.columns}))
    args.outdir.mkdir(parents=True, exist_ok=True)
    path = args.outdir / f"{NAME}.tsv"
    result.to_csv(path, sep="\t")
    print(f"Saved {path}")


if __name__ == "__main__":
    main()
