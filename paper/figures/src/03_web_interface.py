"""Figure 3: views of the Annotrieve web interface, printed from the live site, as an Inkscape SVG.

Three stages:

1. capture: each view is opened in headless Chromium (Playwright) in a fixed state and printed as a
   vector PDF cropped to the panel (see webshot.py): figures/pdf/03_panels/<panel>.pdf.
   HTML and SVG stay vectors; <canvas> drawings (Chart.js pies and bars, the taxonomy views) are
   embedded as images at --scale x resolution.
2. compose: every panel is converted to SVG with its text kept as text (webshot.pdf_to_svg) and
   placed on one page, one Inkscape layer per panel, clipped to its crop:
   figures/svg/03_web_interface.svg. Edit this file in Inkscape: move or scale a panel's group, or
   Object > Clip > Release to change its crop; the panel letters are text in the "Labels" layer.
3. export (Inkscape command line): figures/pdf/03_web_interface.pdf and a 600 dpi PNG preview.
   After editing the SVG by hand, re-export it with --export-only (compose would overwrite it).

Panels (the state each view is put in):
    circles          taxonomy of Aves, circle packing
    tree_genes       taxonomy of Aves, radial tree to family, gene counts, labels shown
    tree_busco       same, BUSCO
    aves             taxon page of Aves on a phone-sized screen, down to the key ratios
    taxon_gallus     taxon page of Gallus gallus
    taxon_passer     taxon page of Passer domesticus
    overview_ens     Annotation Overview of the Ensembl Gallus gallus annotation
    overview_refseq  Annotation Overview of the RefSeq Gallus gallus annotation
    analytics_genes  analytics of the "aves" filter set: genes, histogram, the four favourites as
                     reference lines
    analytics_busco  same, BUSCO
    favorites        comparison of the four favourites, genes
    jbrowse          genome browser on a Passer domesticus region, all its annotations as tracks
    genes            MAT1A, EXOSC3 and TSPAN15 compared between Gallus gallus and Passer domesticus

The favourites and the filter set are written to the browser's localStorage before the app loads,
as the app itself stores them. ROWS lays the panels out on the page.

Needs Inkscape (https://inkscape.org; set INKSCAPE to its executable if it is not on the PATH).

Usage:
    python -m playwright install chromium          # once
    python 03_web_interface.py                     # capture all panels, compose, export
    python 03_web_interface.py --only genes,aves   # capture these again, compose, export
    python 03_web_interface.py --compose-only      # re-place the captured panels (layout edits)
    python 03_web_interface.py --export-only       # export the (hand-edited) SVG to PDF and PNG
"""

import argparse
import os
import re
import shutil
import subprocess
from pathlib import Path

from playwright.sync_api import sync_playwright

import webshot as ws

FIGURES_DIR = Path(__file__).resolve().parents[1]   # paper/figures
NAME = "03_web_interface"
PAGE = (174, 235)   # mm: width of a two-column figure (utils.FULL_WIDTH), largest height
PT = 25.4 / 72      # mm per point
LABEL_SIZE = 8      # pt, bold (utils.PANEL_LABEL_SIZE)
INKSCAPE = os.environ.get("INKSCAPE") or shutil.which("inkscape") \
    or "/Applications/Inkscape.app/Contents/MacOS/inkscape"

# --- state ----------------------------------------------------------------------------------------
TAXID_AVES, TAXID_GALLUS, TAXID_PASSER = "8782", "9031", "48849"
FAVORITES = [   # compared, and drawn as reference lines in the analytics
    "7ae71b92eb53161f964a5ee63cff5efe",   # Gallus gallus GRCg7b, Ensembl
    "987b42a7f1f0e96f38a66c54005490b7",   # Gallus gallus GRCg7b, RefSeq
    "f4289e2f52d0e3acd6c0462ade0dd004",   # Passer domesticus, Ensembl
    "b47e42e575c790572aedc056810be3ef",   # Passer domesticus, RefSeq
]
FILTER_SET = ("aves", "#8b5cf6")          # name and colour of the analytics filter set: all of Aves
JBROWSE_ACCESSION = "GCA_036417665.1"     # Passer domesticus bPasDom1.hap1
JBROWSE_WINDOW = ("8", 33_647_952, 33_828_426)   # region shown (seqid, start, end)
GENES = ["MAT1A", "EXOSC3", "TSPAN15"]
GENES_TAXA = [TAXID_GALLUS, TAXID_PASSER]

