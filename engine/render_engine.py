"""Engine renderer: plan + specs -> a deck that passes preflight, for any brief.

No topic knowledge lives here. The slide set, the type sizes and the placement
come from the plan and the specs, and every text block is placed by its
measured line count, so a longer sentence moves what follows it instead of
running into it. The gate runs on the built file before it is allowed to exist
(RULES.md R21).

    python3 render_engine.py --state out/state.json --out out/engine-deck.pptx
"""
import argparse
import json
import os
import sys

from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches

import preflight
from deck_v2 import (ACCENT, BAND, BODY, Deck, FONT, H, HERO, INK, INK2, LABEL, M,
                     SRC, TEAL, TEAL_D, TITLE, W, WHITE, ref_line, rng, wrap_lines)

HAIR = RGBColor(0xD5, 0xDB, 0xDD)
REG = {}          # image key -> licence record, loaded from assets/images.json
CELL_SIZES = (24, 22, 20, 18, 16)
BOTTOM = 6.55          # lowest point body content may reach
SRC_Y = 6.78           # source line baseline


EN = False          # set by build(): an English deck speaks English everywhere


def _row_text(goal, criteria):
    """A phase row's permitted activity and its restriction, as one sentence pair."""
    g = str(goal or "").strip().rstrip(".")
    c = str(criteria or "").strip()
    if not g:
        return c
    if not c:
        return g + "."
    return "%s. %s" % (g, c[:1].upper() + c[1:])


def _h(ar, en):
    return en if EN else ar


def load_images(path="assets/images.json"):
    """Licence records for every picture the renderer is allowed to place.

    An image with no author, licence, licence URL and file page in here is not
    placed at all: an uncredited picture is a fault, and the engine cannot
    invent the credit at render time."""
    global REG
    REG = {}
    if os.path.exists(path):
        for e in json.load(open(path, encoding="utf-8")):
            REG[e["key"]] = e
    return REG


def licensable(ent):
    return bool(ent) and all(ent.get(k) for k in ("file", "author", "licence",
                                                  "licence_url", "file_page")) \
        and os.path.exists(ent["file"])


# ------------------------------------------------------------------ helpers
def wl(text, w, pt, bold=False):
    """wrap_lines with a safety margin: PIL measures ~2% narrower than the
    renderer, and a line that just fits is the line that wraps."""
    return wrap_lines(text, w * 0.94, pt, bold)


def fit_line(text, w, pt, bold=False):
    """Trim to one measured line. Nothing here is allowed to wrap silently."""
    if wl(text, w, pt, bold) <= 1:
        return text
    words = text.split()
    while words and wrap_lines(" ".join(words), w, pt, bold) > 1:
        words.pop()
    return " ".join(words).rstrip("،,.:؛ ") + " …"


def title_size(title, w, max_lines=2, size=None):
    if size is not None:
        return size
    for cand in (TITLE, 36, 32, 28):
        if wl(title, w, cand, bold=True) <= max_lines:
            return cand
    return 28


def header_top(title, w=None, y0=0.5, max_lines=2, size=None):
    """Where the first free y lands for this header, without drawing anything."""
    w = w or (W - 2 * M)
    size = title_size(title, w, max_lines, size)
    n = wl(title, w, size, bold=True)
    return y0 + 0.42 + n * size * 1.06 / 72.0 + 0.2 + 0.32


def header(d, s, label, title, w=None, x0=M, y0=0.5, max_lines=2, size=None):
    """Label, measured title, teal rule under it. Returns the first free y."""
    w = w or (W - 2 * M)
    tf = d.tb(s, x0, y0, w, 0.4)
    d.p(tf, label, LABEL, TEAL, bold=True, first=True)
    size = title_size(title, w, max_lines, size)
    n = wl(title, w, size, bold=True)
    th = n * size * 1.06 / 72.0
    tf = d.tb(s, x0, y0 + 0.42, w, th + 0.1)
    d.p(tf, title, size, INK, bold=True, first=True, line=1.06)
    ry = y0 + 0.42 + th + 0.2
    rx = x0 if not d.rtl else x0 + w - 2.6
    d.rect(s, rx, ry, 2.6, 0.06, TEAL)
    return ry + 0.32, size


def src_line(claims, sec_id, index, names, w=None):
    """One source line per slide, built from the claims that back it."""
    seen = []
    for c in claims.get(sec_id) or []:
        sid = c.get("source_id")
        if sid in index and sid not in seen:
            seen.append(sid)
    seen.sort(key=lambda x: index[x])
    if not seen:
        return []
    txt = " · ".join("[%d] %s" % (index[s], names[s]) for s in seen[:3])
    return [fit_line(txt, (w or (W - 2 * M)) - 0.1, SRC)]


