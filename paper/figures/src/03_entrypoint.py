"""Figure 3 (entry points): Annotrieve's API, CLI and web interface, as an Inkscape SVG.

Laid out after the mockup GUIplots/Slide3.png. A header band (the Annotrieve wordmark, an API box and
a CLI box with its commands, arrows from the API to the CLI and to the GUI) sits over a large GUI box,
in which views of the live site illustrate:

    A. Search and filtering   the filter sidebar of the annotations page, next to the Annotation
                              Overview of the Ensembl Gallus gallus annotation
    B. Comparison             analytics of the "aves" filter set, BUSCO, the four favourites as
                              reference lines
    C. Visualisation          the genome browser on a Passer domesticus region
    D. Taxonomy summary       taxonomy of Aves, radial tree to family, BUSCO
    E. Download and Upload    the Download Source button with the files it downloads, the Upload
                              custom GFF / JSON button (private uploads), and the public registry on
                              GitHub (GitHub mark, link)

Same three stages as 03_web_interface.py, whose views (and their state: favourites, filter set,
genome browser window) this script reuses:

1. capture: each view is printed from headless Chromium as a vector PDF cropped to the panel:
   figures/pdf/03_entrypoint_panels/<panel>.pdf.
2. compose: the panels, converted to SVG with text kept as text, are placed in their slots (see
   layout()), one Inkscape layer per panel, clipped; the header, the GUI box and every title are SVG
   text and shapes in their own layers: figures/svg/03_entrypoint.svg.
3. export (Inkscape): figures/pdf/03_entrypoint.pdf and a 600 dpi PNG preview.
   After editing the SVG by hand, re-export it with --export-only (compose would overwrite it).

Usage:
    python 03_entrypoint.py                        # capture all panels, compose, export
    python 03_entrypoint.py --only filters,upload  # capture these again, compose, export
    python 03_entrypoint.py --compose-only         # re-place the captured panels (layout edits)
    python 03_entrypoint.py --export-only          # export the (hand-edited) SVG to PDF and PNG
"""

import argparse
import importlib
import re
from html import escape
from pathlib import Path

from playwright.sync_api import sync_playwright

import webshot as ws

web = importlib.import_module("03_web_interface")   # views shared with the full web-interface figure

FIGURES_DIR = web.FIGURES_DIR
NAME = "03_entrypoint"
PAGE = (174, 87.5)  # mm: two-column width, landscape (70% of the first draft's 125 mm)
PT = 25.4 / 72      # mm per point

# --- text ---------------------------------------------------------------------------------------
API_URL = "genome.crg.es/annotrieve/api-docs/"
GUI_URL = "genome.crg.es/annotrieve"
CLI_URL = "https://github.com/guigolab/annocli"
CLI_COMMANDS = ["annocli download", "annocli summary", "annocli stats", "annocli alias"]
TITLES = {"A": "Search and filtering", "B": "Comparison", "C": "Visualisation",
          "D": "Taxonomy summary", "E": "Download\nand Upload"}   # \n: a second line
DOWNLOADS = [("Annotations", "(.gff)"), ("Assemblies", "(.fa)"), ("Genes (bulk)", "(.fa)")]
UPLOADS = ["Private", "(.gff and .json)"]                     # lines beside the Upload button
REGISTRY = ("Public (.gff)", "https://github.com/guigolab/annotrieve-registry")   # after the GitHub mark
# GitHub's mark (Octicons mark-github), in a 16 x 16 box
GITHUB_MARK = ("M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49"
               "-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 "
               "1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59"
               ".82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 "
               "1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 "
               "3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42"
               "-3.58-8-8-8z")

# --- style --------------------------------------------------------------------------------------
SANS, MONO = "'Helvetica Neue'", "Menlo"
HEADING_SIZE = 14   # pt, bold: API, CLI, GUI
TITLE_SIZE = 8      # pt: "A. Search and filtering"
TEXT_SIZE = 6       # pt: links, commands, file lists
LOGO_SIZE = 20      # pt, bold
# the app's --primary, --secondary and --accent (light theme), as the browser renders them
LOGO_GRADIENT = ["#008caa", "#d3721e", "#796ae5"]
INK = "#000"
LINK = "#555"
RULE = "#c8c8c8"    # dividers inside the GUI box
FRAME = "#dddddd"   # thin frame around each screenshot (None: no frame)
UNFRAMED = {"download", "upload"}   # no page edge to show
LINE = 0.35         # mm: boxes and arrows

