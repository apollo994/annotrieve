"""mRNA and lncRNA transcripts across lineages: which annotations have them, who made them, how much they vary.

Inspired by OLD/figures/04_lncrna_pcg_by_lineage.py (from OLD/analyses/lncRNA_vs_pcg), rebuilt on the
datafreeze, with the annotation, not the species, as the unit, and every annotation, not only those of
reference assemblies.

Data (datafreeze only):
- annotations.csv: database (source) and taxon lineage of every annotation. An annotation belongs to
  the first of LINEAGES (rows, top to bottom) whose taxid is in its lineage; the others are left out.
- annotation_features_statistics.csv, level transcript_type:
    mRNA     row "mRNA": number of transcripts (total_count) and of coding genes they belong to
             (associated_genes.gene_categories.coding);
    lncRNA   rows "lnc_RNA" (NCBI style) and "lncRNA" (no annotation has both): number of transcripts
             and of non-coding genes they belong to (associated_genes.gene_categories.non_coding).
             Coding genes are not counted: Ensembl also labels retained-intron transcripts of coding
             genes lnc_RNA.
  An annotation has a transcript class when it has at least one such transcript.
- Species as in figures 1, 4 and 5 (utils.species_taxids), for the provenance categories and the
  species counts of the tables.

Provenance of an annotation with lncRNA transcripts (SOURCES): its database, except that RefSeq and
Ensembl annotations of a species that has lncRNA transcripts from both RefSeq and Ensembl form
"RefSeq + Ensembl". So "RefSeq only" is a RefSeq annotation of a species without an Ensembl lncRNA
annotation, and so on.

A: % of the lineage's annotations with mRNA transcripts (blue dot) and with lncRNA transcripts (red
   square); the row labels give the number of annotations, the value next to each square the % with
   lncRNA.
B: number of mRNA genes (blue dots) and lncRNA genes (red squares) of every annotation with lncRNA
   transcripts (the annotations of C, every source), on a log axis; mRNA just above the row centre,
   lncRNA just below, jittered vertically. A black tick marks the geometric mean. Right of the axes,
   in the colour of each class: the geometric SD, 2^SD(log2 count), the typical fold deviation from
   the geometric mean. Annotations without mRNA genes have no dot and are left out of the mRNA
   statistics (log).
C: provenance of the annotations with lncRNA transcripts, % of them (n on the right).

The three panels are fitted to their part of the figure (utils.fit_subfigure) at any --width/--height,
then share their rows (utils.align_grid). One legend above them serves all three; it leaves out
sources without lncRNA annotations (Community registry, in this freeze).

Outputs:
    figures/{pdf,png}/06_lncrna_mrna_by_lineage.*
    figures/tables/06_lncrna_mrna_by_lineage.tsv         one row per lineage: annotations, with mRNA,
        with lncRNA, provenance counts of those with lncRNA
    figures/tables/06_lncrna_mrna_by_lineage_genes.tsv   one row per lineage, the annotations of B:
        annotations, species, and per gene class the annotations with such genes and the geometric mean,
        geometric SD, min, median and max of their counts

Usage:
    python 06_lncrna_mrna_by_lineage.py
    python 06_lncrna_mrna_by_lineage.py --width 174 --height 80 --outdir /tmp/test
"""

import cnsplots as cns
import numpy as np
import pandas as pd
from matplotlib import ticker
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

import utils

NAME = "06_lncrna_mrna_by_lineage"
WIDTH = utils.FULL_WIDTH  # mm
HEIGHT = 80               # mm
WIDTH_RATIOS = (1.4, 1.5, 1)  # A (with the row labels), B (with its geometric SDs), C
LEGEND_HEIGHT = 5         # mm: legend strip above the panels
LETTER_SPACE = 3.5        # mm kept clear at the left of every panel for its letter

# rows, top to bottom (taxid matched anywhere in the annotation's lineage), as in the OLD notebook
LINEAGES = {"Mammalia": "40674", "Aves": "8782", "Actinopteri": "186623",                    # vertebrates
            "Insecta": "50557", "Arachnida": "6854", "Mollusca": "6447", "Cnidaria": "6073",  # invertebrates
            "Magnoliopsida": "3398",                                                        # flowering plants
            "Ascomycota": "4890", "Basidiomycota": "5204"}                                  # fungi
