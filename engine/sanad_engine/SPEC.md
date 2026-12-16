# Assignment engine — integration spec for Sanad

One brief in, one assembled PowerPoint out. This module is the pipeline; it is not a route, a
student feature, or a second copy of anything Sanad already runs.

## 1. Entry points

```python
from sanad_engine import generate, create_app

result = generate(brief_text, key_provider=get_key, max_calls=60, deadline_s=900)
# result: {ok, reason, pptx, pdf, slides, review, flagged, provider, calls, seconds}
# pptx / pdf are BYTES. Nothing is returned as a path.

app = create_app(key_provider=get_key)      # plain WSGI callable, mount wherever you like
```

`generate` never raises for a pipeline failure: it returns `ok=False` and a one-sentence `reason`
that a student could act on. `pptx` is `None` when nothing was assembled.

## 2. The key is handed in, not read from a fixed name

Primary path, and the one that fits the settings-row rotation:

```python
def get_key(provider_name):
    if provider_name == "groq":
        return settings.get("groq_api_key")        # your Postgres row, decrypted
    if provider_name == "gemini":
        return os.environ.get("GEMINI_API_KEY")
    if provider_name == "cloudflare":
        return os.environ.get("CF_API_TOKEN")
    if provider_name == "cloudflare_account_id":
        return os.environ.get("CF_ACCOUNT_ID")
    return None
```

**Agreed supply (2026-12-16):** Sanad passes the callable. Gemini comes from their environment,
Groq from the Postgres settings row, and cloudflare plus cloudflare_account_id from two rows they
are adding. The environment names below are a fallback for local debugging only.

**The model id is configuration too, and this module carries no default for it.** A guessed id is
what failed the first live run with `BAD_REQUEST Invalid model or alias`. The callable is asked for
it under these names, and a missing one is reported in one sentence rather than replaced by a guess:

| provider | ask the callable for | or set |
| --- | --- | --- |
| groq | `key_provider("groq_model")` | `AE_GROQ_MODEL` |
| gemini | `key_provider("gemini_model")` | `AE_GEMINI_MODEL` |
| cloudflare | `key_provider("cloudflare_model")` | `AE_CF_MODEL` |

The host's proven value for the Groq key is `openai/gpt-oss-120b`, which is what its own grading
call uses against `https://api.groq.com/openai/v1/chat/completions`. It is supplied by the
deployment, not carried in this package.
Environment names it will read if the callable returns nothing (nothing else is read):

| provider | key | account |
| --- | --- | --- |
| groq | `GROQ_API_KEY` | — |
| gemini | `GEMINI_API_KEY`, `GOOGLE_API_KEY` | — |
| cloudflare | `CF_API_TOKEN`, `CLOUDFLARE_API_TOKEN` | `CF_ACCOUNT_ID`, `CLOUDFLARE_ACCOUNT_ID` |

Optional: set `AE_PROVIDER=groq|gemini|cloudflare|free` to pin one provider instead of the default
order (groq, then gemini, then cloudflare). The keyless route is only used when `AE_PROVIDER=free`
or `AE_ALLOW_KEYLESS=1` is set explicitly; otherwise a missing credential is reported, not silently
swapped for a public endpoint.

The key is placed in `os.environ` for the duration of the run and restored afterwards, because the
engine's provider client reads it there. It is never logged, returned, or written to disk.

## 3. Routes (all under one prefix, nothing in the student UI)

**Agreed mount (2026-12-16):** the host mounts this app under `/ae-2f8d41`, and the app itself
answers under `/assignment-engine`. So the public URLs are:

```
GET  /ae-2f8d41/assignment-engine/health
POST /ae-2f8d41/assignment-engine/jobs
GET  /ae-2f8d41/assignment-engine/jobs/<id>
GET  /ae-2f8d41/assignment-engine/jobs/<id>/file
GET  /ae-2f8d41/assignment-engine/jobs/<id>/pdf
```

The prefix is the host's to change; nothing inside the module hardcodes it.

| method | path | body | response |
| --- | --- | --- | --- |
| GET | `/assignment-engine/health` | — | `200 {ok, service, provider}` — no model call, safe for uptime checks |
| POST | `/assignment-engine/jobs` | `{"brief": "...", "max_calls": 60, "deadline_s": 900}` | `202 {ok, job_id}` |
| GET | `/assignment-engine/jobs/<id>` | — | `200 {status: running|done|failed, ok, reason, slides, review, flagged, provider, calls, seconds}` |
| GET | `/assignment-engine/jobs/<id>/file` | — | `200` pptx bytes |
| GET | `/assignment-engine/jobs/<id>/pdf` | — | `200` pdf bytes |

