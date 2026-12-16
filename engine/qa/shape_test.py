"""Every visual shape the designer can emit has a real layout behind it.

A spec type with no renderer used to degrade silently to a bullet stack. This
builds one deck containing one section per shape and checks that the shape
actually reached the slide (a table for table/timeline/chart, big numbers for
stats, the statements themselves for list) and that the gate passes.

    python3 qa/shape_test.py
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.chdir(HERE)

import preflight                       # noqa: E402
import render_engine                   # noqa: E402
from pptx import Presentation          # noqa: E402

SECTIONS = [
    {"id": "s1", "title_ar": "المراحل", "goal": "g", "must_cover": ["m"]},
    {"id": "s2", "title_ar": "المعايير", "goal": "g", "must_cover": ["m"]},
    {"id": "s3", "title_ar": "الأرقام", "goal": "g", "must_cover": ["m"]},
    {"id": "s4", "title_ar": "المقارنة", "goal": "g", "must_cover": ["m"]},
    {"id": "s5", "title_ar": "الخلاصة", "goal": "g", "must_cover": ["m"]},
]
PLAN = {"title_ar": "اختبار الأشكال", "subtitle_ar": "شريحة لكل شكل", "sections": SECTIONS}
BRIEF = {"id": "shapetest", "course": "العلاج الطبيعي", "student": "كريم", "group": "42",
         "date_line": "ديسمبر 2026", "language": "ar"}
SOURCES = {"src1": {"id": "src1", "title": "Protocol paper", "url": "https://example.org/a"},
           "src2": {"id": "src2", "title": "Guideline", "url": "https://example.org/b"}}
CLAIMS = {s["id"]: [{"claim_ar": "مدى الحركة 0 إلى 90 درجة في الأسبوع الثاني",
                     "source_id": "src1", "quote": "0-90 degrees"},
                    {"claim_ar": "قوة العضلة الرباعية أكثر من 60 بالمئة",
                     "source_id": "src2", "quote": "60%"}] for s in SECTIONS}

def _vis(**kw):
    return kw


SPECS = {}
SPECS["s1"] = {"bullets": ["ثلاث مراحل حتى الأسبوع الثاني عشر"],
               "visual": _vis(type="timeline", title="المراحل", items=[
                   _vis(label="الأولى", window="0-2 أسبوع", goal="الحركة", criteria="بسط كامل"),
                   _vis(label="الثانية", window="2-6 أسابيع", goal="القوة", criteria="قوة 60 بالمئة"),
                   _vis(label="الثالثة", window="6-12 أسبوع", goal="الوظيفة", criteria="مشية دون عكاز")])}
SPECS["s2"] = {"bullets": ["المعيار الأول قوة العضلة"],
               "visual": _vis(type="table", title="المعايير",
                              headers=["المعيار", "الحد"],
                              rows=[["مدى الحركة", "0-90 درجة"],
                                    ["قوة الرباعية", "60 بالمئة"],
                                    ["الألم", "3 من 10"]])}
SPECS["s3"] = {"bullets": ["أرقام المتابعة"],
               "visual": _vis(type="stats", title="الأرقام", items=[
                   _vis(value="90°", label="مدى الحركة في الأسبوع الثاني"),
                   _vis(value="60%", label="قوة العضلة الرباعية")])}
SPECS["s4"] = {"bullets": ["مقارنة بين بروتوكولين"],
               "visual": _vis(type="chart", title="المقارنة", unit="%",
                              labels=["بروتوكول أ", "بروتوكول ب", "بروتوكول ج"],
                              values=[60, 72, 81])}
SPECS["s5"] = {"bullets": ["التدرج بالمعايير", "المتابعة المستمرة", "التثقيف قبل الجراحة"],
               "visual": _vis(type="list", title="الخلاصة", items=[
                   _vis(label="التدرج بالمعايير لا بالوقت"),
                   _vis(label="المتابعة المستمرة تعدل الخطة"),
                   _vis(label="التثقيف يسرع الجاهزية")])}


def main():
    path = "/tmp/shapes.pptx"
    info = render_engine.build(PLAN, SPECS, BRIEF, SOURCES, CLAIMS, path)
    if info.get("refused"):
        print("FAIL deck refused: %s" % info.get("codes"))
        return 1
    issues = preflight.check(path)
    prs = Presentation(path)
    tables, texts = 0, []
    for i, slide in enumerate(prs.slides, 1):
        for sh in slide.shapes:
            if sh.has_table:
                tables += 1
            if sh.has_text_frame and sh.text_frame.text.strip():
                texts.append((i, sh.text_frame.text))
    blob = "\n".join(t for _, t in texts)
    # the tables are drawn as shapes and text, not as a pptx table object, so
    # the check looks for the column headers the three table layouts emit
    heads = [h for h in ("النافذة الزمنية", "الحد", "المقياس") if h in blob]
    checks = [
        ("gate passes", not issues, "%d issue(s)" % len(issues)),
        ("table layouts (table, timeline, chart)", len(heads) == 3, "headers found: %s" % ", ".join(heads)),
        ("stats numbers on the slide", "90°" in blob and "60%" in blob, "big numbers found" if "90°" in blob else "missing"),
        ("list statements on the slide", "التدرج بالمعايير لا بالوقت" in blob, "statements found" if "التدرج بالمعايير لا بالوقت" in blob else "missing"),
    ]
    fails = 0
    for name, ok, detail in checks:
        print("%s %-40s %s" % ("ok  " if ok else "FAIL", name, detail))
        fails += 0 if ok else 1
    print("%d/%d shape cases behaved" % (len(checks) - fails, len(checks)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
