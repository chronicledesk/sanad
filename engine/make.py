"""One brief in, one finished deck out.

    python3 make.py "rehabilitation after total hip replacement, 10-12 slides, English"
    python3 make.py --file briefs/hip.json
    python3 make.py --status

No flags are needed and nothing else has to be set up. The gate runs itself: a deck
is only written when the review and the layout gate both pass. If a run cannot reach
the bar, this prints one plain sentence saying what failed and writes no file.

Running the same command again continues an unfinished run instead of starting over.
"""
import argparse
import datetime
import json
import os
import re
import sys
import time

import checks
import engine
import preflight
import providers
import render_engine
import run as runner
import gather

OUT = "out"
STATE_DIR = OUT
# A run must never be killed mid-stage. The ceiling is shorter than the runner's limit and
# every step announces its expected cost, so the run stops at a stage boundary and the next
# invocation continues from the saved checkpoint (main 2026-12-14 12:49).
BUDGET = float(os.environ.get("AE_BUDGET", "1380"))  # seconds; 0 = run to the end
# measured on the free tier: a plan or a section design is about a minute, a two-vote
# review of one section about two
COST = {"brief": 30, "plan": 90, "sources": 100, "material": 60, "phases": 5,
        "design": 90, "review": 58, "rewrite": 60, "recheck": 58,
        "fallback": 5, "decide": 2, "assemble": 30, "render": 45}
# sections per call. One call per section cost a ten-section deck 42 provider calls, and a
# student's free tier cannot absorb that (main 2026-12-16 13:54).
MATERIAL_BATCH = int(os.environ.get("AE_BATCH", "4"))
DESIGN_BATCH = int(os.environ.get("AE_DESIGN_BATCH", "3"))
REVIEW_BATCH = int(os.environ.get("AE_CRITIC_BATCH", "4"))
T0 = time.time()

# A deck made for a demo carries a neutral placeholder, never the owner's real name: his
# name goes on a deck only when he has asked for that deck (main 2026-12-12 14:28).
# Empty when nothing was asked for: the renderer drops an empty value, so a deck made
# without a name simply has no name line. It used to default to the literal "Student Name",
# which then shipped on slide 1 of a real deck (2026-12-19).
STUDENT = os.environ.get("AE_STUDENT", "").strip()
GROUP = os.environ.get("AE_GROUP", "")

PLAIN = {
    "TYPE_FLOOR": "text that is too small to read",
    "TEXT_COLLISION": "two blocks of text overlapping",
    "TEXT_OVERFLOW": "text running out of its box",
    "WORD_BREAK": "a word wider than its column",
    "BELOW_FLOOR": "text running past the bottom of the slide",
    "DEAD_SPACE": "a slide that stops halfway down",
    "IMAGE_CREDIT": "a picture with no licence line",
    "SLIDE_SOURCE_LINE": "a slide with no source line",
    "BIDI_RANGE": "a number range that reads backwards",
}


def slug(text, n=32):
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s[:n].strip("-") or "deck")


