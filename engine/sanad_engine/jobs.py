"""One run at a time, on top of whichever store the host supplies.

The registry holds no state of its own: everything lives in the store, so a host that passes a
Postgres-backed store gets the same one-run rule and the same job lookups across every worker.
"""
import threading
import uuid

from . import runner
from .stores import MemoryJobStore


class Busy(Exception):
    pass


class Registry:
    def __init__(self, max_calls=60, deadline_s=900, store=None):
        self.store = store or MemoryJobStore()
        self.max_calls = max_calls
        self.deadline_s = deadline_s
        self._lock = threading.Lock()

    def _work(self, job_id, brief, key_provider, max_calls, deadline_s):
        try:
            res = runner.generate(brief, key_provider=key_provider, max_calls=max_calls,
                                  deadline_s=deadline_s)
            self.store.put_file(job_id, "pptx", res["pptx"])
            self.store.put_file(job_id, "pdf", res["pdf"])
            self.store.update(job_id, status="done" if res["ok"] else "failed",
                              reason=res["reason"], slides=res["slides"], review=res["review"],
                              flagged=res["flagged"], provider=res["provider"],
                              calls=res["calls"], seconds=res["seconds"],
                              # what the deck actually cost against a daily limit is data,
                              # not an estimate (main 2026-12-16 13:36)
                              tokens=res.get("tokens"), by_stage=res.get("by_stage"),
                              stage=res.get("stage"), waits=res.get("waits"),
                              waited_s=res.get("waited_s"), errors=res.get("errors"),
                              in_flight=res.get("in_flight"), requests=res.get("requests"),
                              quota_exhausted=res.get("quota_exhausted"),
                              budget=res.get("budget"))
        except Exception as exc:                       # a worker thread must never die silently
            try:
                self.store.update(job_id, status="failed",
                                  reason="%s: %s" % (type(exc).__name__, str(exc)[:160]))
            except Exception:
                pass
        finally:
            try:
                self.store.release()
            except Exception:
                pass

    def submit(self, brief, key_provider=None, max_calls=None, deadline_s=None):
        if not self.store.claim():
            raise Busy("a run is already in progress")
        job_id = uuid.uuid4().hex
        try:
            self.store.create(job_id, {"status": "running", "reason": "", "slides": 0,
                                       "review": None, "flagged": [], "provider": None,
                                       "calls": 0, "seconds": 0.0,
                                       "tokens": {"prompt": 0, "completion": 0},
                                       "by_stage": {}, "stage": "", "waits": 0,
                                       "waited_s": 0.0, "errors": {}, "in_flight": 0,
                                       "requests": [], "quota_exhausted": False, "budget": {}})
        except Exception:
            self.store.release()
            raise
        threading.Thread(target=self._work, name="ae-job-%s" % job_id[:6], daemon=True,
                         args=(job_id, brief, key_provider, max_calls or self.max_calls,
                               deadline_s or self.deadline_s)).start()
        return job_id

    def status(self, job_id):
        return self.store.get(job_id)

    def file(self, job_id, which="pptx"):
        job = self.store.get(job_id)
        if not job or job.get("status") != "done":
            return None
        return self.store.get_file(job_id, which)