LNC_TYPES = ("lnc_RNA", "lncRNA")
# transcript class -> (label, marker, colour), in A and B
TRANSCRIPTS = {"mrna": ("mRNA", "o", "#2a78d6"), "lnc": ("lncRNA", "s", "#d62728")}
BOTH = "RefSeq + Ensembl"
# provenance -> colour, in stacking order (left to right); the database colours of figures 1-2
SOURCES = {
    "RefSeq only": utils.SOURCES["RefSeq"][1],
    BOTH: "#78716c",
    "Ensembl only": utils.SOURCES["Ensembl"][1],
    "GenBank": utils.SOURCES["GenBank"][1],
    "Community registry": utils.SOURCES["CommunityRegistry"][1],
}
SEGMENT_LABEL_PT = 14   # pt a bar segment needs to carry its value ("79%" at 6 pt is ~11 pt wide)
LEFT_LABEL_PT = 20      # pt A needs left of a lncRNA marker to write its value there (else right of it)
MARKER_SIZE = 12        # pt^2: A
POINT_SIZE = 2          # pt^2: B, one point per annotation and gene class
POINT_ALPHA = 0.45
OFFSET = 0.21           # y offset of the mRNA (up) and lncRNA (down) points of B from the row centre
JITTER = 0.09           # y jitter of the points of B around their offset
MEAN_HALF = 0.11        # half height of the geometric mean ticks in B
SEED = 0
VALUE_COLOR = "#444444"


# --- data -----------------------------------------------------------------------------------------

def annotations():
    """One row per annotation in LINEAGES: id, database, species, lineage and transcript/gene counts."""
    df = utils.load("annotations", ["annotation_id", "assembly_accession", "taxid", "taxon_lineage",
                                    "source_file_info.database"])
    taxids = [{taxid, *lineage.split(";")} for taxid, lineage in zip(df["taxid"], df["taxon_lineage"])]
    df["lineage"] = [next((name for name, t in LINEAGES.items() if t in ts), None) for ts in taxids]
    print(f"{df['lineage'].notna().sum():,} of {len(df):,} annotations in the {len(LINEAGES)} lineages")
    df = df[df["lineage"].notna()].reset_index(drop=True)
    df["species"] = utils.species_taxids(df)
    df["database"] = df["source_file_info.database"]

    stats = utils.load("annotation_features_statistics",
                       ["annotation_id", "level", "name", "total_count",
                        "associated_genes.gene_categories.coding",
                        "associated_genes.gene_categories.non_coding"])
    stats = stats[stats["level"] == "transcript_type"]

    def counts(names, genes):
        rows = stats[stats["name"].isin(names)]
        if rows["annotation_id"].duplicated().any():
            raise SystemExit(f"an annotation has several of {names}: decide how to combine them")
        rows = rows.set_index("annotation_id")[["total_count", genes]].apply(pd.to_numeric)
        return rows.reindex(df["annotation_id"]).fillna(0).to_numpy().T

    df["mrna_transcripts"], df["mrna_genes"] = counts(["mRNA"], "associated_genes.gene_categories.coding")
    df["lnc_transcripts"], df["lnc_genes"] = counts(LNC_TYPES, "associated_genes.gene_categories.non_coding")
    df["has_mrna"], df["has_lnc"] = df["mrna_transcripts"] > 0, df["lnc_transcripts"] > 0
    return df


def provenance(df):
    """Provenance (SOURCES key) of each annotation with lncRNA transcripts, NaN for the others."""
    lnc = df[df["has_lnc"]]
    both = set(lnc.groupby("species")["database"].agg(set).loc[lambda s: s.map({"RefSeq", "Ensembl"}.issubset)].index)
    label = {"RefSeq": "RefSeq only", "Ensembl": "Ensembl only", "GenBank": "GenBank",
             "CommunityRegistry": "Community registry"}
    source = lnc["database"].map(label).where(~(lnc["database"].isin(["RefSeq", "Ensembl"])
                                                 & lnc["species"].isin(both)), BOTH)
    return source.reindex(df.index)


def presence_table(df):
    """Per lineage: annotations, with mRNA, with lncRNA, and the provenance of those with lncRNA."""
    table = df.groupby("lineage").agg(annotations=("annotation_id", "size"), with_mrna=("has_mrna", "sum"),
                                      with_lnc=("has_lnc", "sum")).reindex(list(LINEAGES), fill_value=0)
    sources = pd.crosstab(df["lineage"], df["source"]).reindex(index=list(LINEAGES), columns=list(SOURCES),
                                                               fill_value=0)
    assert (sources.sum(axis=1) == table["with_lnc"]).all()
    return table.join(sources)


def gene_table(points):
    """Per lineage, over the annotations drawn in B: annotations, species, and per gene class the
    annotations with such genes and the geometric mean, geometric SD, min, median and max of their counts."""
    rows = []
    for lineage in LINEAGES:
        group = points[points["lineage"] == lineage]
        row = {"lineage": lineage, "annotations": len(group), "species": group["species"].nunique()}
        for key in TRANSCRIPTS:
            x = group[f"{key}_genes"]
            log2 = np.log2(x[x > 0])
            row.update({f"n_{key}": len(log2), f"gmean_{key}": 2 ** log2.mean(),
                        f"gsd_{key}": 2 ** log2.std(ddof=1) if len(log2) > 1 else np.nan,
                        f"min_{key}": x.min(), f"median_{key}": x.median(), f"max_{key}": x.max()})
        rows.append(row)
    return pd.DataFrame(rows).set_index("lineage")