def save(st):
    os.makedirs(STATE_DIR, exist_ok=True)
    path = os.path.join(STATE_DIR, "make-%s.json" % st["id"])
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(st, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return path


def load(deck_id):
    path = os.path.join(STATE_DIR, "make-%s.json" % deck_id)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return None


# --------------------------------------------------------------------- brief
def brief_from_text(text):
    """A brief the engine can run, from one sentence the student typed."""
    ar = bool(re.search(r"[\u0600-\u06FF]", text))
    lang = "ar" if ar else "en"
    today = datetime.date.today().strftime("%B %Y")
    example = ('{"course": "Physical Therapy - Musculoskeletal Rehabilitation", '
               '"topic": "Rehabilitation after total hip replacement", '
               '"slide_range": [10, 12]}' if not ar else
               '{"course": "العلاج الطبيعي - التأهيل الحركي", '
               '"topic": "إعادة التأهيل بعد استبدال مفصل الورك", "slide_range": [10, 12]}')
    prompt = f"""Turn the student's sentence into a brief for a university presentation.

The student wrote:
\"\"\"{text}\"\"\"

Return JSON only, in this shape:
{example}

Rules:
- course: the subject the presentation belongs to, inferred from the sentence.
- topic: what the presentation is about, as a short noun phrase.
- slide_range: two numbers. Use what the sentence says; if it says nothing, use 10 to 12.
- Every value is in {"Arabic" if ar else "English"}; do not translate the topic into another language."""
    raw, last_error = "", ""
    for attempt in range(3):
        ask = prompt
        if attempt:
            # show the model what went wrong instead of asking the same question again: a
            # reply that stopped early or wrapped the object in prose is repaired this way
            ask = (prompt + "\n\n---\nThe reply below is not valid JSON (%s). Return one "
                   "complete JSON object and nothing else.\nLast characters of the reply:\n%s"
                   % (last_error, raw[-600:]))
        raw = providers.call([{"role": "user", "content": ask}], stage="brief",
                             max_tokens=providers.model_ceiling(800), temperature=0.2,
                             json_mode=True)
        try:
            data = providers.parse_json(raw)
        except Exception as exc:                            # noqa: BLE001
            last_error = str(exc)[:200]
            if attempt == 2:
                raise RuntimeError("brief stage: the reply was not valid JSON after three "
                                   "tries (%s). Tail: %s" % (last_error, (raw or "")[-200:]))
            continue
        try:
            lo, hi = data.get("slide_range") or [10, 12]
            lo, hi = int(lo), int(hi)
            if not (6 <= lo <= hi <= 30):
                lo, hi = 10, 12
            return {
                "id": slug(data.get("topic") or text) + ("-ar" if ar else "-en"),
                "course": data.get("course") or ("مقرر" if ar else "Coursework"),
                "topic": data.get("topic") or text[:90],
                "student": STUDENT,
                "group": GROUP,
                "date_line": today,
                "slide_range": [lo, hi],
                "language": lang,
                "raw_brief": text.strip(),
                "glossary_extra": [],
            }
        except Exception as exc:                            # noqa: BLE001
            last_error = "%s: %s" % (type(exc).__name__, str(exc)[:160])
            if attempt == 2:
                raise RuntimeError("brief stage: %s. Tail: %s" % (last_error, (raw or "")[-200:]))
    raise RuntimeError("brief stage: no usable reply (%s)" % last_error)


def brief_from_payload(payload):
    """A brief the engine can run without a model call, when the caller already has one.

    Sanad holds course, topic and slide count as fields, so spending a call to read them back
    out of a sentence is a call the run does not need (main 2026-12-16 13:54).

    Returns None when the payload is just a sentence, and the caller falls back to
    brief_from_text. The student name is never taken from the payload: a deck made for a demo
    carries the neutral placeholder, and the owner's name goes on a deck only when he asked for
    that deck (main 2026-12-12 14:28).
    """
    data = None
    text = ""
    if isinstance(payload, dict):
        data = payload
        text = str(payload.get("raw_brief") or payload.get("brief") or payload.get("topic") or "")
    elif isinstance(payload, str):
        text = payload
        stripped = payload.strip()
        if stripped.startswith("{"):
            try:
                parsed = json.loads(stripped)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict) and parsed.get("topic"):
                data = parsed
    if not data or not str(data.get("topic") or "").strip():
        return None
    topic = str(data["topic"]).strip()
    ar = (str(data.get("language") or "").lower().startswith("ar")
          or bool(re.search(r"[\u0600-\u06FF]", topic)))
    lo, hi = data.get("slide_range") or [10, 12]
    try:
        lo, hi = int(lo), int(hi)
    except (TypeError, ValueError):
        lo, hi = 10, 12
    if not (6 <= lo <= hi <= 30):
        lo, hi = 10, 12
    return {
        "id": slug(topic) + ("-ar" if ar else "-en"),
        "course": str(data.get("course") or ("مقرر" if ar else "Coursework")),
        "topic": topic,
        "student": STUDENT,
        "group": str(data.get("group") or GROUP),
        "date_line": str(data.get("date_line") or datetime.date.today().strftime("%B %Y")),
        "slide_range": [lo, hi],
        "language": "ar" if ar else "en",
        "raw_brief": (text or topic).strip(),
        "glossary_extra": list(data.get("glossary_extra") or []),
    }


