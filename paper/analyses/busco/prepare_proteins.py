#!/usr/bin/env python3
"""Step 1: the protein sets of the annotations of one assembly, downloading the assembly once.

Usage:
    python prepare_proteins.py <assembly_accession> <annotation_id> [<annotation_id> ...]

Everything is looked up in the datafreeze, by exact accession (GCA_ and GCF_ copies of an assembly
are different files with different sequence names, so they are never shared):

1. the assembly FASTA (assemblies.csv download_url) is downloaded once, checked against the
   md5checksums.txt of its NCBI folder, and decompressed once;
2. for each annotation, which must belong to that assembly in the freeze, the GFF
   (annotations.csv source_file_info.url_path) is downloaded and the MD5 of its uncompressed
   content must equal source_file_info.uncompressed_md5: the protein set derives from exactly the
   annotation the freeze describes;
3. its sequence names are matched to the assembly's (annocli alias);
4. the proteins are extracted as BUSCO-tracker does: clean the GFF, gffread, longest protein per gene;
5. proteins/<annotation_id>.tsv (provenance) and proteins/<annotation_id>.faa are written, each
   under a temporary name first, so a protein file exists only once it is complete.

Downloads resume where a dropped connection left them (curl --continue-at -) and are retried with
growing waits. Work happens in a temporary folder on node-local disk ($TMPDIR), removed at the
end. An annotation that fails leaves no protein file and does not stop the others; the exit code is
1 if any failed.

Requires curl, annocli, gffread and awk on the PATH.
"""

import argparse
import gzip
import hashlib
import logging
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import pandas as pd


HERE = Path(__file__).resolve().parent                      # paper/analyses/busco
FREEZE_DIR = HERE.parents[1] / "datafreeze_261210"
PROTEINS_DIR = HERE / "proteins"

ATTEMPTS = 6          # curl invocations per file; each resumes the partial file
BACKOFF = 30          # seconds, doubled after each failed attempt (with jitter)
CURL = ["curl", "--fail", "--silent", "--show-error", "--location",
        "--retry", "3", "--retry-all-errors", "--retry-delay", "10",
        "--connect-timeout", "60",
        "--speed-limit", "10000", "--speed-time", "120"]  # give up on a stalled transfer

PROVENANCE = ["annotation_id", "assembly_accession", "gff_url", "gff_uncompressed_md5",
              "assembly_url", "assembly_md5", "seqids", "seqids_renamed", "seqids_unmatched",
              "proteins", "annocli_version", "created"]

logger = logging.getLogger(__name__)


# Cleans a GFF3 before protein extraction with gffread
# (BUSCO-tracker scripts/clean_gff.awk).
CLEAN_GFF_AWK = r"""
# - Drops features on MT/chrM and features with '?' strand
# - TOGA2: escapes commas in column 9 (they crash gffread)
# - gene -> CDS without a transcript level: adds one mRNA per CDS ID
# - Drops CDS attached directly to a pseudogene
# Assumes gene and pseudogene lines precede their CDS lines, as in NCBI GFFs.

BEGIN { FS = OFS = "\t" }

/^#/ { print; next }

$1 == "MT" || $1 == "chrM" || $7 == "?" { next }

$2 == "TOGA2" { gsub(/,/, "%2C", $9) }

$3 == "pseudogene" && match($9, /ID=[^;]+/) { pseudogene[substr($9, RSTART + 3, RLENGTH - 3)] = 1 }

$3 == "CDS" && match($9, /Parent=[^;]+/) && (substr($9, RSTART + 7, RLENGTH - 7) in pseudogene) { next }

$3 == "gene" && match($9, /ID=[^;]+/) {
    gene_span[substr($9, RSTART + 3, RLENGTH - 3)] = $4 OFS $5
}

$3 == "CDS" && match($9, /Parent=[^;]+/) && (substr($9, RSTART + 7, RLENGTH - 7) in gene_span) {
    parent = substr($9, RSTART + 7, RLENGTH - 7)
    tx = match($9, /ID=[^;]+/) ? "tx-" substr($9, RSTART + 3, RLENGTH - 3) : "tx-" parent
    if (!(tx in added)) {
        added[tx] = 1
        print $1, $2, "mRNA", gene_span[parent], ".", $7, ".", "ID=" tx ";Parent=" parent
    }
    sub(/Parent=[^;]+/, "Parent=" tx, $9)
}

{ print }
"""

