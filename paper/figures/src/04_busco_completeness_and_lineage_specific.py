"""BUSCO completeness of every Annotrieve annotation, and generic vs lineage-specific BUSCO.

Data:
- datafreeze annotations.csv: the eukaryota_odb12 BUSCO that Annotrieve computes for every
  annotation (busco.single_copy / duplicated / fragmented / missing / complete, in %), with the
  organism name, taxid and taxon lineage of each annotation. Annotations without BUSCO are left out.
  Species are counted as in figure 1 and table 1 (utils.species_taxids: NCBI's species_taxid of the
  assembly, else the Annotrieve taxonomy), so subspecies, strains, breeds and cultivars (e.g. Canis
  lupus familiaris and Canis lupus) are rolled up into their species.
- analyses/busco/busco_lineage_specific.tsv: BUSCO of the same annotations with the closest odb12
  lineage (one row per annotation and lineage; written by analyses/busco/combine_results.py). A
  primate was run with primates_odb12 and with mammalia_odb12, so it is in both groups.

A: stacked single-copy / duplicated / fragmented / missing percentages, one column per annotation,
   ordered by decreasing complete %, ties broken on single-copy. The legend lies above the axes.
B: one scatter per taxonomic group: BUSCO complete with eukaryota_odb12 (x) against BUSCO complete
   with the group's lineage-specific set (y), one point per annotation (every annotation of the
   group, not one per species), with the y = x line, the number of annotations (and of
   species), the Spearman rho. Each title names the group, with its lineage below; the legend lies
   in one row above the titles. Species are counted as in panel A (utils.species_taxids):
     grey        the only annotation of its species (nothing to compare);
   and, for a species with several annotations,
     blue        its one best annotation by eukaryota_odb12 complete %, when it is also the best
                 (or tied for the best) of its species by lineage-specific complete %;
     red         its one best annotation by eukaryota_odb12, when another annotation of the species
                 scores higher on the lineage-specific set;
     black       every other annotation of the species.
   So exactly one annotation per species with several annotations is blue or red. When several tie
   for the best on eukaryota, the one scoring highest on the lineage set is taken (then the lowest
   annotation id), so the species is blue if any of them is. The coloured points are larger and
   drawn above the grey and black ones. The lower-right corner gives how many of the species with several
   annotations keep their best annotation. Every species is tested, Homo sapiens and Saccharomyces
   cerevisiae included.

Both panels are fitted to their part of the figure (utils.fit_subfigure), so any --width/--height
keeps every label inside.

Outputs:
    figures/pdf/04_busco_completeness_and_lineage_specific.pdf, figures/png/...png
    figures/tables/04_busco_completeness_and_lineage_specific_spearman.tsv (one row per group:
        lineage, annotations, species, Spearman rho and p)
    figures/tables/04_busco_completeness_and_lineage_specific_best_annotation.tsv (one row per
        group and annotation: species taxid, annotated organism, annotations of the species, complete % on
        each set, whether it is the species' best on each, and the outcome)

Usage:
    python 04_busco_completeness_and_lineage_specific.py
    python 04_busco_completeness_and_lineage_specific.py --width 174 --height 90 --outdir /tmp/test
"""

import cnsplots as cns
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.transforms import offset_copy
from scipy.stats import spearmanr

import utils

