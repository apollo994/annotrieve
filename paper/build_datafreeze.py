"""Freeze the Annotrieve catalogue and the NCBI GenBank eukaryotic assemblies, as JSON and CSV.

Annotrieve: three paginated POST calls to https://genome.crg.es/annotrieve/api/v0, each sorted on
its key so pages are stable. NCBI: the GenBank assembly_summary.txt of each eukaryotic group on the
NCBI FTP site (the "other" group, metagenomes and synthetic constructs, is left out), latest
assembly versions only. Written to datafreeze_<YYMMDD>/ (today's date by default):

    annotations.json                    /annotations, full records (list, as returned)
    assemblies.json                     /assemblies, full records
    taxons.json                         /taxons, full records (every taxid in the annotation lineages)
    annotations.csv                     one row per annotation, every field but features_statistics
    annotation_features_statistics.csv  one row per annotation x gene category / transcript type
    assemblies.csv                      one row per assembly
    taxons.csv                          one row per taxon
    ncbi_genbank_assemblies.csv         one row per current eukaryotic GenBank assembly: accession,
                                        release date (YYYY-MM-DD), taxid, species taxid, organism,
                                        assembly level, RefSeq category, NCBI group
    manifest.json                       API base, request bodies, NCBI source files (URL, Last-Modified,
                                        sha256), retrieval times, totals, sha256 of each file

CSV flattening: nested objects become dotted columns (busco.complete, source_file_info.pipeline.name),
lists are joined with ";", and objects whose keys differ between records (biotype_counts,
transcript_type_counts, root_type_counts, taxon stats) are kept as one compact JSON string.

Existing data files are never overwritten: pass a new --outdir or delete them first. --sources
adds one source to an existing freeze; its entries are merged into the existing manifest.json.

Usage:
    python build_datafreeze.py
    python build_datafreeze.py --outdir datafreeze_test
    python build_datafreeze.py --outdir datafreeze_261210 --sources ncbi
"""

import argparse
import csv
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

API = "https://genome.crg.es/annotrieve/api/v0"
PAGE_SIZE = 1000  # API maximum
TIMEOUT = 600
RETRIES = 4
CALLS = {  # endpoint -> (record key, request body without limit / offset)
    "annotations": ("annotation_id", {"sort_by": "annotation_id", "sort_order": "asc"}),
    "assemblies": ("assembly_accession", {"sort_by": "assembly_accession", "sort_order": "asc"}),
    "taxons": ("taxid", {"sort_by": "taxid", "sort_order": "asc"}),
}
JSON_VALUED = {"biotype_counts", "transcript_type_counts", "root_type_counts", "stats"}

NCBI_FTP = "https://ftp.ncbi.nlm.nih.gov/genomes/genbank"
NCBI_GROUPS = ["fungi", "invertebrate", "plant", "protozoa", "vertebrate_mammalian", "vertebrate_other"]
NCBI_COLUMNS = ["assembly_accession", "seq_rel_date", "taxid", "species_taxid", "organism_name",
                "assembly_level", "refseq_category"]


# --- fetching -------------------------------------------------------------------------------------

def request(session, method, url, what, parse=None, **kwargs):
    """``session.<method>(url)``, or ``parse(response)``, with retries and exponential backoff."""
    for attempt in range(1, RETRIES + 1):
        try:
            response = getattr(session, method)(url, timeout=TIMEOUT, **kwargs)
            response.raise_for_status()
            return parse(response) if parse else response
        except (requests.RequestException, ValueError) as error:  # ValueError: unreadable JSON
            if attempt == RETRIES:
                raise
            wait = 15 * 2 ** (attempt - 1)
            print(f"\n{what}: {error}; retrying in {wait}s", file=sys.stderr)
            time.sleep(wait)


def post(session, endpoint, body):
    return request(session, "post", f"{API}/{endpoint}", f"{endpoint} offset {body['offset']}",
                   parse=lambda response: response.json(), json=body)


def fetch_all(session, endpoint, key, body):
    """Every record of ``endpoint``; fails if the total changes or the records are not unique."""
    records, total, offset = [], None, 0
    while total is None or offset < total:
        page = post(session, endpoint, {**body, "limit": PAGE_SIZE, "offset": offset})
        if total is None:
            total = page["total"]
        elif page["total"] != total:
            raise RuntimeError(f"{endpoint}: total changed from {total} to {page['total']} while paginating")
        records += page["results"]
        offset += PAGE_SIZE
        print(f"\r{endpoint}: {len(records):,} / {total:,}", end="", flush=True)
    print()
    keys = [r[key] for r in records]
    if len(records) != total or len(set(keys)) != total:
        raise RuntimeError(f"{endpoint}: {len(records)} records, {len(set(keys))} unique, total {total}")
    return records, total


