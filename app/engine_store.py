"""The assignment engine's job state, in the platform's Postgres.

The engine module keeps nothing in the worker that started a run. The row is the job, so a
poll from either gunicorn worker reads the same status, a restart does not erase it, and the
deck a student asked for is still downloadable when he comes back to it.

The engine's contract is six methods; `claim` is the only one that has to be atomic across
processes, and here it is a single UPDATE of one row.
"""
import json

import psycopg2

import db

TTL_S = 3600          # a finished deck stays readable for an hour
STALE_RUN_S = 2700    # a run that has not finished in 45 minutes is not running any more


def _jsonable(value):
    return json.loads(json.dumps(value, default=str))


class PgJobStore:
    def __init__(self, ttl_s=TTL_S):
        self.ttl_s = ttl_s

    # -- the run slot ------------------------------------------------------
    def claim(self):
        """Take the one run slot, or return False. Atomic because it is one UPDATE."""
        try:
            self.purge()
        except Exception:
            pass
        row = db.q(
            "UPDATE engine_slot SET job_id = 'claimed', claimed_at = now() "
            "WHERE id = 1 AND (claimed_at IS NULL "
            "                  OR claimed_at < now() - make_interval(secs => %s)) "
            "RETURNING id",
            (STALE_RUN_S,), one=True)
        return bool(row)

    def release(self):
        db.x("UPDATE engine_slot SET job_id = NULL, claimed_at = NULL WHERE id = 1")

    # -- records -----------------------------------------------------------
    def create(self, job_id, meta):
        db.x(
            "INSERT INTO engine_runs (id, status, meta) VALUES (%s, %s, %s::jsonb) "
            "ON CONFLICT (id) DO UPDATE SET status = EXCLUDED.status, meta = EXCLUDED.meta",
            (job_id, str(meta.get("status") or "running"), json.dumps(_jsonable(meta))))

    def update(self, job_id, **fields):
        status = fields.pop("status", None)
        db.x(
            "UPDATE engine_runs SET meta = meta || %s::jsonb, "
            "  status = COALESCE(%s, status), "
            "  finished_at = CASE WHEN COALESCE(%s, status) IN ('done', 'failed') "
            "                     THEN now() ELSE finished_at END "
            "WHERE id = %s",
            (json.dumps(_jsonable(fields)), status, status, job_id))

    def get(self, job_id):
        row = db.q("SELECT id, status, meta, submitted_at, finished_at "
                   "FROM engine_runs WHERE id = %s", (job_id,), one=True)
        if not row:
            return None
        out = dict(row.get("meta") or {})
        out["status"] = row["status"]
        out["job_id"] = row["id"]
        out["submitted_at"] = row["submitted_at"].timestamp() if row.get("submitted_at") else None
        out["finished_at"] = row["finished_at"].timestamp() if row.get("finished_at") else None
        return out

    # -- the produced deck -------------------------------------------------
    def put_file(self, job_id, kind, blob):
        column = "pptx" if kind == "pptx" else "pdf"
        db.x("UPDATE engine_runs SET " + column + " = %s WHERE id = %s",
             (psycopg2.Binary(blob), job_id))

    def get_file(self, job_id, kind):
        column = "pptx" if kind == "pptx" else "pdf"
        row = db.q("SELECT " + column + " AS blob FROM engine_runs WHERE id = %s",
                   (job_id,), one=True)
        if not row or row.get("blob") is None:
            return None
        return bytes(row["blob"])

    # -- housekeeping ------------------------------------------------------
    def purge(self):
        # A worker that died mid-run leaves a row that says "running" for ever, and the slot
        # has already expired, so the row must stop claiming the run is alive.
        db.x(
            "UPDATE engine_runs SET status = 'failed', finished_at = now(), "
            "  meta = meta || '{\"reason\": \"the worker running this job stopped before it "
            "finished\"}'::jsonb "
            "WHERE status = 'running' AND submitted_at < now() - make_interval(secs => %s)",
            (STALE_RUN_S,))
        db.x("DELETE FROM engine_runs WHERE finished_at IS NOT NULL "
             "AND finished_at < now() - make_interval(secs => %s)", (self.ttl_s,))
