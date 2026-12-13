"""Does the annotation pipeline change summary statistics more than biology does?

Ported from OLD/analyses/pipeline_vs_taxonomy/00_pipeline_vs_taxonomy.ipynb (combined figure only).

Data (datafreeze only):
- annotations.csv: database, provider, pipeline name, release date, taxid and lineage of each annotation.
  Two pipelines are compared:
    NCBI EGAP          RefSeq annotations by NCBI RefSeq with the NCBI Eukaryotic Genome Annotation
                       Pipeline (EGAPx and annotation propagation left out), on assemblies whose
                       refseq_category (assemblies.csv) is "reference genome";
    Ensembl Genebuild  Ensembl annotations made by Ensembl Genebuild (BRAKER and community imports
                       left out).
  An assembly is kept when both pipelines annotated exactly the same assembly version (GCF_X.v and
  GCA_X.v); the latest release of each pipeline is used.
- annotation_features_statistics.csv: summaries of protein-coding genes (level gene_category, name
  coding) and mRNAs (level transcript_type, name mRNA) of those annotations: 12 metrics (METRICS).
  Values that are missing or not positive are left out (log2 is undefined), per metric.
- Species are counted as in figures 1 and 4 (utils.species_taxids). A species with several assemblies
  (Canis lupus: dog and Mexican wolf) gets the mean log2 value of its assemblies, per pipeline.
- taxons.csv: rank of each lineage taxon, giving each species its genus, family, order, class and phylum.

Statistics, per metric, on log2 values:
- pipeline effect: |log2(EGAP / Genebuild)| of each species (same assembly, two pipelines);
- between species: for every pair of species, the closest rank they share (genus ... phylum; "> phylum"
  when none; a rank missing from a lineage never matches, so the pair falls to a coarser rank) and
    NCBI EGAP          |log2(EGAP_i / EGAP_j)|
    Ensembl Genebuild  |log2(Genebuild_i / Genebuild_j)|
    different pipelines  |log2(EGAP_i / Genebuild_j)| and |log2(Genebuild_i / EGAP_j)| (both
                       directions): what a comparison of two species annotated by different pipelines sees.

Two kinds of panel:
  values     one metric, titled with its name: EGAP and Genebuild values, one point per species with
             a faint line joining the two pipelines, boxplot on top (log scale);
  distances  boxplots of |log2 fold change| (whiskers to 1.5 IQR, outliers not drawn): first the
             same species (the pipeline effect, one grey box), then at each closest shared rank the
             species pairs compared across pipelines (grey), within NCBI EGAP (green) and within
             Ensembl Genebuild (blue); the number of species, or species pairs, is in the tick labels.
Main figure: A, the values of all 12 metrics (4 rows x 3); B and C, the distances of coding genes and
mean exon length. The panels of A are aligned on a grid. All-metrics figure: values and distances of
each metric side by side, two metrics per row.
Every panel is fitted to its own part of the figure (utils.fit_subfigure), at any --width/--height,
with a strip on its left kept clear for its letter. How often EGAP gives the larger value and the
median paired EGAP / Genebuild ratio are in the table, not on the figure.

Outputs:
    figures/{pdf,png}/05_pipeline_vs_taxonomy.*      values of all metrics; distances of coding genes
                                                     and mean exon length
    figures/{pdf,png}/05_pipeline_vs_taxonomy_ALL.*  values and distances of all 12 metrics
    figures/tables/05_pipeline_vs_taxonomy.tsv       the numbers drawn: one row per metric, comparison
        and rank (rank "species": the pipeline effect, n = species; other ranks: n = species pairs;
        median, q25, q75 of |log2FC|), with, for the pipeline effect, the fraction of species where
        EGAP is larger and the median paired ratio.

Usage:
    python 05_pipeline_vs_taxonomy.py
    python 05_pipeline_vs_taxonomy.py --width 174 --height 130 --all-width 174 --all-height 240 --outdir /tmp/test

--width/--height size the main figure, --all-width/--all-height the all-metrics one (meant for a full
page: below about 170 mm wide its four panels per row no longer fit).
"""