def gene_points(df):
    """Every annotation with lncRNA transcripts, with a fixed y jitter (drawn once, so every fitting
    pass is alike)."""
    points = df[df["has_lnc"]].copy()
    points["jitter"] = np.random.default_rng(SEED).uniform(-JITTER, JITTER, len(points))
    return points


def check(df, table, genes):
    """Panels A, B and C count the same annotations: B and C hold exactly A's annotations with lncRNA."""
    assert (genes["annotations"] == table["with_lnc"]).all(), "B and A count different annotations"
    assert (table[list(SOURCES)].sum(axis=1) == table["with_lnc"]).all(), "C and A count different annotations"
    assert (df.groupby("lineage").size().reindex(list(LINEAGES)) == table["annotations"]).all()


# --- drawing --------------------------------------------------------------------------------------

def rows(ax):
    """One row per lineage, first on top; no y ticks. Returns the row positions."""
    y = np.arange(len(LINEAGES))[::-1]
    ax.set_ylim(-0.6, len(LINEAGES) - 0.4)
    ax.tick_params(axis="y", length=0)
    return y


def dumbbell(ax, y, values):
    """A grey line joining the two transcript classes of each row, and the coloured marker of each."""
    a, b = (values[key] for key in TRANSCRIPTS)
    ax.hlines(y, np.fmin(a, b), np.fmax(a, b), color="#d1d1d1", linewidth=1.2, zorder=1)
    for key, (_, marker, color) in TRANSCRIPTS.items():
        ax.scatter(values[key], y, s=MARKER_SIZE, marker=marker, color=color, edgecolor="white",
                   linewidth=0.4, zorder=3)


def xgrid(ax):
    ax.grid(axis="x", color=utils.GRID, linewidth=0.5)
    ax.set_axisbelow(True)


def presence_panel(subfig, table):
    ax = subfig.add_subplot()
    y = rows(ax)
    pct = {key: 100 * table[f"with_{key}"] / table["annotations"].replace(0, np.nan) for key in TRANSCRIPTS}
    dumbbell(ax, y, pct)
    xlim = (-5, 105)
    points_per_pct = ax.get_window_extent().width * 72 / subfig.figure.dpi / (xlim[1] - xlim[0])
    for yy, v in zip(y, pct["lnc"]):  # lncRNA value left of its marker, or right of it if no room
        left = (v - xlim[0]) * points_per_pct >= LEFT_LABEL_PT
        ax.annotate(f"{v:.0f}%", (v, yy), xytext=(-4 if left else 4, 0), textcoords="offset points",
                    ha="right" if left else "left", va="center", fontsize=utils.SMALL_FONT_SIZE,
                    color=VALUE_COLOR, zorder=4,
                    bbox=None if left else {"facecolor": "white", "edgecolor": "none", "pad": 0.3})
    ax.set(xlim=xlim, xticks=[0, 50, 100], xlabel="Annotations (%)",
           title="Annotations with transcripts")
    ax.set_yticks(y, [f"{name} ({n:,})" for name, n in zip(LINEAGES, table["annotations"])])
    xgrid(ax)
    return ax


def source_panel(subfig, table):
    ax = subfig.add_subplot()
    y = rows(ax)
    counts = table[list(SOURCES)]
    pct = 100 * counts.div(counts.sum(axis=1).replace(0, np.nan), axis=0).fillna(0)
    left = np.zeros(len(LINEAGES))
    points_per_pct = ax.get_window_extent().width * 72 / subfig.figure.dpi / 100  # final size: margins are set
    for source, color in SOURCES.items():
        width = pct[source].to_numpy()
        ax.barh(y, width, left=left, height=0.7, color=color, edgecolor="white", linewidth=0.5)
        for yy, x0, w in zip(y, left, width):
            if w * points_per_pct >= SEGMENT_LABEL_PT:  # the value fits in its segment
                ax.text(x0 + w / 2, yy, f"{w:.0f}%", ha="center", va="center", fontsize=utils.SMALL_FONT_SIZE,
                        color="white")
        left += width
    for yy, n in zip(y, counts.sum(axis=1)):
        ax.annotate(f"n = {n:,}", (100, yy), xytext=(2, 0), textcoords="offset points", va="center",
                    fontsize=utils.SMALL_FONT_SIZE, color=VALUE_COLOR, annotation_clip=False)
    ax.set(xlim=(0, 100), xticks=[0, 50, 100], xlabel="lncRNA annotations (%)",
           title="lncRNA provenance")
    ax.tick_params(axis="y", labelleft=False)
    ax.spines["left"].set_visible(False)
    return ax


