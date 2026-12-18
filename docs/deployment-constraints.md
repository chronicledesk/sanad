# Sanad deployment constraints

Hard rules and measured limits for this service. Each line comes from something that
actually happened on the live deployment, with the date. Read this before adding a
provider call, a background job, or a second consumer of any free tier.

## Keys and quotas

- **Nothing student-facing may run on the grading key.** The Groq key in the settings
  row `groq_api_key` is the key that grades student answers. On 2026-12-16 one assignment
  engine run spent 42 calls in 15 minutes and hit the per-minute rate limit (HTTP 429,
  `openai/gpt-oss-120b`), which would have starved grading. Any second workload gets its
  own key and its own quota, at any call count. This is a design constraint, not a config
  detail.
- Gemini has a separate free quota from Groq, but it is not a private one: on 2026-12-16 the
  engine exhausted the same Gemini quota that explains pages for students. The explainer is
  itself a workload that needs its own key and quota, exactly like grading.
- So the rule generalises: any workload that makes model calls needs its own key and its own
  quota. That now covers the page explainer, the quiz grader, and the assignment engine, and
  it is why tomorrow's engine run moves to a provider nothing else on the platform uses.
- Free tiers are per-minute and per-day. A workload that needs 40+ model calls is not a
  free-tier workload: either cut the calls or budget for a paid key.

## Assignment engine (mounted at /ae-2f8d41)

- Mounted as a separate WSGI branch via `DispatcherMiddleware` in `app/main.py`. It never
  enters the student request path, and its own exceptions are caught so a failure there
  cannot become a quiz or planner error.
- Environment it needs on the service: `AE_SHARED_SECRET` (gate on every route except
  `/health`), `AE_GROQ_MODEL`, `AE_PROVIDER` (see below), and the key itself through the
  `key_provider` callable: gemini from the process env, groq and cloudflare from settings
  rows. No key is ever read into a transcript, a message or a shell argument.
- `providers.call()` defaults its route to `AE_PROVIDER` or `"free"`, while
  `providers_env.install()` sets the key and model but not `AE_PROVIDER`. Without
  `AE_PROVIDER` pinned, a run holds the right key and still sends requests down the keyless
  free route. The service pins `AE_PROVIDER`; the engine should pin it in `install()`.
- The job registry lives in process memory. The service runs `gunicorn -w 2`, so a status
  poll lands on the other worker roughly half the time and answers "unknown job", and two
  workers could start two runs. Until the registry is backed by a table, submit one job at
  a time and retry polls.
- Each run takes the engine root as its working directory for the duration and restores it
  after; the student app only uses absolute paths.

## Assignment engine: measured numbers (2026-12-16)

- Model: gemini-3.8-flash, the model this service already explains pages with. The key lists
  52 models that support generateContent, all flash-class ones at 1,048,576 input and 65,536
  output tokens.
- Cost per deck on the current build: 13 provider calls for a ten-section brief, against 42 on
  the pre-fix build that hit the Groq rate limit. by_stage for the failed run: brief 5, plan 8.
- Wall clock: about 59 s per call on gemini-3.8-flash (765 s for 13 calls). A full 14 to 18
  call deck is therefore roughly 15 minutes. That number decides whether the engine can ever be
  student-facing behind a request: a student cannot wait 15 minutes, so it has to be a queued
  job with a notification, never a synchronous call.
- Tokens on the failed run: prompt 2,704, completion 6,546.
- Known blocker at that point: the plan stage capped completion at 1,800 tokens, so a
  ten-section plan was truncated at character 5,520 and every retry produced unparseable JSON.

- Assignment engine model on Cloudflare Workers AI: `@cf/openai/gpt-oss-120b`, chosen for cost
  (1,885 neurons per job against 3,072 on the llama 70b) and quality. Fallback if structured
  output fails twice inside one job: `@cf/meta/llama-3.3-70b-instruct-fp8-fast`. The daily free
  allocation is 10,000 neurons, so one job plus one retry fits and a third does not.

## Deploys

- Auto-deploy is off. Every deploy is a manual "Deploy latest commit" in the Render
  dashboard.
- A deploy restarts the service and kills any in-flight engine job. Never deploy while a
  run is going; remove a temporary probe only after the run it served has finished.
- Batch changes. Each deploy costs bandwidth on a 5 GB monthly allowance.
- After a deploy, browsers may hold a stale `app.js` unless static files revalidate.

## Temporary access hooks