def notes(s, sec, spec, claims, names):
    lines = [spec.get("notes") or ""]
    bl = [b for b in (spec.get("bullets") or []) if b.strip()]
    if bl:
        lines += ["", _h("نقاط الشريحة:", "Slide points:")] + ["- " + b for b in bl]
    if claims.get(sec["id"]):
        lines += ["", _h("الحقائق الموثقة:", "Verified facts:")]
        for c in claims[sec["id"]]:
            lines.append(_h("- %s\n  المصدر: %s\n  الاقتباس: %s",
                            "- %s\n  Source: %s\n  Quote: %s")
                         % (c.get("claim_ar", ""), names.get(c.get("source_id"), ""), c.get("quote", "")))
    s.notes_slide.notes_text_frame.text = "\n".join(x for x in lines if x is not None)


# ------------------------------------------------------------------- slides
def cover(d, brief, plan):
    s = d.slide()
    spine_left = not d.rtl
    d.rect(s, 0 if spine_left else W - 0.42, 0, 0.42, H, TEAL)
    d.rect(s, 0.42 if spine_left else W - 0.49, 0, 0.07, H, ACCENT)
    d.rect(s, 0, H - 0.16, W, 0.16, TEAL)
    tx, tw = 1.55, W - 3.1
    tf = d.tb(s, tx, 1.3, tw, 0.4)
    d.p(tf, fit_line(brief.get("course", ""), tw, LABEL, True), LABEL, TEAL, bold=True, first=True)
    title = plan["title_ar"]
    size = HERO
    for cand in (HERO, 52, 48, 44, 40):
        size = cand
        if wl(title, tw, cand, bold=True) <= 2:
            break
    tf = d.tb(s, tx, 1.8, tw, 2.45)
    d.p(tf, title, size, INK, bold=True, first=True, line=1.06)
    sub = plan.get("subtitle_ar") or ""
    rule_y = 5.3
    if sub:
        # the rule sits under the subtitle, wherever the subtitle actually ends: an English
        # subtitle wraps to more lines than the Arabic one and the rule crossed it (R51)
        nlines = wl(sub, tw, 28)
        tf = d.tb(s, tx, 4.4, tw, 0.43 * nlines + 0.25)
        d.p(tf, sub, 28, INK2, first=True, line=1.1)
        rule_y = 4.4 + 0.43 * nlines + 0.26
    d.rect(s, tx if spine_left else W - tx - 4.2, rule_y, 4.2, 0.08, TEAL)
    meta = "  ·  ".join([x for x in (brief.get("student"), brief.get("group"), brief.get("date_line")) if x])
    tf = d.tb(s, tx, rule_y + 0.32, tw, 0.5)
    d.p(tf, meta, 18, INK2, first=True)


def agenda(d, sections, label, title):
    s = d.slide()
    top, _ = header(d, s, label, title)
    n = len(sections)
    cols = 2 if n > 5 else 1
    rows = (n + cols - 1) // cols
    colw = (W - 2 * M - 0.9 * (cols - 1)) / cols
    step = (BOTTOM + 0.15 - top) / rows
    for i, sec in enumerate(sections):
        col, row = divmod(i, rows)
        x = M + col * (colw + 0.9) if not d.rtl else W - M - colw - col * (colw + 0.9)
        y = top + row * step
        numx = x if not d.rtl else x + colw - 0.95
        tf = d.tb(s, numx, y, 0.95, step, anchor=MSO_ANCHOR.MIDDLE)
        d.p(tf, "%02d" % (i + 1), 20, TEAL, bold=True, first=True,
            align=PP_ALIGN.LEFT if not d.rtl else PP_ALIGN.RIGHT)
        txtx = x + (0.95 if not d.rtl else 0)
        t = sec["title_ar"]
        size = BODY
        while size > 16 and wl(t, colw - 1.0, size) > 2:
            size -= 2
        tf = d.tb(s, txtx, y, colw - 0.95, step, anchor=MSO_ANCHOR.MIDDLE)
        d.p(tf, rng(t), size, INK, first=True, line=1.12)