# --- layout (mm) ----------------------------------------------------------------------------------
# Rows from top to bottom: (height, columns); a column is a list of panels stacked top to bottom,
# all as wide as the column. Column widths follow the panels' aspect ratios (after CROPS); the width
# left over in a row is shared out between its columns. A row too wide for the page is made lower.
ROWS = [
    (57, [["circles"], ["tree_genes"], ["tree_busco"]]),
    (59, [["aves"], ["taxon_gallus"], ["taxon_passer"], ["overview_ens"], ["overview_refseq"]]),
    (55, [["analytics_genes", "analytics_busco"], ["favorites"]]),
    (46.5, [["jbrowse"], ["genes"]]),
]
LABEL_BAND = 4.0   # above each row, holds the panel letters
COLUMN_GAP = 3.0   # smallest gap between columns
STACK_GAP = 2.0    # between panels stacked in a column
# Crops, as fractions (left, top, right, bottom) of the captured panel.
CROPS = {
    "circles": (0.125, 0, 0.125, 0),
    "tree_genes": (0.142, 0, 0.145, 0),
    "tree_busco": (0.142, 0, 0.145, 0),
    "overview_ens": (0, 0, 0, 0.42),      # down to the first transcript types, as in the mockup
    "overview_refseq": (0, 0, 0, 0.48),
}
# Panel letters, at the top-left corner of the panel they name.
LABELS = {
    "A": "circles", "B": "tree_genes", "C": "tree_busco", "D": "aves", "E": "taxon_gallus",
    "F": "overview_ens", "G": "analytics_genes", "H": "favorites", "I": "jbrowse", "J": "genes",
}

EMPTY_FILTERS = {
    "selectedTaxons": [], "selectedOrganisms": [], "selectedAssemblies": [], "selectedBioprojects": [],
    "selectedAssemblyLevels": [], "selectedAssemblyStatuses": [], "onlyRefGenomes": False,
    "biotypes": [], "featureTypes": [], "featureSources": [], "pipelines": [], "providers": [],
    "databaseSources": [], "buscoCompleteFrom": None, "buscoCompleteTo": None,
}

# An element's width, and the height of its content: from the top to the bottom of the descendants
# that paint something (leaves, or a background, a border, an image, a canvas or an svg), so that
# transparent wrappers stretched to the viewport do not count. Content scrolled out of a descendant
# (wide tables) is ignored, since only the element's width is kept.
CONTENT_RECT_JS = """
(el) => {
  const box = el.getBoundingClientRect();
  const paints = e => {
    if (!e.firstElementChild || /^(svg|canvas|img)$/i.test(e.tagName)) return true;
    const cs = getComputedStyle(e);
    return !/rgba\\(.*, 0\\)$|transparent/.test(cs.backgroundColor) || parseFloat(cs.borderBottomWidth) > 0;
  };
  let t = Infinity, b = -Infinity;
  for (const e of el.querySelectorAll('*')) {
    const q = e.getBoundingClientRect();
    if (q.width < 1 || q.height < 1 || getComputedStyle(e).visibility === 'hidden' || !paints(e)) continue;
    t = Math.min(t, q.top); b = Math.max(b, q.bottom);
  }
  t = Math.max(t, box.top); b = Math.min(b, box.bottom);
  return {x: box.left, y: t, width: box.width, height: b - t};
}
"""


def local_storage():
    """The favourites and the filter set, as the app persists them (zustand, localStorage)."""
    favorites = [ws.api_get(f"annotations/{annotation_id}") for annotation_id in FAVORITES]
    name, color = FILTER_SET
    subset = {
        "id": "figure-filter-set", "name": name, "color": color,
        "filters": {**EMPTY_FILTERS, "selectedTaxons": [{"taxid": TAXID_AVES, "scientific_name": "Aves"}]},
        "createdAt": "2026-01-01T00:00:00.000Z", "updatedAt": "2026-01-01T00:00:00.000Z",
    }
    return {
        "selected-annotations-storage": {
            "state": {"annotationsCart": [[a["annotation_id"], a] for a in favorites]}, "version": 0},
        "annotation-subsets-storage": {"state": {"subsets": [subset]}, "version": 1},
    }


