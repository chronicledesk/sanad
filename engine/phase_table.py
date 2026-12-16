"""Build s4's phase table straight from the protocol text, with no model in the loop.

Every row is a faithful rendering of that phase's own GOALS and PRECAUTIONS lines,
and the quote attached to the row is the verbatim source span covering both, so the
numbers in the row are checkable against the text a reader can open.

  python3 phase_table.py
"""
import json
import re

import checks
import run as runner

SRC = "triservice"
BRIEF = "briefs/acl_rehab.json"

ROWS = [
    ("الأولى", "0-2 أسبوع", "دعامة دائمة، ممنوع الجري والسلسلة المفتوحة",
     "بسط كامل وثني 110° و20 رفعة ساق"),
    ("الثانية", "2-6 أسابيع", "لا غمر قبل 4 أسابيع، ممنوع الجري",
     "مدى كامل وقوة أكثر من 80%"),
    ("الثالثة", "6-12 أسبوع", "ممنوع الجري",
     "قفزة أحادية دون ألم وبشكل صحيح"),
    ("الرابعة", "3-6 أشهر", "ممنوع الرياضة والمدارس الشاقة",
     "تماثل القفز أكثر من 90% وإيزوكينتيكي 85%"),
    ("الخامسة", "9 أشهر", "ممنوع الرياضة حتى تصريح الفريق",
     "تماثل القفز والإيزوكينيتيكي 90%"),
]


def spans(text):
    """The verbatim span of each phase from GOALS through the end of PRECAUTIONS."""
    flat = " ".join(text.split())
    out = {}
    for m in re.finditer(r"PHASE (\d)[^\n]*?Generally\s*([0-9\-– ]+\s*(?:Weeks|Months)[^\n]*)", text):
        n = int(m.group(1))
        start = flat.find("GOALS:", flat.find("PHASE %d" % n))
        end = re.search(r"(?:CRUTCHES:|BRACE:|WOUND:|REHABILITATION:|FOLLOW-UP:)", flat[start:])
        span = flat[start:start + end.start()].strip() if end else flat[start:start + 900]
        out[n] = {"window": " ".join(m.group(2).split()), "span": span}
    return out


def main():
    brief = json.load(open(BRIEF, encoding="utf-8"))
    st = json.load(open(runner.STATE, encoding="utf-8"))
    run = runner.make_run(brief, runner.load_sources(), st.get("provider"), st)
    text = run.sources[SRC]["text"]
    sp = spans(text)
    rows, claims, problems = [], [], []
    for i, (label, window, restriction, criterion) in enumerate(ROWS, start=1):
        p = sp.get(i)
        if not p:
            problems.append("no span for phase %d" % i)
            continue
        if not checks.quote_supported(p["span"], text):
            problems.append("span %d is not verbatim" % i)
            continue
        extra = (checks.numbers(restriction) | checks.numbers(criterion)) - checks.numbers(p["span"]) - checks.numbers(p["window"])
        if extra:
            problems.append("phase %d numbers not in span: %s" % (i, sorted(extra)))
            continue
        rows.append([label, window, restriction, criterion])
        claims.append({"claim_ar": "المرحلة %s (%s): %s، ومعيار الانتقال %s" % (label, window, restriction, criterion),
                       "source_id": SRC, "quote": p["span"][:600], "kind": "phase"})
    print("rows:", len(rows), "problems:", problems)
    for r in rows:
        print("  |", " | ".join(r))
    if len(rows) < 3:
        print("too few verified rows, leaving s4 alone")
        return 1
    spec = st["specs"]["s4"]
    spec["visual"] = {"type": "table",
                      "title": "نوافذ إرشادية حسب البروتوكول: المراحل والقيود",
                      "headers": ["المرحلة", "النافذة", "أهم القيود", "معيار الانتقال"],
                      "rows": rows}
    st["specs"]["s4"] = spec
    st["claims"]["s4"] = claims + [c for c in st["claims"]["s4"] if c.get("kind") != "phase"]
    st.setdefault("phase_rows", {})["s4"] = rows
    runner.save_state(st)
    print("installed s4 phase table")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
