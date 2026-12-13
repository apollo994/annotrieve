"""Helpers to print views of the live Annotrieve web interface as vector PDFs (headless Chromium).

A view is printed with Chromium's PDF backend at the size of the browser viewport, so the layout is
the one on screen, and the PDF is then cropped (CropBox/TrimBox) to one element. HTML text, borders,
fills and inline SVG stay vectors; <canvas> elements (Chart.js, the d3 taxonomy views, the genes
heatmap) are embedded as images at the context's device scale factor (2 = 192 dpi at 1 CSS px, higher
once the panel is scaled down into a figure).

Fonts: the app's fonts are variable fonts, which Chromium embeds as Type 3 (not editable in
Illustrator or Inkscape, rejected by some journals). prepare() sets every element in Helvetica Neue,
or Menlo where the element was monospace: static fonts that Chromium embeds as TrueType.

pdf_to_svg() turns a printed panel into an SVG that Inkscape edits well: text stays text, set in the
installed Helvetica Neue / Menlo (Inkscape's own PDF importer drops text in some of Chromium's
nested groups and ignores the crop offset, so PyMuPDF does the conversion).
"""

import base64
import json
import re
import urllib.request
from pathlib import Path

import pymupdf
from pypdf import PdfReader, PdfWriter
from pypdf.generic import RectangleObject

BASE_URL = "https://genome.crg.es/annotrieve"
API_URL = f"{BASE_URL}/api/v0"
STATIC_SANS = '"Helvetica Neue", Helvetica, Arial, sans-serif'
STATIC_MONO = 'Menlo, Monaco, "Courier New", monospace'
DEVICE_SCALE = 2

# Applied right before printing: Chromium rasterises shadows and backdrop filters, and CSS
# animations (spinners, collapsibles) must not be caught mid-way.
EXPORT_CSS = """
*, *::before, *::after { box-shadow: none !important; backdrop-filter: none !important;
                         -webkit-backdrop-filter: none !important;
                         transition: none !important; animation: none !important;
                         caret-color: transparent !important; }
::-webkit-scrollbar { display: none !important; }
* { scrollbar-width: none !important; }
"""

# Elements blurring what lies behind them (floating toolbars) have a transparent or translucent
# background: once the blur is switched off, what lies behind would show through. Give them the
# page background instead.
OPAQUE_BLUR_JS = """
() => {
  for (const e of document.querySelectorAll('body, body *')) {
    const cs = getComputedStyle(e);
    const blur = cs.backdropFilter || cs.webkitBackdropFilter;
    if (blur && blur !== 'none')
      e.style.setProperty('background-color', 'var(--background, #fff)', 'important');
  }
}
"""

# Text filled with a gradient (CSS background-clip: text, the app logo) prints as a gradient box:
# give each letter its own solid colour, sampled from the gradient at the letter's centre.
GRADIENT_TEXT_JS = r"""
() => {
  for (const e of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(e);
    if ((cs.backgroundClip !== 'text' && cs.webkitBackgroundClip !== 'text') || e.dataset.figGradient) continue;
    const box = e.getBoundingClientRect();
    if (box.width < 1) continue;
    const stops = [...cs.backgroundImage.matchAll(/((?:oklch|oklab|rgba?|hsla?)\([^)]*\)|#[0-9a-f]{3,8})\s*([\d.]+)?(px|%)?/gi)];
    const canvas = document.createElement('canvas');
    canvas.width = Math.ceil(box.width); canvas.height = 1;
    const ctx = canvas.getContext('2d', {willReadFrequently: true});
    const gradient = ctx.createLinearGradient(0, 0, box.width, 0);
    stops.forEach((m, i) => {
      const at = m[2] === undefined ? i / (stops.length - 1) : m[3] === 'px' ? m[2] / box.width : m[2] / 100;
      gradient.addColorStop(Math.min(1, Math.max(0, at)), m[1]);
    });
    ctx.fillStyle = gradient; ctx.fillRect(0, 0, canvas.width, 1);
    const text = e.textContent;
    e.textContent = '';
    for (const ch of text) { const s = document.createElement('span'); s.textContent = ch; e.appendChild(s); }
    e.style.setProperty('background', 'none', 'important');
    for (const s of e.children) {
      const q = s.getBoundingClientRect();
      const x = Math.min(canvas.width - 1, Math.max(0, Math.round(q.left + q.width / 2 - box.left)));
      const [r, g, b] = ctx.getImageData(x, 0, 1, 1).data;
      s.style.setProperty('color', `rgb(${r}, ${g}, ${b})`, 'important');
      s.style.setProperty('-webkit-text-fill-color', `rgb(${r}, ${g}, ${b})`, 'important');
    }
    e.dataset.figGradient = '1';
  }
}
"""

STATIC_FONTS_JS = """
([sans, mono]) => {
  const els = [...document.querySelectorAll('body, body *')];
  const isMono = els.map(e => /mono/i.test(getComputedStyle(e).fontFamily));
  els.forEach((e, i) => e.style.setProperty('font-family', isMono[i] ? mono : sans, 'important'));
}
"""