def goto(page, route):
    page.goto(f"{ws.BASE_URL}{route}", wait_until="networkidle")


# --- views: each sets up its state and prints its panel -------------------------------------------

def taxon_page(page, taxid, name):
    goto(page, f"/annotations/details/?taxon={taxid}")
    page.get_by_role("heading", name=name).first.wait_for(state="attached")   # clipped on a phone
    ws.wait_gone(page, "text=Loading chart...")
    ws.wait_gone(page, "text=Loading Wikipedia summary...")
    page.wait_for_function("[...document.images].every(i => i.complete && i.naturalWidth > 0)")
    ws.prepare(page)


# Bottom (CSS px) of the lowest of the cards titled with one of the given texts.
CARDS_BOTTOM_JS = """
titles => Math.max(...titles.map(t => {
  let card = [...document.querySelectorAll('body *')]
               .find(e => e.childElementCount === 0 && e.textContent.trim() === t);
  while (card && parseFloat(getComputedStyle(card).borderBottomWidth) === 0) card = card.parentElement;
  return card ? card.getBoundingClientRect().bottom : -Infinity;   // card: first ancestor with a border
}))
"""


def capture_taxon(page, path, taxid, name):
    """The page down to the key ratios and the top annotation categories (not the child taxa)."""
    ws.fit_viewport(page, width=1280, height=2000)
    taxon_page(page, taxid, name)
    main = page.locator("main#main-content")
    needed = page.evaluate("m => m.getBoundingClientRect().top + m.scrollHeight", main.element_handle())
    ws.fit_viewport(page, height=needed + 20)
    content = page.locator("main .max-w-6xl > div.bg-background").first

    def region():
        box = content.bounding_box()
        bottom = page.evaluate(CARDS_BOTTOM_JS, ["Key ratios", "Top annotation categories"])
        return {**box, "height": bottom - box["y"]}
    ws.print_region(page, region, path)


def capture_aves(page, path):
    """Phone-sized screen: one column, from the app header down to the key ratios card."""
    ws.fit_viewport(page, width=420, height=3000)
    taxon_page(page, TAXID_AVES, "Aves")
    ws.print_region(page, lambda: {"x": 0, "y": 0, "width": page.viewport_size["width"],
                                   "height": page.evaluate(CARDS_BOTTOM_JS, ["Key ratios"])}, path, pad=8)


def capture_overview(page, path, annotation_id):
    ws.fit_viewport(page, width=800, height=1000)   # sidebar at 90% of the window: 720 px
    goto(page, f"/annotations/?annotation_id={annotation_id}")
    heading = page.get_by_role("heading", name="Annotation Overview")
    heading.wait_for()
    page.get_by_role("button", name="Expand Coding Genes details").wait_for()
    sidebar = page.locator("div.fixed", has=heading)
    ws.prepare(page)
    needed = page.evaluate("s => s.children[0].offsetHeight + s.children[1].scrollHeight + 2",
                           sidebar.element_handle())
    ws.fit_viewport(page, height=needed)
    ws.print_element(page, sidebar, path, pad=0)


def capture_favorites(page, path):
    ws.fit_viewport(page, width=1920, height=1500)
    goto(page, "/annotations/favorites/")
    page.get_by_text(f"Loaded: {len(FAVORITES)}").wait_for()
    for box in page.get_by_role("checkbox").all()[:len(FAVORITES)]:
        box.click()
    page.get_by_text("Statistics heatmap").wait_for()
    ws.settle(page)
    pane = page.locator("aside + div").first   # the comparison, right of the favourites list
    ws.print_region(page, lambda: page.evaluate(CONTENT_RECT_JS, pane.element_handle()), path)


