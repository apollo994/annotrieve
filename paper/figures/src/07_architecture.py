"""Architecture of Annotrieve: from the annotation sources to the web interface and the CLI.

A diagram, with no datafreeze input: its whole content is in COLUMNS (boxes, left to right) and
ARROWS below.

Columns (relative widths in COLUMN_WIDTHS) span the height under the title; boxes stacked in a column share
its height in proportion to their content. In a box, the title and body are centred vertically and
the link sits on the bottom edge. Text keeps its size in points and is wrapped to the measured
width of its box (links after a "/"), so any --width/--height works as long as the text fits: a box
too small for its content is reported. Links are clickable in the PDF.

Output: figures/pdf/07_architecture.pdf, figures/png/07_architecture.png

Usage:
    python 07_architecture.py
    python 07_architecture.py --width 174 --height 70 --outdir /tmp/test
"""

import re
from dataclasses import dataclass

import utils
import cnsplots as cns
from matplotlib.patches import FancyBboxPatch

NAME = "07_architecture"
WIDTH = utils.FULL_WIDTH  # mm
HEIGHT = 56               # mm
TITLE = "Annotrieve architecture"

# --- style ----------------------------------------------------------------------------------------
COLORS = {  # (fill, edge) of each kind of box
    "sources": ("#e6f1fb", "#5b9bd5"),
    "busco": ("#ece8fb", "#8073aa"),
    "processing": ("#fdebd8", "#e8924a"),
    "repository": ("#e1f5e5", "#5eb075"),
    "server": ("#d5f5ef", "#3fa796"),
    "client": ("#eef0f4", "#7b8794"),
}
ARROW = "#5d6775"
LINK = "#0b4f9e"
BOX_LINEWIDTH = 0.8   # pt
ARROW_LINEWIDTH = 0.8
LINK_LINEWIDTH = 0.3  # underline

# --- layout (mm) ----------------------------------------------------------------------------------
MARGIN = 1.0          # around the figure
TITLE_BAND = 5.5      # above the boxes
COLUMN_GAP = 5.0      # holds the arrows
COLUMN_WIDTHS = (1, 1.12, 1, 1, 1)  # relative: each processing step fits on one line
STACK_GAP = 4.0       # between boxes stacked in a column
PADDING = 1.6         # between a box and its text
ROUNDING = 1.5        # corner radius
INDENT = 2.6          # of the text after a bullet or a number
LINE_STEP = 2.9       # between baselines
TITLE_STEP = 3.5      # from a box title to the first line under it
PARAGRAPH_GAP = 1.6   # extra space where the body has a GAP
ASCENT = 0.72         # cap height, as a fraction of the font size

# --- content --------------------------------------------------------------------------------------
GAP = ("gap", "")


def bullets(*items):
    return [("•", item) for item in items]


def numbered(*items):
    return [(f"{i}.", item) for i, item in enumerate(items, 1)]


@dataclass
class Box:
    """One box. ``body`` lists (kind, text): "text", "bold", GAP, or a bullet/number to hang it from."""
    kind: str    # key of COLORS
    title: str
    body: list
    link: str = ""


