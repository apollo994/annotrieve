"""Constants, styles and datafreeze loaders shared by the paper figure scripts.

Every figure reads its data from the datafreeze (``FREEZE_DIR``) only: no network access, no cache.
Figures are written as PDF and PNG to ``figures/pdf/`` and ``figures/png/``.
"""

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # figure scripts run headless

import cnsplots as cns  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.transforms import Bbox  # noqa: E402

# --- paths ----------------------------------------------------------------------------------------
FIGURES_DIR = Path(__file__).resolve().parents[1]   # paper/figures
PAPER_DIR = FIGURES_DIR.parent                       # paper
FREEZE_DIR = PAPER_DIR / "datafreeze_261210"
FORMATS = ("pdf", "png")                             # each written to <outdir>/<format>/

# --- journal format -------------------------------------------------------------------------------
# Figures are made at their final print size: one column ~85-86 mm or two columns ~170-178 mm wide,
# text at least 6 pt (sans-serif), line art at 600-1200 DPI or vector (PDF).
SINGLE_WIDTH = 85        # mm: one-column figure
FULL_WIDTH = 174         # mm: two-column figure
FONT_SIZE = 7            # pt: titles and axis labels
SMALL_FONT_SIZE = 6      # pt: tick labels, legends and value labels (the journal's minimum)
PANEL_LABEL_SIZE = 8     # pt: bold panel letters
cns.settings.title_fontsize = FONT_SIZE        # cnsplots applies both when a figure is created
cns.settings.legend_fontsize = SMALL_FONT_SIZE

# --- figure defaults (each figure script can override them on the command line) -------------------
WIDTH, HEIGHT = SINGLE_WIDTH, 60  # mm
DPI = 600                         # resolution of the PNG and of rasterized content in the PDF

# --- time axis ------------------------------------------------------------------------------------
START_YEAR, END_YEAR = 2010, 2026  # earlier years form the starting baseline
YEARS = list(range(START_YEAR, END_YEAR + 1))

# --- colours --------------------------------------------------------------------------------------
NEUTRAL = "#9ca3af"   # reference series (e.g. all NCBI assemblies)
INK = "#111111"       # main series
PERCENT = "#8b0000"   # percentages on a right-hand axis
GRID = "#e5e5e5"

# annotations.csv source_file_info.database -> (display label, colour), in legend order
SOURCES = {
    "RefSeq": ("RefSeq", "#10b981"),
    "Ensembl": ("Ensembl", "#6366f1"),
    "GenBank": ("GenBank", "#f59e0b"),
    "CommunityRegistry": ("Community registry", "#dc2626"),
}

# annotations.csv busco.<key> -> (label, colour), in stacking order (bottom to top)
BUSCO = {
    "single_copy": ("Complete, single-copy", "#56B4E9"),
    "duplicated": ("Complete, duplicated", "#3492C7"),
    "fragmented": ("Fragmented", "#F0E442"),
    "missing": ("Missing", "#F04442"),
}

# --- sizes (points) -------------------------------------------------------------------------------
LINEWIDTH = 1.2
PANEL_GAP = 3     # mm between side-by-side panels (each also keeps 1 mm inside its own edge)


# --- datafreeze -----------------------------------------------------------------------------------

def load(table, columns=None):
    """Read ``<FREEZE_DIR>/<table>.csv`` as strings, keeping only ``columns`` if given.

    Tables: annotations, annotation_features_statistics, assemblies, taxons, ncbi_genbank_assemblies.
    """
    return pd.read_csv(FREEZE_DIR / f"{table}.csv", usecols=columns, dtype=str)


def assembly_key(accessions):
    """``GCF_000001405.40`` -> ``000001405.40``: GCA_/GCF_ copies of one assembly version share it."""
    return accessions.str.replace(r"^GC[AF]_", "", regex=True)


def accession_key(accessions):
    """``GCA_000001405.29`` -> ``000001405``: as ``assembly_key``, but versions are merged too.

    Matches annotations to NCBI's current assembly list whatever their version (figure 1, species).
    To count assemblies with their versions kept apart, use ``genbank_accession``.
    """
    return assembly_key(accessions).str.split(".").str[0]