# --------------------------------------------------------------------- steps
def _ids(step):
    """The section ids a batched step carries (a bare id is still accepted)."""
    if len(step) < 2:
        return []
    value = step[1]
    return list(value) if isinstance(value, (list, tuple)) else [value]


def next_step(st):
    """The next thing to do, carrying several sections per call where one call can hold them."""
    if not st.get("brief"):
        return ("brief",)
    if not st.get("plan"):
        return ("plan",)
    if not st.get("sources_ok"):
        return ("sources",)
    secs = st["plan"]["sections"]
    todo = [s["id"] for s in secs
            if len((st.get("claims") or {}).get(s["id"]) or []) < 2
            and s["id"] not in (st.get("ungrounded") or [])]
    if todo:
        return ("material", todo[:MATERIAL_BATCH])
    if not st.get("phases_done"):
        return ("phases",)
    todo = [s["id"] for s in secs
            if s["id"] not in (st.get("specs") or {})
            and (st.get("design_tries") or {}).get(s["id"], 0) < 2]
    if todo:
        return ("design", todo[:DESIGN_BATCH])
    if any(s["id"] not in (st.get("specs") or {}) for s in secs):
        return ("fallback",)
    todo = [s["id"] for s in secs if s["id"] not in (st.get("verdicts") or {})]
    if todo:
        return ("review", todo[:REVIEW_BATCH])
    todo = [sid for sid in (st.get("redesigned") or []) if sid not in (st.get("rechecked") or {})]
    if todo:
        return ("recheck", todo[:REVIEW_BATCH])
    # one rewrite per section, then stop: a critic that rejects the same slide twice is telling
    # us about the critic as much as the slide, and each rewrite is a call and a recheck pair
    # out of a 10,000-neuron day (main, 2026-12-14 13:39; budget 2026-12-17)
    for s in secs:
        sid = s["id"]
        got = (st.get("rechecked") or {}).get(sid) or (st.get("verdicts") or {}).get(sid) or {}
        if got.get("verdict") != "accept" and (st.get("rewrite_tries") or {}).get(sid, 0) < 1:
            return ("rewrite", sid)
    if not st.get("review"):
        return ("decide",)
    if not st["review"].get("passed"):
        return None
    if not st.get("deck"):
        return ("assemble",)
    if not st.get("rendered"):
        return ("render",)
    return None