def table_body(d, s, top, head, rows, caption="", pad=0.3):
    """A table that fills the slide: font picked from measured cell wrapping."""
    tw = W - 2 * M
    ncol = len(head)
    weights = []
    for i in range(ncol):
        longest = max([len(str(r[i])) for r in rows] + [len(str(head[i]))])
        weights.append(max(8.0, float(longest)))
    widths = [x / sum(weights) * tw for x in weights]
    # a column of short cells (Activity: Work, Golf) collapsed to 0.9in and broke its header
    # mid-word; every column keeps a readable minimum and the rest rescales around it
    if min(widths) < 1.45:
        fixed = [max(1.45, w) for w in widths]
        scale = tw / sum(fixed)
        widths = [w * scale for w in fixed]

    def measure(cand, cap):
        cap_h = 0.0
        if cap:
            cap_h = wl(cap, tw, 19) * 19 * 1.2 / 72.0 + 0.22
        head_h = cand * 1.25 / 72.0 + 0.26
        lh = cand * 1.12 / 72.0
        hs = []
        for row in rows:
            n = max(wl(str(cell), widths[i] - 0.3, cand) for i, cell in enumerate(row))
            hs.append(n * lh + pad)
        return cap_h, head_h, hs

    avail = BOTTOM - top
    size, cap_h, head_h, hs = None, 0.0, 0.0, []
    for cap in ([caption] if caption else [""]) + [""]:
        for cand in CELL_SIZES:
            c_h, h_h, h_s = measure(cand, cap)
            if h_h + sum(h_s) <= avail - c_h:
                size, cap_h, head_h, hs = cand, c_h, h_h, h_s
                caption = cap
                break
        if size:
            break
    if size is None:
        size = CELL_SIZES[-1]
        cap_h, head_h, hs = 0.0, measure(size, "")[1], measure(size, "")[2]
        caption = ""
        scale = (avail - head_h) / max(0.01, sum(hs))
        hs = [h * scale for h in hs]

    # a column narrower than its longest word breaks that word in the render (s6, s7 20:59)
    need = []
    for i in range(ncol):
        words = [w for r in rows for w in str(r[i]).split()] + str(head[i]).split()
        need.append((max((wwidth(w, size) for w in words), default=0.0)) + 0.32)
    if any(need[i] > widths[i] for i in range(ncol)) and sum(need) <= tw:
        spare = tw - sum(need)
        widths = [need[i] + spare * (weights[i] / sum(weights)) for i in range(ncol)]

    extra = max(0.0, (avail - cap_h - head_h - sum(hs)) / max(1, len(rows)))
    hs = [h + extra for h in hs]

    y = top
    d.rect(s, M, y, tw, head_h, TEAL)
    x = M if not d.rtl else M + tw
    for i, htxt in enumerate(head):
        cw = widths[i]
        x = x if not d.rtl else x - cw
        tf = d.tb(s, x + 0.14, y, cw - 0.28, head_h, anchor=MSO_ANCHOR.MIDDLE)
        d.p(tf, str(htxt), max(16, size - 1), WHITE, bold=True, first=True)
        x = x + cw if not d.rtl else x
    y += head_h
    for r, row in enumerate(rows):
        if r % 2 == 1:
            d.rect(s, M, y, tw, hs[r], BAND)
        d.rect(s, M, y + hs[r] - 0.01, tw, 0.01, HAIR)
        x = M if not d.rtl else M + tw
        for i, cell in enumerate(row):
            cw = widths[i]
            x = x if not d.rtl else x - cw
            tf = d.tb(s, x + 0.14, y, cw - 0.28, hs[r], anchor=MSO_ANCHOR.MIDDLE)
            d.p(tf, rng(str(cell)), size, TEAL_D if i == 0 else INK, bold=(i == 0),
                first=True, line=1.12)
            x = x + cw if not d.rtl else x
        y += hs[r]
    if caption and y + 0.16 + cap_h <= SRC_Y - 0.08:
        tf = d.tb(s, M, y + 0.16, tw, cap_h)
        d.p(tf, rng(caption), 19, INK2, first=True, line=1.2)
    return y


def wwidth(text, pt, bold=False):
    """Width of a run in inches, measured with the font the deck renders in."""
    from deck_v2 import _pilfont
    return _pilfont(pt, bold).getlength(text) / 96.0


def _fit_items(items, w, span):
    """The largest type at which every item fits the span, or None."""
    for size in (26, 24, 22, 20):
        lh = size * 1.18 / 72.0
        hs = [0.42 + wl(b, w - 0.36, size) * lh for _, b in items]
        if sum(hs) + 0.24 * (len(items) - 1) <= span:
            return size
    return None


def _paginate(items, w, span):
    """Split a list of label+body items into pages that each fit the slide.

    Five takeaway blocks with bodies ran off the bottom of the slide and printed over the
    source line (s8, 2026-12-11 20:58). The split is decided by measurement, not by a
    fixed item count: an item goes on the current page while the page still fits."""
    pages, cur = [], []
    for it in items:
        if cur and _fit_items(cur + [it], w, span) is None:
            pages.append(cur)
            cur = [it]
        else:
            cur.append(it)
    if cur:
        pages.append(cur)
    return pages


def blocks_fill(d, s, items, x, w, y0, y1):
    """Label+body blocks: largest type that fits the span, group centred in it."""
    span = max(1.0, y1 - y0)
    lab_h = 0.42
    pick = None
    # the ladder used to stop at 20pt and then fall back to 22pt, which drew Arabic
    # sentences straight through their box (TEXT_OVERFLOW on s3, 2026-12-14 13:47)
    for size in (28, 26, 24, 22, 20, 18, 17, 16, 15, 14):
        lh = size * 1.18 / 72.0
        hs = [lab_h + wl(b, w - 0.36, size) * lh for _, b in items]
        if sum(hs) + 0.3 * (len(items) - 1) <= span:
            pick = (size, hs)
            break
    if pick is None:
        size = 14
        lh = size * 1.18 / 72.0
        hs = [lab_h + wl(b, w - 0.36, size) * lh for _, b in items]
        pick = (size, hs)
    size, hs = pick
    n = len(items)
    if sum(hs) + 0.18 * (n - 1) > span:
        # the group is taller than its span at the smallest type: spread it from the top with
        # the minimum gap so it ends at the span's floor instead of over the source line
        gap = 0.18
    else:
        gap = min(1.0, max(0.24, (span - sum(hs)) / max(1, n - 1)))
    used = sum(hs) + gap * (n - 1)
    y = y0 + max(0.0, (span - used) / 2.0) if used <= span else y0
    for i, (lab, body) in enumerate(items):
        mx = x if not d.rtl else x + w - 0.1
        d.rect(s, mx, y + 0.08, 0.1, 0.34, ACCENT if i == n - 1 else TEAL)
        tx = x + 0.3 if not d.rtl else x
        tf = d.tb(s, tx, y, w - 0.3, lab_h)
        d.p(tf, lab, size, TEAL, bold=True, first=True, line=1.06)
        tf = d.tb(s, tx, y + lab_h, w - 0.3, hs[i] - lab_h + 0.12)
        d.p(tf, body, size, INK, first=True, line=1.18)
        y += hs[i] + gap


