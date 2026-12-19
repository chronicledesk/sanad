"""Sanad: the platform a physical therapy student studies in.

Every route reads and writes Postgres and nothing else. The process can be
replaced at any moment: a page that was explained once is still explained
afterwards, because the only record of it is a row.
"""
import hashlib
import io
import json
import os
import secrets
import threading
import time

from flask import Flask, Response, g, jsonify, request, send_from_directory, stream_with_context

import psycopg2.extras

import db
import ae_jobs
import model
import ocr
import worker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
PROMPT_VERSION = model.PROMPT_VERSION

app = Flask(__name__, static_folder=None)


def _hash_password(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000)
    return "pbkdf2$%s$%s" % (salt, dk.hex())


def _check(pw, stored):
    try:
        _, salt, _ = stored.split("$")
    except ValueError:
        return False
    return secrets.compare_digest(_hash_password(pw, salt), stored)


def student():
    if getattr(g, "student", None) is not None:
        return g.student
    tok = request.cookies.get("sanad")
    g.student = db.q("SELECT s.* FROM sessions se JOIN students s ON s.id = se.student_id "
                     "WHERE se.token = %s", (tok,), one=True) if tok else None
    return g.student


def need():
    s = student()
    if not s:
        return None, (jsonify({"error": "محتاج تسجل دخول"}), 401)
    return s, None


def _self_ping():
    """Keep this free instance awake from the inside, but only during the day.

    Render's free plan spins the service down after fifteen minutes without a
    request, and the next visitor then waits ten to twenty seconds on a spinner.
    An outside pinger needs an account somebody has to maintain, and GitHub's
    scheduler fired once in three hours, so the service pings its own public URL.
    A request to the public hostname comes back through Render's proxy, so it
    counts as activity, and the loop needs nothing but the process itself.

    The pings stop between 01:00 and 07:00 Cairo on purpose: always-on is about
    730 of the free 750 instance hours a month, and a service Render shuts down
    because the month ran out is worse than one cold start at dawn. The first
    request of the morning comes from a scheduled ping at 07:00, not a student.
    Set SANAD_SELF_PING=0 to turn the loop off (tests do).
    """
    import threading, time, urllib.request
    from datetime import datetime
    from zoneinfo import ZoneInfo

    url = (os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")
    if not url or os.environ.get("SANAD_SELF_PING", "1") != "1":
        return

    def awake_now():
        hour = datetime.now(ZoneInfo("Africa/Cairo")).hour
        return hour >= 7 or hour < 1

    def loop():
        time.sleep(60)
        while True:
            if not awake_now():
                time.sleep(600)
                continue
            try:
                req = urllib.request.Request(url + "/api/health",
                                             headers={"User-Agent": "sanad-self-ping"})
                urllib.request.urlopen(req, timeout=45).read()
            except Exception:
                pass
            time.sleep(720)

    threading.Thread(target=loop, daemon=True).start()
_self_ping()


@app.get("/api/health")
def health():
    ok = db.healthy()
    row = db.q("SELECT count(*) AS n FROM explanations", one=True)
    jobs = db.q("SELECT state, count(*) AS n FROM jobs GROUP BY state", one=True)
    return jsonify({"ok": ok, "explanations": row["n"] if row else 0,
                    "jobs": jobs, "model": model.MODEL,
                    "ae_jobs": ae_jobs.counts(),
                    "commit": os.environ.get("RENDER_GIT_COMMIT", "")[:8]})


@app.post("/api/signup")
def signup():
    b = request.get_json(force=True, silent=True) or {}
    email = (b.get("email") or "").strip().lower()
    pw = b.get("password") or ""
    name = (b.get("name") or "").strip() or email.split("@")[0]
    if "@" not in email or len(pw) < 6:
        return jsonify({"error": "إيميل صح وكلمة سر ٦ حروف على الأقل"}), 400
    if db.q("SELECT 1 FROM students WHERE email=%s", (email,), one=True):
        return jsonify({"error": "الإيميل ده مسجل"}), 409
    sid = "st_" + secrets.token_hex(8)
    db.x("INSERT INTO students(id,email,name,pass_hash) VALUES(%s,%s,%s,%s)",
         (sid, email, name, _hash_password(pw)))
    tok = secrets.token_urlsafe(32)
    db.x("INSERT INTO sessions(token,student_id) VALUES(%s,%s)", (tok, sid))
    r = jsonify({"student": {"id": sid, "email": email, "name": name}})
    r.set_cookie("sanad", tok, httponly=True, samesite="Lax", secure=True,
                 max_age=2592000)
    return r


@app.post("/api/login")
def login():
    b = request.get_json(force=True, silent=True) or {}
    s = db.q("SELECT * FROM students WHERE email=%s",
             ((b.get("email") or "").strip().lower(),), one=True)
    if not s or not _check(b.get("password") or "", s["pass_hash"]):
        return jsonify({"error": "الإيميل أو كلمة السر غلط"}), 401
    tok = secrets.token_urlsafe(32)
    db.x("INSERT INTO sessions(token,student_id) VALUES(%s,%s)", (tok, s["id"]))
    r = jsonify({"student": {"id": s["id"], "email": s["email"], "name": s["name"]}})
    r.set_cookie("sanad", tok, httponly=True, samesite="Lax", secure=True,
                 max_age=2592000)
    return r


@app.post("/api/logout")
def logout():
    """End the session in the database, not only on the screen.

    A PT student in Egypt is as likely to open this on a lab machine or a friend's phone as
    on his own. Clearing the cookie alone would leave the row alive, so a copied cookie would
    still open his books, his questions and his mistakes. The row goes first (2026-12-19).
    """
    tok = request.cookies.get("sanad")
    if tok:
        db.x("DELETE FROM sessions WHERE token=%s", (tok,))
    g.student = None
    r = jsonify({"ok": True})
    r.set_cookie("sanad", "", httponly=True, samesite="Lax", secure=True, max_age=0)
    return r


@app.get("/api/me")
def me():
    s = student()
    if not s:
        return jsonify({"student": None})
    return jsonify({"student": {"id": s["id"], "email": s["email"], "name": s["name"]}})


@app.get("/api/books")
def books():
    s, err = need()
    if err:
        return err
    rows = db.q("""
        SELECT b.sha, b.title, b.pages,
               (SELECT count(*) FROM explanations e WHERE e.sha=b.sha) AS explained
        FROM student_books sb JOIN books b ON b.sha = sb.sha
        WHERE sb.student_id=%s ORDER BY sb.added_at DESC""", (s["id"],))
    return jsonify({"books": rows})


@app.post("/api/books")
def upload():
    s, err = need()
    if err:
        return err
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "مفيش ملف"}), 400
    raw = f.read()
    if len(raw) > 60 * 1024 * 1024:
        return jsonify({"error": "الملف أكبر من ٦٠ ميجا"}), 413
    sha = hashlib.sha256(raw).hexdigest()[:16]
    if not db.q("SELECT 1 FROM books WHERE sha=%s", (sha,), one=True):
        import fitz
        doc = fitz.open(stream=raw, filetype="pdf")
        title = (request.form.get("title") or "").strip() or (doc.metadata or {}).get("title") or f.filename
        pages = doc.page_count
        db.x("INSERT INTO books(sha,title,subject,pages,pdf) VALUES(%s,%s,%s,%s,%s)",
             (sha, title[:200], (request.form.get("subject") or "")[:80], pages, raw))
        # One round trip for the whole book, not one per page. A 320-page textbook was 320
        # separate inserts to Neon and the upload sat on "بنرفع الكتاب" for two minutes and
        # fifteen seconds; the extraction itself was a few seconds of that (2026-12-19).
        rows = [(sha, i + 1, doc[i].get_text("text") or "") for i in range(pages)]
        doc.close()
        with db.conn().cursor() as cur:
            psycopg2.extras.execute_values(
                cur,
                "INSERT INTO pages(sha,page,text) VALUES %s ON CONFLICT DO NOTHING",
                rows, page_size=200)
        # A book whose every page already carries text never needs its PDF
        # again, and leaving it in Postgres means every later read of it is
        # billed outbound traffic. Scanned books keep theirs for transcription.
        empty = db.q("SELECT 1 FROM pages WHERE sha=%s AND length(btrim(text)) < 40 LIMIT 1",
                     (sha,), one=True)
        if not empty:
            db.x("UPDATE books SET pdf=NULL WHERE sha=%s", (sha,))
    db.x("INSERT INTO student_books(student_id,sha) VALUES(%s,%s) ON CONFLICT DO NOTHING",
         (s["id"], sha))
    return jsonify({"sha": sha})