COLUMNS = [
    {"sources": Box("sources", "Sources",
                    bullets("NCBI RefSeq (GFF3)", "NCBI GenBank (GFF3)", "Ensembl (GFF3)", "Community registry"),
                    "github.com/guigolab/annotrieve-registry"),
     "busco": Box("busco", "BUSCO-tracker", [("text", "Precomputed BUSCO scores")],
                  "github.com/guigolab/BUSCO-tracker")},
    {"processing": Box("processing", "Processing",
                       numbered("Fetch & filter inventories", "Link taxonomy & assemblies",
                                "Process GFF3 (bgzip + CSI)", "Extract feature statistics",
                                "Ingest BUSCO scores", "Refresh taxon aggregates"))},
    {"repository": Box("repository", "Repository",
                       [("bold", "MongoDB 8"),
                        ("text", "Annotations, assemblies, taxonomy, statistics, BUSCO scores"),
                        GAP,
                        ("bold", "File store"),
                        ("text", "bgzip GFF3 (.gff.gz) + CSI index (.csi) for the genome browser")])},
    {"server": Box("server", "Server + API",
                   [("bold", "NGINX"),
                    ("text", "Serves the static web client and GFF3 files; proxies API requests"),
                    GAP,
                    ("bold", "FastAPI + Gunicorn"),
                    ("text", "REST API (JSON): annotations, assemblies, taxonomy, statistics")],
                   "genome.crg.es/annotrieve/api-docs")},
    {"web": Box("client", "Web interface",
                [("text", "Search, compare, statistics and taxon tree; embedded JBrowse 2")],
                "genome.crg.es/annotrieve"),
     "cli": Box("client", "annocli (CLI)",
                [("text", "Command-line client: download, summary, stats, alias")],
                "github.com/apollo994/annocli")},
]
# (from, to): horizontal, at the height of the centre of the smaller box
ARROWS = [("sources", "processing"), ("busco", "processing"), ("processing", "repository"),
          ("repository", "server"), ("web", "server"), ("cli", "server")]


# --- text -----------------------------------------------------------------------------------------

def points(size):
    """Font size in points -> mm."""
    return size * 25.4 / 72


def text_width(ax, s, fontsize, **style):
    """Width of ``s`` in mm. Measured 20x larger: at screen resolution, hinting widens small text."""
    text = ax.text(0, 0, s, fontsize=fontsize * 20, **style)
    width = text.get_window_extent(ax.figure.canvas.get_renderer()).width / ax.figure.dpi * 25.4
    text.remove()
    return width / 20


def wrap(ax, s, width, **style):
    """``s`` as lines no wider than ``width`` mm, broken at spaces, or after "/" if it has none."""
    pieces = re.findall(r"\S+\s*", s) if " " in s else re.findall(r"[^/]+/?", s)
    lines = [""]
    for piece in pieces:
        if lines[-1] and text_width(ax, (lines[-1] + piece).rstrip(), **style) > width:
            lines.append("")
        lines[-1] += piece
    return [line.rstrip() for line in lines]


def body_lines(ax, box, width):
    """Wrapped body of ``box``: ``[(marker, text, indent, weight, step from the line above)]``."""
    lines, extra = [], 0
    for kind, content in box.body:
        if (kind, content) == GAP:
            extra = PARAGRAPH_GAP
            continue
        marker = "" if kind in ("text", "bold") else kind
        indent = INDENT if marker else 0
        weight = "bold" if kind == "bold" else "normal"
        for line in wrap(ax, content, width - indent, fontsize=utils.SMALL_FONT_SIZE, fontweight=weight):
            step = (LINE_STEP if lines else TITLE_STEP) + extra
            lines.append((marker, line, indent, weight, step))
            marker, extra = "", 0
    return lines


# --- drawing --------------------------------------------------------------------------------------

def heights(ax, box, width):
    """Heights in mm of the title and body of ``box``, and of its link with the space above it."""
    body = points(utils.FONT_SIZE) * ASCENT + sum(line[-1] for line in body_lines(ax, box, width))
    link = len(wrap(ax, box.link, width, fontsize=utils.SMALL_FONT_SIZE)) * LINE_STEP if box.link else 0
    return body, link


