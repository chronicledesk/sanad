"""The budget model: reasoning ceilings, one retry, and a deadline that is planned.

    python3 qa/budget_model_test.py

On 2026-12-18 a run on gpt-oss-120b spent 72 calls and 1,790 seconds of an 1,800-second deadline
to produce zero slides. The stage split was design 51, material 18: a reasoning model spends most
of a ceiling thinking, so a 1,500-token design ceiling truncated every call and the retry doubled
its way into the same wall eight times.

These checks pin the three answers: a ceiling that covers reasoning plus answer per model, one
retry at a bigger ceiling and then that section is reported, and a run that cannot finish in its
deadline stopping early instead of arriving empty. Offline.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.chdir(ROOT)

import engine                                     # noqa: E402
import make                                       # noqa: E402
import providers                                  # noqa: E402
from sanad_engine import runner as module_runner  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print("%-4s %s%s" % ("ok" if ok else "FAIL", name, (" - " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def env(pairs):
    saved = {k: os.environ.get(k) for k in pairs}
    for k, v in pairs.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    return saved


def restore(saved):
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


# 1. which models think before they answer
saved = env({"AE_PROVIDER": "cloudflare", "AE_CF_MODEL": "@cf/openai/gpt-oss-120b",
             "AE_REASONING": None})
try:
    check("gpt-oss-120b is recognised as a reasoning model", providers.reasoning_model() is True,
          str(providers.reasoning_model()))
    check("its design ceiling covers reasoning plus answer",
          providers.model_ceiling(2000) >= 6000, str(providers.model_ceiling(2000)))
    os.environ["AE_CF_MODEL"] = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    check("llama is not, and keeps the plain ceiling",
          providers.reasoning_model() is False and providers.model_ceiling(2000) == 2000,
          "%s/%s" % (providers.reasoning_model(), providers.model_ceiling(2000)))
    os.environ["AE_REASONING"] = "1"
    check("AE_REASONING=1 overrides the name test", providers.reasoning_model() is True)
    os.environ["AE_CF_MODEL"] = "@cf/openai/gpt-oss-120b"
    os.environ["AE_REASONING"] = "0"
    check("AE_REASONING=0 overrides it the other way", providers.reasoning_model() is False)
    os.environ["AE_REASONING"] = "1"
    os.environ["AE_MAX_CEILING"] = "4000"
    check("the ceiling is capped by AE_MAX_CEILING",
          providers.model_ceiling(3000) == 4000, str(providers.model_ceiling(3000)))
finally:
    restore(saved)

# 2. the engine asks for the model's ceiling, not the answer's
class Capture:
    def __init__(self):
        self.max_tokens = []

    def __call__(self, messages, *, stage, section=None, max_tokens=1600, temperature=0.35,
                 provider=None, attempts=5, timeout=None, json_mode=False):
        self.max_tokens.append(max_tokens)
        providers.LOG.append({"stage": stage, "ok": True, "prompt_tokens": 1,
                              "completion_tokens": 1, "wait_s": 0.0})
        return '{"ok": 1}'


saved = env({"AE_PROVIDER": "cloudflare", "AE_CF_MODEL": "@cf/openai/gpt-oss-120b",
             "AE_REASONING": None, "AE_MAX_CEILING": None})
saved_call = providers.call
cap = Capture()
providers.call = cap
try:
    run = engine.Run({"language": "en", "course": "c", "topic": "t", "slide_range": [10, 12]}, {},
                     provider="cloudflare")
    run.ask("design", "x", max_tokens=engine.DESIGN_TOKENS)
    run.ask("review", "x", max_tokens=engine.CRITIC_TOKENS)
finally:
    providers.call = saved_call
    restore(saved)
    providers.LOG.clear()
check("a reasoning model gets the scaled design ceiling",
      cap.max_tokens and cap.max_tokens[0] >= 6000, str(cap.max_tokens))

# 3. a truncation costs one retry at a bigger ceiling, never eight
class Truncating:
    def __init__(self):
        self.calls = []

    def __call__(self, messages, *, stage, section=None, max_tokens=1600, temperature=0.35,
                 provider=None, attempts=5, timeout=None, json_mode=False):
        self.calls.append(max_tokens)
        providers.LOG.append({"stage": stage, "ok": False, "prompt_tokens": 0,
                              "completion_tokens": 0, "wait_s": 0.0, "error": "TRUNCATED"})
        raise providers.LLMError("TRUNCATED: hit the ceiling twice")


saved = env({"AE_ALLOW_GRADING_KEY": "1", "AE_GROQ_MODEL": "gpt-oss-120b",
             "GROQ_API_KEY": "k", "AE_REASONING": None})
saved_call = providers.call
tr = Truncating()
providers.call = tr
brief = {"id": "budget-test", "topic": "t", "language": "en", "slide_range": [10, 12],
         "course": "c"}
state = {"id": "budget-test", "provider": "groq", "brief": brief, "sources_ok": True,
         "plan": {"sections": [{"id": "s1", "title_ar": "t", "goal": "g", "must_cover": ["a", "b"],
                                "keywords_en": ["x"]}], "glossary": []},
         "claims": {"s1": [{"claim_ar": "a", "source_id": "x", "quote": "q"},
                           {"claim_ar": "b", "source_id": "y", "quote": "q"}]},
         "phases_done": True,
         "stages": [], "llm_calls": [], "timings": [], "holes": []}
try:
    for _ in range(4):
        step = make.next_step(state)
        if step is None or step[0] != "design":
            break
        try:
            make.run_step(step, state, {}, brief)
        except Exception:                              # noqa: BLE001
            pass
finally:
    providers.call = saved_call
    restore(saved)
    providers.LOG.clear()
check("a section that keeps truncating is tried twice, then reported",
      len(tr.calls) <= 2 and (state.get("design_tries") or {}).get("s1") == 2,
      "calls=%d tries=%r" % (len(tr.calls), state.get("design_tries")))
check("after that the pipeline stops asking for that slide",
      make.next_step(state)[0] in ("fallback",), str(make.next_step(state)))

# 4. a run that cannot finish inside its deadline stops early and says so
if not os.path.exists(os.path.join(ROOT, "out", "make-deck-ar.json")):
    print("SKIP the deadline forecast check: it needs the replayed deck, which is a working copy")
else:
    from callcount_test import Replayer, STATE
    import json
    state_fixture = json.load(open(STATE, encoding="utf-8"))
    replayer = Replayer(state_fixture)
    inner = replayer.__call__

    def slow(*args, **kwargs):
        time.sleep(0.5)
        return inner(*args, **kwargs)

    import gather
    import shutil

    def fake_fetch(plan, folder, want=5, topic=""):
        os.makedirs(folder, exist_ok=True)
        for name in os.listdir(os.path.join(ROOT, "sources_deck-ar")):
            shutil.copy2(os.path.join(ROOT, "sources_deck-ar", name), os.path.join(folder, name))
        with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as fh:
            return json.load(fh)

    saved_call, saved_fetch = providers.call, gather.fetch_for
    providers.call = slow
    gather.fetch_for = fake_fetch
    try:
        b = state_fixture["brief"]
        payload = {"course": b["course"], "topic": b["topic"], "slide_range": b["slide_range"],
                   "language": b["language"], "raw_brief": b["raw_brief"]}
        started = time.time()
        result = module_runner.generate(
            payload, key_provider=lambda n: {"cloudflare": "t", "cloudflare_model":
                                             "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
                                             "cloudflare_account_id": "acct"}.get(n),
            max_calls=200, deadline_s=4)
        took = time.time() - started
    finally:
        providers.call = saved_call
        gather.fetch_for = saved_fetch
        providers.LOG.clear()
    check("the run stops before its deadline instead of arriving empty",
          result["ok"] is False and took < 4 + 2.5, "took=%.1fs ok=%r" % (took, result["ok"]))
    check("the reason says it was the forecast",
          "forecast" in result["reason"], result["reason"][:200])
    check("the status carries the budget it planned with",
          result.get("budget", {}).get("seconds_per_call") and
          result["budget"].get("calls", 0) >= 4, str(result.get("budget")))

print()
print("PASS" if not FAILS else "FAIL (%d): %s" % (len(FAILS), ", ".join(FAILS)))
sys.exit(0 if not FAILS else 1)