def grid_body(d, s, top, items):
    """Four short label/note pairs in a 2x2 grid, filling the slide."""
    cw = (W - 2 * M - 0.5) / 2
    ch = (BOTTOM - top - 0.25) / 2
    for i, (lab, note) in enumerate(items[:4]):
        col, row = i % 2, i // 2
        x = M + col * (cw + 0.5) if not d.rtl else W - M - cw - col * (cw + 0.5)
        y = top + row * (ch + 0.25)
        d.rect(s, x, y, cw, 0.07, TEAL)
        # the gate wraps inside the frame's inner width, which is narrower than the frame:
        # measuring at cw-0.12 gave 3 lines where the gate measured 4, so the box came out
        # 0.25in short and the text ran into the citation (s3 Arabic, 2026-12-14)
        lh = wl(lab, cw - 0.36, 24) * 24 * 1.1 / 72.0
        tf = d.tb(s, x, y + 0.22, cw, lh + 0.12)
        al = PP_ALIGN.RIGHT if d.rtl else PP_ALIGN.LEFT
        d.p(tf, rng(lab), 24, INK, bold=True, first=True, line=1.1, align=al)
        if note:
            # a 0.14in gap left the citation marker touching the last line of a 4-line Arabic
            # label (s1 grid, 2026-12-15): the marker needs real air above it
            tf = d.tb(s, x, y + 0.22 + lh + 0.36, cw, max(0.34, ch - 0.4 - lh))
            d.p(tf, rng(note), 20, INK2, first=True, line=1.2, align=al)


def numlist(d, s, lines, top, size=27):
    """Labels only: an index numeral at the left margin, the statement right-aligned.

    Fills the full measure so a four-line section does not leave half the slide empty."""
    n = max(1, len(lines))
    span = BOTTOM - top
    wbox = W - 2 * M - 1.0
    # the type used to be fixed at 27pt and the rows split the span evenly, so four long Arabic
    # sentences needed 1.47in in a 1.22in row and ran into the source line (s3, 2026-12-14 13:47).
    # Pick the largest size whose measured rows plus their slack actually fit the span.
    sizes = [size] + [x for x in (25, 23, 21, 19, 17, 15, 14) if x < size]
    for size in sizes:
        lhs = [wl(lab, wbox, size) * size * 1.15 / 72.0 for lab in lines]
        if sum(h + 0.5 for h in lhs) <= span:
            break
    rowh = span / n
    for i, lab in enumerate(lines):
        y = top + i * rowh
        tf = d.tb(s, M, y + 0.1, 0.8, 0.5)
        d.p(tf, "%02d" % (i + 1), 26, ACCENT, bold=True, first=True, line=1.0,
            align=PP_ALIGN.LEFT)
        # English wraps wider than the measured line suggests often enough that the box needs
        # slack: a 0.63in box held a two-line sentence and the gate refused it (R51)
        lh = wl(lab, wbox, size) * size * 1.15 / 72.0
        tf = d.tb(s, M + 0.95, y + max(0.02, (rowh - lh) / 2.0 - 0.08), wbox, lh + 0.5)
        # right-aligned only in an RTL deck: an English list reads from the numeral outwards
        d.p(tf, rng(lab), size, INK, first=True, line=1.15,
            align=PP_ALIGN.RIGHT if d.rtl else PP_ALIGN.LEFT)


