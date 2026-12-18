## 0. FIXED (root cause of the dead alias): the provider was never pinned
`providers.call()` defaulted to `os.environ.get("AE_PROVIDER", "free")` while `install()` set the
key and the model id but never `AE_PROVIDER`. The pipeline's brief stage asks for a call without
naming a provider, so a deployment holding a Groq key and a Groq model id still sent that call to
the keyless route, which answered with a dead alias. Fixed two ways, both in the repo:
`install()` now pins `AE_PROVIDER` and restores it afterwards, and `call()` picks its default from
the credentials present (groq, then gemini, then cloudflare) before falling back to keyless.
Verified: with a dummy Groq key installed, the call now reaches Groq and answers 401 Invalid API
Key instead of the public route's alias error, and the environment is restored afterwards.

# Findings from reading the module against a two-worker host

Batched for the archive after the host run reports (main, 2026-12-16 13:05). Nothing here is
shipped yet. Each entry says what breaks, how it shows up, and the fix.

## 1. A render failure overwrites its own reason (cosmetic, not fatal)
If the host has no LibreOffice, the `render` step raises, the run stops, and because the pptx
already exists the result comes back `ok=True` with `reason` overwritten by "built, every section
passed review". The deck is correct and the PDF is simply absent, so nothing is lost, but the
report hides why. Fix: keep the render error in a `notes` field instead of overwriting `reason`.

## 2. `file()` assumes a `status` key in the store record
`Registry.file` reads `job["status"]`. A host store that returns a partial record raises KeyError
and the route answers 500 instead of 404. Fix: `job.get("status")`.

## 3. Bytes must come back through `get_file`, not inside the record
The API reads files only through `store.get_file(job_id, kind)`. A Postgres store that returns the
blob inside `get()` will 404 every download. The spec says this, but the failure is silent.
Fix: if `get_file` returns None, fall back to a `pptx`/`pdf` key on the record.

## 4. `claim()` is the whole one-run rule
The in-memory store also refuses when the job table is full. A host store that implements `claim`
as `return True` would allow concurrent runs and double provider spend. The spec says `claim` must
be atomic; the module cannot check that it is. Fix: nothing in code can; it belongs in the spec and
in their review checklist, which already includes it.

## 5. A brief that produces no sections still reports "not built"
`plain_reason(st)` is called when no deck exists. If a host store ever reports a job whose state was
lost, this is the branch that runs; it is a plain sentence today, so this is only a note.

## 6. What is still unproven from here
Imports, selftest, store contract and provider request shape are proven from a clean extract. A
full brief, the review loop against a live model, and the deck's visual quality are not: no key is
reachable from this sandbox, so the host run is the first real confirmation.

## 7. The 900 s deadline, not the call cap, bounds a live run (kills a rerun that only raises max_calls)
`Registry.__init__`, `api.create_app` and `runner.generate` all default `deadline_s` to 900, and
`submit()` uses `deadline_s or self.deadline_s`. Raising only `max_calls` leaves the deadline at
900 s. The host measures 17 s per call, so 900 s buys about 52 calls: the run stops mid-review with
"stopped on the run's own limit (deadline 900s)" and no deck. Fix: `AE_DEADLINE_S=1800` on the
host, or `deadline_s` in the job body. A clean 10-section deck needs ~714 s.

## 8. The job status hides token spend
`providers.LOG` records `prompt_tokens`, `completion_tokens` and `latency_s` per attempt, but
`Registry._work` reports only `calls` and `seconds`. A student's free tier is limited by tokens per
day, not calls, so the status should carry summed prompt and completion tokens (and the slowest
stage) for the run to be answerable from data.

