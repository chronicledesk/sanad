"""Native, editable slide visuals. One grid, one type scale, one accent.

Every renderer draws with python-pptx shapes, tables or a native chart, so the
deck stays editable and nothing is a bitmap. Text is Arabic RTL; Latin strings
(urls, units) stay LTR inside their own run.
"""
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

INK = RGBColor(0x25, 0x1F, 0x21)
INK2 = RGBColor(0x58, 0x52, 0x54)
TEAL = RGBColor(0x73, 0xA8, 0x9A)
TEAL_SOFT = RGBColor(0xE8, 0xF0, 0xED)
SAND = RGBColor(0xF4, 0xEF, 0xEC)
HAIR = RGBColor(0xEA, 0xE9, 0xEA)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
FONT = "Arial"
NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


# ------------------------------------------------------------------ primitives
def rtl(paragraph, align=PP_ALIGN.RIGHT, on=True):
    paragraph.alignment = align
    paragraph._p.get_or_add_pPr().set("rtl", "1" if on else "0")


def text(slide, left, top, width, height, body, *, size=16, bold=False, color=INK,
         align=PP_ALIGN.RIGHT, rtl_on=True, spacing=1.0, anchor=MSO_ANCHOR.TOP, font=FONT):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.text = body
    rtl(p, align, rtl_on)
    p.line_spacing = spacing
    for run in p.runs:
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.color.rgb = color
        run.font.name = font
    return box


def card(slide, left, top, width, height, fill=SAND, line=None, radius=None):
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE,
                                   left, top, width, height)
    if radius:
        try:
            shape.adjustments[0] = radius
        except Exception:  # noqa: BLE001
            pass
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    if line:
        shape.line.color.rgb = line
        shape.line.width = Pt(0.75)
    else:
        shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def rule(slide, left, top, width, color=HAIR, height=Emu(9525)):
    line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, width, height)
    line.fill.solid()
    line.fill.fore_color.rgb = color
    line.line.fill.background()
    line.shadow.inherit = False
    return line


def bullets(slide, left, top, width, height, lines, size=17, color=INK, gap=12):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = line.lstrip("-•* ").strip()
        rtl(p)
        p.space_after = Pt(gap)
        p.line_spacing = 1.2
        pPr = p._p.get_or_add_pPr()
        pPr.append(pPr.makeelement(NS + "buFont", {"typeface": "Arial"}))
        pPr.append(pPr.makeelement(NS + "buChar", {"char": "•"}))
        for run in p.runs:
            run.font.size = Pt(size)
            run.font.color.rgb = color
            run.font.name = FONT
    return box


# ------------------------------------------------------------------ visuals
def timeline(slide, spec, box):
    """Horizontal RTL phase strip: chips joined by a rule, each with window and goal."""
    left, top, width, height = box
    items = spec["items"][:5]
    n = len(items)
    pad = Inches(0.12)
    chip_w = int((width - pad * (n - 1)) / n)
    line_y = top + int(height * 0.30)
    rule(slide, left, line_y, width, TEAL, Emu(19050))
    for i, it in enumerate(items):
        x = left + width - chip_w - i * (chip_w + pad)      # RTL: first phase on the right
        dot = slide.shapes.add_shape(MSO_SHAPE.OVAL, x + chip_w // 2 - Inches(0.055), line_y - Inches(0.045),
                                     Inches(0.11), Inches(0.11))
        dot.fill.solid(); dot.fill.fore_color.rgb = TEAL; dot.line.fill.background(); dot.shadow.inherit = False
        text(slide, x, top, chip_w, Inches(0.3), it.get("window", ""), size=12, bold=True, color=TEAL)
        text(slide, x, line_y + Inches(0.16), chip_w, Inches(0.3), it.get("label", ""), size=13, bold=True)
        text(slide, x, line_y + Inches(0.52), chip_w, int(height - (line_y - top) - Inches(0.52)),
             it.get("goal", ""), size=11.5, color=INK2, spacing=1.15)
        if it.get("criteria"):
            text(slide, x, top + height - Inches(0.62), chip_w, Inches(0.6),
                 it["criteria"], size=10.5, color=INK2, spacing=1.1)


