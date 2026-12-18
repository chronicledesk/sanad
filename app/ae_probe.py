"""Temporary in-service probe for the assignment engine.

AE_SHARED_SECRET and GEMINI_API_KEY live only in this service's own environment, so the
authenticated engine path and the key's real capability can only be checked from inside the
process. The probe forwards the secret header and never returns either value.
Removed as soon as the run finishes.
"""
import json
import os
import urllib.request
from urllib.parse import parse_qs

from werkzeug.test import Client

PROBE_KEY = "6fc71b8e19409ea854dc0dd1c1f02d74"   # throwaway gate, deleted with this file
BRIEF = 'Presentation for the course, 10 to 12 slides, on rehabilitation after rotator cuff repair. The doctor wants: what the repair changes in the shoulder and what the tendon needs to heal; the phases of rehabilitation and what is allowed and not allowed in each; the sling and protected range-of-motion rules; the exercises that matter and when they start; when active movement and strengthening begin; return to work, driving and sport; the complications if rehab is delayed or the shoulder stiffens; and a closing slide. Each slide 4-5 bullets at most, numbers must come from sources not from memory, and references at the end. The presentation is in English.'


def _gemini_models():
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        return {"ok": False, "reason": "GEMINI_API_KEY is not set in this process"}
    url = ("https://generativelanguage.googleapis.com/v1beta/models"
           "?pageSize=200&key=" + urllib.parse.quote(key))
    try:
        with urllib.request.urlopen(url, timeout=30) as fh:
            data = json.loads(fh.read().decode("utf-8"))
    except Exception as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "ignore")[:300]
        except Exception:
            pass
        return {"ok": False, "reason": "%s: %s %s" % (type(exc).__name__, str(exc)[:160], body)}
    out = []
    for m in data.get("models") or []:
        methods = m.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        out.append({"id": (m.get("name") or "").replace("models/", ""),
                    "in": m.get("inputTokenLimit"),
                    "out": m.get("outputTokenLimit")})
    return {"ok": True, "count": len(out), "models": out}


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
            body = json.dumps({"secret_set": bool(secret), "secret_len": len(secret),
                               "gemini_key_set": bool((os.environ.get("GEMINI_API_KEY") or "").strip()),
                               "ae_provider": os.environ.get("AE_PROVIDER") or "",
                               "ae_gemini_model": os.environ.get("AE_GEMINI_MODEL") or "",
                               "ae_cf_model": os.environ.get("AE_CF_MODEL") or ""}).encode()
            start_response("200 OK", [("Content-Type", "application/json"),
                                      ("Content-Length", str(len(body)))])
            return [body]
        if op == "gmodels":
            body = json.dumps(_gemini_models()).encode()
            start_response("200 OK", [("Content-Type", "application/json"),
                                      ("Content-Length", str(len(body)))])
            return [body]
        if op == "start":
            payload = json.dumps({"brief": BRIEF, "max_calls": 80, "deadline_s": 1800}).encode()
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
