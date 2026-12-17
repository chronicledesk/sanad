"""Structured output, the truncation ceiling, the repair pass, and one row per request.

    python3 qa/structured_test.py

A live gemini run died at the plan stage with "malformed JSON at character 5520, eight
attempts" (2026-12-16). That was a truncated reply, not a model quirk: the plan ceiling was
1800 tokens. These checks pin the fixes - the provider is told to answer in JSON, a reply cut
off on the ceiling is retried once at twice the ceiling and then reported as TRUNCATED, a
reply that will not parse is handed back to the model once with the parser message and its
tail, and a 429 writes one row rather than two. No network, no spend.
"""
import email.message
import io
import json
import os
import sys
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import engine                                      # noqa: E402
import providers                                   # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print("%-4s %s%s" % ("ok" if ok else "FAIL", name, (" - " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


class FakeTime:
    def __init__(self):
        self.slept = []
        self.now = 1000.0

    def sleep(self, seconds):
        self.slept.append(round(float(seconds), 2))
        self.now += float(seconds)

    def time(self):
        return self.now

    def monotonic(self):
        return self.now


def http_error(code, body="", headers=None):
    hdrs = email.message.Message()
    for key, value in (headers or {}).items():
        hdrs[key] = value
    return urllib.error.HTTPError("https://example.invalid", code, "err", hdrs,
                                  io.BytesIO(body.encode("utf-8")))