def run_step(step, st, sources, brief):
    kind = step[0]
    checks.LANG = brief.get("language") or "ar"
    run = runner.make_run(brief, sources, st.get("provider", "free"), st)
    run.on_progress = lambda: save(st)

    if kind == "brief":
        st["brief"] = brief
        return

    if kind == "sources":
        # anchored to OUT, which the module sets to an absolute per-run directory: a relative
        # folder here is written against the service's CWD, which the host does not control
        folder = os.path.join(OUT, "sources_%s" % st["id"])
        manifest = gather.fetch_for(st["plan"], folder, want=5, topic=brief.get("topic") or "")
        st["sources_dir"] = folder
        st["sources_ok"] = bool(manifest) and len(manifest) >= 3
        st["sources_report"] = gather.LAST_REPORT
        if not st["sources_ok"]:
            # "sources stage failed: sources" cost two live runs: the reason now says how many
            # hits each source returned, how many texts were pulled and why the rest were
            # thrown away (main 2026-12-17 11:20)
            raise RuntimeError(gather.describe())
        return

    if kind == "plan":
        run.stage_plan()
        runner.collect(run, st)
        return

    if kind == "material":
        sids = _ids(step)
        os.environ["AE_ONLY"] = ",".join(sids)
        try:
            run.stage_material()
        finally:
            os.environ.pop("AE_ONLY", None)
        runner.collect(run, st)
        for sid in sids:
            if len((st.get("claims") or {}).get(sid) or []) < 2:
                # a section the sources cannot support is dropped from the plan, not written
                # from thin air: a refusal a student cannot act on is a failure (main 2026-12-12)
                st.setdefault("ungrounded", []).append(sid)
                secs = [x for x in st["plan"]["sections"] if x["id"] != sid]
                if len(secs) >= 6:
                    st["plan"]["sections"] = secs
                    st.setdefault("dropped", []).append(sid)
        return

    if kind == "phases":
        engine.stage_phases(run)
        runner.collect(run, st)
        st["phases_done"] = True
        return

    if kind == "design":
        sids = _ids(step)
        os.environ["AE_ONLY"] = ",".join(sids)
        try:
            # one pass per step: the step itself is the retry, and a second loop inside it is
            # how 51 design calls happened for eight slides (2026-12-18)
            engine.stage_design(run, batch=DESIGN_BATCH, rounds=1, inner_retry=False)
        finally:
            os.environ.pop("AE_ONLY", None)
        runner.collect(run, st)
        for sid in sids:
            if sid not in (st.get("specs") or {}):
                tries = st.setdefault("design_tries", {})
                tries[sid] = tries.get(sid, 0) + 1
        return

    if kind == "review":
        sids = _ids(step)
        secs = [s for s in st["plan"]["sections"] if s["id"] in sids]
        run.specs = st.get("specs") or {}
        v = run.critic_all(secs, votes=2)
        for got in (v.get("sections") or []):
            st.setdefault("verdicts", {})[got["id"]] = got
        st.setdefault("critic_notes", []).extend(v.get("notes") or [])
        return

    if kind == "rewrite":
        sid = step[1]
        run.specs = st.get("specs") or {}
        v = (st.get("rechecked") or {}).get(sid) or (st.get("verdicts") or {}).get(sid) or {}
        tries = st.setdefault("rewrite_tries", {})
        tries[sid] = tries.get(sid, 0) + 1
        fixed = engine.redesign(run, [{"id": sid, "blockers": v.get("blockers") or []}])
        st["redesigned"] = sorted(set((st.get("redesigned") or []) + fixed))
        st["rewrite_rounds"] = (st.get("rewrite_rounds") or 0) + 1
        runner.collect(run, st)
        return

    if kind == "recheck":
        sids = _ids(step)
        secs = [s for s in st["plan"]["sections"] if s["id"] in sids]
        run.specs = st.get("specs") or {}
        v = run.critic_all(secs, votes=2)
        for got in (v.get("sections") or []):
            st.setdefault("rechecked", {})[got["id"]] = got
        return

    if kind == "fallback":
        # the writer could not build a slide the content checks accept: use the deterministic
        # slide built only from verified claims, flagged in its notes for human review
        for sec in st["plan"]["sections"]:
            if sec["id"] in (st.get("specs") or {}):
                continue
            spec = engine.fallback_spec(run, sec)
            if spec:
                st.setdefault("specs", {})[sec["id"]] = spec
                st.setdefault("fallback_sections", []).append(sec["id"])
        return

    if kind == "decide":
        # the verdict is only final once every rebuilt section has been reviewed again
        if any(sid not in (st.get("rechecked") or {}) for sid in (st.get("redesigned") or [])):
            return
        secs = []
        for s in st["plan"]["sections"]:
            got = (st.get("rechecked") or {}).get(s["id"]) or (st.get("verdicts") or {}).get(s["id"]) or {}
            secs.append({"id": s["id"], "verdict": got.get("verdict") or "reject",
                         "scores": got.get("scores") or {}, "blockers": got.get("blockers") or []})
        tries = st.get("rewrite_tries") or {}
        # a section that has used both its rewrites and still fails is marked, not hidden:
        # the deck ships with the critic's exact complaint attached to that slide
        flagged = {x["id"]: {"blockers": x["blockers"], "tries": tries.get(x["id"], 0)}
                   for x in secs if x["verdict"] != "accept" and tries.get(x["id"], 0) >= 2}
        for sid, info in flagged.items():
            spec = (st.get("specs") or {}).get(sid)
            if spec is not None:
                note = "ملاحظة مراجعة: هذه الشريحة لم تجتز المراجعة بعد محاولتين. " +                        " | ".join(info["blockers"] or ["لم يذكر الناقد سببًا"])
                spec["notes"] = ((spec.get("notes") or "").rstrip() + "\n\n" + note).strip()
                spec["flagged"] = True
        st["flagged"] = flagged
        passed = all(x["verdict"] == "accept" for x in secs if x["id"] not in flagged)
        st["review"] = {"passed": passed, "sections": secs, "flagged": sorted(flagged),
                        "rejected": [x["id"] for x in secs if x["verdict"] != "accept"]}
        return

    if kind == "assemble":
        path = os.path.join(OUT, "%s.pptx" % st["id"])
        os.makedirs(OUT, exist_ok=True)
        info = render_engine.build(st["plan"], st["specs"], brief, sources,
                                   st.get("claims") or {}, path)
        st["deck"] = info
        return

    if kind == "render":
        pdf, pngs = runner.render(st["deck"]["path"], os.path.join(OUT, "qa"))
        st["deck"]["pdf"] = pdf
        st["deck"]["previews"] = pngs
        st["rendered"] = True
        return

    raise RuntimeError("unknown step %r" % (kind,))


