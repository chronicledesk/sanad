"""Where job state lives, so the host can put it in its own table.

The module's default store is in memory: correct for one process, wrong under two gunicorn
workers, where a poll can land on the worker that does not hold the job. A host that runs more
than one worker passes its own store to create_app(job_store=...).

A store is any object with these six methods. Each one may raise; the module catches and reports.

    claim()                    -> True if this caller may start the one allowed run, else False
    release()                  -> give the run slot back
    create(job_id, meta)       -> store a new job record (status starts as "running")
    update(job_id, **fields)   -> merge fields into the record
    get(job_id)                -> the record as a dict, without file bytes, or None
    put_file(job_id, kind, blob) -> store the produced file ("pptx" or "pdf")
    get_file(job_id, kind)     -> bytes or None

`claim` is the only method that must be atomic across processes: in Postgres an
`INSERT ... ON CONFLICT DO NOTHING` on a single-row lock table, or `pg_try_advisory_lock`, gives
the same guarantee the in-memory lock gives inside one process.
"""
import threading
import time

TTL_S = 3600
MAX_JOBS = 20


class MemoryJobStore:
    """Default store: one process, one run at a time, results dropped after an hour."""

    def __init__(self, ttl_s=TTL_S, max_jobs=MAX_JOBS):
        self._lock = threading.Lock()
        self._jobs = {}
        self._files = {}
        self._running = False
        self.ttl_s = ttl_s
        self.max_jobs = max_jobs

    # -- run slot ---------------------------------------------------------
    def claim(self):
        with self._lock:
            self.purge()
            if self._running or len(self._jobs) >= self.max_jobs:
                return False
            self._running = True
            return True

    def release(self):
        with self._lock:
            self._running = False

    # -- records ----------------------------------------------------------
    def create(self, job_id, meta):
        with self._lock:
            self._jobs[job_id] = dict(meta, submitted_at=time.time(), finished_at=None)

    def update(self, job_id, **fields):
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            job.update(fields)
            if fields.get("status") in ("done", "failed"):
                job["finished_at"] = time.time()

    def get(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None

    def put_file(self, job_id, kind, blob):
        with self._lock:
            self._files[(job_id, kind)] = blob

    def get_file(self, job_id, kind):
        with self._lock:
            return self._files.get((job_id, kind))

    def purge(self):
        now = time.time()
        for jid in [k for k, v in self._jobs.items()
                    if v.get("status") in ("done", "failed")
                    and (now - (v.get("finished_at") or now)) > self.ttl_s]:
            self._jobs.pop(jid, None)
            for kind in ("pptx", "pdf"):
                self._files.pop((jid, kind), None)