def groq_reply(text, finish="stop"):
    return {"choices": [{"message": {"content": text}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5}, "model": "test-model"}


def gemini_reply(text, finish="STOP"):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": finish}],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5}}


def drive(responses, provider="groq", json_mode=False, env=None, max_tokens=1600):
    """Call providers.call against a scripted _post, and hand back everything observable."""
    saved_post, saved_time = providers._post, providers.time
    saved_env = {k: os.environ.get(k) for k in (env or {})}
    fake = FakeTime()
    queue = list(responses)
    payloads = []

    def fake_post(url, payload, timeout=180, bearer=None):
        payloads.append(payload)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    providers._post = fake_post
    providers.time = fake
    for key, value in (env or {}).items():
        os.environ[key] = value
    providers.LOG.clear()
    try:
        text = providers.call([{"role": "user", "content": "x"}], stage="test",
                              provider=provider, json_mode=json_mode, max_tokens=max_tokens)
        error = None
    except Exception as exc:                       # noqa: BLE001
        text, error = None, exc
    rows = [dict(r) for r in providers.LOG]
    providers.LOG.clear()
    providers._post, providers.time = saved_post, saved_time
    for key, value in saved_env.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    return text, error, rows, payloads, fake.slept


GROQ_ENV = {"AE_ALLOW_GRADING_KEY": "1", "AE_GROQ_MODEL": "test-model", "GROQ_API_KEY": "k"}
GEMINI_ENV = {"GEMINI_API_KEY": "g", "AE_GEMINI_MODEL": "gemini-3.8-flash"}

# 1. the provider is told to answer in JSON, on both providers that can be constrained
text, err, rows, payloads, _ = drive([groq_reply('{"a": 1}')], json_mode=True, env=GROQ_ENV)
check("groq gets response_format json_object",
      bool(payloads) and payloads[0].get("response_format") == {"type": "json_object"},
      json.dumps(payloads[:1])[:200])
check("json mode does not change the reply", text == '{"a": 1}', repr(text))

text, err, rows, payloads, _ = drive([gemini_reply('{"a": 1}')], provider="gemini",
                                     json_mode=True, env=GEMINI_ENV)
check("gemini gets responseMimeType application/json",
      bool(payloads) and (payloads[0].get("generationConfig") or {}).get("responseMimeType")
      == "application/json", json.dumps(payloads[:1])[:200])

text, err, rows, payloads, _ = drive([groq_reply('{"a": 1}')], json_mode=False, env=GROQ_ENV)
check("plain calls are not constrained", "response_format" not in payloads[0], json.dumps(payloads[0])[:120])

# 2. a reply cut off on the ceiling is retried at twice the ceiling, then reported as TRUNCATED
text, err, rows, payloads, _ = drive([groq_reply('{"a": 1, "b"', finish="length"),
                                      groq_reply('{"a": 1}')], json_mode=True, env=GROQ_ENV,
                                     max_tokens=1800)
check("a truncated reply is retried at twice the ceiling",
      text == '{"a": 1}' and len(payloads) == 2 and payloads[1]["max_tokens"] == 3600,
      "text=%r payloads=%r err=%r" % (text, [p.get("max_tokens") for p in payloads], err))
check("the truncation is not reported as bad JSON",
      any("TRUNCATED" in str(r.get("error") or "") for r in rows),
      str([r.get("error") for r in rows]))

text, err, rows, payloads, _ = drive([groq_reply('{"a"', finish="length"),
                                      groq_reply('{"a"', finish="length")],
                                     json_mode=True, env=GROQ_ENV, max_tokens=1800)
check("two truncations stop with TRUNCATED",
      text is None and "TRUNCATED" in str(err), "err=%r" % (err,))

# 3. one row per request: a 429 is a row with a wait, not a row plus a wait row
text, err, rows, payloads, slept = drive(
    [http_error(429, "", {"Retry-After": "12"}), groq_reply("{}")], env=GROQ_ENV)
check("a 429 writes one row for the request", len(rows) == 2, "rows=%d" % len(rows))
check("the row carries the wait it took", rows and rows[0].get("wait_s") == 12.0, str(rows[:1]))
check("the success row carries no wait", rows and rows[1].get("wait_s") == 0.0, str(rows[1:]))

# 4. the repair pass: a reply that will not parse goes back once, with the parser message
class Stub:
    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    def __call__(self, messages, *, stage, section=None, max_tokens=1600, temperature=0.35,
                 provider=None, attempts=5, timeout=180, json_mode=False):
        self.prompts.append("\n".join(m["content"] for m in messages))
        providers.LOG.append({"stage": stage, "ok": True, "prompt_tokens": 1,
                              "completion_tokens": 1, "wait_s": 0.0})
        return self.replies.pop(0)


run = engine.Run({"language": "en", "course": "c", "topic": "t", "slide_range": [10, 12]}, {})
stub = Stub(['{"plan": "cut off mid', '{"plan": "whole"}'])
saved_call = providers.call
providers.call = stub
try:
    got = run.ask_json("plan", "give me the plan", max_tokens=4000)
    check("a broken reply is repaired on one more call", got == {"plan": "whole"}, repr(got))
    check("the repair prompt carries the parse error and the tail",
          len(stub.prompts) == 2 and "not valid JSON" in stub.prompts[1]
          and "cut off mid" in stub.prompts[1], stub.prompts[1][-200:])

    stub2 = Stub(['{"plan": "cut off mid', '{"plan": "still cut'])
    providers.call = stub2
    try:
        run.ask_json("plan", "give me the plan", max_tokens=4000)
        check("a second failure stops the stage", False, "no error raised")
    except Exception as exc:                      # noqa: BLE001
        message = str(exc)
        check("a second failure stops the stage", "still not valid JSON" in message, message)
        check("the failure carries the tail of the reply", "still cut" in message, message)
finally:
    providers.call = saved_call
    providers.LOG.clear()

# 5. the ceilings are sized for the job the gate actually asks for. The plan now asks for the
# bottom of the range (eight sections for a 10..12 brief), and a measured eight-section plan is
# about 1,400 completion tokens, so 2,500 is headroom rather than a squeeze; a truncation still
# doubles the ceiling once before it gives up.
check("the plan ceiling covers a measured eight-section plan", engine.PLAN_TOKENS >= 2500,
      str(engine.PLAN_TOKENS))
check("material and design ceilings fit the smaller job", engine.MATERIAL_TOKENS >= 1500
      and engine.DESIGN_TOKENS >= 2000, "%d/%d" % (engine.MATERIAL_TOKENS, engine.DESIGN_TOKENS))

print()
print("PASS" if not FAILS else "FAIL (%d): %s" % (len(FAILS), ", ".join(FAILS)))
sys.exit(0 if not FAILS else 1)
