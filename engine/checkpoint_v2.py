"""Checkpoint v2: type floor, no dead space, clinical Arabic/Latin family.
Builds out/checkpoint-ar.pptx and out/checkpoint-en.pptx from the same system."""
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
W, H = 13.333, 7.5
LABEL_PT, TITLE_PT, BODY_PT, HERO_PT, SRC_PT = 17, 44, 22, 46, 11

AR = dict(
    font="Noto Sans Arabic", rtl=True, out="out/checkpoint-ar.pptx",
    cover_label="تأهيل الرباط الصليبي الأمامي",
    cover_title="من الإصابة إلى العودة للملاعب",
    cover_sub="مسار علاجي مبني على البروتوكولات المنشورة",
    cover_meta="مراجعة علمية لطلبة العلاج الطبيعي · 2026",
    a_label="التركيب التشريحي",
    a_title="الرباط الصليبي الأمامي وحزمتاه",
    a_points=[
        "داخل المفصل، من لقمة الفخذ الوحشية إلى مقدمة سطح القصبة",
        "الحزمة الأمامية الإنسية تقاوم انزلاق القصبة للأمام",
        "الحزمة الخلفية الوحشية تضبط الثبات الدوراني والجانبي",
        "كل حزمة مشدودة عند زاوية مختلفة من ثني الركبة",
    ],
    a_src=[
        "المصدر: Knee diagram، Mysid، Wikimedia Commons، ملكية عامة",
        "StatPearls: Anatomy, Knee Anterior Cruciate Ligament",
        "Physiopedia: Anterior Cruciate Ligament (ACL)",
    ],
    e_label="التمارين",
    e_title="ما تُبدأ به المرحلة الأولى",
    e_points=[
        "ابدأ بضبط الرباعية ورفع الساق وتحريك الركبة",
        "تدرّج إلى القوة والتوازن والتحكم العصبي العضلي",
        "اختر التمرين وفق المرحلة واستجابة المريض",
    ],
    e_claim_label="مدى الحركة المسموح",
    e_claim="من 0° إلى 80°",
    e_claim_sub="ضغط الساق والقرفصاء الجزئي، والرباعية المفتوحة من 30° إلى 90°",
    e_src=[
        "المصدر: BruceBlaus، Exercise Straight Leg Raises، Wikimedia Commons، CC BY-SA 4.0",
        "Tri-Service ACL Protocol (2020), phase 1",
        "OHSU ACL Rehabilitation Protocol (2024)",
    ],
    knee="assets/knee-ar-white.png", slr="assets/slr-clean.png",
)

EN = dict(
    font="Noto Sans Arabic", rtl=False, out="out/checkpoint-en.pptx",
    cover_label="ACL REHABILITATION",
    cover_title="From Injury to Return to Sport",
    cover_sub="A pathway built on published protocols",
    cover_meta="Evidence review for physical therapy students · 2026",
    a_label="ANATOMY",
    a_title="The ACL and its two bundles",
    a_points=[
        "Intra-articular, from the lateral femoral condyle to the anterior tibial plateau",
        "Anteromedial bundle resists anterior tibial translation",
        "Posterolateral bundle governs rotational and lateral stability",
        "Each bundle is taut at a different knee angle",
    ],
    a_src=[
        "Source: Knee diagram, Mysid, Wikimedia Commons, public domain",
        "StatPearls: Anatomy, Knee Anterior Cruciate Ligament",
        "Physiopedia: Anterior Cruciate Ligament (ACL)",
    ],
    e_label="EXERCISE",
    e_title="What phase 1 starts with",
    e_points=[
        "Start with quadriceps setting, straight-leg raises and knee ROM",
        "Progress to strength, balance and neuromuscular control",
        "Choose the exercise by phase and by patient response",
    ],
    e_claim_label="Range of motion allowed",
    e_claim="0° to 80°",
    e_claim_sub="Leg press and mini-squat; open-chain quadriceps 30° to 90°",
    e_src=[
        "Source: BruceBlaus, Exercise Straight Leg Raises, Wikimedia Commons, CC BY-SA 4.0",
        "Tri-Service ACL Protocol (2020), phase 1",
        "OHSU ACL Rehabilitation Protocol (2024)",
    ],
    knee="assets/knee-en-white.png", slr="assets/slr-clean.png",
)


