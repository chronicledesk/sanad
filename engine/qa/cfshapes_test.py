"""Workers AI answers in two shapes, and the engine must read both.

    python3 qa/cfshapes_test.py

On 2026-12-18 every call on @cf/openai/gpt-oss-120b came back as "empty completion (finish=None)"
after five attempts while a one-token probe on the same model answered 200 in the same minute.
The engine read result.response, the legacy shape llama-3.3 uses; gpt-oss-120b answers in the
OpenAI-compatible shape, result.choices[0].message.content. These checks pin both shapes, the
finish reason when it is there, the usage-based truncation guard for the shape that has none, and
the case where the reply really is empty.

Offline: the transport is replaced.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import providers                                 # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print("%-4s %s%s" % ("ok" if ok else "FAIL", name, (" - " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


CF_ENV = {"CF_API_TOKEN": "t", "CF_ACCOUNT_ID": "acct",
          "AE_CF_MODEL": "@cf/openai/gpt-oss-120b"}
# the test defines these but used to rely on them already being in the environment, so on a
# machine with no Cloudflare token it failed check 1 and then hung in the retry backoff
# (sanad, 2026-12-18). Offline checks must run offline.
os.environ.update(CF_ENV)


def legacy(text, completion_tokens=40):
    """llama-3.3's shape."""
    return {"success": True, "errors": [], "messages": [],
            "result": {"response": text,
                       "usage": {"prompt_tokens": 900, "completion_tokens": completion_tokens}}}


def openai_shape(text, finish="stop", completion_tokens=40, content=None):
    """gpt-oss-120b's shape."""
    message = {"role": "assistant"}
    message["content"] = text if content is None else content
    return {"success": True, "errors": [], "messages": [],
            "result": {"choices": [{"index": 0, "message": message, "finish_reason": finish}],
                       "usage": {"prompt_tokens": 900, "completion_tokens": completion_tokens}}}


def drive(replies, max_tokens=2000, json_mode=True):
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


# 1. the legacy shape still works
text, error, seen, rows = drive([legacy('{"slides": [{"id": "s1"}]}')])
check("the legacy result.response shape is read", text == '{"slides": [{"id": "s1"}]}', repr(text))

# 2. the OpenAI-compatible shape, which is the one that failed live
text, error, seen, rows = drive([openai_shape('{"slides": [{"id": "s2"}]}')])
check("the choices[0].message.content shape is read",
      text == '{"slides": [{"id": "s2"}]}' and error is None, "text=%r err=%r" % (text, error))

# 3. the finish reason the shape carries is honoured
text, error, seen, rows = drive([openai_shape('{"slides": [{"id": "s3"', finish="length",
                                                   completion_tokens=500),
                                         openai_shape('{"slides": [{"id": "s3"}]}')],
                                 max_tokens=2000)
check("a finish_reason of length is a truncation, retried at twice the ceiling",
      text == '{"slides": [{"id": "s3"}]}' and len(seen) == 2 and seen[1]["max_tokens"] == 4000,
      "text=%r ceilings=%r" % (text, [s.get("max_tokens") for s in seen]))
check("the truncation is recorded as TRUNCATED",
      rows and "TRUNCATED" in str(rows[0].get("error")), str(rows[:1])[:200])

# 4. the shape with no finish reason: the usage is the truncation signal
text, error, seen, rows = drive([legacy('{"slides": [{"id": "s4"', 2000),
                                        legacy('{"slides": [{"id": "s4"}]}', 60)],
                                 max_tokens=2000)
check("a legacy reply that used its whole ceiling is retried at 2x",
      text == '{"slides": [{"id": "s4"}]}' and len(seen) == 2 and seen[1]["max_tokens"] == 4000,
      "text=%r" % (text,))

# 5. a reply with no text is retried once, then named: it is not five attempts and it is not
# silent, which is what the live host saw as "empty completion (finish=None)" five times
text, error, seen, rows = drive([openai_shape("", content=None), openai_shape("", content=None)])
check("an empty reply is retried once and then named",
      text is None and "EMPTY_COMPLETION" in str(error) and len(seen) == 2,
      "text=%r calls=%d err=%r" % (text, len(seen), error))

# 6. json mode adds the instruction on both shapes
for label, reply in (("legacy", legacy('{"a": 1}')), ("openai shape", openai_shape('{"a": 1}'))):
    text, error, seen, rows = drive([reply], json_mode=True)
    check("json mode is carried by the prompt on the %s" % label,
          seen and any("JSON object" in (m.get("content") or "") for m in seen[0]["messages"]),
          json.dumps(seen[:1])[:200])

# 7. a non-string content object is serialised rather than dropped
text, error, seen, rows = drive([openai_shape("", content={"slides": [{"id": "s7"}]})])
check("structured content is serialised, not dropped",
      text and json.loads(text) == {"slides": [{"id": "s7"}]}, repr(text))

print()
print("PASS" if not FAILS else "FAIL (%d): %s" % (len(FAILS), ", ".join(FAILS)))
sys.exit(0 if not FAILS else 1)