## 9. Call ledger for one deck (from driving `make.next_step`, matches the 40-call stop)
brief 1 (only because the API takes brief text) · plan 1 (up to 3) · sources 0 · material 1 per
section (+1 retry per unusable batch) · phases 0 · design 1 per section (+1 retry, max 3 tries) ·
review 2 per section · rewrite 1 per rejected section (max 2 rounds) · recheck 2 per rewritten
section · decide/assemble/render 0. Totals: 10 sections clean 42, 12 clean 50; one rewrite round
on every section 72 / 84; both rewrites used and still rejected 82 / 98.
Cuts that keep the gate: review 3 sections per critic call (20 -> 8), material 3 per call
(10 -> 4), design 2 per call (10 -> 5), no brief call on a structured payload. 42 -> 18 for a
10-section deck. Trade-off: a malformed batch reply sends its sections to per-section retries, so
a bad model day can cost more than batching saves. Single-section material asks for 4200 tokens,
which is sized for a four-section batch; 1500 there and 2000 for design cuts wall clock only.

## 10. Archive hygiene
The module archive carries 34 gathered source files from earlier briefs, `run1.log`, the `qa/`
fixtures and one 0-byte tracked asset (`assets/cand_ACLI_sports_type.svg`, referenced by no code).
None of it is read by the module, which builds its own per-run sources folder. Leave them out of
the next archive. The tarball also packed `README-SANAD.md` twice (once as a file, once as a
self-referential hardlink), which is why its entry count is one higher than its file count; it
extracts cleanly, but the duplicate should go.

## 11. What the 2026-12-16 14:10 archive changes (the post-run batch)
1. **Calls cut.** material 3 sections per call, design 2, review 3 (still two votes per
   section), and no brief call when the payload carries the fields. Measured with the model
   replayed (`qa/callcount_test.py`): 14 calls for an eight-section deck, about 18 for ten,
   against 42 before.
2. **429 is waiting.** The module reads the provider's own wait (`Retry-After`,
   `x-ratelimit-reset-*`, "try again in 7.35s") and keeps waiting inside `AE_RATE_BUDGET`
   (600 s) instead of five fast retries; past the budget it stops with `RATE_LIMITED` and a
   plain reason. `qa/retry_test.py` pins it.
3. **Token ceilings** per call: plan 1800, material 1500, design 2000, review 900 per section.
   A real run used at most 443 completion tokens on a material batch, so these are ceilings.
4. **Provider policy.** gemini first, then cloudflare, then groq. Groq is the grading key and is
   refused unless `AE_ALLOW_GRADING_KEY=1`. `AE_PROVIDER` still overrides everything.
5. **The call counter works.** `run.collect()` used to clear `providers.LOG`, which is what the
   module counts calls with: the counter, and the `max_calls` cap built on it, read zero after
   the first step. A live run reached 42 calls with a cap of 40 in force.
6. **The job status carries cost.** `tokens` (prompt, completion) and `by_stage` alongside
   `calls` and `seconds`.
7. **Archive hygiene.** `pack_module.sh` builds the tarball from `git ls-files` with `out/`,
   `sources_*`, `run1.log` and the dead 0-byte svg left out, so there is one entry per file and
   no duplicate hardlink. `run1.log` and the dead svg are gone from the tree.
8. **Proof that the wiring holds:** `qa/api_proof_test.py` drives the real routes with the model
   replayed: a structured brief is accepted, a second run is refused, the job finishes, the
   status carries calls/tokens/by_stage, the review passes and the pptx comes back as bytes.

Still unproven from here: the same run against a live model, and the deck's visual quality.

## 12. What the 2026-12-16 14:40 archive changes (structured output and the truncation)
1. **JSON is asked for, not hoped for.** gemini `responseMimeType: application/json`, groq and
   the keyless route `response_format: {"type": "json_object"}`. Cloudflare has no switch.
2. **A truncation is a truncation.** A reply that ends on the ceiling is retried once at twice
   the ceiling, then reported as `TRUNCATED`. It is never handed to the parser to become
   "bad JSON at character 5520" (the live gemini plan failure on 2026-12-16).
3. **Ceilings raised** for every structured call: plan 4000 (was 1800, which cut a ten-section
   plan off mid-object), material 2500, design 3000, review 1200 per section, brief 800.
4. **Repair pass.** A reply that will not parse goes back once with the parser message and its
   last 600 characters; if it fails again the stage error carries the message and the last 200
   characters, and `runner` puts that in the job `reason` (now 400 chars, plus `stage`).
