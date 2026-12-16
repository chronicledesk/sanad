"""Critique a chosen set of sections and print the verdicts.

  python3 critic_step.py s3 s4 s5 s7 s8
"""
import json
import sys

import run as runner

BRIEF = "briefs/acl_rehab.json"


def main():
    ids = [a for a in sys.argv[1:] if not a.startswith("-")]
    brief = json.load(open(BRIEF, encoding="utf-8"))
    st = json.load(open(runner.STATE, encoding="utf-8"))
    run = runner.make_run(brief, runner.load_sources(), st.get("provider"), st)
    secs = [s for s in run.plan["sections"] if not ids or s["id"] in ids]
    v = run._critic(secs, run.plan["rubric"])
    for s in v.get("sections", []):
        print(s["id"], s.get("verdict"), s.get("scores"), "| blockers:", s.get("blockers"))
    print("deck:", v.get("deck_verdict"))
    st["critic_latest"] = v
    runner.collect(run, st)
    runner.save_state(st)


if __name__ == "__main__":
    main()