@app.get("/api/books/<sha>")
def book(sha):
    s, err = need()
    if err:
        return err
    b = db.q("SELECT sha,title,subject,pages FROM books WHERE sha=%s", (sha,), one=True)
    if not b:
        return jsonify({"error": "not found"}), 404
    explained = [r["page"] for r in db.q(
        "SELECT page FROM explanations WHERE sha=%s AND prompt_ver=%s ORDER BY page",
        (sha, PROMPT_VERSION))]
    explained_en = [r["page"] for r in db.q(
        "SELECT page FROM explanations WHERE sha=%s AND prompt_ver=%s ORDER BY page",
        (sha, model.PROMPT_VERSION_EN))]
    b["explained"] = explained
    b["explained_en"] = explained_en
    # Where to go next, so the grid is not a wall of numbers he has to scan. The student's own
    # progress on this book, and the first page he has not opened (2026-12-19).
    opened = [r["page"] for r in db.q(
        "SELECT page FROM page_opens WHERE student_id=%s AND sha=%s ORDER BY page",
        (s["id"], sha))]
    b["opened"] = opened
    seen = set(opened)
    last = max(opened) if opened else 0
    nxt = next((p for p in range(max(last, 1), b["pages"] + 1) if p not in seen), None)
    if nxt is None:
        nxt = next((p for p in range(1, b["pages"] + 1) if p not in seen), None)
    b["next_page"] = nxt
    return jsonify(b)


def _lang():
    raw = request.args.get("lang")
    if not raw:
        raw = (request.get_json(force=True, silent=True) or {}).get("lang")
    lang = (raw or "ar").strip().lower()
    return ("en", model.PROMPT_VERSION_EN) if lang.startswith("en") else ("ar", PROMPT_VERSION)


@app.post("/api/books/<sha>/pages/<int:page>/explain")
def explain(sha, page):
    s, err = need()
    if err:
        return err
    lang, ver = _lang()
    db.x("""INSERT INTO page_opens(student_id, sha, page) VALUES (%s,%s,%s)
            ON CONFLICT (student_id, sha, page) DO UPDATE
            SET opens = page_opens.opens + 1, last_at = now()""", (s["id"], sha, page))
    row = db.q("SELECT payload, provider, model FROM explanations WHERE sha=%s AND page=%s "
               "AND prompt_ver=%s", (sha, page, ver), one=True)
    if row:
        db.x("UPDATE explanations SET hits=hits+1 WHERE sha=%s AND page=%s AND prompt_ver=%s",
             (sha, page, ver))
        return jsonify({"ready": True, "payload": row["payload"], "cached": True,
                        "provider": row["provider"], "lang": lang})
    job = db.q("SELECT id, state FROM jobs WHERE sha=%s AND page=%s AND prompt_ver=%s "
               "AND state IN ('queued','running')", (sha, page, ver), one=True)
    if not job:
        job = db.q("INSERT INTO jobs(kind,sha,page,prompt_ver) VALUES('explain',%s,%s,%s) "
                   "RETURNING id, state", (sha, page, ver), one=True)
        db.x("NOTIFY sanad_jobs")
    return jsonify({"ready": False, "job_id": job["id"], "state": job["state"],
                    "lang": lang}), 202