def fetch_ncbi(session):
    """Latest-version assemblies of every NCBI_GROUPS summary file, and a description of each file."""
    rows, files = [], {}
    for group in NCBI_GROUPS:
        url = f"{NCBI_FTP}/{group}/assembly_summary.txt"
        response = request(session, "get", url, url)
        lines = response.text.splitlines()  # line 1: comment, line 2: "#"-prefixed header
        header = lines[1].lstrip("#").split("\t")
        missing = set(NCBI_COLUMNS + ["version_status"]) - set(header)
        if missing:
            raise RuntimeError(f"{url}: no column {', '.join(sorted(missing))}")
        kept = 0
        for line in lines[2:]:
            fields = line.split("\t")
            if len(fields) != len(header):
                raise RuntimeError(f"{url}: {len(fields)} fields instead of {len(header)} in {line[:80]!r}")
            record = dict(zip(header, fields))
            if record["version_status"] != "latest":
                continue
            rows.append({**{c: record[c] for c in NCBI_COLUMNS},
                         "seq_rel_date": record["seq_rel_date"].replace("/", "-"), "group": group})
            kept += 1
        files[group] = {"url": url, "last_modified": response.headers.get("Last-Modified"),
                        "bytes": len(response.content), "sha256": hashlib.sha256(response.content).hexdigest(),
                        "assemblies": len(lines) - 2, "latest": kept}
        print(f"NCBI {group}: {kept:,} latest assemblies")
    accessions = [r["assembly_accession"] for r in rows]
    if len(set(accessions)) != len(accessions):
        raise RuntimeError("NCBI: an assembly accession is listed more than once")
    return sorted(rows, key=lambda r: r["assembly_accession"]), files


# --- flattening -----------------------------------------------------------------------------------

def flatten(record, prefix=""):
    flat = {}
    for name, value in record.items():
        column = prefix + name
        if isinstance(value, dict) and name not in JSON_VALUED:
            flat.update(flatten(value, column + "."))
        elif isinstance(value, dict):
            flat[column] = json.dumps(value, sort_keys=True, separators=(",", ":"))
        elif isinstance(value, list):
            flat[column] = ";".join(map(str, value))
        else:
            flat[column] = value
    return flat


def feature_statistics_rows(record):
    """One row per gene category (coding, non_coding, pseudogene) and per transcript type."""
    stats = record.get("features_statistics") or {}
    for level, section in (("gene_category", "gene_category_stats"), ("transcript_type", "transcript_type_stats")):
        for name, values in (stats.get(section) or {}).items():
            yield {"annotation_id": record["annotation_id"], "level": level, "name": name, **flatten(values or {})}


def write_csv(path, rows):
    rows = list(rows)
    columns = list(dict.fromkeys(column for row in rows for column in row))  # first-seen order
    with open(path, "x", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    print(f"  {path.name}: {len(rows):,} rows x {len(columns)} columns")


def write_json(path, data):
    with open(path, "x") as fh:
        json.dump(data, fh)
    print(f"  {path.name}: {path.stat().st_size / 1e6:.1f} MB")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --- main -----------------------------------------------------------------------------------------

def freeze_annotrieve(session, outdir, manifest):
    manifest.update({"api": API, "page_size": PAGE_SIZE, "started_at": datetime.now(timezone.utc).isoformat(),
                     "calls": {}})
    data = {}
    for endpoint, (key, body) in CALLS.items():
        started = datetime.now(timezone.utc).isoformat()
        data[endpoint], total = fetch_all(session, endpoint, key, body)
        manifest["calls"][endpoint] = {"method": "POST", "url": f"{API}/{endpoint}", "body": body,
                                       "key": key, "total": total, "retrieved_at": started}

    print(f"writing to {outdir}")
    for endpoint, records in data.items():
        write_json(outdir / f"{endpoint}.json", records)
    write_csv(outdir / "annotations.csv",
              (flatten({k: v for k, v in r.items() if k != "features_statistics"}) for r in data["annotations"]))
    write_csv(outdir / "annotation_features_statistics.csv",
              (row for r in data["annotations"] for row in feature_statistics_rows(r)))
    write_csv(outdir / "assemblies.csv", (flatten(r) for r in data["assemblies"]))
    write_csv(outdir / "taxons.csv", (flatten(r) for r in data["taxons"]))
    manifest["finished_at"] = datetime.now(timezone.utc).isoformat()
    return [f"{endpoint}.json" for endpoint in CALLS] + [
        "annotations.csv", "annotation_features_statistics.csv", "assemblies.csv", "taxons.csv"]


def freeze_ncbi(session, outdir, manifest):
    started = datetime.now(timezone.utc).isoformat()
    rows, files = fetch_ncbi(session)
    print(f"writing to {outdir}")
    write_csv(outdir / "ncbi_genbank_assemblies.csv", rows)
    manifest["ncbi"] = {"retrieved_at": started, "version_status": "latest", "total": len(rows), "sources": files}
    return ["ncbi_genbank_assemblies.csv"]


SOURCES = {"annotrieve": (freeze_annotrieve, "calls"), "ncbi": (freeze_ncbi, "ncbi")}  # -> (function, manifest key)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    default = Path(__file__).resolve().parent / f"datafreeze_{datetime.now():%y%m%d}"
    parser.add_argument("--outdir", type=Path, default=default, help=f"output folder (default {default.name})")
    parser.add_argument("--sources", nargs="+", choices=list(SOURCES), default=list(SOURCES),
                        help="sources to freeze (default: all)")
    args = parser.parse_args()
    outdir = args.outdir
    outdir.mkdir(parents=True, exist_ok=True)

    manifest_path = outdir / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    manifest.setdefault("files", {})
    frozen = [s for s in args.sources if SOURCES[s][1] in manifest]
    if frozen:
        sys.exit(f"{manifest_path} already holds {', '.join(frozen)}: use another --outdir")

    session = requests.Session()
    for source in args.sources:
        written = SOURCES[source][0](session, outdir, manifest)
        for name in written:
            path = outdir / name
            manifest["files"][name] = {"bytes": path.stat().st_size, "sha256": sha256(path)}
        manifest_path.write_text(json.dumps(manifest, indent=2))  # after each source, so a failure keeps the rest
    print("  manifest.json")


if __name__ == "__main__":
    main()
