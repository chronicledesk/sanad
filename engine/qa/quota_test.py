"""A spent quota is not a throttle, and Cloudflare Workers AI is the engine's own provider.

    python3 qa/quota_test.py

A live gemini run got 31 straight 429s with zero tokens and burned ten minutes waiting on a
quota that was spent for the day (2026-12-16). These checks pin the two answers: the provider's
own "you exceeded your current quota" wording stops the run at once with QUOTA_EXHAUSTED and no
retries, while a real per-minute throttle still waits; and the cloudflare branch is shaped,
parsed and refused correctly, with its lack of forced JSON stated where it bites.

Offline: the transport is replaced.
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

import providers                                     # noqa: E402
from sanad_engine import providers_env               # noqa: E402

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


GROQ_OK = {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
           "usage": {"prompt_tokens": 1, "completion_tokens": 1}, "model": "m"}


def drive(responses, provider="gemini", env=None, json_mode=True):
    saved_post, saved_time = providers._post, providers.time
    saved_env = {k: os.environ.get(k) for k in (env or {})}
    fake = FakeTime()
    queue = list(responses)
    seen = []

    def fake_post(url, payload, timeout=None, bearer=None):
        seen.append({"url": url, "payload": payload, "bearer": bearer})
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
        text = providers.call([{"role": "user", "content": "x"}], stage="plan",
                              provider=provider, json_mode=json_mode)
        error = None
    except Exception as exc:                          # noqa: BLE001
        text, error = None, exc
    rows = [dict(r) for r in providers.LOG]
    providers.LOG.clear()
    providers._post, providers.time = saved_post, saved_time
    for key, value in saved_env.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    return text, error, rows, fake.slept, seen


GEMINI_ENV = {"GEMINI_API_KEY": "g", "AE_GEMINI_MODEL": "gemini-3.8-flash"}
CF_ENV = {"CF_API_TOKEN": "t", "CF_ACCOUNT_ID": "acct", "AE_CF_MODEL": "@cf/meta/llama-3.3-70b-instruct-fp8-fast"}

# 1. gemini's spent daily quota: no retry, no waiting, one request
gemini_quota = json.dumps({"error": {
    "code": 429,
    "message": "You exceeded your current quota, please check your plan and billing details.",
    "status": "RESOURCE_EXHAUSTED",
    "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
        {"quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
         "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}})
text, err, rows, slept, seen = drive([http_error(429, gemini_quota)] * 3, env=GEMINI_ENV)
check("a spent gemini quota stops at once with QUOTA_EXHAUSTED",
      text is None and "QUOTA_EXHAUSTED" in str(err) and "gemini" in str(err), "err=%r" % (err,))
check("it makes exactly one request", len(seen) == 1, "%d requests" % len(seen))
check("it never waits", slept == [], "slept=%r" % (slept,))
check("the row says 429 and no wait", rows and rows[0].get("status") == 429
      and rows[0].get("wait_s") == 0.0, json.dumps(rows[:1])[:200])

# 2. a real per-minute throttle still waits, and the wait is what the provider asked for
groq_throttle = json.dumps({"error": {"message": "Rate limit reached for model `x` on requests "
                                                 "per min (RPM): Limit 30, Used 30. Please try "
                                                 "again in 2.5s.", "code": "rate_limit_exceeded"}})
text, err, rows, slept, seen = drive([http_error(429, groq_throttle), GROQ_OK],
                                     provider="groq", env=dict(GEMINI_ENV,
                                                               AE_ALLOW_GRADING_KEY="1",
                                                               GROQ_API_KEY="k",
                                                               AE_GROQ_MODEL="m"))
check("a per-minute throttle is still waited out", text == "ok" and slept == [2.5],
      "text=%r slept=%r err=%r" % (text, slept, err))

# 3. a daily token cap is a spent quota even though the provider suggests a wait
groq_tpd = json.dumps({"error": {"message": "Rate limit reached for model `x` on tokens per day "
                                            "(TPD): Limit 100000, Used 100000. Please try again "
                                            "in 1h20m3.5s.", "code": "rate_limit_exceeded"}})
text, err, rows, slept, seen = drive([http_error(429, groq_tpd), GROQ_OK], provider="groq",
                                     env=dict(GEMINI_ENV, AE_ALLOW_GRADING_KEY="1",
                                              GROQ_API_KEY="k", AE_GROQ_MODEL="m"))
check("a daily token cap is not waited out",
      text is None and "QUOTA_EXHAUSTED" in str(err) and slept == [],
      "err=%r slept=%r" % (err, slept))

# 4. the free keyless route's daily cap keeps its own plain reason
text, err, rows, slept, seen = drive([http_error(402, '{"error":"FREE_LIMIT"}')], provider="free")
check("the keyless daily cap still reports FREE_LIMIT", "FREE_LIMIT" in str(err), str(err))

# 5. cloudflare: engine-only provider, shaped and parsed
cf_reply = {"success": True, "errors": [], "messages": [],
            "result": {"response": '{"slides": []}', "usage": {"prompt_tokens": 5,
                                                               "completion_tokens": 7}}}
text, err, rows, slept, seen = drive([cf_reply], provider="cloudflare", env=CF_ENV)
check("cloudflare answers are parsed from result.response", text == '{"slides": []}', repr(text))
check("the cloudflare URL carries the account and the model",
      seen and "acct" in seen[0]["url"] and "llama-3.3-70b" in seen[0]["url"], str(seen[:1])[:200])
check("the token goes in the bearer header", seen and seen[0]["bearer"] == "t", str(seen[:1])[:120])
check("json mode is carried by the prompt, since there is no switch",
      seen and any("JSON object" in (m.get("content") or "") for m in seen[0]["payload"]["messages"])
      and "response_format" not in seen[0]["payload"], json.dumps(seen[0]["payload"])[:300])

cf_refused = {"success": False, "errors": [{"code": 3036, "message": "Account is out of quota"}],
              "result": None}
text, err, rows, slept, seen = drive([cf_refused], provider="cloudflare", env=CF_ENV)
check("a cloudflare quota refusal is QUOTA_EXHAUSTED, not a retry",
      "QUOTA_EXHAUSTED" in str(err) and len(seen) == 1 and slept == [],
      "err=%r calls=%d" % (err, len(seen)))

cf_bad = {"success": False, "errors": [{"code": 5007, "message": "No such model"}], "result": None}
text, err, rows, slept, seen = drive([cf_bad], provider="cloudflare", env=CF_ENV)
check("any other cloudflare refusal is reported, not read as an empty reply",
      "cloudflare refused" in str(err) and "No such model" in str(err), str(err))

# 6. a JSON reply inside a markdown fence still parses
check("a fenced JSON reply parses", providers.parse_json('```json\n{"a": 1}\n```') == {"a": 1})

# 7. cloudflare is preferred over the providers the rest of the product uses
saved = {k: os.environ.get(k) for k in ("CF_API_TOKEN", "CF_ACCOUNT_ID", "AE_CF_MODEL",
                                        "GEMINI_API_KEY", "AE_GEMINI_MODEL", "AE_PROVIDER")}
try:
    os.environ.pop("AE_PROVIDER", None)
    for key, value in CF_ENV.items():
        os.environ[key] = value
    for key, value in GEMINI_ENV.items():
        os.environ[key] = value
    provider, creds, why = providers_env.resolve()
    check("cloudflare wins when it and gemini both have keys", provider == "cloudflare",
          "provider=%r" % (provider,))
    check("the inference path agrees", providers._default_provider() == "cloudflare",
          providers._default_provider())
finally:
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value

print()
print("PASS" if not FAILS else "FAIL (%d): %s" % (len(FAILS), ", ".join(FAILS)))
sys.exit(0 if not FAILS else 1)
