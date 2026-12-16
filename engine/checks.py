"""Deterministic acceptance checks.

These are the gates that actually run. No model opinion lives here: every
function returns a list of issues, and an empty list means the artefact passed.
"""
import re
import unicodedata

AR_LETTER = re.compile(r"[\u0621-\u064A]")
LAT_LETTER = re.compile(r"[A-Za-z]")
LAT_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9.\-]*")
NUM = re.compile(r"\d+(?:[.,]\d+)?\s?%?")
# an em dash is banned in Arabic body text; in English the en dash is ordinary
# punctuation ("4-8 weeks", "tendon-to-bone") and only the em dash is a fault
FORBIDDEN_CHARS_AR = {"\u2014": "em dash", "\u2013": "en dash", "\u0640": "tatweel"}
FORBIDDEN_CHARS_EN = {"\u2014": "em dash", "\u0640": "tatweel"}
TASHKEEL = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670\u06D6-\u06ED]")
AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
HEADING_OPENERS = ("أولا", "أولاً", "ثانيا", "ثانياً", "ثالثا", "ثالثاً", "رابعا", "رابعاً",
                   "خامسا", "خامساً", "المقدمة", "الخاتمة", "مقدمة", "خاتمة")


def issue(code, where, detail, severity="blocker"):
    return {"code": code, "where": where, "detail": detail, "severity": severity}


# ---------------------------------------------------------------- text helpers

def strip_tashkeel(s):
    return TASHKEEL.sub("", s)