def stats_body(d, s, top, items):
    """Two or three big numbers with a label each, the group centred in the area."""
    n = max(1, len(items))
    gap = 0.55
    cw = (W - 2 * M - gap * (n - 1)) / n
    span = BOTTOM - top
    blocks = []
    for val, lab in items:
        size = 60 if len(val) <= 7 else 48 if len(val) <= 11 else 34
        # the value box is sized from its measured line count: a value that wraps gets the
        # room it needs and steps down in type until it fits two lines (R51)
        # a single word wider than the card breaks mid-word in the render ("Immediatel / y"),
        # so the size also answers to the longest word, not just to the line count
        longest = max(val.split(), key=len) if val.split() else val
        while size > 24 and wwidth(longest, size, True) > cw - 0.15:
            size -= 2
        # cards read as a row: a value that wraps to two lines while its neighbours sit on
        # one makes the row uneven, so the type steps down until the whole value fits one
        while size > 26 and wwidth(val, size, True) > cw - 0.15:
            size -= 2
        while size > 24 and wl(val, cw - 0.1, size, bold=True) > 2:
            size -= 4
        vh = wl(val, cw - 0.1, size, bold=True) * size * 1.05 / 72.0 + 0.12
        lsize = 24
        while lsize > 18 and wl(lab, cw - 0.1, lsize) * lsize * 1.2 / 72.0 > 1.9:
            lsize -= 2
        lh = wl(lab, cw - 0.1, lsize) * lsize * 1.2 / 72.0
        blocks.append((val, lab, size, vh, lsize, lh))
    # the rule sits clear of the section title's own underline, or the two read as one rule
    y0 = top + 0.42                     # rule at the top of the area, label near the bottom
    vmax = max(b[3] for b in blocks)
    lmax = max(b[5] for b in blocks)
    mid = top + 0.08 + max(0.55, (span - 0.9) / 2.0 - vmax / 2.0)
    mid = min(mid, BOTTOM - lmax - 0.2 - vmax)
    for i, (val, lab, size, vh, lsize, lh) in enumerate(blocks):
        x = M + i * (cw + gap) if not d.rtl else W - M - cw - i * (cw + gap)
        d.rect(s, x, y0, cw, 0.07, ACCENT if i == n - 1 else TEAL)
        tf = d.tb(s, x, mid, cw, vh)
        d.p(tf, val, size, ACCENT, bold=True, first=True, line=1.05)
        # labels start on one line across the cards: a two-line label anchored at its own
        # bottom floated above its neighbours
        tf = d.tb(s, x, BOTTOM - lmax - 0.06, cw, lmax + 0.2)
        d.p(tf, lab, lsize, INK2, first=True, line=1.2)


def image_slide(d, s, sec, spec, vis, claims, index, names, label):
    """Picture on the outer edge, text in the column beside it, credit at its edge.

    Portrait pictures take a full-height edge; landscape pictures take a top band
    on the outer edge with the text column beside it. Either way the credit sits
    at the picture's own edge, where the gate looks for it."""
    ent = REG.get(str(vis.get("key") or ""))
    if not licensable(ent):
        print("image: no licence record for %r, falling back to text" % vis.get("key"))
        return False
    from PIL import Image
    pw, ph = Image.open(ent["file"]).size
    aspect = pw / float(ph)
    credit = [fit_line("%s · %s" % (ent.get("title", ""), ent.get("author", "")), 5.5, SRC),
              fit_line("%s · %s" % (ent.get("licence", ""), ent.get("licence_url", "")), 5.5, SRC),
              fit_line(ent.get("file_page", ""), 5.5, SRC)]
    if aspect >= 1.15:                                  # landscape: band across the outer top
        band = 7.33
        bh = band / aspect
        bx = 0.0 if not d.rtl else W - band
        s.shapes.add_picture(ent["file"], Inches(bx), Inches(0), width=Inches(band))
        tf = d.tb(s, bx + 0.18, bh + 0.08, band - 0.36, 0.52)
        for i, t in enumerate(credit):
            d.p(tf, t, SRC, INK2, first=(i == 0), line=1.0, ltr=True)
        colx = band + 0.4 if not d.rtl else M
        colw = W - band - 0.4 - M
        y0 = 0.5
    else:                                               # portrait: full-height edge
        side = "right" if not d.rtl else "left"
        iw, ix = d.side_image(s, ent["file"], side, credit)
        colx = M if not d.rtl else iw + 0.45
        colw = W - iw - 0.45 - M
        y0 = 0.5
    top, _ = header(d, s, label, sec["title_ar"], w=colw, x0=colx, y0=y0, max_lines=3)
    items = [(str(it.get("label") or ""), str(it.get("body") or it.get("note") or ""))
             for it in (vis.get("items") or [])]
    if items:
        blocks_fill(d, s, [(rng(a), rng(b)) for a, b in items], colx, colw, top + 0.06, BOTTOM)
    else:
        bl = [rng(b) for b in (spec.get("bullets") or []) if str(b).strip()]
        d.stack(s, bl, colx, colw, top + 0.06, BOTTOM, size=22 if len(bl) <= 3 else 20)
    # the source line runs under the text column only: across the full width it collides
    # with the picture's credit band at the foot of the image (caught by the gate on s2)
    d.sources(s, src_line(claims, sec["id"], index, names), y=SRC_Y, x=colx, w=colw, ltr=True)
    notes(s, sec, spec, claims, names)
    return True



