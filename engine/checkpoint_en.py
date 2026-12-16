"""English three-slide checkpoint: same system as the Arabic file, English copy for PT students.
Separate output; the Arabic checkpoint and the delivered deck are untouched."""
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

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(W), Inches(H)
blank = prs.slide_layouts[6]


def textbox(slide, x, y, w, h, anchor=MSO_ANCHOR.TOP):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    return tf


def para(tf, text, size, color, bold=False, first=False, line=None, align=PP_ALIGN.LEFT):
    p = tf.paragraphs[0] if first else tf.add_paragraph()
    p.alignment = align
    r = p.add_run()
    r.text = text
    f = r.font
    f.name = FONT
    f.size = Pt(size)
    f.bold = bold
    f.color.rgb = color
    if line:
        p.line_spacing = line
    p.space_after = Pt(0)
    return p


def rect(slide, x, y, w, h, color):
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.fill.solid()
    sh.fill.fore_color.rgb = color
    sh.line.fill.background()
    sh.shadow.inherit = False
    return sh


def header(slide, label, title, rule_w=2.7):
    tf = textbox(slide, M, 0.62, 9.0, 0.3)
    para(tf, label, 13, TEAL, bold=True, first=True)
    tf = textbox(slide, M, 0.95, 9.0, 0.8)
    para(tf, title, 34, INK, bold=True, first=True)
    rect(slide, M, 1.68, rule_w, 0.055, TEAL)


def bullets(slide, items, x, y, w, size=17, gap=0.72):
    cy = y
    for t in items:
        rect(slide, x, cy + 0.10, 0.085, 0.26, TEAL)
        tf = textbox(slide, x + 0.28, cy, w - 0.28, 0.6)
        para(tf, t, size, INK, first=True, line=1.25)
        cy += gap
    return cy


def sources(slide, lines, x, w, y=6.72):
    tf = textbox(slide, x, y, w, 0.62)
    for i, t in enumerate(lines):
        para(tf, t, 9, INK2, first=(i == 0), line=1.0)


# ---------------- 1. cover
s = prs.slides.add_slide(blank)
rect(s, 0, 0, W, H, WHITE)
rect(s, 0, 0, 0.34, H, TEAL)                 # spine on the left edge (LTR reading)
rect(s, 0.34, 0, 0.055, H, ACCENT)           # warm line flush against the spine
tf = textbox(s, 1.6, 1.55, W - 3.2, 0.4)
para(tf, "ACL REHABILITATION", 15, TEAL, bold=True, first=True)
tf = textbox(s, 1.6, 2.05, W - 3.2, 2.0)
para(tf, "From Injury to Return to Sport", 46, INK, bold=True, first=True, line=1.15)
para(tf, "A pathway built on published protocols", 24, INK2, line=1.2)
rect(s, 1.6, 4.55, 3.5, 0.07, TEAL)
tf = textbox(s, 1.6, 4.85, W - 3.2, 0.9)
para(tf, "Evidence review for physical therapy students · 2026", 15, INK2, first=True)

# ---------------- 2. anatomy
s = prs.slides.add_slide(blank)
rect(s, 0, 0, W, H, WHITE)
header(s, "ANATOMY", "The ACL and its two bundles")
IMG = 4.78
s.shapes.add_picture("assets/knee-en-white.png", Inches(W - IMG), Inches(1.80), width=Inches(IMG))
bullets(s, [
    "Intra-articular: lateral femoral condyle to the anterior tibial plateau",
    "Anteromedial bundle resists anterior tibial translation",
    "Posterolateral bundle governs rotational and lateral stability",
    "Each bundle is taut at a different knee angle",
], M, 2.05, 5.75, size=17, gap=0.92)
sources(s, [
    "Source: Knee diagram, Mysid, Wikimedia Commons, public domain",
    "StatPearls: Anatomy, Bony Pelvis and Lower Limb, Knee Anterior Cruciate Ligament",
    "Physiopedia: Anterior Cruciate Ligament (ACL)",
], W - IMG - 0.1, IMG + 0.1)

# ---------------- 3. exercise
s = prs.slides.add_slide(blank)
rect(s, 0, 0, W, H, WHITE)
header(s, "EXERCISE", "What phase 1 starts with")
IMG2 = 5.2
s.shapes.add_picture("assets/slr-clean.png", Inches(W - IMG2), Inches(2.75), width=Inches(IMG2))
bullets(s, [
    "Start with quadriceps setting, straight-leg raises and knee range of motion",
    "Progress to strength, balance and neuromuscular control",
    "Choose the exercise by phase and by patient response",
], M, 2.05, 6.0, size=17, gap=0.92)
tf = textbox(s, M, 4.75, 6.0, 0.45)
para(tf, "Range of motion allowed", 13, TEAL, bold=True, first=True)
tf = textbox(s, M, 5.12, 6.0, 0.9)
para(tf, "0° to 80°", 34, ACCENT, bold=True, first=True)
tf = textbox(s, M, 5.9, 6.0, 0.4)
para(tf, "Leg press and mini-squat; open-chain quadriceps 30° to 90°", 13, INK2, first=True)
sources(s, [
    "Source: BruceBlaus, Exercise Straight Leg Raises, Wikimedia Commons, CC BY-SA 4.0",
    "Tri-Service ACL Protocol (2020), phase 1",
    "OHSU ACL Rehabilitation Protocol (2024)",
], W - IMG2 - 0.1, IMG2 + 0.1, y=6.55)

prs.save("out/checkpoint-en.pptx")
print("saved out/checkpoint-en.pptx")
