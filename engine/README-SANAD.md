# assignment engine — drop-in module for Sanad

Everything the module needs to run is in this archive. The integration spec is
`sanad_engine/SPEC.md`; this file is the five-line version.

## Dependencies
- Python 3.10+
- `python-pptx`, `Pillow` (`pip install python-pptx Pillow`)
- Noto Sans Arabic fonts on the host: `/usr/share/fonts/truetype/noto/NotoSansArabic-{Regular,Bold}.ttf`
  (Debian/Ubuntu: `apt-get install fonts-noto-core`). Without them Arabic measures wrong and the
  layout gate refuses the deck.
- Optional: LibreOffice (`soffice`) only if you want the PDF. The PPTX does not need it.

## Mount
```python
from sanad_engine import create_app
ae_app = create_app(key_provider=get_key, job_store=my_store)
# get_key(name) answers for "groq", "groq_model", "gemini", "gemini_model",
#   "cloudflare", "cloudflare_model", "cloudflare_account_id"; None for anything else.
# my_store: optional, six methods documented in sanad_engine/stores.py, so job state can live in
#   your own table instead of the process. Omit it for a single worker.
# werkzeug.middleware.dispatcher.DispatcherMiddleware(app.wsgi_app, {"/internal/assignment-engine": ae_app})
```

## Verify before exposing anything
```bash
python -m sanad_engine.selftest      # no model call, no quota, four checks
```

## One run, no server
```python
from sanad_engine import generate
r = generate("إعادة التأهيل بعد جراحة إعادة بناء الرباط الصليبي الأمامي، من 10 إلى 12 سلايد",
             key_provider=get_key)
open("/tmp/deck.pptx", "wb").write(r["pptx"])
```
`r` also carries `reason`, `calls`, `tokens`, `by_stage`, `seconds`, `slides`, `review` and
`flagged`.

`generate()` (and the job body) also takes a structured brief, which costs no model call:

```json
{"brief": {"course": "...", "topic": "...", "slide_range": [10, 12], "language": "ar"}}
```

## Which provider it may spend
The engine goes to **cloudflare first**, then gemini, then groq. Workers AI is the one provider
nothing else in the product uses, so the engine cannot collide with the quota that grades
student answers (groq) or the one that explains pages (gemini); both collisions happened on
2026-12-16 and each one cost a day's run. Groq is refused outright unless the deployment says
that key is not the grading one:

```
AE_PROVIDER=cloudflare      # or leave unset: cloudflare is chosen when its key, account and model id exist
CF_API_TOKEN=...            # the engine's own Workers AI token
CF_ACCOUNT_ID=...
AE_CF_MODEL=@cf/meta/llama-3.3-70b-instruct-fp8-fast
AE_ALLOW_GRADING_KEY=1      # only if this groq key is not the grading key
```

Without a usable provider the job fails with a plain reason naming what is missing, rather
than spending a quota it should not touch.

Workers AI answers in two shapes, and the engine reads both: the legacy `result.response` that
llama-3.3 uses, and the OpenAI-compatible `result.choices[0].message.content` that gpt-oss-120b
uses, with `finish_reason` taken from `choices[0]` when it is there. A 200 with no text at all is
retried once and then reported as `EMPTY_COMPLETION` naming the stage and the provider.

**What Workers AI costs in reliability.** It has no switch that forces JSON, so `json_mode`
there is one extra system instruction ("return one complete JSON object and nothing else") and
the engine leans on three things that were built for exactly this: `parse_json` strips markdown
fences and finds the object inside prose; a reply that will not parse goes back once with the
parser message and its last 600 characters; and a reply cut off on the ceiling is reported as
`TRUNCATED` rather than as bad JSON. The cost is one extra call when a repair is needed, and a
stage failure with the reply's tail in the status when a model produces invalid JSON twice. The
context window is per model and smaller than gemini's, so on a small Workers AI model the
batched calls (`AE_BATCH`, `AE_DESIGN_BATCH`, `AE_CRITIC_BATCH`) may need to go down to 2 or 1.

## When the quota is spent, not throttled
A spent daily quota is not a throttle. When the provider's own wording says the quota is gone
("You exceeded your current quota", `RESOURCE_EXHAUSTED`, "tokens per day", "daily limit",
"free tier"), the run stops at once with `QUOTA_EXHAUSTED` and the provider name, without
retrying and without waiting: a live run spent ten minutes and 31 attempts learning that
(2026-12-16). `Retry-After` waiting is kept for real throttling only, and a body that mentions
"per minute", "per second" or RPM is read as throttling even when it also mentions a quota.

## What a deck costs
Measured with the model replayed, so the count is the engine's own state machine
(`python3 qa/callcount_test.py`), on an eight-section deck:

| stage | calls | note |
| --- | --- | --- |
| brief | 0 or 1 | 0 when the payload carries the fields |
| plan | 1 | up to 3 if the plan check rejects it |
| sources | 0 | two open-access sources, no model |
| material | 1 per 4 sections | `AE_BATCH` |
| phases | 0 | read out of the protocol text by regex |
| design | 1 per 3 sections | `AE_DESIGN_BATCH` |
| review | 2 per 4 sections | two independent votes per section, always |
| rewrite / recheck | 1 per rejected section / 2 per 4 rewritten | only when the critic rejects |

**Ten calls for eight sections**, and the plan asks for the bottom of the range the gate accepts
(eight sections for a 10..12 brief) because every section costs three more calls.

## What one deck costs in neurons
Cloudflare's free allocation is **10,000 neurons a day**, reset at 00:00 UTC
(developers.cloudflare.com/workers-ai/platform/pricing, read 2026-12-17). The same page gives the
rate per model, and output is what costs:

| model | neurons per M input | neurons per M output |
| --- | --- | --- |
| `@cf/meta/llama-3.3-70b-instruct-fp8-fast` | 26,668 | 204,805 |
| `@cf/openai/gpt-oss-120b` | 31,818 | 68,182 |
| `@cf/meta/llama-3.1-8b-instruct-fp8-fast` | 4,119 | 34,868 |

A measured eight-section deck, characters counted and tokens estimated at 3.2 characters per
token (mixed Arabic and JSON):

| case | calls | tokens in / out | llama-3.3-70b | gpt-oss-120b |
| --- | --- | --- | --- | --- |
| every section accepted | 10 | 38k / 10k | 3,072 (31% of a day) | 1,885 (19%) |
| one section rejected once | 13 | 42k / 11k | 3,350 (34%) | 2,078 (21%) |
| every section rejected once | 22 | 56k / 14k | 4,308 (43%) | 2,708 (27%) |

So one full job, including a rewrite round on every section, fits inside a single day with room
for a second attempt. Before this pass the same clean deck cost 14 calls and 3,285 neurons, and
the live run that reached assembly used 60 calls.

The model id is the deployment's choice, not the package's. `@cf/openai/gpt-oss-120b` costs 40%
fewer neurons for the same job than the 70B llama, because its output rate is a third; that is
the cheapest way to buy headroom without touching the pipeline.

## Sources: two of them, and a report when they fail
Europe PMC is the rich source: the plan's section keys are searched and the open-access full
texts are pulled. It also answers 503 in bursts, so every request retries 5xx, 429 and timeouts
with backoff (four attempts, 1.5 s doubling), and a 4xx that is not 429 is taken as an answer
(this article has no full text) and not retried.

**PubMed E-utilities is the second source.** When Europe PMC does not produce enough, the module
runs `esearch` for ids and one `efetch` for the abstracts, and keeps the ones whose abstract is
long enough to quote (80 words) and whose title answers the brief. Abstract-only source sets are
marked in the manifest (`kind: abstract`) and called out in the report, because quotes from an
abstract are shorter and the material stage has less to work with.

A failure at this stage says what happened, which the old `sources stage failed: sources` did not:

```
sources stage failed: sources: 3 usable sources (need 3); Europe PMC: 2 queries, 4 hits,
2 full texts tried, rejected [fetch failed (HTTP 404) x2, off-topic x1, no pmcid x1];
errors: HTTP 503 after 4 attempts x1; PubMed: 2 queries, 3 hits, 3 abstracts kept, ...
```

The same report is on the job state as `sources_report`.

## A reasoning model costs reasoning
A model that thinks before it writes spends most of a ceiling on the hidden reasoning, so a
ceiling sized for the answer alone truncates every call: on 2026-12-18 gpt-oss-120b turned a
1,500-token design ceiling into 32 truncation retries in one stage and no deck.

The engine now sizes the ceiling per model. A model whose id looks like a reasoning one
(`gpt-oss`, `deepseek-r1`, `qwq`, `glm-5`, `nemotron`, `kimi-k2`, `thinking`) gets three times
the base ceiling, floored at base + 2,500 and capped by `AE_MAX_CEILING` (12,000):

| call | llama-3.3-70b (no reasoning) | gpt-oss-120b (reasoning) |
| --- | --- | --- |
| plan | 2,500 | 7,500 |
| material | 1,500 | 4,500 |
| design | 2,000 | 6,000 |
| review, per section | 700 | 2,100 |

`AE_REASONING=1` or `0` overrides the name test for a model the list does not know.

A truncation is retried **once** at twice the ceiling and then that section is reported, not
retried again: one pass per design step, one retry of that step, and no loop inside it.