# Hide (visibility, so the layout does not move) every subtree lying wholly outside a region, so that
# the printed page holds only what the crop shows: smaller files, no invisible objects in Inkscape.
HIDE_OUTSIDE_JS = """
([l, t, r, b]) => {
  const outside = e => { const q = e.getBoundingClientRect();
                         return q.right < l || q.left > r || q.bottom < t || q.top > b; };
  const hidden = [];
  const visit = e => {   // true if e and all its descendants lie outside the region
    const kids = [...e.children].map(visit);
    const out = outside(e) && kids.every(Boolean);
    if (!out) [...e.children].forEach((c, i) => { if (kids[i]) hidden.push(c); });
    return out;
  };
  visit(document.body);
  hidden.forEach(e => e.style.setProperty('visibility', 'hidden', 'important'));
}
"""


def api_get(path):
    """GET <API_URL>/<path> and decode the JSON."""
    with urllib.request.urlopen(f"{API_URL}/{path}", timeout=60) as response:
        return json.load(response)


def new_context(browser, viewport=(1440, 900), local_storage=None, device_scale=DEVICE_SCALE):
    """A light-theme context; local_storage ({key: json-able value}) is set before the app loads."""
    storage = {"ui-store": {"state": {"theme": "light"}, "version": 0}, **(local_storage or {})}
    context = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]},
                                  device_scale_factor=device_scale, color_scheme="light")
    script = "".join(f"localStorage.setItem({json.dumps(k)}, {json.dumps(json.dumps(v))});"
                     for k, v in storage.items())
    context.add_init_script(script)
    return context


def wait_gone(page, selector, timeout=60_000):
    """Wait until no element matching ``selector`` (a Playwright selector) is visible."""
    page.locator(selector).first.wait_for(state="hidden", timeout=timeout)


def settle(page, ms=1500):
    """Let network requests, redraws and JS-driven animations (Chart.js, d3) finish."""
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(ms)


def fit_viewport(page, height=None, width=None):
    """Resize the viewport (CSS px), keeping the other dimension, then let the page redraw."""
    size = page.viewport_size
    page.set_viewport_size({"width": int(width or size["width"]), "height": int(height or size["height"])})
    settle(page, 1200)


def prepare(page, static_fonts=True):
    """Static fonts (see module doc), solid-coloured gradient text, no shadows, blur (translucent
    backgrounds made opaque), animations or scrollbars, screen media.

    Call it before measuring anything that sets the viewport size; print_region() calls it again
    (for elements rendered since) right before measuring the region it prints.
    """
    if static_fonts:
        page.evaluate(STATIC_FONTS_JS, [STATIC_SANS, STATIC_MONO])
    page.evaluate(GRADIENT_TEXT_JS)   # after the fonts: it measures the letters
    page.evaluate(OPAQUE_BLUR_JS)   # before EXPORT_CSS switches the blur off
    page.evaluate("""css => { if (!document.getElementById('fig-export-css')) {
        const s = document.createElement('style'); s.id = 'fig-export-css'; s.textContent = css;
        document.head.appendChild(s); } }""", EXPORT_CSS)
    page.emulate_media(media="screen")
    settle(page, 1500)   # fonts changed: canvases may redraw on resize


def print_element(page, element, path, pad=8, static_fonts=True):
    """Print ``element`` (a Locator) plus ``pad`` CSS px around it: see print_region()."""
    print_region(page, element.bounding_box, path, pad, static_fonts)


def print_viewport(page, path, static_fonts=True):
    """Print the whole viewport: see print_region()."""
    size = page.viewport_size
    print_region(page, lambda: {"x": 0, "y": 0, "width": size["width"], "height": size["height"]},
                 path, 0, static_fonts)


def print_region(page, measure, path, pad=8, static_fonts=True):
    """Print the viewport as one PDF page, cropped (CropBox and TrimBox) to a region plus ``pad`` px.

    ``measure()`` returns the region as {x, y, width, height} in CSS px; it is called after prepare(),
    so it sees the final layout. The region must lie inside the viewport: enlarge it first with
    fit_viewport() if needed. Elements wholly outside the region are hidden before printing.
    """
    prepare(page, static_fonts)
    box = measure()
    vw, vh = page.viewport_size["width"], page.viewport_size["height"]
    path = Path(path)
    if box["y"] + box["height"] > vh + 1 or box["x"] + box["width"] > vw + 1:
        raise RuntimeError(f"{path.name}: region {box} exceeds the viewport {vw}x{vh}")
    left, top = max(0, box["x"] - pad), max(0, box["y"] - pad)
    right, bottom = min(vw, box["x"] + box["width"] + pad), min(vh, box["y"] + box["height"] + pad)

    page.evaluate(HIDE_OUTSIDE_JS, [left, top, right, bottom])
    path.parent.mkdir(parents=True, exist_ok=True)
    page.pdf(path=str(path), width=f"{vw}px", height=f"{vh}px", print_background=True,
             page_ranges="1", margin={"top": "0", "right": "0", "bottom": "0", "left": "0"})

    # CSS px -> PDF points, with the PDF's y axis pointing up
    reader = PdfReader(path)
    pdf_page = reader.pages[0]
    w_pt, h_pt = float(pdf_page.mediabox.width), float(pdf_page.mediabox.height)
    sx, sy = w_pt / vw, h_pt / vh
    crop = RectangleObject([left * sx, h_pt - bottom * sy, right * sx, h_pt - top * sy])
    pdf_page.cropbox = crop
    pdf_page.trimbox = crop
    writer = PdfWriter()
    writer.add_page(pdf_page)
    with open(path, "wb") as fh:
        writer.write(fh)
    print(f"wrote {path}  ({right - left:.0f} x {bottom - top:.0f} px of a {vw} x {vh} viewport)")