# Crops, as fractions (left, top, right, bottom) of the captured panel.
CROPS = {}

# --- state of the views not shared with 03_web_interface.py -----------------------------------------
JBROWSE_ACCESSION = "GCA_016699485.1"            # Gallus gallus bGalGal1.mat.broiler.GRCg7b
JBROWSE_WINDOW = ("1", 4_687_784, 5_058_189)     # region shown (seqid, start, end)
JBROWSE_HIDDEN_TRACKS = ["Hiller Lab, Senckenberg Research Institute"]   # TOGA
JBROWSE_VIEWPORT = (1600, 860)
TAXONOMY_VIEWPORT = (1500, 1150)  # as the tree of 03_web_interface.py


# --- views ----------------------------------------------------------------------------------------

def capture_filters(page, path):
    """The annotations page's filter sidebar, from the app header down to Saved Filters."""
    ws.fit_viewport(page, width=1440, height=860)
    web.goto(page, "/annotations/")
    page.get_by_placeholder("Search by organism, taxon or assembly...").wait_for()
    page.get_by_text("Saved Filters").wait_for()
    ws.settle(page, 1500)
    sidebar = page.locator('div[class*="md:w-[360px]"]').first

    def region():
        box = sidebar.bounding_box()
        return {"x": 0, "y": 0, "width": box["x"] + box["width"], "height": box["y"] + box["height"]}
    ws.print_region(page, region, path, pad=0)


def capture_download(page, path):
    """The Download Source button (with its info button) of the Annotation Overview."""
    ws.fit_viewport(page, width=1440, height=900)
    web.goto(page, f"/annotations/?annotation_id={web.FAVORITES[0]}")
    button = page.get_by_role("button", name="Download Source")
    button.wait_for()
    ws.settle(page, 1000)
    group = button.locator("xpath=..")
    # the overview behind the button is light grey: print it on white, as on the slide
    group.evaluate("""e => { for (let p = e.parentElement; p; p = p.parentElement)
                               p.style.setProperty('background-color', '#fff', 'important'); }""")
    ws.print_element(page, group, path, pad=2)


def capture_upload(page, path):
    """The Upload custom GFF / JSON button of the favourites page."""
    ws.fit_viewport(page, width=1440, height=900)
    web.goto(page, "/annotations/favorites/")
    button = page.get_by_role("button", name="Upload custom GFF or JSON")
    button.wait_for()
    page.mouse.move(1, 1)
    ws.settle(page, 1000)
    ws.print_element(page, button, path, pad=2)


# Lowest visible bottom (CSS px) of the elements matching a selector: each one clipped by its
# ancestors that hide their overflow (scrolled track contents reach below the view).
VISIBLE_BOTTOM_JS = """
selector => Math.max(...[...document.querySelectorAll(selector)].map(e => {
  const q = e.getBoundingClientRect();
  if (q.width < 50 || q.height <= 0) return -Infinity;
  let b = q.bottom;
  for (let p = e.parentElement; p; p = p.parentElement)
    if (getComputedStyle(p).overflowY !== 'visible') b = Math.min(b, p.getBoundingClientRect().bottom);
  return b;
}))
"""


