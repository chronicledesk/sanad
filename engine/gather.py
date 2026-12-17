"""Fetch open-access sources for a brief, from two independent sources, and say what happened.

The engine writes from fetched sources, never from memory, so a brief needs a source set before
the material stage can run. Europe PMC is the rich one: search the section keys, then take the
full text of the open-access hits. It also answers 503 in bursts, and one burst used to kill a
run because nothing retried and nothing else was tried (2026-12-17: two runs died at this stage
with four calls in 121 s).

So: every request retries 5xx and timeouts with backoff, PubMed E-utilities is the second
source (esearch for ids, efetch for abstracts), and the module keeps a report of what each
source returned and why every candidate was rejected. A failure at this stage now says how many
hits were found, how many texts were pulled, and what was thrown away.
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
PUBMED = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
UA = {"User-Agent": "assignment-engine/1.0 (coursework pipeline)"}
MIN_WORDS = 800          # a full text shorter than this cannot carry a slide
MIN_ABSTRACT_WORDS = 80  # an abstract shorter than this cannot carry a quote

LAST_REPORT = {}


def _get(url, timeout=25, attempts=4, backoff=1.5):
    """One GET, retried on the failures a burst produces: 5xx, 429, timeouts, resets.

    A 4xx that is not 429 is an answer (this article has no full text), so it is not retried.
    """
    last = None
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as exc:
            last = "HTTP %s" % exc.code
            if exc.code < 500 and exc.code != 429:
                raise
        except Exception as exc:                            # noqa: BLE001
            last = "%s: %s" % (type(exc).__name__, str(exc)[:80])
        if attempt < attempts:
            time.sleep(backoff * (2 ** (attempt - 1)))
    raise IOError("%s after %d attempts" % (last, attempts))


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


# ------------------------------------------------------------------ PubMed fallback
def pubmed_ids(query, n=10):
    url = PUBMED + "/esearch.fcgi?" + urllib.parse.urlencode({
        "db": "pubmed", "retmode": "json", "retmax": str(n), "sort": "relevance",
        "term": query, "tool": "assignment-engine"})
    payload = json.loads(_get(url))
    return list((payload.get("esearchresult") or {}).get("idlist") or [])


def _tag(block, name):
    m = re.search(r"<%s[^>]*>(.*?)</%s>" % (name, name), block, re.S)
    if not m:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(1))).strip()


def pubmed_abstracts(ids):
    """Title, journal, year and abstract for each id, from one efetch call."""
    if not ids:
        return []
    url = PUBMED + "/efetch.fcgi?" + urllib.parse.urlencode({
        "db": "pubmed", "retmode": "xml", "id": ",".join(ids),
        "tool": "assignment-engine"})
    raw = _get(url)
    out = []
    for block in re.findall(r"<PubmedArticle>.*?</PubmedArticle>", raw, re.S):
        pmid = _tag(block, "PMID")
        title = _tag(block, "ArticleTitle")
        journal = _tag(block, "Title")
        year = _tag(block, "Year")
        abstract = " ".join(t for t in re.findall(r"<AbstractText[^>]*>(.*?)</AbstractText>",
                                                  block, re.S))
        abstract = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", abstract)).strip()
        out.append({"pmid": pmid, "title": title, "journal": journal, "year": year,
                    "abstract": abstract,
                    "url": "https://pubmed.ncbi.nlm.nih.gov/%s/" % pmid})
    return out


# ------------------------------------------------------------------------ relevance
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


def _why(exc):
    """A short reason for a failed fetch: an HTTP status if there was one."""
    code = getattr(exc, "code", None)
    if code:
        return "HTTP %s" % code
    return "%s: %s" % (type(exc).__name__, str(exc)[:40])


def _summarise(rejected):
    """'no full text 404 x3, off-topic x4' from a list of (id, reason)."""
    counts = {}
    for _, reason in rejected:
        counts[reason] = counts.get(reason, 0) + 1
    return ", ".join("%s x%d" % (reason, n) for reason, n in
                     sorted(counts.items(), key=lambda kv: -kv[1]))


def describe(report=None):
    """One line saying what each source returned and what was thrown away.

    "sources stage failed: sources" cost two runs (2026-12-17). This is the replacement.
    """
    report = report or LAST_REPORT or {}
    epmc = report.get("europepmc") or {}
    pm = report.get("pubmed") or {}
    kept = report.get("kept") or []
    bits = ["%d usable source%s (need %d)" % (len(kept), "" if len(kept) == 1 else "s",
                                              report.get("want") or 3)]
    bits.append("Europe PMC: %d quer%s, %d hit%s, %d full text%s tried, rejected [%s]%s" % (
        epmc.get("queries", 0), "y" if epmc.get("queries", 0) == 1 else "ies",
        epmc.get("hits", 0), "" if epmc.get("hits", 0) == 1 else "s",
        epmc.get("fulltexts_tried", 0), "" if epmc.get("fulltexts_tried", 0) == 1 else "s",
        _summarise(epmc.get("rejected") or []) or "nothing",
        ("; errors: " + _summarise(epmc.get("errors") or [])) if epmc.get("errors") else ""))
    bits.append("PubMed: %d quer%s, %d hit%s, %d abstract%s kept, rejected [%s]%s" % (
        pm.get("queries", 0), "y" if pm.get("queries", 0) == 1 else "ies",
        pm.get("hits", 0), "" if pm.get("hits", 0) == 1 else "s",
        pm.get("abstracts", 0), "" if pm.get("abstracts", 0) == 1 else "s",
        _summarise(pm.get("rejected") or []) or "nothing",
        ("; errors: " + _summarise(pm.get("errors") or [])) if pm.get("errors") else ""))
    if report.get("note"):
        bits.append(report["note"])
    return "sources: " + "; ".join(bits)


def _queries(plan, topic, keys):
    queries = []
    if topic:
        queries.append("%s rehabilitation" % topic)
    queries.extend(keys[:4])
    return queries


def _write(outdir, manifest, used, entry, text):
    sid = _sid(entry["key"], used)
    with open(os.path.join(outdir, sid + ".md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    row = {"id": sid, "title": (entry.get("title") or sid).strip(), "url": entry["url"],
           "authors": (entry.get("authors") or "")[:120], "file": sid + ".md",
           "kind": entry.get("kind") or "fulltext"}
    manifest.append(row)
    return row


def fetch_for(plan, outdir, want=5, topic=""):
    """Write <outdir>/<id>.md and manifest.json. Returns the manifest.

    Europe PMC full texts first, then PubMed abstracts for whatever is still missing, and
    gather.LAST_REPORT / gather.describe() say what happened either way.
    """
    global LAST_REPORT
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

    report = {"want": want, "europepmc": {"queries": 0, "hits": 0, "fulltexts_tried": 0,
                                         "rejected": [], "errors": []},
              "pubmed": {"queries": 0, "hits": 0, "abstracts": 0, "rejected": [], "errors": []},
              "kept": [], "note": ""}
    topic_words = _topic_words(topic)
    queries = _queries(plan, topic, keys)
    seen, hits_all = set(), []
    for key in queries:
        if len(hits_all) >= want * 3:
            break
        report["europepmc"]["queries"] += 1
        try:
            found = search(key, 8)
        except Exception as exc:                            # noqa: BLE001
            report["europepmc"]["errors"].append((key, str(exc)[:60]))
            continue
        report["europepmc"]["hits"] += len(found)
        for h in found:
            pmcid = h.get("pmcid")
            if not pmcid:
                report["europepmc"]["rejected"].append((h.get("id") or "?", "no pmcid"))
                continue
            if pmcid in seen:
                continue
            if not _relevant(h, topic_words, keys):
                report["europepmc"]["rejected"].append((pmcid, "off-topic"))
                continue
            seen.add(pmcid)
            hits_all.append(h)

    def _pull(h):
        try:
            return h, fulltext(h["pmcid"]), None
        except Exception as exc:                            # noqa: BLE001
            return h, None, _why(exc)

    def _rank(h):
        t = (h.get("title") or "").lower()
        return (0 if any(w in t for w in ("systematic review", "guideline", "meta-analysis",
                                          "randomised", "randomized", "cochrane")) else 1)

    hits_all.sort(key=_rank)
    manifest, used = [], set()
    with ThreadPoolExecutor(max_workers=5) as pool:
        for h, text, error in pool.map(_pull, hits_all[:want * 2]):
            if len(manifest) >= want:
                break
            report["europepmc"]["fulltexts_tried"] += 1
            pmcid = h["pmcid"]
            if error:
                report["europepmc"]["rejected"].append((pmcid, "fetch failed (%s)" % error))
                continue
            if not text:
                report["europepmc"]["rejected"].append((pmcid, "empty full text"))
                continue
            if len(text.split()) < MIN_WORDS:
                report["europepmc"]["rejected"].append(
                    (pmcid, "too short (%d words)" % len(text.split())))
                continue
            row = _write(outdir, manifest, used,
                         {"key": pmcid, "title": h.get("title"),
                          "url": "https://pmc.ncbi.nlm.nih.gov/articles/%s/" % pmcid,
                          "authors": h.get("authorString"), "kind": "fulltext"}, text)
            report["kept"].append({"id": row["id"], "kind": "fulltext"})

    # the second source: abstracts, for whatever is still missing
    if len(manifest) < want:
        ids, tried = [], set()
        for key in queries:
            if len(ids) >= 12:
                break
            report["pubmed"]["queries"] += 1
            try:
                for pmid in pubmed_ids(key, 8):
                    if pmid not in tried:
                        tried.add(pmid)
                        ids.append(pmid)
            except Exception as exc:                        # noqa: BLE001
                report["pubmed"]["errors"].append((key, str(exc)[:60]))
        report["pubmed"]["hits"] = len(ids)
        try:
            records = pubmed_abstracts(ids[:12])
        except Exception as exc:                            # noqa: BLE001
            records = []
            report["pubmed"]["errors"].append(("efetch", str(exc)[:60]))
        for rec in records:
            if len(manifest) >= want:
                break
            words = len((rec.get("abstract") or "").split())
            if not rec.get("abstract"):
                report["pubmed"]["rejected"].append((rec.get("pmid") or "?", "no abstract"))
                continue
            if words < MIN_ABSTRACT_WORDS:
                report["pubmed"]["rejected"].append(
                    (rec.get("pmid") or "?", "abstract too short (%d words)" % words))
                continue
            if not _relevant({"title": rec.get("title")}, topic_words, keys):
                report["pubmed"]["rejected"].append((rec.get("pmid") or "?", "off-topic"))
                continue
            text = "%s\n\n%s, %s.\n\nAbstract\n%s\n" % (
                rec.get("title") or "", rec.get("journal") or "", rec.get("year") or "",
                rec.get("abstract"))
            row = _write(outdir, manifest, used,
                         {"key": "pmid" + str(rec.get("pmid")), "title": rec.get("title"),
                          "url": rec["url"], "authors": "", "kind": "abstract"}, text)
            report["kept"].append({"id": row["id"], "kind": "abstract"})
            report["pubmed"]["abstracts"] += 1

    if manifest and all(m.get("kind") == "abstract" for m in manifest):
        report["note"] = ("Europe PMC gave no full text, so every source is an abstract: "
                          "quotes are shorter and the material stage has less to work with")
    LAST_REPORT = report
    with open(os.path.join(outdir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    return manifest