def capture_analytics(page, path, tab):
    ws.fit_viewport(page, width=1440, height=600)
    goto(page, "/annotations/analytics/")
    page.get_by_role("button", name="Busco", exact=True).wait_for()
    page.get_by_role("button", name="All annotations").first.click()   # deselect the live filters
    page.locator("aside button", has_text=FILTER_SET[0]).first.click()
    page.get_by_role("button", name="Close filter sets").click()
    page.get_by_role("button", name=tab, exact=True).click()
    page.get_by_role("button", name="Histogram").click()
    ws.settle(page, 1500)
    page.get_by_title("Select favorites to show as reference lines on the chart").click()
    page.get_by_text("Favorite references").wait_for()
    ws.settle(page, 1000)
    for button in page.locator("button", has_text=re.compile("Gallus gallus|Passer domesticus")).all():
        button.click()
    page.get_by_label(f"{len(FAVORITES)} reference lines active").wait_for()
    page.locator("svg g.reference-lines line").first.wait_for(state="attached")   # 0 px tall: "hidden"
    page.mouse.move(1, 1)
    ws.settle(page, 2000)
    ws.print_viewport(page, path)


def capture_jbrowse(page, path):
    # The browser opens on the linked locus plus a flank of 10% of its length on each side
    # (front/lib/genome-browser-link.ts): link the window minus the flanks.
    seqid, start, end = JBROWSE_WINDOW
    flank = round((end - start + 1) / 1.2 * 0.1)
    ws.fit_viewport(page, width=1600, height=860)
    goto(page, f"/jbrowse/?accession={JBROWSE_ACCESSION}&loc={seqid}:{start + flank}..{end - flank}")
    page.locator(".jbrowse-embed").wait_for()
    page.get_by_text(re.compile(r"^\d+ annotations?$")).first.wait_for()
    page.wait_for_function("""() => {
      const v = document.querySelector('.jbrowse-embed');
      return v && !/Loading/.test(v.innerText) && v.querySelectorAll('svg').length > 3;
    }""", timeout=120_000)
    page.mouse.move(1, 1)
    ws.settle(page, 4000)
    # the linked locus is highlighted (a translucent band over all tracks): leave it out
    page.evaluate("""() => document.querySelectorAll('.jbrowse-embed [class*="-highlight"]')
                      .forEach(e => e.style.setProperty('display', 'none', 'important'))""")
    ws.print_viewport(page, path)


def capture_genes(page, path):
    ws.fit_viewport(page, width=1440, height=800)
    goto(page, f"/genes/?names={','.join(GENES)}&itax={','.join(GENES_TAXA)}&view=compare")
    page.get_by_role("button", name=re.compile("^Load the first")).click()   # best annotation per species
    models = page.locator('[role="list"][aria-label="Gene models"]')
    models.wait_for()
    page.wait_for_function("""() => {
      const l = document.querySelector('[role="list"][aria-label="Gene models"]');
      return l && !/Loading…|Placing your genes/.test(document.body.innerText)
               && l.querySelectorAll('svg[role="img"]').length > 0;
    }""", timeout=120_000)
    page.mouse.move(1, 1)
    ws.settle(page, 2000)
    ws.print_viewport(page, path)


# Hide what floats over the taxonomy canvas (cards, toolbars, the colour strip): every element over
# it that is neither the canvas nor one of its ancestors.
HIDE_OVER_CANVAS_JS = """
canvas => {
  const c = canvas.getBoundingClientRect();
  for (const e of document.querySelectorAll('body *')) {
    if (e === canvas || e.contains(canvas)) continue;
    const q = e.getBoundingClientRect();
    if (q.width > 0 && q.left < c.right && q.right > c.left && q.top < c.bottom && q.bottom > c.top)
      e.style.setProperty('visibility', 'hidden', 'important');
  }
}
"""


def taxonomy(page, view, viewport=(1500, 1150)):
    # The tree is sized by the height. The width leaves the bottom toolbar, laid out in half the
    # viewport, room for one row.
    ws.fit_viewport(page, width=viewport[0], height=viewport[1])
    goto(page, f"/taxonomy/?taxon={TAXID_AVES}" + (f"&view={view}" if view else ""))
    ws.wait_gone(page, "text=Loading tree data…")
    page.locator("canvas").first.wait_for()
    ws.settle(page, 2500)


def tree(page, mode, viewport=(1500, 1150)):
    taxonomy(page, "constant-branch", viewport)
    page.get_by_role("button", name="Leaf rank").click()
    page.locator("#rank-family").click()
    page.keyboard.press("Escape")
    ws.settle(page, 2000)
    strip = page.get_by_role("toolbar", name="Stack chart options")
    strip.get_by_role("combobox").click()
    page.get_by_role("option", name=mode, exact=True).click()
    labels = strip.get_by_role("switch")
    if labels.get_attribute("aria-checked") != "true":
        labels.click()
    page.mouse.move(1, 1)
    ws.settle(page, 2500)