def _font_attributes(match):
    """font-family="ABCDEF+HelveticaNeue-BoldItalic" -> family, weight and style attributes."""
    family, _, style = match.group(1).split("+")[-1].partition("-")
    family = {"HelveticaNeue": "Helvetica Neue"}.get(family, family)
    weight = "700" if "Bold" in style else "500" if "Medium" in style else "400"
    italic = ' font-style="italic"' if "Italic" in style else ""
    return f'font-family="{family}" font-weight="{weight}"{italic}'


def pdf_to_svg(pdf_path):
    """The cropped page of ``pdf_path`` as SVG markup (user unit: 1 pt), text kept as text.

    Font names (subset PostScript names in the PDF) become family/weight/style that Inkscape matches
    to the installed fonts, and each text run keeps only its start position instead of one x per
    glyph, so that edited text flows normally. Same fonts, so the layout does not change.

    Masked images squeezed to a sliver (Chromium's tiling of large canvases leaves 1 px wide edge
    tiles scaled to ~1e-4 pt) are dropped: invisible, but Inkscape runs out of memory rendering
    their masks to PDF and silently leaves out everything drawn after them.
    """
    with pymupdf.open(pdf_path) as doc:
        svg = doc[0].get_svg_image(text_as_path=False)
    svg = svg.replace(' font-weight="bold"', "").replace(' font-style="italic"', "")   # from the font name
    svg = re.sub(r'font-family="([^"]+)"', _font_attributes, svg)
    svg = re.sub(r'<g mask="url\(#[^)]+\)">\s*<g transform="matrix\(([-\d.e]+),0,0,([-\d.e]+),[^)]*\)">'
                 r'\s*<(?:image|use)\b[^>]*/>\s*</g>\s*</g>',
                 lambda m: "" if min(abs(float(m[1])), abs(float(m[2]))) < 1e-3 else m[0], svg)
    svg = _alpha_into_images(svg)
    return re.sub(r'(<tspan[^>]*?) x="([-\d.e]+)[^"]*"', r'\1 x="\2"', svg)


_IMAGE = r'<image id="([\w-]+)" width="(\d+)" height="(\d+)" xlink:href="data:image/png;base64,([^"]+)"/>'
_USE = r'<use xlink:href="#([\w-]+)" x="0" y="0" width="\d+" height="\d+"/>'
_PLACED = rf'<g transform="([^"]+)">\s*(?:{_IMAGE}|{_USE})\s*</g>'   # an image, or a reuse of one


def _alpha_into_images(svg):
    """Every image drawn through a mask that is just an image of the same size, in the same place
    (Chromium's way of printing a <canvas> with transparency: colour image + soft mask), becomes one
    RGBA PNG. Inkscape exports SVG masks to PDF at a low resolution, which blurs canvas drawings."""
    images = {m[1]: (int(m[2]), int(m[3]), m[4]) for m in re.finditer(_IMAGE, svg)}
    masks = {}   # mask id: (transform, image id)
    for m in re.finditer(rf'<mask id="([\w-]+)">\s*{_PLACED}\s*</mask>', svg):
        masks[m[1]] = (m[2], m[3] or m[7])

    def merge(m):
        mask = masks.get(m[1])
        image_id = m[3] or m[7]
        if not mask or mask[0] != m[2] or image_id not in images or mask[1] not in images:
            return m[0]
        (w, h, rgb), (mw, mh, alpha) = images[image_id], images[mask[1]]
        if (w, h) != (mw, mh):
            return m[0]
        colour = pymupdf.Pixmap(base64.b64decode(re.sub(r"\s", "", rgb)))
        grey = pymupdf.Pixmap(base64.b64decode(re.sub(r"\s", "", alpha)))
        if colour.alpha or grey.n != 1 or grey.alpha:
            return m[0]
        data = base64.b64encode(pymupdf.Pixmap(colour, grey).tobytes("png")).decode()
        return (f'<g transform="{m[2]}">\n<image width="{w}" height="{h}" '
                f'xlink:href="data:image/png;base64,{data}"/>\n</g>')
    svg = re.sub(rf'<g mask="url\(#([\w-]+)\)">\s*{_PLACED}\s*</g>', merge, svg)
    # masks and images no longer referenced
    for mask_id in masks:
        if f"url(#{mask_id})" not in svg:
            svg = re.sub(rf'<mask id="{mask_id}">.*?</mask>\s*', "", svg, count=1, flags=re.S)
    return svg