Auth: `AE_SHARED_SECRET` is the agreed secret variable and `X-AE-Secret` the agreed header. When
the variable is set, every route except `/health` requires the header and answers `401` otherwise;
leave it unset only behind your own gate. Sanad's re-check list includes calling the route without
the header and expecting `401`.

Errors: `400` for a missing or too-short brief or a body that is not JSON, `429` when a run is
already in progress, `404` for an unknown job or a file that is not ready, `500` only for a bug in
the module itself. A failing run is reported as `status: failed` with a `reason`; it never raises
into your error handling.

## 4. What it enforces itself

- **Provider-call cap**: `max_calls` (default `AE_MAX_CALLS` or 60) counts calls the module makes;
  the run stops at the cap and reports it. This is not the caller's responsibility.
- **Wall-clock bound**: `deadline_s` (default `AE_DEADLINE_S` or 900) stops the run mid-pipeline.
- **One run at a time**: the registry runs a single job and answers `429` to a second submission,
  so one proof cannot burn the tier.
- **No shared state**: every run gets its own temporary working directory, deleted when the run
  ends; nothing is written outside it.
- **Isolation**: the module imports the engine, never the host app. No student, quiz or planner
  code path is touched, and no failure inside a run can surface as one of their errors.

## 5. Measured resources

- Peak RSS 51 MB for the full deck build (12-slide Arabic deck, python-pptx + PIL + fonts).
- Assembly and the layout gate: 0.3 s.
- Provider latency dominates. On a free keyless route that spaces replies 45 s apart, a full
  brief is 40–60 minutes. On Groq or Gemini free tiers the limits are per minute rather than per
  45 seconds, so the same brief should land in roughly 5–15 minutes; that figure is an estimate
  until one run is measured on your key.
- Memory is flat per run; the deck bytes are the only large object (≈75 KB per 12-slide deck).

## 6. How to verify without disturbing a student

```bash
python -m sanad_engine.selftest
```
It checks, with no model call and no quota spent: the app answers, the shared-secret header is
enforced, a job is accepted, and a missing credential produces a plain reason instead of an
exception. All four pass today.

Then one live run, which is the end-to-end proof:
```bash
python -c "from sanad_engine import generate; r=generate('إعادة التأهيل بعد جراحة إعادة بناء الرباط الصليبي الأمامي، من 10 إلى 12 سلايد', key_provider=get_key); print(r['ok'], r['reason'], r['calls'], r['seconds'], len(r['pptx'] or b''))"
```
Run it once, look at the deck, and check `calls` against your own provider dashboard.

## 7. What Sanad needs to provide

1. A mount point for the WSGI app, on a route no student UI links to.
2. `AE_SHARED_SECRET` (or your own auth in front) and the header name if you use a different one.
3. The `key_provider` callable, wrapped so that nothing it raises can reach the quiz or planner
   handlers. It is called with `groq`, `gemini`, `cloudflare` and `cloudflare_account_id`.
4. Persist the bytes you receive. Agreed: Sanad stores the produced file in its own table, so a
   restart cannot turn a finished job into a 404. The module's job table is memory-only with a
   one-hour TTL and is not a store of record.

   **Fixed in this archive:** `create_app(key_provider=..., job_store=...)` takes a host store, so
   job records and produced bytes live where the host wants them and every worker sees the same
   job. The in-memory table stays as the default for a single process. A store is any object with
   six methods, documented in `sanad_engine/stores.py`:

   ```
   claim() -> bool              # atomic across processes; the one-run rule
   release()
   create(job_id, meta)
   update(job_id, **fields)
   get(job_id) -> dict | None
   put_file(job_id, kind, blob) / get_file(job_id, kind) -> bytes | None
   ```

   In Postgres, `claim` is `INSERT ... ON CONFLICT DO NOTHING` on a single-row lock table or
   `pg_try_advisory_lock`; the rest are one row per job with two `bytea` columns. The module only
   ever calls those six methods, so nothing else needs to match.
5. The exact provider you want pinned, if you want one (`AE_PROVIDER`).

## 8. Not included, on purpose

No student-facing surface, no queue beyond one worker, no retries beyond the engine's own, no
grading calls, no writes to any table of yours, and no polling of any external service.