def contrast_slide(d, s, top, vis):
    """Two poles side by side, built only from the section's own sentences.

    A prose section has no numbers and no dates, so the deck used to fall back to a list of
    facts that would suit any topic. A contrast pair carries the section's argument instead:
    what helps against what to avoid, keep against stop."""
    gap = 0.55
    cw = (W - 2 * M - gap) / 2
    y0 = top + 0.18
    left = vis.get("left") or {}
    right = vis.get("right") or {}
    cols = [right, left] if d.rtl else [left, right]
    yy = y0
    for i, col in enumerate(cols):
        x = M + i * (cw + gap)
        head = str(col.get("header") or "").strip()
        raw = col.get("items") or []
        items = [str(it.get("label") if isinstance(it, dict) else it).strip() for it in raw][:3]
        d.rect(s, x, y0, cw, 0.06, ACCENT if i == (0 if d.rtl else 1) else TEAL)
        tf = d.tb(s, x, y0 + 0.16, cw, 0.5)
        d.p(tf, rng(head), 24, TEAL, bold=True, first=True,
            align=PP_ALIGN.RIGHT if d.rtl else PP_ALIGN.LEFT)
        yy = y0 + 0.82
        for it in items:
            lh = wl(it, cw - 0.6, 21) * 21 * 1.28 / 72.0
            tf = d.tb(s, x, yy, cw - 0.34, lh + 0.28)
            d.p(tf, rng(it), 21, INK, first=True, line=1.2,
                align=PP_ALIGN.RIGHT if d.rtl else PP_ALIGN.LEFT)
            yy += lh + 0.30
    return yy


def callout_slide(d, s, top, vis):
    """One statement at display size, with two or three supporting lines under it.

    The shape for a section that has one thing to say: a sign to watch for, a rule to keep."""
    head = str(vis.get("headline") or "").strip()
    raw = vis.get("items") or []
    items = [str(it.get("label") if isinstance(it, dict) else it).strip() for it in raw][:3]
    # measured narrower than the frame, because the gate wraps inside the frame's inner width:
    # a headline that measured 2 lines rendered as 3 and the deck refused (s7, 2026-12-15)
    width = W - 2 * M - 0.4
    size = 40
    while size > 24 and wl(head, width - 0.4, size) > 2:
        size -= 2
    lh = wl(head, width - 0.4, size) * size * 1.22 / 72.0
    y = top + 0.32
    tf = d.tb(s, M + 0.2, y, width, lh + 0.45)
    d.p(tf, rng(head), size, INK, bold=True, first=True, line=1.15,
        align=PP_ALIGN.RIGHT if d.rtl else PP_ALIGN.LEFT)
    y += lh + 0.42
    d.rect(s, M + 0.2, y, 3.2, 0.07, ACCENT)
    y += 0.38
    for it in items:
        lh2 = wl(it, width - 0.85, 22) * 22 * 1.3 / 72.0
        tf = d.tb(s, M + 0.55, y, width - 0.4, lh2 + 0.30)
        d.p(tf, rng(it), 22, INK2, first=True, line=1.25,
            align=PP_ALIGN.RIGHT if d.rtl else PP_ALIGN.LEFT)
        y += lh2 + 0.28
    return y


