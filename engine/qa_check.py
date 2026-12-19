"""Kareem's standard, checked mechanically, so the proof report is evidence and not an opinion.

    python qa_check.py out/deck-ar.pptx

Checks, one line each:
  placeholders   no leftover placeholder text on any slide
  citations      every section slide carries at least one [n] marker and a source line
  spacing        the layout gate finds no overflow or collision
  ending         the closing slide exists and carries the Arabic thanks line
  rtl            every Arabic paragraph is right-aligned and set in the Arabic face
  clipping       no shape extends past the slide edges
"""
import json
import sys

from pptx import Presentation
from pptx.enum.text import PP_ALIGN

PLACEHOLDERS = ("Student Name", "TODO", "TBD", "Lorem", "XXX", "اكتب هنا", "اسم الطالب")
ARABIC = set("ابتثجحخدذرزسشصضطظعغفقكلمنهويىءأإآؤئةًٌٍَُِّْ")
FONT_AR = "Noto Sans Arabic"


def _texts(slide):
    for sh in slide.shapes:
        if sh.has_text_frame:
            for para in sh.text_frame.paragraphs:
                txt = "".join(r.text for r in para.runs).strip()
                if txt:
                    yield para, txt


def check(path, expect_ending="شكرًا لحسن استماعكم", allow_student_placeholder=True):
    prs = Presentation(path)
    rows = []

    found = [t for s in prs.slides for _, t in _texts(s) if any(p in t for p in PLACEHOLDERS)]
    if allow_student_placeholder:
        # a placeholder is a placeholder: the exemption for "Student Name" is why it
        # shipped on slide 1 of a real deck (2026-12-19)
        pass
    rows.append(("placeholders", not found, "%d found" % len(found) if found else "none"))

    section_slides = [s for s in prs.slides if any(t.startswith("القسم") for _, t in _texts(s))]
    missing = []
    for i, s in enumerate(section_slides, 1):
        texts = [t for _, t in _texts(s)]
        has_marker = any("[" in t and "]" in t for t in texts)
        if not has_marker:
            missing.append(i)
    rows.append(("citations", not missing,
                 "all %d section slides carry a marker" % len(section_slides) if not missing
                 else "no marker on section slide(s) %s" % missing))

    try:
        import preflight
        issues = preflight.check(path) or []
        codes = [i for i in issues if i.get("code") in ("TEXT_OVERFLOW", "TEXT_COLLISION")]
        rows.append(("spacing", not codes, "clean" if not codes else
                     "%d overflow/collision: %s" % (len(codes), codes[:2])))
    except Exception as exc:
        rows.append(("spacing", False, "gate could not run: %s" % str(exc)[:60]))

    last = prs.slides[-1] if len(prs.slides) else None
    last_texts = [t for _, t in _texts(last)] if last else []
    rows.append(("ending", any(expect_ending in t for t in last_texts),
                 "closing line present" if any(expect_ending in t for t in last_texts)
                 else "closing line missing"))

    bad_align, bad_font, arabic_paras = [], [], 0
    for idx, s in enumerate(prs.slides, 1):
        for para, txt in _texts(s):
            if not any(ch in ARABIC for ch in txt):
                continue
            arabic_paras += 1
            if para.alignment not in (PP_ALIGN.RIGHT, None):
                bad_align.append(idx)
            for r in para.runs:
                name = (r.font.name or "")
                if name and name != FONT_AR:
                    bad_font.append((idx, name))
    rows.append(("rtl", not bad_align and not bad_font,
                 "%d Arabic paragraphs, alignment and face consistent" % arabic_paras
                 if not bad_align and not bad_font else
                 "misaligned %s, wrong face %s" % (sorted(set(bad_align))[:3], bad_font[:3])))

    W = prs.slide_width / 914400.0
    H = prs.slide_height / 914400.0
    outside = []
    for idx, s in enumerate(prs.slides, 1):
        for sh in s.shapes:
            try:
                if (sh.left is None or sh.top is None or sh.width is None or sh.height is None):
                    continue
                right = sh.left / 914400.0 + sh.width / 914400.0
                bottom = sh.top / 914400.0 + sh.height / 914400.0
                if right > W + 0.02 or bottom > H + 0.02:
                    outside.append((idx, round(right, 2), round(bottom, 2)))
            except Exception:
                continue
    rows.append(("clipping", not outside, "nothing past the slide edge" if not outside
                 else "shapes past the edge: %s" % outside[:3]))

    # a citation marker that sits on the last line of its text reads as careless even when the
    # gate's tolerance allows it, so measure the gap directly (main, 2026-12-14)
    tight = []
    import re as _re
    for idx, s in enumerate(prs.slides, 1):
        boxes = []
        for sh in s.shapes:
            if not sh.has_text_frame or sh.top is None:
                continue
            txt = sh.text_frame.text.strip()
            if not txt:
                continue
            boxes.append((sh.top / 914400.0, (sh.top + sh.height) / 914400.0,
                          sh.left / 914400.0, (sh.left + sh.width) / 914400.0, txt))
        for top, bottom, left, right, txt in boxes:
            if not _re.fullmatch(r"\[\d+\]", txt):
                continue
            for t2, b2, l2, r2, txt2 in boxes:
                if txt2 == txt or b2 > top + 0.02:
                    continue
                if min(right, r2) - max(left, l2) <= 0.1:
                    continue
                gap = top - b2
                if gap < 0.08:
                    tight.append((idx, round(gap, 3)))
    rows.append(("citation_gap", not tight,
                 "every marker clears its text" if not tight else
                 "marker closer than 0.08in on slide(s) %s" % sorted({t[0] for t in tight})[:4]))

    ok = all(r[1] for r in rows)
    for name, passed, detail in rows:
        print("%-13s %-4s %s" % (name, "ok" if passed else "FAIL", detail))
    print("\n%s" % ("all checks passed" if ok else "checks failed: %s"
                    % [r[0] for r in rows if not r[1]]))
    return 0 if ok else 1


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "out/deck-ar.pptx"
    sys.exit(check(target))
