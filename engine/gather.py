"""Fetch open-access sources for a brief from Europe PMC.

The engine writes from fetched sources, never from memory, so a brief needs a
source set before the material stage can run. Europe PMC is free and needs no
key: search for the section keys the plan produced, then take the full text of
the open-access hits.
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest"
UA = {"User-Agent": "assignment-engine/1.0 (coursework pipeline)"}


def _get(url, timeout=25, attempts=3):
    """Fetch with a short retry: Europe PMC answers 503 in bursts under load.

    One 503 used to fail the whole sources stage, which reads to a student as the
    engine being broken rather than the index being busy. 5xx and timeouts are
    retried; a 4xx is a real answer and is raised immediately.
    """
    last = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code < 500:
                raise
        except Exception as exc:                     # noqa: BLE001 - timeout, reset, DNS
            last = exc
        if i < attempts - 1:
            time.sleep(2 + 3 * i)
    raise last


def search(query, n=6):
    url = BASE + "/search?" + urllib.parse.urlencode({
        "query": query + " AND OPEN_ACCESS:Y AND HAS_FT:Y",
        "format": "json", "pageSize": str(n), "resultType": "core",
        "sort": "CITED desc"})
    return json.loads(_get(url)).get("resultList", {}).get("result", [])


def xml_to_text(raw):
    """Readable text from JATS XML: drop the reference list, keep the prose."""
    raw = re.sub(r"<ref-list.*?</ref-list>", " ", raw, flags=re.S)
    raw = re.sub(r"</(p|title|sec|abstract|caption)>", "\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = raw.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    raw = re.sub(r"&[a-z]+;", " ", raw)
    raw = re.sub(r"[ \t]+", " ", raw)
    lines = [l.strip() for l in raw.splitlines()]
    return "\n".join(l for l in lines if len(l.split()) >= 6)


def fulltext(pmcid):
    return xml_to_text(_get("%s/%s/fullTextXML" % (BASE, pmcid)))


def _sid(pmcid, used):
    sid = re.sub(r"[^a-z0-9]+", "", pmcid.lower())[:12] or "src"
    base, i = sid, 2
    while sid in used:
        sid = "%s%d" % (base, i)
        i += 1
    used.add(sid)
    return sid


STOP = {"the", "and", "for", "with", "after", "before", "from", "into", "that", "this"}


def _topic_words(topic):
    return {w for w in re.findall(r"[a-z]{4,}", (topic or "").lower()) if w not in STOP}


REHAB = re.compile(r"rehabilitat|mobilis|mobiliz|physiotherap|physical therap|protocol|"
                   r"exercise|walking|gait|training", re.I)


def _relevant(hit, topic_words, keys):
    """A hit is worth keeping when its title answers the brief, not just one search key.

    The first stroke brief was built from whatever the section keys returned, and the set
    came back as cognitive impairment, vagus nerve stimulation and vitamin D: the deck was
    then refused by its own reviewer, correctly (2026-12-13 03:14)."""
    title = (hit.get("title") or "").lower()
    words = set(re.findall(r"[a-z]{4,}", title))
    if topic_words and not (words & topic_words):
        return False
    # the deck is a rehabilitation assignment: a paper whose title never names
    # rehabilitation, exercise, walking or a protocol cannot carry a slide about it
    return bool(REHAB.search(title)) or bool(words & {w for k in keys for w in re.findall(r"[a-z]{4,}", k.lower())})


def fetch_for(plan, outdir, want=5, topic=""):
    """Write <outdir>/<id>.md and manifest.json. Returns the manifest."""
    keys = []
    for sec in plan["sections"]:
        for k in sec.get("keywords_en") or []:
            if k not in keys:
                keys.append(k)
    os.makedirs(outdir, exist_ok=True)
    existing = os.path.join(outdir, "manifest.json")
    if os.path.exists(existing):
        try:
            with open(existing, encoding="utf-8") as fh:
                have = json.load(fh)
            if len(have) >= 3 and all(os.path.exists(os.path.join(outdir, m["file"])) for m in have):
                return have                      # already fetched for this brief
        except Exception:                        # noqa: BLE001
            pass
    # collect candidate hits first, then download their full texts side by side: one at a
    # time, five articles took minutes and the command window ran out (2026-12-12 14:32)
    topic_words = _topic_words(topic)
    seen, hits_all = set(), []
    queries = []
    if topic:
        queries.append("%s rehabilitation" % topic)
    queries.extend(keys[:4])
    for key in queries:
        if len(hits_all) >= want * 3:
            break
        try:
            for h in search(key, 8):
                pmcid = h.get("pmcid")
                if pmcid and pmcid not in seen and _relevant(h, topic_words, keys):
                    seen.add(pmcid)
                    hits_all.append(h)
        except Exception:                                   # noqa: BLE001
            continue

    def _pull(h):
        try:
            return h, fulltext(h["pmcid"])
        except Exception:                                   # noqa: BLE001
            return h, None

    def _rank(h):
        t = (h.get("title") or "").lower()
        return (0 if any(w in t for w in ("systematic review", "guideline", "meta-analysis",
                                          "randomised", "randomized", "cochrane")) else 1)

    hits_all.sort(key=_rank)
    manifest = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        for h, text in pool.map(_pull, hits_all[:want * 2]):
            if len(manifest) >= want or not text or len(text.split()) < 800:
                continue
            pmcid = h["pmcid"]
            used = {m["id"] for m in manifest}
            sid = _sid(pmcid, used)
            with open(os.path.join(outdir, sid + ".md"), "w", encoding="utf-8") as fh:
                fh.write(text)
            manifest.append({
                "id": sid,
                "title": (h.get("title") or sid).strip(),
                "url": "https://pmc.ncbi.nlm.nih.gov/articles/%s/" % pmcid,
                "authors": (h.get("authorString") or "")[:120],
                "file": sid + ".md",
            })
    with open(os.path.join(outdir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    return manifest
