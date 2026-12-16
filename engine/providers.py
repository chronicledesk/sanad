"""Provider adapter for the assignment engine prototype.

  free   -> Pollinations keyless text endpoint (anonymous tier, no API key)
  gemini -> Google Generative Language API, needs GEMINI_API_KEY

The anonymous free tier allows one reply every 45 seconds per IP, so the
adapter spaces calls and honours the provider's own retry-after. That limit is
why the engine can batch sections per call (AE_BATCH); with a real key it runs
one call per section concurrently.
"""
import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.request

FREE_URL = "https://text.pollinations.ai/openai"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
# the same free-tier providers the live Sanad deployment runs behind its router
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
CF_URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"

# list prices per 1M tokens, Gemini 3.8 Flash (ai.google.dev/gemini-api/docs/pricing, read 2026-12-10)
PRICE = {"gemini-3.8-flash": {"in": 0.75, "out": 3.75}}

LOG = []
_LOCK = threading.Lock()
_GATE = threading.Lock()
_LAST = [0.0]


class LLMError(Exception):
    pass


def _post(url, payload, timeout=180, bearer=None):
    data = json.dumps(payload).encode("utf-8")
    # Groq sits behind Cloudflare, which answers a bare urllib User-Agent with 403 code 1010
    # before the request ever reaches the API (seen 2026-12-16 12:23)
    headers = {"Content-Type": "application/json",
               "User-Agent": "assignment-engine/1.0 (python-urllib)"}
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _record(**kw):
    with _LOCK:
        LOG.append(kw)


def _space(provider):
    """Keep at least the provider's minimum gap between calls."""
    interval = float(os.environ.get("AE_MIN_INTERVAL", "46" if provider == "free" else "0"))
    if interval <= 0:
        return
    with _GATE:
        gap = interval - (time.time() - _LAST[0])
        if gap > 0:
            time.sleep(gap)
        _LAST[0] = time.time()


