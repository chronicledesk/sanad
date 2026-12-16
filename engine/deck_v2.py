"""Deck v2: twelve slides in the type-floor / no-dead-space system.
English primary + Arabic, from one content model. Content is the accepted s1-s8 material;
s4 keeps its protocol scope column and the 6-9 month line.
"""
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml.ns import qn
from PIL import Image
import json
import os
import preflight, math, re

WHITE = RGBColor(0xFF, 0xFF, 0xFF)
from PIL import ImageFont
_FF = {}
REG = "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"
BLD = "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf"


LATIN_REG = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"
LATIN_BLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"


def use_latin_metrics():
    """Measure Latin text with a font whose widths match the rendered family.

    An English deck renders Arial; Liberation Sans is metric-compatible with it, so the
    line counts the renderer plans with are the ones PowerPoint draws. The Arabic fonts
    measure Latin several percent narrow and every fit would be wrong."""
    global REG, BLD
    REG, BLD = LATIN_REG, LATIN_BLD
    _FF.clear()


def _pilfont(pt, bold=False):
    k = (bold, pt)
    if k not in _FF:
        _FF[k] = ImageFont.truetype(BLD if bold else REG, int(round(pt * 96.0 / 72.0)))
    return _FF[k]


def wrap_lines(text, width_in, pt, bold=False):
    f = _pilfont(pt, bold)
    maxpx = width_in * 96.0
    lines, cur = 1, ""
    for wd in text.split():
        t = (cur + " " + wd).strip()
        if f.getlength(t) <= maxpx or not cur:
            cur = t
        else:
            lines += 1
            cur = wd
    return lines


INK = RGBColor(0x0D, 0x14, 0x18)
INK2 = RGBColor(0x3F, 0x4A, 0x4F)
TEAL = RGBColor(0x0B, 0x55, 0x63)
TEAL_D = RGBColor(0x08, 0x3B, 0x45)
BAND = RGBColor(0xF1, 0xF4, 0xF5)
ACCENT = RGBColor(0xC2, 0x41, 0x0C)
W, H = 13.333, 7.5
M = 0.7
LABEL, TITLE, BODY, HERO, SRC = 17, 40, 22, 56, 11
FONT = "Noto Sans Arabic"
# Paths are anchored to this file, never to the process working directory: the module is
# imported from a service whose CWD is not the repo, and a relative read killed the first live
# run (2026-12-16). The two development artefacts below are optional and loaded on demand.
BASE = os.path.dirname(os.path.abspath(__file__))