def section_slide(d, sec, spec, claims, index, names, label, ltr_src):
    vis = spec.get("visual") or {}
    kind = str(vis.get("type") or "").lower()
    bullets = [b for b in (spec.get("bullets") or []) if str(b).strip()]
    s = d.slide()
    if kind == "image" and image_slide(d, s, sec, spec, vis, claims, index, names, label):
        return
    top, _ = header(d, s, label, sec["title_ar"])

    if kind == "contrast" and (vis.get("left") or vis.get("right")):
        contrast_slide(d, s, top, vis)
        d.sources(s, src_line(claims, sec["id"], index, names), y=SRC_Y, ltr=ltr_src)
        notes(s, sec, spec, claims, names)
        return
    if kind == "callout" and str(vis.get("headline") or "").strip():
        callout_slide(d, s, top, vis)
        d.sources(s, src_line(claims, sec["id"], index, names), y=SRC_Y, ltr=ltr_src)
        notes(s, sec, spec, claims, names)
        return

    if kind == "timeline" and len(vis.get("items") or []) >= 2:
        if EN:
            # an English phase row carries its permitted activity and its restriction in one
            # wide column: four narrow columns forced the table under the 20pt body floor
            # the phase and its window share one cell, so the activity/restriction column gets
            # the width it needs to stay at the 20pt body floor (s3, 2026-12-11 20:57)
            rows = [["%s (%s)" % (str(it.get("label") or "").strip(), str(it.get("window") or "").strip()),
                     _row_text(it.get("goal"), it.get("criteria"))] for it in vis["items"]]
            table_body(d, s, top + 0.02, ["Phase (weeks after surgery)", "Allowed, and what to avoid"], rows,
                       pad=0.15)
            d.sources(s, src_line(claims, sec["id"], index, names), y=SRC_Y, ltr=ltr_src)
            notes(s, sec, spec, claims, names)
            return
        rows = [[str(it.get("label") or ""), str(it.get("window") or ""),
                 str(it.get("goal") or ""), str(it.get("criteria") or "")]
                for it in vis["items"]]
        cap = ""
        psrc = vis.get("protocol_source")
        if psrc:
            try:
                cap = "المدد الزمنية وفق بروتوكول المصدر [%d]" % int((index or {}).get(psrc))
            except (TypeError, ValueError):
                cap = "المدد الزمنية وفق بروتوكول واحد من المصادر"
        elif vis.get("title") != sec["title_ar"]:
            cap = vis.get("title")
        # the protocol caption was tried here twice: inside the table's height budget it is
        # dropped whenever the rows are tall, and drawn above the source line it collided
        # with the last row. R39 stays open; the protocol name lives in the slide notes
        # until a caption can be placed without a collision.
        table_body(d, s, top + 0.02,
                   _h(["المرحلة", "النافذة الزمنية", "هدف المرحلة", "معيار الانتقال"],
                      ["Phase", "Window", "Goal", "Moves on when"]), rows)
    elif kind == "stats" and len(vis.get("items") or []) >= 2:
        stats_body(d, s, top + 0.05, [(str(it.get("value") or ""), str(it.get("label") or ""))
                                      for it in vis["items"][:3]])
    elif kind == "chart" and len(vis.get("labels") or []) >= 2:
        unit = str(vis.get("unit") or "")
        rows = [[str(l), "%s%s" % (v, (" " + unit) if unit else "")]
                for l, v in zip(vis["labels"], vis.get("values") or [])]
        table_body(d, s, top + 0.02, [_h("المقياس", "Measure"),
                                       _h("القيمة", "Value") + ((" (" + unit + ")") if unit else "")],
                   rows, caption=vis.get("title") if vis.get("title") != sec["title_ar"] else "")
    elif kind == "table" and len(vis.get("rows") or []) >= 2:
        table_body(d, s, top + 0.02, vis.get("headers") or [], vis["rows"],
                   caption=vis.get("caption") or "")
    elif kind in ("chain", "list") and len(vis.get("items") or []) >= 2:
        items = [(it, "") if isinstance(it, str) else
                 (str(it.get("label") or ""), str(it.get("body") or it.get("note") or ""))
                 for it in vis["items"]]
        if not any(b.strip() for _, b in items):        # labels only: a numbered list
            lines = [a for a, _ in items]
            if 3 <= len(lines) <= 6:
                numlist(d, s, lines, top + 0.18)
            else:
                d.stack(s, [rng(x) for x in lines], M, W - 2 * M, top + 0.1, BOTTOM,
                        size=26 if len(lines) <= 3 else 23)
        elif len(items) == 4 and all(len(b) <= 60 for _, b in items):
            grid_body(d, s, top + 0.05, items)
        else:
            span = BOTTOM - (top + 0.1)
            pages = _paginate(items, W - 2 * M, span)
            if len(pages) > 1:
                for pi, page in enumerate(pages):
                    if pi:
                        s = d.slide()
                        top, _ = header(d, s, label, "%s (continued)" % sec["title_ar"])
                    blocks_fill(d, s, [(rng(a), rng(b)) for a, b in page],
                                M, W - 2 * M, top + 0.1, BOTTOM)
                    d.sources(s, src_line(claims, sec["id"], index, names), y=SRC_Y, ltr=ltr_src)
                    notes(s, sec, spec, claims, names)
                return
            blocks_fill(d, s, [(rng(a), rng(b)) for a, b in items],
                        M, W - 2 * M, top + 0.1, BOTTOM)
    else:
        raw = [b for b in bullets] or [vis.get("title") or ""]
        if 3 <= len(raw) <= 6:
            numlist(d, s, [str(b) for b in raw], top + 0.18)
        else:
            lines = [rng(b) for b in raw]
            size = 26 if len(lines) <= 3 else 23
            d.stack(s, lines, M, W - 2 * M, top + 0.1, BOTTOM, size=size)

    d.sources(s, src_line(claims, sec["id"], index, names), y=SRC_Y, ltr=ltr_src)
    notes(s, sec, spec, claims, names)


