"""Proof that preflight actually rejects: each fixture carries one known fault
and the gate must name it. A gate nobody tests is a warning with extra steps.

    python3 qa/gate_test.py
"""
import os
import subprocess
import sys

from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "qa", "fixtures")
FONT = "Noto Sans Arabic"


def box(slide, x, y, w, h, text, size, bold=False):
    tf = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    r = p.add_run()
    r.text = text
    r.font.name = FONT
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.color.rgb = RGBColor(0x0D, 0x14, 0x18)
    return tf


def fixture(name, build):
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    s = prs.slides.add_slide(prs.slide_layouts[6])
    build(s, prs)
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    prs.save(path)
    return path


def clean(s, prs, src=True):
    box(s, 0.7, 0.5, 11.9, 0.4, "PHASES", 17, True)
    box(s, 0.7, 0.9, 11.9, 1.3, "Phases, constraints and exit criteria", 40, True)
    box(s, 0.7, 2.6, 7.0, 1.2,
        "Brace until straight-leg raise without lag, then progress load by criteria.", 22)
    if src:
        box(s, 0.7, 6.9, 7.0, 0.4, "Tri-Service ACL Protocol (2020)", 11)


def body_too_small(s, prs):
    clean(s, prs)
    box(s, 0.7, 4.2, 7.0, 0.9, "This paragraph is body copy set below the type floor on purpose.", 14)


def collision(s, prs):
    clean(s, prs)
    box(s, 0.7, 2.6, 6.5, 1.25,
        "Arthrogenic inhibition weakens quadriceps activation and can leave an extension deficit.",
        22)
    box(s, 0.7, 3.15, 6.5, 0.6, "What we target", 22, True)


def text_overflow(s, prs):
    clean(s, prs)
    box(s, 0.7, 4.4, 7.0, 0.5,
        "This paragraph is set in a box half its own height, so it would spill onto whatever "
        "sits below it on the slide.", 22)


def missing_credit(s, prs):
    clean(s, prs)
    s.shapes.add_picture(os.path.join(HERE, "assets", "injury-mechanism.jpg"),
                         Inches(0), Inches(0), width=Inches(6.0))
    box(s, 7.6, 2.6, 5.0, 1.2, "Most injuries happen without contact.", 22)


def missing_source(s, prs):
    clean(s, prs, src=False)
    s.shapes.add_picture(os.path.join(HERE, "assets", "injury-mechanism.jpg"),
                         Inches(0), Inches(0), width=Inches(6.0))
    tf = box(s, 0.7, 4.3, 6.0, 0.8, "Lam et al., non-contact injury mechanism", 11)
    p2 = tf.add_paragraph()
    r = p2.add_run(); r.text = "CC BY-SA 2.0 \u00b7 Wikimedia Commons"
    r.font.name = FONT; r.font.size = Pt(11)
    r.font.color.rgb = RGBColor(0x0D, 0x14, 0x18)
    box(s, 7.6, 2.6, 5.0, 1.2, "Strength above 80% at week 12 in every case.", 22)


def bidi_range(s, prs):
    clean(s, prs)
    tf = box(s, 0.7, 4.2, 6.0, 0.6, "\u0627\u0644\u0645\u0631\u062d\u0644\u0629 0-2 \u0623\u0633\u0628\u0648\u0639", 22)
    tf.paragraphs[0]._pPr.set("rtl", "1")


CASES = [
    ("clean.pptx", clean, []),
    ("body_too_small.pptx", body_too_small, ["TYPE_FLOOR"]),
    ("collision.pptx", collision, ["TEXT_COLLISION"]),
    ("text_overflow.pptx", text_overflow, ["TEXT_OVERFLOW"]),
    ("missing_credit.pptx", missing_credit, ["IMAGE_CREDIT"]),
    ("missing_source.pptx", missing_source, ["SLIDE_SOURCE_LINE"]),
    ("bidi_range.pptx", bidi_range, ["BIDI_RANGE"]),
]


def main():
    fails = 0
    for name, build, expect in CASES:
        path = fixture(name, build)
        r = subprocess.run([sys.executable, os.path.join(HERE, "preflight.py"), path, "--json"],
                           capture_output=True, text=True)
        try:
            codes = sorted({i["code"] for i in __import__("json").loads(r.stdout)["issues"]})
        except Exception:
            print("FAIL %-22s gate did not return json: %s" % (name, r.stderr[-200:]))
            fails += 1
            continue
        ok = codes == sorted(expect)
        print("%s %-22s expect %-18s got %s" % ("ok  " if ok else "FAIL", name,
                                                ",".join(expect) or "-", ",".join(codes) or "-"))
        if not ok:
            fails += 1
    print("%d/%d fixtures behaved" % (len(CASES) - fails, len(CASES)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