NAME = "04_busco_completeness_and_lineage_specific"
WIDTH = utils.FULL_WIDTH  # mm
HEIGHT = 100               # mm
HEIGHT_RATIOS = (0.52, 0.48)  # panel A (completeness), panel B (lineage-specific scatters)
LINEAGE_SPECIFIC = utils.PAPER_DIR / "analyses" / "busco" / "busco_lineage_specific.tsv"
GENERIC = "eukaryota_odb12"
# group -> (lineage taxid, closest odb12 lineage), as in analyses/busco/build_commands.py
GROUPS = {
    "Mammalia": ("40674", "mammalia_odb12"),
    "Primates": ("9443", "primates_odb12"),
    "Papilionoidea": ("37572", "papilionoidea_odb12"),
    "Solanaceae": ("4070", "solanales_odb12"),
    "Saccharomyces": ("4930", "saccharomycetes_odb12"),
}
SCATTER_WSPACE = 0.25  # space between scatter panels, as a fraction of their width
POINT_SIZE = 3         # pt^2: grey and black points
BEST_POINT_SIZE = 3    # pt^2: coloured points (the best annotation of a species)
SINGLE_COLOR = utils.NEUTRAL  # grey: only annotation of its species
OTHER_COLOR = "black"         # other annotations of a species with several
SUBTITLE_GAP = 2       # pt between the axes and the lineage under each scatter title
# annotation outcome -> (legend label, colour), in drawing order (bottom to top)
OUTCOMES = {
    "single": ("Only annotation of the species", SINGLE_COLOR),
    "other": ("Other annotations of the species", OTHER_COLOR),
    "same": ("Best on eukaryota and specific lineage", "#2563eb"),
    "different": ("Best on eukaryota, not best in lineage specific", "#dc2626"),
}
SMALL_OUTCOMES = ("single", "other")  # drawn small and translucent, below the coloured points


# --- data -----------------------------------------------------------------------------------------

def load():
    """Freeze annotations with eukaryota BUSCO: id, organism, taxid, lineage taxids, species and BUSCO %."""
    columns = {f"busco.{key}": key for key in (*utils.BUSCO, "complete")}
    annotations = utils.load("annotations", ["annotation_id", "organism_name", "assembly_accession",
                                             "taxid", "taxon_lineage", "busco.busco_lineage", *columns])
    species = utils.species_taxids(annotations)
    print(f"{(species != annotations['taxid']).sum():,} annotations rolled up to their species: "
          f"{annotations['taxid'].nunique():,} taxids -> {species.nunique():,} species")
    annotations["species"] = species
    lineages = annotations["busco.busco_lineage"].dropna().unique()
    if set(lineages) != {GENERIC}:
        raise SystemExit(f"expected only {GENERIC} BUSCO in the freeze, found {sorted(lineages)}")
    missing = annotations["busco.complete"].isna()
    print(f"{len(annotations):,} annotations, {missing.sum():,} without BUSCO (left out)")
    annotations = annotations[~missing].rename(columns=columns)
    return annotations.assign(**{key: annotations[key].astype(float) for key in columns.values()})


def comparison(annotations):
    """One row per annotation and group: group, species, annotation, eukaryota and lineage-specific complete %."""
    specific = pd.read_csv(LINEAGE_SPECIFIC, sep="\t", usecols=["annotation_id", "lineage", "complete"])
    unknown = ~specific["annotation_id"].isin(annotations["annotation_id"])
    if unknown.any():
        raise SystemExit(f"{unknown.sum()} lineage-specific results for annotations not in the freeze")
    lineage_taxids = annotations["taxon_lineage"].str.split(";")
    rows = []
    for group, (taxid, lineage) in GROUPS.items():
        under = annotations[lineage_taxids.map(lambda taxids: taxid in taxids) | (annotations["taxid"] == taxid)]
        runs = specific[specific["lineage"] == lineage]
        df = under.merge(runs, on="annotation_id", suffixes=("", "_specific"))
        print(f"{group} ({lineage}): {len(df):,} of {len(under):,} annotations with a lineage-specific result")
        for annotation_id in sorted(set(under["annotation_id"]) - set(df["annotation_id"])):
            print(f"    no {lineage} result: {annotation_id}")
        rows.append(pd.DataFrame({"group": group, "species": df["species"], "organism": df["organism_name"],
                                  "annotation_id": df["annotation_id"], "eukaryota": df["complete"],
                                  "specific": df["complete_specific"]}))
    return pd.concat(rows, ignore_index=True)


