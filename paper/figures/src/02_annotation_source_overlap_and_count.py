"""Overlap of the assemblies annotated by each Annotrieve source, and annotations per source over time.

Data (datafreeze): annotations.csv, with the source database, release date and assembly accession
of every annotation, and assemblies.csv, with the GenBank/RefSeq accession pairs. One colour per
source in both panels.

A: cumulative number of annotations per source, by release year of their source file, with a
   dashed total line. Years before 2010 form the starting baseline. The legend gives each
   source's total annotations.
B: UpSet plot of the assemblies annotated by each source. An assembly is assigned to the sources
   that provide at least one annotation for it, and identified by its GenBank
   accession (utils.genbank_accession, as in table 1): the GenBank (GCA_) and RefSeq (GCF_) copies
   of an assembly count once, and its versions separately. Bars show how many assemblies are annotated by exactly each combination of sources. The totals x label starts at
   the end of the longest totals bar and runs under the source labels.

Each panel takes half of the width, with a default height 30% lower than half the width. Both panels are fitted to
their half of the figure (margins measured from the labels), so any --width/--height keeps every
label inside; very small sizes crowd the UpSet bars and counts.

Output: figures/pdf/02_annotation_source_overlap_and_count.pdf, figures/png/...png

Usage:
    python 02_annotation_source_overlap_and_count.py
    python 02_annotation_source_overlap_and_count.py --width 160 --height 80 --outdir /tmp/test
"""

import warnings

import utils
import cnsplots as cns

NAME = "02_annotation_source_overlap_and_count"
WIDTH = utils.FULL_WIDTH  # mm
HEIGHT = WIDTH / 2 * 0.7   # mm: 30% lower than 2:1 (~61 mm at two-column width)
TOTAL = "Total"
WIDTH_RATIOS = (0.5, 0.5)  # panel A (growth), panel B (overlap)
LABEL_GAP = 1  # mm between the totals bars and the source labels
COLORS = {label: color for label, color in utils.SOURCES.values()} | {TOTAL: utils.INK}


def load():
    """Annotations with their source label, release year and assembly key."""
    annotations = utils.load("annotations", ["assembly_accession", "source_file_info.database",
                                             "source_file_info.release_date"])
    return annotations.assign(
        source=annotations["source_file_info.database"].map(lambda db: utils.SOURCES[db][0]),
        year=utils.year(annotations["source_file_info.release_date"]),
        assembly=utils.genbank_accession(annotations["assembly_accession"]))


# --- panel A: annotations per source over time ----------------------------------------------------

def growth_series(annotations):
    """``{source label or TOTAL: cumulative annotations at each of utils.YEARS}``."""
    series = {label: utils.cumulative(annotations.loc[annotations["source"] == label, "year"])
              for label, _ in utils.SOURCES.values()}
    series[TOTAL] = utils.cumulative(annotations["year"])
    for label, values in series.items():
        print(f"{label}: {values.iloc[-1]:,} annotations")
    return series


def growth_panel(subfig, series):
    ax = subfig.add_subplot()
    years = utils.YEARS
    for label, values in series.items():
        ax.plot(years, values, color=COLORS[label], linestyle="--" if label == TOTAL else "-",
                linewidth=utils.LINEWIDTH, label=f"{label} ({values.iloc[-1]:,})")
    total = series[TOTAL].iloc[-1]
    ax.set_xlim(years[0], years[-1])
    ax.set_ylim(0, total * 1.05)
    ax.set_xticks(years[::4])  # every other year crowds the half-width panel
    ax.set(xlabel="Release year", ylabel="Cumulative annotations")
    utils.thousands(ax.yaxis)
    utils.ygrid(ax)
    ax.legend(frameon=False, loc="upper left")


# --- panel B: assemblies shared between sources ---------------------------------------------------

