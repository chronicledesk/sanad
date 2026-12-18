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


class _Fatal(LLMError):
    """A failure no retry can fix (a truncation on a raised ceiling). Never retried here."""


_ABORT = threading.Event()
_ABORT_REASON = [""]
_LAST_REQUEST = {}
_real_monotonic = time.monotonic


def abort(reason=""):
    """Stop the run now: every request in flight gives up and every retry refuses to start."""
    _ABORT_REASON[0] = reason or "run deadline"
    _ABORT.set()


def aborted():
    return _ABORT.is_set()


def clear_abort():
    _ABORT.clear()
    _ABORT_REASON[0] = ""


# A reasoning model spends most of a ceiling thinking before it writes the answer, so a ceiling
# sized for the answer alone truncates every call: on 2026-12-18 gpt-oss-120b turned a 1,500-token
# design ceiling into 32 truncation retries in one stage and no deck.
REASONING_HINTS = ("gpt-oss", "deepseek-r1", "qwq", "glm-5", "nemotron", "kimi-k2", "thinking",
                   "-reason")
MODEL_ENV_VAR = {"groq": "AE_GROQ_MODEL", "gemini": "AE_GEMINI_MODEL", "cloudflare": "AE_CF_MODEL"}


def max_ceiling():
    return int(os.environ.get("AE_MAX_CEILING") or 12000)


def active_model(provider=None):
    provider = provider or os.environ.get("AE_PROVIDER") or _default_provider()
    return os.environ.get(MODEL_ENV_VAR.get(provider) or "", "") or ""


def reasoning_model(model=None):
    """Does this model think before it answers? AE_REASONING=1/0 overrides the name test."""
    flag = (os.environ.get("AE_REASONING") or "").strip().lower()
    if flag in ("1", "true", "yes"):
        return True
    if flag in ("0", "false", "no"):
        return False
    name = (model or active_model() or "").lower()
    return any(hint in name for hint in REASONING_HINTS)


def model_ceiling(base, provider=None):
    """Tokens to ask for on the active model, reasoning included."""
    base = int(base)
    if not reasoning_model():
        return base
    return min(max_ceiling(), max(base * 3, base + 2500))


def http_timeout():
    return float(os.environ.get("AE_HTTP_TIMEOUT") or 90)


def _redact(url):
    return re.sub(r"(key=)[^&]+", r"\1***", url or "")


def last_request():
    return dict(_LAST_REQUEST)


def _post(url, payload, timeout=None, bearer=None):
    """One HTTP request, bounded in total time, in a thread the run can walk away from.

    A request that never returned left a live job "running" for 33 minutes with calls 0 and
    its own deadline unfired (2026-12-16). Two bounds apply now: the socket timeout handed to
    the client, and a total wall-clock cap enforced here, which is what fires when a
    connection drips bytes so no single socket operation ever times out.
    """
    timeout = float(timeout or http_timeout())
    global _LAST_REQUEST
    _LAST_REQUEST = {"url": _redact(url), "timeout_s": timeout,
                     "body": json.dumps(payload, ensure_ascii=False)[:4000]}
    box = {}
    done = threading.Event()

    def work():
        try:
            box["value"] = _post_blocking(url, payload, timeout, bearer)
        except BaseException as exc:                       # noqa: BLE001
            box["error"] = exc
        finally:
            done.set()

    threading.Thread(target=work, name="ae-http", daemon=True).start()
    deadline = _real_monotonic() + timeout
    while not done.is_set():
        if _ABORT.is_set():
            raise _Fatal("DEADLINE: request abandoned (%s)" % (_ABORT_REASON[0] or "run deadline"))
        left = deadline - _real_monotonic()
        if left <= 0:
            raise TimeoutError("no reply within %gs (%s)" % (timeout, _LAST_REQUEST["url"]))
        done.wait(min(0.25, left))
    if "error" in box:
        raise box["error"]
    return box["value"]


def _post_blocking(url, payload, timeout, bearer):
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


def _record_row(row):
    """Append the row itself, so a request that hangs is still counted and visible."""
    with _LOCK:
        LOG.append(row)
    return row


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