def table(slide, spec, box):
    left, top, width, height = box
    headers = spec["headers"][:4]
    rows = spec["rows"][:6]
    cols = len(headers)
    caption = " ".join(str(spec.get("caption") or "").split())
    reserve = Inches(0.52) if caption else 0
    shape = slide.shapes.add_table(len(rows) + 1, cols, left, top, width, height - reserve)
    tbl = shape.table
    tbl.first_row = True
    for c in range(cols):
        tbl.columns[c].width = int(width / cols)
    size_head = 12.5 if cols <= 3 else 11.0
    size_body = 11.5 if cols <= 3 else 10.0
    row_h = int((height - reserve) / (len(rows) + 1))
    for r in range(len(rows) + 1):
        tbl.rows[r].height = row_h
    for c, head in enumerate(headers):
        cell = tbl.cell(0, c)
        cell.fill.solid(); cell.fill.fore_color.rgb = TEAL_SOFT
        cell.margin_left = cell.margin_right = Inches(0.08)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = cell.text_frame.paragraphs[0]
        p.text = head
        rtl(p)
        for run in p.runs:
            run.font.size = Pt(size_head); run.font.bold = True; run.font.color.rgb = INK; run.font.name = FONT
    for r, row in enumerate(rows, start=1):
        for c in range(cols):
            cell = tbl.cell(r, c)
            cell.fill.solid()
            cell.fill.fore_color.rgb = WHITE if r % 2 else RGBColor(0xFB, 0xF9, 0xF8)
            cell.margin_left = cell.margin_right = Inches(0.08)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = cell.text_frame.paragraphs[0]
            p.text = str(row[c]) if c < len(row) else ""
            rtl(p)
            for run in p.runs:
                run.font.size = Pt(size_body); run.font.color.rgb = INK; run.font.name = FONT
    if caption:
        text(slide, left + Inches(0.06), top + height - reserve + Inches(0.08), width - Inches(0.12),
             Inches(0.4), caption, size=9.5, color=INK2, align=PP_ALIGN.CENTER, spacing=1.15)


def chart(slide, spec, box):
    left, top, width, height = box
    data = CategoryChartData()
    data.categories = spec["labels"][:6]
    data.add_series(spec.get("series_name") or "القيمة", [float(v) for v in spec["values"][:6]])
    gframe = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, left, top, width, height, data)
    chart_obj = gframe.chart
    chart_obj.has_legend = False
    chart_obj.font.size = Pt(11)
    chart_obj.font.name = FONT
    chart_obj.font.color.rgb = INK
    plot = chart_obj.plots[0]
    plot.gap_width = 60
    plot.has_data_labels = True
    labels = plot.data_labels
    labels.font.size = Pt(11)
    labels.font.bold = True
    labels.font.color.rgb = INK
    labels.number_format = '0"%"' if spec.get("unit") == "%" else "General"
    labels.number_format_is_linked = False
    series = plot.series[0]
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = TEAL
    va = chart_obj.value_axis
    va.has_major_gridlines = True
    va.major_gridlines.format.line.color.rgb = HAIR
    va.format.line.color.rgb = HAIR
    va.tick_labels.font.size = Pt(10)
    ca = chart_obj.category_axis
    ca.format.line.color.rgb = HAIR
    ca.tick_labels.font.size = Pt(10)
    if spec.get("unit"):
        text(slide, left, top + height - Inches(0.05), width, Inches(0.25),
             "الوحدة: %s" % spec["unit"], size=9.5, color=INK2)