def refs(d, cited, label, title):
    """References: one measured line each, split over as many slides as needed.

    Type scales with the count (20pt for a short list, never below the 14pt
    floor) and the gaps spread the list over the slide, so a short list does
    not leave half a page blank."""
    y0 = header_top(title) + 0.16
    span = SRC_Y - 0.1 - y0
    n = len(cited)
    pt = 15
    lh = pt * 1.2 / 72.0
    cap = max(1, int(span / lh))
    n_slides = max(1, -(-n // cap))
    per = max(1, -(-n // n_slides))
    chunks = [cited[i:i + per] for i in range(0, n, per)] or [[]]
    for ci, chunk in enumerate(chunks):
        s = d.slide()
        t = title if ci == 0 else _h("%s (تابع)", "%s (continued)") % title
        header(d, s, label, t)
        k = len(chunk)
        gap = min(0.9, (span - k * lh) / max(1, k - 1))
        used = k * lh + gap * (k - 1)
        y = y0 + max(0.0, (span - used) / 2.0)
        for i, (num, src) in enumerate(chunk):
            tf = d.tb(s, M, y, W - 2 * M, lh + 0.06)
            d.p(tf, ref_line(num, src, pt), pt, INK, first=True, line=1.2, ltr=True)
            y += lh + gap


def closing(d, brief, text, sub):
    s = d.slide()
    spine_left = not d.rtl
    d.rect(s, 0 if spine_left else W - 0.42, 0, 0.42, H, TEAL)
    d.rect(s, 0, H - 0.16, W, 0.16, TEAL)
    tf = d.tb(s, 1.55, 2.4, W - 3.1, 1.2)
    d.p(tf, text, 60, INK, bold=True, first=True)
    tf = d.tb(s, 1.55, 3.75, W - 3.1, 0.6)
    d.p(tf, sub, 26, INK2, first=True)
    d.rect(s, 1.55, 4.65, 4.2, 0.08, ACCENT)
    meta = "  ·  ".join([x for x in (brief.get("student"), brief.get("group")) if x])
    tf = d.tb(s, 1.55, 5.9, W - 3.1, 0.5)
    d.p(tf, meta, 18, INK2, first=True)


L10N = {
    "ar": {"contents": "محتويات العرض", "outline": "خطة العرض",
           "section": "القسم %d من %d", "refs_label": "المراجع", "refs_title": "المصادر",
           "thanks": "شكرًا لحسن استماعكم", "questions": "أتمنى أن يكون هذا العرض قد أفادكم"},
    "en": {"contents": "Contents", "outline": "Outline",
           "section": "Section %d of %d", "refs_label": "References", "refs_title": "Sources",
           "thanks": "Thank you", "questions": "Questions are welcome"},
}


# -------------------------------------------------------------------- build
def build(plan, specs, brief, sources, claims, path):
    load_images()
    rtl = (brief.get("language") or "ar") == "ar"
    global EN
    EN = not rtl
    if not rtl:
        from deck_v2 import use_latin_metrics
        use_latin_metrics()
        preflight.use_latin_metrics()
    d = Deck({"rtl": rtl, "font": FONT if rtl else "Arial", "out": path})
    L = L10N["ar" if rtl else "en"]

    order = list(sources.keys())
    index = {sid: i + 1 for i, sid in enumerate(order)}
    names = {sid: fit_line((src.get("short") or src["title"].split("—")[0].strip()), 2.6, SRC)
             for sid, src in sources.items()}
    ltr_src = True

    cover(d, brief, plan)
    agenda(d, plan["sections"], L["contents"], L["outline"])
    total = len(plan["sections"])
    for i, sec in enumerate(plan["sections"], start=1):
        spec = specs.get(sec["id"]) or {}
        section_slide(d, sec, spec, claims, index, names,
                      L["section"] % (i, total), ltr_src)

    cited_ids = []
    for sec in plan["sections"]:
        for c in claims.get(sec["id"]) or []:
            if c.get("source_id") in index and c["source_id"] not in cited_ids:
                cited_ids.append(c["source_id"])
    cited_ids.sort(key=lambda x: index[x])
    cited = [(index[sid], sources[sid]) for sid in cited_ids] or \
            [(index[sid], sources[sid]) for sid in order]
    refs(d, cited, L["refs_label"], L["refs_title"])

    closing(d, brief, L["thanks"], L["questions"])

    tmp = path + ".tmp"
    d.prs.save(tmp)
    issues = preflight.check(tmp)
    if issues:
        for i in issues:
            print("GATE %-16s s%-3d %s" % (i["code"], i["slide"], i["detail"]))
        os.remove(tmp)
        codes = {}
        for i in issues:
            codes[i["code"]] = codes.get(i["code"], 0) + 1
        print("GATE REFUSED: %s not written (%d blocker(s))" % (path, len(issues)))
        return {"path": path, "refused": True, "blockers": len(issues), "codes": codes,
                "issues": issues[:200]}
    os.replace(tmp, path)
    print("saved %s: %d slides, gate passed" % (path, len(d.prs.slides._sldIdLst)))
    return {"path": path, "refused": False, "slides": len(d.prs.slides._sldIdLst)}


def load_sources(folder):
    man = json.load(open(os.path.join(folder, "manifest.json"), encoding="utf-8"))
    out = {}
    for m in man:
        with open(os.path.join(folder, m["file"]), encoding="utf-8") as fh:
            out[m["id"]] = dict(m, text=fh.read())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default="out/state.json")
    ap.add_argument("--brief", default="briefs/acl_rehab.json")
    ap.add_argument("--sources", default="sources")
    ap.add_argument("--out", default="out/engine-deck.pptx")
    a = ap.parse_args()
    st = json.load(open(a.state, encoding="utf-8"))
    brief = json.load(open(a.brief, encoding="utf-8"))
    info = build(st["plan"], st.get("specs") or {}, brief, load_sources(a.sources),
                 st.get("claims") or {}, a.out)
    print(json.dumps({k: v for k, v in info.items() if k != "issues"}, ensure_ascii=False))
    return 0 if not info.get("refused") else 3


if __name__ == "__main__":
    sys.exit(main())