def best_annotation(df):
    """Pick one best annotation per group and species on eukaryota, and whether it stays the best.

    Returns ``df`` with ``annotations`` (of the species in the group), ``best_eukaryota`` (the one
    annotation picked as the species' best on eukaryota; ties go to the higher lineage-specific
    complete %, then the lowest annotation id), ``best_specific`` (tied for the species' highest
    lineage-specific complete %) and ``outcome`` (single / other / same / different), and one row
    per group with the species tested and kept.
    """
    keys = ["group", "species"]
    by_species = df.groupby(keys, sort=False)
    df = df.assign(annotations=by_species["annotation_id"].transform("size"),
                   best_specific=df["specific"] == by_species["specific"].transform("max"))
    ranked = df.sort_values(["eukaryota", "specific", "annotation_id"], ascending=[False, False, True])
    df["best_eukaryota"] = df.index.isin(ranked.groupby(keys, sort=False).head(1).index)
    df["outcome"] = np.select([df["annotations"] == 1, ~df["best_eukaryota"], df["best_specific"]],
                              ["single", "other", "same"], "different")
    kept = df.loc[df["outcome"].isin(["same", "different"]), ["group", "outcome"]].assign(
        kept=lambda d: d["outcome"] == "same")
    species = (kept.groupby("group").agg(tested=("kept", "size"), kept=("kept", "sum"))
               .reindex(list(GROUPS), fill_value=0))
    print("species with several annotations whose best on eukaryota is still the best:")
    print(species.to_string())
    return df, species


# --- panel A: completeness of every annotation ----------------------------------------------------

def completeness_panel(subfig, annotations):
    ax = subfig.add_subplot()
    values = annotations[list(utils.BUSCO)].to_numpy()
    order = np.lexsort((-values[:, 0], -annotations["complete"].to_numpy()))  # ties: single-copy
    values = values[order]
    n = len(values)
    # filled steps rather than one bar per annotation: identical look, far faster
    ax.stackplot(np.arange(n + 1), *[np.append(col, col[-1]) for col in values.T],
                 colors=[color for _, color in utils.BUSCO.values()], step="post", linewidth=0,
                 rasterized=True)
    ax.set(xlim=(0, n), ylim=(0, 100), xlabel=f"{n:,} annotations, sorted by BUSCO completeness",
           ylabel=f"BUSCO genes (%)\n{GENERIC}")
    utils.percent(ax.yaxis)
    utils.thousands(ax.xaxis)
    handles = [Patch(color=color, label=label) for label, color in utils.BUSCO.values()]
    ax.legend(handles=handles, frameon=False, loc="lower center", ncol=len(handles),
              bbox_to_anchor=(0.5, 1.0), handlelength=1, columnspacing=1.5)


# --- panel B: eukaryota vs lineage-specific -------------------------------------------------------

