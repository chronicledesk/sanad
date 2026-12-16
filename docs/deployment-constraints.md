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
- Gemini has a separate free quota from Groq. When the assignment engine runs again it runs
  on Gemini, not on the grading key.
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
