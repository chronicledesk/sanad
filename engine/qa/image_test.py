"""Proof that the engine's image path places a credited picture and refuses an
uncredited one.

An image with no licence record is never placed: the renderer falls back to
text rather than shipping a picture whose credit the engine cannot state. The
gate's IMAGE_CREDIT check is the backstop for anything that slips past that.

    python3 qa/image_test.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.chdir(HERE)

import preflight                                        # noqa: E402
import render_engine                                    # noqa: E402
from pptx import Presentation                           # noqa: E402

PLAN = {
    "title_ar": "اختبار مسار الصور",
    "subtitle_ar": "شريحة واحدة بصورة",
    "sections": [{"id": "s1", "title_ar": "آلية الإصابة", "goal": "g", "must_cover": ["m"]}],
}
BRIEF = {"id": "imgtest", "course": "العلاج الطبيعي", "student": "كريم", "group": "42",
         "date_line": "ديسمبر 2026", "language": "ar"}
SOURCES = {"src1": {"id": "src1", "title": "Mechanism paper", "url": "https://example.org/a"}}
CLAIMS = {"s1": [{"claim_ar": "تحدث الإصابة غالبًا دون احتكاك", "source_id": "src1", "quote": "q"}]}
SPEC = {"s1": {"bullets": ["تحدث الإصابة دون احتكاك", "الهبوط غير المتوقع يزيد الخطر",
                           "الالتفاف مع ثبات القدم ميكانيكي"],
               "visual": {"type": "image", "key": "injury-mechanism"},
               "notes": "ملاحظات"}}


def build(path):
    return render_engine.build(PLAN, SPEC, BRIEF, SOURCES, CLAIMS, path)


def pictures(path):
    prs = Presentation(path)
    out = []
    for slide in prs.slides:
        for sh in slide.shapes:
            if sh.shape_type is not None and "PICTURE" in str(sh.shape_type):
                out.append(slide)
    return out


def credit_text(path):
    prs = Presentation(path)
    txt = []
    for slide in prs.slides:
        for sh in slide.shapes:
            if sh.has_text_frame:
                txt.append(sh.text_frame.text)
    return "\n".join(txt)


def main():
    fails = 0
    good = "/tmp/img_licensed.pptx"
    render_engine.load_images()
    info = build(good)
    issues = preflight.check(good) if not info.get("refused") else info["issues"]
    pics = pictures(good) if not info.get("refused") else []
    has_credit = "CC BY-SA" in credit_text(good) if pics else False
    ok = (not issues) and len(pics) == 1 and has_credit
    print("%s licensed image   picture=%d credit=%s issues=%d"
          % ("ok  " if ok else "FAIL", len(pics), has_credit, len(issues)))
    fails += 0 if ok else 1

    # strip the licence: the renderer must refuse to place the picture
    saved = dict(render_engine.REG["injury-mechanism"])
    render_engine.REG["injury-mechanism"] = dict(saved, licence="", licence_url="")
    keep = render_engine.load_images
    render_engine.load_images = lambda *a, **k: render_engine.REG   # keep the stripped record
    bad = "/tmp/img_unlicensed.pptx"
    info = build(bad)
    issues = preflight.check(bad) if not info.get("refused") else info["issues"]
    pics = pictures(bad) if not info.get("refused") else []
    ok = (not issues) and len(pics) == 0
    print("%s no licence       picture=%d issues=%d (must be 0 pictures, 0 issues)"
          % ("ok  " if ok else "FAIL", len(pics), len(issues)))
    fails += 0 if ok else 1
    render_engine.REG["injury-mechanism"] = saved
    render_engine.load_images = keep

    print("%d/2 image-path cases behaved" % (2 - fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