def source_sets(annotations):
    """``{source label: set of assembly keys it annotates}``."""
    sets = {label: set(annotations.loc[annotations["source"] == label, "assembly"])
            for label, _ in utils.SOURCES.values()}
    for label, assemblies in sets.items():
        print(f"{label}: {len(assemblies):,} assemblies")
    per_assembly = annotations.groupby("assembly")["source"].nunique()
    print(f"{len(per_assembly):,} assemblies, {(per_assembly > 1).sum():,} annotated by more than one source, "
          f"{(per_assembly == len(sets)).sum():,} by all {len(sets)}")
    return sets


def overlap_panel(subfig, sets, dot_size=40, line_width=1.2):
    """UpSet plot of ``sets`` with source-coloured totals bars."""
    with warnings.catch_warnings():  # upsetplot's pandas fillna(inplace=True) FutureWarnings
        warnings.simplefilter("ignore", FutureWarning)
        axes = cns.upsetplot(sets, fig=subfig, sort_by="cardinality", min_subset_size=1,
                             element_size=None, intersection_plot_elements=8, totals_plot_elements=3)
    dots, lines = axes["matrix"].collections[:2]  # fixed 200 pt^2 dots and 2 pt lines otherwise
    dots.set_sizes([dot_size])
    lines.set_linewidth(line_width)
    intersections, totals = axes["intersections"], axes["totals"]
    labels = [t.get_text() for t in axes["matrix"].get_yticklabels()]
    for bar, label in zip(totals.patches, labels):
        bar.set_color(COLORS[label])
    for ax in (intersections, totals):
        for text in ax.texts:  # count labels: thousands separators on every one
            text.set_text(f"{int(float(text.get_text().replace(',', ''))):,}")
            text.set_fontsize(utils.SMALL_FONT_SIZE)
    utils.thousands(intersections.yaxis)
    utils.thousands(totals.xaxis)

    intersections.set_ylabel("Assemblies")
    # vertical counts, a little above their bar: side by side they run into each other
    top = intersections.get_ylim()[1] * 1.12  # room for the tallest count
    intersections.set_ylim(0, top)
    for text in intersections.texts:
        x, y = text.get_position()
        text.set(position=(x, y + top * 0.015), rotation=90, ha="center", va="bottom")
    totals.set_xlabel("Assemblies per source")
    totals.set_xticks([0, 10_000])
    # the label starts at the end of the longest bar (x is inverted: bars grow leftwards) and runs
    # right under the source labels, instead of reaching far left of the bars
    longest = max(bar.get_width() for bar in totals.patches)
    x_start = totals.transAxes.inverted().transform(totals.transData.transform((longest, 0)))[0]
    totals.xaxis.label.set(ha="left", x=x_start)

    # upsetplot sizes the label column for the default tick label size, smaller than cnsplots':
    # end the totals bars LABEL_GAP mm before the longest source label
    fig = subfig.figure
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    label_x0 = min(t.get_window_extent(renderer).x0 for t in axes["matrix"].get_yticklabels())
    pos = totals.get_position()  # fractions of the subfigure
    x1 = (label_x0 - LABEL_GAP / 25.4 * fig.dpi - subfig.bbox.x0) / subfig.bbox.width
    totals.set_position([pos.x0, pos.y0, x1 - pos.x0, pos.height])


def main():
    args = utils.cli(__doc__, width=WIDTH, height=HEIGHT)
    annotations = load()
    series, sets = growth_series(annotations), source_sets(annotations)
    fig = cns.figure(width=args.width, height=args.height, unit="mm")
    # subfigures, not cns.multipanel panels: upsetplot sizes its label column against the width of
    # the figure it draws in, so it needs a (sub)figure of its own
    growth, overlap = utils.panels(fig, WIDTH_RATIOS)
    # both panels end 1 mm above the bottom edge, which also lines up their x labels
    utils.fit_subfigure(fig, growth, lambda sf: growth_panel(sf, series))
    utils.fit_subfigure(fig, overlap, lambda sf: overlap_panel(sf, sets))
    utils.panel_label(growth, "A")
    utils.panel_label(overlap, "B")
    utils.save(fig, NAME, args.outdir, dpi=args.dpi)


if __name__ == "__main__":
    main()
