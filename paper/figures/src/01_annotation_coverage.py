"""Growth of sequenced eukaryotic species and/or assemblies against how many are annotated in Annotrieve.

Data (datafreeze):
- ncbi_genbank_assemblies.csv: current GenBank (GCA_) eukaryotic assemblies, with release date and
  species taxid (subspecies, strains, breeds and cultivars already collapsed into their species).
- annotations.csv: Annotrieve annotations, with the release date of their source file.

Annotations are matched to assemblies on the accession without prefix or version, so GCF_/GCA_
pairs and versions collapse. An assembly counts as annotated from the year of its first annotation
(any source), but never before its own release year. A species counts from the year of its first
assembly, and as annotated from the first year any of its assemblies was. Years before 2010 form
the starting baseline.

--series chooses what is plotted: species (default), assemblies, or both.
Left axis: cumulative count (grey) and annotated count (black).
Right axis, in dark red: percentage annotated, from the lowest to the highest percentage +/- 3 points.
With both, the assemblies lines are dashed, in the same colours as the species lines. The legend,
titled with the figure title, lies above the axes in two columns: for one series, the counts in the
first and the percentage in the second; for both, species in the first and assemblies in the second.

The figure is exactly --width x --height mm: the axes are fitted so the title, legend and labels
lie inside it.

Output: figures/pdf/01_annotation_coverage_<series>.pdf, figures/png/01_annotation_coverage_<series>.png

Usage:
    python 01_annotation_coverage.py                       # species
    python 01_annotation_coverage.py --series assemblies
    python 01_annotation_coverage.py --series both
    python 01_annotation_coverage.py --width 120 --height 60 --outdir /tmp/test
"""

import utils
import cnsplots as cns
from matplotlib import patheffects

NAME = "01_annotation_coverage"
CHOICES = {  # --series -> (series plotted, figure title)
    "species": (("species",), "Eukaryotic species"),
    "assemblies": (("assemblies",), "Eukaryotic assemblies"),
    "both": (("species", "assemblies"), "Eukaryotic species and assemblies"),
}
PERCENT_PAD = 3  # percentage points below the lowest and above the highest percentage
LABELS = {  # series -> (cumulative, annotated, annotated percentage) legend labels
    "species": ("Species (NCBI)", "Annotated species", "Annotated species (%)"),
    "assemblies": ("Assemblies (NCBI)", "Annotated assemblies", "Annotated assemblies (%)"),
}
LINESTYLES = {"species": "-", "assemblies": "--"}  # used when both are plotted; a single series is solid


def coverage():
    """``{"species" | "assemblies": (cumulative, annotated, annotated %)}`` at each of ``utils.YEARS``."""
    ncbi = utils.load("ncbi_genbank_assemblies", ["assembly_accession", "seq_rel_date", "species_taxid"])
    ncbi["key"] = utils.accession_key(ncbi["assembly_accession"])
    ncbi["year"] = utils.year(ncbi["seq_rel_date"])

    annotations = utils.load("annotations", ["assembly_accession", "source_file_info.release_date"])
    first_annotation = (utils.year(annotations["source_file_info.release_date"])
                        .groupby(utils.accession_key(annotations["assembly_accession"])).min())
    unmatched = len(set(first_annotation.index) - set(ncbi["key"]))
    print(f"Annotrieve: {len(first_annotation):,} annotated assemblies, "
          f"{unmatched:,} not among current NCBI GenBank assemblies (ignored)")

    # an annotation cannot predate its assembly
    ncbi["annotated_year"] = ncbi["key"].map(first_annotation).clip(lower=ncbi["year"])
    by_species = ncbi.groupby("species_taxid")
    years = {"species": (by_species["year"].min(), by_species["annotated_year"].min()),
             "assemblies": (ncbi["year"], ncbi["annotated_year"])}
    series = {}
    for name, (first, annotated_first) in years.items():
        total = utils.cumulative(first)
        annotated = utils.cumulative(annotated_first.dropna().astype(int))
        series[name] = total, annotated, annotated / total * 100
    return series