def capture_jbrowse(page, path):
    """The genome browser alone (details sidebar hidden) on JBROWSE_WINDOW, without the tracks of
    JBROWSE_HIDDEN_TRACKS."""
    # The browser opens on the linked locus plus a flank of 10% of its length on each side
    # (front/lib/genome-browser-link.ts), and keeps it when the view is resized: link the window
    # minus the flanks.
    seqid, start, end = JBROWSE_WINDOW
    flank = round((end - start + 1) / 1.2 * 0.1)
    ws.fit_viewport(page, width=JBROWSE_VIEWPORT[0], height=JBROWSE_VIEWPORT[1])
    web.goto(page, f"/jbrowse/?accession={JBROWSE_ACCESSION}&loc={seqid}:{start + flank}..{end - flank}")
    embed = page.locator(".jbrowse-embed")
    embed.wait_for()
    page.get_by_text(re.compile(r"^\d+ annotations?$")).first.wait_for()
    page.get_by_role("button", name="Close sidebar").filter(has_text="Hide").click()
    for name in JBROWSE_HIDDEN_TRACKS:
        label = embed.get_by_text(name, exact=True).first
        label.wait_for()
        label.locator("xpath=ancestor::*[.//button][1]").locator("button").first.click()   # its x
        label.wait_for(state="detached")
    page.wait_for_function("""() => {
      const v = document.querySelector('.jbrowse-embed');
      return v && !/Loading/.test(v.innerText) && v.querySelectorAll('svg').length > 3;
    }""", timeout=120_000)
    page.mouse.move(1, 1)
    ws.settle(page, 4000)
    # the linked locus is highlighted (a translucent band over all tracks): leave it out
    page.evaluate("""() => document.querySelectorAll('.jbrowse-embed [class*="-highlight"]')
                      .forEach(e => e.style.setProperty('display', 'none', 'important'))""")
    print("genome browser on", page.evaluate("""() => [...document.querySelectorAll('.jbrowse-embed input')]
                                                  .map(i => i.value).find(v => v.includes('..'))"""))

    def region():   # down to the bottom of the tracks left
        bottom = page.evaluate(VISIBLE_BOTTOM_JS, ".jbrowse-embed svg, .jbrowse-embed canvas")
        return {"x": 0, "y": 0, "width": page.viewport_size["width"], "height": min(bottom + 4, page.viewport_size["height"])}
    ws.print_region(page, region, path, pad=0)


def capture_taxonomy(page, path):
    """The whole taxonomy page: tree of Aves to family, BUSCO, with its toolbars, legend and the
    children of Aves."""
    web.tree(page, "BUSCO", viewport=TAXONOMY_VIEWPORT)   # the tree is sized when the page loads
    ws.print_viewport(page, path)


CAPTURES = {
    "filters": capture_filters,
    "overview": lambda page, path: web.capture_overview(page, path, web.FAVORITES[0]),
    "analytics_busco": web.CAPTURES["analytics_busco"],
    "jbrowse": capture_jbrowse,
    "taxonomy": capture_taxonomy,
    "download": capture_download,
    "upload": capture_upload,
}


# --- layout (mm) ----------------------------------------------------------------------------------
# The header band, then the GUI box with three columns: A | B over C | D, and a row for E along the
# bottom. D is as tall as the columns and as wide as that makes it; B and C share what is left.
HEADER = {
    "logo": (0.3, 9.6),                 # baseline start of the wordmark
    "api": (50, 0.6, 45, 12),           # x, y, width, height of the API box
    "cli": (102, 0.6, 71.6, 12),
}
GUI = (0.4, 15.5, 173.2, 71.7)          # the GUI box
X_RANGE = (4, 170)                      # inside the GUI box
A_WIDTH = 42
COLUMN_GAP = 4.0
TITLE_BASELINE = 21.6                   # of "GUI" and of the titles of B and D
E_ROW = (76.5, 87.2)                    # y range of the E row (its top is a divider)
BUTTON_HEIGHT = 5.0                     # captured buttons in E
E_X = {"download": 25.0, "upload": 74.5, "registry": 124.5}   # left edge of each part of E
GITHUB_SIZE = 2.4                       # mm: the GitHub mark, inline with "Public (.gff)"


def fit(size, slot, mode="contain", align=(0.5, 0.5)):
    """Where a panel of ``size`` (w, h) goes in ``slot`` (x, y, w, h): (x, y, scale, shown height).

    contain: as large as fits, aligned in the slot by ``align`` (fractions of the slack in x and y);
    width: as wide as the slot, cropped at the bottom to the slot's height.
    """
    (pw, ph), (x, y, w, h) = size, slot
    if mode == "width":
        s = w / pw
        return x, y, s, min(ph, h / s)
    s = min(w / pw, h / ph)
    return x + (w - pw * s) * align[0], y + (h - ph * s) * align[1], s, ph


