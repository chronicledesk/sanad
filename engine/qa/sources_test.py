"""The sources stage survives an unreliable source, and says what happened when it does not.

    python3 qa/sources_test.py

Europe PMC answers 503 in bursts. Two live runs died at this stage with four calls in 121 s
and the reason "sources stage failed: sources" (2026-12-17). These checks pin the answers:
every request retries 5xx and timeouts with backoff, a 404 is an answer and is not retried,
PubMed E-utilities is the second source, and a failure says how many hits came back, how many
texts were pulled and why the rest were rejected. Offline: urlopen is replaced.
"""
import io
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import gather                                   # noqa: E402
import make                                     # noqa: E402

# the retry backoff is real time in production; the test only needs the retries, not the wait
gather.time = type("NoSleep", (), {"sleep": staticmethod(lambda s: None),
                                   "time": staticmethod(lambda: 0.0)})()

FAILS = []


def check(name, ok, detail=""):
    print("%-4s %s%s" % ("ok" if ok else "FAIL", name, (" - " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Router:
    """urlopen stand-in: each rule is (url substring, [outcome, ...]); the last one repeats."""

    def __init__(self, rules):
        self.rules = [(needle, list(outcomes)) for needle, outcomes in rules]
        self.calls = []

    def __call__(self, req, timeout=None):
        url = getattr(req, "full_url", str(req))
        self.calls.append(url)
        for needle, outcomes in self.rules:
            if needle in url:
                outcome = outcomes.pop(0) if len(outcomes) > 1 else outcomes[0]
                if isinstance(outcome, Exception):
                    raise outcome
                if isinstance(outcome, tuple):          # (status, body) -> HTTPError
                    status, body = outcome
                    raise urllib.error.HTTPError(url, status, "err", {}, io.BytesIO(body.encode()))
                return Resp(outcome.encode("utf-8"))
        raise AssertionError("unrouted url: %s" % url)


def with_router(router, fn):
    saved = urllib.request.urlopen
    urllib.request.urlopen = router
    try:
        return fn()
    finally:
        urllib.request.urlopen = saved


EPMC_SEARCH_OK = json.dumps({"resultList": {"result": [
    {"id": "1", "pmcid": "PMC1", "title": "Rehabilitation after rotator cuff repair: a review"},
    {"id": "2", "pmcid": "PMC2", "title": "Exercise protocol after rotator cuff repair"},
    {"id": "3", "pmcid": "PMC3", "title": "Vitamin D and bone density"},
    {"id": "4", "title": "No pmcid here"}]}})

FULLTEXT = "<article><body>" + "".join(
    "<p>Rehabilitation after rotator cuff repair follows protected phases with exercise "
    "progression and weekly review by the physiotherapist. </p>" for _ in range(60)) + "</body></article>"

ABSTRACT = ("Rotator cuff repair rehabilitation follows phases: protection, active assisted "
            "movement, strengthening and return to function. Sling use and range of motion rules "
            "differ by phase, and progression depends on pain, tendon healing and the size of the "
            "tear. Supervised exercise is more effective than advice alone, and return to work and "
            "sport follows criteria rather than fixed dates in most published protocols. Phase one "
            "protects the repair for the first weeks with passive movement only, phase two adds "
            "active assisted movement within a protected range, phase three introduces progressive "
            "strengthening of the cuff and scapular muscles, and phase four is a return to work, "
            "driving and sport programme judged against criteria rather than a calendar.")

PUBMED_SEARCH = json.dumps({"esearchresult": {"idlist": ["111", "222", "333"]}})
PUBMED_XML = "<PubmedArticleSet>" + "".join(
    "<PubmedArticle><MedlineCitation><PMID>%d</PMID><Article><ArticleTitle>Rehabilitation "
    "protocol after rotator cuff repair %d</ArticleTitle><Journal><Title>J Shoulder Elbow "
    "Surg</Title><JournalIssue><PubDate><Year>2021</Year></PubDate></JournalIssue></Journal>"
    "<Abstract><AbstractText>%s</AbstractText></Abstract></Article></MedlineCitation>"
    "</PubmedArticle>" % (n, n, ABSTRACT) for n in (111, 222, 333)) + "</PubmedArticleSet>"

PLAN = {"sections": [{"id": "s1", "keywords_en": ["rotator cuff repair rehabilitation"]}]}

# 1. a 503 burst is retried, and the search still lands
router = Router([("europepmc", [(503, "busy"), (503, "busy"), EPMC_SEARCH_OK])])
hits = with_router(router, lambda: gather.search("rotator cuff repair", 8))
check("a 503 burst is retried and the search lands", len(hits) == 4 and len(router.calls) == 3,
      "hits=%d calls=%d" % (len(hits), len(router.calls)))

# 2. a 404 is an answer, not a burst: it is not retried
router = Router([("fullTextXML", [(404, "no full text")])])
try:
    with_router(router, lambda: gather.fulltext("PMC9"))
    failed = None
except Exception as exc:                              # noqa: BLE001
    failed = exc
check("a 404 full text is not retried", isinstance(failed, urllib.error.HTTPError)
      and len(router.calls) == 1, "calls=%d err=%r" % (len(router.calls), failed))

# 3. Europe PMC down: PubMed carries the run, and the report says so
import tempfile
outdir = tempfile.mkdtemp(prefix="sources-test-")
router = Router([("fullTextXML", [(404, "gone")]),
                 ("europepmc", [EPMC_SEARCH_OK, (503, "busy")]),
                 ("esearch", [PUBMED_SEARCH]),
                 ("efetch", [PUBMED_XML])])
manifest = with_router(router, lambda: gather.fetch_for(PLAN, outdir, want=3, topic="rotator cuff repair"))
check("PubMed carries the run when Europe PMC full texts fail", len(manifest) == 3
      and all(m["kind"] == "abstract" for m in manifest), json.dumps(manifest)[:200])
line = gather.describe()
check("the report names both sources and the failure", "Europe PMC" in line and "PubMed" in line
      and "HTTP 503" in line, line)
check("the report says why each candidate was dropped",
      all(bits in line for bits in ("off-topic x1", "no pmcid x1",
                                    "fetch failed (HTTP 404) x2")), line)
check("an abstract-only source set is called out",
      "every source is an abstract" in gather.LAST_REPORT.get("note", ""),
      gather.LAST_REPORT.get("note", ""))
print("   " + line)

# 4. both sources down: the failure says what happened instead of the word "sources"
outdir2 = tempfile.mkdtemp(prefix="sources-test-")
router = Router([("europepmc", [(503, "busy")]), ("esearch", [(503, "busy")])])
manifest = with_router(router, lambda: gather.fetch_for(PLAN, outdir2, want=3, topic="rotator cuff repair"))
check("both sources down gives an empty manifest", manifest == [], str(manifest))
line = gather.describe()
check("the empty result still explains itself", "0 usable sources" in line
      and "HTTP 503" in line and "errors" in line, line)
print("   " + line)

# 5. the stage turns that into the reason the host sees
state = {"id": "sources-test", "provider": "free",
         "plan": {"sections": [{"id": "s1", "keywords_en": ["rotator cuff repair"]}]},
         "stages": [], "llm_calls": [], "timings": [], "holes": []}
brief = {"id": "sources-test", "topic": "rotator cuff repair", "language": "en",
         "slide_range": [10, 12]}
saved_fetch = gather.fetch_for
saved_report = dict(gather.LAST_REPORT)
gather.fetch_for = lambda *a, **k: []
try:
    try:
        make.run_step(("sources",), state, {}, brief)
        raised = None
    except RuntimeError as exc:
        raised = str(exc)
finally:
    gather.fetch_for = saved_fetch
    gather.LAST_REPORT = saved_report
check("the sources stage fails with the report, not with 'sources'",
      raised is not None and "sources:" in raised and "Europe PMC" in raised, str(raised)[:200])

# 6. the plan retry says what to change
issues = [{"code": "plan.section_count", "where": "plan", "detail": "sections=7 outside 8..12"}]
text = make.engine._plan_fix({"language": "en", "slide_range": [10, 12]}, issues, 7)
check("the plan retry spells out the count it wants",
      "You returned 7 sections. Return exactly 8 sections (the deck allows 8 to 12)." in text, text)
text_ar = make.engine._plan_fix({"language": "ar", "slide_range": [10, 12]}, issues, 7)
check("and does the same in Arabic", "أرجع 8 قسمًا بالضبط" in text_ar, text_ar)
# the plan prompt itself must not contradict the gate: it used to say "6 to 9 sections"
prompt = make.engine._plan_prompt_en({"course": "c", "topic": "t", "raw_brief": "b",
                                     "slide_range": [10, 12]})
check("the plan prompt asks for the gate's own count",
      "exactly 8" in prompt and "6 to 9" not in prompt, prompt[:400])

print()
print("PASS" if not FAILS else "FAIL (%d): %s" % (len(FAILS), ", ".join(FAILS)))
sys.exit(0 if not FAILS else 1)
