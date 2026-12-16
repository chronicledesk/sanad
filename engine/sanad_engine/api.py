"""Plain WSGI app: no framework, no student-facing surface, its own prefix and its own errors.

Mount it wherever the host likes, e.g. with Flask:
    app.wsgi_app = DispatcherMiddleware(app.wsgi_app, {"/internal/assignment-engine": ae_app})
Every response is JSON except the file download. A failure inside a run is reported as a job
status, never raised into the host application's error handling.
"""
import json
import os

from .jobs import Busy, Registry

PREFIX = "/assignment-engine"


def _json(start_response, status, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    start_response(status, [("Content-Type", "application/json; charset=utf-8"),
                            ("Content-Length", str(len(body))),
                            ("Cache-Control", "no-store")])
    return [body]


def create_app(registry=None, key_provider=None, secret_env="AE_SHARED_SECRET",
               max_calls=None, deadline_s=None, job_store=None):
    """job_store: optional host-supplied store (see stores.py) so state survives a restart and
    is shared across gunicorn workers. Defaults to the in-memory store."""
    registry = registry or Registry(max_calls=max_calls or 60, deadline_s=deadline_s or 900,
                                    store=job_store)

    def app(environ, start_response):
        path = environ.get("PATH_INFO", "")
        method = environ.get("REQUEST_METHOD", "GET").upper()

        if path.rstrip("/") == PREFIX + "/health":
            provider = os.environ.get("AE_PROVIDER") or "auto"
            return _json(start_response, "200 OK",
                         {"ok": True, "service": "assignment-engine", "provider": provider})

        secret = os.environ.get(secret_env)
        if secret and environ.get("HTTP_X_AE_SECRET") != secret:
            return _json(start_response, "401 Unauthorized", {"ok": False, "reason": "bad or missing secret header"})

        try:
            if method == "POST" and path.rstrip("/") == PREFIX + "/jobs":
                length = int(environ.get("CONTENT_LENGTH") or 0)
                raw = environ["wsgi.input"].read(length) if length else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8") or "{}")
                except ValueError:
                    return _json(start_response, "400 Bad Request", {"ok": False, "reason": "body is not JSON"})
                brief = payload.get("brief")
                if isinstance(brief, dict):
                    # a structured brief (course, topic, slide_range, language): the run reads
                    # the fields instead of spending a call to turn a sentence back into them
                    brief = dict(brief)
                elif isinstance(brief, str):
                    brief = brief.strip()
                else:
                    brief = ""
                if not brief or (isinstance(brief, str) and len(brief) < 8):
                    return _json(start_response, "400 Bad Request",
                                 {"ok": False, "reason": "brief is missing or too short"})
                try:
                    job_id = registry.submit(brief, key_provider=key_provider,
                                             max_calls=payload.get("max_calls"),
                                             deadline_s=payload.get("deadline_s"))
                except Busy as exc:
                    return _json(start_response, "429 Too Many Requests", {"ok": False, "reason": str(exc)})
                return _json(start_response, "202 Accepted", {"ok": True, "job_id": job_id})

            parts = [p for p in path.split("/") if p]
            if len(parts) >= 3 and parts[0] == "assignment-engine" and parts[1] == "jobs":
                job_id = parts[2]
                if len(parts) == 4 and parts[3] in ("file", "pdf"):
                    blob = registry.file(job_id, "pptx" if parts[3] == "file" else "pdf")
                    if blob is None:
                        return _json(start_response, "404 Not Found",
                                     {"ok": False, "reason": "no finished file for that job"})
                    ctype = ("application/vnd.openxmlformats-officedocument.presentationml.presentation"
                             if parts[3] == "file" else "application/pdf")
                    start_response("200 OK", [("Content-Type", ctype),
                                              ("Content-Length", str(len(blob))),
                                              ("Content-Disposition",
                                               'attachment; filename="assignment-%s.%s"'
                                               % (job_id[:8], "pptx" if parts[3] == "file" else "pdf"))])
                    return [blob]
                job = registry.status(job_id)
                if job is None:
                    return _json(start_response, "404 Not Found", {"ok": False, "reason": "unknown job"})
                return _json(start_response, "200 OK", dict(job, ok=job["status"] == "done", job_id=job_id))
        except Exception as exc:                    # the host's error handling never sees a run
            return _json(start_response, "500 Internal Server Error",
                         {"ok": False, "reason": "%s: %s" % (type(exc).__name__, str(exc)[:160])})

        return _json(start_response, "404 Not Found", {"ok": False, "reason": "no such route"})

    app.registry = registry
    return app