def columns(sizes):
    """x ranges of the three columns, and the top and bottom of the panels in them."""
    x0, x1 = X_RANGE
    top, bottom = TITLE_BASELINE + 2.0, E_ROW[0] - 2.0
    d_width = (bottom - top) * sizes["taxonomy"][0] / sizes["taxonomy"][1] if "taxonomy" in sizes else 50
    a1 = x0 + A_WIDTH
    d0 = x1 - d_width
    return [(x0, a1), (a1 + COLUMN_GAP, d0 - COLUMN_GAP), (d0, x1)], top, bottom


def layout(sizes):
    """{panel: (x, y, scale, shown height in panel units)}, and {title letter: (x, baseline)}."""
    places, titles = {}, {}
    ((a0, a1), (b0, b1), (d0, d1)), top, bottom = columns(sizes)
    title = TITLE_SIZE * PT

    # A, under the GUI heading: the filter sidebar as tall as the space left, the overview beside it,
    # cropped at the bottom
    titles["A"] = (a0, TITLE_BASELINE + 6.0)
    a_top = titles["A"][1] + 2.0
    if "filters" in sizes:
        places["filters"] = fit(sizes["filters"], (a0, a_top, a1 - a0, bottom - a_top), align=(0, 0))
        right = a0 + sizes["filters"][0] * places["filters"][2] + 1.5
    else:
        right = a0
    if "overview" in sizes:
        places["overview"] = fit(sizes["overview"], (right, a_top, a1 - right, bottom - a_top), "width")

    # B over C
    titles["B"] = (b0, TITLE_BASELINE)
    y = top
    if "analytics_busco" in sizes:
        places["analytics_busco"] = fit(sizes["analytics_busco"], (b0, y, b1 - b0, 40), align=(0, 0))
        y += sizes["analytics_busco"][1] * places["analytics_busco"][2]
    y += 3.0 + title
    titles["C"] = (b0, y)
    if "jbrowse" in sizes:
        places["jbrowse"] = fit(sizes["jbrowse"], (b0, y + 2.0, b1 - b0, bottom - y - 2.0), align=(0, 0))

    # D
    titles["D"] = (d0, TITLE_BASELINE)
    if "taxonomy" in sizes:
        places["taxonomy"] = fit(sizes["taxonomy"], (d0, top, d1 - d0, bottom - top), align=(1, 0))

    # E: title, Download Source, what it downloads, Upload, what it uploads
    mid = (E_ROW[0] + E_ROW[1]) / 2
    lines = TITLES["E"].count("\n") + 1
    titles["E"] = (a0, mid - (lines - 1) * title * 1.2 / 2 + title * 0.36)
    for name in ("download", "upload"):
        x = E_X[name]
        if name in sizes:
            places[name] = fit(sizes[name], (x, mid - BUTTON_HEIGHT / 2, 60, BUTTON_HEIGHT), align=(0, 0.5))
    return places, titles


# --- composition ----------------------------------------------------------------------------------

def text(x, y, s, size, weight=400, family=SANS, fill=INK, style=""):
    return (f'<text x="{x:.2f}" y="{y:.2f}" style="font-family:{family};font-weight:{weight};'
            f'font-size:{size * PT:.4f}px;fill:{fill}{style}">{escape(s)}</text>')


def link(x, y, url):
    return text(x, y, url, TEXT_SIZE, fill=LINK)   # not underlined: Inkscape drops it from the PDF


def box(x, y, w, h, r=1.2):
    return (f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{r}" '
            f'style="fill:none;stroke:{INK};stroke-width:{LINE}"/>')


def arrow(x0, y0, x1, y1, head=1.6):
    """A line from (x0, y0) to (x1, y1), horizontal or vertical, with a filled head at its end."""
    dx, dy = (x1 > x0) - (x1 < x0), (y1 > y0) - (y1 < y0)
    bx, by = x1 - dx * head, y1 - dy * head              # base of the head
    px, py = -dy * head * 0.45, dx * head * 0.45           # half its width, across the line
    return (f'<path d="M{x0:.2f},{y0:.2f} L{bx:.2f},{by:.2f}" style="fill:none;stroke:{INK};stroke-width:{LINE}"/>'
            f'<path d="M{x1:.2f},{y1:.2f} L{bx + px:.2f},{by + py:.2f} L{bx - px:.2f},{by - py:.2f} Z" '
            f'style="fill:{INK};stroke:none"/>')