# Selects the longest protein per gene
# (BUSCO-tracker scripts/longest_transcript_per_gene.awk).
LONGEST_TRANSCRIPT_AWK = r"""
FNR == 1 { file_num++ }

# Pass 1 (GFF3): transcript -> parent gene
file_num == 1 {
    if (/^#/)                                  next
    if ($3 != "mRNA" && $3 != "transcript")    next

    id = ""; parent = ""
    n = split($9, attrs, ";")
    for (i = 1; i <= n; i++) {
        if (attrs[i] ~ /^ID=/)     id     = substr(attrs[i], 4)
        if (attrs[i] ~ /^Parent=/) parent = substr(attrs[i], 8)
    }
    if (id != "" && parent != "") transcript_parent[id] = parent
    next
}

# Pass 2 (FAA): store sequences and count amino acids
file_num == 2 {
    if (/^>/) {
        current         = substr($1, 2)
        fasta_header[current] = $0
        aa_count[current]     = 0
        fasta_seq[current]    = ""
    } else {
        gsub(/[[:space:]]/, "")
        aa_count[current] += length($0)
        fasta_seq[current]  = fasta_seq[current] $0
    }
    next
}

END {
    for (tid in transcript_parent) {
        gid = transcript_parent[tid]
        if (!(gid in longest_transcript) || aa_count[tid] > aa_count[longest_transcript[gid]])
            longest_transcript[gid] = tid
    }
    for (gid in longest_transcript) {
        tid = longest_transcript[gid]
        if (tid in fasta_header) {
            print fasta_header[tid]
            print fasta_seq[tid]
        }
    }
}
"""


# --- helpers --------------------------------------------------------------------------------------

def run(cmd, step, stdout=None, cwd=None):
    """Run a command, exit with its stderr on failure."""
    logger.info(f"{step}: {' '.join(str(c) for c in cmd)}")
    result = subprocess.run(cmd, stdout=stdout, stderr=subprocess.PIPE, text=True, cwd=cwd)
    if result.returncode != 0:
        sys.exit(f"{step} failed (exit code {result.returncode}):\n{result.stderr}")
    return result


def gunzip(src, dest):
    """Decompress src to dest if it is gzipped, else copy it."""
    opener = gzip.open if str(src).endswith(".gz") else open
    with opener(src, "rb") as fin, open(dest, "wb") as fout:
        shutil.copyfileobj(fin, fout)


