"""The no-forced-JSON path, exercised the way a Workers AI model breaks.

    python3 qa/noforcejson_test.py

The host is moving the engine to @cf/openai/gpt-oss-120b, which has no switch that forces JSON,
and the repair pass is what carries that. These checks run the three ways a model without a
forced-JSON switch breaks a JSON stage, against the real provider code paths:

  1. a reply wrapped in prose and a markdown fence   -> parses, no repair call
  2. a reply that is not valid JSON                  -> one repair call, at twice the ceiling,
                                                        with the parser message and the tail
  3. a reply that used its whole ceiling (Workers AI reports no finish reason, so the usage is
     the only signal)                                -> retried as TRUNCATED at twice the ceiling

It also prints what a repair costs on the new model, in the units the free allocation is
measured in. Offline: the transport and the engine's own call are both replaced.
"""
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import engine                                    # noqa: E402
import providers                                 # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print("%-4s %s%s" % ("ok" if ok else "FAIL", name, (" - " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


CF_ENV = {"CF_API_TOKEN": "t", "CF_ACCOUNT_ID": "acct",
          "AE_CF_MODEL": "@cf/openai/gpt-oss-120b"}
# the cloudflare branch refuses to run without these, so the test supplies them itself
os.environ.update(CF_ENV)


def cf_reply(text, completion_tokens):
    return {"success": True, "errors": [], "messages": [],
            "result": {"response": text,
                       "usage": {"prompt_tokens": 900, "completion_tokens": completion_tokens}}}


def drive(replies, max_tokens=2000, json_mode=True):
    """Call providers.call against a scripted cloudflare response, capturing what was sent."""
    saved_post = providers._post
    queue = list(replies)
    seen = []

    def fake_post(url, payload, timeout=None, bearer=None):
        seen.append(payload)
        return queue.pop(0)

    providers._post = fake_post
    providers.LOG.clear()
    try:
        text = providers.call([{"role": "user", "content": "give JSON"}], stage="design",
                              provider="cloudflare", json_mode=json_mode, max_tokens=max_tokens)
        error = None
    except Exception as exc:                       # noqa: BLE001
        text, error = None, exc
    rows = [dict(r) for r in providers.LOG]
    providers.LOG.clear()
    providers._post = saved_post
    return text, error, seen, rows


# 1. prose and a fence: parse_json handles it, so no repair call is spent
fenced = 'Here is the slide:\n```json\n{"slides": [{"id": "s1"}]}\n```\nDone.'
text, error, seen, rows = drive([cf_reply(fenced, 40)])
parsed = providers.parse_json(text) if text else None
check("a fenced reply parses without a repair call",
      parsed == {"slides": [{"id": "s1"}]} and len(seen) == 1, "parsed=%r calls=%d" % (parsed, len(seen)))

# 2. a reply that used its whole ceiling is a truncation, even with no finish reason
text, error, seen, rows = drive([cf_reply('{"slides": [{"id": "s1"', 2000),
                                          cf_reply('{"slides": [{"id": "s1"}]}', 60)],
                                 max_tokens=2000)
check("a reply that used its ceiling is retried at twice the ceiling",
      text == '{"slides": [{"id": "s1"}]}' and len(seen) == 2
      and seen[1]["max_tokens"] == 4000,
      "calls=%d ceilings=%r err=%r" % (len(seen), [s.get("max_tokens") for s in seen], error))
check("the first row says TRUNCATED, not bad JSON",
      rows and "TRUNCATED" in str(rows[0].get("error")), str(rows[:1])[:200])

# 3. the repair pass itself: a broken reply goes back once, at twice the ceiling, with the tail
class Stub:
    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []
        self.max_tokens = []

    def __call__(self, messages, *, stage, section=None, max_tokens=1600, temperature=0.35,
                 provider=None, attempts=5, timeout=None, json_mode=False):
        self.prompts.append("\n".join(m["content"] for m in messages))
        self.max_tokens.append(max_tokens)
        providers.LOG.append({"stage": stage, "ok": True, "prompt_tokens": 900,
                              "completion_tokens": 300, "wait_s": 0.0})
        return self.replies.pop(0)


run = engine.Run({"language": "en", "course": "c", "topic": "t", "slide_range": [10, 12]}, {})
stub = Stub(['{"slides": [{"id": "s1", "bullets": [', '{"slides": [{"id": "s1"}]}'])
saved_call = providers.call
providers.call = stub
try:
    got = run.ask_json("design", "give me one slide", max_tokens=2000)
finally:
    providers.call = saved_call
    providers.LOG.clear()
check("a broken reply is repaired once", got == {"slides": [{"id": "s1"}]}, repr(got))
# the ceiling the engine asks for depends on the model (a reasoning model gets a bigger one),
# so the check is the ratio: the repair asks for twice what the first attempt asked for
check("the repair asks for twice the room",
      len(stub.max_tokens) == 2 and stub.max_tokens[1] == 2 * stub.max_tokens[0],
      str(stub.max_tokens))
check("the repair carries the parser message and the tail",
      len(stub.prompts) == 2 and "not valid JSON" in stub.prompts[1]
      and "bullets" in stub.prompts[1], stub.prompts[1][-200:] if len(stub.prompts) > 1 else "no repair")

# what one repair costs on the new model, at Cloudflare's published rates
rate_in, rate_out = 31818, 68182          # @cf/openai/gpt-oss-120b, neurons per M tokens
repair_in, repair_out = 12000 / 3.2, 1200 / 3.2
neurons = repair_in / 1e6 * rate_in + repair_out / 1e6 * rate_out
print("\none repair on @cf/openai/gpt-oss-120b (12k chars in, 1.2k out): %.0f neurons, "
      "%.1f%% of the 10,000/day allocation" % (neurons, neurons / 100))
check("a repair is affordable", neurons < 500, "%.0f neurons" % neurons)

print()
print("PASS" if not FAILS else "FAIL (%d): %s" % (len(FAILS), ", ".join(FAILS)))
sys.exit(0 if not FAILS else 1)