def gene_panel(subfig, points, genes):
    """Gene counts of every annotation with lncRNA (``points``), with the geometric SDs of ``genes``
    (gene_table) on the right."""
    ax = subfig.add_subplot()
    y = rows(ax)
    row = points["lineage"].map(dict(zip(LINEAGES, y)))
    for sign, (key, (_, marker, color)) in zip((1, -1), TRANSCRIPTS.items()):
        x = points[f"{key}_genes"]
        keep = x > 0  # log axis
        ax.scatter(x[keep], (row + sign * OFFSET + points["jitter"])[keep], s=POINT_SIZE, marker=marker,
                   color=color, alpha=POINT_ALPHA, linewidth=0, zorder=2)
        gmean = genes[f"gmean_{key}"].to_numpy()
        ax.vlines(gmean, y + sign * OFFSET - MEAN_HALF, y + sign * OFFSET + MEAN_HALF, color=utils.INK,
                  linewidth=0.8, zorder=3)
        for yy, gsd in zip(y, genes[f"gsd_{key}"]):  # right of the axes, level with the points
            if np.isfinite(gsd):
                ax.annotate(f"{gsd:.2f}×", (1, yy + sign * OFFSET), xycoords=ax.get_yaxis_transform(),
                            xytext=(3, 0), textcoords="offset points", va="center",
                            fontsize=utils.SMALL_FONT_SIZE, color=color, annotation_clip=False)
    ax.annotate("Geom. SD", (1, 1), xycoords="axes fraction", xytext=(3, 2),
                textcoords="offset points", va="bottom", fontsize=utils.SMALL_FONT_SIZE, color=VALUE_COLOR)
    ax.set_xscale("log")
    ax.xaxis.set_major_locator(ticker.LogLocator(base=10))
    ax.xaxis.set_major_formatter(lambda v, _: f"{v / 1000:g}k" if v >= 1000 else f"{v:g}")
    ax.xaxis.set_minor_formatter(ticker.NullFormatter())
    ax.set(xlabel="Genes per annotation", title="Gene counts")
    ax.tick_params(axis="y", labelleft=False)
    for yy in y[:-1] - 0.5:  # separate the lineages
        ax.axhline(yy, color=utils.GRID, linewidth=0.5, zorder=0)
    xgrid(ax)
    return ax


def add_legend(target, sources):
    """Transcript classes (markers) and ``sources`` (colours), in one row centred in ``target``."""
    handles = [Line2D([], [], linestyle="", marker=marker, markersize=4.5, color=color, label=label)
               for label, marker, color in TRANSCRIPTS.values()]
    handles += [Patch(color=SOURCES[source], label=source) for source in sources]
    target.legend(handles=handles, loc="center", ncol=len(handles), frameon=False, handlelength=1,
                  handletextpad=0.4, columnspacing=1.2, borderaxespad=0)


def figure(table, points, genes, width, height):
    fig = cns.figure(width=width, height=height, unit="mm")
    legend, body = utils.panels(fig, [LEGEND_HEIGHT, height - LEGEND_HEIGHT - utils.PANEL_GAP], vertical=True)
    add_legend(legend, [source for source in SOURCES if table[source].sum()])  # sources with lncRNA only
    axes = []
    draws = (lambda sf: presence_panel(sf, table), lambda sf: gene_panel(sf, points, genes),
             lambda sf: source_panel(sf, table))
    for letter, panel, draw in zip("ABC", utils.panels(body, WIDTH_RATIOS), draws):
        axes.append(utils.fit_subfigure(fig, panel, draw, left_pad_mm=LETTER_SPACE))
        utils.panel_label(panel, letter)
    utils.align_grid([axes])
    return fig


def main():
    args = utils.cli(__doc__, width=WIDTH, height=HEIGHT)
    df = annotations()
    df["source"] = provenance(df)
    table = presence_table(df)
    points = gene_points(df)
    genes = gene_table(points)
    check(df, table, genes)
    print(table.to_string())
    print(genes.round(0).to_string())

    utils.save(figure(table, points, genes, args.width, args.height), NAME, args.outdir, dpi=args.dpi)

    tables = args.outdir / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    for path, data in ((tables / f"{NAME}.tsv", table), (tables / f"{NAME}_genes.tsv", genes)):
        data.to_csv(path, sep="\t", float_format="%.4g")
        print(f"Saved {path}")


if __name__ == "__main__":
    main()