5. **One row per request.** A 429 wrote two rows (the failure and the wait), which is why a
   brief stage with one completion read as five calls. Waits are now a field on the row, and the
   status reports `waits`, `waited_s` and `errors` next to `calls` and `by_stage`.
6. **Tests:** `qa/structured_test.py` (json shaping per provider, truncation retry and the fatal
   stop, one-row-per-429, the repair pass, the ceilings) and `qa/retry_test.py` both pass;
   `qa/callcount_test.py` still measures 14 calls for eight sections, `qa/api_proof_test.py`
   still returns a deck through the real routes.

Still unproven: a live model run at these ceilings, and the deck's visual quality.

## 13. What the 2026-12-16 15:20 archive changes (the hang)
A live gemini job sat "running" for 33 minutes with calls 0, by_stage empty and its own 1800 s
deadline unfired: the first request never returned and nothing interrupted it.

1. **Per-request cap.** `AE_HTTP_TIMEOUT`, default 90 s, handed to the HTTP client as its socket
   timeout and enforced as a total in `_post`, which runs the request in a thread and walks away
   from it. A timeout is retryable, not fatal.
2. **Watchdog.** `runner.generate` starts a `threading.Timer(deadline_s)` that calls
   `providers.abort()`. Every request in flight gives up within a fraction of a second, every
   retry refuses to start, and the stage fails with `DEADLINE: the <stage> stage was stopped at
   the run deadline (Ns)` plus `stage` in the status.
3. **Attempts counted at start.** Each attempt appends its own row before the request is sent
   and updates it on the way out, so a hung call shows `calls: 1` and `in_flight: 1`.
4. **The request body is visible.** `_post` keeps the URL (key redacted) and the exact body of
   the first attempt and of any failed one; the status carries them under `requests`.
   `qa/watchdog_test.py` prints the gemini body: `contents` with the user parts,
   `systemInstruction`, and `generationConfig: {temperature, maxOutputTokens,
   responseMimeType: "application/json"}`. Google's REST JSON-mode cookbook uses the snake_case
   spelling `response_mime_type`; the API accepts the canonical `responseMimeType` name, and if
   it does not, the status now shows the body and the 400 instead of hanging.

Still unproven: a live gemini run at these settings, and the deck's visual quality.