import textwrap

import cnsplots as cns
import numpy as np
import pandas as pd
from matplotlib import cbook, ticker
from matplotlib.collections import LineCollection
from matplotlib.colors import to_rgba
from matplotlib.patches import Patch
from matplotlib.transforms import Bbox

import utils

NAME = "05_pipeline_vs_taxonomy"
WIDTH = utils.FULL_WIDTH   # mm
HEIGHT = 130               # mm: main figure
ALL_WIDTH = utils.FULL_WIDTH  # mm: all metrics (four panels per row need about 170 mm)
ALL_HEIGHT = 240           # mm: all metrics
MAIN_METRICS = ("coding_gene_count", "mrna_exon_length")
METRICS_PER_ROW = 2        # in the _ALL figure
MAIN_WIDTH_RATIOS = (1.4, 1)  # main figure: values of all metrics, distances
VALUES_GRID = (4, 3)          # main figure: rows, columns of the values panels
ALL_WIDTH_RATIOS = (1.3, 1.5)  # all-metrics figure: values, distances of one metric
TITLE_WRAP = 20               # characters per line of a values panel title
LEGEND_ROW_HEIGHT = 4      # mm per legend row, in the strip at the top (+1 mm)

PIPELINES = {  # key -> label, colour (the database colours of figures 1-2)
    "RefSeq": ("NCBI EGAP", utils.SOURCES["RefSeq"][1]),
    "Ensembl": ("Ensembl Genebuild", utils.SOURCES["Ensembl"][1]),
}
# distance series -> label, colour; in drawing order within each rank
SERIES = {"different": ("Different pipelines (EGAP vs Genebuild)", utils.NEUTRAL), **PIPELINES}
# legend: one entry per colour, for the points (values) and the boxes (distances) alike
LEGEND = (*PIPELINES, "different")
BOX_FILL_ALPHA = 0.35
RANKS = ["genus", "family", "order", "class", "phylum"]
RELATIONSHIPS = RANKS + ["> phylum"]  # closest shared rank, finest first
# metric -> label; every protein-coding gene / mRNA summary (min/max left out: single extreme features)
METRICS = {
    "coding_gene_count": "Coding genes",
    "coding_gene_length": "Mean coding gene length (bp)",
    "mrna_count": "mRNAs",
    "mrna_per_gene": "mRNAs per coding gene",
    "mrna_length": "Mean mRNA genomic span (bp)",
    "exons_per_mrna": "Exons per mRNA",
    "mrna_exon_length": "Mean exon length (bp)",
    "mrna_spliced_length": "Mean spliced mRNA length (bp)",
    "cds_per_mrna": "CDS segments per mRNA",
    "cds_segment_length": "Mean CDS segment length (bp)",
    "cds_concat_length": "Mean CDS length per mRNA (bp)",
    "utr_length": "Mean UTR length per mRNA (bp)",
}
POINT_SIZE = 2      # pt^2
JITTER = 0.08       # x jitter of the points (boxes are 0.5 wide)
OFFSET = 0.27       # x offset between the three distance boxes of a rank
BOX_WIDTH = 0.22    # width of a distance box (ranks are 1 apart)
SEED = 0
LETTER_SPACE = 3.5      # mm kept clear at the left of every panel for its letter
SHORT_YLABEL_BELOW = 45  # mm: rows lower than this label distances |log2 FC|, clear of the panel letter
LOG_125_DECADES = 1.2  # widest range (decades) labelled in 1-2-5 steps; wider ranges get powers of 10


# --- data -----------------------------------------------------------------------------------------

def pipeline_of(annotations):
    """``RefSeq`` (NCBI EGAP), ``Ensembl`` (Ensembl Genebuild) or None, per annotation."""
    name = annotations["source_file_info.pipeline.name"].fillna("").str.lower()
    db = annotations["source_file_info.database"]
    egap = ((db == "RefSeq") & (annotations["source_file_info.provider"] == "NCBI RefSeq")
            & name.str.contains("eukaryotic genome annotation pipeline") & ~name.str.contains("egapx"))
    genebuild = (db == "Ensembl") & (name == "ensembl genebuild")
    return pd.Series(np.select([egap, genebuild], ["RefSeq", "Ensembl"], None), index=annotations.index)


