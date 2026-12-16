"""Rebuild a section's table from short server-side labels: one row per criterion,
a label the reader can scan and the threshold that goes with it.

  python3 table_labels.py s6
"""
import json
import re
import sys

import checks
import engine
import providers
import run as runner

BRIEF = "briefs/acl_rehab.json"


def main():
    sid = sys.argv[1]
    brief = json.load(open(BRIEF, encoding="utf-8"))
    st = json.load(open(runner.STATE, encoding="utf-8"))
    run = runner.make_run(brief, runner.load_sources(), st.get("provider"), st)
    claims = st["claims"][sid]
    listing = "\n".join("- [%s] %s" % (c["source_id"], c["claim_ar"]) for c in claims)
    prompt = f"""لشريحة «{sid}» اكتب صفوف جدول قصيرة من الحقائق التالية.

{listing}

أرجع JSON فقط:
{{"rows":[{{"label":"تماثل قوة الرباعية","limit":"90%","claim":"الحقيقة التي أخذت منها الصف"}}]}}
قواعد:
- من 2 إلى 5 صفوف، label من كلمتين إلى أربع (حتى 26 حرفًا) ويوصف المعيار لا الاختبار وحده.
- limit هو الحد أو النافذة كما وردت في الحقيقة، حتى 18 حرفًا، وفيه رقم دائمًا.
- claim منسوخ حرفيًا من إحدى الحقائق أعلاه.
- لا تكرر الحد نفسه في صفين إلا إذا كان المعيار مختلفًا فعلًا، واذكر اسم الاختبار في label."""
    data = providers.parse_json(run.ask("table-labels", prompt, max_tokens=1200, temperature=0.2))
    rows, bad = [], []
    texts = {c["claim_ar"] for c in claims}
    for r in data.get("rows") or []:
        label = " ".join(str(r.get("label") or "").split())
        limit = " ".join(str(r.get("limit") or "").split())
        claim = " ".join(str(r.get("claim") or "").split())
        if not label or not limit or not checks.numbers(limit):
            bad.append({"row": r, "why": "missing label/limit"})
            continue
        claim = re.sub(r"^\[[^\]]+\]\s*", "", claim)
        src = next((c for c in claims if claim and claim in c["claim_ar"]), None)
        if not src:
            bad.append({"row": r, "why": "claim not one of the verified facts"})
            continue
        nums = checks.numbers(limit) - checks.numbers(src["claim_ar"]) - checks.numbers(src["quote"])
        if nums:
            bad.append({"row": r, "why": "numbers not in claim: %s" % sorted(nums)})
            continue
        rows.append([engine._clip(label, 26), engine._clip(limit, 18)])
    print("rows:", len(rows), "rejected:", bad)
    for r in rows:
        print("  |", r[0], "|", r[1])
    if len(rows) < 2:
        print("too few rows, leaving the slide as it is")
        return 1
    spec = st["specs"][sid]
    spec["visual"] = {"type": "table", "title": spec["visual"].get("title") or "المعايير والحدود",
                      "headers": ["المعيار", "الحد"], "rows": rows}
    st["specs"][sid] = spec
    st.setdefault("phase_rows", {})[sid] = rows
    st["llm_calls"].extend(providers.LOG)
    providers.LOG.clear()
    runner.save_state(st)
    print("installed rows for", sid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