def genbank_accession(accessions):
    """``GCF_000001405.40`` -> ``GCA_000001405.29``: the GenBank accession NCBI pairs with each RefSeq one.

    This is how figure 2 and table 1 count assemblies: the GCA_ and GCF_ copies of an assembly count
    once, its versions separately. The copies can have different version numbers, so the pairs come
    from assemblies.csv, not from the accession. GCA_ and unpaired GCF_ accessions are kept.
    """
    assemblies = load("assemblies", ["assembly_accession", "paired_assembly_accession"])
    refseq = assemblies[assemblies["assembly_accession"].str.startswith("GCF_")]
    pairs = refseq.set_index("assembly_accession")["paired_assembly_accession"]
    return accessions.map(pairs).fillna(accessions)


def species_from_taxonomy(taxids):
    """``{taxid: species taxid}`` from the Annotrieve taxonomy, for taxa NCBI's list cannot place.

    The first ancestor ranked species (or "organism", Annotrieve's rank for annotated taxa), else
    the taxon itself.
    """
    taxons = load("taxons", ["taxid", "rank", "parent_id", "scientific_name"]).set_index("taxid")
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


def species_taxids(annotations):
    """Species taxid of each annotation, as figure 1 and table 1 count species.

    ``annotations`` needs ``assembly_accession`` and ``taxid``. The species is the one NCBI assigns
    to the assembly (ncbi_genbank_assemblies.species_taxid, which merges subspecies, strains, breeds
    and cultivars into their species); assemblies missing from NCBI's current GenBank list take it
    from the Annotrieve taxonomy (``species_from_taxonomy``). Returns a Series aligned on ``annotations``.
    """
    assemblies = accession_key(annotations["assembly_accession"])
    ncbi = load("ncbi_genbank_assemblies", ["assembly_accession", "species_taxid"])
    species = assemblies.map(dict(zip(accession_key(ncbi["assembly_accession"]), ncbi["species_taxid"])))
    missing = species.isna()
    print(f"{assemblies[missing].nunique()} annotated assemblies not in NCBI's GenBank list:")
    fallback = species_from_taxonomy(annotations.loc[missing, "taxid"].unique())
    species[missing] = annotations.loc[missing, "taxid"].map(fallback)
    return species


def year(dates):
    """Year of ISO dates (``2018-10-31`` or ``2018-10-31T00:00:00``) as integers."""
    return dates.str[:4].astype(int)


def cumulative(years, index=YEARS):
    """Running count of ``years`` (one value per item) at each of ``index``; earlier years included."""
    counts = years.value_counts()
    baseline = counts[counts.index < index[0]].sum()
    return counts.reindex(index, fill_value=0).cumsum() + baseline


# --- axes -----------------------------------------------------------------------------------------

def thousands(axis):
    """Format an axis (``ax.xaxis``/``ax.yaxis``) as integers with thousands separators."""
    axis.set_major_formatter(lambda v, _: f"{int(v):,}")


def percent(axis):
    axis.set_major_formatter(lambda v, _: f"{v:g}%")


def ygrid(ax):
    ax.grid(axis="y", color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)


def panel_label(target, label):
    """Bold panel letter in the top-left corner of a figure or subfigure."""
    target.text(0, 1, label, ha="left", va="top", fontsize=PANEL_LABEL_SIZE,
                fontweight=cns.settings.panel_label_fontweight)


def fit_axes(fig, ax, pad_mm=1.0):
    """Move the edges of ``ax`` (and its twins) so every artist ends ``pad_mm`` inside the figure.

    The exported file then has exactly the figure size, with nothing cut off.
    """
    pad = pad_mm / 25.4
    width, height = fig.get_size_inches()
    for _ in range(3):  # tick labels can change as the axes move: settle in a few passes
        fig.canvas.draw()
        bb = fig.get_tightbbox(fig.canvas.get_renderer())  # inches
        pos = ax.get_position()
        x0, x1 = pos.x0 * width + pad - bb.x0, pos.x1 * width - (bb.x1 - (width - pad))
        y0, y1 = pos.y0 * height + pad - bb.y0, pos.y1 * height - (bb.y1 - (height - pad))
        ax.set_position([x0 / width, y0 / height, (x1 - x0) / width, (y1 - y0) / height])
    return ax


