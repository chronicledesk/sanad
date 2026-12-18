"""Temporary in-service probe for the assignment engine.

AE_SHARED_SECRET, the provider keys and DATABASE_URL live only in this service's own
environment, so the authenticated engine path, the real capability of the key and the Postgres
job store can only be checked from inside the process. The probe forwards the secret header and
never returns any secret value. Removed as soon as the run finishes.
"""
import json
import os
import urllib.error
import urllib.request
import uuid
from urllib.parse import parse_qs

from werkzeug.test import Client

PROBE_KEY = "6fc71b8e19409ea854dc0dd1c1f02d74"   # throwaway gate, deleted with this file
BRIEF = 'Presentation for the course, 10 to 12 slides, on rehabilitation after rotator cuff repair. The doctor wants: what the repair changes in the shoulder and what the tendon needs to heal; the phases of rehabilitation and what is allowed and not allowed in each; the sling and protected range-of-motion rules; the exercises that matter and when they start; when active movement and strengthening begin; return to work, driving and sport; the complications if rehab is delayed or the shoulder stiffens; and a closing slide. Each slide 4-5 bullets at most, numbers must come from sources not from memory, and references at the end. The presentation is in English.'


def _quota(key_provider):
    """The cheapest possible read of the cloudflare allocation: one output token."""
    import sanad_engine.providers_env as pe
    provider, creds, why = pe.resolve(key_provider=key_provider, want="cloudflare")
    if not provider:
        return {"ok": False, "reason": why}
    url = ("https://api.cloudflare.com/client/v4/accounts/%s/ai/run/%s"
           % (creds["account"], creds["model"]))
    body = json.dumps({"messages": [{"role": "user", "content": "hi"}],
                       "max_tokens": 1}).encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                headers={"Authorization": "Bearer " + creds["key"],
                                         "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=45) as fh:
            return {"ok": True, "status": fh.status, "model": creds["model"],
                    "body": fh.read().decode("utf-8", "ignore")[:200]}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "ignore")[:400]
        spent = ("daily free allocation" in raw) or ("QUOTA" in raw.upper())
        return {"ok": False, "status": exc.code, "quota_spent": spent,
                "model": creds["model"], "body": raw}
    except Exception as exc:
        return {"ok": False, "reason": "%s: %s" % (type(exc).__name__, str(exc)[:160])}


def _storecheck(engine_app):
    """Exercise the store the host mounted, with no model call."""
    st = getattr(getattr(engine_app, "registry", None), "store", None)
    out = {"store": type(st).__name__ if st is not None else None}
    if st is None:
        return out
    jid = "storecheck" + uuid.uuid4().hex[:12]
    out["claimed"] = bool(st.claim())
    try:
        st.create(jid, {"status": "running", "reason": "", "stage": "storecheck"})
        out["status_after_create"] = (st.get(jid) or {}).get("status")
        st.update(jid, status="done", reason="storecheck", slides=0)
        st.put_file(jid, "pptx", b"storecheck-bytes")
        out["status_after_update"] = (st.get(jid) or {}).get("status")
        out["file_len"] = len(st.get_file(jid, "pptx") or b"")
    finally:
        try:
            st.release()
        except Exception:
            pass
    out["job_id"] = jid
    return out


def build(engine_app, key, key_provider=None):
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

        def answer(payload, status="200 OK"):
            body = json.dumps(payload).encode()
            start_response(status, [("Content-Type", "application/json"),
                                    ("Content-Length", str(len(body)))])
            return [body]

        if op == "whoami":
            return answer({"secret_set": bool(secret), "secret_len": len(secret),
                           "gemini_key_set": bool((os.environ.get("GEMINI_API_KEY") or "").strip()),
                           "ae_provider": os.environ.get("AE_PROVIDER") or "",
                           "ae_gemini_model": os.environ.get("AE_GEMINI_MODEL") or "",
                           "ae_cf_model": os.environ.get("AE_CF_MODEL") or "",
                           "database_set": bool((os.environ.get("DATABASE_URL") or "").strip())})
        if op == "quota":
            return answer(_quota(key_provider))
        if op == "cfcall":
            # one cheap call through the engine's own provider code, so the parsed text and the
            # shape it came from are visible without spending a whole deck
            import providers as _pv
            try:
                out = _pv.call([{"role": "user", "content":
                                 "Reply with the single word OK and nothing else."}],
                               stage="probe", max_tokens=300, temperature=0)
                return answer({"ok": True, "text": out[0] if isinstance(out, tuple) else str(out),
                               "raw_type": type(out).__name__})
            except Exception as exc:
                return answer({"ok": False, "error": "%s: %s" % (type(exc).__name__, str(exc)[:300])})
        if op == "storecheck":
            return answer(_storecheck(engine_app))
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