## Planning the deadline, not just enforcing it
The deadline is checked against a forecast as well as the clock. After each step the module
estimates the calls still to come (two design tries per section without a spec, two review votes
per batch, one rewrite per rejected section, a recheck pair per batch, assembly), multiplies by
the measured seconds per call, and if that lands past `deadline_s` it stops early and says so:

```
{"status": "failed",
 "reason": "stopped on the run's own limit (forecast: 6 calls left at 18.4s each needs about
            290s, past the 1800s deadline (stopped at the design stage)); the deck was not assembled",
 "budget": {"calls": 42, "seconds_per_call": 18.4, "calls_left": 6, "forecast_s": 1063}}
```

A run that cannot finish now stops and reports, instead of spending a day's allowance to arrive
empty (2026-12-18: 1,790 s of 1,800, 72 calls, zero slides).

## Tokens and limits per call
Every stage that reads JSON asks the provider to constrain the reply to JSON: gemini gets
`responseMimeType: application/json`, groq and the keyless route get
`response_format: {"type": "json_object"}`. Cloudflare Workers AI has no equivalent switch and
is left unconstrained.

A reply that stops on the token ceiling is reported as `TRUNCATED`, never as "bad JSON": the
call is retried once at twice the ceiling, and if it truncates again the stage fails with that
reason. Workers AI reports no finish reason, so there a reply that used its whole ceiling is
read as truncated from its usage. The repair pass for an unparseable reply also asks for twice
the room, because re-asking at the same ceiling truncates in the same place. A reply that will not parse at all is handed back to the model once with the parser
message and its last 600 characters, and if that fails too the stage fails with the parser
message and the last 200 characters in the job status.

A plan that comes back with the wrong number of sections is told so, with the number it
returned and the range wanted ("You returned 7 sections. Return between 8 and 12 sections."),
in the deck's own language; the retry used to re-ask the same question.

Ceilings are sized for the worst case, because 1800 tokens cut a ten-section plan off
mid-object on 2026-12-16: `AE_PLAN_TOKENS` 2500, `AE_MATERIAL_TOKENS` 1500, `AE_DESIGN_TOKENS`
2000, `AE_CRITIC_TOKENS` 700 per section in a review call, brief 800. A measured eight-section
plan is about 1,400 completion tokens, so these are ceilings with room, not targets, and a
truncation still doubles the ceiling once before it gives up.

## Timeouts, and the watchdog that ends a run
Every provider request has a total wall-clock cap: `AE_HTTP_TIMEOUT`, default **90 s**, handed
to the HTTP client as its socket timeout and enforced again here as a total, so a connection
that drips bytes cannot outlive it. A timeout is a retryable error, not a hang.

`deadline_s` (default 900, the host passes its own) is enforced by a watchdog, not only between
calls. When it passes, every request in flight is abandoned within a fraction of a second and
the stage fails with a reason naming it:

```
{"status": "failed",
 "reason": "DEADLINE: the plan stage was stopped at the run deadline (1800s). ...",
 "stage": "plan", "calls": 1, "in_flight": 1, ...}
```

A request is counted when it **starts**, so a call that never returns shows as `calls: 1` with
`in_flight: 1` rather than as no calls at all. The first request of a call, and any failed one,
is logged with its URL (key redacted) and its exact body, so a rejected or malformed body is
visible in the status instead of silent.

## When the provider says slow down
A 429 is treated as waiting, not failing. The module reads the wait the provider itself asks
for (`Retry-After`, `x-ratelimit-reset-*`, or the "try again in 7.35s" in the body), sleeps it,
and retries until the run's own rate budget is gone:

```
AE_RATE_BUDGET=600          # seconds a single call may spend waiting, then it stops with RATE_LIMITED
```

A per-minute cap is crossed by waiting, not by five fast retries: a live run died at 42 calls
on exactly that (2026-12-16).

## What the job status reports
`status`, `reason`, `slides`, `provider`, `review`, `flagged`, and now `calls`, `tokens`
(`prompt`, `completion`), `by_stage`, `seconds`, `stage` (the stage that failed), `waits` and
`waited_s` (rate-limit waits, which are time, not calls), `in_flight` (attempts that started and
never finished), `errors` (a count per distinct failure message), and `requests` (the first
request of the run and any failed one, URL with the key redacted plus the exact body). One row in the provider log is one request, so `calls` is what the provider
actually saw, and one deck's real cost against a daily limit is data rather than an estimate.

## What not to touch
`out/` and `sources_*` are working directories the engine creates per run. The module gives each
run its own temp directory and deletes it, so the host filesystem needs nothing from you.