def scatter_panel(subfig, df, species):
    """One scatter per group; ``species`` from best_annotation. Returns one Spearman row per group."""
    axes = subfig.subplots(1, len(GROUPS), sharex=True, sharey=True,
                           gridspec_kw={"wspace": SCATTER_WSPACE})
    title_pad = SUBTITLE_GAP * 2 + utils.SMALL_FONT_SIZE * 1.2  # room for the lineage line (pt)
    corr = []
    for i, (ax, (group, (_, lineage))) in enumerate(zip(axes, GROUPS.items())):
        points = df[df["group"] == group]
        for outcome, (_, color) in OUTCOMES.items():
            subset = points[points["outcome"] == outcome]
            small = outcome in SMALL_OUTCOMES
            ax.scatter(subset["eukaryota"], subset["specific"], s=POINT_SIZE if small else BEST_POINT_SIZE,
                       alpha=0.5 if small else 0.8, linewidth=0, color=color, rasterized=True)
        ax.plot([0, 100], [0, 100], color=utils.NEUTRAL, linestyle="--", linewidth=0.6, zorder=0)
        # plain 0 / 50 / 100 ticks: the axis labels give the unit, and "100%" ran into the next "0%"
        ax.set(xlim=(0, 100), ylim=(0, 100), xticks=[0, 50, 100], yticks=[0, 50, 100])
        ax.set_box_aspect(1)
        # group title, with its lineage on a smaller line between the title and the axes
        ax.text(0.5, 1, lineage, transform=offset_copy(ax.transAxes, subfig.figure, y=SUBTITLE_GAP,
                                                        units="points"),
                ha="center", va="bottom", fontsize=utils.SMALL_FONT_SIZE, color="#333333")
        ax.set_title(group, pad=title_pad)
        rho, p = spearmanr(points["eukaryota"], points["specific"])
        n_species = points["species"].nunique()
        ax.text(0.04, 0.97, f"n = {len(points):,} ({n_species:,} species)\nρ = {rho:.2f}",
                transform=ax.transAxes,
                ha="left", va="top", fontsize=utils.SMALL_FONT_SIZE, color="#333333")
        # below the y = x line, where no point lies: species whose best annotation stays the best
        kept, tested = species.loc[group, "kept"], species.loc[group, "tested"]
        ax.text(0.97, 0.03, f"same best\n{kept:,}/{tested:,} species", transform=ax.transAxes,
                ha="right", va="bottom", fontsize=utils.SMALL_FONT_SIZE, color=OUTCOMES["same"][1])
        corr.append({"group": group, "lineage": lineage, "n": len(points), "species": n_species,
                     "spearman_rho": rho, "p": p})
        if i:  # shared y axis: tick labels on the first panel only
            ax.tick_params(axis="y", labelleft=False)
    axes[0].set_ylabel("BUSCO complete,\nlineage specific (%)")
    # one x label for the row, centred under the middle panel
    middle = axes[len(axes) // 2]
    middle.set_xlabel(f"BUSCO complete, {GENERIC} (%)")
    handles = [Line2D([], [], marker="o", linestyle="", markersize=3, color=color, label=label)
               for label, color in (OUTCOMES[key] for key in ("same", "different", "other", "single"))]
    # outcomes above the titles, centred on the middle panel
    above_titles = title_pad + utils.FONT_SIZE * 1.2 + SUBTITLE_GAP  # pt above the axes
    middle.legend(handles=handles, frameon=False, loc="lower center", ncol=len(handles),
                  bbox_to_anchor=(0.5, 1), borderaxespad=0, handletextpad=0.1, columnspacing=1.5,
                  bbox_transform=offset_copy(middle.transAxes, subfig.figure, y=above_titles, units="points"))
    return pd.DataFrame(corr)


def main():
    args = utils.cli(__doc__, width=WIDTH, height=HEIGHT)
    annotations = load()
    df, species = best_annotation(comparison(annotations))

    fig = cns.figure(width=args.width, height=args.height, unit="mm")
    completeness, scatters = utils.panels(fig, HEIGHT_RATIOS, vertical=True)
    utils.fit_subfigure(fig, completeness, lambda sf: completeness_panel(sf, annotations))
    corr = utils.fit_subfigure(fig, scatters, lambda sf: scatter_panel(sf, df, species), passes=6)
    utils.panel_label(completeness, "A")
    utils.panel_label(scatters, "B")
    utils.save(fig, NAME, args.outdir, dpi=args.dpi)

    tables = args.outdir / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    for suffix, table in (("spearman", corr), ("best_annotation", df[["group", "species", "organism", "annotations",
                                                            "annotation_id", "eukaryota", "best_eukaryota",
                                                            "specific", "best_specific", "outcome"]])):
        path = tables / f"{NAME}_{suffix}.tsv"
        table.to_csv(path, sep="\t", index=False, float_format="%.4g")
        print(f"Saved {path}")
    print(corr.to_string(index=False))


if __name__ == "__main__":
    main()