def stats(slide, spec, box):
    left, top, width, height = box
    items = spec["items"][:3]
    n = len(items)
    pad = Inches(0.18)
    w = int((width - pad * (n - 1)) / n)
    for i, it in enumerate(items):
        x = left + width - w - i * (w + pad)
        card(slide, x, top, w, height, fill=WHITE, line=HAIR)
        value = " ".join(str(it.get("value", "")).split())
        label = " ".join(str(it.get("label", "")).split())
        if len(label) > 58:
            label = label[:58].rsplit(" ", 1)[0]
        text(slide, x + Inches(0.06), top + Inches(0.30), w - Inches(0.12), Inches(0.75), value,
             size=30 if len(value) <= 6 else 24, bold=True, color=TEAL, align=PP_ALIGN.CENTER)
        text(slide, x + Inches(0.14), top + Inches(1.22), w - Inches(0.28), height - Inches(1.4),
             label, size=11, color=INK2, align=PP_ALIGN.CENTER, spacing=1.35)


import math

def diagram(slide, spec, box):
    """Anterior teaching schematic of the knee: femoral condyles, tibial plateau,
    patella, and the ACL running from the lateral femoral condyle to the medial
    tibial plateau. Drawn to relative proportion, labelled, nothing invented."""
    import math
    left, top, width, height = box
    cx = left + width // 2
    bone = RGBColor(0xE7, 0xDF, 0xD9)
    edge = RGBColor(0xC5, 0xB9, 0xB1)

    def shape(kind, x, y, w, h, fill=bone, line=edge, lw=0.75):
        sp = slide.shapes.add_shape(kind, int(x), int(y), int(w), int(h))
        sp.fill.solid(); sp.fill.fore_color.rgb = fill
        if line:
            sp.line.color.rgb = line; sp.line.width = Pt(lw)
        else:
            sp.line.fill.background()
        sp.shadow.inherit = False
        return sp

    shape(MSO_SHAPE.ROUNDED_RECTANGLE, cx - Inches(0.62), top + Inches(0.02), Inches(1.24), Inches(1.05))
    shape(MSO_SHAPE.OVAL, cx - Inches(1.30), top + Inches(0.76), Inches(1.22), Inches(0.84))
    shape(MSO_SHAPE.OVAL, cx + Inches(0.08), top + Inches(0.76), Inches(1.22), Inches(0.84))
    shape(MSO_SHAPE.ROUNDED_RECTANGLE, cx - Inches(1.30), top + Inches(1.84), Inches(2.60), Inches(0.32))
    shape(MSO_SHAPE.ROUNDED_RECTANGLE, cx - Inches(0.56), top + Inches(2.12), Inches(1.12), Inches(0.95))
    shape(MSO_SHAPE.OVAL, cx - Inches(0.72), top + Inches(1.30), Inches(0.66), Inches(0.78),
          fill=RGBColor(0xF0, 0xEA, 0xE5), line=edge)
    x1, y1 = cx - Inches(0.78), top + Inches(1.02)
    x2, y2 = cx + Inches(0.72), top + Inches(1.90)
    length = math.hypot(x2 - x1, y2 - y1)
    angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
    band = shape(MSO_SHAPE.ROUNDED_RECTANGLE, (x1 + x2) / 2 - length / 2, (y1 + y2) / 2 - Inches(0.10),
                 length, Inches(0.20), fill=TEAL, line=None)
    band.rotation = angle

    def leader(ax, ay, bx, by):
        ln = slide.shapes.add_connector(1, int(ax), int(ay), int(bx), int(by))
        ln.line.color.rgb = RGBColor(0xB9, 0xAF, 0xA8)
        ln.line.width = Pt(0.75)

    lw = Inches(1.30)
    text(slide, left + Inches(0.02), top + Inches(1.02), lw, Inches(0.5), "اللقمة الفخذية الوحشية",
         size=9.5, color=INK2, spacing=1.1)
    leader(left + Inches(0.02) + lw, top + Inches(1.22), cx - Inches(1.02), top + Inches(1.20))
    text(slide, left + Inches(0.02), top + Inches(2.30), lw, Inches(0.35), "الرضفة", size=9.5, color=INK2)
    leader(left + Inches(0.02) + lw, top + Inches(2.42), cx - Inches(0.70), top + Inches(1.70))
    text(slide, left + width - Inches(0.02) - lw, top + Inches(1.02), lw, Inches(0.5), "اللقمة الفخذية الإنسية",
         size=9.5, color=INK2, spacing=1.1)
    leader(left + width - Inches(0.02) - lw, top + Inches(1.22), cx + Inches(1.02), top + Inches(1.20))
    text(slide, left + width - Inches(0.02) - lw, top + Inches(2.30), lw, Inches(0.35), "الصفيحة الظنبوبية",
         size=9.5, color=INK2)
    leader(left + width - Inches(0.02) - lw, top + Inches(2.42), cx + Inches(0.78), top + Inches(2.00))
    text(slide, left + width - Inches(0.02) - lw, top + Inches(0.34), lw, Inches(0.5), "الرباط الصليبي الأمامي",
         size=9.5, bold=True, color=TEAL, spacing=1.1)
    leader(left + width - Inches(0.02) - lw, top + Inches(0.66), (x1 + x2) / 2, (y1 + y2) / 2)
    if spec.get("caption"):
        text(slide, left + Inches(0.05), top + height - Inches(0.34), width - Inches(0.1), Inches(0.3),
             spec["caption"], size=8, color=INK2)