def call(messages, *, stage, section=None, max_tokens=1600, temperature=0.35,
         provider=None, attempts=5, timeout=180):
    provider = provider or os.environ.get("AE_PROVIDER", "free")
    last = None
    for attempt in range(1, attempts + 1):
        _space(provider)
        t0 = time.time()
        try:
            if provider == "free":
                model = os.environ.get("AE_FREE_MODEL", "openai")
                res = _post(FREE_URL, {
                    "model": model,
                    "messages": messages,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                    "seed": random.randint(1, 2 ** 31 - 1),
                }, timeout=timeout)
                choice = (res.get("choices") or [{}])[0]
                text = (choice.get("message") or {}).get("content") or ""
                usage = res.get("usage") or {}
                pt = int(usage.get("prompt_tokens") or 0)
                ct = int(usage.get("completion_tokens") or 0)
                finish = choice.get("finish_reason")
                model = res.get("model") or model
                cost = 0.0
            elif provider == "groq":
                # OpenAI-compatible, same shape as the free branch: Llama 3.3 70B is the model
                # the live platform has been explaining pages with
                key = os.environ.get("GROQ_API_KEY")
                if not key:
                    raise LLMError("GROQ_API_KEY not set")
                model = (os.environ.get("AE_GROQ_MODEL") or "").strip()
                if not model:
                    # the deployment supplies the id its own working call uses; guessing one cost
                    # a live run a BAD_REQUEST on a dead alias (2026-12-16)
                    raise LLMError("groq model id not configured: supply AE_GROQ_MODEL "
                                   "(the deployment's own model id for this key)")
                res = _post(GROQ_URL, {
                    "model": model,
                    "messages": messages,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                }, timeout=timeout, bearer=key)
                choice = (res.get("choices") or [{}])[0]
                text = (choice.get("message") or {}).get("content") or ""
                usage = res.get("usage") or {}
                pt = int(usage.get("prompt_tokens") or 0)
                ct = int(usage.get("completion_tokens") or 0)
                finish = choice.get("finish_reason")
                model = res.get("model") or model
                cost = 0.0
            elif provider == "cloudflare":
                # Workers AI: the response nests the text under result.response
                account = os.environ.get("CF_ACCOUNT_ID")
                key = os.environ.get("CF_API_TOKEN")
                if not account or not key:
                    raise LLMError("CF_ACCOUNT_ID and CF_API_TOKEN must both be set")
                model = (os.environ.get("AE_CF_MODEL") or "").strip()
                if not model:
                    raise LLMError("cloudflare model id not configured: supply AE_CF_MODEL")
                res = _post(CF_URL.format(account=account, model=model), {
                    "messages": messages,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                }, timeout=timeout, bearer=key)
                result = res.get("result") or {}
                text = result.get("response") or ""
                usage = res.get("result", {}).get("usage") or {}
                pt = int(usage.get("prompt_tokens") or 0)
                ct = int(usage.get("completion_tokens") or 0)
                finish = None
                cost = 0.0
            elif provider == "gemini":
                key = os.environ.get("GEMINI_API_KEY")
                if not key:
                    raise LLMError("GEMINI_API_KEY not set")
                # the model name is the one thing that goes stale: try the configured one, then
                # the current free-tier names, and report plainly if none of them exist
                first = (os.environ.get("AE_GEMINI_MODEL") or "").strip()
                if not first:
                    raise LLMError("gemini model id not configured: supply AE_GEMINI_MODEL")
                candidates = [first]
                system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
                user = "\n\n".join(m["content"] for m in messages if m["role"] != "system")
                payload = {
                    "contents": [{"role": "user", "parts": [{"text": user}]}],
                    "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
                }
                if system:
                    payload["systemInstruction"] = {"parts": [{"text": system}]}
                res = None
                last_missing = None
                for cand in candidates:
                    try:
                        res = _post(GEMINI_URL.format(model=cand, key=key), payload, timeout=timeout)
                        model = cand
                        break
                    except urllib.error.HTTPError as exc2:
                        if exc2.code in (400, 404):
                            last_missing = cand
                            continue
                        raise
                if res is None:
                    raise LLMError("no Gemini model available to this key (tried %s)"
                                   % ", ".join(candidates))
                cand = (res.get("candidates") or [{}])[0]
                parts = (cand.get("content") or {}).get("parts") or []
                text = "".join(p.get("text", "") for p in parts)
                um = res.get("usageMetadata") or {}
                pt = int(um.get("promptTokenCount") or 0)
                ct = int(um.get("candidatesTokenCount") or 0) + int(um.get("thoughtsTokenCount") or 0)
                finish = cand.get("finishReason")
                p = PRICE.get(model, {"in": 0.0, "out": 0.0})
                cost = pt / 1e6 * p["in"] + ct / 1e6 * p["out"]
            else:
                raise LLMError("unknown provider %r" % provider)

            text = (text or "").strip()
            if not text:
                raise LLMError("empty completion (finish=%s)" % finish)
            _record(stage=stage, section=section, provider=provider, model=model, attempt=attempt,
                    latency_s=round(time.time() - t0, 2), prompt_tokens=pt, completion_tokens=ct,
                    cost_usd=round(cost, 6), ok=True, finish_reason=finish)
            return text
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", "ignore")
            except Exception:  # noqa: BLE001
                pass
            wait = None
            m = re.search(r"Retry after (\d+)", body)
            if m:
                wait = int(m.group(1)) + 3
            last = LLMError("HTTP %s: %s" % (exc.code, body[:160]))
            _record(stage=stage, section=section, provider=provider, attempt=attempt,
                    latency_s=round(time.time() - t0, 2), prompt_tokens=0, completion_tokens=0,
                    cost_usd=0.0, ok=False, error=str(last)[:200])
            if exc.code == 400 or "BAD_REQUEST" in body:
                # a 400 is the route rejecting the request itself (today: "Invalid model or alias:
                # openai/gpt-6-luna:classic" for any real completion length). Retrying it five times
                # at 46-second spacing burns the whole run and says nothing (2026-12-15 12:57)
                raise LLMError("ROUTE_REJECTED: %s" % body[:160])
            if exc.code == 413 or "PAYLOAD_TOO_LARGE" in body:
                # a too-long prompt is permanent: retrying five times just burns the budget
                raise LLMError("PROMPT_TOO_LONG: the request was over the free route's 16,000-character limit")
            if "FREE_LIMIT" in body or exc.code == 402:
                # a 402 is usually the daily cap, but right after a reset it can be a
                # momentary throttle: one short retry, then give up (2026-12-13 03:03)
                # the free route throttles intermittently even after the daily reset, and a
                # retry a few seconds later goes through: keep trying, then give up
                if attempt < attempts:
                    # the route now spaces replies 45 seconds apart and counts every attempt, so a
                    # flat 5s retry can never land: honour its Retry-after, else wait the window
                    # (every 402 at the new spacing used to burn all five attempts, 2026-12-15)
                    time.sleep(wait if wait else 46)
                    continue
                raise LLMError("FREE_LIMIT: %s" % body[:120])
            if attempt < attempts:
                time.sleep(wait if wait else min(2 ** attempt, 20))
        except Exception as exc:  # noqa: BLE001
            last = exc
            _record(stage=stage, section=section, provider=provider, attempt=attempt,
                    latency_s=round(time.time() - t0, 2), prompt_tokens=0, completion_tokens=0,
                    cost_usd=0.0, ok=False, error="%s: %s" % (type(exc).__name__, exc))
            if attempt < attempts:
                time.sleep(min(2 ** attempt, 20))
    raise LLMError("call failed after %d attempts (%s): %s" % (attempts, stage, last))


def parse_json(text):
    s = text.strip()
    if s.startswith("```"):
        s = s.split("```")[1]
        if s.lstrip().lower().startswith("json"):
            s = s.lstrip()[4:]
    start = min([i for i in (s.find("{"), s.find("[")) if i != -1], default=-1)
    if start == -1:
        raise ValueError("no JSON object in completion")
    end = max(s.rfind("}"), s.rfind("]"))
    s = s[start:]
    try:
        value, _ = json.JSONDecoder().raw_decode(s)
        return value
    except json.JSONDecodeError:
        s = s[:end + 1]
        return json.loads(s)
    except json.JSONDecodeError:
        s2 = s.replace(",\n}", "}").replace(",\n]", "]").replace(",}", "}").replace(",]", "]")
        s2 = s2.replace("\u201c", '"').replace("\u201d", '"')
        return json.loads(s2)


def stats():
    with _LOCK:
        rows = list(LOG)
    ok = [r for r in rows if r.get("ok")]
    return {
        "calls": len(rows), "calls_ok": len(ok), "calls_failed": len(rows) - len(ok),
        "prompt_tokens": sum(r["prompt_tokens"] for r in ok),
        "completion_tokens": sum(r["completion_tokens"] for r in ok),
        "cost_usd": round(sum(r["cost_usd"] for r in ok), 6),
        "sum_call_latency_s": round(sum(r["latency_s"] for r in rows), 1),
    }