def paired_annotations():
    """The latest EGAP and Genebuild annotation of every assembly version annotated by both."""
    annotations = utils.load("annotations", [
        "annotation_id", "assembly_accession", "organism_name", "taxid", "taxon_lineage",
        "source_file_info.database", "source_file_info.provider", "source_file_info.pipeline.name",
        "source_file_info.release_date"])
    annotations["pipeline"] = pipeline_of(annotations)
    annotations = annotations[annotations["pipeline"].notna()]
    category = utils.load("assemblies", ["assembly_accession", "refseq_category"])
    reference = set(category.loc[category["refseq_category"] == "reference genome", "assembly_accession"])
    annotations = annotations[(annotations["pipeline"] == "Ensembl")
                              | annotations["assembly_accession"].isin(reference)].copy()
    print(f"{(annotations['pipeline'] == 'RefSeq').sum():,} NCBI EGAP annotations on reference genomes, "
          f"{(annotations['pipeline'] == 'Ensembl').sum():,} Ensembl Genebuild annotations")
    annotations["assembly"] = utils.assembly_key(annotations["assembly_accession"])
    latest = (annotations.sort_values(["source_file_info.release_date", "annotation_id"])
              .drop_duplicates(["assembly", "pipeline"], keep="last"))
    both = latest.groupby("assembly")["pipeline"].nunique().loc[lambda s: s == 2].index
    paired = latest[latest["assembly"].isin(both)].reset_index(drop=True)
    print(f"{len(both):,} assembly versions annotated by both pipelines")
    return paired


def metrics(annotation_ids):
    """METRICS of each annotation (rows: annotation_id); NaN when missing or not positive."""
    stats = utils.load("annotation_features_statistics")
    stats = stats[stats["annotation_id"].isin(annotation_ids)]

    def table(level, name):
        rows = stats[(stats["level"] == level) & (stats["name"] == name)].set_index("annotation_id")
        if rows.index.duplicated().any():
            raise SystemExit(f"several {level}/{name} rows for one annotation")
        return rows.drop(columns=["level", "name"]).apply(pd.to_numeric, errors="coerce").reindex(annotation_ids)

    gene, mrna = table("gene_category", "coding"), table("transcript_type", "mRNA")
    n_mrna = mrna["total_count"]
    df = pd.DataFrame({
        "coding_gene_count": gene["total_count"],
        "coding_gene_length": gene["length_stats.mean"],
        "mrna_count": n_mrna,
        "mrna_per_gene": n_mrna / mrna["associated_genes.total_count"],
        "mrna_length": mrna["length_stats.mean"],
        "exons_per_mrna": mrna["exon_stats.total_count"] / n_mrna,
        "mrna_exon_length": mrna["exon_stats.length.mean"],
        "mrna_spliced_length": mrna["exon_stats.concatenated_length.mean"],
        "cds_per_mrna": mrna["cds_stats.total_count"] / n_mrna,
        "cds_segment_length": mrna["cds_stats.length.mean"],
        "cds_concat_length": mrna["cds_stats.concatenated_length.mean"],
    })
    df["utr_length"] = df["mrna_spliced_length"] - df["cds_concat_length"]
    return df[list(METRICS)].where(df > 0)