## 14. What the 2026-12-16 15:45 archive changes (spent quota vs throttle, cloudflare first)
1. **QUOTA_EXHAUSTED is its own outcome.** When the body says the quota is spent ("You exceeded
   your current quota", `RESOURCE_EXHAUSTED`, "tokens per day", "daily limit", "free tier"), the
   call fails immediately with `QUOTA_EXHAUSTED: the <provider> key has no quota left (...)`, the
   run stops at that stage with `quota_exhausted: true` in the status, and there is no retry and
   no wait. A live run burned ten minutes and 31 attempts waiting on a spent gemini day.
   `Retry-After` waiting stays for real throttling; a body naming "per minute", "per second" or
   RPM is throttling even if it also mentions a quota.
2. **Cloudflare Workers AI is the engine's own provider, and first in the order:**
   `PREFERENCE = ("cloudflare", "gemini", "groq")`, mirrored in the inference path. groq stays
   behind `AE_ALLOW_GRADING_KEY=1`.
3. **What that costs in reliability, plainly:** Workers AI has no forced-JSON switch. `json_mode`
   there is one extra system instruction, and the engine depends on fence-stripping in
   `parse_json`, the one-shot repair pass, and `TRUNCATED` reporting. A repair costs one extra
   call; two invalid replies in a row fail the stage with the tail in the status. Context windows
   are per model and smaller than gemini's, so `AE_BATCH`/`AE_DESIGN_BATCH`/`AE_CRITIC_BATCH` may
   need to drop to 2 or 1 on a small Workers AI model.
4. **A cloudflare refusal is fatal, not retried:** `success: false` raises with the provider's
   error list (and `QUOTA_EXHAUSTED` when that list says the account is out).
5. **Tests:** `qa/quota_test.py` 15 checks (gemini spent quota: one request, no wait; groq RPM:
   waits 2.5 s as asked; groq TPD: no wait; keyless FREE_LIMIT unchanged; cloudflare URL, bearer,
   prompt-carried JSON, refusal handling; cloudflare preferred over gemini).

Still unproven: a live run on any provider, and the deck's visual quality.

## 15. What the 2026-12-17 11:30 archive changes (sources)
1. **The sources stage survives a burst.** `_get` retries 5xx, 429 and timeouts four times with
   1.5 s doubling; a non-429 4xx is an answer and is not retried. Before this, one Europe PMC 503
   burst ended the run: two live runs died here with four calls in 121 s.
2. **PubMed E-utilities is the second source.** `esearch` for ids, one `efetch` for abstracts,
   kept when the abstract is at least 80 words and the title answers the brief. Abstract-only
   sets carry `kind: abstract` in the manifest and are named in the report.
3. **The failure is readable.** The stage raises `sources: N usable sources (need 3); Europe PMC:
   ...; PubMed: ...` with hits, full texts tried, and a counted reason for every rejection
   (off-topic, no pmcid, fetch failed (HTTP 404), too short). The reason field in the status was
   raised to 900 characters for this, and the same report sits on the job state as
   `sources_report`.
4. **The plan retry says what to change:** the count returned and the range wanted, in the deck's
   language, instead of re-asking with a bare list of issue codes.
5. **Tests:** `qa/sources_test.py` 11 checks, offline, with urlopen replaced: a 503 burst is
   retried, a 404 is not, PubMed carries a run when Europe PMC full texts fail, the report names
   both sources and every rejection, an empty result explains itself, the stage raises that text,
   and the plan retry spells out the count in English and Arabic.

Still unproven: a live run on any provider, and the deck's visual quality. The next host run is
the first with both sources in place.

## 16. What the 2026-12-17 13:05 archive changes (fitting inside one Workers AI day)
The run that reached assembly used 60 calls and 731 s, and the next one got 31 RATE_LIMITED back
because the day's 10,000 neurons were gone. This pass makes the job smaller; the provider is
unchanged.

1. **The plan asks for the bottom of the gate's range**, not the middle: eight sections for a
   10..12 brief, via `engine.section_target()`. The plan prompt also used to say "6 to 9
   sections" while the gate wanted 8 to 12 - that contradiction, not the model, is why two live
   attempts came back with seven sections. The prompt, the retry instruction and the gate now
   agree.
2. **Wider calls, fewer of them:** material 4 sections per call, design 3, review 4 (two votes
   kept). 14 calls -> 10 for the same eight-section deck.
3. **Less per call:** three claims per section instead of four to six, four source excerpts for
   material and three for design (70 words each), critic evidence four quotes and 900-character
   notes instead of eight and 1,800.
4. **One rewrite per section** instead of two, each rewrite being a call plus a recheck pair.
5. **Ceilings re-sized:** plan 2,500, material 1,500, design 2,000, critic 700 per section.
6. **Cloudflare's daily-neuron 429 now reads as QUOTA_EXHAUSTED** ("daily free allocation",
   "neurons", "out of quota", error code 3036) instead of 31 waits.
7. **Measured, offline, with the model replayed** (`qa/callcount_test.py`, `QA_REJECT=n` for the
   rewrite paths): clean 10 calls / 38k in / 10k out = 3,072 neurons on llama-3.3-70b-fp8-fast
   (31% of a day) and 1,885 on gpt-oss-120b (19%); every section rejected once = 22 calls and
   4,308 neurons (43%). Neuron rates are Cloudflare's published table, read 2026-12-17.

Still unproven: a live run, and the deck's visual quality. Assembly with Liberation Sans present
is untested from here.

## 17. What the 2026-12-17 13:10 archive changes (the no-forced-JSON path, for gpt-oss-120b)
1. **A truncation is now visible on Workers AI.** That API reports no finish reason, so the only
   signal is the usage: a reply whose `completion_tokens` equals the ceiling is treated as
   truncated and retried once at twice the ceiling. Without this, a cut-off reply reached the
   parser and read as bad JSON.
