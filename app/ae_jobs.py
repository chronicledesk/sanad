"""The host's own record of assignment engine runs.

The engine keeps a job in process memory and only writes its stage, call count and tokens
when the run ends, so a run that hangs inside one provider call looks "running" forever and
a restart erases it. This table is the host's copy: what was submitted, its deadline, and
the last thing known about it. sweep() fails anything that has sat past its deadline plus a
grace period with no update, so a row that still says "running" here means a run that could
still report.

Callers: whatever submits a job records it with record(); the worker calls sweep() on a
timer; /api/health reports counts().
"""
import db

GRACE_S = 120

# Runs the host submitted before this table existed, with the timestamps the engine
# reported. Written once as "running" so the guard itself is what fails them.
LEGACY = (
    {"id": "288c76fa117b49e4a44ca91bc77bd541", "brief": "briefs/rcr_rehab.json",
     "submitted_at": "2026-12-16T12:39:37Z", "deadline_s": 1800,
     "note": "host observed it still running at 15:12 with calls 0, by_stage empty, "
             "stage empty and finished_at null, 33 minutes after submit"},
)


def record(job_id, brief=None, deadline_s=1800):
    db.x("INSERT INTO ae_jobs (id, brief, deadline_s) VALUES (%s, %s, %s) "
         "ON CONFLICT (id) DO NOTHING", (job_id, brief, int(deadline_s)))


def touch(job_id, status=None, stage=None, note=None):
    db.x("UPDATE ae_jobs SET status=COALESCE(%s, status), stage=COALESCE(%s, stage), "
         "note=COALESCE(%s, note), updated_at=now() WHERE id=%s",
         (status, stage, note, job_id))


def sweep():
    """Fail runs past their deadline plus the grace period that never reported again."""
    return db.x("UPDATE ae_jobs SET status='failed', updated_at=now(), "
                "note=COALESCE(note || ' | ', '') || %s "
                "WHERE status='running' "
                "AND now() > submitted_at + make_interval(secs => deadline_s + %s)",
                ("failed by the host guard: past deadline plus %ds grace with no update" % GRACE_S,
                 GRACE_S))


def ensure():
    for row in LEGACY:
        db.x("INSERT INTO ae_jobs (id, brief, submitted_at, deadline_s) "
             "VALUES (%s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
             (row["id"], row["brief"], row["submitted_at"], row["deadline_s"]))


def counts():
    try:
        rows = db.q("SELECT status, count(*) AS n FROM ae_jobs GROUP BY status")
        return {r["status"]: r["n"] for r in rows or []}
    except Exception:
        return {}