def md5_of(path, uncompress=False):
    opener = gzip.open if uncompress else open
    digest = hashlib.md5()
    with opener(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(url, dest, expected_md5, uncompressed=False):
    """Download ``url`` to ``dest`` until its MD5 (of the uncompressed content if ``uncompressed``)
    is ``expected_md5``. Failed transfers resume; a complete file with the wrong MD5 starts over."""
    for attempt in range(1, ATTEMPTS + 1):
        result = subprocess.run(CURL + ["--continue-at", "-", "--output", str(dest), url],
                                stderr=subprocess.PIPE, text=True)
        if result.returncode == 0:
            try:
                found = md5_of(dest, uncompress=uncompressed)
            except (OSError, EOFError, gzip.BadGzipFile) as e:  # truncated or corrupted gzip
                found = f"unreadable ({e})"
            if found == expected_md5:
                return
            problem = f"MD5 {found}, expected {expected_md5}"
            dest.unlink(missing_ok=True)  # the next attempt starts from scratch
        else:
            problem = f"curl exit code {result.returncode}: {result.stderr.strip()}"
            if result.returncode in (33, 36):  # range request refused: restart from scratch
                dest.unlink(missing_ok=True)
        if attempt == ATTEMPTS:
            raise RuntimeError(f"download of {url} failed after {ATTEMPTS} attempts: {problem}")
        wait = BACKOFF * 2 ** (attempt - 1) * random.uniform(0.5, 1.5)
        logger.warning(f"{url}: {problem}; retrying in {wait:.0f}s ({attempt}/{ATTEMPTS})")
        time.sleep(wait)


def assembly_md5(download_url):
    """MD5 of the assembly FASTA, from md5checksums.txt in the same NCBI folder."""
    folder, name = download_url.rsplit("/", 1)
    url = f"{folder}/md5checksums.txt"
    for attempt in range(1, ATTEMPTS + 1):
        result = subprocess.run(CURL + [url], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if result.returncode == 0:
            break
        problem = f"curl exit code {result.returncode}: {result.stderr.strip()}"
        if attempt == ATTEMPTS:
            raise RuntimeError(f"cannot read {url} after {ATTEMPTS} attempts: {problem}")
        wait = BACKOFF * 2 ** (attempt - 1) * random.uniform(0.5, 1.5)
        logger.warning(f"{url}: {problem}; retrying in {wait:.0f}s ({attempt}/{ATTEMPTS})")
        time.sleep(wait)
    for line in result.stdout.splitlines():
        md5, _, path = line.partition("  ")
        if path.strip().lstrip("./") == name:
            return md5
    raise RuntimeError(f"{name} not listed in {folder}/md5checksums.txt")


def fasta_names(path):
    """First word of every FASTA header."""
    with open(path) as f:
        return {line[1:].split()[0] for line in f if line.startswith(">") and line[1:].split()}


def gff_seqids(path):
    with open(path) as f:
        return {line.split("\t", 1)[0] for line in f if line.strip() and not line.startswith("#")}


def write_atomic(path, text):
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


# --- one annotation -------------------------------------------------------------------------------

def annotation_proteins(record, fasta, names, work, provenance):
    """Download, check, rename and extract the proteins of one annotation into PROTEINS_DIR."""
    annotation_id = record["annotation_id"]
    url, md5 = record["source_file_info.url_path"], record["source_file_info.uncompressed_md5"]

    gff_gz = work / f"{annotation_id}.gff.gz"
    fetch(url, gff_gz, md5, uncompressed=True)
    gff = work / f"{annotation_id}.gff"
    gunzip(gff_gz, gff)
    gff_gz.unlink()

    aliased = work / f"{annotation_id}.alias.gff"
    run(["annocli", "alias", str(gff), str(fasta), "--output", str(aliased)], "alias")
    mappings = Path(f"{aliased}.aliasMappings.tsv")
    renamed = sum(1 for line in mappings.read_text().splitlines() if line.strip()) if mappings.exists() else 0
    seqids = gff_seqids(gff)
    unmatched = sorted(gff_seqids(aliased) - names)

    clean_awk, longest_awk = work / "clean_gff.awk", work / "longest_transcript_per_gene.awk"
    clean_awk.write_text(CLEAN_GFF_AWK)
    longest_awk.write_text(LONGEST_TRANSCRIPT_AWK)
    clean = work / f"{annotation_id}.clean.gff"
    with open(clean, "w") as f:
        run(["awk", "-f", str(clean_awk), str(aliased)], "clean_gff", stdout=f)
    # -S writes stop codons as '*': BUSCO rejects '.' when deciding the input is protein
    all_proteins = work / f"{annotation_id}.all.faa"
    run(["gffread", "-g", str(fasta), "-S", "-y", str(all_proteins), str(clean)], "gffread")
    longest = work / f"{annotation_id}.longest.faa"
    with open(longest, "w") as f:
        run(["awk", "-f", str(longest_awk), str(clean), str(all_proteins)], "longest_isoforms", stdout=f)

    # BUSCO refuses '/' and '"' in the first word of FASTA headers
    lines = [re.sub(r'[/"]', "_", line) if line.startswith(">") else line
             for line in longest.read_text().splitlines(keepends=True)]
    n_proteins = sum(line.startswith(">") for line in lines)
    if n_proteins == 0:
        raise RuntimeError(f"no proteins extracted ({len(unmatched)} of {len(seqids)} seqids unmatched)")

    row = {"annotation_id": annotation_id, "gff_url": url, "gff_uncompressed_md5": md5,
           "seqids": len(seqids), "seqids_renamed": renamed, "seqids_unmatched": len(unmatched),
           "proteins": n_proteins, **provenance}
    write_atomic(PROTEINS_DIR / f"{annotation_id}.tsv",
                 "\t".join(PROVENANCE) + "\n" + "\t".join(str(row[k]) for k in PROVENANCE) + "\n")
    write_atomic(PROTEINS_DIR / f"{annotation_id}.faa", "".join(lines))  # last: marks the set done
    logger.info(f"{annotation_id}: {n_proteins:,} proteins; {renamed} of {len(seqids)} seqids renamed, "
                f"{len(unmatched)} unmatched{' (' + ', '.join(unmatched[:5]) + ')' if unmatched else ''}")


# --- main -----------------------------------------------------------------------------------------

def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("assembly_accession", help="exact accession, e.g. GCA_000258655.2")
    parser.add_argument("annotation_ids", nargs="+", help="Annotrieve annotation IDs on that assembly")
    args = parser.parse_args()

    for tool in ("curl", "annocli", "gffread", "awk"):
        if shutil.which(tool) is None:
            sys.exit(f"{tool} not found on PATH")

    annotations = pd.read_csv(FREEZE_DIR / "annotations.csv", dtype=str, index_col="annotation_id",
                              usecols=["annotation_id", "assembly_accession", "source_file_info.url_path",
                                       "source_file_info.uncompressed_md5"])
    assemblies = pd.read_csv(FREEZE_DIR / "assemblies.csv", dtype=str, index_col="assembly_accession",
                             usecols=["assembly_accession", "download_url"])
    asm = args.assembly_accession
    if asm not in assemblies.index:
        sys.exit(f"{asm} is not in the datafreeze assemblies")
    records, failed = [], []
    for annotation_id in args.annotation_ids:
        if annotation_id not in annotations.index:
            logger.error(f"{annotation_id}: not in the datafreeze annotations")
            failed.append(annotation_id)
        elif annotations.at[annotation_id, "assembly_accession"] != asm:
            logger.error(f"{annotation_id}: annotates {annotations.at[annotation_id, 'assembly_accession']}, not {asm}")
            failed.append(annotation_id)
        else:
            records.append({"annotation_id": annotation_id, **annotations.loc[annotation_id].to_dict()})

    PROTEINS_DIR.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"proteins_{asm}_") as work:  # in $TMPDIR: node-local
        work = Path(work)
        if records:
            url = assemblies.at[asm, "download_url"]
            logger.info(f"{asm}: downloading {url}")
            md5 = assembly_md5(url)
            fasta_gz, fasta = work / "assembly.fna.gz", work / "assembly.fna"
            fetch(url, fasta_gz, md5)
            gunzip(fasta_gz, fasta)
            fasta_gz.unlink()
            names = fasta_names(fasta)
            logger.info(f"{asm}: {len(names):,} sequences")
            provenance = {"assembly_accession": asm, "assembly_url": url, "assembly_md5": md5,
                          "annocli_version": version("annocli"),
                          "created": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        for record in records:
            try:
                annotation_proteins(record, fasta, names, work, provenance)
            except (Exception, SystemExit) as e:  # run() exits on a failed command
                logger.error(f"{record['annotation_id']}: {e}")
                failed.append(record["annotation_id"])

    if failed:
        sys.exit(f"{len(failed)} of {len(args.annotation_ids)} annotations failed: {', '.join(failed)}")
    logger.info(f"{asm}: done, {len(records)} protein sets in {PROTEINS_DIR}")


if __name__ == "__main__":
    main()