def _default_provider():
    """Which provider to use when the caller did not name one.

    A credential sitting in the environment is the deployment saying it means to use that
    provider, so a key plus a model id outranks the keyless route. Defaulting to "free" while
    holding a Groq key and a Groq model id sent the first live run to a public endpoint that
    answered with a dead alias (2026-12-16).
    """
    explicit = (os.environ.get("AE_PROVIDER") or "").strip().lower()
    if explicit:
        return explicit
    # cloudflare first: it is the engine-only provider. gemini explains pages on the live
    # platform and groq grades student answers, so both are quotas the engine shares
    # (main 2026-12-16 15:37)
    if os.environ.get("CF_API_TOKEN") and os.environ.get("CF_ACCOUNT_ID") and os.environ.get("AE_CF_MODEL"):
        return "cloudflare"
    if os.environ.get("GEMINI_API_KEY") and os.environ.get("AE_GEMINI_MODEL"):
        return "gemini"
    if os.environ.get("GROQ_API_KEY") and os.environ.get("AE_GROQ_MODEL"):
        return "groq"
    return "free"


GRADING_KEY_PROVIDER = "groq"


def grading_key_allowed():
    """Groq is the key that grades student answers on the live platform.

    One deck attempt spends most of a day of that quota, so the engine refuses it unless the
    deployment says, explicitly, that this key is not the grading one (main 2026-12-16 13:54).
    """
    return (os.environ.get("AE_ALLOW_GRADING_KEY") or "").strip() == "1"


def _duration(text):
    """'7.66s', '1m2.4s', '900ms', '2' -> seconds."""
    t = str(text or "").strip().lower()
    if not t:
        return None
    try:
        return float(t)
    except ValueError:
        pass
    total, found = 0.0, False
    for num, unit in re.findall(r"([0-9]*\.?[0-9]+)\s*(ms|s|m|h)", t):
        found = True
        n = float(num)
        total += {"ms": n / 1000.0, "s": n, "m": n * 60, "h": n * 3600}[unit]
    return total if found else None


# A spent daily quota is not a throttle. These are the words the providers use for it, and a
# run that waits on them learns nothing: gemini answers 429 RESOURCE_EXHAUSTED with "You
# exceeded your current quota ... billing details", groq says "tokens per day (TPD)" or a
# "daily limit". A live run burned ten minutes and 31 attempts on that (2026-12-16).
QUOTA_MARKERS = ("exceeded your current quota", "resource_exhausted", "quota_exceeded",
                 "insufficient_quota", "daily limit", "daily quota", "per day", "per-day",
                 "perday", "tokens per day", "billing details", "free tier",
                 # workers ai: "you have used up your daily free allocation of 10,000 neurons"
                 "daily free allocation", "neurons", "out of quota")


def quota_exhausted(body=""):
    """True when the reply says the quota is spent rather than throttled for a moment."""
    text = (body or "").lower()
    if any(marker in text for marker in QUOTA_MARKERS):
        # "per minute"/"per second" inside the same body means throttling, not a spent quota
        if "per minute" in text or "per second" in text or "rpm" in text:
            return False
        return True
    return False


def _retry_after(exc, body=""):
    """Seconds the provider itself asked us to wait, from its headers or its body.

    A per-minute cap cannot be crossed by retrying in two seconds: Groq sends `Retry-After`
    and `x-ratelimit-reset-*`, and its 429 body says "try again in 7.35s". Read all of them
    and take the longest, because the shortest one re-hits the same window (2026-12-16: five
    fast retries could not ride out the cap and a live run died on it).
    """
    hints = []
    headers = getattr(exc, "headers", None)
    if headers is not None:
        for name in ("Retry-After", "retry-after", "x-ratelimit-reset-requests",
                     "x-ratelimit-reset-tokens"):
            try:
                value = headers.get(name)
            except Exception:                                   # noqa: BLE001
                value = None
            if value:
                hints.append(_duration(value))
    if body:
        m = re.search(r"try again in\s*([0-9.]+)\s*(ms|s|m)?", body, re.I)
        if m:
            n = float(m.group(1))
            unit = (m.group(2) or "s").lower()
            hints.append(n / 1000.0 if unit == "ms" else n * 60 if unit == "m" else n)
        m = re.search(r"Retry after (\d+)", body)
        if m:
            hints.append(float(m.group(1)))
    hints = [h for h in hints if h and h > 0]
    return max(hints) if hints else None