def list_panel(slide, spec, box):
    """Labelled factor panel: short items, teal marker, no invented numbers."""
    left, top, width, height = box
    items = spec["items"][:5]
    step = int(height / max(len(items), 1))
    for i, it in enumerate(items):
        y = top + step * i
        dot = slide.shapes.add_shape(MSO_SHAPE.OVAL, left + width - Inches(0.14), y + Inches(0.14),
                                     Inches(0.10), Inches(0.10))
        dot.fill.solid(); dot.fill.fore_color.rgb = TEAL
        dot.line.fill.background(); dot.shadow.inherit = False
        text(slide, left, y, width - Inches(0.26), Inches(0.3), it.get("label", ""), size=13, bold=True)
        if it.get("note"):
            text(slide, left, y + Inches(0.26), width - Inches(0.26), step - Inches(0.3),
                 it["note"], size=10.5, color=INK2, spacing=1.15)


def chain(slide, spec, box):
    """Three steps right to left, an arrow between them: what happens, what it
    produces, what it costs. Each step carries one sourced statement."""
    left, top, width, height = box
    items = spec["items"][:3]
    n = len(items)
    gap = Inches(0.34)
    w = int((width - gap * (n - 1)) / n)
    for i, it in enumerate(items):
        x = left + width - w - i * (w + gap)
        card(slide, x, top, w, height, fill=WHITE, line=HAIR)
        text(slide, x + Inches(0.14), top + Inches(0.16), w - Inches(0.28), Inches(0.34),
             it.get("label", ""), size=13.5, bold=True, color=TEAL, align=PP_ALIGN.CENTER)
        rule(slide, x + Inches(0.5), top + Inches(0.62), w - Inches(1.0), color=HAIR)
        text(slide, x + Inches(0.16), top + Inches(0.78), w - Inches(0.32), height - Inches(0.95),
             it.get("body", ""), size=11.5, color=INK, align=PP_ALIGN.RIGHT, spacing=1.25)
        if i < n - 1:
            text(slide, x - gap, top + Inches(0.90), gap, Inches(0.5), "\u2190", size=22, color=INK2,
                 align=PP_ALIGN.CENTER, rtl_on=False)


RENDERERS = {"list": list_panel, "timeline": timeline, "table": table, "chart": chart,
             "stats": stats, "diagram": diagram, "chain": chain}


def render(slide, spec, box):
    fn = RENDERERS.get(spec.get("type"))
    if fn:
        fn(slide, spec, box)
        return True
    return False
