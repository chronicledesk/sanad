"""The queue worker: one loop, claims a job, does it, retries with backoff.

A burst of students queues here instead of hitting the provider at once, and a
provider failure is a retry, not a page that lies about being explained.
"""
import json
import os
import threading
import time
import select
import traceback

import db
import model
import ocr


def claim():
    row = db.q("""
        UPDATE jobs SET state='running', claimed_at=now(), attempts=attempts+1,
                        updated_at=now()
        WHERE id = (
          SELECT id FROM jobs
          WHERE state='queued' AND not_before <= now()
          ORDER BY id
          FOR UPDATE SKIP LOCKED
          LIMIT 1)
        RETURNING id, kind, sha, page, prompt_ver, attempts
    """, one=True)
    return row


def finish(job, state, error=None):
    db.x("UPDATE jobs SET state=%s, error=%s, updated_at=now() WHERE id=%s",
         (state, (error or "")[:400] or None, job["id"]))


def retry_or_fail(job, err):
    attempts = job["attempts"] or 1
    if attempts >= 3:
        return finish(job, "failed", str(err))
    delay = min(60 * attempts, 600)
    db.x("""UPDATE jobs SET state='queued', error=%s,
                   not_before = now() + (%s || ' seconds')::interval,
                   updated_at=now() WHERE id=%s""",
         (str(err)[:400], delay, job["id"]))


def run_one(job):
    try:
        if job["kind"] != "explain":
            return finish(job, "failed", "unknown job kind")
        book = db.q("SELECT title, subject FROM books WHERE sha=%s", (job["sha"],), one=True)
        page = db.q("SELECT text FROM pages WHERE sha=%s AND page=%s",
                    (job["sha"], job["page"]), one=True)
        if not book or not page:
            return finish(job, "failed", "book or page missing")
        text = ocr.ensure(job["sha"], job["page"], page["text"])
        if not text:
            return finish(job, "failed", "unreadable")
        payload, meta = model.explain_page(book["title"], job["page"], text,
                                          lang=model.lang_of(job["prompt_ver"]))
        db.x("""INSERT INTO explanations(sha, page, prompt_ver, payload, provider, model)
                VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT (sha, page, prompt_ver) DO UPDATE
                SET payload=EXCLUDED.payload, provider=EXCLUDED.provider,
                    model=EXCLUDED.model, created_at=now()""",
             (job["sha"], job["page"], job["prompt_ver"], json.dumps(payload, ensure_ascii=False),
              meta["provider"], meta["model"]))
        finish(job, "done")
    except Exception as e:
        traceback.print_exc()
        retry_or_fail(job, e)


def loop(stop: threading.Event, idle=1.0):
    """Wait for work instead of polling for it.

    This used to ask Postgres for a job every second, from a thread in every
    gunicorn worker, which is two round trips a second to a database outside
    Render for as long as the service is awake and nobody is using it. That is
    bandwidth spent on nothing. Now the loop LISTENs on a channel, the request
    that queues a job NOTIFYs it, and a slow poll every two minutes covers a
    missed notification. Only one process in the service runs the loop at all,
    taken by an advisory lock, so the second gunicorn worker does not duplicate
    the traffic.
    """
    # Keep trying for the lock rather than giving up: during a deploy the old
    # process can still hold it for a few seconds, and a worker that exits on the
    # first refusal would leave the queue unattended until the next deploy.
    while not stop.is_set():
        try:
            got = db.q("SELECT pg_try_advisory_lock(918273645) AS ok", one=True)
        except Exception:
            got = None
        if got and got["ok"]:
            break
        stop.wait(10)
    conn = db.conn()
    try:
        with conn.cursor() as cur:
            cur.execute("LISTEN sanad_jobs")
    except Exception:
        traceback.print_exc()
    last_poll = 0.0
    while not stop.is_set():
        try:
            if conn.notifies:
                conn.notifies.clear()
            woke = select.select([conn], [], [], 30)[0]
            if woke:
                conn.poll()
            now = time.time()
            # Ask Postgres for a job only when something said there might be one,
            # or on the two minute safety poll. A timeout on its own is not a
            # reason to spend a round trip.
            if woke or (now - last_poll) > 120:
                last_poll = now
                job = claim()
                if job:
                    run_one(job)
        except Exception:
            traceback.print_exc()
            time.sleep(3)


def start():
    if os.environ.get("SANAD_WORKER", "1") != "1":
        return None
    stop = threading.Event()
    t = threading.Thread(target=loop, args=(stop,), daemon=True, name="sanad-worker")
    t.start()
    return t