# ------------------------------------------------------------------- message
STAGE_NAME = {"brief": "reading the brief", "plan": "planning the slides",
              "sources": "finding sources", "material": "gathering verified facts",
              "phases": "reading phase windows", "design": "designing a slide",
              "review": "the review", "rewrite": "rebuilding a slide",
              "recheck": "re-reviewing a rebuilt slide", "decide": "the review verdict",
              "assemble": "building the file", "render": "rendering the PDF"}


def plain_reason(st):
    deck = st.get("deck") or {}
    if deck.get("refused"):
        codes = deck.get("codes") or {}
        first = next(iter((deck.get("issues") or [])), {})
        what = PLAIN.get(first.get("code"), "a layout problem")
        where = first.get("slide")
        return "the layout check refused it: %s%s (%d issue%s)." % (
            what, " on slide %d" % where if where else "", sum(codes.values()) or 1,
            "" if sum(codes.values()) == 1 else "s")
    missing = [s for s in (st.get("plan") or {}).get("sections", [])
               if s["id"] not in (st.get("specs") or {})]
    if missing:
        return ("no slide for \"%s\" met the engine's own content rules after three tries; "
                "nothing was written." % missing[0]["title_ar"])
    review = st.get("review") or {}
    for sec in review.get("sections") or []:
        if sec.get("verdict") != "accept":
            title = next((s["title_ar"] for s in st["plan"]["sections"] if s["id"] == sec["id"]), sec["id"])
            blocker = (sec.get("blockers") or ["it did not meet the rubric"])[0]
            return "section \"%s\" did not pass the review: %s" % (title, blocker.rstrip("."))
    stage = (st.get("failed_at") or {}).get("stage")
    where = " (stopped at %s)" % STAGE_NAME.get(stage, stage) if stage else ""
    return "the run could not reach the bar%s." % where


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("brief_text", nargs="*", help="the brief, in your own words")
    ap.add_argument("--file", help="a brief JSON file instead of a sentence")
    ap.add_argument("--status", action="store_true", help="show unfinished runs")
    args = ap.parse_args()

    if args.status:
        rows = [f for f in sorted(os.listdir(STATE_DIR)) if f.startswith("make-")] \
            if os.path.isdir(STATE_DIR) else []
        if not rows:
            print("Nothing running.")
        for f in rows:
            st = json.load(open(os.path.join(STATE_DIR, f), encoding="utf-8"))
            done = bool(st.get("rendered"))
            print("%-28s %s" % (st["id"], "finished: %s" % (st.get("deck") or {}).get("path")
                                if done else "unfinished (run the same command again to continue)"))
        return 0

    if args.file:
        with open(args.file, encoding="utf-8") as fh:
            brief = json.load(fh)
        st = load(brief["id"]) or {"id": brief["id"], "provider": os.environ.get("AE_PROVIDER", "free")}
    elif args.brief_text:
        text = " ".join(args.brief_text).strip()
        st = None
        if os.path.isdir(STATE_DIR):
            for f in sorted(os.listdir(STATE_DIR)):
                if not f.startswith("make-"):
                    continue
                cand = json.load(open(os.path.join(STATE_DIR, f), encoding="utf-8"))
                if (cand.get("brief") or {}).get("raw_brief") == text:
                    st = cand
                    break
        if st is None:
            st = {"id": None, "provider": os.environ.get("AE_PROVIDER", "free")}
            brief = brief_from_text(text)
            st["id"] = brief["id"]
            st["brief"] = brief
            save(st)
        brief = st["brief"]
    else:
        ap.error("give the brief as a sentence, or --file, or --status")

    st.setdefault("id", brief["id"])
    for key in ("stages", "llm_calls", "timings", "holes"):
        st.setdefault(key, [] if key != "timings" else {})
    brief = st.get("brief") or brief
    st["brief"] = brief

    if st.get("rendered") and (st.get("deck") or {}).get("path"):
        deck = st["deck"]
        print("Already built: %s (%d slides). PDF: %s. Delete %s to build it again."
              % (deck["path"], deck["slides"], deck.get("pdf") or "-",
                 os.path.join(STATE_DIR, "make-%s.json" % st["id"])))
        return 0

    st["_calls_at_start"] = len(st.get("llm_calls") or [])
    sources = {}
    if st.get("sources_ok"):
        sources = runner.load_sources(st["sources_dir"])

    while True:
        step = next_step(st)
        if step is None:
            break
        spent = time.time() - T0
        if BUDGET and spent + COST.get(step[0], 60) > BUDGET:
            save(st)
            done = [k for k in ("plan", "sources_ok", "specs", "review", "deck") if st.get(k)]
            print("Stopped at a stage boundary after %.0f minutes (%s done). Run the same "
                  "command again and it continues from here." % (spent / 60.0, ", ".join(done) or "nothing"))
            return 3
        try:
            run_step(step, st, sources, brief)
        except providers.LLMError:
            save(st)
            # the free tier allows 100 replies a day per IP and says so plainly; a student
            # needs to know that, not "try again in a few minutes" (2026-12-12 14:50)
            out_of_quota = any("FREE_LIMIT" in str(r.get("error") or "") or "402" in str(r.get("error") or "")
                               for r in providers.LOG)
            if out_of_quota:
                print("Not built today. The free writing service has used its 100 replies for "
                      "this machine; it resets at 00:00 UTC (02:00 your time). Your work is saved: "
                      "run the same command after the reset and it continues where it stopped.")
                return 6
            print("Not built. The writing service did not answer in time; run the same "
                  "command again in a few minutes and it will continue.")
            return 4
        except RuntimeError as exc:
            save(st)
            if str(exc).startswith("sources"):
                print("Not built. No usable open-access sources were found for this topic; "
                      "try a more specific topic sentence.")
                return 5
            raise
        # the quota stops the run only when no call has been made since it was hit: a
        # step that makes no calls (a fallback slide) must not re-trigger it
        last = (list(st.get("llm_calls") or []) or [{}])[-1]
        calls_now = len(st.get("llm_calls") or [])
        if "FREE_LIMIT" in str(last.get("error") or "") and calls_now > st.get("_calls_at_start", 0):
            save(st)
            print("Not built today. The free writing service has used its 100 replies for "
                  "this machine; it resets at 00:00 UTC (02:00 your time). Your work is saved: "
                  "run the same command after the reset and it continues where it stopped.")
            return 6
        if step[0] == "sources" and st.get("sources_ok"):
            sources = runner.load_sources(st["sources_dir"])
        save(st)

    minutes = (time.time() - T0) / 60.0
    if (st.get("deck") or {}).get("refused") or not (st.get("review") or {}).get("passed"):
        print("Not built: %s" % plain_reason(st))
        return 2

    deck = st["deck"]
    print("Done. %s (%d slides, %s). The review passed on every section with two "
          "reviews each, and the layout check found no issues. PDF: %s. This run took "
          "%.0f minutes."
          % (deck["path"], deck["slides"], "Arabic" if (brief.get("language") == "ar") else "English",
             deck.get("pdf") or "-", minutes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
