"""Preflight: the deterministic gate a deck must pass before it is allowed to exist.

Every check here exists because a real fault reached a render and had to be caught by eye.
A deck that fails a blocker is deleted, not shipped (RULES.md R14).

Usage:
    python3 preflight.py out/deck-en-v2.pptx [--json]
Exit: 0 pass, 1 blockers found.
"""
import json
import math
import re
import sys

from PIL import ImageFont
from pptx import Presentation
from pptx.util import Emu

REG = "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"
BLD = "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf"
LATIN_REG = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"
LATIN_BLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
_F = {}


def use_latin_metrics():
    """Measure a Latin deck with the font it renders in (Arial = Liberation Sans).

    The gate measured every deck with the Arabic font, which draws Latin several percent
    wide: an English deck was judged against widths it never uses (R53)."""
    global REG, BLD
    REG, BLD = LATIN_REG, LATIN_BLD
    _F.clear()
EMU = 914400.0

BODY_FLOOR = 20.0      # body, titles, numbers
SHORT_FLOOR = 16.0     # section labels, table cells, captions
REF_FLOOR = 14.0       # reference lines
SMALL_FLOOR = 10.0     # source / credit lines
LRM = "\u200e"
UNIT = re.compile(
    r"\d+(\.\d+)?\s*(%|\u00b0|N\b|cm\b|mm\b|kg\b|weeks?|months?|years?|days?|"
    r"أسابيع|أسبوع|أشهر|شهر|سنوات|سنة|درجة|درجات|سم|نيوتن|رفعة|رفعات)")
REF = re.compile(r"^\[\d+\]\s")
CREDIT = re.compile(r"CC BY|public domain|Public domain|ملكية عامة")
RANGE = re.compile(r"(?<![\u200e\u2066])(\d)\s*-\s*(\d)")


def _font(pt, bold):
    k = (round(pt, 1), bold)
    if k not in _F:
        _F[k] = ImageFont.truetype(BLD if bold else REG, max(4, int(round(pt * 96.0 / 72.0))))
    return _F[k]


def wrap_lines(text, width_in, pt, bold=False):
    f = _font(pt, bold)
    mx = max(20.0, width_in * 96.0)
    lines, cur = 1, ""
    for wd in text.split():
        t = (cur + " " + wd).strip()
        if f.getlength(t) <= mx or not cur:
            cur = t
        else:
            lines += 1
            cur = wd
    return lines


def inch(v):
    return float(v) / EMU


def paras(tf):
    for p in tf.paragraphs:
        txt = "".join(r.text for r in p.runs)
        if not txt.strip():
            continue
        sizes = [r.font.size.pt for r in p.runs if r.font.size is not None]
        size = max(sizes) if sizes else 18.0
        bold = any(bool(r.font.bold) for r in p.runs)
        ls = p.line_spacing if isinstance(p.line_spacing, float) else 1.2
        rtl = p._pPr is not None and p._pPr.get("rtl") == "1"
        yield txt, size, bold, ls, rtl


def text_blocks(prs):
    """Every text frame with its declared box and its estimated used height."""
    out = []
    for idx, slide in enumerate(prs.slides, 1):
        for sh in slide.shapes:
            if not sh.has_text_frame:
                continue
            tf = sh.text_frame
            box = (inch(sh.left), inch(sh.top), inch(sh.width), inch(sh.height))
            h = 0.0
            rows = []
            for txt, size, bold, ls, rtl in paras(tf):
                n = wrap_lines(txt, box[2], size, bold)
                lh = size * ls / 72.0
                h += n * lh
                rows.append((txt, size, bold, rtl))
            if not rows:
                continue
            out.append(dict(slide=idx, box=box, est_h=h, rows=rows,
                            used=(box[0], box[1], box[2], h)))
    return out


def pictures(prs):
    out = []
    for idx, slide in enumerate(prs.slides, 1):
        for sh in slide.shapes:
            if sh.shape_type is not None and "PICTURE" in str(sh.shape_type):
                out.append(dict(slide=idx, box=(inch(sh.left), inch(sh.top),
                                                inch(sh.width), inch(sh.height))))
    return out


def overlap(a, b, tol=0.12):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ox = min(ax + aw, bx + bw) - max(ax, bx)
    oy = min(ay + ah, by + bh) - max(ay, by)
    return ox > tol and oy > tol