def capture_taxonomy_canvas(page, path):
    canvas = page.locator("canvas").first
    page.evaluate(HIDE_OVER_CANVAS_JS, canvas.element_handle())
    ws.print_element(page, canvas, path, pad=0)


CAPTURES = {
    "circles": lambda page, path: (taxonomy(page, None), capture_taxonomy_canvas(page, path)),
    "tree_genes": lambda page, path: (tree(page, "Genes"), capture_taxonomy_canvas(page, path)),
    "tree_busco": lambda page, path: (tree(page, "BUSCO"), capture_taxonomy_canvas(page, path)),
    "aves": capture_aves,
    "taxon_gallus": lambda page, path: capture_taxon(page, path, TAXID_GALLUS, "Gallus gallus"),
    "taxon_passer": lambda page, path: capture_taxon(page, path, TAXID_PASSER, "Passer domesticus"),
    "overview_ens": lambda page, path: capture_overview(page, path, FAVORITES[0]),
    "overview_refseq": lambda page, path: capture_overview(page, path, FAVORITES[1]),
    "analytics_genes": lambda page, path: capture_analytics(page, path, "Genes"),
    "analytics_busco": lambda page, path: capture_analytics(page, path, "Busco"),
    "favorites": capture_favorites,
    "jbrowse": capture_jbrowse,
    "genes": capture_genes,
}


# --- composition ----------------------------------------------------------------------------------

def _svg_body(svg, prefix):
    """The content of an SVG document and its size, with every id prefixed (unique in the figure)."""
    head = re.search(r"<svg\b[^>]*>", svg)
    width, height = (float(v) for v in re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', head.group(0)).groups())
    body = svg[head.end():svg.rindex("</svg>")]
    body = re.sub(r'\bid="', f'id="{prefix}-', body)
    body = re.sub(r"url\(#", f"url(#{prefix}-", body)
    body = re.sub(r'href="#', f'href="#{prefix}-', body)
    return body, width, height


def layout(sizes):
    """{panel: (x, y, width, height)} in mm on the page, and the page height (see ROWS)."""
    width = PAGE[0]
    places, y = {}, 0.0
    for height, columns in ROWS:
        columns = [[p for p in column if p in sizes] for column in columns]
        columns = [column for column in columns if column]
        if not columns:
            continue
        # a column of panels with aspect ratios a_i is (height - stack gaps) / sum(a_i) wide
        aspect = [sum(sizes[p][1] / sizes[p][0] for p in column) for column in columns]
        gaps = [STACK_GAP * (len(column) - 1) for column in columns]
        free = width - COLUMN_GAP * (len(columns) - 1)
        widths = [(height - g) / a for g, a in zip(gaps, aspect)]
        if sum(widths) > free:   # too wide: lower the row until it fits
            height = (free + sum(g / a for g, a in zip(gaps, aspect))) / sum(1 / a for a in aspect)
            widths = [(height - g) / a for g, a in zip(gaps, aspect)]
            print(f"row {[c[0] for c in columns]} lowered to {height:.1f} mm to fit the width")
        gap = (width - sum(widths)) / (len(columns) - 1) if len(columns) > 1 else 0
        y += LABEL_BAND
        x = 0.0 if len(columns) > 1 else (width - widths[0]) / 2
        for column, w in zip(columns, widths):
            top = y
            for p in column:
                h = w * sizes[p][1] / sizes[p][0]
                places[p] = (x, top, w, h)
                top += h + STACK_GAP
            x += w + gap
        y += height
    if y > PAGE[1]:
        print(f"warning: the panels need {y:.1f} mm, more than the page height {PAGE[1]} mm: lower ROWS")
    return places, y


def compose(panel_dir, out_svg):
    """One Inkscape layer per panel (a clipped group, text as text), plus a layer of panel letters."""
    panels = {}   # name: (svg body, crop rectangle in the panel's own units)
    for name in (p for _, columns in ROWS for column in columns for p in column):
        pdf = panel_dir / f"{name}.pdf"
        if not pdf.exists():
            print(f"skipped {name}: {pdf} not captured yet")
            continue
        body, pw, ph = _svg_body(ws.pdf_to_svg(pdf), name)
        cl, ct, cr, cb = CROPS.get(name, (0, 0, 0, 0))
        panels[name] = (body, (cl * pw, ct * ph, pw * (1 - cl - cr), ph * (1 - ct - cb)))
    places, height = layout({name: crop[2:] for name, (_, crop) in panels.items()})

    layers = []
    for name, (body, (cx, cy, cw, ch)) in panels.items():
        x, y, w, h = places[name]
        s = w / cw
        layers.append(
            f'<g inkscape:groupmode="layer" id="layer-{name}" inkscape:label="{name}">\n'
            f'<clipPath id="{name}-crop"><rect x="{cx:.3f}" y="{cy:.3f}" width="{cw:.3f}" height="{ch:.3f}"/></clipPath>\n'
            f'<g id="{name}" transform="matrix({s:.6f} 0 0 {s:.6f} {x - cx * s:.4f} {y - cy * s:.4f})" '
            f'clip-path="url(#{name}-crop)">\n{body}\n</g>\n</g>')
        print(f"placed {name:<16} x={x:6.1f} y={y:6.1f} w={w:5.1f} h={h:5.1f} mm")

    size = LABEL_SIZE * PT
    letters = "\n".join(f'<text x="{places[p][0]:.2f}" y="{places[p][1] - 1.0:.2f}">{letter}</text>'
                        for letter, p in LABELS.items() if p in places)
    layers.append(
        f'<g inkscape:groupmode="layer" id="layer-labels" inkscape:label="Labels" '
        f'style="font-family:\'Helvetica Neue\';font-weight:700;font-size:{size:.4f}px;fill:#000">\n'
        f'{letters}\n</g>')

    width, height = PAGE[0], round(height, 1)
    svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"\n'
        '     xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"\n'
        '     xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd"\n'
        f'     width="{width}mm" height="{height}mm" viewBox="0 0 {width} {height}">\n'
        '<sodipodi:namedview inkscape:document-units="mm"/>\n'
        + "\n".join(layers) + "\n</svg>\n")
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg)
    print(f"wrote {out_svg}  ({width} x {height} mm, {out_svg.stat().st_size / 1e6:.1f} MB)")


