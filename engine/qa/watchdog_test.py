"""No request may hang, the deadline fires while a request is in flight, and the body is visible.

    python3 qa/watchdog_test.py

A live job sat "running" for 33 minutes with calls 0, by_stage empty and its own 1800 s
deadline never fired, because the first provider request never returned and nothing interrupted
it (2026-12-16). These checks pin the four answers: a per-request timeout, a watchdog that
aborts a request in flight, an attempt counted when it starts, and the exact gemini body
logged without the key so a malformed request is visible instead of silent.

Everything here is offline: urlopen is replaced by a script that blocks or answers.
"""
import io
import json
import os
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import providers                                     # noqa: E402
from sanad_engine import runner as module_runner     # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print("%-4s %s%s" % ("ok" if ok else "FAIL", name, (" - " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


class Slow:
    """A urlopen stand-in that blocks for `seconds`, like a request that never comes back."""

    def __init__(self, seconds=5.0):
        self.seconds = seconds
        self.seen = []

    def __call__(self, req, timeout=None):
        self.seen.append({"url": getattr(req, "full_url", ""),
                          "body": (getattr(req, "data", b"") or b"").decode("utf-8", "ignore"),
                          "timeout": timeout})
        time.sleep(self.seconds)
        raise OSError("connection closed by the test")


class Answers:
    def __init__(self, payload):
        self.payload = payload
        self.seen = []

    def __call__(self, req, timeout=None):
        self.seen.append({"url": getattr(req, "full_url", ""),
                          "body": (getattr(req, "data", b"") or b"").decode("utf-8", "ignore"),
                          "timeout": timeout})
        payload = self.payload

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return Resp(json.dumps(payload).encode("utf-8"))


def with_urlopen(fake, fn):
    saved = urllib.request.urlopen
    urllib.request.urlopen = fake
    try:
        return fn()
    finally:
        urllib.request.urlopen = saved
        providers.clear_abort()
        providers.LOG.clear()


# 1. a request that never returns is cut at the timeout, and that is a retryable error
def t1():
    providers.LOG.clear()
    started = time.time()
    try:
        providers._post("https://example.invalid/v1/models/x:generateContent?key=SECRET",
                        {"a": 1}, timeout=1)
        return None, time.time() - started
    except TimeoutError as exc:
        return exc, time.time() - started


exc, took = with_urlopen(Slow(5.0), t1)
check("a request that never returns stops at the timeout",
      isinstance(exc, TimeoutError) and took < 2.5, "exc=%r took=%.1fs" % (exc, took))

# 2. the watchdog abandons a request that is already in flight
def t2():
    providers.LOG.clear()
    out = {}

    def call_it():
        try:
            providers.call([{"role": "user", "content": "x"}], stage="plan",
                           provider="gemini", timeout=30, json_mode=True)
        except Exception as exc:                       # noqa: BLE001
            out["error"] = exc
            out["at"] = time.time()

    threading.Timer(0.4, lambda: providers.abort("test deadline")).start()
    started = time.time()
    t = threading.Thread(target=call_it)
    t.start()
    t.join(10)
    return out, time.time() - started, [dict(r) for r in providers.LOG]


os.environ["GEMINI_API_KEY"] = "test-key"
os.environ["AE_GEMINI_MODEL"] = "gemini-3.8-flash"
out, took, rows = with_urlopen(Slow(10.0), t2)
check("the watchdog abandons a request in flight",
      "DEADLINE" in str(out.get("error")) and took < 3.0,
      "error=%r took=%.1fs" % (out.get("error"), took))
check("the abandoned attempt is counted, and shows as in flight",
      len(rows) == 1 and rows[0].get("ok") is None,
      json.dumps(rows)[:300])

# 3. the run itself fails with DEADLINE and the stage name, inside its deadline
def t3():
    brief = {"course": "c", "topic": "t", "slide_range": [10, 12], "language": "en",
             "raw_brief": "a brief"}
    started = time.time()
    result = module_runner.generate(
        brief, key_provider=lambda name: {"gemini": "test-key",
                                          "gemini_model": "gemini-3.8-flash"}.get(name),
        max_calls=10, deadline_s=3)
    return result, time.time() - started


result, took = with_urlopen(Slow(30.0), t3)
check("the run stops on its deadline while a request is in flight",
      result["ok"] is False and took < 12, "took=%.1fs ok=%r" % (took, result["ok"]))
check("the reason names DEADLINE and the stage",
      "DEADLINE" in result["reason"] and result.get("stage") == "plan",
      "reason=%r stage=%r" % (result["reason"], result.get("stage")))
check("a hung first call counts as a call", result["calls"] >= 1, str(result["calls"]))

# 4. the exact gemini body, with json mode, logged without the key
def t4():
    reply = {"candidates": [{"content": {"parts": [{"text": '{"ok": 1}'}]},
                             "finishReason": "STOP"}],
             "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 2}}
    fake = Answers(reply)
    text = with_urlopen(fake, lambda: providers.call(
        [{"role": "system", "content": "S"}, {"role": "user", "content": "give JSON"}],
        stage="plan", provider="gemini", json_mode=True, max_tokens=4000))
    return text, fake.seen, providers.last_request()


text, seen, logged = with_urlopen(Answers({"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}),
                                 lambda: t4())
check("the gemini request carries the JSON mime type",
      seen and json.loads(seen[0]["body"])["generationConfig"].get("responseMimeType")
      == "application/json", seen[0]["body"][:300] if seen else "no request")
check("the request carries the system instruction and the model in the URL",
      seen and "systemInstruction" in seen[0]["body"] and "gemini-3.8-flash" in seen[0]["url"],
      seen[0]["url"] if seen else "")
check("the logged request has the key redacted",
      logged and "***" in logged.get("url", "") and "test-key" not in json.dumps(logged),
      json.dumps(logged)[:300])
print("\nthe gemini body the engine sends (key redacted):")
print(json.dumps({"url": logged.get("url"), "timeout_s": logged.get("timeout_s"),
                  "body": json.loads(logged.get("body") or "{}")}, ensure_ascii=False, indent=1)[:1400])

# 5. the default request timeout is the documented one
check("the per-request timeout defaults to 90 s",
      providers.http_timeout() == 90.0, str(providers.http_timeout()))
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("AE_GEMINI_MODEL", None)

print()
print("PASS" if not FAILS else "FAIL (%d): %s" % (len(FAILS), ", ".join(FAILS)))
sys.exit(0 if not FAILS else 1)