def draw_box(ax, box, x, y, w, h):
    """Draw ``box`` with its top-left corner at (x, y): y runs downwards."""
    fill, edge = COLORS[box.kind]
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={ROUNDING}",
                                facecolor=fill, edgecolor=edge, linewidth=BOX_LINEWIDTH))
    left, width = x + PADDING, w - 2 * PADDING
    body, link = heights(ax, box, width)
    slack = h - 2 * PADDING - body - link
    if slack < 0:
        print(f"WARNING: the text of '{box.title}' is {-slack:.1f} mm too tall for its box: increase --height")

    small = dict(fontsize=utils.SMALL_FONT_SIZE, va="baseline", ha="left")
    baseline = y + PADDING + slack / 2 + points(utils.FONT_SIZE) * ASCENT
    ax.text(left, baseline, box.title, fontsize=utils.FONT_SIZE, fontweight="bold", color=utils.INK,
            va="baseline", ha="left")
    for marker, line, indent, weight, step in body_lines(ax, box, width):
        baseline += step
        ax.text(left, baseline, marker, color=utils.INK, **small)
        ax.text(left + indent, baseline, line, color=utils.INK, fontweight=weight, **small)

    if box.link:
        lines = wrap(ax, box.link, width, fontsize=utils.SMALL_FONT_SIZE)
        for i, line in enumerate(lines):
            baseline = y + h - PADDING - 0.4 - (len(lines) - 1 - i) * LINE_STEP
            ax.text(left, baseline, line, color=LINK, url=f"https://{box.link}", **small)
            end = left + text_width(ax, line, fontsize=utils.SMALL_FONT_SIZE)
            ax.plot([left, end], [baseline + 0.4] * 2, color=LINK, linewidth=LINK_LINEWIDTH)


def place(ax, width, height):
    """``{box name: (x, y, w, h)}`` in mm; boxes stacked in a column are sized by their content."""
    top, bottom = MARGIN + TITLE_BAND, height - MARGIN
    unit = (width - 2 * MARGIN - COLUMN_GAP * (len(COLUMNS) - 1)) / sum(COLUMN_WIDTHS)
    places, x = {}, MARGIN
    for column, ratio in zip(COLUMNS, COLUMN_WIDTHS, strict=True):
        w = unit * ratio
        needed = {name: sum(heights(ax, box, w - 2 * PADDING)) + 2 * PADDING for name, box in column.items()}
        available = bottom - top - STACK_GAP * (len(column) - 1)
        y = top
        for name in column:
            h = available * needed[name] / sum(needed.values())
            places[name] = (x, y, w, h)
            y += h + STACK_GAP
        x += w + COLUMN_GAP
    return places


def draw_arrow(ax, start, end):
    """Horizontal arrow between the facing edges of two boxes, level with the smaller one's centre."""
    (x0, y0, w0, h0), (x1, y1, w1, h1) = start, end
    y = y0 + h0 / 2 if h0 <= h1 else y1 + h1 / 2
    tail, head = (x0 + w0, x1) if x0 < x1 else (x0, x1 + w1)
    ax.annotate("", xy=(head, y), xytext=(tail, y),
                arrowprops=dict(arrowstyle="-|>,head_length=0.4,head_width=0.16", mutation_scale=9, color=ARROW,
                                linewidth=ARROW_LINEWIDTH, shrinkA=0.5, shrinkB=0.5, joinstyle="miter"))


def main():
    args = utils.cli(__doc__, width=WIDTH, height=HEIGHT)
    fig = cns.figure(width=args.width, height=args.height, unit="mm")
    ax = fig.add_axes([0, 0, 1, 1])  # the whole figure, in mm from its top-left corner
    ax.set(xlim=(0, args.width), ylim=(args.height, 0))
    ax.axis("off")

    ax.text(MARGIN, MARGIN + points(utils.PANEL_LABEL_SIZE) * ASCENT, TITLE, color=utils.INK, va="baseline",
            ha="left", fontsize=utils.PANEL_LABEL_SIZE, fontweight="bold")
    places = place(ax, args.width, args.height)
    for column in COLUMNS:
        for name, box in column.items():
            draw_box(ax, box, *places[name])
    for start, end in ARROWS:
        draw_arrow(ax, places[start], places[end])
    utils.save(fig, NAME, args.outdir, dpi=args.dpi)


if __name__ == "__main__":
    main()