- When a check needs a secret that lives only in the service environment, the pattern is a
  temporary in-service probe behind a throwaway key: it reads the secret from the process
  env, forwards it, never returns it, and is removed and verified gone in the same working
  session (route answers 401 through the engine's own gate once the probe is gone).
- Nothing temporary stays mounted between sessions.

## Service shape

- Render free instance: sleeps after about 15 minutes idle and takes 12 to 13 seconds to
  wake. An in-process self-ping keeps it awake during the day.
- `gunicorn -w 2 -k gthread --threads 8 --timeout 300`, so any in-memory state is per
  worker.

## The engine's job store

- Jobs live in Postgres (`engine_runs`, plus `engine_slot` for the one-run lock), passed to
  the engine as `job_store=PgJobStore()` from `app/engine_store.py`. Nothing about a job
  lives in the worker that started it.
- Why: the image runs two gunicorn workers. With the module's in-memory default, a status
  read landed on the worker that did not hold the job and answered `404 unknown job`, and a
  finished deck could only be downloaded from the worker that built it. Observed on 18 Dec
  2026: a job was created and the very next status read reported it unknown.

## Cloudflare Workers AI allocation

- The free allocation is 10,000 neurons a day. The 1,885-neuron estimate for gpt-oss-120b
  was wrong by more than the whole allowance. Measured on 18 Dec 2026, job
  `58fe8bb655de4106b5606d186a50e3be`: 72 calls, 115,217 prompt tokens, 129,781 completion
  tokens, 1,790 seconds, and it still ended on QUOTA_EXHAUSTED with zero slides. One deck
  does not fit in one day's free allocation on this model as the pipeline stands.
- Where it went: `design` 51 calls, `material` 18, `plan` 1, `brief` 1, `review` 1. Of those
  calls, 32 were truncation retries (8 at 1500 tokens, 16 at 2000, 3 at 3000, 5 at 4000), each
  one doubling the ceiling up to 8,000. The design stage is the sink: it asks for a whole slide
  as JSON and gpt-oss spends most of the ceiling on reasoning before the answer, so the reply
  is cut off and retried at double room, repeatedly.
- The 30-minute deadline also bit: the run stopped at `review` with `slides: 0`. A job that
  cannot finish inside the deadline produces nothing, so the deadline and the call budget have
  to be planned together, not separately.
- The provider's documented behaviour: Workers AI limits reset daily at 00:00 UTC, and the
  dashboard is the place to read current usage. That is the rule to plan by.
- Two observations on 18 Dec 2026 do not fit it, and they are recorded here as observations
  with no explanation attached, not as a rule:
  - 07:38 UTC: a job failed on its first call with `QUOTA_EXHAUSTED`, 7.6 hours after midnight
    UTC. The previous day's last spend was 10:52 UTC on 17 Dec.
  - 11:14 UTC: a one-token call returned 200 on the same account, 24 h 22 min after that spend.
- So the documented reset and what the account did disagree, and the reason is unresolved. An
  earlier "rolling 24 hours from spend" reading was a guess from these two points and is
  withdrawn: two observations cannot tell a rolling window from a delayed accounting update, a
  per-model bucket, or something else.
- Whatever the cause, the cheap precheck stays: read the probe's `quota` op before posting a
  job. It spends one output token and separates "spent" from "open". If it ever reports spent
  when the documentation says the allowance should be fresh, capture the exact provider error
  code and the account's usage from the dashboard before retrying, so the next discrepancy has
  evidence rather than another theory.

## Workers AI reply shape

- Two shapes come back from `POST /accounts/{id}/ai/run/{model}`: the legacy one carries the
  text in `result.response` (llama-3.3-70b), the OpenAI-compatible one carries it in
  `result.choices[0].message.content` (gpt-oss-120b). Reading only the first made every
  gpt-oss reply look empty: on 18 Dec 2026 a job failed the brief stage five times with
  `empty completion (finish=None)` and 0/0 tokens, while a one-token probe on the same model
  returned 200 in the same minute. `engine/providers.py` now reads both, and takes
  `choices[0].finish_reason` when the reply has one.
- `calls`, `stage` and `seconds` in a job status are written when the run finishes, so a
  running job reports zeros until it ends. Read `status` and nothing else mid-run.
- The fix lives in this repo only. A new engine archive overwrites `engine/providers.py`, so
  before mounting one, check that the both-shapes read is still there (`result.get("response")`
  falling back to `result["choices"][0]["message"]["content"]`). The signal that it is missing
  is `_p?op=cfcall` returning empty text, or a job failing the brief stage with
  `empty completion (finish=None)` and 0/0 tokens. The engine agent is folding the fix into its
  own repo with a test; until that ships, re-apply the patch after each archive.

## Engine version and the model choice

- Mounted 18 Dec 2026: engine archive 7e1b315 (repo), commit `946d2dc`. It sizes the token
  ceiling per model in one place (a reasoning model starts with room for thinking plus answer,
  design 6,000 rather than 2,000, and truncation doubles once), removes the design step's own
  retry loop, and forecasts the calls still to come after every step so a run stops early
  instead of spending 72 calls to arrive empty at review.
- `AE_CF_MODEL` is back to `@cf/meta/llama-3.3-70b-instruct-fp8-fast` (set 18 Dec 2026
  14:40 Cairo). The 10-call, 3,072-neuron budget was measured on llama, and llama is not a
  reasoning model, so the ceiling covers the answer. gpt-oss can return once the design stage
  budgets for reasoning and one real deck has been produced on llama.
- `engine/qa/cfshapes_test.py` in the archive defines CF_ENV and never applies it, so on a
  machine with no Cloudflare token it fails check 1 and then hangs in the retry backoff. The
  mounted copy sets `os.environ.update(CF_ENV)`; the archive itself needs the same one-line fix.
