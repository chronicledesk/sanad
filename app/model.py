"""The one model call Sanad makes, and the prompt that shapes it.

Arabic explanation of an English page: the student reads the textbook in
English and needs it explained the way a good Egyptian teaching assistant
would say it out loud. Term in Arabic, Latin form beside it, and every point
carries why it matters clinically.
"""
import base64
import json
import os
import urllib.error
import urllib.request

API = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent?key=%s"
MODEL = os.environ.get("SANAD_MODEL", "gemini-3.8-flash")
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = os.environ.get("SANAD_GROQ_MODEL", "openai/gpt-oss-120b")
PROMPT_VERSION = "sanad-page-v3"
PROMPT_VERSION_EN = "sanad-page-en-v3"


def lang_of(prompt_ver):
    return "en" if (prompt_ver or "").endswith("-en-v1") else "ar"

PROMPT = """أنت مدرّس علاج طبيعي مصري، بتشرح لطالب سنة أولى/تانية صفحة من كتاب إنجليزي.
الطالب بيقرا الإنجليزي، وعايز يفهمها بالمصري من غير ما يفقد المصطلح.

عنوان الكتاب: {title}
رقم الصفحة: {page}

--- نص الصفحة كما هو ---
{text}

اكتب الشرح كـ JSON بالشكل ده:
{{"title": "عنوان الصفحة بالعربي",
  "overview": "الفكرة العامة في ٢ لـ ٤ جمل",
  "sections": [{{"heading": "أولاً: ...", "body": "..."}}],
  "key_points": ["..."],
  "terms": [{{"ar": "...", "en": "..."}}],
  "quiz": [{{"kind": "نظري", "q": "...", "answer": "..."}}],
  "closing": "جملة ختام دافئة قصيرة"}}

قواعد:
١. عربي مصري بسيط، وكل مصطلح علمي عربي وبعده اللاتيني بين قوسين.
٢. متقولش إيه اللي الصفحة بتعمله (مفيش "الصفحة بتعرض" ولا "الجدول بيسجل"). قول المعلومة نفسها.
٣. كل نقطة وراها ليه مهمة: إيه اللي يحصل لو الطالب غلطها في العيادة.
٤. متخترعش أرقام أو جرعات أو نسب مش في الصفحة. ولو الصفحة فيها جدول أو شكل أو رسم مش واضح في النص اللي عندك، قول صريح إن الجزء ده مش مقروء عندك وسيبه، ومتوصفش اللي الجدول ده عادةً بيقوله.
٥. ممنوع الشرطة الطويلة، وممنوع أي إيموجي.
٦. العناوين أولاً/ثانياً/ثالثاً بالترتيب، وبنفس ترتيب الصفحة.
٧. الكويز من الصفحة نفسها، وسؤال واحد على الأقل تطبيقي (OSCE) لو الصفحة عملية.
٨. الطول: الشرح كله حوالي ٤٥٠ كلمة. overview جملتين، و٣ أقسام بالكتير، كل قسم من ١٢٠ لـ ١٥٠ كلمة، واقف لما تخلصهم. الطالب بيقرا على موبايل، والشرح الطويل مش بيتقرا.
"""


PROMPT_EN = """You are a physical therapy lecturer writing for a student whose
textbook is in English and who wants the page in English, plainly, without
losing the clinical point.

Book: {title}
Page: {page}

--- the page text, as it is ---
{text}

Return JSON in exactly this shape:
{{"title": "the page title in plain English",
  "overview": "the main idea in 2 to 4 sentences",
  "sections": [{{"heading": "First: ...", "body": "..."}}],
  "key_points": ["..."],
  "terms": [{{"ar": "the English term", "en": "the Arabic term"}}],
  "quiz": [{{"kind": "theory", "q": "...", "answer": "..."}}],
  "closing": "one short warm closing sentence"}}

Rules:
1. Plain English a first or second year student reads without a dictionary.
2. Do not describe what the page does ("this page shows", "the table lists"). State the fact itself.
3. Every point carries why it matters clinically: what goes wrong with the patient if the student gets it wrong.
4. Never invent a number, dose or percentage that is not on the page. If the page has a table, figure or diagram that the text you were given does not carry, say plainly that part is unreadable to you and leave it, do not describe what such a table usually contains.
5. No em dash or en dash, no emoji.
6. Headings First / Second / Third in the order of the page.
7. At least one applied (OSCE style) question when the page is clinical.
8. Length: the whole explanation is about 450 words. A two sentence overview, at most three sections of 120 to 150 words each, and then stop. The student reads this on a phone and a long explanation does not get read.
"""


