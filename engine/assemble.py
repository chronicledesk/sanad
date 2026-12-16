"""Stage 6: assemble reviewed slide specs into an editable, RTL Arabic PPTX.

The server owns the spine: ordinals, titles, order, grid. The model supplies
short bullets, one visual spec, and speaker notes. Every visual is a native
editable object (shapes, table, chart).
"""
from pptx import Presentation
from pptx.util import Emu, Inches, Pt

import checks
import slides
from slides import FONT, HAIR, INK, INK2, SAND, TEAL, WHITE, card, rtl, rule, text  # noqa: F401

W, H = Inches(13.333), Inches(7.5)
MARGIN = Inches(0.95)
CONTENT_W = W - 2 * MARGIN
TEXT_W = Inches(4.55)
GAP = Inches(0.42)
PANEL_W = CONTENT_W - TEXT_W - GAP
TOP = Inches(2.12)
BODY_H = Inches(4.3)


def _blank(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def build(plan, specs, brief, sources, claims, path):
    prs = Presentation()
    prs.slide_width, prs.slide_height = W, H
    sections = plan["sections"]
    ordinals = checks.spine_of(sections)
    total = len(sections) + 4

    # cover ------------------------------------------------------------------
    s = _blank(prs)
    band = s.shapes.add_shape(1, 0, 0, W, Inches(0.22))
    band.fill.solid(); band.fill.fore_color.rgb = TEAL
    band.line.fill.background(); band.shadow.inherit = False
    text(s, MARGIN, Inches(1.5), CONTENT_W, Inches(0.4), brief["course"], size=15, color=TEAL, bold=True)
    text(s, MARGIN, Inches(2.05), CONTENT_W, Inches(1.9), plan["title_ar"], size=44, bold=True, spacing=1.05)
    rule(s, MARGIN + CONTENT_W - Inches(3.1), Inches(4.0), Inches(3.1), TEAL, Emu(19050))
    text(s, MARGIN, Inches(4.25), CONTENT_W, Inches(1.0), plan.get("subtitle_ar", ""), size=20, color=INK2, spacing=1.2)
    text(s, MARGIN, Inches(6.05), CONTENT_W, Inches(0.4),
         "%s  ·  %s" % (brief.get("student", ""), brief.get("group", "")), size=13, color=INK2)
    text(s, MARGIN, Inches(6.45), CONTENT_W, Inches(0.4), brief.get("date_line", ""), size=12, color=INK2)

    # agenda -----------------------------------------------------------------
    s = _blank(prs)
    text(s, MARGIN, Inches(0.72), CONTENT_W, Inches(0.4), "محتويات العرض", size=13, color=TEAL, bold=True)
    text(s, MARGIN, Inches(1.1), CONTENT_W, Inches(0.7), "خطة العرض", size=32, bold=True)
    rule(s, MARGIN, Inches(1.92), CONTENT_W)
    per_col = (len(sections) + 1) // 2
    colw = Inches(5.3)
    for i, sec in enumerate(sections):
        right = i < per_col
        row = i if right else i - per_col
        left = (MARGIN + CONTENT_W - colw) if right else MARGIN
        top = Inches(2.4) + Inches(0.62) * row
        text(s, left + colw - Inches(0.5), top, Inches(0.5), Inches(0.35), "%02d" % (i + 1), size=14, color=TEAL, bold=True)
        text(s, left, top, colw - Inches(0.62), Inches(0.35), sec["title_ar"], size=15, color=INK)

    # section slides ---------------------------------------------------------
    for i, sec in enumerate(sections, start=1):
        spec = specs[sec["id"]]
        s = _blank(prs)
        text(s, MARGIN, Inches(0.58), CONTENT_W, Inches(0.35),
             "%s  ·  القسم %d من %d" % (ordinals[i - 1], i, len(sections)), size=12, color=TEAL, bold=True)
        text(s, MARGIN, Inches(0.95), CONTENT_W, Inches(0.75), sec["title_ar"], size=28, bold=True, spacing=1.05)
        rule(s, MARGIN + CONTENT_W - Inches(1.5), Inches(1.78), Inches(1.5), TEAL, Emu(19050))

        # bullets: right column, short lines, one idea each
        slides.bullets(s, MARGIN + CONTENT_W - TEXT_W, TOP + Inches(0.12), TEXT_W, BODY_H,
                       spec["bullets"], size=17, gap=16)

        # visual: left panel, sand card, native objects only
        card(s, MARGIN, TOP, PANEL_W, BODY_H, fill=SAND)
        vtitle = (spec["visual"].get("title") or "").strip()
        if vtitle:
            text(s, MARGIN + Inches(0.28), TOP + Inches(0.18), PANEL_W - Inches(0.56), Inches(0.35),
                 vtitle, size=12.5, color=TEAL, bold=True)
        inner = (MARGIN + Inches(0.28), TOP + Inches(0.62), PANEL_W - Inches(0.56), BODY_H - Inches(0.86))
        if not slides.render(s, spec["visual"], inner):
            text(s, inner[0], inner[1], inner[2], inner[3], "لا يوجد رسم لهذه الشريحة", size=12, color=INK2)

        # notes carry the depth and the evidence trail
        note = [spec.get("notes", "").strip(), "", "الحقائق الموثقة:"]
        for c in claims.get(sec["id"], []):
            note.append("- %s\n  المصدر: %s\n  الاقتباس: %s" % (
                c["claim_ar"], sources[c["source_id"]]["title"], c["quote"]))
        s.notes_slide.notes_text_frame.text = "\n".join(note)

        rule(s, MARGIN, Inches(6.85), CONTENT_W)
        text(s, MARGIN, Inches(6.95), Inches(8.0), Inches(0.3), brief["topic"], size=10, color=INK2)
        text(s, W - MARGIN - Inches(1.2), Inches(6.95), Inches(1.2), Inches(0.3),
             "%d / %d" % (i + 2, total), size=10, color=INK2, align=slides.PP_ALIGN.LEFT)

    # sources ----------------------------------------------------------------
    s = _blank(prs)
    text(s, MARGIN, Inches(0.66), CONTENT_W, Inches(0.4), "المراجع", size=13, color=TEAL, bold=True)
    text(s, MARGIN, Inches(1.0), CONTENT_W, Inches(0.7), "المصادر", size=30, bold=True)
    rule(s, MARGIN, Inches(1.78), CONTENT_W)
    y = Inches(2.05)
    for i, (sid, src) in enumerate(sources.items(), start=1):
        text(s, MARGIN + CONTENT_W - Inches(0.4), y, Inches(0.4), Inches(0.3), "[%d]" % i, size=10.5, color=TEAL, bold=True)
        author = src.get("authors") or ""
        head = (author + ". " if author else "") + src["title"]
        text(s, MARGIN, y, CONTENT_W - Inches(0.5), Inches(0.3), head, size=10.5, color=INK)
        text(s, MARGIN, y + Inches(0.22), CONTENT_W - Inches(0.5), Inches(0.24), src["url"],
             size=8, color=INK2, align=slides.PP_ALIGN.LEFT, rtl_on=False)
        y = y + Inches(0.62)

    # closing ----------------------------------------------------------------
    s = _blank(prs)
    band = s.shapes.add_shape(1, 0, H - Inches(0.22), W, Inches(0.22))
    band.fill.solid(); band.fill.fore_color.rgb = TEAL
    band.line.fill.background(); band.shadow.inherit = False
    text(s, MARGIN, Inches(2.7), CONTENT_W, Inches(0.9), "شكرًا لحسن استماعكم", size=36, bold=True)
    text(s, MARGIN, Inches(3.75), CONTENT_W, Inches(0.5), "أسئلتكم مرحّب بها", size=18, color=INK2)
    text(s, MARGIN, Inches(5.6), CONTENT_W, Inches(0.4),
         "%s  ·  %s" % (brief.get("student", ""), brief.get("group", "")), size=13, color=INK2)

    prs.save(path)
    return {"slides": len(prs.slides._sldIdLst), "path": path}