def check(path):
    prs = Presentation(path)
    blocks = text_blocks(prs)
    pics = pictures(prs)
    issues = []

    def add(code, slide, detail):
        issues.append(dict(code=code, slide=slide, detail=detail))

    # 1. type floor: body 20+, short roles 16+, references 14+, source/credit 10+
    for b in blocks:
        credit_block = any(CREDIT.search(r[0]) for r in b["rows"])
        for txt, size, bold, rtl in b["rows"]:
            words = len(txt.split())
            if credit_block or CREDIT.search(txt) or (b["box"][1] > 6.2 and size <= 12):
                floor, role = SMALL_FLOOR, "source/credit"
            elif REF.match(txt):
                floor, role = REF_FLOOR, "reference"
            elif b["box"][1] > 5.6 and size <= 19:
                floor, role = SHORT_FLOOR, "caption"
            elif words <= 12:
                floor, role = SHORT_FLOOR, "label/cell"
            else:
                floor, role = BODY_FLOOR, "body"
            if size < floor - 0.01:
                add("TYPE_FLOOR", b["slide"], "%.1fpt < %.1fpt %s floor: %s"
                    % (size, floor, role, txt[:60]))

    # 2. text running into other text
    for i in range(len(blocks)):
        for j in range(i + 1, len(blocks)):
            a, b = blocks[i], blocks[j]
            if a["slide"] != b["slide"]:
                continue
            if overlap(a["used"], b["used"]):
                add("TEXT_COLLISION", a["slide"],
                    "%r runs into %r" % (a["rows"][0][0][:40], b["rows"][0][0][:40]))

    # 3. text taller than the box that holds it: it spills onto what follows
    for b in blocks:
        if b["est_h"] > b["box"][3] + 0.16:
            add("TEXT_OVERFLOW", b["slide"], "%.2fin of text in a %.2fin box: %s"
                % (b["est_h"], b["box"][3], b["rows"][0][0][:60]))

    # 4. every picture carries a licence credit at its own left edge
    for p in pics:
        px, py, pw, ph = p["box"]
        hit = None
        for b in blocks:
            if b["slide"] != p["slide"]:
                continue
            bx, by, bw, bh = b["box"]
            if not any(CREDIT.search(r[0]) for r in b["rows"]):
                continue
            at_edge = bx <= px + 0.8 and py + ph - 1.0 <= by <= py + ph + 1.5
            in_foot = by > 6.2
            if at_edge or in_foot:
                hit = b
                break
        if hit is None:
            add("IMAGE_CREDIT", p["slide"], "picture at x=%.2f y=%.2f has no licence line at its left edge"
                % (px, py))

    # 5. every slide with a picture or a unit-bearing number carries a source line
    for idx, slide in enumerate(prs.slides, 1):
        words = []
        for b in blocks:
            if b["slide"] == idx:
                words.extend(r[0] for r in b["rows"])
        blob = " ".join(words)
        needs = any(p["slide"] == idx for p in pics) or bool(UNIT.search(blob))
        if not needs:
            continue
        has_src = any(b["slide"] == idx and b["box"][1] > 6.2 and
                      any(r[1] <= 12 for r in b["rows"]) for b in blocks)
        if not has_src:
            add("SLIDE_SOURCE_LINE", idx, "no source line under a picture or a number")

    # 6. Arabic digit ranges must not be left to bidi
    for b in blocks:
        for txt, size, bold, rtl in b["rows"]:
            arabic = len(re.findall(r"[\u0600-\u06ff]", txt)) / float(max(1, len(txt)))
            if rtl and arabic > 0.2 and RANGE.search(txt):
                add("BIDI_RANGE", b["slide"], "range without direction mark: %s" % txt[:60])

    # 7. a word wider than the box that holds it breaks mid-word in the render
    #    ("Immediatel / y" on the stats slide, caught by eye 2026-12-11 20:58)
    for b in blocks:
        mx = max(20.0, b["box"][2] * 96.0)
        for txt, size, bold, rtl in b["rows"]:
            f = _font(size, bold)
            broke = [w for w in txt.split() if f.getlength(w) > mx]
            if broke:
                add("WORD_BREAK", b["slide"], "%r is wider than its %.2fin box" % (broke[0][:24], b["box"][2]))
                break

    # 8. body text that runs past the content floor into the source line band
    for b in blocks:
        if b["box"][1] > 6.2:
            continue                       # the source/credit line lives down there
        bottom = b["used"][1] + b["used"][3]
        if bottom > 6.62:
            add("BELOW_FLOOR", b["slide"], "text ends at %.2fin, past the 6.6in content floor: %s"
                % (bottom, b["rows"][0][0][:50]))

    # 9. gross dead space: a content slide that stops high and leaves the bottom empty
    for idx, slide in enumerate(prs.slides, 1):
        ws = [b for b in blocks if b["slide"] == idx]
        if not ws:
            continue
        words = sum(len(r[0].split()) for b in ws for r in b["rows"])
        bottom = max(b["used"][1] + b["used"][3] for b in ws)
        pic_bottom = max([p["box"][1] + p["box"][3] for p in pics if p["slide"] == idx] or [0])
        if words >= 40 and max(bottom, pic_bottom) < 5.2:
            add("DEAD_SPACE", idx, "content stops at %.2fin with %d words" % (bottom, words))

    return issues


def main():
    path = sys.argv[1]
    as_json = "--json" in sys.argv
    issues = check(path)
    blockers = [i for i in issues if i["code"]]
    if as_json:
        print(json.dumps(dict(path=path, issues=issues, passed=not blockers), ensure_ascii=False))
    else:
        for i in issues:
            print("%-18s s%-3d %s" % (i["code"], i["slide"], i["detail"]))
        print("%s: %d issue(s)" % (path, len(issues)))
    return 0 if not blockers else 1


if __name__ == "__main__":
    sys.exit(main())