def plot(ax, series, title):
    """Cumulative and annotated counts on ``ax``, annotated percentages on a right-hand twin.

    ``series`` maps "species" and/or "assemblies" to ``(cumulative, annotated, annotated %)``;
    with both, species lines are solid and assemblies lines dashed.
    """
    years = utils.YEARS
    pct = ax.twinx()
    handles = []  # legend entries, series by series: cumulative, annotated, percentage
    for name, (total, annotated, percent) in series.items():
        line = dict(linewidth=utils.LINEWIDTH, linestyle=LINESTYLES[name] if len(series) > 1 else "-")
        all_label, annotated_label, percent_label = LABELS[name]
        handles += (ax.plot(years, total, color=utils.NEUTRAL, label=all_label, **line)
                    + ax.plot(years, annotated, color=utils.INK, label=annotated_label, **line)
                    + pct.plot(years, percent, color=utils.PERCENT, label=percent_label, **line))

    totals = [s[0] for s in series.values()]
    all_percents = [s[2] for s in series.values()]
    ax.set_xlim(years[0], years[-1])
    ax.set_ylim(0, max(t.max() for t in totals) * 1.05)
    ax.set_xticks(years[::4])  # every other year crowds a one-column figure
    ax.set(xlabel="Release year", ylabel="Cumulative count")
    utils.thousands(ax.yaxis)
    utils.ygrid(ax)

    # end-of-line percentages. Two lines: the higher one above its line, the lower one below its own.
    # One line: on the side it does not come from, so the line never runs through its label.
    if len(all_percents) == 1:
        p = all_percents[0]
        above = [p.iloc[-2] < p.iloc[-1]]
    else:
        above = [True, False]
    ends = sorted((p.iloc[-1] for p in all_percents), reverse=True)
    for end, up in zip(ends, above):
        pct.annotate(f"{end:.1f}%", xy=(years[-1], end), xytext=(-3, 4 if up else -4),
                     textcoords="offset points", ha="right", va="bottom" if up else "top",
                     fontsize=utils.SMALL_FONT_SIZE, color=utils.PERCENT,
                     path_effects=[patheffects.withStroke(linewidth=2, foreground="white")])
    pct.set_ylim(min(p.min() for p in all_percents) - PERCENT_PAD,
                 max(p.max() for p in all_percents) + PERCENT_PAD)
    pct.set_ylabel("Annotated (%)", color=utils.PERCENT)
    pct.spines["right"].set_visible(True)
    pct.spines["right"].set_color(utils.PERCENT)
    pct.tick_params(axis="y", colors=utils.PERCENT)
    utils.percent(pct.yaxis)

    # legend columns fill top to bottom: two columns hold one series each, or for a single series the
    # counts and the percentage. The figure title is the legend title, so it always sits above it.
    # Above the axes, on the right-hand axes (drawn last) so it stays on top of every line.
    pct.legend(handles=handles, frameon=False, ncol=2, handlelength=2.2, columnspacing=1.2,
               loc="lower left", bbox_to_anchor=(0, 1.01), borderaxespad=0,
               title=title, alignment="left",
               title_fontproperties=dict(size=utils.FONT_SIZE, weight=cns.settings.title_fontweight))


def main():
    args = utils.cli(__doc__, add_arguments=lambda p: p.add_argument(
        "--series", choices=CHOICES, default="species",
        help="plot species, assemblies, or both (assemblies dashed); default species"))
    names, title = CHOICES[args.series]
    series = {name: values for name, values in coverage().items() if name in names}
    for name, (total, annotated, percent) in series.items():
        print(f"{name}: {annotated.iloc[-1]:,} / {total.iloc[-1]:,} annotated ({percent.iloc[-1]:.1f}%)")
    fig = cns.figure(width=args.width, height=args.height, unit="mm")
    ax = fig.add_subplot()
    plot(ax, series, title)
    utils.fit_axes(fig, ax)  # everything inside the figure, so the export keeps its size
    utils.save(fig, f"{NAME}_{args.series}", args.outdir, dpi=args.dpi)


if __name__ == "__main__":
    main()
