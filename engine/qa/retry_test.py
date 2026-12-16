"""What the engine does when the provider says "slow down", and which key it may spend.

    python3 qa/retry_test.py

A live run died at 42 calls on a per-minute cap because five fast retries cannot cross a
60-second window (2026-12-16). These checks pin the replacement behaviour: read the wait the
provider itself asks for, sleep it, keep going until the run's own rate budget is gone, and
never reach for the key that grades student answers. No network, no spend.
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

import providers                                  # noqa: E402
from sanad_engine import providers_env            # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print("%-4s %s%s" % ("ok" if ok else "FAIL", name, (" - " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def http_error(code, body="", headers=None):
    hdrs = email.message.Message()
    for key, value in (headers or {}).items():
        hdrs[key] = value
    return urllib.error.HTTPError("https://example.invalid", code, "err", hdrs,
                                  io.BytesIO(body.encode("utf-8")))


class FakeTime:
    """Counts sleeps instead of taking them, so the waits can be asserted."""

    def __init__(self):
        import time as real
        self._real = real
        self.slept = []
        self.now = 1000.0

    def sleep(self, seconds):
        self.slept.append(round(float(seconds), 2))
        self.now += float(seconds)

    def time(self):
        return self.now

    def monotonic(self):
        return self.now


GOOD = {"choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5}, "model": "test-model"}


def run_call(responses, env=None, provider="groq"):
    """Call providers.call with a scripted sequence of _post results (an exception or a dict)."""
    saved_post, saved_time = providers._post, providers.time
    saved_env = {k: os.environ.get(k) for k in (env or {})}
    fake = FakeTime()
    queue = list(responses)

    def fake_post(url, payload, timeout=180, bearer=None):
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
        text = providers.call([{"role": "user", "content": "x"}], stage="test", provider=provider)
        return text, fake.slept, None
    except Exception as exc:                      # noqa: BLE001
        return None, fake.slept, exc
    finally:
        providers._post, providers.time = saved_post, saved_time
        providers.LOG.clear()
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


BASE_ENV = {"AE_ALLOW_GRADING_KEY": "1", "AE_GROQ_MODEL": "test-model", "GROQ_API_KEY": "k"}

# 1. a header-borne Retry-After is honoured, and the call then succeeds
text, slept, exc = run_call([http_error(429, "", {"Retry-After": "12"}), GOOD],
                            dict(BASE_ENV, AE_RATE_BUDGET="600"))
check("429 waits the header's Retry-After", text == "hello" and slept == [12.0],
      "text=%r slept=%r exc=%r" % (text, slept, exc))

# 2. a body-only hint ("try again in 7.35s") is honoured too
body = json.dumps({"error": {"message": "Rate limit reached for model. Please try again in 7.35s.",
                             "type": "tokens"}})
text, slept, exc = run_call([http_error(429, body), GOOD], dict(BASE_ENV))
check("429 reads the wait out of the body", text == "hello" and slept == [7.35],
      "slept=%r exc=%r" % (slept, exc))

# 3. a 429 with no advice waits a real window rather than two seconds
text, slept, exc = run_call([http_error(429, "{}"), GOOD], dict(BASE_ENV))
check("429 with no advice waits a window, not 2s", text == "hello" and slept == [20.0],
      "slept=%r" % (slept,))

# 4. several 429s in a row keep waiting while the budget lasts
text, slept, exc = run_call([http_error(429, "", {"Retry-After": "30"}),
                             http_error(429, "", {"Retry-After": "30"}), GOOD], dict(BASE_ENV))
check("repeated 429s keep waiting inside the budget", text == "hello" and slept == [30.0, 30.0],
      "slept=%r" % (slept,))

# 5. past the budget the call stops with a reason instead of hammering the provider
text, slept, exc = run_call([http_error(429, "", {"Retry-After": "90"}), GOOD],
                            dict(BASE_ENV, AE_RATE_BUDGET="60"))
check("a wait past the rate budget stops with RATE_LIMITED",
      text is None and isinstance(exc, providers.LLMError) and "RATE_LIMITED" in str(exc),
      "exc=%r slept=%r" % (exc, slept))
check("the stop does not also fire the request", slept == [],
      "slept=%r" % (slept,))

# 6. the grading key is refused unless the deployment says it is not the grading one
env = dict(BASE_ENV)
env.pop("AE_ALLOW_GRADING_KEY")
text, slept, exc = run_call([GOOD], env)
check("groq is refused without AE_ALLOW_GRADING_KEY",
      text is None and "GRADING_KEY_REFUSED" in str(exc), "exc=%r" % (exc,))
check("the refusal costs no request", slept == [], "slept=%r" % (slept,))

# 7. resolve() prefers gemini, and says why when only the grading key is present
def env_only(pairs):
    names = ("GEMINI_API_KEY", "AE_GEMINI_MODEL", "GROQ_API_KEY", "AE_GROQ_MODEL",
             "CF_API_TOKEN", "CF_ACCOUNT_ID", "AE_CF_MODEL", "AE_PROVIDER",
             "AE_ALLOW_GRADING_KEY")
    saved = {k: os.environ.get(k) for k in names}
    for k in names:
        os.environ.pop(k, None)
    for k, v in pairs.items():
        os.environ[k] = v
    return saved, names


saved, names = env_only({"GEMINI_API_KEY": "g", "AE_GEMINI_MODEL": "gemini-3.8-flash",
                         "GROQ_API_KEY": "k", "AE_GROQ_MODEL": "openai/gpt-oss-120b"})
try:
    provider, creds, why = providers_env.resolve()
    check("gemini wins when both keys are present", provider == "gemini", "provider=%r" % (provider,))
    check("and _default_provider agrees", providers._default_provider() == "gemini",
          providers._default_provider())
finally:
    for k in names:
        if saved.get(k) is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = saved[k]

saved, names = env_only({"GROQ_API_KEY": "k", "AE_GROQ_MODEL": "openai/gpt-oss-120b"})
try:
    provider, creds, why = providers_env.resolve()
    check("only the grading key resolves to no provider", provider is None, "provider=%r" % (provider,))
    check("and the reason names the grading quota", "grades student answers" in why, why)
    os.environ["AE_ALLOW_GRADING_KEY"] = "1"
    provider, creds, why = providers_env.resolve()
    check("the explicit override still allows groq", provider == "groq", "provider=%r" % (provider,))
finally:
    for k in names:
        if saved.get(k) is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = saved[k]

print()
print("PASS" if not FAILS else "FAIL (%d): %s" % (len(FAILS), ", ".join(FAILS)))
sys.exit(0 if not FAILS else 1)