def call(messages, *, stage, section=None, max_tokens=1600, temperature=0.35,
         provider=None, attempts=5, timeout=None, json_mode=False):
    """One completion. `json_mode` asks the provider to constrain the reply to JSON.

    Hoping for JSON is what turned a truncated plan into "bad_json at character 5520"
    (2026-12-16): gemini gets responseMimeType application/json, groq gets
    response_format json_object, and a reply that stops on the token ceiling is reported as
    TRUNCATED instead of being handed to a parser.
    """
    provider = provider or _default_provider()
    if provider == GRADING_KEY_PROVIDER and not grading_key_allowed():
        raise LLMError("GRADING_KEY_REFUSED: groq is the key that grades student answers on the "
                       "live platform, so this engine does not spend its quota; supply a gemini "
                       "key (AE_PROVIDER=gemini) or set AE_ALLOW_GRADING_KEY=1 to override")
    last = None
    # a rate limit is waiting, not failing: the run waits on the provider's own advice until
    # this budget is gone, then stops with a reason the host can act on
    rate_budget = float(os.environ.get("AE_RATE_BUDGET", "600"))
    waited = 0.0
    attempt = 0
    boosted = False
    while True:
        attempt += 1
        if aborted():
            raise _Fatal("DEADLINE: %s stopped before attempt %d (%s)"
                         % (stage, attempt, _ABORT_REASON[0] or "run deadline"))
        _space(provider)
        # the attempt is counted when it starts, not when it finishes: a request that never
        # returns must show as a call in flight, not as no calls at all (2026-12-16)
        row = _record_row({"stage": stage, "section": section, "provider": provider,
                           "attempt": attempt, "ok": None, "wait_s": 0.0,
                           "started_at": round(time.time(), 1), "request": None})
        t0 = time.time()
        try:
            if provider == "free":
                model = os.environ.get("AE_FREE_MODEL", "openai")
                free_payload = {
                    "model": model,
                    "messages": messages,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                    "seed": random.randint(1, 2 ** 31 - 1),
                }
                if json_mode:
                    free_payload["response_format"] = {"type": "json_object"}
                res = _post(FREE_URL, free_payload, timeout=timeout)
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
                groq_payload = {
                    "model": model,
                    "messages": messages,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                }
                if json_mode:
                    groq_payload["response_format"] = {"type": "json_object"}
                res = _post(GROQ_URL, groq_payload, timeout=timeout, bearer=key)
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
                # Workers AI has no switch that forces JSON, so json_mode is carried by the
                # prompt: one instruction, and the repair pass covers what it misses
                cf_messages = messages
                if json_mode:
                    cf_messages = list(messages) + [{
                        "role": "system",
                        "content": "Return one complete JSON object and nothing else. No prose, "
                                   "no markdown fences."}]
                res = _post(CF_URL.format(account=account, model=model), {
                    "messages": cf_messages,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                }, timeout=timeout, bearer=key)
                if res.get("success") is False:
                    errors = res.get("errors") or []
                    detail = json.dumps(errors, ensure_ascii=False)[:240]
                    # a refusal is the request or the account, not a moment to retry through
                    if quota_exhausted(detail):
                        raise _Fatal("QUOTA_EXHAUSTED: the cloudflare key has no quota left (%s)"
                                     % detail)
                    raise _Fatal("cloudflare refused the request: %s" % detail)
                result = res.get("result") or {}
                # Workers AI answers in two shapes. The legacy one nests the text in
                # result.response (llama-3.3); the OpenAI-compatible one, which gpt-oss-120b
                # uses, puts it in result.choices[0].message.content. Reading only the legacy
                # shape made every gpt-oss-120b reply look empty on the live host (2026-12-18).
                choices = result.get("choices") or []
                text = ""
                finish = None
                if choices:
                    choice = choices[0] or {}
                    content = (choice.get("message") or {}).get("content")
                    if isinstance(content, str):
                        text = content
                    elif content is not None:
                        text = json.dumps(content, ensure_ascii=False)
                    finish = choice.get("finish_reason")
                if not text:
                    legacy = result.get("response")
                    if isinstance(legacy, str):
                        text = legacy
                    elif legacy is not None:
                        text = json.dumps(legacy, ensure_ascii=False)
                usage = result.get("usage") or {}
                pt = int(usage.get("prompt_tokens") or 0)
                ct = int(usage.get("completion_tokens") or 0)
                # a reply that used its whole ceiling is the only truncation signal when the
                # shape carries no finish reason; without this a truncation reached the parser
                # and read as bad JSON (2026-12-17)
                if not finish and ct and ct >= int(max_tokens):
                    finish = "length"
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
                if json_mode:
                    payload["generationConfig"]["responseMimeType"] = "application/json"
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
            truncated = str(finish or "").lower() in ("length", "max_tokens", "max_tokens_reached")
            if truncated and json_mode:
                # a reply cut off on the ceiling cannot be parsed and cannot be repaired: the
                # ceiling is the problem, so raise it once and ask again (2026-12-16)
                raised = min(max(int(max_tokens), 1) * 2, max_ceiling())
                row.update(model=model, latency_s=round(time.time() - t0, 2),
                           prompt_tokens=pt, completion_tokens=ct, cost_usd=round(cost, 6),
                           ok=False, status=200, finish_reason=finish, request=last_request(),
                           error="TRUNCATED at %d tokens, retrying at %d" % (max_tokens, raised))
                if boosted or raised <= int(max_tokens):
                    raise _Fatal("TRUNCATED: %s hit the %d-token ceiling twice (finish=%s)"
                                 % (stage, max_tokens, finish))
                boosted = True
                max_tokens = raised
                continue
            if not text:
                # a 200 with no text is a shape or a refusal, not something five retries fix:
                # one retry, then a reason that names the stage and the provider
                # (2026-12-18: five attempts, zero tokens, and it looked like quota)
                if attempt >= 2:
                    raise _Fatal("EMPTY_COMPLETION: the %s stage got no text back from %s "
                                 "(finish=%s)" % (stage, provider, finish))
                raise LLMError("empty completion (finish=%s)" % finish)
            row.update(model=model, latency_s=round(time.time() - t0, 2), prompt_tokens=pt,
                       completion_tokens=ct, cost_usd=round(cost, 6), ok=True, status=200,
                       finish_reason=finish, request=last_request())
            return text
        except _Fatal:
            # retrying a truncation at the same ceiling produces the same truncation
            raise
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", "ignore")
            except Exception:  # noqa: BLE001
                pass
            advised = _retry_after(exc, body)
            last = LLMError("HTTP %s: %s" % (exc.code, body[:160]))
            spent_quota = quota_exhausted(body)
            rate_limited = (exc.code == 429 or "rate_limit" in body.lower()) and not spent_quota
            wait = 0.0
            if rate_limited:
                wait = max(1.0, min(float(advised if advised else 20.0), 90.0))
            # one row per request. A 429 used to write two rows, so a single brief call read as
            # five in the job status (2026-12-16); the wait is a field on the row now.
            row.update(latency_s=round(time.time() - t0, 2), ok=False, status=exc.code,
                       wait_s=round(wait, 1), error=str(last)[:200], request=last_request())
            if spent_quota or "FREE_LIMIT" in body:
                # no retry and no waiting: waiting cannot refill a day's quota
                raise _Fatal("QUOTA_EXHAUSTED: the %s key has no quota left (%s)"
                             % (provider, (body or "").strip()[:200] or "no detail"))
            if exc.code == 400 or "BAD_REQUEST" in body:
                # a 400 is the route rejecting the request itself (today: "Invalid model or alias:
                # openai/gpt-6-luna:classic" for any real completion length). Retrying it five times
                # at 46-second spacing burns the whole run and says nothing (2026-12-15 12:57)
                raise LLMError("ROUTE_REJECTED: %s" % body[:160])
            if exc.code == 413 or "PAYLOAD_TOO_LARGE" in body:
                # a too-long prompt is permanent: retrying five times just burns the budget
                raise LLMError("PROMPT_TOO_LONG: the request was over the free route's 16,000-character limit")
            if rate_limited:
                # a per-minute cap is waiting, not failing. Five fast retries cannot cross a
                # 60-second window: sleep what the provider asked for, and keep going until the
                # run's rate budget is gone (2026-12-16: a live run died here at 42 calls)
                if waited + wait > rate_budget:
                    raise LLMError("RATE_LIMITED: %s (waited %.0fs of the %.0fs rate budget)"
                                   % ((body[:120] or "HTTP 429"), waited, rate_budget))
                time.sleep(wait)
                waited += wait
                continue
            if "FREE_LIMIT" in body or exc.code == 402:
                # a 402 is usually the daily cap, but right after a reset it can be a
                # momentary throttle: one short retry, then give up (2026-12-13 03:03)
                if attempt < attempts:
                    # the route spaces replies 45 seconds apart and counts every attempt, so a
                    # flat 5s retry can never land: honour its Retry-after, else wait the window
                    time.sleep(advised if advised else 46)
                    continue
                raise LLMError("FREE_LIMIT: %s" % body[:120])
            if attempt < attempts:
                time.sleep(advised if advised else min(2 ** attempt, 20))
                continue
            raise last
        except Exception as exc:
            last = exc
            row.update(latency_s=round(time.time() - t0, 2), ok=False,
                       error="%s: %s" % (type(exc).__name__, str(exc)[:180]),
                       request=last_request())
            if aborted():
                raise _Fatal("DEADLINE: %s abandoned (%s)"
                             % (stage, _ABORT_REASON[0] or "run deadline"))
            if attempt < attempts:
                time.sleep(min(2 ** attempt, 20))
                continue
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