def species_table(paired):
    """One row per species: name, lineage ranks and log2 value of each metric for each pipeline.

    Columns ``<pipeline>_<metric>`` hold log2 values, averaged over the species' assemblies.
    """
    paired = paired.assign(species=utils.species_taxids(paired))
    values = np.log2(metrics(paired["annotation_id"]))
    values.index = paired.index
    log2 = (pd.concat([paired[["species", "pipeline"]], values], axis=1)
            .groupby(["species", "pipeline"]).mean().unstack("pipeline"))
    log2.columns = [f"{p}_{m}" for m, p in log2.columns]

    egap = paired[paired["pipeline"] == "RefSeq"]  # one row per assembly
    for species, group in egap.groupby("species"):
        if len(group) > 1:
            print(f"  species {species} has {len(group)} assemblies, averaged: "
                  + ", ".join(f"{a} ({o})" for a, o in zip(group["assembly_accession"], group["organism_name"])))
    first = egap.drop_duplicates("species").set_index("species")
    taxons = utils.load("taxons", ["taxid", "rank", "scientific_name"])
    rank = dict(zip(taxons["taxid"], taxons["rank"]))
    lineages = first["taxon_lineage"].str.split(";")
    ranks = pd.DataFrame({r: lineages.map(lambda taxids: next((t for t in taxids if rank.get(t) == r), None))
                          for r in RANKS})
    print(f"{len(first):,} species from {len(egap):,} assemblies; species without a taxon at rank: "
          f"{ranks.isna().sum().to_dict()}")
    name = dict(zip(taxons["taxid"], taxons["scientific_name"]))
    print("species per phylum:", ranks["phylum"].map(name).value_counts().to_dict())
    return first[["organism_name"]].join(ranks).join(log2)


def relationships(species):
    """Pair indices (i < j) and the closest shared rank of each pair (index into RELATIONSHIPS)."""
    i, j = np.triu_indices(len(species), k=1)
    closest = np.full(len(i), len(RANKS))                  # "> phylum"
    for k, rank in reversed(list(enumerate(RANKS))):       # finest rank last, so it wins
        taxa = species[rank].to_numpy()
        closest[(taxa[i] == taxa[j]) & pd.notna(taxa[i])] = k
    print(f"{len(i):,} species pairs:", dict(zip(RELATIONSHIPS, np.bincount(closest, minlength=len(RELATIONSHIPS)))))
    return i, j, closest


def comparison(key):
    """Table label of a distance series (SERIES key)."""
    label = SERIES[key][0]
    return label if key == "different" else f"Same pipeline: {label}"


