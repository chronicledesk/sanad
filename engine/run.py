"""Run the assignment engine stage by stage, persisting state between calls.

  python3 run.py --stage plan
  python3 run.py --stage material
  python3 run.py --stage write
  python3 run.py --stage proofread
  python3 run.py --stage inject      # optional: damage one section to prove the gate
  python3 run.py --stage review
  python3 run.py --stage assemble
  python3 run.py --stage all         # one process, may take several minutes
"""
import argparse
import json
import os
import subprocess
import sys
import time

import assemble
import preflight
import render_engine
import checks
import engine
import providers

STATE = "out/state.json"


def load_sources(folder="sources"):
    manifest = json.load(open(os.path.join(folder, "manifest.json"), encoding="utf-8"))
    out = {}
    for m in manifest:
        with open(os.path.join(folder, m["file"]), encoding="utf-8") as fh:
            out[m["id"]] = {"title": m["title"], "url": m["url"], "text": fh.read()}
    return out


def empty_state(brief, provider):
    return {"brief": brief["id"], "provider": provider, "plan": None, "claims": {},
            "bodies": {}, "specs": {}, "stages": [], "llm_calls": [], "timings": {}, "review": None, "deck": None}


def load_state(brief, provider):
    if os.path.exists(STATE):
        try:
            st = json.load(open(STATE, encoding="utf-8"))
            if st.get("brief") == brief["id"] and st.get("provider") == provider:
                return st
        except json.JSONDecodeError:
            pass
    return empty_state(brief, provider)


def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def make_run(brief, sources, provider, st):
    run = engine.Run(brief, sources, provider=provider)
    run.plan = st.get("plan")
    if run.plan and brief.get("glossary_extra"):
        run.plan["glossary"] = sorted(set(run.plan["glossary"]) | set(brief["glossary_extra"]))
    run.claims = st.get("claims") or {}
    run.bodies = st.get("bodies") or {}
    run.phase_rows = st.get("phase_rows") or {}
    run.specs = st.get("specs") or {}
    run.on_progress = lambda: (st.update({"plan": run.plan, "claims": run.claims,
                                          "bodies": run.bodies, "specs": run.specs}), save_state(st))
    return run


def collect(run, st):
    """Move the run's log and provider log into the persisted state."""
    st["plan"] = run.plan
    st["claims"] = run.claims
    st["bodies"] = run.bodies
    st["specs"] = getattr(run, "specs", {}) or {}
    if getattr(run, "holes", None) is not None:
        st["holes"] = run.holes
    st["stages"].extend(run.log)
    # the provider log is kept: the module counts a run's calls from it, and clearing it here
    # made that count, and the call cap built on it, read zero after the first step
    # (2026-12-16: a live run reached 42 calls with a cap of 40 in force)
    mark = int(st.get("_log_mark") or 0)
    st["llm_calls"].extend(providers.LOG[mark:])
    st["_log_mark"] = len(providers.LOG)