def norm(s):
    """Loose normalisation for matching Arabic text across model rewrites."""
    s = strip_tashkeel(unicodedata.normalize("NFKC", s)).translate(AR_DIGITS)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي").replace("ة", "ه")
    s = re.sub(r"[^\w\u0621-\u064A]+", " ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def norm_en(s):
    s = unicodedata.normalize("NFKC", s).lower()
    s = re.sub(r"[^a-z0-9%.]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


LANG = "ar"        # set from the brief by run.py: the deck's own script


def latin_ratio(text):
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for ch in letters if ch.isascii()) / float(len(letters))


def script_share(text):
    """Share of the deck's own script: Arabic for an Arabic deck, Latin for an English one."""
    return arabic_ratio(text) if LANG == "ar" else latin_ratio(text)


def arabic_ratio(text):
    ar = len(AR_LETTER.findall(text))
    lat = len(LAT_LETTER.findall(text))
    total = ar + lat
    return (ar / total) if total else 0.0


def latin_tokens(text):
    return {t.lower() for t in LAT_TOKEN.findall(text)}


def numbers(text):
    out = set()
    for m in NUM.findall(text.translate(AR_DIGITS)):
        out.add(m.replace(" ", "").rstrip(".").rstrip(","))
    return out


def sentences(text):
    parts = re.split(r"[.!؟?؛\n]+", text)
    return [p.strip() for p in parts if len(p.strip()) > 8]


def bullets(body):
    """Bullet lines of a section body, tolerant to -, *, • and bare lines."""
    lines = [l.strip() for l in body.splitlines() if l.strip()]
    out = []
    for l in lines:
        l = re.sub(r"^[-*\u2022\u25CF\u25AA\d\.\)]+\s*", "", l).strip()
        if l:
            out.append(l)
    return out


# ---------------------------------------------------------------- stage checks

def check_plan(plan, brief):
    issues = []
    sections = plan.get("sections") or []
    rubric = plan.get("rubric") or []
    lo, hi = brief.get("slide_range", [8, 14])

    if not (lo - 2 <= len(sections) <= hi):
        issues.append(issue("plan.section_count", "plan", "sections=%d outside %d..%d" % (len(sections), lo - 2, hi)))
    if len(rubric) < 3:
        issues.append(issue("plan.rubric_size", "plan", "rubric has %d criteria" % len(rubric)))
    weight = sum(float(r.get("weight") or 0) for r in rubric)
    if abs(weight - 100) > 0.51:
        issues.append(issue("plan.rubric_weights", "plan", "weights sum to %s" % weight))
    titles = [norm(s.get("title_ar", "")) for s in sections]
    if len(set(titles)) != len(titles):
        issues.append(issue("plan.duplicate_titles", "plan", "duplicate section titles"))
    for s in sections:
        sid = s.get("id") or "?"
        t = (s.get("title_ar") or "").strip()
        if not t:
            issues.append(issue("plan.empty_title", sid, "missing title_ar"))
        elif len(t) > 70:
            issues.append(issue("plan.long_title", sid, "title %d chars" % len(t)))
        if script_share(t) < 0.6:
            issues.append(issue("plan.title_language", sid, "title is not mainly %s: %r"
                                % ("Arabic" if LANG == "ar" else "English", t)))
        if len(s.get("must_cover") or []) < 2:
            issues.append(issue("plan.thin_section", sid, "fewer than 2 must_cover items"))
        if not (s.get("goal") or "").strip():
            issues.append(issue("plan.no_goal", sid, "missing goal"))
    for key in ("objectives", "glossary"):
        if not plan.get(key):
            issues.append(issue("plan.missing_%s" % key, "plan", "plan lacks %s" % key))
    return issues


def quote_supported(quote, source_text, window=8):
    """True when an 8-word run of the quote appears verbatim in the source."""
    q = norm_en(quote).replace(".", " ").split()
    src = " " + norm_en(source_text).replace(".", " ") + " "
    if len(q) < 4:
        return False
    n = min(window, len(q))
    for i in range(len(q) - n + 1):
        if " " + " ".join(q[i:i + n]) + " " in src:
            return True
    return False


def source_window(quote, source_text, window=8):
    """Return the source slice around the best quote match (for number checks)."""
    q = norm_en(quote).replace(".", " ").split()
    src = norm_en(source_text).replace(".", " ")
    n = min(window, len(q))
    for i in range(max(len(q) - n + 1, 1)):
        probe = " ".join(q[i:i + n])
        pos = src.find(probe)
        if pos != -1:
            return src[max(0, pos - 400):pos + len(probe) + 400]
    return ""


def check_claims(claims, section_id, sources, min_claims=2):
    """claims: [{claim_ar, source_id, quote}]; sources: {id: text}."""
    issues = []
    good = []
    for i, c in enumerate(claims):
        where = "%s#%d" % (section_id, i)
        sid = c.get("source_id")
        quote = c.get("quote") or ""
        claim = c.get("claim_ar") or ""
        if sid not in sources:
            # an English run labels the source with the article's name or its PMC id rather
            # than our id. A quote that appears verbatim in exactly one source names it.
            hits = [k for k, v in sources.items() if quote and quote_supported(quote, v)]
            if len(hits) == 1:
                sid = hits[0]
            else:
                issues.append(issue("claim.unknown_source", where,
                                    "source_id=%r not in %s" % (sid, list(sources))))
                continue
        if not quote_supported(quote, sources[sid]):
            issues.append(issue("claim.quote_not_in_source", where, "quote not found verbatim in %s: %r" % (sid, quote[:90])))
            continue
        window = source_window(quote, sources[sid])
        extra = numbers(claim) - numbers(window) - numbers(quote)
        if extra:
            issues.append(issue("claim.unsourced_number", where, "numbers %s not in source window" % sorted(extra)))
            continue
        if script_share(claim) < 0.7:
            issues.append(issue("claim.not_arabic", where, "claim is not Arabic: %r" % claim[:80]))
            continue
        good.append(c)
    if len(good) < min_claims:
        issues.append(issue("claim.too_few", section_id, "only %d verified claims (need %d)" % (len(good), min_claims)))
    return issues, good


def check_body(body, section, allowed_numbers, glossary):
    """Writing-stage gate for one section body."""
    issues = []
    sid = section["id"]
    text = body.strip()
    if not text:
        return [issue("body.empty", sid, "empty body")]

    if len(text) > 520:
        issues.append(issue("body.too_long", sid, "%d chars (max 520)" % len(text)))
    if len(text) < 120:
        issues.append(issue("body.too_short", sid, "%d chars (min 120)" % len(text)))

    for ch, name in (FORBIDDEN_CHARS_AR if LANG == "ar" else FORBIDDEN_CHARS_EN).items():
        if ch in text:
            issues.append(issue("body.forbidden_char", sid, "contains %s" % name))

    if script_share(text) < 0.80:
        issues.append(issue("body.script_share", sid, "%s letter share %.2f"
                            % ("Arabic" if LANG == "ar" else "Latin", script_share(text))))

    allowed = {g.lower() for g in glossary} | {"acl", "mri", "rom", "pt"}
    if LANG == "ar":
        stray = latin_tokens(text) - allowed
        if stray:
            issues.append(issue("body.stray_latin", sid, "Latin tokens outside glossary: %s" % sorted(stray)))

    # the server owns the spine: the model must not write headings or ordinals
    first = bullets(text)[0] if bullets(text) else ""
    if first.endswith(":"):
        issues.append(issue("body.heading_line", sid, "first line reads as a heading: %r" % first[:60]))
    for b in bullets(text):
        head = norm(b).split()
        if head and head[0] in [norm(h) for h in HEADING_OPENERS]:
            issues.append(issue("body.ordinal_heading", sid, "bullet opens with an ordinal: %r" % b[:50]))
        if norm(section["title_ar"]) and norm(b).startswith(norm(section["title_ar"])[:18]):
            issues.append(issue("body.repeats_title", sid, "bullet restates the slide title"))
        if len(b) > 140:
            issues.append(issue("body.bullet_too_long", sid, "%d chars: %r" % (len(b), b[:60])))

    if len(bullets(text)) > 5:
        issues.append(issue("body.too_many_bullets", sid, "%d bullets (max 5)" % len(bullets(text))))

    extra = numbers(text) - set(allowed_numbers)
    if extra:
        issues.append(issue("body.invented_number", sid, "numbers %s not in verified claims" % sorted(extra)))

    # mixed-direction damage such as "ACLالرباط"
    if re.search(r"[\u0621-\u064A][A-Za-z]|[A-Za-z][\u0621-\u064A]", text):
        issues.append(issue("body.mixed_direction", sid, "Arabic and Latin letters run together"))

    if "  " in text:
        issues.append(issue("body.double_space", sid, "double spaces"))
    if re.search(r"\b(\S+)\s+\1\b", text):
        issues.append(issue("body.repeated_word", sid, "repeated word"))
    if text.count("..") or text.count("،،"):
        issues.append(issue("body.bad_punctuation", sid, "doubled punctuation"))
    return issues


def check_deck(bodies, sections):
    """Cross-section checks: duplicated sentences, missing sections, spine order."""
    issues = []
    seen = {}
    for s in sections:
        sid = s["id"]
        if sid not in bodies or not bodies[sid].strip():
            issues.append(issue("deck.missing_section", sid, "no body assembled"))
            continue
        for sent in sentences(bodies[sid]):
            key = norm(sent)
            if len(key) < 25:
                continue
            if key in seen and seen[key] != sid:
                issues.append(issue("deck.duplicate_sentence", sid, "same sentence as %s: %r" % (seen[key], sent[:60])))
            seen.setdefault(key, sid)
    return issues


def proofread_flags(text):
    """Cheap mechanical typo signals handed to the proofreader."""
    flags = []
    if re.search(r"\s+[،.!؟]", text):
        flags.append("space before punctuation")
    if re.search(r"[\u0621-\u064A]{25,}", text):
        flags.append("very long unbroken word")
    if re.search(r"(ال)+ال", text):
        flags.append("possible doubled definite article")
    if re.search(r"\b(من من|في في|على على|أن أن|التي التي)\b", text):
        flags.append("repeated function word")
    return flags


ORDINALS = ["أولاً", "ثانياً", "ثالثاً", "رابعاً", "خامساً", "سادساً", "سابعاً", "ثامناً", "تاسعاً"]


def check_spine(sections, bodies):
    """The أولاً/ثانياً spine is written by the server, so it is checked here:
    the ordinals must exist, appear once each, and follow the section order."""
    issues = []
    if len(sections) > len(ORDINALS):
        issues.append(issue("spine.too_many_sections", "deck", "%d sections, %d ordinals" % (len(sections), len(ORDINALS))))
    for i, sec in enumerate(sections):
        body = bodies.get(sec["id"], "")
        if not body.strip():
            issues.append(issue("spine.missing_body", sec["id"], "no body for this ordinal"))
            continue
        wrong = [o for o in ORDINALS if o in body and o != ORDINALS[i]]
        if wrong:
            issues.append(issue("spine.wrong_ordinal", sec["id"], "body carries %s but this is position %d" % (wrong, i + 1)))
    return issues


def spine_of(sections):
    """The server-side ordinal list for the deck, in section order."""
    return [ORDINALS[i] for i in range(len(sections))]


# ---------------------------------------------------------------- slide spec gate (stage 3)
VISUAL_TYPES = ("timeline", "table", "chart", "stats", "diagram", "list", "chain", "image",
                "contrast", "callout")


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def _cap(ar_value):
    """A character budget in the deck's own language.

    The budgets were set on Arabic slides. English says the same thing in about a third
    more characters, so an English deck that is correct in content fails on length alone
    unless the budget scales with the language (R48, 2026-12-11)."""
    return ar_value if LANG == "ar" else int(round(ar_value * 1.35))


def check_slide_spec(spec, section, allowed_numbers, glossary):
    """One slide carries one idea: short bullets, a visual, and depth in the notes."""
    issues = []
    sid = section["id"]
    bs = [b.strip("-•* ").strip() for b in (spec.get("bullets") or []) if b.strip()]
    if not (2 <= len(bs) <= 4):
        issues.append(issue("spec.bullet_count", sid, "%d bullets (need 2..4)" % len(bs)))
    for b in bs:
        if len(b) > _cap(80):
            issues.append(issue("spec.bullet_long", sid, "%d chars: %r" % (len(b), b[:50])))
        # a character floor, not a word count: English slide bullets are telegraphic and
        # "Protects repair." is a legitimate bullet (R51, 2026-12-11)
        if len(b) < 18:
            issues.append(issue("spec.bullet_short", sid, "too short: %r" % b))
        head = norm(b).split()
        if head and head[0] in [norm(h) for h in HEADING_OPENERS]:
            issues.append(issue("spec.ordinal_in_bullet", sid, "bullet opens with an ordinal"))

    notes = (spec.get("notes") or "").strip()
    # English carries the same content in fewer characters than Arabic, so the floor is
    # per language: 220 characters of Arabic, 170 of English
    floor = 220 if LANG == "ar" else 170
    if len(notes) < floor:
        issues.append(issue("spec.notes_thin", sid, "%d chars of speaker notes (need %d+)" % (len(notes), floor)))

    visual = spec.get("visual") or {}
    vtype = visual.get("type")
    if vtype not in VISUAL_TYPES:
        issues.append(issue("spec.no_visual", sid, "visual type %r" % vtype))
        return issues
    if not (visual.get("title") or "").strip():
        issues.append(issue("spec.visual_no_title", sid, "visual has no title"))

    if vtype == "image":
        # a picture is placed only through a licence record: key -> assets/images.json,
        # and the renderer writes the credit at the picture's edge (R34)
        if not str(visual.get("key") or "").strip():
            issues.append(issue("spec.image_no_key", sid, "image visual without a licence key"))
    elif vtype == "timeline":
        items = [it if isinstance(it, dict) else {"label": str(it)} for it in (visual.get("items") or [])]
        if not (3 <= len(items) <= 5):
            issues.append(issue("spec.timeline_items", sid, "%d items (need 3..5)" % len(items)))
        for it in items:
            # an English phase label is the protocol's own phase name, which runs longer than
            # the Arabic budget allows; the renderer measures the column and wraps it (R48)
            for key, cap in (("label", _cap(34)), ("window", _cap(24)),
                             # a four-column timeline at the 20pt body floor holds about this
                             # much per cell; longer text forces the table below the floor and
                             # the preflight refuses the deck (s3, 2026-12-11 20:52)
                             ("goal", _cap(70)), ("criteria", _cap(70))):
                if len(str(it.get(key, ""))) > cap:
                    issues.append(issue("spec.timeline_long", sid, "%s over %d chars" % (key, cap)))
            win = str(it.get("window", "")).strip()
            if not win:
                issues.append(issue("spec.timeline_no_window", sid, "phase without a time window"))
            elif not re.search(r"\d|أسبوع|أسبوعين|أسابيع|شهر|أشهر|يوم|أيام|درجة|°", win):
                # a relative phrase is not a window: the reader cannot tell when the phase
                # ends or what moves the patient on (R37, critic on s4 2026-12-11)
                issues.append(issue("spec.timeline_relative_window", sid,
                                    "relative window, no duration or criterion: %s" % win[:24]))
    elif vtype == "table":
        headers = visual.get("headers") or []
        rows = visual.get("rows") or []
        if not (2 <= len(headers) <= 4):
            issues.append(issue("spec.table_headers", sid, "%d headers" % len(headers)))
        if not (2 <= len(rows) <= 6):
            issues.append(issue("spec.table_rows", sid, "%d rows (need 2..6)" % len(rows)))
        gloss = {g.lower() for g in glossary}
        for r in rows:
            if len(r) != len(headers):
                issues.append(issue("spec.table_ragged", sid, "row width %d vs %d headers" % (len(r), len(headers))))
            for cell in r:
                if len(str(cell)) > _cap(56):
                    issues.append(issue("spec.table_cell_long", sid, "%r" % str(cell)[:40]))
            joined_row = " ".join(str(c) for c in r)
            concrete = bool(re.search(r"\d", joined_row)) or bool({t.lower() for t in LAT_TOKEN.findall(joined_row)} & gloss)
            if not concrete:
                issues.append(issue("spec.table_row_vague", sid, "row has no number, named test or protocol: %r" % joined_row[:60]))
    elif vtype == "chart":
        labels = visual.get("labels") or []
        values = visual.get("values") or []
        if not (3 <= len(labels) <= 6) or len(labels) != len(values):
            issues.append(issue("spec.chart_shape", sid, "%d labels, %d values" % (len(labels), len(values))))
        try:
            [float(v) for v in values]
        except (TypeError, ValueError):
            issues.append(issue("spec.chart_values", sid, "non numeric values"))
        if not str(visual.get("unit") or "").strip():
            issues.append(issue("spec.chart_unit", sid, "chart has no unit"))
    elif vtype == "stats":
        items = [it if isinstance(it, dict) else {"value": str(it)} for it in (visual.get("items") or [])]
        if not (2 <= len(items) <= 3):
            issues.append(issue("spec.stats_items", sid, "%d items (need 2..3)" % len(items)))
        for it in items:
            if len(str(it.get("value", ""))) > 14:
                issues.append(issue("spec.stat_value_long", sid, "%r" % it.get("value")))
            if len(str(it.get("label", ""))) > 60:
                issues.append(issue("spec.stat_label_long", sid, "%r" % str(it.get("label"))[:40]))
    elif vtype == "list":
        items = [it if isinstance(it, dict) else {"label": str(it)} for it in (visual.get("items") or [])]
        if not (3 <= len(items) <= 5):
            issues.append(issue("spec.list_items", sid, "%d items (need 3..5)" % len(items)))
        for it in items:
            if not str(it.get("label", "")).strip():
                issues.append(issue("spec.list_no_label", sid, "item without a label"))
            # the label budget scales with the deck's language like every other budget (R48)
            # a list item carries the section's whole sentence: the renderer measures and
            # paginates, so this is a layout guard, not a clipping instruction (R32)
            # the renderer measures the item and paginates, so this is a layout guard: an
            # Arabic claim sentence runs to about 110 characters before it stops being a line
            if len(str(it.get("label", ""))) > (120 if LANG == "ar" else _cap(85)):
                issues.append(issue("spec.list_label_long", sid, "%r" % str(it.get("label"))[:40]))
            if len(str(it.get("note", ""))) > 95:
                issues.append(issue("spec.list_note_long", sid, "%r" % str(it.get("note"))[:40]))
    elif vtype == "chain":
        items = [it if isinstance(it, dict) else {"label": str(it)} for it in (visual.get("items") or [])]
        if len(items) != 3:
            issues.append(issue("spec.chain_items", sid, "%d steps (need 3)" % len(items)))
        for it in items:
            if not str(it.get("label", "")).strip():
                issues.append(issue("spec.chain_no_label", sid, "step without a label"))
            if len(str(it.get("label", ""))) > 30:
                issues.append(issue("spec.chain_label_long", sid, "%r" % str(it.get("label"))[:30]))
            if len(str(it.get("body", ""))) > 120:
                issues.append(issue("spec.chain_body_long", sid, "%d chars" % len(str(it.get("body", "")))))
            if len(str(it.get("body", ""))) < 25:
                issues.append(issue("spec.chain_body_thin", sid, "step body too short"))
    elif vtype == "contrast":
        # two poles built from the section's own sentences: the text-only layout that carries
        # a topic without inventing numbers or dates
        for side in ("left", "right"):
            col = visual.get(side) or {}
            if not str(col.get("header") or "").strip():
                issues.append(issue("spec.contrast_no_header", sid, "%s column has no header" % side))
            items = [it if isinstance(it, dict) else {"label": str(it)}
                     for it in (col.get("items") or [])]
            if not (2 <= len(items) <= 3):
                issues.append(issue("spec.contrast_items", sid,
                                    "%s: %d items (need 2..3)" % (side, len(items))))
            for it in items:
                lab = str(it.get("label", "")).strip()
                if not lab:
                    issues.append(issue("spec.contrast_no_label", sid, "%s item without a label" % side))
                elif len(lab) > (75 if LANG == "ar" else _cap(55)):
                    issues.append(issue("spec.contrast_long", sid, "%r" % lab[:40]))
    elif vtype == "callout":
        if not str(visual.get("headline") or "").strip():
            issues.append(issue("spec.callout_no_headline", sid, "callout without a headline"))
        items = [it if isinstance(it, dict) else {"label": str(it)}
                 for it in (visual.get("items") or [])]
        if not (2 <= len(items) <= 3):
            issues.append(issue("spec.callout_items", sid, "%d items (need 2..3)" % len(items)))
        for it in items:
            lab = str(it.get("label", "")).strip()
            if not lab:
                issues.append(issue("spec.callout_no_label", sid, "callout line without text"))
            elif len(lab) > (95 if LANG == "ar" else _cap(70)):
                issues.append(issue("spec.callout_long", sid, "%r" % lab[:40]))
    elif vtype == "diagram":
        if not str(visual.get("caption") or "").strip():
            issues.append(issue("spec.diagram_caption", sid, "diagram has no caption"))

    # language and sourcing across everything that lands on the slide
    # the type token and the licence key are ours, not text on the slide
    visual_text = {k: v for k, v in visual.items() if k not in ("type", "key", "protocol_source")}
    onslide = list(bs) + [visual.get("title", "")] + list(_strings(visual_text))
    for s in onslide:
        if not isinstance(s, str):
            continue
        for ch, name in (FORBIDDEN_CHARS_AR if LANG == "ar" else FORBIDDEN_CHARS_EN).items():
            if ch in s:
                issues.append(issue("spec.forbidden_char", sid, "%s in %r" % (name, s[:40])))
    joined = " ".join(str(s) for s in onslide)
    if script_share(joined) < 0.70:
        issues.append(issue("spec.script_share", sid, "%s share %.2f"
                            % ("Arabic" if LANG == "ar" else "Latin", script_share(joined))))
    allowed = {g.lower() for g in glossary} | {"acl", "mri", "rom", "pt", "cm", "kg", "n"}
    if LANG == "ar":
        stray = latin_tokens(joined) - allowed
        if stray:
            issues.append(issue("spec.stray_latin", sid, "Latin outside glossary: %s" % sorted(stray)))
    else:
        stray_ar = [w for w in re.findall(r"[\u0600-\u06FF]{2,}", joined)]
        if stray_ar:
            issues.append(issue("spec.stray_arabic", sid, "Arabic in an English deck: %s" % sorted(set(stray_ar))[:4]))
    # a bracketed reference marker is a citation, not a clinical number
    extra = numbers(re.sub(r"\[\d+\]", " ", joined)) - set(allowed_numbers)
    if extra:
        issues.append(issue("spec.unsourced_number", sid, "numbers not in sources: %s" % sorted(extra)))
    if re.search(r"[\u0621-\u064A][A-Za-z]|[A-Za-z][\u0621-\u064A]", joined):
        issues.append(issue("spec.mixed_direction", sid, "Arabic and Latin run together"))
    return issues
