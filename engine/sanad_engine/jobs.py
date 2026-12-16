"""A one-worker job registry: one run at a time, bounded queue, results in memory only.

The instance restarts often and its filesystem is ephemeral, so a job lives in this process and
its result is kept as bytes with a TTL. If a run must survive a restart, the caller stores the
bytes it receives; nothing here pretends to be durable.
"""
import threading
import time
import uuid

from . import runner

MAX_JOBS = 20
TTL_S = 3600


class Busy(Exception):
    pass


class Registry:
    def __init__(self, max_calls=60, deadline_s=900):
        self._lock = threading.Lock()
        self._jobs = {}
        self._running = False
        self.max_calls = max_calls
        self.deadline_s = deadline_s

    # ------------------------------------------------------------------ internals
    def _purge(self):
        now = time.time()
        for jid in [k for k, v in self._jobs.items()
                    if v["status"] in ("done", "failed") and now - v["finished_at"] > TTL_S]:
            self._jobs.pop(jid, None)

    def _work(self, job_id, brief, key_provider, max_calls, deadline_s):
        try:
            res = runner.generate(brief, key_provider=key_provider, max_calls=max_calls,
                                  deadline_s=deadline_s)
            with self._lock:
                job = self._jobs[job_id]
                job.update(status="done" if res["ok"] else "failed", reason=res["reason"],
                           pptx=res["pptx"], pdf=res["pdf"], slides=res["slides"],
                           review=res["review"], flagged=res["flagged"],
                           provider=res["provider"], calls=res["calls"],
                           seconds=res["seconds"], finished_at=time.time())
        except Exception as exc:                       # never let a worker thread die silently
            with self._lock:
                job = self._jobs.get(job_id) or {}
                job.update(status="failed", reason="%s: %s" % (type(exc).__name__, str(exc)[:160]),
                           finished_at=time.time())
        finally:
            with self._lock:
                self._running = False

    # ------------------------------------------------------------------ public
    def submit(self, brief, key_provider=None, max_calls=None, deadline_s=None):
        with self._lock:
            self._purge()
            if self._running:
                raise Busy("a run is already in progress")
            if len(self._jobs) >= MAX_JOBS:
                raise Busy("job table full")
            job_id = uuid.uuid4().hex
            self._jobs[job_id] = {"status": "running", "reason": "", "pptx": None, "pdf": None,
                                  "slides": 0, "review": None, "flagged": [], "provider": None,
                                  "calls": 0, "seconds": 0.0, "submitted_at": time.time(),
                                  "finished_at": None}
            self._running = True
        thread = threading.Thread(target=self._work, name="ae-job-%s" % job_id[:6],
                                  args=(job_id, brief, key_provider,
                                        max_calls or self.max_calls,
                                        deadline_s or self.deadline_s), daemon=True)
        thread.start()
        return job_id

    def status(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            return {k: v for k, v in job.items() if k not in ("pptx", "pdf")}

    def file(self, job_id, which="pptx"):
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job["status"] != "done":
                return None
            return job.get(which)