2. **The repair pass asks for twice the room.** A reply that will not parse is the usual failure
   on a model with no forced-JSON switch, and re-asking at the same ceiling truncates in the same
   place. One repair on `@cf/openai/gpt-oss-120b` costs about 145 neurons, 1.4% of the day.
3. **Exercised offline:** `qa/noforcejson_test.py` runs the three ways a model without a forced
   JSON switch breaks a stage - prose plus a markdown fence (parses, no repair call), a reply
   that is not JSON (one repair at 2x, parser message and tail in the prompt), and a reply that
   used its whole ceiling (retried as TRUNCATED at 2x).

What this cannot settle: whether gpt-oss-120b's Arabic prose is as good as the llama's. That is
a live-output question, and the first deck on that model is the test; the review will say so
plainly and the fallback is `AE_CF_MODEL=@cf/meta/llama-3.3-70b-instruct-fp8-fast`.

## 18. What the 2026-12-18 14:05 archive changes (Workers AI answers in two shapes)
Found on the live host: on `@cf/openai/gpt-oss-120b` every call came back "empty completion
(finish=None)" after five attempts with zero tokens, while a one-token probe on the same model
answered 200 in the same minute.

1. **Both response shapes are read.** The legacy shape nests the text in `result.response`
   (llama-3.3); the OpenAI-compatible shape puts it in `result.choices[0].message.content`
   (gpt-oss-120b). The engine read only the legacy one, so every gpt-oss-120b reply parsed as
   empty. `finish_reason` is taken from `choices[0]` when the shape carries it, and the
   usage-based truncation guard stays for the shape that does not.
2. **A non-string content is serialised**, not dropped.
3. **An empty 200 reply is retried once, then named** `EMPTY_COMPLETION` with the stage and the
   provider, instead of five attempts and a message that reads like quota.
4. **Tests:** `qa/cfshapes_test.py` 9 checks, offline: both shapes, the finish reason honoured, a
   legacy reply that used its ceiling retried at 2x, an empty reply named after one retry, json
   mode carried on both, structured content serialised.

Still unproven: a deck on gpt-oss-120b, and its Arabic against the llama's.

## 19. What the 2026-12-18 14:40 archive changes (the reasoning model, the retry storm, the deadline)
Job 58fe8bb6 on gpt-oss-120b: 72 calls, 1,790 s of an 1,800 s deadline, zero slides. Design 51
calls, material 18, plan 1, brief 1, review 1; 32 of the design calls were truncation retries at
ceilings doubling from 1,500 to 8,000. A reasoning model spends most of a ceiling thinking, so
every design call was cut off and every retry walked into the same wall.

1. **Per-model ceiling.** `providers.model_ceiling(base)` scales by three (floor base + 2,500,
   cap `AE_MAX_CEILING` 12,000) when the active model looks like a reasoning one (`gpt-oss`,
   `deepseek-r1`, `qwq`, `glm-5`, `nemotron`, `kimi-k2`, `thinking`), and `AE_REASONING=1/0`
   overrides the name test. `Run.ask` applies it to every call, and the brief call does too.
   llama-3.3-70b is unchanged, so tomorrow's numbers stay 10 calls and 3,072 neurons.
2. **One retry, then report.** `stage_design(inner_retry=False)` from the module: one pass per
   step, `design_tries < 2`, so a section costs at most two design calls and is then reported as
   blocked. Before, the step had its own retry loop on top of the module's.
3. **The deadline is planned.** After each step, `runner` forecasts the calls left, multiplies by
   the measured seconds per call, and stops early with `forecast: N calls left at Xs each needs
   about Ys, past the Zs deadline` instead of arriving empty. The forecast is on the status as
   `budget`.
4. **Tests:** `qa/budget_model_test.py` 12 checks, offline: reasoning detection and its overrides,
   the scaled ceilings, a truncating section costing two calls and then being reported, and a
   run that stops on its forecast with `budget` in the status.

Still unproven: a deck, and gpt-oss-120b's Arabic. Tomorrow runs on llama-3.3-70b.
