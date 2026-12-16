"""Verify the module without touching a student, a live route, or the provider's quota.

    python -m sanad_engine.selftest

It checks the three things that can break a mount before any real run: the app answers, the
shared-secret header is enforced, and a missing credential produces a plain reason instead of an
exception. It never calls a model, so it costs nothing and cannot disturb the live site.
"""
import io
import json
import os
import sys


def _call(app, method, path, body=None, secret=None):
    raw = json.dumps(body).encode() if body is not None else b""
    env = {"REQUEST_METHOD": method, "PATH_INFO": path, "CONTENT_LENGTH": str(len(raw)),
           "wsgi.input": io.BytesIO(raw), "HTTP_X_AE_SECRET": secret or ""}
    box = {}

    def start(status, headers):
        box["status"] = status
        box["headers"] = headers

    payload = b"".join(app(env, start))          # the app runs first: start_response fills box
    return box.get("status", ""), payload


def main():
    import sanad_engine
    os.environ.setdefault("AE_SHARED_SECRET", "selftest")
    checks = []

    app = sanad_engine.create_app(key_provider=lambda name: None)
    status, _ = _call(app, "GET", "/assignment-engine/health")
    checks.append(("health answers", status.startswith("200")))

    status, _ = _call(app, "POST", "/assignment-engine/jobs", {"brief": "brief without a secret"})
    checks.append(("missing secret refused", status.startswith("401")))

    status, body = _call(app, "POST", "/assignment-engine/jobs",
                         {"brief": "إعادة التأهيل بعد جراحة الرباط الصليبي، من 10 إلى 12 سلايد"},
                         secret=os.environ["AE_SHARED_SECRET"])
    job = json.loads(body).get("job_id") if status.startswith("202") else None
    checks.append(("job accepted", bool(job)))

    import time
    reason = ""
    if job:
        for _ in range(20):
            time.sleep(0.5)
            status, body = _call(app, "GET", "/assignment-engine/jobs/%s" % job,
                                 secret=os.environ["AE_SHARED_SECRET"])
            data = json.loads(body)
            if data["status"] != "running":
                reason = data["reason"]
                break
    checks.append(("missing credential reported plainly",
                   "provider not configured" in (reason or "")))

    for name, ok in checks:
        print("%-32s %s" % (name, "ok" if ok else "FAILED"))
    return 0 if all(ok for _, ok in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
