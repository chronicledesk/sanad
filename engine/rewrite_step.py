"""One rewrite step: rebuild the given section specs with their critic blockers quoted.

  python3 rewrite_step.py s2 s3 s4
"""
import json
import sys

import engine
import run as runner

BRIEF = "briefs/acl_rehab.json"


def main():
    ids = [a for a in sys.argv[1:] if not a.startswith("-")]
    brief = json.load(open(BRIEF, encoding="utf-8"))
    st = json.load(open(runner.STATE, encoding="utf-8"))
    run = runner.make_run(brief, runner.load_sources(), st.get("provider"), st)
    by_id = {s["id"]: s for s in st["verdict1"]["sections"]}
    rejected = [by_id[i] for i in ids if i in by_id]
    fixed = engine.redesign(run, rejected)
    print("redesigned:", fixed, "of", [r["id"] for r in rejected])
    st["specs"] = run.specs
    st["redesigned"] = sorted(set(st.get("redesigned") or []) | set(fixed))
    st["llm_calls"].extend(__import__("providers").LOG)
    __import__("providers").LOG.clear()
    runner.save_state(st)


if __name__ == "__main__":
    main()
