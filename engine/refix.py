"""Deterministic re-pass over the saved slide specs: server rebuilds table rows from
verified metric claims, and no chart survives without claim-level numbers.

  python3 refix.py          # report only
  python3 refix.py --save   # write back into out/state.json
"""
import json
import sys

import engine
import run as runner

BRIEF = "briefs/acl_rehab.json"


def main():
    brief = json.load(open(BRIEF, encoding="utf-8"))
    st = json.load(open(runner.STATE, encoding="utf-8"))
    sources = runner.load_sources()
    run = runner.make_run(brief, sources, st.get("provider"), st)
    changed = {}
    for sec in run.plan["sections"]:
        sid = sec["id"]
        spec = run.specs.get(sid)
        if not spec:
            print("%s: no spec" % sid)
            continue
        before = json.dumps(spec.get("visual"), ensure_ascii=False)
        spec = engine.normalise_spec(run, sec, spec)
        spec, note = engine.enforce_chart_grounding(run, sec, spec)
        after = json.dumps(spec.get("visual"), ensure_ascii=False)
        if note:
            print("%s: %s" % (sid, note["detail"]))
        if before != after:
            changed[sid] = True
        v = spec["visual"]
        print("\n== %s | %s | %s" % (sid, sec["title_ar"], v.get("type")))
        if v.get("type") == "table":
            print("   headers: %s" % v.get("headers"))
            for r in v.get("rows") or []:
                print("   | %s | %s |" % (r[0], r[1]))
        elif v.get("type") == "list":
            for it in v.get("items") or []:
                print("   - %s" % it.get("label"))
        else:
            print("   %s" % after[:300])
        run.specs[sid] = spec
    if "--save" in sys.argv:
        st["specs"] = run.specs
        runner.save_state(st)
        print("\nsaved; changed: %s" % sorted(changed))


if __name__ == "__main__":
    main()