def layer(name, content):
    return f'<g inkscape:groupmode="layer" id="layer-{name}" inkscape:label="{name}">\n{content}\n</g>'


def header():
    lx, ly = HEADER["logo"]
    stops = "".join(f'<stop offset="{i / (len(LOGO_GRADIENT) - 1):.2f}" stop-color="{c}"/>'
                    for i, c in enumerate(LOGO_GRADIENT))
    width = 10 * 0.56 * LOGO_SIZE * PT   # about 0.56 em a letter
    logo = (f'<defs><linearGradient id="logo-gradient" gradientUnits="userSpaceOnUse" '
            f'x1="{lx}" y1="0" x2="{lx + width:.2f}" y2="0">{stops}'
            f'</linearGradient></defs>'
            f'<text x="{lx}" y="{ly}" style="font-family:{SANS};font-weight:700;font-size:{LOGO_SIZE * PT:.4f}px;'
            f'letter-spacing:-0.25px;fill:url(#logo-gradient)">Annotrieve</text>')
    ax, ay, aw, ah = HEADER["api"]
    cx, cy, cw, ch = HEADER["cli"]
    api = box(ax, ay, aw, ah) + text(ax + 3, ay + 6.2, "API", HEADING_SIZE, 700) + link(ax + 3, ay + 10.2, API_URL)
    step = 2.55
    commands = "".join(text(cx + 46.5, cy + ch / 2 - step * 1.5 + TEXT_SIZE * PT * 0.36 + step * i, c, TEXT_SIZE, family=MONO)
                       for i, c in enumerate(CLI_COMMANDS))
    cli = box(cx, cy, cw, ch) + text(cx + 3, cy + 6.2, "CLI", HEADING_SIZE, 700) + link(cx + 3, cy + 10.2, CLI_URL) + commands
    arrows = (arrow(ax + aw, ay + ah / 2, cx, ay + ah / 2)
              + arrow(ax + aw / 2, ay + ah, ax + aw / 2, GUI[1]))
    return layer("Header", "\n".join([logo, api, cli, arrows]))


def gui_frame(sizes):
    x, y, w, h = GUI
    ((a0, a1), (b0, b1), (d0, d1)), _, bottom = columns(sizes)
    rule = f'style="fill:none;stroke:{RULE};stroke-width:0.25"'
    # gui = text(a0, TITLE_BASELINE + 0.4, "GUI", HEADING_SIZE, 700)
    gui = text(a0, TITLE_BASELINE + 0.4, "SPA", HEADING_SIZE, 700)
    lines = [box(x, y, w, h, r=1.8),
             f'<path d="M{(a1 + b0) / 2:.2f},{y + 2.5} V{bottom}" {rule}/>',
             f'<path d="M{(b1 + d0) / 2:.2f},{y + 2.5} V{bottom}" {rule}/>',
             f'<path d="M{a0},{E_ROW[0]} H{d1}" {rule}/>',
             gui, link(a0 + 0.72 * HEADING_SIZE * PT * 3 + 1.5, TITLE_BASELINE, GUI_URL)]
    return layer("GUI", "\n".join(lines))


def title_text(x, y, s):
    """A panel title; each \n in ``s`` starts a new line."""
    lines = s.split("\n")
    if len(lines) == 1:
        return text(x, y, s, TITLE_SIZE)
    spans = "".join(f'<tspan x="{x:.2f}" dy="{0 if i == 0 else TITLE_SIZE * PT * 1.2:.3f}">{escape(line)}</tspan>'
                    for i, line in enumerate(lines))
    return (f'<text x="{x:.2f}" y="{y:.2f}" style="font-family:{SANS};font-weight:400;'
            f'font-size:{TITLE_SIZE * PT:.4f}px;fill:{INK}">{spans}</text>')


E_STEP = 2.6   # mm between the lines of the texts in E


def e_baseline(n):
    """Baseline of the first of ``n`` lines centred in the E row."""
    return (E_ROW[0] + E_ROW[1]) / 2 - E_STEP * (n - 1) / 2 + TEXT_SIZE * PT * 0.36