def _optional_json(rel, default):
    try:
        with open(os.path.join(BASE, rel), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


_MAN = None
_STATE = None


def manifest():
    global _MAN
    if _MAN is None:
        _MAN = _optional_json(os.path.join("sources", "manifest.json"), [])
    return _MAN


def dev_state():
    global _STATE
    if _STATE is None:
        _STATE = _optional_json(os.path.join("out", "state.json"), {})
    return _STATE


def cut(text, n):
    if len(text) <= n:
        return text
    return text[:n].rsplit(" ", 1)[0] + " ..."


LRM = "\u200e"


def rng(t):
    """Wrap digit-hyphen-digit ranges so bidi keeps them in reading order."""
    return re.sub(r"(\d)\s*[-\u2013]\s*(\d)", LRM + r"\1-\2" + LRM, t)


def url_short(u):
    u = re.sub(r"^https?://", "", u).rstrip("/")
    u = re.sub(r"^www\.", "", u)
    u = u.split("?")[0].replace("%20", "-")
    parts = u.split("/")
    if len(u) > 58 and len(parts) > 3:
        u = parts[0] + "/.../" + parts[-1]
    if len(u) > 58:
        head, seg = u.rsplit("/", 1)
        room = 55 - len(head) - 4
        if room >= 8 and "-" in seg[:room]:
            seg = seg[:room].rsplit("-", 1)[0]
        else:
            seg = seg[:max(8, room)]
        u = head + "/" + seg + "..."
    return u


def ref_line(n, src, pt=15, width=W - 2 * M):
    """One-line reference: the whole line is measured, so it can never wrap."""
    u = url_short(src["url"])
    head, tail = "[%d] " % n, " \u00b7 " + u
    f = _pilfont(pt)
    full = width * 96.0
    t = src["title"]
    if f.getlength(head + t + tail) <= full:
        return head + t + tail
    while t:
        cand = t + " ..."
        if f.getlength(head + cand + tail) <= full:
            return head + cand + tail
        t = t.rsplit(" ", 1)[0] if " " in t else ""
    return head + "..." + tail


def content(lang):
    ar = lang == "ar"
    c = dict(lang=lang, font=FONT, rtl=ar, out="out/deck-%s-v2.pptx" % lang)
    if ar:
        c.update(
            cover_label="تأهيل الرباط الصليبي الأمامي",
            cover_title="إعادة التأهيل بعد جراحة الرباط الصليبي الأمامي",
            cover_sub="مراحل التعافي والعودة الآمنة إلى الرياضة",
            cover_meta="مراجعة علمية لطلبة العلاج الطبيعي · 2026",
            agenda_label="محتويات العرض", agenda_title="خطة العرض",
            labels=["التشريح", "الإصابة", "الجراحة", "المراحل", "التمارين", "العودة", "التأخير", "الخلاصة"],
            agenda=[x["title_ar"] for x in (dev_state().get("plan") or {}).get("sections", [])],
            s1_title="الرباط الصليبي الأمامي وحزمتاه",
            s1_points=["داخل المفصل، من لقمة الفخذ إلى القصبة",
                       "الحزمة الأمامية الإنسية تقاوم انزلاق القصبة للأمام",
                       "الحزمة الخلفية الوحشية تضبط الدوران والثبات الجانبي",
                       "كل حزمة مشدودة عند زاوية مختلفة من ثني الركبة"],
            s1_src=["المصدر: Knee diagram، Mysid، Wikimedia Commons، ملكية عامة",
                    "StatPearls: Anatomy, Knee Anterior Cruciate Ligament",
                    "Physiopedia: Anterior Cruciate Ligament (ACL)"],
            s2_title="معظم الإصابات دون احتكاك",
            s2_points=["تغيير الاتجاه والهبوط والتباطؤ: أكثر الآليات شيوعًا",
                       "التوقف المفاجئ أثناء الجري قد يمزق الرباط أيضًا",
                       "ضربة مباشرة إلى الجانب الخارجي للركبة قد تصيبه",
                       "أعلى الفئات عرضة: التزلج وكرة القدم وكرة السلة"],
            s2_src=["StatPearls: Anterior Cruciate Ligament Injury",
                    "Physiopedia: Anterior Cruciate Ligament (ACL)"],
            s3_title="ما بعد الجراحة وما يستهدفه التأهيل",
            s3_cols=[("ما يتغير", "تثبيط عصبي يضعف تنشيط الرباعية وقد يترك عجزًا في البسط."),
                     ("ما يُستهدف", "استعادة الحركة وتقليل التورم إلى 0.5 سم من الطرف المقابل بنهاية المرحلة الأولى."),
                     ("ما يحكم التحميل", "قوة فشل الطُعم 2600 نيوتن مقابل 1725 للرباط السليم، ويتأثر انتقال الظنبوب بنوع الطُعم.")],
            s3_src=["Tri-Service ACL Protocol (2020)", "StatPearls: ACL Rehabilitation"],
            s4_title="المراحل والقيود ومعايير الانتقال",
            s4_head=["المرحلة", "القيود", "معيار الانتقال", "البروتوكول"],
            s4_rows=[["الأولى: 0-2 أسبوع", "دعامة حتى رفع الساق دون تأخر", "بسط كامل، ثني 110 درجات، 20 رفعة ساق", "الثلاثي"],
                     ["الثانية: 2-6 أسابيع", "لا غمر قبل 4 أسابيع، ممنوع الجري", "مدى كامل وقوة أكثر من 80%", "الثلاثي"],
                     ["الثالثة: 6-12 أسبوع", "ممنوع الجري", "قفزة ثنائية في المكان دون ألم", "الثلاثي"],
                     ["الرابعة: 3-6 أشهر", "ممنوع الرياضة والمدارس الشاقة", "تماثل القفز والتوازن أكثر من 90%، إيزوكينتيكي 85%", "الثلاثي"],
                     ["الخامسة: 9 أشهر+", "ممنوع الرياضة حتى تصريح الفريق", "تماثل القفز والإيزوكينيتيكي 90%", "الثلاثي"]],
            s4_caption="المراحل متتالية؛ أهداف المرحلة الرابعة تمتد إلى 6-9 أشهر، والشهر التاسع حد أدنى للعودة لا نهاية للتأهيل.",
            s4_src=["Tri-Service ACL Protocol (2020), phases 1-5", "OHSU ACL Rehabilitation Protocol (2024)"],
            s5_title="ما تُبدأ به المرحلة الأولى",
            s5_points=["ابدأ بضبط الرباعية ورفع الساق وتحريك الركبة",
                       "تدرّج إلى القوة والتوازن والتحكم العصبي العضلي",
                       "اختر التمرين وفق المرحلة واستجابة المريض"],
            s5_claim_label="مدى الحركة المسموح",
            s5_claim="من صفر إلى 80 درجة",
            s5_claim_sub="ضغط الساق والقرفصاء الجزئي، والرباعية المفتوحة من 30 إلى 90 درجة",
            s5_src=["المصدر: BruceBlaus، Exercise Straight Leg Raises، Wikimedia Commons، CC BY-SA 4.0",
                    "Tri-Service ACL Protocol (2020), phase 1", "OHSU ACL Rehabilitation Protocol (2024)"],
            s6_title="معايير العودة إلى الرياضة",
            s6_points=["القرار وظيفي ويجمع نتائج اختبارات متعددة",
                       "تُقارن القوة وثبات الركبة والوظيفة بين الطرفين",
                       "الجاهزية تشمل القفز والتوازن والاستعداد النفسي",
                       "العودة تدريجية وفق متطلبات الرياضة ورأي الفريق"],
            s6_rows=[("قوة العضلة الرباعية", "90%"), ("تماثل اختبارات القفز", "90%"),
                     ("الوقت بعد الجراحة", "9 أشهر")],
            s6_src=["Tri-Service ACL Protocol (2020)", "Aspetar return-to-sport consensus (2020)"],
            s7_title="ماذا يكلف تأخر التأهيل",
            s7_cols=[("تأخر التأهيل", "يرتبط تيبس المفصل بالتحريك المتأخر، وتوصي الإرشادات بتأخير الجدول في حالات محددة."),
                     ("ما ينتجه", "ضعف الرباعية يستمر سنوات: نقص البسط واضطراب المشي."),
                     ("ما يكلفه", "الضعف يغير ميكانيكا الركبة؛ ويرتبط بالفصال العظمي وعدم الرضا.")],
            s7_src=["StatPearls: ACL Rehabilitation", "PMC: arthrofibrosis and delayed rehabilitation"],
            s8_title="أربعة مبادئ",
            s8_items=[("التدرج بالمعايير لا بالوقت", "الانتقال يعتمد على محطات ومعايير، لا على الجدول الزمني"),
                      ("السيطرة المبكرة على التورم والحركة", "أهداف المرحلة الأولى وتمارين التنشيط"),
                      ("قرار العودة بالاختبارات والتماثل", "تماثل القوة واختبارات القفز، لا اختبار واحد"),
                      ("العودة بقرار الفريق المعالج", "الجاهزية تُقاس بالأدلة ولا تُفترض بالمدة")],
            s8_src=["خلاصة الأقسام \u200e3-6\u200e من البروتوكولات المذكورة"],
            refs_label="المراجع", refs_title="المصادر", refs_title2="المصادر (تابع)",
            s2_img_src=["Lam et al., non-contact injury mechanism",
                        "CC BY-SA 2.0 · Wikimedia Commons"],
            s3_img_src=["Lam et al., arthroscopic ACL reconstruction",
                        "CC BY-SA 2.0 · Wikimedia Commons"],
            s7_img_src=["Heilman J., osteoarthritis of the left knee",
                        "CC BY-SA 3.0 · Wikimedia Commons"],
            close_title="شكرًا لحسن استماعكم", close_sub="أسئلتكم مرحّب بها",
        )
    else:
        c.update(
            cover_label="ACL REHABILITATION",
            cover_title="Rehabilitation After ACL Reconstruction",
            cover_sub="Phases of recovery and a safe return to sport",
            cover_meta="Evidence review for physical therapy students · 2026",
            agenda_label="CONTENTS", agenda_title="What this deck covers",
            labels=["ANATOMY", "INJURY", "SURGERY", "PHASES", "EXERCISE", "RETURN", "DELAY", "SUMMARY"],
            agenda=["Anatomy and function of the ACL", "Injury and risk factors", "After surgery",
                    "Phases, constraints and exit criteria", "Core exercises", "Return to sport",
                    "The cost of delayed rehabilitation", "Summary"],
            s1_title="The ACL and its two bundles",
            s1_points=["Runs inside the joint, from the femur to the tibia",
                       "Anteromedial bundle resists anterior translation",
                       "Posterolateral bundle controls rotation and side stability",
                       "Each bundle is taut at a different knee angle"],
            s1_src=["Source: Knee diagram, Mysid, Wikimedia Commons, public domain",
                    "StatPearls: Anatomy, Knee Anterior Cruciate Ligament",
                    "Physiopedia: Anterior Cruciate Ligament (ACL)"],
            s2_title="Most injuries happen without contact",
            s2_points=["Cutting, landing and deceleration are the commonest mechanisms",
                       "Sudden stopping or slowing while running can also rupture the ACL",
                       "A direct blow to the outside of the knee can injure it",
                       "Highest-risk sports: skiing, football and basketball"],
            s2_src=["StatPearls: Anterior Cruciate Ligament Injury",
                    "Physiopedia: Anterior Cruciate Ligament (ACL)"],
            s3_title="What surgery changes, and what rehab targets",
            s3_cols=[("What changes", "Arthrogenic inhibition weakens quadriceps activation and can leave an extension deficit."),
                     ("What we target", "Restore motion and bring swelling within 0.5 cm of the other side by the end of phase 1."),
                     ("What governs load", "Graft failure load 2600 N against 1725 N native; tibial translation depends on graft type.")],
            s3_src=["Tri-Service ACL Protocol (2020)", "StatPearls: ACL Rehabilitation"],
            s4_title="Phases, constraints and exit criteria",
            s4_head=["Phase", "Constraints", "Exit criteria", "Protocol"],
            s4_rows=[["1: 0-2 weeks", "Brace until straight-leg raise without lag", "Full extension, 110° flexion, 20 SLRs", "Tri-Service"],
                     ["2: 2-6 weeks", "No submersion before 4 weeks; no running", "Full range, strength above 80%", "Tri-Service"],
                     ["3: 6-12 weeks", "No running", "Double-leg hop in place, pain-free", "Tri-Service"],
                     ["4: 3-6 months, goals to 6-9", "No sport or demanding plyometrics", "Hop and balance symmetry above 90%, isokinetic 85%", "Tri-Service"],
                     ["5: 9 months minimum", "No sport until team clearance", "Hop and isokinetic symmetry 90%", "Tri-Service"]],
            s4_caption="Phases are sequential. Phase 4 goals extend to 6-9 months; nine months is the minimum for return to sport, not the end of rehabilitation.",
            s4_src=["Tri-Service ACL Protocol (2020), phases 1-5", "OHSU ACL Rehabilitation Protocol (2024)"],
            s5_title="What phase 1 starts with",
            s5_points=["Start with quadriceps setting, straight-leg raises and knee ROM",
                       "Progress to strength, balance and neuromuscular control",
                       "Choose the exercise by phase and by patient response"],
            s5_claim_label="Range of motion allowed",
            s5_claim="0° to 80°",
            s5_claim_sub="Leg press and mini-squat; open-chain quadriceps 30° to 90°",
            s5_src=["Source: BruceBlaus, Exercise Straight Leg Raises, Wikimedia Commons, CC BY-SA 4.0",
                    "Tri-Service ACL Protocol (2020), phase 1", "OHSU ACL Rehabilitation Protocol (2024)"],
            s6_title="Criteria for return to sport",
            s6_points=["The decision is functional and combines several tests",
                       "Strength, knee stability and function are compared side to side",
                       "Readiness includes hop tests, balance and psychological readiness",
                       "Return is graded to the demands of the sport and the treating team"],
            s6_rows=[("Quadriceps strength", "90%"), ("Hop-test symmetry", "90%"), ("Time since surgery", "9 months")],
            s6_src=["Tri-Service ACL Protocol (2020)", "Aspetar return-to-sport consensus (2020)"],
            s7_title="What delayed rehabilitation costs",
            s7_cols=[("Delay", "Arthrofibrosis is linked to delayed mobilisation; guidelines delay the schedule in selected cases."),
                     ("What it produces", "Quadriceps weakness persists for years: extension deficit, gait disturbance."),
                     ("What it costs", "Weakness alters knee mechanics; linked to osteoarthritis and dissatisfaction.")],
            s7_src=["StatPearls: ACL Rehabilitation", "PMC: arthrofibrosis and delayed rehabilitation"],
            s8_title="Four principles",
            s8_items=[("Progress by criteria, not by calendar", "Progression depends on milestones, not the timeline"),
                      ("Control swelling and motion early", "Phase 1 goals and quadriceps activation"),
                      ("Decide return on tests and symmetry", "Strength and hop symmetry, never one test"),
                      ("The treating team makes the call", "Readiness is measured, not assumed from time")],
            s8_src=["Summary of sections 3-6, from the protocols cited"],
            refs_label="REFERENCES", refs_title="Sources", refs_title2="Sources, continued",
            s2_img_src=["Lam et al., non-contact injury mechanism",
                        "CC BY-SA 2.0 \u00b7 Wikimedia Commons"],
            s3_img_src=["Lam et al., arthroscopic ACL reconstruction",
                        "CC BY-SA 2.0 \u00b7 Wikimedia Commons"],
            s7_img_src=["Heilman J., osteoarthritis of the left knee",
                        "CC BY-SA 3.0 \u00b7 Wikimedia Commons"],
            close_title="Thank you", close_sub="Questions welcome",
        )
    return c


class Deck:
    def __init__(self, cfg):
        self.c, self.rtl = cfg, cfg["rtl"]
        self.al = PP_ALIGN.RIGHT if self.rtl else PP_ALIGN.LEFT
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Inches(W), Inches(H)
        self.blank = self.prs.slide_layouts[6]

    def slide(self):
        s = self.prs.slides.add_slide(self.blank)
        bg = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(W), Inches(H))
        bg.fill.solid(); bg.fill.fore_color.rgb = WHITE
        bg.line.fill.background(); bg.shadow.inherit = False
        return s

    def rect(self, s, x, y, w, h, color):
        sh = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
        sh.fill.solid(); sh.fill.fore_color.rgb = color
        sh.line.fill.background(); sh.shadow.inherit = False
        return sh

    def tb(self, s, x, y, w, h, anchor=MSO_ANCHOR.TOP):
        box = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = box.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = anchor
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        return tf

    def p(self, tf, text, size, color, bold=False, first=False, line=1.15, align=None, ltr=False):
        para = tf.paragraphs[0] if first else tf.add_paragraph()
        para.alignment = align or (PP_ALIGN.LEFT if ltr else self.al)
        pPr = para._pPr if para._pPr is not None else para._p.get_or_add_pPr()
        pPr.set("rtl", "0" if (ltr or not self.rtl) else "1")
        r = para.add_run(); r.text = text
        r.font.name = self.c["font"]; r.font.size = Pt(size); r.font.bold = bold
        rPr = r._r.get_or_add_rPr()
        for tag in ("a:cs", "a:ea"):
            el = rPr.find(qn(tag))
            if el is None:
                el = rPr.makeelement(qn(tag), {})
                rPr.append(el)
            el.set("typeface", self.c["font"])
        r.font.color.rgb = color
        para.line_spacing = line
        para.space_after = Pt(0)
        return para

    def header(self, s, label, title, size=TITLE, width=None, chars=None, x0=None, y0=0.5,
               tight=False):
        width = width or (W - 2 * M)
        x0 = M if x0 is None else x0
        tf = self.tb(s, x0, y0, width, 0.36)
        self.p(tf, label, LABEL, TEAL, bold=True, first=True)
        per = chars or max(8, int(width * 72.0 / (size * 0.56)))
        lines = max(1, math.ceil(len(title) / float(per)))
        th = (0.58 if tight else 0.62) * lines
        tf = self.tb(s, x0, y0 + (0.38 if tight else 0.4), width, th + 0.1)
        self.p(tf, title, size, INK, bold=True, first=True, line=1.04)
        ry = y0 + (0.38 if tight else 0.4) + th + (0.16 if tight else 0.2)
        x = x0 if not self.rtl else x0 + width - 2.6
        self.rect(s, x, ry, 2.6, 0.06, TEAL)
        return ry + (0.30 if tight else 0.34)

    def sources(self, s, lines, y=6.85, x=None, w=None, ltr=False):
        x = M if x is None else x
        w = (W - 2 * M) if w is None else w
        tf = self.tb(s, x, y, w, 0.6)
        for i, t in enumerate(lines):
            self.p(tf, t, SRC, INK2, first=(i == 0), line=1.0, ltr=ltr)

    def stack(self, s, items, x, w, y0, y1, size=BODY):
        step = (y1 - y0) / len(items)
        for i, t in enumerate(items):
            y = y0 + i * step
            mx = x if not self.rtl else x + w - 0.1
            self.rect(s, mx, y + 0.06, 0.1, 0.34, TEAL)
            tx = x + (0.32 if not self.rtl else 0)
            tf = self.tb(s, tx, y, w - 0.32, step, anchor=MSO_ANCHOR.MIDDLE)
            self.p(tf, t, size, INK, first=True, line=1.16)

    def side_image(self, s, path, side, credit):
        iw = H * Image.open(path).size[0] / Image.open(path).size[1]
        x = 0 if side == "left" else W - iw
        s.shapes.add_picture(path, Inches(x), Inches(0), height=Inches(H))
        if credit:
            # three credit lines at 12pt need their own band: at 0.58 the first line wrapped
            # and printed over the second (seen on slide 4, 2026-12-11)
            self.rect(s, x, H - 0.92, iw, 0.92, WHITE)
            tf = self.tb(s, x + 0.18, H - 0.88, iw - 0.36, 0.84, anchor=MSO_ANCHOR.MIDDLE)
            for i, t in enumerate(credit):
                self.p(tf, t, SRC, INK2, first=(i == 0), line=1.0, ltr=True)
        return iw, x

    def blocks(self, s, items, x, w, y0, y1, size=BODY, line=1.18, accent_last=False,
               gap_min=0.2):
        """Label+body blocks stacked to fill y0..y1 without overlap."""
        lab_h = 0.40
        body_lh = size * line / 72.0
        hs = []
        for lab, body in items:
            n = wrap_lines(body, w - 0.34, size)
            hs.append((lab_h + n * body_lh, n))
        total = sum(h for h, _ in hs)
        n_gap = max(1, len(items) - 1)
        gap = min(0.34, (y1 - y0 - total) / n_gap)
        if gap < gap_min:
            print("WARN blocks overflow %.2f<%.2f" % (gap, gap_min))
            gap = gap_min
        y = y0
        for i, (lab, body) in enumerate(items):
            mx = x if not self.rtl else x + w - 0.1
            self.rect(s, mx, y + 0.06, 0.1, 0.34, ACCENT if (accent_last and i == len(items) - 1) else TEAL)
            tx = x + 0.3 if not self.rtl else x
            tf = self.tb(s, tx, y, w - 0.3, lab_h)
            self.p(tf, lab, size, TEAL, bold=True, first=True, line=1.05)
            tf = self.tb(s, tx, y + lab_h, w - 0.3, hs[i][0] - lab_h + 0.1)
            self.p(tf, body, size, INK, first=True, line=line)
            y += hs[i][0] + gap
        return y

    def save(self):
        tmp = self.c["out"] + ".tmp"
        self.prs.save(tmp)
        issues = preflight.check(tmp)
        if issues:
            for i in issues:
                print("GATE %-16s s%-3d %s" % (i["code"], i["slide"], i["detail"]))
            os.remove(tmp)
            print("GATE REFUSED: %s not written (%d blocker(s))" % (self.c["out"], len(issues)))
            raise SystemExit(1)
        os.replace(tmp, self.c["out"])
        print("saved", self.c["out"], len(self.prs.slides._sldIdLst), "slides", "(gate passed)")


