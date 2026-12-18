"""One brief in, one assembled deck out, under a ceiling the module enforces itself.

The stage machine is the existing engine (make.next_step / make.run_step); this module drives it
in-process, in a throwaway working directory, and returns the file as bytes. The service filesystem
is ephemeral, so nothing outside this call ever depends on a path.
"""
import os
import shutil
import tempfile
import threading
import time

import providers
from . import providers_env


class _Budget(Exception):
    pass


def _remaining_calls(st, pipeline):
    """Roughly how many provider calls the rest of this run still needs.

    Uses the same ledger the call budget was measured with: two design tries per section
    without a spec, two review votes per batch of unreviewed sections, one rewrite per rejected
    section and a recheck pair per batch, plus assembly.
    """
    secs = (st.get("plan") or {}).get("sections") or []
    specs = st.get("specs") or {}
    verdicts = st.get("verdicts") or {}
    rechecked = st.get("rechecked") or {}
    redesigned = st.get("redesigned") or []
    review_batch = max(1, int(getattr(pipeline, "REVIEW_BATCH", 4)))
    missing = [s for s in secs if s["id"] not in specs]
    unreviewed = [s for s in secs if s["id"] not in verdicts]
    to_recheck = [sid for sid in redesigned if sid not in rechecked]
    calls = len(missing) * 2
    calls += 2 * ((len(unreviewed) + review_batch - 1) // review_batch)
    calls += len(redesigned)
    calls += 2 * ((len(to_recheck) + review_batch - 1) // review_batch)
    if secs:
        calls += 1                       # assemble
    return calls


def generate(brief_text, key_provider=None, provider=None, max_calls=None, deadline_s=None,
             keep_workdir=False):
    """Run the pipeline for one brief.

    brief_text   : the student's sentence, or a structured brief (a dict, or JSON text) carrying
                   course, topic, slide_range and language. A structured brief costs no call.
    key_provider : optional callable(provider_name) -> key, how Sanad supplies a rotated key.
    provider     : force "groq" | "gemini" | "cloudflare" | "free"; default is auto.
    max_calls    : hard cap on provider calls this run (default AE_MAX_CALLS or 60).
    deadline_s   : hard wall-clock bound (default AE_DEADLINE_S or 900).

    Returns a dict: ok, reason, pptx (bytes), pdf (bytes or None), slides, review, flagged,
    provider, calls, seconds. It never raises for a pipeline failure.
    """
    max_calls = int(max_calls or os.environ.get("AE_MAX_CALLS") or 60)
    deadline_s = int(deadline_s or os.environ.get("AE_DEADLINE_S") or 900)
    workdir = os.path.abspath(tempfile.mkdtemp(prefix="ae-job-"))
    result = {"ok": False, "reason": "", "pptx": None, "pdf": None, "slides": 0,
              "review": None, "flagged": [], "provider": None, "calls": 0, "seconds": 0.0,
              "tokens": {"prompt": 0, "completion": 0}, "by_stage": {}, "stage": "",
              "waits": 0, "waited_s": 0.0, "errors": {}, "quota_exhausted": False,
              "budget": {}}

    chosen, creds, why = providers_env.resolve(key_provider=key_provider, want=provider)
    if chosen is None:
        if provider == "free" or (provider is None and os.environ.get("AE_ALLOW_KEYLESS") == "1"):
            chosen, creds, why = "free", {}, "keyless route"
        else:
            result["reason"] = "provider not configured: %s" % why
            shutil.rmtree(workdir, ignore_errors=True)
            return result
    result["provider"] = chosen

    import make as pipeline
    previous_dir, previous_out = pipeline.STATE_DIR, pipeline.OUT
    restore = providers_env.install(chosen, creds) if creds else (lambda: None)
    mark = len(providers.LOG)
    started = time.monotonic()
    pipeline.STATE_DIR = pipeline.OUT = workdir
    # The deadline is enforced by a watchdog, not only between calls: a request in flight when
    # the deadline passes is abandoned and the stage fails with DEADLINE and its name
    # (2026-12-16: a job sat "running" for 33 minutes and its own deadline never fired).
    stop = threading.Event()

    def _watch():
        stop.set()
        providers.abort("run deadline %ds" % deadline_s)

    watchdog = threading.Timer(deadline_s, _watch)
    watchdog.daemon = True
    providers.clear_abort()
    watchdog.start()
    stage_now = "brief"
    try:
        brief = pipeline.brief_from_payload(brief_text) or pipeline.brief_from_text(brief_text)
        st = {"id": brief["id"], "brief": brief, "provider": chosen,
              "stages": [], "llm_calls": [], "timings": {}, "holes": []}
        pipeline.save(st)
        sources = {}
        while True:
            if stop.is_set() or providers.aborted():
                raise _Budget("deadline %ds (%s)" % (deadline_s, stage_now))
            if time.monotonic() - started > deadline_s:
                raise _Budget("deadline %ds (%s)" % (deadline_s, stage_now))
            if len(providers.LOG) - mark >= max_calls:
                raise _Budget("call cap %d" % max_calls)
            step = pipeline.next_step(st)
            if step is None:
                break
            stage_now = step[0]
            try:
                pipeline.run_step(step, st, sources, brief)
            except Exception as exc:
                pipeline.save(st)
                # the reason carries the parser message and the tail of the reply, so a
                # failure is diagnosable from the status JSON alone (main 2026-12-16 14:31)
                result["stage"] = step[0]
                if "QUOTA_EXHAUSTED" in str(exc):
                    result["quota_exhausted"] = True
                    result["reason"] = ("QUOTA_EXHAUSTED: the %s key has no quota left, so the "
                                        "%s stage stopped without retrying. %s"
                                        % (chosen, step[0], str(exc)[:300]))
                elif "DEADLINE" in str(exc) or providers.aborted():
                    result["reason"] = ("DEADLINE: the %s stage was stopped at the run deadline "
                                        "(%ds). %s" % (step[0], deadline_s, str(exc)[:300]))
                else:
                    result["reason"] = "%s stage failed: %s" % (step[0], str(exc)[:900])
                break
            if st.get("sources_ok") and not sources:
                import run as runner_mod
                sources = runner_mod.load_sources(st["sources_dir"])
            # a run that cannot finish inside its deadline should stop and say so, not spend the
            # day's allowance and arrive with nothing (2026-12-18: 1,790 s of 1,800, 72 calls,
            # no deck)
            spent_calls = len(providers.LOG) - mark
            if spent_calls >= 4:
                elapsed = time.monotonic() - started
                per_call = elapsed / spent_calls
                remaining = _remaining_calls(st, pipeline)
                forecast = elapsed + remaining * per_call
                result["budget"] = {"calls": spent_calls, "seconds_per_call": round(per_call, 1),
                                    "calls_left": remaining, "forecast_s": round(forecast)}
                if forecast > deadline_s:
                    raise _Budget("forecast: %d calls left at %.1fs each needs about %.0fs, past "
                                  "the %ds deadline (stopped at the %s stage)"
                                  % (remaining, per_call, forecast, deadline_s, stage_now))
        review = st.get("review") or {}
        deck = st.get("deck") or {}
        result["review"] = {"passed": review.get("passed"), "flagged": review.get("flagged") or []}
        result["flagged"] = review.get("flagged") or []
        path = deck.get("path")
        if path and os.path.exists(path):
            with open(path, "rb") as fh:
                result["pptx"] = fh.read()
            pdf = deck.get("pdf")
            if pdf and os.path.exists(pdf):
                with open(pdf, "rb") as fh:
                    result["pdf"] = fh.read()
            result["ok"] = True
            result["slides"] = deck.get("slides") or 0
            result["reason"] = ("built with %d marked section(s): %s" % (len(result["flagged"]),
                               ", ".join(result["flagged"]))) if result["flagged"] else \
                              "built, every section passed review"
        elif not result["reason"]:
            try:
                result["reason"] = pipeline.plain_reason(st)
            except Exception:
                result["reason"] = "not built"
    except _Budget as exc:
        result["reason"] = "stopped on the run's own limit (%s); the deck was not assembled" % exc
    except Exception as exc:
        result["reason"] = "%s: %s" % (type(exc).__name__, str(exc)[:160])
    finally:
        watchdog.cancel()
        providers.clear_abort()
        spent = providers.LOG[mark:]
        result["calls"] = len(spent)
        result["tokens"] = {
            "prompt": sum(int(row.get("prompt_tokens") or 0) for row in spent),
            "completion": sum(int(row.get("completion_tokens") or 0) for row in spent),
        }
        by_stage = {}
        for row in spent:
            key = row.get("stage") or "?"
            by_stage[key] = by_stage.get(key, 0) + 1
        result["by_stage"] = by_stage
        # one row is one request; waiting on a rate limit is time, not a call
        result["in_flight"] = sum(1 for row in spent if row.get("ok") is None)
        result["requests"] = [row.get("request") for row in spent
                              if row.get("request") and (row.get("ok") is False
                                                         or row.get("attempt") == 1)][:2]
        result["waits"] = sum(1 for row in spent if row.get("wait_s"))
        result["waited_s"] = round(sum(float(row.get("wait_s") or 0) for row in spent), 1)
        errors = {}
        for row in spent:
            if not row.get("ok"):
                key = str(row.get("error") or "unknown")[:80]
                errors[key] = errors.get(key, 0) + 1
        result["errors"] = errors
        budget = result.setdefault("budget", {})
        budget.setdefault("calls", len(spent))
        budget.setdefault("seconds_per_call",
                          round(result["seconds"] / max(1, len(spent)), 1) if spent else 0.0)
        budget["model"] = providers.active_model(result.get("provider"))
        budget["reasoning"] = providers.reasoning_model(budget["model"])
        result["seconds"] = round(time.monotonic() - started, 1)
        # this run's rows are already counted and copied into the state; drop them so a
        # long-lived worker does not accumulate every job's log
        del providers.LOG[:mark]
        restore()
        pipeline.STATE_DIR, pipeline.OUT = previous_dir, previous_out
        if not keep_workdir:
            shutil.rmtree(workdir, ignore_errors=True)
    return result