def e_texts(places, sizes):
    """The texts after each button in E: downloads as name and extension columns, uploads as lines."""
    size = TEXT_SIZE + 0.5

    def right_of(name, default):
        if name not in places:
            return default
        x, _, s, _ = places[name]
        return x + sizes[name][0] * s + 2.5

    x, y0 = right_of("download", 52), e_baseline(len(DOWNLOADS))
    downloads = "".join(text(x, y0 + E_STEP * i, name, size) + text(x + 14.0, y0 + E_STEP * i, ext, size)
                        for i, (name, ext) in enumerate(DOWNLOADS))
    x, y0 = right_of("upload", 103), e_baseline(len(UPLOADS))
    uploads = "".join(text(x, y0 + E_STEP * i, line, size) for i, line in enumerate(UPLOADS))
    return downloads + uploads


def registry():
    """E, last part: the GitHub mark and "Public (.gff)", the registry's URL below."""
    x, y0 = E_X["registry"], e_baseline(2)
    cap = 0.72 * (TEXT_SIZE + 0.5) * PT                # cap height of the first line
    top = y0 - cap / 2 - GITHUB_SIZE / 2               # the mark centred on the capitals
    mark = (f'<path d="{GITHUB_MARK}" transform="matrix({GITHUB_SIZE / 16:.5f} 0 0 {GITHUB_SIZE / 16:.5f} '
            f'{x:.3f} {top:.3f})" style="fill:{INK};fill-rule:evenodd"/>')
    label, url = REGISTRY
    return layer("registry", mark + text(x + GITHUB_SIZE + 0.9, y0, label, TEXT_SIZE + 0.5)
                 + link(x, y0 + E_STEP, url))


def compose(panel_dir, out_svg):
    panels = {}   # name: (svg body, crop rectangle in the panel's own units)
    for name in CAPTURES:
        pdf = panel_dir / f"{name}.pdf"
        if not pdf.exists():
            print(f"skipped {name}: {pdf} not captured yet")
            continue
        body, pw, ph = web._svg_body(ws.pdf_to_svg(pdf), name)
        cl, ct, cr, cb = CROPS.get(name, (0, 0, 0, 0))
        panels[name] = (body, (cl * pw, ct * ph, pw * (1 - cl - cr), ph * (1 - ct - cb)))
    sizes = {name: crop[2:] for name, (_, crop) in panels.items()}
    places, titles = layout(sizes)

    layers = [header(), gui_frame(sizes)]
    for name, (body, (cx, cy, cw, ch)) in panels.items():
        x, y, s, shown = places[name]
        frame = (f'\n<rect x="{x:.3f}" y="{y:.3f}" width="{cw * s:.3f}" height="{shown * s:.3f}" '
                 f'style="fill:none;stroke:{FRAME};stroke-width:0.2"/>') if FRAME and name not in UNFRAMED else ""
        layers.append(layer(name,
            f'<clipPath id="{name}-crop"><rect x="{cx:.3f}" y="{cy:.3f}" width="{cw:.3f}" height="{shown:.3f}"/></clipPath>\n'
            f'<g id="{name}" transform="matrix({s:.6f} 0 0 {s:.6f} {x - cx * s:.4f} {y - cy * s:.4f})" '
            f'clip-path="url(#{name}-crop)">\n{body}\n</g>{frame}'))
        print(f"placed {name:<16} x={x:6.1f} y={y:6.1f} w={cw * s:5.1f} h={shown * s:5.1f} mm")

    layers.append(layer("Titles", "\n".join(title_text(x, y, f"{letter}. {TITLES[letter]}")
                                            for letter, (x, y) in titles.items()) + e_texts(places, sizes)))
    layers.append(registry())

    width, height = PAGE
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
    panel_dir = args.outdir / "pdf" / f"{NAME}_panels"
    svg = args.outdir / "svg" / f"{NAME}.svg"

    if not (args.compose_only or args.export_only):
        names = args.only.split(",") if args.only else list(CAPTURES)
        storage = web.local_storage()
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for name in names:
                context = ws.new_context(browser, local_storage=storage, device_scale=args.scale)
                CAPTURES[name](context.new_page(), panel_dir / f"{name}.pdf")
                context.close()
            browser.close()
    if not args.export_only:
        compose(panel_dir, svg)
    web.export(svg, args.outdir / "pdf" / f"{NAME}.pdf", args.outdir / "png" / f"{NAME}.png")


if __name__ == "__main__":
    main()