def render(pptx_path, outdir):
    os.makedirs(outdir, exist_ok=True)
    # stale previews from an earlier deck would end up in this deck's contact sheet
    for f in os.listdir(outdir):
        if f.startswith("slide") and f.endswith(".png"):
            os.remove(os.path.join(outdir, f))
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", outdir, pptx_path],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
    pdf = os.path.join(outdir, os.path.splitext(os.path.basename(pptx_path))[0] + ".pdf")
    subprocess.run(["pdftoppm", "-r", "110", "-png", pdf, os.path.join(outdir, "slide")],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
    return pdf, sorted(os.path.join(outdir, f) for f in os.listdir(outdir)
                       if f.startswith("slide") and f.endswith(".png"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brief", default="briefs/acl_rehab.json")
    ap.add_argument("--provider", default=None)
    ap.add_argument("--stage", default="all")
    ap.add_argument("--inject", action="store_true")
    ap.add_argument("--out", default="out")
    ap.add_argument("--sources", default="sources")
    ap.add_argument("--state", default=None)
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--slice", default="", help="a or b: half the sections for a critic pass")
    ap.add_argument("--all-sections", action="store_true", help="review2 re-critiques every section")
    ap.add_argument("--force", action="store_true", help="re-run a stage that already has results")
    args = ap.parse_args()

    brief = json.load(open(args.brief, encoding="utf-8"))
    checks.LANG = (brief.get("language") or "ar")
    global STATE
    STATE = args.state or os.path.join(args.out, "state-%s.json" % brief["id"])
    sources = load_sources(args.sources)
    provider = args.provider or os.environ.get("AE_PROVIDER", "free")
    st = load_state(brief, provider)
    stages = ["plan", "material", "design", "review1", "rewrite", "review2", "assemble"] \
        if args.stage == "all" else [args.stage]

    for stage in stages:
        t0 = time.time()
        run = make_run(brief, sources, provider, st)

        if stage in ("review1", "review2") and run.plan:
            for sec in run.plan["sections"]:
                if sec["id"] not in (run.specs or {}):
                    spec = engine.fallback_spec(run, sec)
                    if spec:
                        run.specs[sec["id"]] = spec
                        st.setdefault("fallback_sections", []).append(sec["id"])
        if stage == "plan":
            if st.get("plan") and not args.force:
                print("plan: already done")
                continue
            run.stage_plan()
        elif stage == "material":
            run.stage_material()
        elif stage == "write":
            run.stage_write()
        elif stage == "specifics":
            engine.stage_specifics(run)
        elif stage == "phases":
            engine.stage_phases(run)
        elif stage == "design":
            engine.stage_design(run)
        elif stage == "proofread":
            run.stage_proofread()
        elif stage == "inject":
            target = run.plan["sections"][2]["id"]
            run.bodies[target] = ("أولاً: أسباب الإصابة:\n"
                                  "- نسبة الإصابة بتزيد 47% عند اللاعبين وده رقم من غير مصدر —\n"
                                  "- Injury happens because of pivoting and landing.\n"
                                  "- الرباط بيتأثر بالحركات اللفّية المفاجئة.")
            run.say("inject", "تم إتلاف الشريحة %s عن قصد لاختبار بوابة المراجعة" % target)
            st["injected_bad_section"] = target
        elif stage == "review1":
            secs = run.plan["sections"]
            if args.slice == "a":
                secs = secs[:4]
            elif args.slice == "b":
                secs = secs[4:]
            # a critic call is slow on the free tier, so the slices can be split further:
            # AE_SECTIONS names the ids this call reviews, AE_PART names the saved part
            only = {x.strip() for x in os.environ.get("AE_SECTIONS", "").split(",") if x.strip()}
            if only:
                secs = [s for s in secs if s["id"] in only]
            part = os.environ.get("AE_PART") or args.slice or "all"
            v = run._critic(secs, run.plan["rubric"])
            parts = st.get("verdict1_parts") or {}
            parts[part] = v
            st["verdict1_parts"] = parts
            merged = {"sections": [], "deck_verdict": "accept", "notes": []}
            for k in list(parts):
                if k in parts:
                    merged["sections"].extend(parts[k].get("sections") or [])
                    merged["notes"].extend(parts[k].get("notes") or [])
                    if parts[k].get("deck_verdict") != "accept":
                        merged["deck_verdict"] = "reject"
            st["verdict1"] = merged if len(merged["sections"]) >= len(run.plan["sections"]) else None
            v = merged
            print(json.dumps({"scores": {s["id"]: s.get("scores") for s in v.get("sections", [])},
                              "blockers": {s["id"]: s.get("blockers") for s in v.get("sections", []) if s.get("blockers")},
                              "verdicts": {s["id"]: s.get("verdict") for s in v.get("sections", [])},
                              "deck": v.get("deck_verdict"), "notes": v.get("notes")}, ensure_ascii=False, indent=1))
        elif stage == "rewrite":
            skip = {x.strip() for x in os.environ.get("SKIP_SECTIONS", "").split(",") if x.strip()}
            rej = [r for r in engine.judge(run, st["verdict1"]) if r["id"] not in skip]
            fixed = engine.redesign(run, rej)
            st["redesigned"] = fixed
            print("redesigned:", fixed, "of", [r["id"] for r in rej])
        elif stage == "review2":
            redone = list(run.plan["sections"]) if args.all_sections else \
                [s for s in run.plan["sections"] if s["id"] in st.get("redesigned", [])]
            v2 = run.critic_all(redone) if redone else {"sections": [], "deck_verdict": "accept", "notes": []}
            merged = {"sections": [], "deck_verdict": "accept", "notes": list(st["verdict1"].get("notes") or [])}
            v1_by = {s["id"]: s for s in st["verdict1"].get("sections", [])}
            v2_by = {s["id"]: s for s in v2.get("sections", [])}
            for sec in run.plan["sections"]:
                merged["sections"].append(v2_by.get(sec["id"]) or v1_by.get(sec["id"]) or {"id": sec["id"], "verdict": "reject", "blockers": ["لا حكم"]})
            # the deck verdict follows the merged sections. A first-round reject used to
            # outlive the sections it rejected, so a clean rewrite could never clear it.
            merged["deck_verdict"] = "accept" if all(
                s.get("verdict") == "accept" for s in merged["sections"]) else "reject"
            d = engine.decide(run, merged)
            st["review"] = {"passed": bool(d["passed"]), "rejected": list(d["rejected"]),
                            "deck_verdict": d.get("deck_verdict"),
                            "audit": [i if isinstance(i, str) else
                                      (i.get("code") if isinstance(i, dict) else str(i))
                                      for i in (d.get("audit") or [])],
                            "scores": d.get("scores"), "blockers": d.get("blockers"),
                            "notes": d.get("notes")}
            print(json.dumps(st["review"], ensure_ascii=False, indent=1))
        elif stage == "review":
            run.stage_review()
            st["review"] = {"passed": run._review["passed"],
                            "rejected": [r["id"] for r in run._review["rejected"]],
                            "rewritten": run._review["rewritten"],
                            "audit": [i["code"] for i in run._review["audit"]],
                            "deck_verdict": run._review["critic"].get("deck_verdict"),
                            "scores": {s["id"]: s.get("scores") for s in run._review["critic"].get("sections", [])},
                            "notes": run._review["critic"].get("notes")}
        elif stage == "assemble":
            if (not st.get("review") or not st["review"].get("passed")) and not args.force:
                print("assemble: review gate has not passed, refusing to build (use --force to build anyway)")
                collect(run, st); save_state(st)
                return 2
            st["reviewed"] = bool(st.get("review") and st["review"].get("passed"))
            missing = [s["id"] for s in run.plan["sections"] if s["id"] not in (run.specs or {})]
            if missing:
                print("assemble: fallback slides for %s" % missing)
                for sid in missing:
                    sec = next(s for s in run.plan["sections"] if s["id"] == sid)
                    spec = engine.fallback_spec(run, sec)
                    if spec:
                        run.specs[sid] = spec
                        st.setdefault("fallback_sections", []).append(sid)
            spine = checks.check_spine(run.plan["sections"], {k: json.dumps(v, ensure_ascii=False) for k, v in run.specs.items()})
            print("spine:", checks.spine_of(run.plan["sections"]), "issues:", [i["code"] for i in spine])
            os.makedirs(args.out, exist_ok=True)
            # the suffix follows the deck's language: an English deck is not "-ar"
            path = os.path.join(args.out, "%s-%s.pptx" % (brief["id"], brief.get("language") or "ar"))
            # the engine renderer builds, gates the built file, and refuses to emit a bad deck (R21)
            info = render_engine.build(run.plan, run.specs, brief, sources, run.claims, path)
            if info.get("refused"):
                st["deck"] = info
                collect(run, st)
                st["timings"][stage] = round(time.time() - t0, 1)
                save_state(st)
                print("assemble: no file emitted. Fix the layout, then re-run.")
                return 3
            info["preflight"] = "passed (0 issues)"
            if not args.no_render:
                pdf, pngs = render(path, os.path.join(args.out, "qa"))
                info["pdf"] = pdf
                info["previews"] = pngs
            st["deck"] = info
            print(json.dumps(info, ensure_ascii=False, indent=2))

        collect(run, st)
        st["timings"][stage] = round(time.time() - t0, 1)
        save_state(st)
        print("stage %s done in %.1fs" % (stage, time.time() - t0))

    if args.stage in ("all", "review", "assemble"):
        ok = [r for r in st["llm_calls"] if r.get("ok")]
        st["llm_summary"] = {
            "calls": len(st["llm_calls"]), "calls_ok": len(ok),
            "calls_failed": len(st["llm_calls"]) - len(ok),
            "prompt_tokens": sum(r["prompt_tokens"] for r in ok),
            "completion_tokens": sum(r["completion_tokens"] for r in ok),
            "paid_cost_usd_gemini_flash": round(sum(r["cost_usd"] for r in ok), 6),
            "sum_of_call_latency_s": round(sum(r["latency_s"] for r in st["llm_calls"]), 1),
        }
        save_state(st)
        print(json.dumps(st["llm_summary"], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
