"""The module's own API, end to end, with the model replayed: job in, deck bytes out.

    python3 qa/api_proof_test.py

This is the proof that the wiring holds after the batching change: the same routes Sanad
mounts, a structured brief (no brief call), the job status carrying calls and tokens, and the
pptx coming back as bytes. The provider is replayed from a finished run, so there is no key,
no network and no spend.
"""
import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.chdir(ROOT)

import providers                                     # noqa: E402
from sanad_engine.api import create_app              # noqa: E402
from callcount_test import Replayer, STATE, SOURCES  # noqa: E402
import gather                                        # noqa: E402
import shutil                                        # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print("%-4s %s%s" % ("ok" if ok else "FAIL", name, (" - " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def request(app, method, path, body=None, secret="s3cret"):
    raw = json.dumps(body).encode() if body is not None else b""
    env = {"REQUEST_METHOD": method, "PATH_INFO": path, "CONTENT_LENGTH": str(len(raw)),
           "wsgi.input": io.BytesIO(raw), "HTTP_X_AE_SECRET": secret or ""}
    box = {}

    def start_response(status, headers):
        box["status"] = status
        box["headers"] = headers

    out = b"".join(app(env, start_response))
    return box["status"], out


def main():
    if not os.path.exists(STATE) or not os.path.isdir(SOURCES):
        print("SKIP: needs a finished run to replay (%s), which is a working copy, not part of "
              "the module archive." % STATE)
        return 0
    state = json.load(open(STATE, encoding="utf-8"))
    b = state["brief"]
    replayer = Replayer(state)
    saved = providers.call, gather.fetch_for
    providers.call = replayer

    def fake_fetch(plan, folder, want=5, topic=""):
        os.makedirs(folder, exist_ok=True)
        for name in os.listdir(SOURCES):
            shutil.copy2(os.path.join(SOURCES, name), os.path.join(folder, name))
        with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as fh:
            return json.load(fh)

    gather.fetch_for = fake_fetch
    os.environ["AE_SHARED_SECRET"] = "s3cret"
    app = create_app(key_provider=lambda name: {"gemini": "test-key",
                                                "gemini_model": "gemini-3.8-flash"}.get(name),
                     max_calls=200, deadline_s=600)
    try:
        status, body = request(app, "GET", "/assignment-engine/health")
        check("health answers", status.startswith("200"), status)

        payload = {"brief": {"course": b["course"], "topic": b["topic"],
                             "slide_range": b["slide_range"], "language": b["language"],
                             "raw_brief": b["raw_brief"]}}
        status, body = request(app, "POST", "/assignment-engine/jobs", payload)
        check("a structured brief is accepted", status.startswith("202"),
              "%s %s" % (status, body[:200]))
        job_id = (json.loads(body.decode()) or {}).get("job_id")
        check("the job has an id", bool(job_id), body[:200])

        status, body = request(app, "POST", "/assignment-engine/jobs", payload)
        check("a second run is refused while one is going", status.startswith("429"), status)

        job = {}
        deadline = time.time() + 120
        while time.time() < deadline:
            status, body = request(app, "GET", "/assignment-engine/jobs/%s" % job_id)
            job = json.loads(body.decode())
            if job.get("status") in ("done", "failed"):
                break
            time.sleep(0.5)
        check("the job finishes", job.get("status") == "done",
              "%s %s" % (job.get("status"), job.get("reason")))
        check("the status carries the call count", int(job.get("calls") or 0) > 0, str(job.get("calls")))
        check("the status carries the token spend",
              int((job.get("tokens") or {}).get("prompt") or 0) > 0, str(job.get("tokens")))
        check("the status carries the per-stage split",
              bool(job.get("by_stage")) and "review" in (job.get("by_stage") or {}),
              str(job.get("by_stage")))
        check("the review passed", (job.get("review") or {}).get("passed") is True,
              str(job.get("review")))

        status, blob = request(app, "GET", "/assignment-engine/jobs/%s/file" % job_id)
        check("the pptx downloads", status.startswith("200") and blob[:2] == b"PK",
              "%s %d bytes" % (status, len(blob)))
        print("\njob: %s" % json.dumps({k: job.get(k) for k in
                                        ("status", "calls", "tokens", "by_stage", "slides",
                                         "provider", "seconds")}, ensure_ascii=False))
    finally:
        providers.call, gather.fetch_for = saved
        providers.LOG.clear()
        os.environ.pop("AE_SHARED_SECRET", None)
    print()
    print("PASS" if not FAILS else "FAIL (%d): %s" % (len(FAILS), ", ".join(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
