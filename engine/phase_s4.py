"""Build the s4 slide as the phase table itself: one row per postoperative phase with
its window and its restrictions, taken from the protocol text.

  python3 phase_s4.py
"""
import json
import re

import checks
import engine
import providers
import run as runner

BRIEF = "briefs/acl_rehab.json"
SRC = "triservice"


def phases():
    text = open("sources/triservice-protocol.md", encoding="utf-8").read()
    out = []
    for m in re.finditer(r"PHASE (\d)[^\n]*?Generally\s*([0-9\-– ]+\s*(?:Weeks|Months)[^\n]*)", text):
        n = int(m.group(1))
        window = " ".join(m.group(2).split())
        block = text[m.end():m.end() + 1400]
        prec = re.search(r"PRECAUTIONS:(.*?)(?:CRUTCHES:|BRACE:|WOUND:|REHABILITATION:|FOLLOW-UP:)", block, re.S)
        goals = re.search(r"GOALS:(.*?)PRECAUTIONS:", block, re.S)
        clean = lambda s: " ".join((s or "").replace("-", " ").split())[:260]
        out.append({"n": n, "window": window, "precautions": clean(prec.group(1) if prec else ""),
                    "goals": clean(goals.group(1) if goals else "")})
    return out


def main():
    ph = phases()
    print("phases parsed:", [(p["n"], p["window"]) for p in ph])
    brief = json.load(open(BRIEF, encoding="utf-8"))
    st = json.load(open(runner.STATE, encoding="utf-8"))
    run = runner.make_run(brief, runner.load_sources(), st.get("provider"), st)
    digest = "\n".join("PHASE %d | %s\nPRECAUTIONS: %s\nGOALS: %s" %
                       (p["n"], p["window"], p["precautions"], p["goals"]) for p in ph)
    prompt = f"""حوّل جدول المراحل هذا إلى صفوف عربية لشريحة عرض تقديمي طبي.

{digest}

أرجع JSON فقط:
{{"rows":[{{"phase":1,"window_ar":"0-2 أسبوع","restriction_ar":"دعامة دائمة وممنوع الجري والسلسلة المفتوحة","quote":"جملة إنجليزية منسوخة حرفيًا من PRECAUTIONS أو GOALS لهذه المرحلة"}}]}}
قواعد:
- صف لكل مرحلة من المراحل الخمس، window_ar فيه أرقام النافذة كما وردت.
- restriction_ar حتى 40 حرفًا: أهم قيدين أو ثلاثة في تلك المرحلة، بلا حشو.
- criterion_ar حتى 40 حرفًا: هدف المرحلة أو معيار الانتقال بينها، بالأرقام كما وردت في GOALS.
- quote منسوخ حرفيًا من نص المرحلة (8 كلمات على الأقل) ويثبت القيد المذكور.
- كل الأرقام في window_ar أو restriction_ar لازم تكون موجودة في quote أو في عنوان المرحلة."""
    data = providers.parse_json(run.ask("phase-table", prompt, max_tokens=1600, temperature=0.2))
    rows_raw = list(data.get("rows") or [])
    for attempt in range(2):                     # retry only the phases that failed verification
        have = {int(r.get("phase") or 0) for r in rows_raw
                if checks.quote_supported((r.get("quote") or "").strip(),
                                          " ".join(run.sources[SRC]["text"].split()))}
        missing = [p for p in ph if p["n"] not in have]
        if not missing:
            break
        for p in missing:
            ask = f"""مرحلة واحدة من بروتوكول تأهيل. اكتب صفًا عربيًا واحدًا لها.
PHASE {p['n']} | {p['window']}
PRECAUTIONS: {p['precautions']}
GOALS: {p['goals']}

أرجع JSON فقط: {{"phase":{p['n']},"window_ar":"...","restriction_ar":"حتى 42 حرفًا","quote":"جملة منسوخة حرفيًا من النص أعلاه، 8 كلمات على الأقل"}}"""
            try:
                one = providers.parse_json(run.ask("phase-table", ask, max_tokens=500, temperature=0.2))
                one["phase"] = p["n"]
                rows_raw = [r for r in rows_raw if int(r.get("phase") or 0) != p["n"]] + [one]
            except Exception as exc:  # noqa: BLE001
                print("retry failed for phase", p["n"], exc)
    win_ar = {"الأولى": "0-2 أسبوع", "الثانية": "2-6 أسابيع", "الثالثة": "6-12 أسبوع",
              "الرابعة": "3-6 أشهر", "الخامسة": "9 أشهر"}
    order = ["الأولى", "الثانية", "الثالثة", "الرابعة", "الخامسة"]
    rows, claims, bad = [], [], []
    src_text = " ".join(run.sources[SRC]["text"].split())
    for r in rows_raw:
        n = int(r.get("phase") or 0)
        p = next((x for x in ph if x["n"] == n), None)
        if not p:
            bad.append(r)
            continue
        quote = (r.get("quote") or "").strip()
        if not checks.quote_supported(quote, src_text):
            bad.append({"phase": n, "why": "quote not verbatim"})
            continue
        window = " ".join(str(r.get("window_ar") or "").split())
        restriction = " ".join(str(r.get("restriction_ar") or "").split())
        criterion = " ".join(str(r.get("criterion_ar") or "").split())
        nums = checks.numbers(window) | checks.numbers(restriction) | checks.numbers(criterion)
        phase_text = " ".join((p["window"] + " " + p["precautions"] + " " + p["goals"]).split())
        extra = nums - checks.numbers(quote) - checks.numbers(phase_text)
        if extra:
            bad.append({"phase": n, "why": "numbers not in quote: %s" % sorted(extra)})
            continue
        label = ["الأولى", "الثانية", "الثالثة", "الرابعة", "الخامسة"][n - 1]
        rows.append([label, win_ar.get(label, window[:18]),
                     engine._clip(restriction, 40), engine._clip(criterion, 40)])
        claims.append({"claim_ar": "المرحلة %d (%s): %s — %s" % (n, window, restriction, criterion),
                       "source_id": SRC, "quote": quote, "kind": "phase"})
    rows.sort(key=lambda r: order.index(r[0]))
    print("rows built:", len(rows), "rejected:", bad)
    for r in rows:
        print("  |", " | ".join(r))
    if len(rows) < 3:
        print("too few verified rows, leaving the slide as it is")
        return 1
    spec = st["specs"]["s4"]
    spec["visual"] = {"type": "table", "title": "المراحل والقيود في كل نافذة زمنية",
                      "headers": ["المرحلة", "النافذة", "أهم القيود", "معيار الانتقال"], "rows": rows}
    st["specs"]["s4"] = spec
    keep = [c for c in st["claims"]["s4"] if c.get("kind") != "phase"]
    st["claims"]["s4"] = claims + keep
    st.setdefault("phase_rows", {})["s4"] = rows
    st["llm_calls"].extend(providers.LOG)
    providers.LOG.clear()
    runner.save_state(st)
    print("s4 phase table installed with", len(rows), "rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