class ModelError(Exception):
    pass


def call(prompt, thinking=None, timeout=180):
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise ModelError("no GEMINI_API_KEY")
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.35,
            "maxOutputTokens": 8000,
            "responseMimeType": "application/json",
        },
    }
    if thinking is not None:
        body["generationConfig"]["thinkingConfig"] = {"thinkingBudget": thinking}
    req = urllib.request.Request(
        API % (MODEL, key), data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise ModelError("HTTP %s: %s" % (e.code, e.read().decode()[:200])) from None
    except Exception as e:
        raise ModelError(str(e)[:200]) from None
    txt = ""
    for cand in data.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            txt += part.get("text") or ""
    if not txt.strip():
        raise ModelError("empty response")
    try:
        out = json.loads(txt)
    except Exception:
        raise ModelError("not json: " + txt[:160]) from None
    for d in ("\u2014", "\u2013"):
        out = json.loads(json.dumps(out, ensure_ascii=False).replace(d, "، "))
    return out, {"provider": "gemini", "model": MODEL}


OCR_PROMPT = (
    "Transcribe every word on this textbook page exactly as printed, in reading "
    "order, keeping headings, lists and the English terms. Output plain text only: "
    "no commentary, no translation, no summary. If the page has no readable text "
    "at all, output exactly: NONE"
)


def transcribe_page_image(jpeg):
    """Read the words off a photographed or scanned page.

    A phone photo of a printed page has no text layer, so the PDF reader returns
    nothing for it. The same model that explains a page can read one, so a page
    with no text layer gets transcribed once and stored like any other page text.
    Returns "" when the image has nothing readable.
    """
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise ModelError("no GEMINI_API_KEY")
    body = {
        "contents": [{"role": "user", "parts": [
            {"inline_data": {"mime_type": "image/jpeg",
                             "data": base64.b64encode(jpeg).decode()}},
            {"text": OCR_PROMPT}]}],
        "generationConfig": {"temperature": 0, "maxOutputTokens": 4000},
    }
    req = urllib.request.Request(API % (MODEL, key), data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise ModelError("HTTP %s: %s" % (e.code, e.read().decode()[:200])) from None
    except Exception as e:
        raise ModelError(str(e)[:200]) from None
    txt = ""
    for cand in data.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            txt += part.get("text") or ""
    txt = txt.strip()
    if not txt or txt.upper().startswith("NONE"):
        return ""
    return txt


GRADE_PROMPT = """أنت مصحح في كلية علاج طبيعي. عندك سؤال من صفحة في الكتاب، والإجابة النموذجية اللي جاية من الصفحة نفسها، وإجابة الطالب.

السؤال: {q}
الإجابة النموذجية: {model}
إجابة الطالب: {student}

قرر لو إجابة الطالب تعتبر صح (المعنى الأساسي موجود ولو بصياغة مختلفة)، ولا غلط (ناقصة في نقطة جوهرية أو فيها معلومة مخالفة).
رد بـ JSON بالشكل ده بس:
{{"correct": true أو false, "why": "جملة واحدة بالمصري تقول إيه اللي ناقص أو الغلط، أو إيه اللي ظبطه"}}"""


def grade_answer(question, model_answer, student_answer):
    """Mark one quiz answer against the page's own model answer.

    Groq first because it is the fast free call and a student is waiting on it;
    Gemini if Groq is down. The verdict is the model's judgement, so the model
    answer travels with it in the response and the student can disagree with it.
    """
    prompt = GRADE_PROMPT.format(q=question[:800], model=(model_answer or "")[:1200],
                                 student=(student_answer or "")[:1200])
    body = {"model": GROQ_MODEL, "temperature": 0,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"}}
    key = _groq_key()
    if key:
        try:
            req = urllib.request.Request(
                GROQ_URL, data=json.dumps(body).encode(),
                headers={"Authorization": "Bearer " + key,
                         "Content-Type": "application/json",
                         "User-Agent": "sanad/1.0"}, method="POST")
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.loads(r.read().decode())
            txt = data["choices"][0]["message"]["content"]
            out = json.loads(txt)
            return {"correct": bool(out.get("correct")), "why": str(out.get("why") or "")[:400],
                    "provider": "groq"}
        except Exception:
            pass
    out, meta = call(prompt.replace("رد بـ JSON", "رد بـ JSON"), thinking=0)
    return {"correct": bool(out.get("correct")), "why": str(out.get("why") or "")[:400],
            "provider": meta["provider"]}


def _groq_json(prompt, timeout=120):
    """The same JSON answer from Groq, for when Gemini is having a bad morning.

    Gemini's free tier answers 503 "high demand" in bursts, and a student staring
    at a page that never explains itself does not care whose quota ran out. Groq
    is the other free key this platform already holds.
    """
    key = _groq_key()
    if not key:
        raise ModelError("no groq key")
    body = {"model": GROQ_MODEL, "temperature": 0.3,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": prompt}]}
    req = urllib.request.Request(
        GROQ_URL, data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                 "User-Agent": "sanad/1.0"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise ModelError("groq HTTP %s: %s" % (e.code, e.read().decode()[:160])) from None
    except Exception as e:
        raise ModelError("groq " + str(e)[:160]) from None
    txt = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    try:
        out = json.loads(txt)
    except Exception:
        raise ModelError("groq not json: " + txt[:160]) from None
    for d in ("\u2014", "\u2013"):
        out = json.loads(json.dumps(out, ensure_ascii=False).replace(d, "\u060c "))
    return out, {"provider": "groq", "model": GROQ_MODEL}


def explain_page(title, page, text, lang="ar"):
    tpl = PROMPT_EN if lang == "en" else PROMPT
    prompt = tpl.format(title=title or "", page=page, text=(text or "")[:6000])
    try:
        return call(prompt)
    except ModelError as e:
        if "503" not in str(e) and "UNAVAILABLE" not in str(e):
            raise
        # The fallback model follows the house rules less reliably than the
        # primary one, so the two it slips on most are repeated at the end.
        return _groq_json(prompt + "\n\nتذكير أخير: متقولش \"الصفحة بتوضح\" ولا \"الصفحة بتعرض\" ولا أي وصف للصفحة نفسها. "
                                  "اكتب المعلومة على طول. والعناوين تكون مواضيع من المحتوى، مش أسماء أجزاء في الصفحة زي \"اختبار المعرفة\".")


ASK = """أنت مدرّس علاج طبيعي مصري بترد على سؤال طالب عن صفحة في كتابه.
ردك من الصفحة اللي قدامه{attached_note}.

--- نص الصفحة ---
{text}
{attachment}
سؤال الطالب: {question}

قواعد:
١. عربي مصري، وكل مصطلح عربي وبعده اللاتيني.
٢. من الصفحة{attached_short} بس. لو مش موجود فيها قول بصراحة إنها مش في الصفحة دي.
٣. متخترعش رقم أو جرعة.
٤. ٢ لـ ٥ جمل.
٥. رجّع JSON: {{"answer": "...", "from_page": true, "pointer": "السطر اللي ردك جاي منه"}}
"""


def answer_question(text, question, attachment_text=None):
    note = " ومن الملف اللي هو رفقه" if attachment_text else ""
    att = ("\n--- الملف اللي الطالب رفقه ---\n" + attachment_text[:6000] + "\n") if attachment_text else ""
    short = " والملف المرفق" if attachment_text else ""
    prompt = ASK.format(attached_note=note, text=(text or "")[:4000],
                        attachment=att, attached_short=short, question=question[:800])
    out, meta = call(prompt, thinking=0, timeout=120)
    return {"answer": str(out.get("answer") or "").strip(),
            "pointer": str(out.get("pointer") or "").strip()}, meta


STREAM_URL = ("https://generativelanguage.googleapis.com/v1beta/models/"
              "%s:streamGenerateContent?alt=sse&key=%s")

ASK_STREAM = """أنت مدرّس علاج طبيعي مصري بترد على سؤال طالب عن صفحة في كتابه.
ردك من الصفحة اللي قدامه{attached_note}.

--- نص الصفحة ---
{text}
{attachment}
سؤال الطالب: {question}

قواعد:
١. عربي مصري، وكل مصطلح عربي وبعده اللاتيني.
٢. من الصفحة{attached_short} بس. لو مش موجود فيها قول بصراحة إنها مش في الصفحة دي.
٣. متخترعش رقم أو جرعة.
٤. الجواب ٢ لـ ٥ جمل.
٥. ممنوع الشرطة الطويلة، وممنوع أي إيموجي.

اكتب ردك بالشكل ده بالحرف، من غير أي كلام قبله:
<الجواب نفسه>
POINTER: <سطر واحد بالحرف من الصفحة زي ما هو، من غير أرقام ولا ترقيم، أقصى ١٥٠ حرف>

لو جوابك إن المعلومة مش في الصفحة، اكتب POINTER: none
"""

REFUSALS = ("مش موجودة", "مش موجود", "غير موجودة", "مفيش في الصفحة", "لا توجد", "not in the page")


def clean_pointer(answer, pointer):
    """One honest line, or nothing at all when the answer is a refusal."""
    ptr = " ".join((pointer or "").split())
    if ptr.lower().strip(" .:") in ("none", "لا شيء", ""):
        return ""
    if any(r in (answer or "") for r in REFUSALS):
        return ""
    return ptr[:160]


def _groq_key():
    key = (os.environ.get("GROQ_API_KEY") or "").strip()
    if key:
        return key
    try:
        import db
        row = db.q("SELECT value FROM settings WHERE key='groq_api_key'", one=True)
        return (row["value"] or "").strip() if row else ""
    except Exception:
        return ""


def _groq(prompt, stream, timeout=120, max_tokens=900):
    key = _groq_key()
    if not key:
        raise ModelError("no GROQ_API_KEY")
    body = {"model": GROQ_MODEL, "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.35, "max_tokens": max_tokens, "stream": bool(stream)}
    req = urllib.request.Request(GROQ_URL, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "sanad/1.0",
                                          "Authorization": "Bearer " + key},
                                 method="POST")
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise ModelError("groq HTTP %s: %s" % (e.code, e.read().decode()[:160])) from None
    except Exception as e:
        raise ModelError("groq " + str(e)[:160]) from None
    return r


def _groq_stream(prompt, max_tokens=900):
    with _groq(prompt, True, max_tokens=max_tokens) as r:
        for raw in r:
            line = raw.decode("utf-8", "ignore").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                d = json.loads(payload)
            except Exception:
                continue
            for ch in d.get("choices") or []:
                t = (ch.get("delta") or {}).get("content") or ""
                if t:
                    yield t


def _stream(prompt, timeout=180):
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise ModelError("no GEMINI_API_KEY")
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.35, "maxOutputTokens": 2000,
                             "thinkingConfig": {"thinkingBudget": 0}},
    }
    req = urllib.request.Request(STREAM_URL % (MODEL, key),
                                data=json.dumps(body).encode(),
                                headers={"Content-Type": "application/json"},
                                method="POST")
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise ModelError("HTTP %s: %s" % (e.code, e.read().decode()[:200])) from None
    except Exception as e:
        raise ModelError(str(e)[:200]) from None
    with r:
        for raw in r:
            line = raw.decode("utf-8", "ignore").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                d = json.loads(payload)
            except Exception:
                continue
            for cand in d.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    t = part.get("text") or ""
                    if t:
                        yield t


GIST_PROMPT = """دي صفحة من كتاب علاج طبيعي بالإنجليزي، والطالب بيفتحها أول مرة.

--- نص الصفحة ---
{text}

اكتب بالعربي المصري جملتين بس، كأنك دكتور قاعد جنبه وبيشرح له الصفحة بصوته:
- الجملة الأولى: الحقيقة العلمية اللي في الصفحة نفسها، وابدأ بيها على طول. ممنوع تبدأ بـ«الصفحة دي بتشرح» أو «الصفحة بتتكلم عن» أو «الصفحة بتوضح» أو أي كلام عن الصفحة بدل المعلومة.
- الجملة التانية: ليه ده مهم في العيادة، يعني إيه اللي يحصل للمريض لو الطالب غلط أو نسي.
- كل مصطلح علمي عربي وبعده اللاتيني بين قوسين، زي: التهاب (inflammation)، تحميل متحكم فيه (controlled loading).
- من غير مقدمة ولا عناوين ولا إيموجي ولا شرطة طويلة. جملتين بس واقف.
"""


def gist(text):
    """Two sentences about the page, from the fast model, in about a second.

    The full explanation takes the bigger model the better part of a minute
    before its first word. This is what the student reads in the meantime, so the
    screen is never a placeholder. It is labelled as a first look in the UI and
    is replaced by the real explanation when that arrives; nothing is stored from
    it.
    """
    try:
        r = _groq(GIST_PROMPT.format(text=(text or "")[:3000]), False, timeout=20)
        data = json.loads(r.read().decode())
        return ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "").strip()
    except Exception:
        return ""


def stream_explain(title, page, text, lang="ar"):
    """Yield the explanation as it is written, then the parsed object.

    The first view of a page used to be a placeholder for the better part of a
    minute. The model writes the overview before the sections, so the student can
    read the overview while the rest is still being generated. What is stored is
    only the parsed object at the end, so a half written explanation can never be
    served as if it were complete.
    """
    tpl = PROMPT_EN if lang == "en" else PROMPT
    prompt = tpl.format(title=title or "", page=page, text=(text or "")[:6000])
    # Groq first, the same order the question path has always used, because its first
    # token lands in well under a second where a whole page explanation on Gemini began
    # 95 seconds after the request (measured 2026-12-19). Gemini stays as the fallback.
    order = ["groq", "gemini"]
    last = None
    for who in order:
        buf = ""
        try:
            chunks = _stream_long(prompt) if who == "gemini" else _groq_stream(prompt, max_tokens=2400)
            for chunk in chunks:
                buf += chunk
                yield chunk
            clean = buf.strip()
            if clean.startswith("```"):
                clean = clean.split("```")[1] if "```" in clean[3:] else clean[3:]
                if clean.lstrip().startswith("json"):
                    clean = clean.lstrip()[4:]
            out = json.loads(clean.strip())
            for d in ("\u2014", "\u2013"):
                out = json.loads(json.dumps(out, ensure_ascii=False).replace(d, "\u060c "))
            yield {"__provider__": who}
            yield out
            return
        except Exception as e:
            last = e
            if buf.strip():
                raise ModelError(str(e)[:200])
            continue
    raise ModelError(str(last)[:200])


def _stream_long(prompt, timeout=180):
    """Gemini streaming with room for a whole explanation, not a short answer."""
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise ModelError("no GEMINI_API_KEY")
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        # No responseMimeType here on purpose: with it, Gemini holds the whole
        # object back until it is complete, which is exactly the wait we are
        # removing. Asked for JSON in plain text it streams token by token, and
        # the fences it may add are stripped before parsing.
        "generationConfig": {"temperature": 0.35, "maxOutputTokens": 8000,
                             "thinkingConfig": {"thinkingBudget": 0}},
    }
    req = urllib.request.Request(STREAM_URL % (MODEL, key),
                                data=json.dumps(body).encode(),
                                headers={"Content-Type": "application/json"},
                                method="POST")
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise ModelError("HTTP %s: %s" % (e.code, e.read().decode()[:200])) from None
    except Exception as e:
        raise ModelError(str(e)[:200]) from None
    with r:
        for raw in r:
            line = raw.decode("utf-8", "ignore").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                d = json.loads(payload)
            except Exception:
                continue
            for cand in d.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    t = part.get("text") or ""
                    if t:
                        yield t


def stream_answer(text, question, attachment_text=None, provider="auto"):
    """Yield (delta, pointer, provider) as the answer arrives.

    Groq first because its first token lands in well under a second, Gemini as
    the fallback when Groq is out of quota or down. The student should not be
    able to tell which one answered, only that it answered fast.
    """
    note = " ومن الملف اللي هو رفقه" if attachment_text else ""
    att = ("\n--- الملف اللي الطالب رفقه ---\n" + attachment_text[:6000] + "\n") if attachment_text else ""
    short = " والملف المرفق" if attachment_text else ""
    prompt = ASK_STREAM.format(attached_note=note, text=(text or "")[:4000],
                               attachment=att, attached_short=short,
                               question=question[:800])
    order = ["groq", "gemini"] if provider == "auto" else [provider]
    last = None
    for who in order:
        buf, sent, pointer = "", 0, ""
        try:
            chunks = _groq_stream(prompt) if who == "groq" else _stream(prompt)
            for chunk in chunks:
                buf += chunk
                idx = buf.find("POINTER:")
                end = idx if idx >= 0 else max(sent, len(buf) - 9)
                if end > sent:
                    delta = buf[sent:end]
                    sent = end
                    yield _clean(delta), pointer, who
                if idx >= 0:
                    rest = buf[idx + 8:].strip()
                    pointer = rest.splitlines()[0].strip() if rest else ""
            idx = buf.find("POINTER:")
            tail = buf[sent:idx] if idx >= 0 else buf[sent:]
            if tail:
                yield _clean(tail), pointer, who
            if not buf.strip():
                raise ModelError(who + " returned nothing")
            yield "", clean_pointer(buf, pointer), who
            return
        except Exception as e:
            last = e
            if buf.strip():
                yield "", clean_pointer(buf, pointer), who
                return
            continue
    raise ModelError(str(last)[:200])


def _clean(t):
    """Streamed answer text: no dashes, no stray angle brackets the model adds
    around its own answer. Both are invisible noise to a student, and both would
    otherwise get frozen into the answer cache."""
    return (t.replace("\u2014", "\u060c ").replace("\u2013", "\u060c ")
             .replace("<", "").replace(">", ""))


def normalise_question(q):
    """Exact-match key for the answer cache: letters and digits only, no case.

    Two questions that differ in any letter are different questions, on purpose.
    Anything looser starts handing one student's question to another.
    """
    import re
    s = (q or "").strip().lower()
    for a, b in (("\u0640", ""), ("\u0623", "\u0627"), ("\u0625", "\u0627"),
                 ("\u0622", "\u0627"), ("\u0649", "\u064a"), ("\u0629", "\u0647")):
        s = s.replace(a, b)
    for ch in "\u061f\u060c\u061b\u066b\u066c\u06d4\u066a\u00ab\u00bb\u060d\u0611\u0612\u0613":
        s = s.replace(ch, " ")
    s = re.sub(r"[^\w\u0600-\u06ff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()[:400]