def build(cfg):
    from PIL import Image
    font, rtl = cfg["font"], cfg["rtl"]
    al = PP_ALIGN.RIGHT if rtl else PP_ALIGN.LEFT
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(W), Inches(H)
    blank = prs.slide_layouts[6]

    def rtl_mark(p):
        pPr = p._pPr if p._pPr is not None else p._p.get_or_add_pPr()
        pPr.set("rtl", "1" if rtl else "0")

    def textbox(slide, x, y, w, h, anchor=MSO_ANCHOR.TOP):
        tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = anchor
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        return tf

    def para(tf, text, size, color, bold=False, first=False, line=None, align=None):
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        p.alignment = align or al
        rtl_mark(p)
        r = p.add_run()
        r.text = text
        r.font.name = font
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = color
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

    def img_box(path, h):
        iw, ih = Image.open(path).size
        return h * iw / ih

    # ---------- cover: title block on the optical centre
    s = prs.slides.add_slide(blank)
    rect(s, 0, 0, W, H, WHITE)
    if rtl:
        rect(s, W - 0.42, 0, 0.42, H, TEAL)
        rect(s, W - 0.485, 0, 0.065, H, ACCENT)
    else:
        rect(s, 0, 0, 0.42, H, TEAL)
        rect(s, 0.42, 0, 0.065, H, ACCENT)
    tx = 1.5 if not rtl else 1.5
    tw = W - 3.0
    tf = textbox(s, tx, 1.62, tw, 0.4)
    para(tf, cfg["cover_label"], LABEL_PT, TEAL, bold=True, first=True)
    tf = textbox(s, tx, 2.12, tw, 2.4)
    para(tf, cfg["cover_title"], 52, INK, bold=True, first=True, line=1.1)
    tf = textbox(s, tx, 4.12, tw, 0.6)
    para(tf, cfg["cover_sub"], 28, INK2, first=True)
    rect(s, (tx if not rtl else W - tx - 4.2), 5.02, 4.2, 0.08, TEAL)
    tf = textbox(s, tx, 5.35, tw, 0.5)
    para(tf, cfg["cover_meta"], 18, INK2, first=True)

    # ---------- anatomy: image fills the full height of its side
    s = prs.slides.add_slide(blank)
    rect(s, 0, 0, W, H, WHITE)
    iw = img_box(cfg["knee"], H)
    ix = (W - iw) if not rtl else 0
    s.shapes.add_picture(cfg["knee"], Inches(ix), Inches(0), height=Inches(H))
    col_x = 0.75 if rtl else iw + 0.45
    col_w = W - iw - 1.2
    tf = textbox(s, col_x, 0.72, col_w, 0.4)
    para(tf, cfg["a_label"], LABEL_PT, TEAL, bold=True, first=True)
    tf = textbox(s, col_x, 1.12, col_w, 1.7)
    para(tf, cfg["a_title"], TITLE_PT, INK, bold=True, first=True, line=1.08)
    rect(s, (col_x if not rtl else col_x + col_w - 2.4), 2.62, 2.4, 0.06, TEAL)
    y0, y1 = 3.05, 6.55
    step = (y1 - y0) / len(cfg["a_points"])
    for i, t in enumerate(cfg["a_points"]):
        y = y0 + i * step
        rect(s, (col_x if not rtl else col_x + col_w - 0.1), y + 0.12, 0.1, 0.32, TEAL)
        tf = textbox(s, (col_x + 0.3 if not rtl else col_x), y, col_w - 0.3, step - 0.1)
        para(tf, t, BODY_PT, INK, first=True, line=1.2)
    tf = textbox(s, col_x, 6.82, col_w, 0.55)
    for i, t in enumerate(cfg["a_src"]):
        para(tf, t, SRC_PT, INK2, first=(i == 0), line=1.0)

    # ---------- exercise: image across the top of its side, claim fills below
    s = prs.slides.add_slide(blank)
    rect(s, 0, 0, W, H, WHITE)
    side = 7.1
    eh = side * Image.open(cfg["slr"]).size[1] / Image.open(cfg["slr"]).size[0]
    ex = (W - side) if not rtl else 0
    s.shapes.add_picture(cfg["slr"], Inches(ex), Inches(0), width=Inches(side))
    clx = (0.55 if not rtl else ex + 0.55)
    tf = textbox(s, clx, 1.55, side - 1.0, 0.4)
    para(tf, cfg["e_claim_label"], LABEL_PT, TEAL, bold=True, first=True)
    tf = textbox(s, clx, 1.98, side - 1.0, 1.0)
    para(tf, cfg["e_claim"], HERO_PT + 8, ACCENT, bold=True, first=True)
    tf = textbox(s, clx, 3.05, side - 1.0, 1.0)
    para(tf, cfg["e_claim_sub"], 20, INK2, first=True, line=1.2)
    col_x = side + 0.35 if not rtl else 0.75
    col_w = W - side - 0.9
    tf = textbox(s, col_x, 0.72, col_w, 0.4)
    para(tf, cfg["e_label"], LABEL_PT, TEAL, bold=True, first=True)
    tf = textbox(s, col_x, 1.12, col_w, 1.6)
    para(tf, cfg["e_title"], TITLE_PT, INK, bold=True, first=True, line=1.08)
    rect(s, (col_x if not rtl else col_x + col_w - 2.4), 2.55, 2.4, 0.06, TEAL)
    y0, y1 = 2.95, 6.35
    step = (y1 - y0) / len(cfg["e_points"])
    for i, t in enumerate(cfg["e_points"]):
        y = y0 + i * step
        rect(s, (col_x if not rtl else col_x + col_w - 0.1), y + 0.12, 0.1, 0.32, TEAL)
        tf = textbox(s, (col_x + 0.3 if not rtl else col_x), y, col_w - 0.3, step - 0.08)
        para(tf, t, BODY_PT, INK, first=True, line=1.2)
    tf = textbox(s, col_x, 6.6, col_w, 0.55)
    for i, t in enumerate(cfg["e_src"]):
        para(tf, t, SRC_PT, INK2, first=(i == 0), line=1.0)

    prs.save(cfg["out"])
    print("saved", cfg["out"])


build(AR)
build(EN)