def summarise(species, pairs):
    """Per metric: the pipeline effect and the three between-species distances by shared rank.

    Keeps every distance (``effect_values``; ``distances[series][rank]``) for the boxplots.

    Returns ``{metric: dict}`` for drawing and the long table written to figures/tables/.
    """
    i, j, closest = pairs
    out, rows = {}, []

    def quartiles(x):
        return dict(zip(("q25", "median", "q75"), np.quantile(x, [0.25, 0.5, 0.75]) if len(x) else [np.nan] * 3))

    for metric in METRICS:
        refseq = species[f"RefSeq_{metric}"].to_numpy()
        ensembl = species[f"Ensembl_{metric}"].to_numpy()
        valid = np.isfinite(refseq) & np.isfinite(ensembl)
        diff = (refseq - ensembl)[valid]
        effect = {"n": int(valid.sum()), **quartiles(np.abs(diff)),
                  "frac_egap_larger": (diff > 0).mean(), "median_ratio": 2 ** np.median(diff)}
        rows.append({"metric": metric, "comparison": f"same assembly, {comparison('different')}",
                     "rank": "species", **effect})
        ok = valid[i] & valid[j]
        distances = {
            "different": np.concatenate([np.abs(refseq[i] - ensembl[j]), np.abs(ensembl[i] - refseq[j])]),
            "RefSeq": np.abs(refseq[i] - refseq[j]),
            "Ensembl": np.abs(ensembl[i] - ensembl[j]),
        }
        by_rank, n_pairs = {}, [int((ok & (closest == k)).sum()) for k in range(len(RELATIONSHIPS))]
        for key, d in distances.items():
            rel = np.tile(closest, len(d) // len(closest))
            keep = np.tile(ok, len(d) // len(closest))
            by_rank[key] = [d[keep & (rel == k)] for k in range(len(RELATIONSHIPS))]
            for relationship, n, x in zip(RELATIONSHIPS, n_pairs, by_rank[key]):
                rows.append({"metric": metric, "comparison": f"between species, {comparison(key)}",
                             "rank": relationship, "n": n, **quartiles(x)})
        out[metric] = {"effect": effect, "effect_values": np.abs(diff), "distances": by_rank,
                       "n_pairs": n_pairs, "values": (refseq[valid], ensembl[valid])}
    table = pd.DataFrame(rows).rename(columns={"median": "median_abs_log2fc", "q25": "q25_abs_log2fc",
                                               "q75": "q75_abs_log2fc"})
    return out, table


# --- drawing --------------------------------------------------------------------------------------

def short_count(n):
    return f"{n / 1000:.1f}k" if n >= 1000 else f"{n}"


def log_axis(axis, low, high):
    """Log axis with plain tick labels: 1-2-5 steps, or powers of 10 over a wide range.

    Thousands are separated (5,000), and written as 20k from 10,000 up.
    """
    subs = (1, 2, 5) if np.log10(high / low) <= LOG_125_DECADES else (1,)
    axis.set_major_locator(ticker.LogLocator(base=10, subs=subs))
    axis.set_major_formatter(lambda v, _: f"{v / 1000:g}k" if v >= 10_000
                             else f"{v:,.0f}" if v >= 1 else f"{v:g}")
    axis.set_minor_formatter(ticker.NullFormatter())


def point_jitter(summaries):
    """``{metric: x offset of each point (species x pipeline)}``, drawn once so that every fitting
    pass, and both figures, place the points alike."""
    rng = np.random.default_rng(SEED)
    return {metric: rng.uniform(-JITTER, JITTER, size=(len(s["values"][0]), len(PIPELINES)))
            for metric, s in summaries.items()}


def box_panel(subfig, metric, summary, jitter):
    """Values of one metric, titled with its name.

    Box statistics (quartiles, 1.5 IQR whiskers) are computed on log2 values, like every statistic
    here, then drawn back on the log axis.
    """
    ax = subfig.add_subplot()
    pos = np.arange(1, len(PIPELINES) + 1)
    xs = pos + jitter
    ys = 2 ** np.column_stack(summary["values"])
    ax.add_collection(LineCollection(np.stack([xs, ys], axis=-1), colors=utils.NEUTRAL, linewidths=0.2,
                                     alpha=0.25, zorder=1))
    for k, (_, color) in enumerate(PIPELINES.values()):
        ax.scatter(xs[:, k], ys[:, k], s=POINT_SIZE, color=color, alpha=0.6, linewidth=0, zorder=2)
    stats = cbook.boxplot_stats(list(summary["values"]))
    for s in stats:
        s.update({k: 2 ** s[k] for k in ("mean", "med", "q1", "q3", "cilo", "cihi", "whislo", "whishi")})
    style = {"color": "black", "linewidth": 0.8}
    ax.bxp(stats, positions=pos, widths=0.5, showfliers=False, zorder=3, patch_artist=True,
           boxprops={"facecolor": "none", "edgecolor": "black", "linewidth": 0.8},
           whiskerprops=style, capprops=style, medianprops=style)
    ax.set_xlim(0.5, len(pos) + 0.5)
    ax.set_xticks(pos, [label.split()[-1] for label, _ in PIPELINES.values()])
    ax.set_yscale("log")
    log_axis(ax.yaxis, ys.min(), ys.max())
    ax.set_title("\n".join(textwrap.wrap(METRICS[metric], TITLE_WRAP)))
    return ax


def boxes(ax, data, positions, color):
    """Small filled boxplots of ``data`` (one array per position) in ``color``, without outliers."""
    line = {"color": color, "linewidth": 0.6}
    ax.boxplot(data, positions=positions, widths=BOX_WIDTH, showfliers=False, showcaps=False,
               patch_artist=True, manage_ticks=False,
               boxprops={"facecolor": to_rgba(color, BOX_FILL_ALPHA), "edgecolor": color, "linewidth": 0.6},
               whiskerprops=line, medianprops={"color": utils.INK, "linewidth": 0.8})


def distance_panel(subfig, summary, short_label, title=None):
    """Same species (pipeline effect), then the three distances at each closest shared rank."""
    ax = subfig.add_subplot()
    if title:
        ax.set_title(title)
    boxes(ax, [summary["effect_values"]], [0], SERIES["different"][1])
    positions = np.arange(1, len(RELATIONSHIPS) + 1)
    for k, (key, (_, color)) in enumerate(SERIES.items()):
        boxes(ax, summary["distances"][key], positions + (k - 1) * OFFSET, color)
    ax.axvline(0.5, color=utils.GRID, linewidth=0.6, zorder=0)  # same species | between species
    labels = [f"species ({summary['effect']['n']})"] + [
        f"{r} ({short_count(c)})" for r, c in zip(RELATIONSHIPS, summary["n_pairs"])]
    ax.set_xticks(np.arange(len(labels)), labels, rotation=35, ha="right", rotation_mode="anchor")
    ax.set_xlim(-0.5, len(labels) - 0.5)
    ax.set_ylim(bottom=0)
    ax.set_xlabel("Closest shared rank (pairs)")
    ax.set_ylabel(r"|log$_2$ FC|" if short_label else r"|log$_2$ fold change|")
    utils.ygrid(ax)
    return ax


def add_legend(target, ncol):
    """The legend, centred in ``target`` (a figure or subfigure), in ``ncol`` columns."""
    handles = [Patch(facecolor=to_rgba(SERIES[key][1], BOX_FILL_ALPHA), edgecolor=SERIES[key][1],
                     linewidth=0.6) for key in LEGEND]
    return target.legend(handles, [SERIES[key][0] for key in LEGEND], loc="center", ncol=ncol,
                         frameon=False, handlelength=2, columnspacing=1.5, borderaxespad=0)


def legend_strip(fig, pad_mm=1.0):
    """Height (mm) of the legend strip at the top of ``fig``, and its number of columns.

    All entries in one row if that fits the figure width, else two per row.
    """
    n = len(LEGEND)
    legend = add_legend(fig, n)
    fig.canvas.draw()
    width = legend.get_window_extent(fig.canvas.get_renderer()).width
    legend.remove()
    ncol = n if width <= fig.bbox.width - 2 * pad_mm / 25.4 * fig.dpi else -(-n // 2)
    return LEGEND_ROW_HEIGHT * -(-n // ncol) + 1, ncol


def align_grid(axes):
    """Line up a grid of axes from separate subfigures: shared row tops/bottoms, column lefts/rights.

    ``axes`` is a list of rows. Every axes only shrinks to the common box (the innermost edges),
    so whatever was fitted inside its subfigure stays inside.
    """
    def display(ax):
        return ax.get_position().transformed(ax.get_figure().transSubfigure)

    extents = [[display(ax) for ax in row] for row in axes]
    n_cols = max(map(len, extents))
    tops = [min(b.y1 for b in row) for row in extents]
    bottoms = [max(b.y0 for b in row) for row in extents]
    lefts = [max(row[c].x0 for row in extents if c < len(row)) for c in range(n_cols)]
    rights = [min(row[c].x1 for row in extents if c < len(row)) for c in range(n_cols)]
    for r, row in enumerate(axes):
        for c, ax in enumerate(row):
            box = Bbox.from_extents(lefts[c], bottoms[r], rights[c], tops[r])
            ax.set_position(box.transformed(ax.get_figure().transSubfigure.inverted()))


def main_figure(summaries, width, height):
    """A: values of every metric on a grid; B, C: distances of coding genes and mean exon length."""
    fig = cns.figure(width=width, height=height, unit="mm")
    legend_height, ncol = legend_strip(fig)
    legend, body = utils.panels(fig, [legend_height, height - legend_height - utils.PANEL_GAP], vertical=True)
    add_legend(legend, ncol)
    left, right = utils.panels(body, MAIN_WIDTH_RATIOS)

    n_rows, n_cols = VALUES_GRID
    jitter = point_jitter(summaries)
    grid = []
    for r, row in enumerate(utils.panels(left, [1] * n_rows, vertical=True)):
        grid.append([])
        for c, cell in enumerate(utils.panels(row, [1] * n_cols)):
            metric = list(METRICS)[r * n_cols + c]
            grid[-1].append(utils.fit_subfigure(
                fig, cell, lambda sf: box_panel(sf, metric, summaries[metric], jitter[metric]),
                left_pad_mm=LETTER_SPACE if c == 0 else None))
    align_grid(grid)
    utils.panel_label(left, "A")

    right_height = (height - legend_height - utils.PANEL_GAP * 2) / len(MAIN_METRICS)
    for letter, panel, metric in zip("BC", utils.panels(right, [1] * len(MAIN_METRICS), vertical=True),
                                     MAIN_METRICS):
        title = METRICS[metric].removesuffix(" (bp)")
        utils.fit_subfigure(fig, panel, lambda sf: distance_panel(sf, summaries[metric],
                                                                  right_height < SHORT_YLABEL_BELOW, title),
                            left_pad_mm=LETTER_SPACE)
        utils.panel_label(panel, letter)
    return fig


def all_figure(summaries, width, height, per_row=METRICS_PER_ROW):
    """Legend strip, then ``per_row`` metrics per row: values and distances of each.

    Rows lower than SHORT_YLABEL_BELOW mm label the distances |log2 FC|.
    """
    fig = cns.figure(width=width, height=height, unit="mm")
    names = list(METRICS)
    n_rows = -(-len(names) // per_row)
    legend_height, ncol = legend_strip(fig)
    row_height = (height - legend_height - utils.PANEL_GAP * n_rows) / n_rows
    short_label = row_height < SHORT_YLABEL_BELOW
    legend, *rows = utils.panels(fig, [legend_height] + [row_height] * n_rows, vertical=True)
    add_legend(legend, ncol)
    jitter = point_jitter(summaries)
    letters = iter("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    for r, row in enumerate(rows):
        cells = utils.panels(row, list(ALL_WIDTH_RATIOS) * per_row)
        for m, metric in enumerate(names[r * per_row:(r + 1) * per_row]):
            values_cell, distance_cell = cells[2 * m], cells[2 * m + 1]
            utils.fit_subfigure(fig, values_cell,
                                lambda sf: box_panel(sf, metric, summaries[metric], jitter[metric]),
                                left_pad_mm=LETTER_SPACE)
            utils.fit_subfigure(fig, distance_cell,
                                lambda sf: distance_panel(sf, summaries[metric], short_label),
                                left_pad_mm=LETTER_SPACE)
            utils.panel_label(values_cell, next(letters))
            utils.panel_label(distance_cell, next(letters))
    return fig


def main():
    def add_arguments(parser):
        parser.add_argument("--all-width", type=float, default=ALL_WIDTH,
                            help=f"width of the all-metrics figure in mm (default {ALL_WIDTH})")
        parser.add_argument("--all-height", type=float, default=ALL_HEIGHT,
                            help=f"height of the all-metrics figure in mm (default {ALL_HEIGHT})")

    args = utils.cli(__doc__, width=WIDTH, height=HEIGHT, add_arguments=add_arguments)
    species = species_table(paired_annotations())
    summaries, table = summarise(species, relationships(species))

    utils.save(main_figure(summaries, args.width, args.height), NAME, args.outdir, dpi=args.dpi)
    utils.save(all_figure(summaries, args.all_width, args.all_height), f"{NAME}_ALL", args.outdir, dpi=args.dpi)

    tables = args.outdir / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    path = tables / f"{NAME}.tsv"
    table.to_csv(path, sep="\t", index=False, float_format="%.4g")
    print(f"Saved {path}")
    main_rows = table[table["metric"].isin(MAIN_METRICS)]
    print(main_rows.pivot_table(index=["metric", "comparison"], columns="rank", values="median_abs_log2fc",
                                sort=False).round(3).to_string())


if __name__ == "__main__":
    main()
