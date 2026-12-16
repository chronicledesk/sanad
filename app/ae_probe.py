"""Temporary in-service check: does the Cloudflare token carry Workers AI?

Reads CF_API_TOKEN and CF_ACCOUNT_ID from this service's own environment and asks
Cloudflare directly. It returns status codes and model names, never the token.
Removed as soon as the answer is recorded.
"""
import json
import os
import urllib.error
import urllib.request
from urllib.parse import parse_qs

PROBE_KEY = "6fc71b8e19409ea854dc0dd1c1f02d74"   # throwaway gate, deleted with this file


def _cf():
    token = (os.environ.get("CF_API_TOKEN") or os.environ.get("CLOUDFLARE_API_TOKEN") or "").strip()
    account = (os.environ.get("CF_ACCOUNT_ID") or os.environ.get("CLOUDFLARE_ACCOUNT_ID") or "").strip()
    shape = {"token_set": bool(token), "token_len": len(token),
             "account_set": bool(account), "account_len": len(account),
             "account_hex": bool(account) and all(c in "0123456789abcdef" for c in account.lower()),
             "model_env": os.environ.get("AE_CF_MODEL") or ""}
    if not token or not account:
        return dict(shape, ok=False, reason="token or account id missing")
    url = ("https://api.cloudflare.com/client/v4/accounts/%s/ai/models/search?per_page=100" % account)
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token,
                                               "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as fh:
            body = json.loads(fh.read().decode("utf-8"))
            status = fh.status
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "ignore")[:300]
        except Exception:
            pass
        return dict(shape, ok=False, status=exc.code, reason=detail)
    except Exception as exc:
        return dict(shape, ok=False, reason="%s: %s" % (type(exc).__name__, str(exc)[:160]))
    models = sorted(m.get("name") or m.get("id") for m in (body.get("result") or []))
    return dict(shape, ok=True, status=status, success=body.get("success"),
                count=len(models), models=models)


def build(engine_app, key):
    key = key or PROBE_KEY
    if not key:
        return None

    def app(environ, start_response):
        q = parse_qs(environ.get("QUERY_STRING", ""))
        if q.get("k", [""])[0] != key:
            start_response("404 Not Found", [("Content-Type", "text/plain")])
            return [b"not found"]
        op = (q.get("op", ["whoami"])[0] or "whoami").strip()
        if op == "whoami":
            body = {"secret_set": bool((os.environ.get("AE_SHARED_SECRET") or "").strip()),
                    "ae_provider": os.environ.get("AE_PROVIDER") or "",
                    "ae_cf_model": os.environ.get("AE_CF_MODEL") or ""}
        elif op == "cf":
            body = _cf()
        else:
            start_response("404 Not Found", [("Content-Type", "text/plain")])
            return [b"no such op"]
        raw = json.dumps(body).encode()
        start_response("200 OK", [("Content-Type", "application/json"),
                                  ("Content-Length", str(len(raw)))])
        return [raw]

    return app
