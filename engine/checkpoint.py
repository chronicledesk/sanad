"""Three-slide design checkpoint: new palette + real sourced images.
Cover, anatomy (s1), exercise (s5). Separate output so the delivered deck is untouched."""
import json
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

WHITE = RGBColor(0xFF, 0xFF, 0xFF)
INK = RGBColor(0x0D, 0x14, 0x18)
INK2 = RGBColor(0x3F, 0x4A, 0x4F)
TEAL = RGBColor(0x0B, 0x55, 0x63)
ACCENT = RGBColor(0xC2, 0x41, 0x0C)
FONT = "Arial"
W, H = 13.333, 7.5
M = 0.85
SRC_X = 0.08  # source block sits on the image's own left edge

state = json.load(open("out/state.json"))
s1, s5 = state["specs"]["s1"], state["specs"]["s5"]


def rtl(p, on=True):
    pPr = p._pPr if p._pPr is not None else p._p.get_or_add_pPr()
    pPr.set("rtl", "1" if on else "0")


def textbox(slide, x, y, w, h, anchor=MSO_ANCHOR.TOP):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    return tf


def para(tf, text, size, color, bold=False, space_after=0, first=False, line=None,
         align=PP_ALIGN.RIGHT, rtl_on=True):
    p = tf.paragraphs[0] if first else tf.add_paragraph()
    p.alignment = align
    rtl(p, rtl_on)
    r = p.add_run()
    r.text = text
    f = r.font
    f.name = FONT
    f.size = Pt(size)
    f.bold = bold
    f.color.rgb = color
    if line:
        p.line_spacing = line
    p.space_after = Pt(space_after)
    return p


def rect(slide, x, y, w, h, color):
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.fill.solid()
    sh.fill.fore_color.rgb = color
    sh.line.fill.background()
    sh.shadow.inherit = False
    return sh


def header(slide, label, title, rule_w=2.7):
    tf = textbox(slide, W - M - 9.0, 0.62, 9.0, 0.3)
    para(tf, label, 13, TEAL, bold=True, first=True)
    tf = textbox(slide, W - M - 9.0, 0.95, 9.0, 0.8)
    para(tf, title, 34, INK, bold=True, first=True)
    rect(slide, W - M - rule_w, 1.68, rule_w, 0.055, TEAL)


def sources(slide, lines, y):
    """Compact block: one source per line, 9pt, tight leading, flush to the image edge."""
    tf = textbox(slide, SRC_X, y, W - 2 * SRC_X, 0.62)
    for i, t in enumerate(lines):
        para(tf, t, 9, INK2, first=(i == 0), line=1.0, align=PP_ALIGN.LEFT, rtl_on=False)


def bullets(slide, items, x, y, w, size=17, gap=0.62):
    cy = y
    for t in items:
        rect(slide, x + w - 0.085, cy + 0.10, 0.085, 0.26, TEAL)
        tf = textbox(slide, x, cy, w - 0.28, 0.55)
        para(tf, t, size, INK, first=True, line=1.25)
        cy += gap
    return cy


prs = Presentation()
prs.slide_width, prs.slide_height = Inches(W), Inches(H)
blank = prs.slide_layouts[6]

# ---------------- 1. cover
s = prs.slides.add_slide(blank)
rect(s, 0, 0, W, H, WHITE)
rect(s, W - 0.34, 0, 0.34, H, TEAL)              # spine on the right edge (RTL reading)
rect(s, W - 0.395, 0, 0.055, H, ACCENT)          # warm line flush against the spine
tf = textbox(s, 1.6, 1.55, W - 3.2, 0.4)
para(tf, "تأهيل الرباط الصليبي الأمامي", 15, TEAL, bold=True, first=True)
tf = textbox(s, 1.6, 2.05, W - 3.2, 2.0)
para(tf, "من الإصابة إلى العودة للملاعب", 46, INK, bold=True, first=True, line=1.15)
para(tf, "مسار علاجي مبني على البروتوكولات المنشورة", 24, INK2, line=1.2)
rect(s, W - 5.1, 4.55, 3.5, 0.07, TEAL)
tf = textbox(s, 1.6, 4.85, W - 3.2, 0.9)
para(tf, "مراجعة علمية لطلبة الطب · 2026", 15, INK2, first=True)

# ---------------- 2. anatomy (s1)
s = prs.slides.add_slide(blank)
rect(s, 0, 0, W, H, WHITE)
header(s, "التركيب التشريحي", s1["visual"]["title"])
s.shapes.add_picture("assets/knee-ar-white.png", Inches(0), Inches(1.80), width=Inches(5.15))
bullets(s, s1["bullets"], 6.75, 2.05, 5.7, size=17, gap=0.78)
sources(s, [
    "المصدر: Knee diagram، Mysid، Wikimedia Commons، ملكية عامة",
    "StatPearls: Anatomy, Bony Pelvis and Lower Limb, Knee Anterior Cruciate Ligament",
    "Physiopedia: Anterior Cruciate Ligament (ACL)",
], 6.80)

# ---------------- 3. exercise (s5)
s = prs.slides.add_slide(blank)
rect(s, 0, 0, W, H, WHITE)
header(s, "التمارين", "ما يُبدأ به في الأسابيع الأولى")
s.shapes.add_picture("assets/slr-clean.png", Inches(0), Inches(2.75), width=Inches(5.6))
bullets(s, s5["bullets"][:3], 6.75, 2.0, 5.7, size=17, gap=0.72)
tf = textbox(s, 6.75, 4.35, 5.7, 0.45)
para(tf, "مدى الحركة المسموح", 13, TEAL, bold=True, first=True)
tf = textbox(s, 6.75, 4.75, 5.7, 0.9)
para(tf, "من 0° إلى 80°", 34, ACCENT, bold=True, first=True)
tf = textbox(s, 6.2, 5.55, 6.25, 0.4)
para(tf, "ضغط الساق والقرفصاء الجزئي، والرباعية المفتوحة من 30° إلى 90°", 13, INK2, first=True)
sources(s, [
    "المصدر: BruceBlaus، Exercise Straight Leg Raises، Wikimedia Commons، CC BY-SA 4.0",
    "Tri-Service ACL Protocol (2020), phase 1",
    "OHSU ACL Rehabilitation Protocol (2024)",
], 6.55)

prs.save("out/checkpoint.pptx")
print("saved out/checkpoint.pptx")