def build(cfg):
    d, c = Deck(cfg), cfg
    spine_left = not d.rtl

    # 1 cover
    s = d.slide()
    d.rect(s, 0 if spine_left else W - 0.42, 0, 0.42, H, TEAL)
    d.rect(s, 0.42 if spine_left else W - 0.49, 0, 0.07, H, ACCENT)
    d.rect(s, 0, H - 0.16, W, 0.16, TEAL)
    tx, tw = 1.55, W - 3.1
    tf = d.tb(s, tx, 1.45, tw, 0.4)
    d.p(tf, c["cover_label"], LABEL, TEAL, bold=True, first=True)
    tf = d.tb(s, tx, 1.95, tw, 2.3)
    d.p(tf, c["cover_title"], HERO, INK, bold=True, first=True, line=1.06)
    tf = d.tb(s, tx, 4.3, tw, 0.6)
    d.p(tf, c["cover_sub"], 28, INK2, first=True)
    d.rect(s, (tx if spine_left else W - tx - 4.2), 5.2, 4.2, 0.08, TEAL)
    tf = d.tb(s, tx, 5.55, tw, 0.5)
    d.p(tf, c["cover_meta"], 18, INK2, first=True)

    # 2 agenda
    s = d.slide()
    top = d.header(s, c["agenda_label"], c["agenda_title"])
    colw = (W - 2 * M - 0.9) / 2
    step = (6.5 - top - 0.1) / 4
    for i, item in enumerate(c["agenda"]):
        col, row = divmod(i, 4)
        x = M + col * (colw + 0.9) if not d.rtl else W - M - colw - col * (colw + 0.9)
        y = top + 0.1 + row * step
        numx = x if not d.rtl else x + colw - 0.95
        tf = d.tb(s, numx, y, 0.95, step, anchor=MSO_ANCHOR.MIDDLE)
        d.p(tf, "%02d" % (i + 1), 20, TEAL, bold=True, first=True,
            align=PP_ALIGN.LEFT if not d.rtl else PP_ALIGN.RIGHT)
        txtx = x + (0.95 if not d.rtl else 0)
        tf = d.tb(s, txtx, y, colw - 0.95, step, anchor=MSO_ANCHOR.MIDDLE)
        d.p(tf, item, BODY, INK, first=True, line=1.14)

    # 3 anatomy: image full height on the outer edge
    s = d.slide()
    path = "assets/knee-%s-white-pad.png" % ("ar" if d.rtl else "en")
    iw = H * Image.open(path).size[0] / Image.open(path).size[1]
    s.shapes.add_picture(path, Inches(0 if d.rtl else W - iw), Inches(0), height=Inches(H))
    colx = (iw + 0.45) if d.rtl else 0.55
    colw = W - iw - 1.0
    top = d.header(s, c["labels"][0], c["s1_title"], size=38, width=colw, chars=22, x0=colx)
    d.stack(s, c["s1_points"], colx, colw, top, 6.35, size=21)
    d.sources(s, c["s1_src"], y=6.62, x=colx, w=colw)

    # 4 s2 injury: non-contact mechanism image band, points below
    s = d.slide()
    band = 7.33
    bh = band * Image.open(os.path.join(BASE, "assets", "injury-mechanism.jpg")).size[1] / Image.open(os.path.join(BASE, "assets", "injury-mechanism.jpg")).size[0]
    s.shapes.add_picture("assets/injury-mechanism.jpg", Inches(0), Inches(0), width=Inches(band))
    d.sources(s, c["s2_img_src"], y=bh + 0.1, x=M, w=band - M, ltr=True)
    colx = band + 0.35
    colw = W - colx - M
    d.header(s, c["labels"][1], c["s2_title"], size=36, width=colw, chars=17, x0=colx,
             y0=1.35 if d.rtl else 0.5)
    cw = (W - 2 * M - 0.7) / 2
    for i, t in enumerate(c["s2_points"]):
        cx = M + (i % 2) * (cw + 0.7) if not d.rtl else W - M - cw - (i % 2) * (cw + 0.7)
        cy = bh + 0.55 + (i // 2) * 1.02
        mx = cx if not d.rtl else cx + cw - 0.1
        d.rect(s, mx, cy + 0.06, 0.1, 0.34, TEAL)
        tf = d.tb(s, cx + 0.3, cy, cw - 0.3, 0.95)
        d.p(tf, t, BODY, INK, first=True, line=1.16)
    d.sources(s, c["s2_src"], y=6.9)

    # 5 s3 / 9 s7 three columns
    def three_col(s, label, title, cols, srcs, accent_last=False):
        top = d.header(s, label, title)
        gap = 0.5
        cw = (W - 2 * M - 2 * gap) / 3
        for i, (lab, body) in enumerate(cols):
            x = M + i * (cw + gap) if not d.rtl else W - M - cw - i * (cw + gap)
            d.rect(s, x, top + 0.05, cw, 0.07, ACCENT if (accent_last and i == 2) else TEAL)
            tf = d.tb(s, x, top + 0.3, cw, 0.9)
            d.p(tf, lab, 24, TEAL, bold=True, first=True, line=1.08)
            tf = d.tb(s, x, top + 0.95, cw, 6.35 - (top + 0.95))
            d.p(tf, body, 27 if d.rtl else 24, INK, first=True, line=1.3)
        d.sources(s, srcs, y=6.8)

    s = d.slide()
    iw, ix = d.side_image(s, "assets/surgery-arthroscopy.jpg",
                          "left" if not d.rtl else "right", c["s3_img_src"])
    colx = (iw + 0.45) if not d.rtl else M
    colw = W - iw - 0.45 - M
    top = d.header(s, c["labels"][2], c["s3_title"], size=36, width=colw, x0=colx, tight=True)
    d.blocks(s, c["s3_cols"], colx, colw, top + 0.04, 6.58, accent_last=True,
             size=25 if d.rtl else BODY)
    d.sources(s, c["s3_src"], y=6.86, x=colx, w=colw)

    # 6 s4 clinical table
    s = d.slide()
    top = d.header(s, c["labels"][3], c["s4_title"])
    tw = W - 2 * M
    base = [2.45, 3.35, 3.75, 2.15]
    widths = [b / sum(base) * tw for b in base]
    head_h, row_h = 0.58, 0.66
    y = top + 0.02
    d.rect(s, M, y, tw, head_h, TEAL)
    x = M if not d.rtl else M + tw
    for i, htxt in enumerate(c["s4_head"]):
        cw = widths[i]
        x = x if not d.rtl else x - cw
        tf = d.tb(s, x + 0.12, y, cw - 0.24, head_h, anchor=MSO_ANCHOR.MIDDLE)
        d.p(tf, htxt, 18, WHITE, bold=True, first=True)
        x = x + cw if not d.rtl else x
    y += head_h
    for r, row in enumerate(c["s4_rows"]):
        if r % 2 == 1:
            d.rect(s, M, y, tw, row_h, BAND)
        d.rect(s, M, y + row_h - 0.01, tw, 0.01, RGBColor(0xD5, 0xDB, 0xDD))
        x = M if not d.rtl else M + tw
        for i, cell in enumerate(row):
            cw = widths[i]
            x = x if not d.rtl else x - cw
            tf = d.tb(s, x + 0.12, y, cw - 0.24, row_h, anchor=MSO_ANCHOR.MIDDLE)
            d.p(tf, rng(cell), 17, TEAL_D if i == 0 else INK, bold=(i == 0), first=True, line=1.06)
            x = x + cw if not d.rtl else x
        y += row_h
    tf = d.tb(s, M, y + 0.16, tw, 0.72)
    d.p(tf, rng(c["s4_caption"]), 18, INK2, first=True, line=1.18)
    d.sources(s, c["s4_src"], y=7.06)

    # 7 s5 exercise: image band top-left, title beside it, claim left, points right
    s = d.slide()
    path = "assets/slr-clean-pad.png"
    band = 7.33
    bh = band * Image.open(path).size[1] / Image.open(path).size[0]
    s.shapes.add_picture(path, Inches(0), Inches(0), width=Inches(band))
    colx = band + 0.35
    colw = W - colx - 0.55
    top = d.header(s, c["labels"][4], c["s5_title"], size=36, width=colw, x0=colx)
    clx, cw2 = 0.55, band - 1.1
    tf = d.tb(s, clx, bh + 0.45, cw2, 0.4)
    d.p(tf, c["s5_claim_label"], LABEL, TEAL, bold=True, first=True)
    tf = d.tb(s, clx, bh + 0.85, cw2, 1.1)
    d.p(tf, c["s5_claim"], 44 if d.rtl else 60, ACCENT, bold=True, first=True)
    tf = d.tb(s, clx, bh + (2.0 if not d.rtl else 1.75), cw2, 1.4)
    d.p(tf, c["s5_claim_sub"], 22, INK2, first=True, line=1.2)
    d.stack(s, c["s5_points"], colx, colw, 3.05, 6.2, size=21)
    d.sources(s, c["s5_src"], y=6.65)

    # 8 s6 return to sport
    s = d.slide()
    top = d.header(s, c["labels"][5], c["s6_title"])
    leftw = 6.4
    d.stack(s, c["s6_points"], M, leftw, top, 6.45, size=22)
    rx = W - M - 4.9 if not d.rtl else M + leftw + 0.5
    rw = 4.9
    step = (6.45 - top) / 3
    for i, (lab, val) in enumerate(c["s6_rows"]):
        y = top + i * step
        d.rect(s, rx, y, rw, 0.06, TEAL)
        tf = d.tb(s, rx, y + 0.16, rw, 0.4)
        d.p(tf, lab, 20, INK2, first=True)
        tf = d.tb(s, rx, y + 0.62, rw, 0.9)
        d.p(tf, val, 40, ACCENT, bold=True, first=True)
    d.sources(s, c["s6_src"], y=6.8)

    # 9 s7 cost of delay: radiograph full height on the outer edge, three blocks beside it
    s = d.slide()
    iw, ix = d.side_image(s, "assets/oa-knee.jpg",
                          "right" if not d.rtl else "left", c["s7_img_src"])
    colx = M if not d.rtl else iw + 0.45
    colw = W - iw - 0.45 - M
    top = d.header(s, c["labels"][6], c["s7_title"], size=36, width=colw, x0=colx, tight=True)
    d.blocks(s, c["s7_cols"], colx, colw, top + 0.04, 6.62, accent_last=True,
             size=25 if d.rtl else BODY)
    d.sources(s, c["s7_src"], y=6.92, x=colx, w=colw)

    # 10 s8 summary 2x2
    s = d.slide()
    top = d.header(s, c["labels"][7], c["s8_title"])
    cw = (W - 2 * M - 0.5) / 2
    ch = (6.5 - top - 0.25) / 2
    for i, (lab, note) in enumerate(c["s8_items"]):
        col, row = i % 2, i // 2
        x = M + col * (cw + 0.5) if not d.rtl else W - M - cw - col * (cw + 0.5)
        y = top + row * (ch + 0.25)
        d.rect(s, x, y, cw, 0.07, TEAL)
        tf = d.tb(s, x, y + 0.24, cw, 1.05)
        d.p(tf, lab, 24, INK, bold=True, first=True, line=1.1)
        tf = d.tb(s, x, y + 1.35, cw, ch - 1.4)
        d.p(tf, note, 20, INK2, first=True, line=1.2)
    d.sources(s, c["s8_src"], y=6.85)

    # 11-12 references: two slides, 14pt, article path only
    per_slide = 12
    items = manifest()
    for si in range(0, len(items), per_slide):
        chunk = items[si:si + per_slide]
        s = d.slide()
        ttl = c["refs_title"] if si == 0 else c["refs_title2"]
        top = d.header(s, c["refs_label"], ttl, size=TITLE)
        y0, y1, pt = top + 0.14, 6.92, 15
        lh = pt * 1.2 / 72.0
        n_items = len(chunk)
        gap = (y1 - y0 - n_items * lh) / max(1, n_items - 1)
        gap = max(0.04, min(gap, 0.40))
        y = y0
        for i, src in enumerate(chunk):
            n = si + i + 1
            tf = d.tb(s, M, y, W - 2 * M, lh + 0.05)
            d.p(tf, ref_line(n, src, pt), pt, INK, first=True, line=1.2, ltr=True)
            y += lh + gap

    # 12 closing
    s = d.slide()
    d.rect(s, 0 if spine_left else W - 0.42, 0, 0.42, H, TEAL)
    d.rect(s, 0, H - 0.16, W, 0.16, TEAL)
    tf = d.tb(s, 1.55, 2.4, W - 3.1, 1.2)
    d.p(tf, c["close_title"], 60, INK, bold=True, first=True)
    tf = d.tb(s, 1.55, 3.7, W - 3.1, 0.6)
    d.p(tf, c["close_sub"], 26, INK2, first=True)
    d.rect(s, 1.55, 4.6, 4.2, 0.08, ACCENT)

    d.save()


if __name__ == "__main__":
    build(content("en"))
    build(content("ar"))