@app.post("/api/books/<sha>/pages/<int:page>/explain/stream")
def explain_stream(sha, page):
    """The first view of a page, streamed as the model writes it.

    The student reads the overview while the sections are still being written,
    instead of watching a placeholder for the better part of a minute. The stored
    row is written only once the whole object parses, so nothing half written can
    be served later as if it were complete. If anything here fails the client
    falls back to the queued job, which is unchanged.
    """
    s, err = need()
    if err:
        return err
    lang, ver = _lang()
    db.x("""INSERT INTO page_opens(student_id, sha, page) VALUES (%s,%s,%s)
            ON CONFLICT (student_id, sha, page) DO UPDATE
            SET opens = page_opens.opens + 1, last_at = now()""", (s["id"], sha, page))
    row = db.q("SELECT payload, provider FROM explanations WHERE sha=%s AND page=%s AND prompt_ver=%s",
               (sha, page, ver), one=True)
    if row:
        db.x("UPDATE explanations SET hits=hits+1 WHERE sha=%s AND page=%s AND prompt_ver=%s",
             (sha, page, ver))

        def cached():
            yield "data: " + json.dumps({"cached": row["payload"], "provider": row["provider"],
                                         "lang": lang}, ensure_ascii=False) + "\n\n"
        return Response(stream_with_context(cached()), mimetype="text/event-stream",
                        headers={"Cache-Control": "no-cache"})

    book = db.q("SELECT title FROM books WHERE sha=%s", (sha,), one=True)
    pg = db.q("SELECT text FROM pages WHERE sha=%s AND page=%s", (sha, page), one=True)
    if not book or not pg:
        return jsonify({"error": "not found"}), 404

    def gen():
        try:
            text = ocr.ensure(sha, page, pg["text"])
            if not text:
                yield "data: " + json.dumps({"error": "unreadable"}, ensure_ascii=False) + "\n\n"
                return
            provider = "gemini"
            payload = None
            quick = model.gist(text)
            if quick:
                yield "data: " + json.dumps({"gist": quick}, ensure_ascii=False) + "\n\n"
            for chunk in model.stream_explain(book["title"], page, text, lang=lang):
                if isinstance(chunk, dict):
                    payload = chunk
                else:
                    yield "data: " + json.dumps({"t": chunk}, ensure_ascii=False) + "\n\n"
            if not payload:
                yield "data: " + json.dumps({"error": "no payload"}, ensure_ascii=False) + "\n\n"
                return
            db.x("""INSERT INTO explanations(sha, page, prompt_ver, payload, provider, model)
                    VALUES (%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (sha, page, prompt_ver) DO UPDATE
                    SET payload=EXCLUDED.payload, provider=EXCLUDED.provider,
                        model=EXCLUDED.model, created_at=now()""",
                 (sha, page, ver, json.dumps(payload, ensure_ascii=False), provider, model.MODEL))
            yield "data: " + json.dumps({"done": payload, "provider": provider, "lang": lang},
                                        ensure_ascii=False) + "\n\n"
        except Exception as e:
            yield "data: " + json.dumps({"error": str(e)[:200]}, ensure_ascii=False) + "\n\n"

    return Response(stream_with_context(gen()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache"})


@app.get("/api/jobs/<int:job_id>")
def job(job_id):
    row = db.q("SELECT id, state, error FROM jobs WHERE id=%s", (job_id,), one=True)
    if not row:
        return jsonify({"error": "not found"}), 404
    out = {"id": row["id"], "state": row["state"]}
    if row["state"] == "failed":
        out["error"] = row["error"]
    return jsonify(out)


@app.post("/api/books/<sha>/pages/<int:page>/ask")
def ask(sha, page):
    s, err = need()
    if err:
        return err
    body = request.get_json(force=True, silent=True) or {}
    qtext = (body.get("q") or "").strip()
    if len(qtext) < 3:
        return jsonify({"error": "اكتب سؤالك"}), 400
    pg = db.q("SELECT text FROM pages WHERE sha=%s AND page=%s", (sha, page), one=True)
    if not pg:
        return jsonify({"error": "not found"}), 404
    try:
        page_text = ocr.ensure(sha, page, pg["text"])
    except Exception:
        page_text = (pg["text"] or "").strip()
    if len(page_text) < 40:
        return jsonify({"error": "الصفحة دي مش مقروءة: مفيش نص فيها ولا صورة واضحة. "
                                 "جرّب تصورها تاني بإضاءة أحسن أو ترفع نسخة أوضح."}), 422
    att = (body.get("attachment_text") or "").strip() or None
    try:
        ans, meta = model.answer_question(page_text, qtext, att)
    except Exception as e:
        return jsonify({"error": "الموديل مش متاح دلوقتي، جرّب تاني بعد شوية",
                        "reason": str(e)[:200]}), 503
    db.x("""INSERT INTO questions(sha,page,student_id,question,answer,pointer,attachment,provider)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
         (sha, page, s["id"], qtext, ans["answer"], ans["pointer"],
          (body.get("attachment_name") or ""), meta["provider"]))
    return jsonify(ans)


@app.get("/api/books/<sha>/pages/<int:page>/attempts")
def attempts(sha, page):
    """What this student already answered on this page, one row per question.

    The page used to forget: reopening it showed a blank quiz even after he had answered and
    been told he was wrong, so his own work left no trace where he did it (2026-12-19).
    """
    s, err = need()
    if err:
        return err
    rows = db.q("""
        SELECT DISTINCT ON (q_index) q_index, answer, correct, why, created_at
        FROM quiz_attempts
        WHERE student_id=%s AND sha=%s AND page=%s
        ORDER BY q_index, created_at DESC""", (s["id"], sha, page))
    return jsonify({"attempts": [{"q": r["q_index"], "answer": r["answer"],
                                  "correct": r["correct"], "why": r["why"],
                                  "at": r["created_at"].isoformat()} for r in rows]})


@app.post("/api/books/<sha>/pages/<int:page>/quiz/<int:qi>/answer")
def quiz_answer(sha, page, qi):
    """Mark one quiz answer and keep it. The Examiner's only output is this row."""
    s, err = need()
    if err:
        return err
    body = request.get_json(force=True, silent=True) or {}
    ans_text = (body.get("answer") or "").strip()
    if len(ans_text) < 2:
        return jsonify({"error": "اكتب إجابتك الأول"}), 400
    row = db.q("SELECT payload FROM explanations WHERE sha=%s AND page=%s AND prompt_ver=%s",
               (sha, page, PROMPT_VERSION), one=True)
    if not row:
        return jsonify({"error": "الصفحة دي مش مشروحة لسه، افتحها الأول"}), 409
    quiz = (row["payload"] or {}).get("quiz") or []
    if qi < 0 or qi >= len(quiz):
        return jsonify({"error": "مفيش سؤال بالرقم ده"}), 404
    q = quiz[qi]
    try:
        g = model.grade_answer(q.get("q") or "", q.get("answer") or "", ans_text)
    except Exception as e:
        return jsonify({"error": "التصحيح مش متاح دلوقتي، جرّب تاني",
                        "reason": str(e)[:200]}), 503
    db.x("""INSERT INTO quiz_attempts(student_id, sha, page, q_index, question, answer, correct, why)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
         (s["id"], sha, page, qi, (q.get("q") or "")[:2000], ans_text[:2000],
          g["correct"], g["why"]))
    return jsonify({"correct": g["correct"], "why": g["why"],
                    "model_answer": q.get("answer") or "", "provider": g["provider"]})


def _short(text, limit):
    """Cut a book title at a word boundary, and say that it was cut.

    The home screen used to slice the title at a fixed character count, so a student read
    «افتح صفحة ١ من «Clinical Rehabilitation of t»»: cut mid-word, the closing quote landing
    after the cut, and the opening one never rendered at all (2026-12-19).
    """
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    head = text[:limit].rsplit(" ", 1)[0].rstrip(" ,.،·-–—")
    # three full stops, not U+2026: the ellipsis glyph carries its own right side bearing, so
    # against a Latin word it renders as «Therapy …» with what looks like a typed space
    # (measured on the pixels, 2026-12-19)
    return (head or text[:limit].rstrip()) + "..."


@app.get("/api/home")
def home():
    """The planner. No model call, no guessing: every line is a row.

    What he opened, what he has not, and at most three things to do today. When
    there is not enough to say something true it says less.
    """
    s, err = need()
    if err:
        return err
    books = db.q("""
        SELECT b.sha, b.title, b.pages,
               (SELECT count(*) FROM explanations e WHERE e.sha=b.sha AND e.prompt_ver=%s) AS explained,
               (SELECT count(*) FROM page_opens o WHERE o.sha=b.sha AND o.student_id=%s) AS opened,
               (SELECT max(o.page) FROM page_opens o WHERE o.sha=b.sha AND o.student_id=%s) AS last_page,
               (SELECT max(o.last_at) FROM page_opens o WHERE o.sha=b.sha AND o.student_id=%s) AS last_at
        FROM student_books sb JOIN books b ON b.sha = sb.sha
        WHERE sb.student_id=%s ORDER BY sb.added_at DESC""",
        (PROMPT_VERSION, s["id"], s["id"], s["id"], s["id"]))
    tasks, notes = [], []
    unopened = 0
    # Every book gets a say, not just the newest one, and every line carries the
    # reason it was chosen so the student can see the planner is reading his own
    # work rather than a syllabus. Nothing here is invented: each item is a row.
    for b in books:
        mine = []
        if not b["opened"]:
            unopened += 1
            mine.append((0, {"kind": "start", "sha": b["sha"], "page": 1,
                             "text": "افتح صفحة ١",
                             "why": "دي أول صفحة في الكتاب، ومنها هقدر أبني لك خطة"}))
            tasks.extend(mine)
            continue

        # 1. what he got wrong most recently
        wrong = db.q("""SELECT page, q_index, created_at FROM quiz_attempts w
                        WHERE w.student_id=%s AND w.sha=%s AND NOT w.correct
                          AND NOT EXISTS (
                            SELECT 1 FROM quiz_attempts r
                            WHERE r.student_id=w.student_id AND r.sha=w.sha
                              AND r.page=w.page AND r.q_index=w.q_index
                              AND r.correct AND r.created_at > w.created_at)
                        ORDER BY w.created_at DESC LIMIT 1""", (s["id"], b["sha"]), one=True)
        if wrong:
            mine.append((1, {"kind": "mistake", "sha": b["sha"], "page": wrong["page"],
                             "q": wrong["q_index"],
                             "text": "صفحة %d: غلطت في سؤال عليها" % wrong["page"],
                             "why": "السؤال %d على الصفحة دي، جرّبه تاني" % ((wrong["q_index"] or 0) + 1)}))

        # 2. a page he read a while ago and has not been back to
        due = db.q("""SELECT page, max(last_at) AS last_at FROM page_opens
                      WHERE student_id=%s AND sha=%s
                      GROUP BY page HAVING max(last_at) < now() - interval '2 days'
                      ORDER BY max(last_at) LIMIT 1""", (s["id"], b["sha"]), one=True)
        if due:
            days = max(1, int((time.time() - due["last_at"].timestamp()) // 86400))
            mine.append((2, {"kind": "due", "sha": b["sha"], "page": due["page"],
                             "text": "راجع صفحة %d تاني" % due["page"],
                             "why": "عدّى %d يوم على آخر مرة قريتها" % days}))

        # 3. the next page he has not opened in the chapter he is working in
        last = db.q("""SELECT page, text FROM pages WHERE sha=%s AND page=%s""",
                    (b["sha"], b["last_page"] or 1), one=True)
        chapter = None
        if last and last.get("text"):
            import re as _re
            m = _re.search(r"\b(\d+\.\d+)\b", last["text"][:200])
            chapter = m.group(1) if m else None
        nxt = None
        if chapter:
            nxt = db.q("""SELECT p.page FROM pages p
                          LEFT JOIN page_opens o ON o.sha=p.sha AND o.page=p.page AND o.student_id=%s
                          WHERE p.sha=%s AND p.page > %s AND o.page IS NULL
                            AND position(%s in left(coalesce(p.text,''), 200)) > 0
                          ORDER BY p.page LIMIT 1""",
                       (s["id"], b["sha"], b["last_page"] or 0, chapter), one=True)
            if nxt:
                mine.append((3, {"kind": "chapter", "sha": b["sha"], "page": nxt["page"],
                                 "text": "صفحة %d في نفس الفصل اللي بتذاكره" % nxt["page"],
                                 "why": "من الفصل %s ولسه مفتحتهاش" % chapter}))

        # 4. carry on from where he stopped
        if b["last_page"] and b["last_page"] < b["pages"]:
            page_n = b["last_page"] + 1
            mine.append((4, {"kind": "continue", "sha": b["sha"], "page": page_n,
                             "text": "كمّل من صفحة %d" % page_n,
                             "why": "وقفت عند صفحة %d" % b["last_page"]}))

        # 5. anything he has not touched at all
        gap = db.q("""SELECT g.page FROM generate_series(1,%s) AS g(page)
                      LEFT JOIN page_opens o ON o.sha=%s AND o.page=g.page AND o.student_id=%s
                      WHERE o.page IS NULL ORDER BY g.page LIMIT 1""",
                   (b["pages"], b["sha"], s["id"]), one=True)
        if gap:
            mine.append((5, {"kind": "unopened", "sha": b["sha"], "page": gap["page"],
                             "text": "لسه مفتحتش صفحة %d" % gap["page"],
                             "why": "أول صفحة لسه ماوصلتهاش"}))

        # 6. the page he keeps asking about
        q = db.q("""SELECT page, count(*) AS n FROM questions
                    WHERE student_id=%s AND sha=%s GROUP BY page ORDER BY n DESC, page LIMIT 1""",
                 (s["id"], b["sha"]), one=True)
        if q and q["n"] > 1:
            mine.append((6, {"kind": "revisit", "sha": b["sha"], "page": q["page"],
                             "text": "صفحة %d سألت عليها %d مرة" % (q["page"], q["n"]),
                             "why": "دي أكتر صفحة سألت عنها، يبقى فيها حاجة مش واضحة"}))
        tasks.extend(mine)

    titles = {b["sha"]: _short(b["title"], 34) for b in books}
    multi = len(books) > 1
    picked, seen = [], set()
    for _, t in sorted(tasks, key=lambda p: p[0]):
        key = (t.get("sha"), t.get("page"))
        if key in seen:
            continue
        seen.add(key)
        if multi and titles.get(t.get("sha")):
            # LRI ... PDI around the title: without the isolate the cut mark is a neutral
            # character, so in an RTL line it jumps to the far left of the Latin title and
            # reads like a leading ellipsis (2026-12-19)
            t["text"] = "%s · \u2066%s\u2069" % (t["text"], titles[t["sha"]])
        picked.append(t)
    tasks = picked[:3]

    # Freeze today's three so they do not shuffle while he works through them,
    # then mark done from the rows that record the action itself: the page was
    # opened after the item was written, or a correct answer landed after it.
    if tasks:
        have = db.q("SELECT count(*) AS n FROM plan_items WHERE student_id=%s AND day=current_date",
                    (s["id"],), one=True)
        room = 3 - (have["n"] if have else 0)
        for t in tasks[:max(0, room)]:
            db.x("""INSERT INTO plan_items(student_id, day, sha, page, kind, text, why, q_index)
                    VALUES (%s, current_date, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (student_id, day, sha, page, kind) DO UPDATE
                    SET text=EXCLUDED.text, why=EXCLUDED.why, q_index=EXCLUDED.q_index""",
                 (s["id"], t["sha"], t["page"], t["kind"], t["text"], t.get("why") or "",
                  t.get("q")))
        rows = db.q("""SELECT sha, page, kind, text, why, q_index, created_at, done_at
                       FROM plan_items WHERE student_id=%s AND day=current_date
                       ORDER BY done_at NULLS FIRST, id""", (s["id"],))
        tasks = []
        for r in rows:
            done = r["done_at"] is not None
            if not done:
                opened = db.q("""SELECT 1 FROM page_opens
                                 WHERE student_id=%s AND sha=%s AND page=%s AND last_at >= %s
                                 LIMIT 1""", (s["id"], r["sha"], r["page"], r["created_at"]), one=True)
                fixed = None
                if r["kind"] == "mistake":
                    fixed = db.q("""SELECT 1 FROM quiz_attempts
                                    WHERE student_id=%s AND sha=%s AND page=%s AND correct
                                      AND created_at >= %s LIMIT 1""",
                                 (s["id"], r["sha"], r["page"], r["created_at"]), one=True)
                if opened or fixed:
                    db.x("UPDATE plan_items SET done_at=now() WHERE student_id=%s AND day=current_date "
                         "AND sha=%s AND page=%s AND kind=%s",
                         (s["id"], r["sha"], r["page"], r["kind"]))
                    done = True
            tasks.append({"kind": r["kind"], "sha": r["sha"], "page": r["page"],
                          "q": r["q_index"], "text": r["text"], "why": r["why"], "done": done})

    # One sentence for every unopened book, not one per book: two books gave the student the
    # same line twice, with nothing in it to say why there were two (2026-12-19).
    if unopened == 1:
        notes.append("لسه مفتحتش أي صفحة من الكتاب ده، فمش هقدر أقولك إيه اللي وراك")
    elif unopened > 1:
        notes.append("لسه مفتحتش أي صفحة في أي كتاب من %d، فمش هقدر أقولك إيه اللي وراك"
                     % unopened)
    if not books:
        notes.append("مفيش كتاب عندك لسه، ارفع كتابك وأنا هبدأ أحسب لك إيه اللي وراك")
    if len(tasks) < 3 and books:
        notes.append("مش هحط لك حاجة مش مبنية على شغلك، فطلعت %d حاجة بس النهاردة" % len(tasks))
    # the class of bug, not the instance: an identical sentence never prints twice
    notes = list(dict.fromkeys(notes))
    for b in books:
        b["last_at"] = b["last_at"].isoformat() if hasattr(b.get("last_at"), "isoformat") else b.get("last_at")
    done_n = sum(1 for t in tasks if t.get("done"))
    progress = None
    if tasks:
        progress = {"done": done_n, "total": len(tasks),
                    "text": ("خلصت %d من %d النهاردة" % (done_n, len(tasks))) if done_n
                            else ("النهاردة فيه %d حاجة مستنياك" % len(tasks))}
    return jsonify({"books": books, "tasks": tasks, "notes": notes, "progress": progress})


def _payload_texts(payload):
    """The readable strings inside an explanation payload, in reading order."""
    out = []
    for sec in (payload.get("sections") or []):
        head = (sec.get("heading") or "").strip()
        body = (sec.get("body") or "").strip()
        if head:
            out.append(("heading", head))
        if body:
            out.append(("body", body))
    for point in (payload.get("key_points") or []):
        if isinstance(point, str) and point.strip():
            out.append(("point", point.strip()))
    for term in (payload.get("terms") or []):
        if isinstance(term, dict):
            ar = (term.get("ar") or "").strip()
            en = (term.get("en") or "").strip()
            if ar or en:
                out.append(("term", ("%s = %s" % (ar, en)).strip(" =")))
    return out


@app.get("/api/search")
def search():
    """Find a term across every page explanation this student's books already have.

    Explanations are stored once per book and page, so a search costs no model call:
    it reads rows that already exist. Matching runs over the readable strings inside
    each payload, so the snippet a student sees is prose, never raw JSON.
    """
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify({"q": q, "count": 0, "results": []})
    needle = q.lower()
    like = "%" + q + "%"
    rows = db.q("""SELECT e.sha, e.page, e.payload, b.title
                     FROM explanations e LEFT JOIN books b ON b.sha = e.sha
                    WHERE e.payload::text ILIKE %s
                    ORDER BY e.page LIMIT 60""", (like,))
    out, seen = [], set()
    for r in rows:
        key = (r["sha"], r["page"])
        if key in seen:
            continue
        texts = _payload_texts(r["payload"] or {})
        heading, snippet = "", ""
        for kind, text in texts:
            i = text.lower().find(needle)
            if i < 0:
                continue
            if not snippet:
                lo, hi = max(0, i - 90), min(len(text), i + 150)
                snippet = ("..." if lo else "") + text[lo:hi] + ("..." if hi < len(text) else "")
            if kind == "heading":
                heading = text
                break
        if not snippet:
            continue
        if not heading:
            for kind, text in texts:
                if kind == "heading":
                    heading = text
                    break
        seen.add(key)
        out.append({"sha": r["sha"], "page": r["page"], "title": r["title"] or "",
                    "heading": heading, "snippet": snippet})
    return jsonify({"q": q, "count": len(out), "results": out[:20]})


@app.get("/api/questions")
def my_questions():
    """Everything he has asked, across every book, newest first.

    A question used to live only on the page that produced it, so three weeks
    later it was gone unless he remembered the page. This is the list he can
    come back to. Scoped to the signed in student by the query itself, not by
    anything the browser sends.
    """
    s, err = need()
    if err:
        return err
    term = (request.args.get("q") or "").strip()[:120]
    book = (request.args.get("book") or "").strip()
    like = "%" + term + "%"
    rows = db.q("""SELECT q.id, q.sha, b.title, q.page, q.question, q.answer, q.pointer,
                          q.attachment, q.created_at
                   FROM questions q JOIN books b ON b.sha = q.sha
                   WHERE q.student_id = %s
                     AND (%s = '' OR q.question ILIKE %s OR q.answer ILIKE %s)
                     AND (%s = '' OR q.sha = %s)
                   ORDER BY q.id DESC LIMIT 100""", (s["id"], term, like, like, book, book))
    for r in rows:
        if hasattr(r["created_at"], "isoformat"):
            r["created_at"] = r["created_at"].isoformat()
    # The books he has asked in, newest first, counted over everything rather than over
    # the current search: a chip that vanishes because of the word he typed is a control
    # that fights him (2026-12-19).
    books = db.q("""SELECT q.sha, b.title, count(*) AS n, max(q.id) AS last
                    FROM questions q JOIN books b ON b.sha = q.sha
                    WHERE q.student_id = %s
                    GROUP BY q.sha, b.title ORDER BY last DESC""", (s["id"],))
    return jsonify({"questions": rows, "term": term, "book": book,
                    "books": [{"sha": r["sha"], "title": r["title"], "count": r["n"]} for r in books]})


SEED_MARK = "[seed] "


@app.post("/seeds/questions")
def seeds_questions():
    """Synthetic rows so the questions list can be walked at thirty and past the cap.

    Not a student route and not linked anywhere. It is guarded by the same shared secret
    the assignment engine uses, it only ever writes rows whose question starts with
    SEED_MARK, and it deletes only those. It exists to prove a screen costs no model call
    and goes away with the next deploy (2026-12-19).
    """
    secret = (os.environ.get("AE_SHARED_SECRET") or "").strip()
    if not secret or request.headers.get("X-AE-Secret") != secret:
        return jsonify({"error": "no"}), 403
    b = request.get_json(force=True, silent=True) or {}
    st = db.q("SELECT id FROM students WHERE email=%s",
              ((b.get("email") or "").strip().lower(),), one=True)
    if not st:
        return jsonify({"error": "no such student"}), 404
    if b.get("delete"):
        return jsonify({"deleted": db.x(
            "DELETE FROM questions WHERE student_id=%s AND question LIKE %s",
            (st["id"], SEED_MARK + "%"))})
    n = max(0, min(int(b.get("n") or 0), 200))
    books = db.q("""SELECT b.sha, b.title, b.pages FROM books b
                    JOIN (SELECT sha FROM books ORDER BY pages DESC LIMIT 2) t ON t.sha = b.sha""")
    if not books:
        return jsonify({"error": "no books"}), 400
    made = 0
    for i in range(n):
        bk = books[i % len(books)]
        page = 1 + (i * 7) % max(1, bk["pages"])
        qtext = (SEED_MARK + "سؤال تجريبي رقم %d عن %s في الصفحة %d"
                 % (i + 1, ("التحميل", "الالتهاب", "المدى الحركي", "التوازن")[i % 4], page))
        atext = ("ده رد تجريبي مكتوب عشان أجرّب الشاشة بس، مش رد حقيقي على سؤال حقيقي. "
                 "السطر التاني بيوري إن الرد بياخد مساحة لما يتفتح، والسطر التالت كمان.")
        db.x("""INSERT INTO questions(sha, page, student_id, question, answer, created_at)
                VALUES(%s,%s,%s,%s,%s, now() - (%s || ' days')::interval)""",
             (bk["sha"], page, st["id"], qtext, atext, str(i % 9)))
        made += 1
    return jsonify({"made": made, "books": [b_["title"] for b_ in books]})


@app.get("/api/books/<sha>/pages/<int:page>/questions")
def page_questions(sha, page):
    s, err = need()
    if err:
        return err
    rows = db.q("""SELECT id, question, answer, pointer, attachment, created_at
                   FROM questions WHERE sha=%s AND page=%s AND student_id=%s
                   ORDER BY id DESC LIMIT 20""", (sha, page, s["id"]))
    for r in rows:
        if hasattr(r["created_at"], "isoformat"):
            r["created_at"] = r["created_at"].isoformat()
    return jsonify({"questions": rows})


@app.post("/api/books/<sha>/pages/<int:page>/ask/stream")
def ask_stream(sha, page):
    s, err = need()
    if err:
        return err
    body = request.get_json(force=True, silent=True) or {}
    qtext = (body.get("q") or "").strip()
    if len(qtext) < 3:
        return jsonify({"error": "اكتب سؤالك"}), 400
    pg = db.q("SELECT text FROM pages WHERE sha=%s AND page=%s", (sha, page), one=True)
    if not pg:
        return jsonify({"error": "not found"}), 404
    try:
        page_text = ocr.ensure(sha, page, pg["text"])
    except Exception:
        page_text = (pg["text"] or "").strip()
    if len(page_text) < 40:
        return jsonify({"error": "الصفحة دي مش مقروءة: مفيش نص فيها ولا صورة واضحة. "
                                 "جرّب تصورها تاني بإضاءة أحسن أو ترفع نسخة أوضح."}), 422
    att = (body.get("attachment_text") or "").strip() or None
    att_name = (body.get("attachment_name") or "")[:120]
    sid = s["id"]
    t0 = time.time()
    q_norm = None if att else model.normalise_question(qtext)
    hit = None
    if q_norm:
        hit = db.q("""SELECT answer, pointer, provider FROM answer_cache
                      WHERE sha=%s AND page=%s AND prompt_ver=%s AND q_norm=%s""",
                   (sha, page, PROMPT_VERSION, q_norm), one=True)

    def gen():
        parts, pointer, used = [], "", ""
        if hit:
            db.x("""UPDATE answer_cache SET hits=hits+1
                    WHERE sha=%s AND page=%s AND prompt_ver=%s AND q_norm=%s""",
                 (sha, page, PROMPT_VERSION, q_norm))
            text = hit["answer"]
            for i in range(0, len(text), 60):
                yield "data: " + json.dumps({"t": text[i:i + 60], "p": "cache"},
                                            ensure_ascii=False) + "\n\n"
            pointer = hit["pointer"]
            try:
                db.x("""INSERT INTO questions(sha,page,student_id,question,answer,pointer,attachment,provider)
                        VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                     (sha, page, sid, qtext, text, pointer, att_name, "cache"))
            except Exception:
                pass
            yield "data: " + json.dumps({"done": True, "pointer": pointer,
                                         "seconds": round(time.time() - t0, 3),
                                         "chars": len(text), "provider": "cache",
                                         "cached": True}, ensure_ascii=False) + "\n\n"
            return
        try:
            for delta, ptr, who in model.stream_answer(page_text, qtext, att,
                                                      provider=body.get("provider") or "auto"):
                if delta:
                    parts.append(delta)
                    yield "data: " + json.dumps(
                        {"t": delta, "srv": round(time.time() - t0, 2), "p": who},
                        ensure_ascii=False) + "\n\n"
                pointer = ptr or pointer
                used = who
        except Exception as e:
            yield "data: " + json.dumps(
                {"error": "الموديل مش متاح دلوقتي، جرّب تاني بعد شوية",
                 "reason": str(e)[:160]}, ensure_ascii=False) + "\n\n"
            return
        answer = "".join(parts).strip()
        try:
            db.x("""INSERT INTO questions(sha,page,student_id,question,answer,pointer,attachment,provider)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                 (sha, page, sid, qtext, answer, pointer, att_name, "gemini"))
        except Exception:
            pass
        if q_norm and answer:
            try:
                db.x("""INSERT INTO answer_cache(sha,page,prompt_ver,q_norm,answer,pointer,provider)
                        VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                     (sha, page, PROMPT_VERSION, q_norm, answer, pointer, used or "model"))
            except Exception:
                pass
        yield "data: " + json.dumps({"done": True, "pointer": pointer,
                                     "seconds": round(time.time() - t0, 1),
                                     "chars": len(answer), "provider": used},
                                    ensure_ascii=False) + "\n\n"

    resp = Response(stream_with_context(gen()), mimetype="text/event-stream")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["X-Accel-Buffering"] = "no"
    return resp


@app.post("/api/attach")
def attach():
    """Read an attachment into text, or say plainly that it could not be read.

    Bounded on purpose: the first eight pages or 20k characters, and the answer
    says which pages it used when the bound cut something.
    """
    s, err = need()
    if err:
        return err
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "مفيش ملف"}), 400
    raw = f.read()
    if len(raw) > 25 * 1024 * 1024:
        return jsonify({"error": "الملف أكبر من ٢٥ ميجا"}), 413
    name = f.filename or "file"
    low = name.lower()
    text, used, note = "", 0, ""
    try:
        if low.endswith(".pdf"):
            import fitz
            doc = fitz.open(stream=raw, filetype="pdf")
            n = min(doc.page_count, 8)
            text = "\n".join((doc[i].get_text("text") or "") for i in range(n))
            used = n
            if doc.page_count > n:
                note = "قرأت أول %d صفحة من %d" % (n, doc.page_count)
            if len(text.strip()) < 40:
                # A scan has no text layer, so the words are only in the image. Read the
                # first pages off their pictures rather than handing the student a dead end.
                parts, ocr_n = [], 0
                for i in range(min(doc.page_count, 3)):
                    page = doc[i]
                    long_side = max(page.rect.width, page.rect.height)
                    scale = min(1.0, 1600.0 / long_side) if long_side else 1.0
                    jpeg = page.get_pixmap(matrix=fitz.Matrix(scale, scale)).tobytes(
                        "jpeg", jpg_quality=75)
                    if ocr.looks_blank(jpeg):
                        continue
                    got = model.transcribe_page_image(jpeg)
                    if got.strip():
                        parts.append(got)
                        ocr_n += 1
                text = "\n".join(parts)
                used = ocr_n
                if ocr_n:
                    note = "الملف صور ممسوحة، وقريت %d صفحة منه بالـ OCR" % ocr_n
            doc.close()
        elif low.endswith(".docx"):
            import re
            import zipfile
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                xml = z.read("word/document.xml").decode("utf-8", "replace")
            text = re.sub(r"<[^>]+>", " ", xml)
        elif low.endswith(".pptx"):
            import re
            import zipfile
            parts = []
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                names = sorted(n for n in z.namelist() if n.startswith("ppt/slides/slide"))
                for n in names[:12]:
                    parts.append(re.sub(r"<[^>]+>", " ", z.read(n).decode("utf-8", "replace")))
            text = "\n".join(parts)
            used = min(len(names), 12)
        elif low.endswith((".txt", ".md", ".csv")):
            text = raw.decode("utf-8", "replace")
        elif low.endswith((".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif")):
            # A photo of a printed page has no text layer, so the words come off the image
            # itself. Before this, the error message told the student to send a clear image
            # and every image was then refused (main 2026-12-18 10:52).
            jpeg = ocr.image_to_jpeg(raw)
            if ocr.looks_blank(jpeg):
                return jsonify({"error": "الصورة مفيهاش كلام مقروء، جرّب صورة أقرب وأوضح"}), 415
            text = model.transcribe_page_image(jpeg)
            used = 1
            note = "الصورة اتقرأت، ولو فيه كلمة غلط صحّحها في سؤالك"
            if not text.strip():
                return jsonify({"error": "مقدرتش أقرا كلام في الصورة دي، جرّب صورة أقرب وأوضح"}), 415
        else:
            return jsonify({"error": "مش قادر أقرا الصيغة دي (%s). ابعت PDF أو Word أو PowerPoint أو صورة JPG/PNG." % name}), 415
    except model.ModelError as e:
        # the student gets one plain sentence; the reason stays in the host's log
        app.logger.warning("attach: the image could not be read: %s", e)
        return jsonify({"error": "قراءة الصورة مش متاحة دلوقتي، جرّب تاني بعد شوية"}), 503
    except Exception as e:
        return jsonify({"error": "مش قادر أقرا الملف ده"}), 415
    text = " ".join(text.split())[:20000]
    if not text.strip():
        return jsonify({"error": "مفيش كلام مقروء في الملف ده. صوّر الصفحة بالموبايل وابعتها كصورة، وأنا هقراها."}), 415
    return jsonify({"text": text, "name": name, "pages_used": used, "note": note})


@app.get("/")
def index():
    return send_from_directory(WEB, "index.html", max_age=0)


@app.get("/<path:path>")
def static_files(path):
    # ETag and Last-Modified come free from send_from_directory, so a returning
    # browser gets a 304 with no body instead of the same file again. Code is
    # revalidated every time rather than held for ten minutes: after a deploy a
    # stale app.js is a bug that looks like a broken feature, and a 304 costs
    # about two hundred bytes.
    age = 0 if path.endswith((".js", ".html")) else 600
    return send_from_directory(WEB, path, max_age=age)


db.init()
def _engine_key(name):
    """Keys for the assignment engine, resolved where they already live.

    Gemini comes from the environment; Groq and anything Cloudflare stay in the
    settings table so they rotate without a redeploy. Returns None rather than
    raising, because the module reports a missing credential as a plain reason.
    """
    try:
        if name == "gemini":
            return (os.environ.get("GEMINI_API_KEY") or "").strip() or None
        key = {"groq": "groq_api_key", "cloudflare": "cloudflare_api_token",
               "cloudflare_account_id": "cloudflare_account_id"}.get(name)
        if not key:
            return None
        row = db.q("SELECT value FROM settings WHERE key=%s", (key,), one=True)
        return (row["value"] or "").strip() if row and row.get("value") else None
    except Exception:
        return None


def _mount_assignment_engine():
    """Mount the assignment engine under a prefix no student UI links to.

    It is a separate WSGI app with its own routes, its own shared secret and its
    own errors, so a failure inside it cannot become a quiz or planner error. If
    the mount fails the rest of the site is untouched and the route simply does
    not exist.
    """
    import pathlib
    import sys as _sys
    here = pathlib.Path(__file__).resolve().parent.parent
    root = here / "engine"
    if not (root / "sanad_engine").is_dir():
        return
    if str(root) not in _sys.path:
        _sys.path.insert(0, str(root))
    try:
        from sanad_engine import create_app as _engine_app
        from werkzeug.middleware.dispatcher import DispatcherMiddleware
        # The pipeline reads a few files relative to its own root (sources/manifest.json),
        # so a run happens with the engine root as the working directory. The student app
        # itself only ever touches absolute paths, and the change is undone when the run ends.
        try:
            import sanad_engine.runner as _runner
            if not getattr(_runner.generate, "_sanad_cwd", False):
                _orig_generate = _runner.generate

                def _generate_in_engine(*a, **kw):
                    old_cwd = os.getcwd()
                    try:
                        os.chdir(str(root))
                        return _orig_generate(*a, **kw)
                    finally:
                        try:
                            os.chdir(old_cwd)
                        except Exception:
                            pass

                _generate_in_engine._sanad_cwd = True
                _runner.generate = _generate_in_engine
        except Exception:
            pass
        # the store goes in Postgres, not in this worker's memory: with two gunicorn
        # workers a status read landed on the worker that did not hold the job and answered
        # "unknown job", and a finished deck was only downloadable from the worker that made it
        from engine_store import PgJobStore
        engine = _engine_app(key_provider=_engine_key, job_store=PgJobStore())
        routes = {"/ae-2f8d41": engine}
        app.wsgi_app = DispatcherMiddleware(app.wsgi_app, routes)
    except Exception:
        import traceback as _tb
        _tb.print_exc()


_mount_assignment_engine()


def _ae_guard():
    """Fail engine runs the host can see have outlived their deadline."""
    try:
        ae_jobs.ensure()
    except Exception:
        pass
    while True:
        try:
            ae_jobs.sweep()
        except Exception:
            pass
        time.sleep(60)


threading.Thread(target=_ae_guard, daemon=True, name="ae-guard").start()

worker.start()