def export(svg, pdf, png):
    """PDF (text embedded as fonts) and a 600 dpi PNG preview, with Inkscape."""
    for out, options in ((pdf, ["--export-type=pdf"]),
                         (png, ["--export-type=png", "--export-dpi=600", "--export-background=white",
                                "--export-background-opacity=1"])):
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([INKSCAPE, str(svg), *options, f"--export-filename={out}"], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"wrote {out}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--only", help=f"comma-separated panels to capture ({', '.join(CAPTURES)})")
    parser.add_argument("--compose-only", action="store_true", help="skip the capture stage")
    parser.add_argument("--export-only", action="store_true", help="only export the SVG to PDF and PNG")
    parser.add_argument("--scale", type=float, default=ws.DEVICE_SCALE,
                        help=f"device scale factor: resolution of the canvas images (default {ws.DEVICE_SCALE})")
    parser.add_argument("--outdir", type=Path, default=FIGURES_DIR,
                        help="output root: <outdir>/svg, <outdir>/pdf, <outdir>/png (default paper/figures)")
    args = parser.parse_args()
    panel_dir = args.outdir / "pdf" / f"{NAME[:2]}_panels"
    svg = args.outdir / "svg" / f"{NAME}.svg"

    if not (args.compose_only or args.export_only):
        names = args.only.split(",") if args.only else list(CAPTURES)
        storage = local_storage()
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for name in names:
                context = ws.new_context(browser, local_storage=storage, device_scale=args.scale)
                CAPTURES[name](context.new_page(), panel_dir / f"{name}.pdf")
                context.close()
            browser.close()
    if not args.export_only:
        compose(panel_dir, svg)
    export(svg, args.outdir / "pdf" / f"{NAME}.pdf", args.outdir / "png" / f"{NAME}.png")


if __name__ == "__main__":
    main()
