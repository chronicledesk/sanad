"""How many provider calls one deck costs, measured, with the model stubbed out.

The engine's own state machine decides the count, so the count is measured here rather than
argued: `providers.call` is replaced by a replayer that answers each stage from a deck a real
run already produced (`out/make-deck-ar.json`), and `gather.fetch_for` copies that run's
sources instead of touching the network. Everything else - next_step, run_step, the engine's
batching, the content gate, assembly - runs for real.

    python3 qa/callcount_test.py

It prints the calls per stage and the total, once for a structured brief and once for a
sentence brief. No key, no network, no spend.
"""
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import gather                     # noqa: E402
import make                       # noqa: E402
import providers                  # noqa: E402
import run as runner              # noqa: E402
from sanad_engine import runner as module_runner   # noqa: E402

STATE = os.path.join(ROOT, "out", "make-deck-ar.json")
SOURCES = os.path.join(ROOT, "sources_deck-ar")


class Replayer:
    """Answers each stage from a finished run, and records the call like the real client."""

    def __init__(self, state):
        self.brief = state["brief"]
        self.plan = state["plan"]
        self.claims = state["claims"]
        self.specs = state["specs"]
        self.sections = [s["id"] for s in self.plan["sections"]]
        self.calls = []

    def __call__(self, messages, *, stage, section=None, max_tokens=1600, temperature=0.35,
                 provider=None, attempts=5, timeout=180, json_mode=False):
        prompt = "\n".join(m.get("content") or "" for m in messages)
        self.calls.append(stage)
        providers.LOG.append({"stage": stage, "ok": True, "prompt_tokens": 100,
                              "completion_tokens": 50, "wait_s": 0.0,
                              "provider": provider or "stub"})
        if stage == "brief":
            b = self.brief
            return json.dumps({"course": b["course"], "topic": b["topic"],
                               "slide_range": b["slide_range"]}, ensure_ascii=False)
        if stage == "plan":
            return json.dumps(self.plan, ensure_ascii=False)
        if stage == "material":
            wanted = [sid for sid in self.sections if re.search(r"\b%s\b" % sid, prompt)] or self.sections
            return json.dumps({"sections": [{"id": sid, "claims": self.claims.get(sid) or []}
                                            for sid in wanted]}, ensure_ascii=False)
        if stage in ("design", "rewrite"):
            wanted = [sid for sid in self.sections if re.search(r"\b%s\b" % sid, prompt)]
            if not wanted:
                wanted = [sid for sid in self.sections if sid in self.specs][:1]
            return json.dumps({"slides": [self.specs[sid] for sid in wanted if sid in self.specs]},
                              ensure_ascii=False)
        if stage == "review":
            return json.dumps({"sections": [{"id": sid, "scores": {"c1": 9}, "blockers": [],
                                             "verdict": "accept"} for sid in self.sections],
                               "deck_verdict": "accept", "notes": []}, ensure_ascii=False)
        raise AssertionError("stage %r has no replayed answer" % stage)


def run_once(brief_payload, state):
    replayer = Replayer(state)
    saved = providers.call, gather.fetch_for
    providers.call = replayer

    def fake_fetch(plan, folder, want=5, topic=""):
        os.makedirs(folder, exist_ok=True)
        for name in os.listdir(SOURCES):
            shutil.copy2(os.path.join(SOURCES, name), os.path.join(folder, name))
        with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as fh:
            return json.load(fh)

    gather.fetch_for = fake_fetch
    try:
        result = module_runner.generate(
            brief_payload,
            key_provider=lambda name: {"gemini": "test-key",
                                       "gemini_model": "gemini-3.8-flash"}.get(name),
            max_calls=200, deadline_s=600, keep_workdir=False)
    finally:
        providers.call, gather.fetch_for = saved
        providers.LOG.clear()
    return result, replayer


def main():
    if not os.path.exists(STATE) or not os.path.isdir(SOURCES):
        print("SKIP: the replayed deck (%s) and its sources are a working copy, not part of the "
              "module archive; run this where a finished run exists." % STATE)
        return 0
    state = json.load(open(STATE, encoding="utf-8"))
    b = state["brief"]
    structured = {"course": b["course"], "topic": b["topic"], "slide_range": b["slide_range"],
                  "language": b["language"], "raw_brief": b["raw_brief"],
                  "glossary_extra": b.get("glossary_extra") or []}
    rows = []
    for label, payload in (("structured brief", structured),
                           ("sentence brief", b["raw_brief"])):
        result, replayer = run_once(payload, state)
        rows.append((label, result, replayer))
        print("%-16s ok=%s slides=%s review=%s calls=%d %s" % (
            label, result["ok"], result["slides"],
            (result.get("review") or {}).get("passed"), result["calls"],
            json.dumps(result.get("by_stage"), ensure_ascii=False)))
        print("%-16s reason: %s" % ("", result["reason"]))
    bad = 0
    for label, result, replayer in rows:
        if not result["ok"]:
            print("FAIL %s: no deck (%s)" % (label, result["reason"]))
            bad += 1
        if result["calls"] != len(replayer.calls):
            print("FAIL %s: counted %d calls, stub saw %d" % (label, result["calls"], len(replayer.calls)))
            bad += 1
    structured_calls = rows[0][1]["calls"]
    sentence_calls = rows[1][1]["calls"]
    if sentence_calls != structured_calls + 1:
        print("FAIL: a sentence brief should cost exactly one call more (%d vs %d)"
              % (sentence_calls, structured_calls))
        bad += 1
    sections = len(state["plan"]["sections"])
    per_section = structured_calls / float(sections)
    print("\n%d sections: %d calls (%.2f per section)" % (sections, structured_calls, per_section))
    print("ten sections would be about %d calls" % round(per_section * 10))
    print("PASS" if not bad else "FAIL (%d)" % bad)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