def panels(fig, ratios, vertical=False):
    """Subfigures of ``fig`` (a figure or a subfigure), one per ``ratios`` entry, ``PANEL_GAP`` mm apart.

    Side by side (``ratios`` are widths), or stacked top to bottom with ``vertical`` (heights).
    """
    gap = PANEL_GAP / 25.4                                   # inches
    n = len(ratios)
    box = fig.bbox                                           # display pixels, for subfigures too
    size = (box.height if vertical else box.width) / fig.figure.dpi
    space = gap / ((size - gap * (n - 1)) / n)               # gap as a fraction of the mean panel
    if vertical:
        return fig.subfigures(n, 1, height_ratios=ratios, hspace=space)
    return fig.subfigures(1, n, width_ratios=ratios, wspace=space)


def fit_subfigure(fig, subfig, draw, pad_mm=1.0, passes=3, left_pad_mm=None):
    """Draw ``subfig`` with ``draw(subfig)``, with margins that end its artists ``pad_mm`` inside it.

    Every side is fitted, so a panel never spills into its neighbours. Margins are measured, not
    set as fractions, so the layout holds at any figure size: text keeps its size in points while
    the axes shrink or grow. Each pass clears the subfigure, draws it with the current margins and
    measures how far its artists overflow; the last pass is kept. Drawing from scratch, rather than
    moving drawn axes, suits plots that place their own axes (e.g. UpSet plots). ``left_pad_mm``
    (default ``pad_mm``) keeps a wider strip clear on the left, e.g. for the panel letter.
    """
    pad = pad_mm / 25.4 * fig.dpi  # display pixels, like both boxes below
    left_pad = (pad_mm if left_pad_mm is None else left_pad_mm) / 25.4 * fig.dpi
    margins = {"left": 0, "right": 1, "bottom": 0, "top": 1}
    for i in range(passes + 1):
        subfig.clear()
        subfig.subplots_adjust(**margins)
        result = draw(subfig)
        if i == passes:
            return result
        fig.canvas.draw()
        content = subfig.get_tightbbox(fig.canvas.get_renderer())  # pixels (a Figure's would be inches)
        box = subfig.bbox
        margins["left"] += (box.x0 + left_pad - content.x0) / box.width
        margins["right"] -= (content.x1 - (box.x1 - pad)) / box.width
        margins["bottom"] += (box.y0 + pad - content.y0) / box.height
        margins["top"] -= (content.y1 - (box.y1 - pad)) / box.height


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


def raise_grid(axes, reference):
    """Bring the bottom row of a grid (see ``align_grid``) level with the bottom of ``reference``.

    The top of the grid stays in place and every row gives up the same height, so the space between
    rows (tick labels, titles) is unchanged.
    """
    def display(ax):
        return ax.get_position().transformed(ax.get_figure().transSubfigure)

    step = (display(reference).y0 - display(axes[-1][0]).y0) / len(axes)
    for r, row in enumerate(axes):
        for ax in row:
            box = display(ax)
            box = Bbox.from_extents(box.x0, box.y0 + (r + 1) * step, box.x1, box.y1 + r * step)
            ax.set_position(box.transformed(ax.get_figure().transSubfigure.inverted()))


# --- scripts --------------------------------------------------------------------------------------

def cli(doc, width=WIDTH, height=HEIGHT, add_arguments=None):
    """Parse the options every figure script takes: --width, --height (mm), --dpi and --outdir.

    ``width`` and ``height`` are the figure's default size. ``add_arguments(parser)``, if given,
    adds the script's own options.
    """
    parser = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    if add_arguments:
        add_arguments(parser)
    parser.add_argument("--width", type=float, default=width, help=f"figure width in mm (default {width})")
    parser.add_argument("--height", type=float, default=height, help=f"figure height in mm (default {height})")
    parser.add_argument("--dpi", type=float, default=DPI, help=f"PNG resolution (default {DPI})")
    parser.add_argument("--outdir", type=Path, default=FIGURES_DIR,
                        help="output directory, with one subfolder per format (default figures/)")
    return parser.parse_args()


def save(fig, name, outdir=FIGURES_DIR, dpi=DPI):
    """Write the full ``fig`` (no cropping) to ``<outdir>/<format>/<name>.<format>`` and close it."""
    for fmt in FORMATS:
        path = Path(outdir) / fmt / f"{name}.{fmt}"
        cns.savefig(path, fig=fig, dpi=dpi, transparent=False, bbox_inches=None)
        print(f"Saved {path}")
    plt.close(fig)
