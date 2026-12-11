"""The one model call Sanad makes, and the prompt that shapes it.

Arabic explanation of an English page: the student reads the textbook in
English and needs it explained the way a good Egyptian teaching assistant
would say it out loud. Term in Arabic, Latin form beside it, and every point
carries why it matters clinically.
"""
import json
import os
import urllib.error
import urllib.request

API = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent?key=%s"
MODEL = os.environ.get("SANAD_MODEL", "gemini-3.8-flash")
PROMPT_VERSION = "sanad-page-v1"
PROMPT_VERSION_EN = "sanad-page-en-v1"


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
٤. متخترعش أرقام أو جرعات أو نسب مش في الصفحة.
٥. ممنوع الشرطة الطويلة، وممنوع أي إيموجي.
٦. العناوين أولاً/ثانياً/ثالثاً بالترتيب، وبنفس ترتيب الصفحة.
٧. الكويز من الصفحة نفسها، وسؤال واحد على الأقل تطبيقي (OSCE) لو الصفحة عملية.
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
4. Never invent a number, dose or percentage that is not on the page.
5. No em dash or en dash, no emoji.
6. Headings First / Second / Third in the order of the page.
7. At least one applied (OSCE style) question when the page is clinical.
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


def explain_page(title, page, text, lang="ar"):
    tpl = PROMPT_EN if lang == "en" else PROMPT
    return call(tpl.format(title=title or "", page=page, text=(text or "")[:6000]))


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
POINTER: <السطر أو السطور اللي جوابك جاي منها>
"""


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


def stream_answer(text, question, attachment_text=None):
    """Yield (delta, pointer) as the answer arrives, pointer once it is known."""
    note = " ومن الملف اللي هو رفقه" if attachment_text else ""
    att = ("\n--- الملف اللي الطالب رفقه ---\n" + attachment_text[:6000] + "\n") if attachment_text else ""
    short = " والملف المرفق" if attachment_text else ""
    prompt = ASK_STREAM.format(attached_note=note, text=(text or "")[:4000],
                               attachment=att, attached_short=short,
                               question=question[:800])
    buf, sent, pointer = "", 0, ""
    for chunk in _stream(prompt):
        buf += chunk
        idx = buf.find("POINTER:")
        end = idx if idx >= 0 else max(sent, len(buf) - 9)
        if end > sent:
            delta = buf[sent:end]
            sent = end
            yield delta.replace("\u2014", "، ").replace("\u2013", "، "), pointer
        if idx >= 0:
            rest = buf[idx + 8:].strip()
            pointer = rest.splitlines()[0].strip() if rest else ""
    idx = buf.find("POINTER:")
    tail = buf[sent:idx] if idx >= 0 else buf[sent:]
    if tail:
        yield tail.replace("\u2014", "، ").replace("\u2013", "، "), pointer
    yield "", pointer
