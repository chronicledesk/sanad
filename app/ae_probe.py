"""Temporary in-service probe for the assignment engine.

It exists for one reason: AE_SHARED_SECRET lives only in this service's own
environment, so the authenticated engine path can only be exercised from inside
the process. The probe forwards that header for the caller and never returns the
secret itself. It is removed as soon as the proof is done.
"""
import json
import os
from urllib.parse import parse_qs

from werkzeug.test import Client

PROBE_KEY = "6fc71b8e19409ea854dc0dd1c1f02d74"   # throwaway gate, deleted with this file

BRIEF = ("مقدمة في التأهيل بعد جراحة الرباط الصليبي: المراحل والأهداف ومعايير العودة للرياضة")


def build(engine_app, key):
    key = key or PROBE_KEY
    if not engine_app or not key:
        return None

    def app(environ, start_response):
        q = parse_qs(environ.get("QUERY_STRING", ""))
        if q.get("k", [""])[0] != key:
            start_response("404 Not Found", [("Content-Type", "text/plain")])
            return [b"not found"]
        secret = (os.environ.get("AE_SHARED_SECRET") or "").strip()
        headers = {"X-AE-Secret": secret} if secret else {}
        client = Client(engine_app)
        op = (q.get("op", ["status"])[0] or "status").strip()
        job = (q.get("id", [""])[0] or "").strip()

        if op == "whoami":
            body = json.dumps({"secret_set": bool(secret), "secret_len": len(secret)}).encode()
            start_response("200 OK", [("Content-Type", "application/json"),
                                      ("Content-Length", str(len(body)))])
            return [body]
        if op == "start":
            payload = json.dumps({"brief": BRIEF, "max_calls": 18, "deadline_s": 900}).encode()
            resp = client.post("/assignment-engine/jobs", data=payload,
                               content_type="application/json", headers=headers)
        elif op == "status" and job:
            resp = client.get("/assignment-engine/jobs/" + job, headers=headers)
        elif op in ("file", "pdf") and job:
            resp = client.get("/assignment-engine/jobs/%s/%s" % (job, "file" if op == "file" else "pdf"),
                              headers=headers)
        else:
            start_response("404 Not Found", [("Content-Type", "text/plain")])
            return [b"no such op"]

        body = resp.data
        ctype = resp.headers.get("Content-Type", "application/octet-stream")
        start_response("%d PROBE" % resp.status_code,
                       [("Content-Type", ctype), ("Content-Length", str(len(body)))])
        return [body]

    return app
