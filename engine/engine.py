"""Assignment engine: brief in, reviewed deck content out.

Stages
  1 plan      brief -> section plan + rubric + English retrieval keys   [gate: schema, weights, spine]
  2 material  grounded claims with a verbatim quote from a fetched page [gate: quote exists in source]
  3 write     bullet bodies only, server owns every heading            [gate: length, script, numbers, no heading]
  4 proofread language pass over the written bodies                    [gate: must not regress stage 3]
  5 review    critic scores against the rubric, can reject and resend  [gate: rubric floor + no blockers]

Assembly runs only on content that passed stage 5.
"""
import concurrent.futures as cf
import difflib
import json
import os
import re
import time

import checks
import providers

SYSTEM = (
    "أنت محرّر محتوى تعليمي في محرّك أسايمنتات لطلبة كليات العلاج الطبيعي في مصر. "
    "تكتب عربي فصيح بسيط ومباشر. لا تخترع أرقامًا أو دراسات. "
    "عندما يُطلب منك JSON فأرجع JSON صالحًا فقط بدون أي نص خارجه وبدون علامات كود."
)


def section_target(brief):
    """How many sections to ask for: the bottom of the range the gate accepts.

    The gate accepts [slide_range[0] - 2, slide_range[1]], and every section costs calls and
    tokens through material, design and review, so the cheap end of that range is the target.
    The plan prompt used to hardcode "6 to 9 sections" while the gate wanted 8 to 12, which is
    why two live attempts came back with seven (2026-12-17).
    """
    lo, hi = brief.get("slide_range") or [10, 12]
    return max(6, min(int(hi), int(lo) - 2))


def _batches(items, n):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def _plan_prompt(b):
    lo, hi = b["slide_range"]
    n, lo2 = section_target(b), max(6, b["slide_range"][0] - 2)
    return f"""اكتب خطة عرض تقديمي جامعي من البريف التالي.

المادة: {b['course']}
الموضوع: {b['topic']}
البريف كما وصل من الطالب:
\"\"\"{b['raw_brief']}\"\"\"
عدد السلايدات المطلوب: {n} قسمًا بالضبط (المدى المقبول {lo2} إلى {hi})
اللغة: العربية، والمصطلحات الإنجليزية بالإنجليزي فقط عند الضرورة.

أرجع JSON فقط بهذا الشكل:
{{"title_ar":"عنوان العرض","subtitle_ar":"سطر تحت العنوان",
 "objectives":["هدف تعليمي 1","هدف 2","هدف 3"],
 "sections":[{{"id":"s1","title_ar":"عنوان القسم","goal":"ما يجب أن يفهمه الطالب",
   "must_cover":["نقطة إلزامية","نقطة"],"keywords_en":["english search terms"],"needs_numbers":true}}],
 "rubric":[{{"criterion":"الدقة العلمية","weight":35}},{{"criterion":"الوضوح","weight":25}},{{"criterion":"العمق","weight":25}},{{"criterion":"الالتزام بالبريف","weight":15}}],
 "glossary":["ACL","ROM"]}}

قواعد ملزمة:
- {n} أقسام بالضبط، كل عنوان قصير (60 حرفًا كحد أقصى) ومختلف عن الباقي.
- keywords_en: من 2 إلى 5 مصطلحات إنجليزية للبحث في المصادر العلمية عن هذا القسم.
- مجموع أوزان rubric = 100 بالضبط.
- glossary: كل كلمة إنجليزية يُسمح بظهورها في الشرائح، غيرها ممنوع.
- لا تكتب عناوين فرعية داخل الأقسام ولا تكتب نص الشرائح هنا."""


def _plan_fix(b, issues, count=None):
    """What to change on a plan retry, in the deck's language, with the numbers spelled out.

    Two of three live attempts came back with seven sections against an 8..12 rule, because the
    retry re-asked the same question with a bare list of issue codes (2026-12-17).
    """
    lo, hi = b.get("slide_range") or [10, 12]
    lo = max(6, int(lo) - 2)
    hi = int(hi)
    n = section_target(b)
    if (b.get("language") or "ar") != "ar":
        lines = ["", "", "Your previous reply was rejected. Fix exactly these and return the "
                 "whole JSON object again:"]
        for i in issues:
            lines.append("- %s at %s: %s" % (i.get("code"), i.get("where"), i.get("detail")))
        if count is not None and count != n:
            lines.append("You returned %d sections. Return exactly %d sections (the deck allows "
                         "%d to %d)." % (count, n, lo, hi))
        else:
            lines.append("Return exactly %d sections (the deck allows %d to %d)." % (n, lo, hi))
        return "\n".join(lines)
    lines = ["", "", "الرد السابق لم يُقبل. أصلح هذه النقاط بالتحديد وأرجع كائن JSON كاملًا:"]
    for i in issues:
        lines.append("- %s عند %s: %s" % (i.get("code"), i.get("where"), i.get("detail")))
    if count is not None and count != n:
        lines.append("أرجعت %d قسمًا. أرجع %d قسمًا بالضبط (المدى المقبول %d إلى %d)."
                     % (count, n, lo, hi))
    else:
        lines.append("أرجع %d قسمًا بالضبط (المدى المقبول %d إلى %d)." % (n, lo, hi))
    return "\n".join(lines)


def _plan_prompt_en(b):
    lo, hi = b["slide_range"]
    n, lo2 = section_target(b), max(6, b["slide_range"][0] - 2)
    return f"""Write the plan for a university presentation from the brief below.

Course: {b['course']}
Topic: {b['topic']}
The brief as the student wrote it:
\"\"\"{b['raw_brief']}\"\"\"
Sections requested: exactly {n} (the deck allows {lo2} to {hi})
Language: English. Every title, objective, goal and required point is in English.

Return JSON only in this shape:
{{"title_ar":"Presentation title","subtitle_ar":"one line under the title",
 "objectives":["learning objective 1","learning objective 2","learning objective 3"],
 "sections":[{{"id":"s1","title_ar":"section title","goal":"what the student must understand",
   "must_cover":["required point","another required point"],"keywords_en":["english search terms"],"needs_numbers":true}}],
 "rubric":[{{"criterion":"Scientific accuracy","weight":35}},{{"criterion":"Clarity","weight":25}},{{"criterion":"Depth","weight":25}},{{"criterion":"Brief adherence","weight":15}}],
 "glossary":["ROM","ER","IR"]}}

Binding rules:
- Exactly {n} sections, each title short (60 characters max) and different from the others.
- keywords_en: 2 to 5 English search terms for finding scientific sources on that section.
- rubric weights add up to exactly 100.
- glossary: every English word allowed to appear on the slides; anything else is refused.
- Do not write sub-headings inside a section and do not write slide text here."""


# Tokens asked for per call. Measured on a real run: a material batch of four sections used
# 443 completion tokens at most and a design call 459, so these ceilings are generous rather
# than tight; asking for 4200 made every call slow and expensive for no extra content
# (main 2026-12-16 13:54).
# Sized for the worst case, not the average: a plan for a ten-section deck carries ten slide
# titles, goals, must-cover lists and a rubric, and 1800 tokens cut one off mid-object
# (2026-12-16). These are ceilings; a run that needs less still stops at the JSON's end.
PLAN_TOKENS = int(os.environ.get("AE_PLAN_TOKENS", "2500"))
MATERIAL_TOKENS = int(os.environ.get("AE_MATERIAL_TOKENS", "1500"))
DESIGN_TOKENS = int(os.environ.get("AE_DESIGN_TOKENS", "2000"))
CRITIC_TOKENS = int(os.environ.get("AE_CRITIC_TOKENS", "700"))
# how much source text each call carries: every extra excerpt is paid for on every call that
# reads it, and a Workers AI day is 10,000 neurons (main 2026-12-17 12:54)
MATERIAL_CHUNKS = int(os.environ.get("AE_MATERIAL_CHUNKS", "4"))
DESIGN_CHUNKS = int(os.environ.get("AE_DESIGN_CHUNKS", "3"))


class Run:
    def __init__(self, brief, sources, provider=None):
        self.brief = brief
        self.sources = sources
        self.provider = provider or os.environ.get("AE_PROVIDER", "free")
        # sections per call: three sections to a material call and three to a critic call is
        # what keeps one deck inside a student's daily quota (main 2026-12-16 13:54)
        self.batch = int(os.environ.get("AE_BATCH", "4"))
        self.critic_batch = int(os.environ.get("AE_CRITIC_BATCH", "4"))
        self.plan = None
        self.claims = {}
        self.bodies = {}
        self.log = []
        self.t0 = time.time()
        self.on_progress = None

    # ------------------------------------------------------------- utilities
    def say(self, stage, message, **extra):
        row = {"t": round(time.time() - self.t0, 1), "stage": stage, "msg": message}
        row.update(extra)
        self.log.append(row)
        print("[%6.1fs] %-9s %s" % (row["t"], stage, message), flush=True)

    def ask(self, stage, prompt, *, section=None, max_tokens=1600, temperature=0.35,
            json_mode=False):
        if (self.brief.get("language") or "ar") != "ar":
            # first, not last: an Arabic prompt with an English postscript still comes back Arabic
            prompt = ("LANGUAGE: the deck is in English. The field names are legacy: a field called claim_ar, "
                      "title_ar or text_ar holds TEXT, and in this deck that text is English. Fill every text "
                      "field - claims, titles, bullets, visual labels, table cells, notes, rubric criterion "
                      "names, review comments - with English. Keep the JSON keys exactly as specified.\n"
                      "أسماء الحقول قديمة: الحقل المسمّى claim_ar أو title_ar أو text_ar يحمل نصًا، وهذا النص "
                      "بالإنجليزية في هذا العرض. اكتب كل المحتوى بالإنجليزية وأبقِ أسماء الحقول كما هي.\n\n") + prompt
        # the ceiling has to cover the model's own reasoning when it has any
        max_tokens = providers.model_ceiling(max_tokens, provider=self.provider)
        msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]
        return providers.call(msgs, stage=stage, section=section, max_tokens=max_tokens,
                              temperature=temperature, provider=self.provider,
                              json_mode=json_mode)

    def ask_json(self, stage, prompt, *, section=None, max_tokens=1600, temperature=0.35):
        """Ask for JSON and hand back parsed JSON, or fail with something diagnosable.

        A reply that does not parse is a request problem, not a verdict: the parse error and
        the tail of the reply go back to the model once, because a truncated or prose-wrapped
        object is usually repaired by showing it the damage (main 2026-12-16 14:31).
        """
        raw = self.ask(stage, prompt, section=section, max_tokens=max_tokens,
                       temperature=temperature, json_mode=True)
        try:
            return providers.parse_json(raw)
        except Exception as exc:                                    # noqa: BLE001
            self.say(stage, "%s: رد غير صالح (%s)، إصلاح" % (section or "json", str(exc)[:80]))
            fix = (prompt + "\n\n---\nThe reply below is not valid JSON (%s).\n"
                   "Return the same content as one complete JSON object and nothing else. "
                   "Do not stop early and do not add prose.\nLast characters of the reply:\n%s"
                   % (str(exc)[:200], (raw or "")[-600:]))
            # the repair asks for the same content with twice the room: a reply that stopped
            # early is the most common way a no-forced-JSON provider breaks, and re-asking with
            # the same ceiling just truncates in the same place (2026-12-17)
            raw2 = self.ask(stage, fix, section=section,
                            max_tokens=min(max(int(max_tokens), 1) * 2, providers.max_ceiling()),
                            temperature=0.1, json_mode=True)
            try:
                return providers.parse_json(raw2)
            except Exception as exc2:                               # noqa: BLE001
                raise providers.LLMError(
                    "%s stage: the reply was still not valid JSON after one repair (%s). "
                    "Tail: %s" % (stage, str(exc2)[:120], (raw2 or "")[-200:]))

    # ---------------------------------------------------------------- stage 1
    def stage_plan(self, rounds=3):
        b = self.brief
        prompt = _plan_prompt(b) if (b.get("language") or "ar") == "ar" else _plan_prompt_en(b)
        issues = []
        count = None
        for r in range(1, rounds + 1):
            extra = ""
            if issues:
                extra = _plan_fix(b, issues, count)
            try:
                plan = self.ask_json("plan", prompt + extra, max_tokens=PLAN_TOKENS)
            except Exception as exc:  # noqa: BLE001
                issues = [{"code": "plan.bad_json", "where": "plan", "detail": str(exc), "severity": "blocker"}]
                self.say("plan", "JSON غير صالح، إعادة محاولة", round=r)
                continue
            count = len(plan.get("sections") or [])
            issues = checks.check_plan(plan, b)
            self.say("plan", "محاولة %d: %d ملاحظة" % (r, len(issues)), issues=[i["code"] for i in issues])
            if not issues:
                self.plan = plan
                if self.on_progress:
                    self.on_progress()
                return plan
        raise RuntimeError("plan stage failed: %s" % json.dumps(issues, ensure_ascii=False))

    # ---------------------------------------------------------------- stage 2
    def _chunks(self, size=95):
        """Passages from every fetched source, with stable ids for the critic trail."""
        if getattr(self, "_chunk_cache", None):
            return self._chunk_cache
        out = []
        for sid, s in self.sources.items():
            # PDF text arrives one visual line per row. Splitting on newlines and keeping
            # only 20-word paragraphs dropped three protocol documents (ohsu, sanford,
            # lahey) from the index entirely, so their exercise lists were never seen
            # (R35, 2026-12-11). Join short lines into paragraphs first.
            paras, buf = [], []
            for line in s["text"].splitlines():
                line = line.strip()
                if not line:
                    if buf:
                        paras.append(" ".join(buf)); buf = []
                    continue
                buf.append(line)
                if len(" ".join(buf).split()) >= 40:
                    paras.append(" ".join(buf)); buf = []
            if buf:
                paras.append(" ".join(buf))
            paras = [p for p in paras if len(p.split()) >= 20] or \
                    [p for p in paras if len(p.split()) >= 8]
            for p in paras:
                words = p.split()
                for i in range(0, len(words), size):
                    text = " ".join(words[i:i + size])
                    if len(text.split()) >= 25:
                        out.append({"source_id": sid, "text": text})
        self._chunk_cache = out
        return out

    def _idf(self):
        if getattr(self, "_idf_cache", None):
            return self._idf_cache
        chunks = self._chunks()
        df = {}
        for ch in chunks:
            for term in set(re.findall(r"[a-z]{4,}", ch["text"].lower())):
                df[term] = df.get(term, 0) + 1
        n = max(len(chunks), 1)
        self._idf_cache = {t: (n / (1 + c)) for t, c in df.items()}
        return self._idf_cache

    def _retrieve(self, section, k=6, min_score=2.0, per_source=2):
        """Score passages by how much of the section's own search intent they answer.

        The section carries English keys from the plan, so a passage scores on
        IDF-weighted key coverage, not on one word in a title. The floor is
        relative: a passage must reach a quarter of the best passage for that
        section, which keeps a weak section thin instead of padding it.
        """
        keys = [k.lower().strip() for k in (section.get("keywords_en") or []) if len(k.strip()) > 3]
        if not keys:
            return []
        stop = {"with", "from", "after", "that", "this", "into", "over", "than", "their", "there"}
        key_words = [[w for w in re.findall(r"[a-z]{4,}", k) if w not in stop] for k in keys]
        idf = self._idf()
        scored = []
        for ch in self._chunks():
            low = " " + ch["text"].lower() + " "
            score, hits = 0.0, 0
            for words in key_words:
                if not words:
                    continue
                present = [w for w in words if " " + w in low]
                cover = len(present) / len(words)
                if cover >= 0.4:
                    idf_mean = sum(idf.get(w, 1.0) for w in present) / len(present)
                    score += cover * (1.0 + min(idf_mean, 60.0))
                    hits += 1
            ask = " ".join([section.get("title_ar") or "", section.get("goal") or ""] +
                           list(section.get("must_cover") or []))
            if any(w in ask for w in ("تمرين", "تمارين", "نشاط", "أنشطة")) and EXERCISE_RE.search(low):
                score += 6.0
                hits = max(hits, 1)
            if hits:
                scored.append((score, ch))
        if not scored:
            return []
        scored.sort(key=lambda x: -x[0])
        floor = max(min_score, 0.25 * scored[0][0])
        picked, used = [], {}
        for score, ch in scored:
            if score < floor:
                break
            if used.get(ch["source_id"], 0) >= per_source:
                continue
            picked.append(ch)
            used[ch["source_id"]] = used.get(ch["source_id"], 0) + 1
            if len(picked) >= k:
                break
        return picked

    def _material_prompt(self, sections):
        blocks = []
        for sec in sections:
            chunks = self._retrieve(sec, k=MATERIAL_CHUNKS)
            block = "\n\n".join("[%s] %s" % (c["source_id"], c["text"]) for c in chunks)
            blocks.append(f"""### {sec['id']} | «{sec['title_ar']}»
الهدف: {sec['goal']}
يجب أن يغطي: {', '.join(sec['must_cover'])}
المصادر (مقتطفات حقيقية، كل مقتطف يبدأ بمعرّفه بين قوسين):
{block}""")
        ids = ", ".join(s["id"] for s in sections)
        ex = "the verified fact, in English" if (self.brief.get("language") or "ar") != "ar" else "حقيقة بالعربي"
        return f"""استخرج الحقائق الموثقة لكل قسم من الأقسام التالية.

{chr(10).join(blocks)}

أرجع JSON فقط:
{{"sections":[{{"id":"section id","claims":[{{"claim_ar":"{ex}","source_id":"source id","quote":"text copied verbatim from the excerpt"}}]}}]}}
لازم قسم لكل معرّف من: {ids}.

قواعد:
- ثلاث حقائق لكل قسم بالضبط، كل حقيقة جملة واحدة قصيرة (أقل من 90 حرفًا)،
  ومن مصدرين مختلفين على الأقل: لا تجعل كل الحقائق من مصدر واحد.
- quote منسوخ حرفيًا من المقتطف (10 كلمات على الأقل)، بدون ترجمة وبدون تعديل.
- كل رقم في claim_ar لازم يكون موجودًا في quote أو حوله في نفس المقتطف.
- لا تضف معرفة من خارج المقتطفات."""

    def _verify_claims(self, sec, claims):
        # an English run tends to answer with "claim"/"text" instead of the schema's claim_ar;
        # accept the obvious variants rather than reject a correct fact for its key name
        fixed = []
        for c in claims:
            if not isinstance(c, dict):
                continue
            c = dict(c)
            c["claim_ar"] = (c.get("claim_ar") or c.get("claim") or c.get("text")
                             or c.get("text_ar") or c.get("statement") or "")
            fixed.append(c)
        claims = fixed
        issues, good = checks.check_claims(claims, sec["id"], {k: v["text"] for k, v in self.sources.items()})
        self.say("material", "%s: %d حقيقة موثقة / %d ملاحظة" % (sec["id"], len(good), len(issues)),
                 issues=[i["code"] for i in issues])
        return issues, good

    def stage_material(self):
        sections = self.plan["sections"]
        results = dict(self.claims)
        only = {x.strip() for x in os.environ.get("AE_ONLY", "").split(",") if x.strip()}
        pending = [s for s in sections if len(results.get(s["id"]) or []) < 2 and (not only or s["id"] in only)]
        if len(pending) < len(sections):
            self.say("material", "استكمال: %d قسم جاهز، %d باقي" % (len(sections) - len(pending), len(pending)))
        grounded = []
        self.ungrounded = list(getattr(self, "ungrounded", []))
        for s in pending:
            chunks = self._retrieve(s)
            if len(chunks) < 2:
                if s["id"] not in self.ungrounded:
                    self.ungrounded.append(s["id"])
                self.say("material", "%s: مصادر غير كافية (%d مقتطف فوق الحد)، القسم هيوقف هنا" % (s["id"], len(chunks)))
            else:
                grounded.append(s)
        pending = grounded
        retry = []
        for group in _batches(pending, self.batch):
            try:
                data = self.ask_json("material", self._material_prompt(group),
                                     max_tokens=MATERIAL_TOKENS)
            except Exception as exc:  # noqa: BLE001
                self.say("material", "دفعة فشلت (%s)، إعادة فردية" % exc)
                retry.extend(group)
                continue
            by_id = {s.get("id"): (s.get("claims") or []) for s in (data.get("sections") or [])}
            if self.on_progress:
                self.on_progress()
            for sec in group:
                if sec["id"] not in by_id:
                    self.say("material", "%s مفقود من الرد" % sec["id"])
                    retry.append(sec)
                    continue
                issues, good = self._verify_claims(sec, by_id[sec["id"]])
                results[sec["id"]] = good
                self.claims = results
                if issues:
                    retry.append(sec)
                if self.on_progress:
                    self.on_progress()

        for sec in retry:  # one isolated retry per failed section
            chunks = self._retrieve(sec, k=MATERIAL_CHUNKS)
            block = "\n\n".join("[%s] %s" % (c["source_id"], c["text"]) for c in chunks)
            prompt = f"""استخرج الحقائق الموثقة لشريحة واحدة عنوانها «{sec['title_ar']}».
الهدف: {sec['goal']}
يجب أن يغطي: {', '.join(sec['must_cover'])}
المصادر:
{block}

أرجع JSON فقط: {{"claims":[{{"claim_ar":"...","source_id":"...","quote":"..."}}]}}
من 4 إلى 6 حقائق من مصدرين مختلفين على الأقل، وquote منسوخ حرفيًا من المقتطف."""
            try:
                data = self.ask_json("material", prompt, section=sec["id"],
                                     max_tokens=MATERIAL_TOKENS)
                issues, good = self._verify_claims(sec, data.get("claims") or [])
                results[sec["id"]] = good
                self.claims = results
                if self.on_progress:
                    self.on_progress()
            except Exception as exc:  # noqa: BLE001
                self.say("material", "%s فشل نهائيًا: %s" % (sec["id"], exc))
                results.setdefault(sec["id"], [])

        self.claims = results
        holes = []
        for sec in sections:
            srcs = {c["source_id"] for c in (results.get(sec["id"]) or [])}
            if len(srcs) < 2:
                holes.append({"id": sec["id"], "sources": sorted(srcs),
                              "why": "%d حقيقة من %d مصدر" % (len(results.get(sec["id"]) or []), len(srcs))})
        self.holes = holes
        if holes:
            self.say("material", "أقسام بمصدر واحد فقط (ثقب في البريف): %s" % [h["id"] for h in holes],
                     holes=holes)
        thin = [sid for sid, c in results.items() if len(c) < 2]
        if thin:
            self.say("material", "أقسام بتوثيق ضعيف: %s" % thin)
        return results

    # ---------------------------------------------------------------- stage 3
    def _facts(self, sec):
        return "\n".join("- %s" % c["claim_ar"] for c in self.claims.get(sec["id"], []))

    def _write_rules(self, sec):
        glossary = ", ".join(self.plan["glossary"])
        others = [s["title_ar"] for s in self.plan["sections"] if s["id"] != sec["id"]]
        return f"""قواعد الكتابة لكل قسم:
- من 3 إلى 5 نقاط، كل نقطة سطر يبدأ بـ "- "، طول النقطة من 60 إلى 130 حرفًا، وإجمالي القسم من 250 إلى 450 حرفًا.
- عربي فصيح بسيط، صياغة تعليمية واضحة.
- ممنوع: أي عنوان أو سطر ينتهي بنقطتين، أو ترقيم مثل «أولاً/ثانياً»، أو أي رقم غير موجود في حقائق القسم،
  أو أي كلمة إنجليزية غير هذه: {glossary}. ممنوع الشرطة الطويلة أو المتوسطة.
- لا تكرر موضوعات بقية الأقسام: {', '.join(others)}."""

    def _write_prompt(self, sec, issues=None, critic=None):
        prompt = f"""اكتب محتوى شريحة واحدة لعرض تقديمي جامعي.

عنوان الشريحة (مكتوب بالفعل، لا تعيد كتابته): «{sec['title_ar']}»
الهدف: {sec['goal']}

الحقائق الموثقة الوحيدة المسموح استخدامها:
{self._facts(sec)}

{self._write_rules(sec)}

أرجع النقاط فقط، بدون أي مقدمة أو تعليق."""
        if issues:
            prompt += "\n\nرُفضت محاولتك السابقة لهذه الأسباب، أصلحها:\n" + "\n".join(
                "- %s: %s" % (i["code"], i["detail"]) for i in issues)
        if critic:
            prompt += "\n\nملاحظات المراجع (أصلحها بالكامل):\n" + "\n".join("- %s" % c for c in critic)
        return prompt

    def _allowed_numbers(self, sid):
        allowed = set()
        for c in self.claims.get(sid, []):
            allowed |= checks.numbers(c["claim_ar"])
        return allowed

    def _write_batch_prompt(self, group):
        parts = []
        for sec in group:
            parts.append(f"""### {sec['id']} | «{sec['title_ar']}»
الهدف: {sec['goal']}
الحقائق الموثقة الوحيدة:
{self._facts(sec)}""")
        ids = ", ".join(s["id"] for s in group)
        return f"""اكتب محتوى شرائح عرض تقديمي جامعي، شريحة لكل قسم من الأقسام التالية.
لكل قسم عنوان مكتوب بالفعل، لا تعده ولا تكتب أي عنوان داخل النص.

{chr(10).join(parts)}

{self._write_rules(group[0])}

أرجع JSON فقط:
{{"sections":[{{"id":"معرّف القسم","body":"- نقطة\\n- نقطة\\n- نقطة"}}]}}
لازم قسم لكل معرّف من: {ids}."""

    def stage_write(self, max_rounds=2):
        sections = self.plan["sections"]
        out = {}
        done = {s["id"]: {"body": self.bodies[s["id"]], "issues": []} for s in sections
                if (self.bodies.get(s["id"]) or "").strip()}
        pending = [s for s in sections if s["id"] not in done]
        if done:
            self.say("write", "استكمال: %d قسم مكتوب، %d باقي" % (len(done), len(pending)))

        for group in _batches(pending, self.batch):
            try:
                data = providers.parse_json(self.ask("write", self._write_batch_prompt(group), max_tokens=4200, temperature=0.5))
                by_id = {s.get("id"): (s.get("body") or "") for s in (data.get("sections") or [])}
            except Exception as exc:  # noqa: BLE001
                self.say("write", "دفعة فشلت (%s)" % exc)
                by_id = {}
            if self.on_progress:
                self.on_progress()
            for sec in group:
                body = by_id.get(sec["id"], "").strip()
                issues = checks.check_body(body, sec, self._allowed_numbers(sec["id"]), self.plan["glossary"])
                self.say("write", "%s: %d ملاحظة" % (sec["id"], len(issues)), issues=[i["code"] for i in issues])
                out[sec["id"]] = {"body": body, "issues": issues}

        # per-section retry for anything that failed the gate
        for sec in sections:
            if sec["id"] in done:
                continue
            issues = out[sec["id"]]["issues"]
            body = out[sec["id"]]["body"]
            for r in range(1, max_rounds + 1):
                if not issues:
                    break
                raw = self.ask("write", self._write_prompt(sec, issues), section=sec["id"],
                               max_tokens=900, temperature=0.5)
                body = raw.strip()
                issues = checks.check_body(body, sec, self._allowed_numbers(sec["id"]), self.plan["glossary"])
                self.say("write", "%s إعادة %d: %d ملاحظة" % (sec["id"], r, len(issues)),
                         issues=[i["code"] for i in issues])
            out[sec["id"]] = {"body": body, "issues": issues}
            if not issues:
                self.bodies[sec["id"]] = body
                if self.on_progress:
                    self.on_progress()

        out.update(done)
        self.bodies = {sid: v["body"] for sid, v in out.items()}
        return out

    # ---------------------------------------------------------------- stage 4
    def stage_proofread(self):
        sections = self.plan["sections"]
        payload = []
        for sec in sections:
            body = self.bodies.get(sec["id"], "")
            payload.append({"id": sec["id"], "flags": checks.proofread_flags(body), "text": body})
        prompt = f"""راجع هذه النصوص العربية مراجعة لغوية فقط: أخطاء إملائية، همزات، مسافات، علامات ترقيم، كلمة ناقصة.
لا تغيّر المعنى، ولا تضف معلومة، ولا تحذف نقطة، وحافظ على عدد الأسطر وبنية "- " كما هي.

{json.dumps(payload, ensure_ascii=False)}

أرجع JSON فقط: {{"sections":[{{"id":"...","text":"النص بعد التصحيح","fixes":["ما تم تصحيحه"]}}]}}"""
        try:
            data = providers.parse_json(self.ask("proofread", prompt, max_tokens=2600, temperature=0.2))
            by_id = {s.get("id"): s for s in (data.get("sections") or [])}
        except Exception as exc:  # noqa: BLE001
            self.say("proofread", "فشل، الاحتفاظ بالنص الأصلي: %s" % exc)
            return self.bodies

        for sec in sections:
            got = by_id.get(sec["id"]) or {}
            new = (got.get("text") or "").strip()
            if not new:
                continue
            allowed = self._allowed_numbers(sec["id"])
            before = len(checks.check_body(self.bodies[sec["id"]], sec, allowed, self.plan["glossary"]))
            after = checks.check_body(new, sec, allowed, self.plan["glossary"])
            if len(after) <= before:
                if new != self.bodies[sec["id"]]:
                    self.bodies[sec["id"]] = new
                if got.get("fixes"):
                    self.say("proofread", "%s: %d تصحيح" % (sec["id"], len(got["fixes"])), fixes=got["fixes"][:4])
            else:
                self.say("proofread", "%s: التصحيح أسوأ، رفضته" % sec["id"],
                         issues=[i["code"] for i in after])
        if self.on_progress:
            self.on_progress()
        return self.bodies

    # ---------------------------------------------------------------- stage 5
    def _critic_one(self, group):
        rubric = self.plan["rubric"]
        payload = []
        for s in group:
            spec = (getattr(self, "specs", {}) or {}).get(s["id"], {})
            payload.append({
                "id": s["id"], "title": s["title_ar"], "goal": s["goal"],
                "must_cover": s["must_cover"],
                "bullets": spec.get("bullets") or [],
                "visual": spec.get("visual") or {},
                "notes": _cut(spec.get("notes") or "", 900),
                # the free tier refuses a prompt over 16k characters, so the critic sees a
                # trimmed evidence set: enough quotes to judge a number, not the whole page
                "evidence": [{"claim": c["claim_ar"],
                              "source": self.sources[c["source_id"]]["title"],
                              "quote": c["quote"][:160]} for c in _evidence_for(self, s, spec)[:4]],
            })
        crit = [r["criterion"] for r in rubric]
        scores_tpl = ",".join('"%s":8' % c for c in crit)
        prompt = f"""أنت المراجع النهائي لأسايمنت سيُقدَّم لدكتور مادة في كلية العلاج الطبيعي.
المادة: {self.brief['course']} — الموضوع: {self.brief['topic']}
معايير التقييم: {json.dumps(rubric, ensure_ascii=False)}

الشريحة تُقبل فقط إذا: المعلومة صحيحة علميًا، والنقاط القصيرة تغطي must_cover،
والرسم (visual) يخدم الفكرة ويحمل بيانات صحيحة، والشرح في notes دقيق وملموس (بروتوكول، مدد، معايير).
كل شريحة معها evidence: حقائقها الموثقة ومصدرها واقتباسه. أي رقم أو ادعاء موجود في evidence مسند،
فلا تطلبه ولا ترفض الشريحة بسببه.

المحتوى:
{json.dumps(payload, ensure_ascii=False)}

أرجع JSON فقط:
{{"sections":[{{"id":"s1","scores":{{{scores_tpl}}},"blockers":[],"verdict":"accept"}}],
 "deck_verdict":"accept","notes":["ملاحظة"]}}
كل درجة من 1 إلى 10، وverdict إما accept أو reject. ارفض فقط بسبب ملموس: خطأ علمي، أو must_cover غير مغطى،
أو رقم أو ادعاء غير موجود في evidence، أو تكرار، أو عنوان داخل النص."""
        return self.ask_json("review", prompt,
                             max_tokens=CRITIC_TOKENS * max(1, len(group)), temperature=0.1)

    def critic_all(self, sections=None, votes=2):
        """Every section gets a verdict from `votes` independent reviews (R31).

        One sample is not a gate: on identical content two consecutive rounds both
        accepted and rejected the same section. A section is accepted only when every
        review accepts it; scores are the median, blockers come from the reviews that
        rejected it. The deck verdict is the strictest of the merged sections."""
        sections = sections or self.plan["sections"]
        out = {"sections": [], "deck_verdict": "accept", "notes": []}
        for group in _batches(sections, max(1, getattr(self, "critic_batch", 3))):
            runs = [self._critic_one(group) for _ in range(max(1, votes))]
            by_id = {}
            for v in runs:
                for s in (v.get("sections") or []):
                    by_id.setdefault(s["id"], []).append(s)
                out["notes"].extend(v.get("notes") or [])
            for sec in group:
                got = by_id.get(sec["id"]) or []
                if not got:
                    out["sections"].append({"id": sec["id"], "scores": {},
                                            "blockers": ["لا يوجد حكم من المراجع"], "verdict": "reject"})
                    continue
                acc = sum(1 for s in got if s.get("verdict") == "accept")
                ok = acc * 2 > len(got)
                med = {}
                keys = set()
                for s in got:
                    keys |= set((s.get("scores") or {}).keys())
                for k in keys:
                    vals = sorted((s.get("scores") or {})[k] for s in got
                                  if (s.get("scores") or {}).get(k) is not None)
                    if vals:
                        med[k] = vals[len(vals) // 2]
                blockers = []
                if not ok:
                    for s in got:
                        if s.get("verdict") != "accept":
                            blockers.extend(s.get("blockers") or [])
                out["sections"].append({"id": sec["id"], "scores": med, "blockers": blockers,
                                        "verdict": "accept" if ok else "reject",
                                        "votes": "%d/%d" % (acc, len(got))})
        out["deck_verdict"] = "accept" if out["sections"] and all(
            s["verdict"] == "accept" for s in out["sections"]) else "reject"
        return out

    def _critic(self, sections, rubric):
        return self.critic_all(sections)

    def _judge(self, verdict, min_score):
        return [s for s in verdict.get("sections", [])
                if s.get("verdict") != "accept" or min((s.get("scores") or {"x": 10}).values()) < min_score]

    def stage_review(self, min_score=7.0):
        rubric = self.plan["rubric"]
        sections = self.plan["sections"]
        verdict = self._critic(sections, rubric)
        rejected = self._judge(verdict, min_score)
        self.say("review", "الجولة 1: %d شريحة مرفوضة" % len(rejected),
                 rejected=[r["id"] for r in rejected], notes=verdict.get("notes"))

        fixed = []
        if rejected:
            for r in rejected:
                sec = next(s for s in sections if s["id"] == r["id"])
                issues = [checks.issue("review.blocker", sec["id"], b) for b in (r.get("blockers") or [])]
                allowed = self._allowed_numbers(sec["id"])
                for attempt in range(1, 3):
                    raw = self.ask("rewrite", self._write_prompt(sec, issues, r.get("blockers")),
                                   section=sec["id"], max_tokens=900, temperature=0.45)
                    body = raw.strip()
                    issues = checks.check_body(body, sec, allowed, self.plan["glossary"])
                    self.say("rewrite", "%s محاولة %d: %d ملاحظة" % (sec["id"], attempt, len(issues)),
                             issues=[i["code"] for i in issues])
                    if not issues:
                        self.bodies[sec["id"]] = body
                        fixed.append(sec["id"])
                        break
            verdict = self._critic(sections, rubric)
            rejected = self._judge(verdict, min_score)
            self.say("review", "الجولة 2 بعد إعادة الكتابة: %d شريحة مرفوضة" % len(rejected),
                     rejected=[r["id"] for r in rejected])

        audit = checks.check_deck(self.bodies, sections)
        self.say("review", "تدقيق آلي على العرض كامل: %d ملاحظة" % len(audit), issues=[i["code"] for i in audit])
        passed = not rejected and not audit and verdict.get("deck_verdict") == "accept"
        self._review = {"passed": passed, "critic": verdict, "rejected": rejected,
                        "audit": audit, "rewritten": fixed}
        return self._review


# ---------------------------------------------------------------- resumable review steps
def _weighted(scores, rubric):
    total = sum(float(r.get("weight") or 0) for r in rubric) or 100.0
    return sum(float(scores.get(r["criterion"], 0)) * float(r.get("weight") or 0) for r in rubric) / total


def judge(run, verdict, min_score=7.0):
    """A section passes when the critic accepts it, it carries no blockers, and its
    weighted rubric score clears the floor."""
    rubric = run.plan["rubric"]
    rejected = []
    for s in verdict.get("sections", []):
        scores = s.get("scores") or {}
        if s.get("verdict") != "accept" or s.get("blockers") or _weighted(scores, rubric) < min_score:
            rejected.append(s)
    return rejected


def rewrite_batch(run, rejected, min_score=7.0):
    """One call fixes every rejected section at once, then each body is re-gated."""
    if not rejected:
        return []
    parts = []
    for r in rejected:
        sec = next(s for s in run.plan["sections"] if s["id"] == r["id"])
        parts.append(f"""### {sec['id']} | «{sec['title_ar']}»
الحقائق الموثقة الوحيدة:
{run._facts(sec)}
سبب الرفض: {'; '.join(r.get('blockers') or ['الدرجة أقل من المطلوب'])}""")
    ids = ", ".join(r["id"] for r in rejected)
    prompt = f"""أعد كتابة هذه الشرائح بعد رفض المراجع لها.

{chr(10).join(parts)}

{run._write_rules(run.plan['sections'][0])}

أرجع JSON فقط: {{"sections":[{{"id":"...","body":"- نقطة\\n- نقطة\\n- نقطة"}}]}}
لازم قسم لكل معرّف من: {ids}."""
    data = providers.parse_json(run.ask("rewrite", prompt, max_tokens=4200, temperature=0.45))
    by_id = {s.get("id"): (s.get("body") or "").strip() for s in (data.get("sections") or [])}
    fixed, still = [], []
    for r in rejected:
        sec = next(s for s in run.plan["sections"] if s["id"] == r["id"])
        body = by_id.get(sec["id"], "")
        issues = checks.check_body(body, sec, run._allowed_numbers(sec["id"]), run.plan["glossary"])
        run.say("rewrite", "%s: %d ملاحظة" % (sec["id"], len(issues)), issues=[i["code"] for i in issues])
        if body and not issues:
            run.bodies[sec["id"]] = body
            fixed.append(sec["id"])
        else:
            still.append(sec["id"])
    return fixed, still


def decide(run, verdict, min_score=7.0, audit=None):
    """Deck decision: critic rejections plus the deck audit.

    The deck audit inspects assembled bodies. The engine path has no bodies - it
    renders from specs - so its deck audit is the renderer's own preflight, which
    runs inside render_engine.build and refuses the file on any issue. Auditing an
    empty body map here reported "no body assembled" for every section and made
    the gate unreachable for every engine-built deck (R30, 2026-12-11)."""
    rejected = judge(run, verdict, min_score)
    if audit is None:
        audit = checks.check_deck(run.bodies, run.plan["sections"]) if run.bodies else []
    run.say("review", "قرار: %d شريحة مرفوضة، %d ملاحظة تدقيق" % (len(rejected), len(audit)),
            rejected=[r["id"] for r in rejected], issues=[i["code"] for i in audit])
    passed = not rejected and not audit and verdict.get("deck_verdict") == "accept"
    return {"passed": passed, "rejected": [r["id"] for r in rejected], "audit": audit,
            "deck_verdict": verdict.get("deck_verdict"),
            "scores": {s["id"]: s.get("scores") for s in verdict.get("sections", [])},
            "blockers": {s["id"]: s.get("blockers") for s in verdict.get("sections", []) if s.get("blockers")},
            "notes": verdict.get("notes")}


# ---------------------------------------------------------------- stage 3 (design)
DESIGN_PROMPT_EN = """You design one slide of a medical presentation for physical therapy students, to be submitted to the course doctor.

### {sid} | "{title}"
Goal: {goal}
Must cover: {must}
Verified facts (these are the only numbers allowed):
{claims}
Source excerpts (for detail and protocols):
{chunks}

Return JSON only:
{{"slides":[{{"id":"{sid}","bullets":["one short sentence","another one"],
  "visual":{{...}},"notes":"a full explanation the student speaks from for about a minute"}}]}}

Slide rules:
- 2 to 4 bullets, one idea each, up to 90 characters. Every bullet is a sentence a student
  can say out loud: a subject and a verb, no dangling colon, no fragment, no label. If a
  bullet cannot be said, it is not a bullet. Detail belongs in notes.
- Every table row must carry a number, a named test or a named protocol with its threshold (week, degree, percent, frequency). Generic rows are refused: drop the row rather than pad it.
- notes: 3 to 5 full sentences with protocol, durations and measurable criteria, numbers from the facts only.
- visual is required; choose the best of these shapes only:
  {{"type":"timeline","title":"...","items":[{{"label":"phase name","window":"0-2 weeks","goal":"phase goal","criteria":"transition criterion"}}]}}
     3 to 5 phases. window is required and carries an explicit duration (0-2 weeks, 2-6 weeks) or a measured criterion; relative phrases like "after the acute phase" are refused. The first row is the first phase after surgery, and each row names the activity allowed and the precaution or numeric transition criterion.
  {{"type":"chart","title":"...","unit":"%","labels":["..."],"values":[12,34]}} 3 to 6 values, numbers from the facts only.
  {{"type":"stats","title":"...","items":[{{"value":"0-90 degrees","label":"..."}}]}} 2 to 3 number cards; a value is a number or a short range, at most 8 characters, never a phrase.
  {{"type":"diagram","title":"...","caption":"..."}} anatomy sections only.
  {{"type":"contrast","title":"...","left":{{"header":"Short column header","items":[{{"label":"short sentence"}},{{"label":"short sentence"}}]}},"right":{{"header":"Short column header","items":[{{"label":"short sentence"}},{{"label":"short sentence"}}]}}}} two facing columns, 2 to 3 items each, every item a short sentence from the facts; use it when the section splits into two poles (what helps against what to avoid).
  {{"type":"callout","title":"...","headline":"one strong sentence from the facts","items":[{{"label":"supporting line"}},{{"label":"supporting line"}}]}} one display-size statement with 2 to 3 supporting lines, for a section with a single message to land.
- Forbidden: any number that is not in the facts or excerpts, the em dash, and any word that is not English.
- Do not put the slide title inside bullets, and no ordinal headings.
"""


DESIGN_PROMPT = """أنت تُصمّم شريحة عرض تقديمي طبي لطلبة العلاج الطبيعي، سيُقدَّم للدكتور.

### {sid} | «{title}»
الهدف: {goal}
لازم يغطي: {must}
الحقائق الموثقة (هذه وحدها الأرقام المسموح بها):
{claims}
مقتطفات من المصادر (للتفاصيل والبروتوكولات):
{chunks}

أرجع JSON فقط:
{{"slides":[{{"id":"{sid}","bullets":["نقطة قصيرة","نقطة"],
  "visual":{{...}},"notes":"شرح كامل للطالب يتحدث منه دقيقة"}}]}}

قواعد الشريحة:
- من 2 إلى 4 نقاط، كل نقطة فكرة واحدة، حتى 90 حرفًا. كل نقطة جملة يقولها الطالب بصوته: فاعل وفعل، بلا نقطتين معلقتين وبلا شظية وبلا عنوان. النقطة اللي مش تنفع تتقال مش نقطة. التفاصيل في notes.
- كل صف في الجدول لازم يحمل رقمًا أو اسم اختبار أو اسم بروتوكول مع حدّه (أسبوع، درجة، نسبة، تكرار).
  الصفوف العامة مثل «معايير ومحطات أساسية» ممنوعة. لو لم تجد ما يسند الصف، احذف الصف وقلّل العدد.
- notes من 3 إلى 5 جمل كاملة: بروتوكول، مدد، معايير قابلة للقياس، وأرقام من الحقائق فقط.
- visual إلزامي، اختر الأنسب من هذه الأشكال فقط:
  {{"type":"timeline","title":"...","items":[{{"label":"اسم المرحلة","window":"0-2 أسبوع","goal":"هدف المرحلة","criteria":"معيار الانتقال"}}]}}
     من 3 إلى 5 مراحل، وwindow إلزامي لكل مرحلة.
     window يحمل مدة صريحة (مثل «0-2 أسبوع»، «2-6 أسابيع»، «6-12 أسبوعًا») أو معيارًا مقيسًا؛
     العبارات النسبية مثل «بعد المرحلة الحادة» أو «مع تحسن القدرة» مرفوضة (R37).
     المراحل هي مراحل التأهيل بعد الجراحة: الصف الأول هو أول مرحلة بعد العملية، ولا تُدرج
     التهيئة قبل العملية كمرحلة (تُذكر في notes). كل صف يسمّي في goal النشاط أو التمرين
     المسموح في تلك المرحلة، وفي criteria الاحتياط أو معيار الانتقال الرقمي.
  {{"type":"chart","title":"...","unit":"%","labels":["..."],"values":[12,34]}} من 3 إلى 6 قيم، الأرقام من الحقائق فقط.
  {{"type":"stats","title":"...","items":[{{"value":"0-90°","label":"..."}}]}} من 2 إلى 3 بطاقات أرقام.
  {{"type":"contrast","title":"...","left":{{"header":"عنوان قصير للعمود","items":[{{"label":"جملة قصيرة"}},{{"label":"جملة قصيرة"}}]}},"right":{{"header":"عنوان قصير للعمود","items":[{{"label":"جملة قصيرة"}},{{"label":"جملة قصيرة"}}]}}}}
     عمودان متقابلان من 2 إلى 3 عناصر في كل عمود. استخدمه حين يقسم القسم موضوعه إلى طرفين
     (ما يساعد وما يُتجنّب، ما يُفعل وما يُراقب) وكل عنصر جملة قصيرة من الحقائق.
  {{"type":"callout","title":"...","headline":"جملة واحدة قوية من الحقائق","items":[{{"label":"سطر داعم"}},{{"label":"سطر داعم"}}]}}
     جملة كبيرة و2 إلى 3 سطور داعمة. استخدمه حين يكون للقسم رسالة واحدة (علامات تستدعي مراجعة الطبيب، قاعدة يجب حفظها).
  {{"type":"diagram","title":"...","caption":"رسم تخطيطي للركبة"}} لقسم التشريح فقط.
- ممنوع: أي رقم غير موجود في الحقائق أو المقتطفات، والشرطة الطويلة، وأي كلمة إنجليزية خارج: {glossary}.
- لا تكتب عنوان الشريحة داخل bullets، ولا ترقيمًا مثل أولاً/ثانياً.
- لا تكتب أسماء باحثين ولا أسماء مراجع لاتينية داخل الشريحة أو الرسم؛ ضعها في notes."""


# The table led the cycle, so every content section became a two column fact and source
# grid, which is a research worksheet and not a slide. The cycle starts on shapes that
# carry a sentence (2026-12-19).
VISUAL_CYCLE = ("stats", "timeline", "list", "contrast", "callout")
VISUAL_KEYS = (
    # a section that splits its subject into two poles, or that has one message to land, gets a
    # text-only layout before the table rules see it: these need no numbers and no dates
    (("علامات", "تحذير", "متى", "مراجعة", "احتياط", "توقف"), "callout"),
    (("مقارنة", "الفرق", "مقابل", "يساعد", "يضر", "مسموح", "ممنوع"), "contrast"),
    (("مراحل", "بروتوكول", "نافذة", "تدرج", "أسبوع", "جدول زمني"), "timeline"),
    (("معايير", "اختبار", "خروج", "عودة", "قياس", "حدود", "مؤشر", "مضاعفات", "خطر"), "table"),
    (("أرقام", "إحصاء", "نسبة", "معدل", "تكلفة"), "stats"),
    (("مقارنة", "أنواع", "بدائل", "خيارات", "تمرين", "تمارين", "برنامج"), "table"),
    (("خلاصة", "ملخص", "مبادئ", "مقدمة", "أهداف", "مشي", "وظائف", "يومي", "حياة"), "list"),
)


# Named exercises and activities in the protocol sources. A section whose brief asks for
# exercises must see the passages that name them, whatever its English keys say (R33).
EXERCISE_RE = re.compile(
    r"ankle pump|heel slide|quad set|quadriceps set|straight leg raise|slr\b|gait training|"
    r"sit-to-stand|sit to stand|terminal knee extension|exercise progression|تمارين|تمرين")


def _evidence_for(run, sec, spec):
    """The claims the slide actually leans on, not the first ten.

    A number the slide shows has to appear in the evidence the critic reads, or the
    critic rejects it as unsupported - which is what happened to the s4 timeline at
    03:16 while its walking, icing and ROM figures sat in claim 15 onwards (R36)."""
    claims = list(run.claims.get(sec["id"]) or [])
    text = json.dumps(spec, ensure_ascii=False)
    nums = set(re.findall(r"\d+(?:[.,]\d+)?", text))
    used = [c for c in claims if nums & set(re.findall(r"\d+(?:[.,]\d+)?", c["claim_ar"]))]
    rest = [c for c in claims if c not in used]
    return (used + rest)[:14]


def _phase_num(text):
    """(start, end, open_ended) for a claim that states a phase window.

    "weeks 0-6" gives (0, 6, False); "weeks >20" gives (20, big, True), so an open-ended
    last phase still orders after the closed ones instead of breaking the sequence."""
    m = re.search(r"(\d+)\s*[-\u2013\u2212]\s*(\d+)", text or "")
    if m:
        return int(m.group(1)), int(m.group(2)), False
    m = re.search(r">\s*(\d+)", text or "")
    if m:
        return int(m.group(1)), 10 ** 6, True
    return None


def phase_windows(run, sec):
    """One protocol's ordered phase durations, as (start, end, text).

    Two protocols in the same source set give different phase lists (Sanford 0-3/3-6/6-9,
    Lahey 0-1/1-3/3-6/6-12). Mixing them produces overlapping windows, so the list is taken
    from a single source: the one that states the most phases in increasing order."""
    by_src = {}
    for c in (run.claims.get(sec["id"]) or []):
        if c.get("kind") != "phase":
            continue
        got = _phase_num(c.get("claim_ar"))
        if not got:
            continue
        a, b, opened = got
        by_src.setdefault(c.get("source_id"), [])
        if (a, b) not in [(x, y) for x, y, _ in by_src[c.get("source_id")]]:
            by_src[c.get("source_id")].append((a, b, opened))
    best = []
    for sid, rows in by_src.items():
        rows.sort()
        ok = all(rows[i][0] < rows[i + 1][0] and rows[i][1] <= rows[i + 1][1]
                 for i in range(len(rows) - 1))
        if ok and len(rows) > len(best):
            best = rows
    en = (run.brief.get("language") or "ar") != "ar"
    out = []
    for a, b, opened in best:
        if en:
            out.append((a, b, (">%d weeks" % a) if opened else "%d-%d weeks" % (a, b)))
            continue
        if opened:
            out.append((a, b, "%d أسبوعًا أو أكثر" % a))
            continue
        unit = "أسبوع" if b <= 1 else ("أسبوعين" if b == 2 else "أسابيع")
        out.append((a, b, "%d-%d %s" % (a, b, unit)))
    return out


def phase_protocol(run, sec):
    """The source whose phase list the windows came from, so the slide can name it (R39)."""
    by_src = {}
    for c in (run.claims.get(sec["id"]) or []):
        if c.get("kind") != "phase":
            continue
        got = _phase_num(c.get("claim_ar"))
        if not got:
            continue
        by_src.setdefault(c.get("source_id"), []).append((got[0], got[1]))
    best, best_sid = [], None
    for sid, rows in by_src.items():
        rows = sorted(set(rows))
        ok = all(rows[i][0] < rows[i + 1][0] and rows[i][1] <= rows[i + 1][1]
                 for i in range(len(rows) - 1))
        if ok and len(rows) > len(best):
            best, best_sid = rows, sid
    return best_sid


def snap_windows(run, sec, spec):
    """A timeline's windows come from the protocol's own phase list, in order (R38).

    The writer tends to round a source window to a tidier one ("1-2 weeks" for the
    protocol's 1-3) and the critic rightly rejects it as unsupported. The rows keep the
    writer's goal and criteria; only the window is replaced, and only from a quoted claim."""
    vis = spec.get("visual") or {}
    if vis.get("type") != "timeline":
        return spec
    items = vis.get("items") or []
    wins = phase_windows(run, sec)
    if len(wins) < 3 or not items:
        return spec
    if len(items) > len(wins):
        # the protocol states three or four phases; a row past its last window has no
        # sourced duration, so it is dropped rather than given one (R2)
        items = items[:len(wins)]
        vis["items"] = items
    for it, (_, _, text) in zip(items, wins):
        if isinstance(it, dict):
            it["window"] = text
    sid = phase_protocol(run, sec)
    if sid:
        vis["protocol_source"] = sid
    return spec


VISUAL_KEYS_EN = (
    (("phase", "protocol", "timeline", "week"), "timeline"),
    (("sling", "protect", "movement", "range of motion", "return", "work", "driving",
      "complication", "stiff", "criteria"), "table"),
    (("summary", "takeaway", "closing", "principles", "conclusion"), "list"),
)


def fix_timeline_windows(run, sec, spec):
    """A timeline whose windows carry no duration becomes a list of the section's sentences.

    The writer labels windows "Assessment session" and "At follow-up" when its evidence has
    no dates; the content check refuses them, and the reader cannot tell when anything
    happens either."""
    v = spec.get("visual") or {}
    if v.get("type") != "timeline":
        return spec
    items = v.get("items") or []
    ok = bool(items) and all(
        re.search(r"\d|week|month|day|degree|°", str(it.get("window") or ""), re.I) for it in items)
    if ok:
        return spec
    claims = run.claims.get(sec["id"]) or []
    out = dict(spec)
    out["visual"] = {"type": "list", "title": _t(run, "نقاط القسم", "Key points"),
                     "items": [{"label": _clip(c["claim_ar"], 104)} for c in claims[:4]]}
    run.say("design", "%s no dated windows: timeline becomes a list" % sec["id"])
    return out


def visual_plan(sections, lang="ar"):
    """One shape per section, so a deck is not the same slide eight times.

    The title decides when it names something the shape fits. Where it says
    nothing, the shape used least so far is chosen, so the deck stays varied."""
    plan, used = {}, {}
    keysets = VISUAL_KEYS if lang == "ar" else VISUAL_KEYS_EN
    for sec in sections:
        want = None
        title = (sec.get("title_ar") or "").lower()
        for keys, shape in keysets:
            if any(k in title for k in keys):
                want = shape
                break
        if want is None:
            want = min(VISUAL_CYCLE, key=lambda x: (used.get(x, 0), VISUAL_CYCLE.index(x)))
        plan[sec["id"]] = want
        used[want] = used.get(want, 0) + 1
    return plan


def _design_prompt(run, sec, issues=None, want=None):
    chunks = run._retrieve(sec)
    chunk_txt = "\n\n".join("[%s] %s" % (c["source_id"], " ".join(c["text"].split()[:70])) for c in chunks[:DESIGN_CHUNKS])
    # a long claim list makes the reply run past max_tokens and come back as broken JSON
    claims = "\n".join("- %s" % c["claim_ar"] for c in (run.claims.get(sec["id"]) or [])[:4])
    tpl = DESIGN_PROMPT if (run.brief.get("language") or "ar") == "ar" else DESIGN_PROMPT_EN
    prompt = tpl.format(
        sid=sec["id"], title=sec["title_ar"], goal=sec["goal"],
        must=", ".join(sec["must_cover"]), claims=claims, chunks=chunk_txt,
        glossary=", ".join(run.plan["glossary"]))
    en = (run.brief.get("language") or "ar") != "ar"
    if want:
        if en:
            prompt += ("\n\nRequired shape for this slide: \"%s\" - use the schema described above exactly, "
                       "do not substitute another shape." % want)
        else:
            prompt += ("\n\nالشكل المطلوب لهذه الشريحة: \"%s\" — استخدم مخططه الموصوف أعلاه كما هو، "
                       "ولا تستبدله بشكل آخر." % want)
    if issues:
        if en:
            # an English deck is repaired with English instructions: an Arabic retry note
            # came back as Arabic slide text (R49)
            prompt += ("\n\nDo not write in the bullets that the phases \u00abare not time-based alone\u00bb: "
                       "the duration is the frame, and moving on needs a functional criterion. Say "
                       "that in criteria, not in a bullet that contradicts the timeline.")
            prompt += ("\n\nIf the shape is a timeline: every window must be a duration taken from "
                       "the duration facts above (such as \u00ab0-6 weeks\u00bb), written in English. "
                       "Relative phrases like \u00abimmediately after surgery\u00bb are refused.")
            prompt += ("\n\nYour previous attempt was rejected for these reasons. Fix them and "
                       "return the full JSON:\n" + "\n".join(
                           "- %s: %s" % (x["code"], x["detail"]) for x in issues))
        else:
            prompt += ("\n\nلا تكتب في النقاط أن التقسيم «لا يعتمد على الزمن وحده»: المدة إطار، والانتقال "
                       "يشترط معيارًا وظيفيًا، وهذا يُقال في criteria لا في نقطة تناقض الجدول الزمني.")
            prompt += ("\n\nإن كان الشكل timeline: كل window يجب أن يكون مدة مأخوذة من حقائق المدد أعلاه "
                       "(مثل «0-1 Week» أو «Weeks 3-6») مكتوبة بالعربية، مثل «0-1 أسبوع» أو «3-6 أسابيع». "
                       "العبارات النسبية مثل «بعد العملية مباشرة» مرفوضة.")
            prompt += "\n\nرُفضت محاولتك السابقة لهذه الأسباب، أصلحها وأرجع JSON كاملًا:\n" + "\n".join(
                "- %s: %s" % (i["code"], i["detail"]) for i in issues)
    return prompt


def _allowed_for(run, sec):
    allowed = set()
    for c in run.claims.get(sec["id"], []):
        allowed |= checks.numbers(c["claim_ar"]) | checks.numbers(c["quote"])
    for ch in run._retrieve(sec):
        allowed |= checks.numbers(ch["text"])
    return allowed


def _with_number(text, n=46):
    """A table row has to carry its number, so keep the number inside the clip."""
    lab = _list_label(text, n) or _clip(text, n)
    nums = re.findall(r"\d+(?:[.,]\d+)?", text)
    if nums and not any(x in lab for x in nums):
        i = text.find(nums[0])
        start = max(0, i - n // 2)
        # starting at an arbitrary index is what cut a word in half: walk forward to the
        # next space so the row begins on a whole word
        while 0 < start < len(text) and text[start - 1] != " ":
            start += 1
        lab = _clip(text[start:], n)
    return lab


def _batch_suffix(run, ids):
    """The closing instruction of a design call, in the deck's own language (R49)."""
    if (run.brief.get("language") or "ar") == "ar":
        return ("\n\nأرجع JSON واحدًا: {\"slides\":[...]} وفيه شريحة "
                "لكل معرّف من: %s." % ids)
    return ("\n\nReturn one JSON object: {\"slides\":[...]} with one slide for each of these ids: %s. "
            "Every word on the slide is English." % ids)


def _t(run, ar, en):
    """A title the engine writes itself, in the deck's own language."""
    return ar if (run.brief.get("language") or "ar") == "ar" else en


def shape_override(run, sec, spec, want):
    """Keep the model's words, enforce the deck's shape decision.

    A table is only forced where the claims carry a number, a named test or a
    protocol, because a table row without one is the filler the brief forbids.
    Where they do not, the same claims become a labelled grid instead: a
    different layout, no invented content."""
    vis = spec.get("visual") or {}
    if not want or vis.get("type") == want:
        # a table is only honest where the claims carry a number, a named test or a protocol:
        # a section whose evidence has no numbers produced filler rows three times over
        # (s5 on the hip brief, 2026-12-12 13:45), so the shape follows the evidence
        if want == "table" and vis.get("type") == "table":
            claims = run.claims.get(sec["id"]) or []
            numeric = [c for c in claims if re.search(r"\d", c["claim_ar"])]
            if len(numeric) < 2:
                want = "list"
            else:
                return spec
        else:
            return spec
    if want == "timeline":
        # A timeline row needs a stage window the claims actually carry. Without one the
        # same claims make a measured table; phase rows are never invented (R29).
        want = "table"
    if vis.get("type") == "timeline":
        # the writer reaches for a timeline even when its evidence has no dates, then fills
        # the windows with "At follow-up" and the content check refuses it (s7, hip brief).
        # No dated evidence means no timeline: the same claims become a list of sentences.
        claims = run.claims.get(sec["id"]) or []
        if len([c for c in claims if re.search(r"\d", c["claim_ar"])]) < 2:
            out = dict(spec)
            out["visual"] = {"type": "list", "title": _t(run, "نقاط القسم", "Key points"),
                             "items": [{"label": c["claim_ar"]} for c in claims[:4]]}
            run.say("design", "%s لا مدد في الحقائق: تحويل الجدول الزمني إلى نقاط" % sec["id"])
            return out
    claims = run.claims.get(sec["id"]) or []

    order = list(run.sources)

    def sname(sid):
        """The reference number, not the Latin title: Latin outside the glossary
        is a fault on a slide, and the source line under the slide carries the name."""
        return "[%d]" % (order.index(sid) + 1) if sid in order else ""

    if want == "table" and len(claims) >= 2:
        numeric = [c for c in claims if re.search(r"\d", c["claim_ar"])]
        out = dict(spec)
        if len(numeric) >= 2:
            rows = [[_with_number(c["claim_ar"], 46), sname(c["source_id"])]
                    for c in numeric[:4]]
            out["visual"] = {"type": "table", "title": _t(run, "الحقائق الموثقة لهذا القسم", "Verified facts for this section"),
                             "headers": _t(run, ["الحقيقة", "المصدر"], ["Fact", "Source"]), "rows": rows}
            run.say("design", "%s الشكل المطلوب table: أُعيد بناؤه من الحقائق" % sec["id"])
            return out
        # the section's own sentences, not clipped labels: a clipped label reads as a
        # truncated fact and the critic refuses it (R32, and s7 on the hip brief 14:13)
        # the section's own sentences, clipped at a word boundary to what one item holds
        items = [{"label": _clip(c["claim_ar"], 104), "note": sname(c["source_id"])} for c in claims[:4]]
        if len(items) == 4:
            out["visual"] = {"type": "list", "title": _t(run, "الحقائق الموثقة لهذا القسم", "Verified facts for this section"), "items": items}
            run.say("design", "%s الشكل المطلوب table بلا أرقام: شبكة حقائق" % sec["id"])
            return out
    if want == "list" and len(spec.get("bullets") or []) >= 3:
        out = dict(spec)
        # show the section's own sentences, not shortened labels: a clipped label
        # throws away the detail the critic reads as depth (R28, 2026-12-11)
        out["visual"] = {"type": "list", "title": _t(run, "نقاط القسم", "Key points"),
                         "items": [str(b) for b in spec["bullets"][:4]]}
        run.say("design", "%s الشكل المطلوب list: أُعيد بناؤه من النقاط" % sec["id"])
        return out
    return spec


def no_table(run, sec, spec):
    """A fact and source grid is a research worksheet, not a slide.

    The design prompt no longer offers the shape, but a fallback, a repair path or the
    model's own memory of the old schema can still build one, and a shape that can come
    back is a shape that comes back. Any table becomes a list of its own sentences; the
    citation is already on the slide's source line and does not need a column (2026-12-19).
    """
    v = spec.get("visual") or {}
    if v.get("type") != "table":
        return spec
    items = []
    for row in (v.get("rows") or []):
        if not row:
            continue
        label = " ".join(str(row[0]).split())
        if label:
            items.append({"label": label})
    out = dict(spec)
    out["visual"] = {"type": "list",
                     "title": v.get("title") or _t(run, "نقاط القسم", "Key points"),
                     "items": items[:4]}
    run.say("design", "%s جدول الحقائق اتحوّل لنقاط: الشريحة مش ورقة بحث" % sec["id"])
    return out


def stage_design(run, batch=4, rounds=2, inner_retry=True):
    """Per-section slide spec: short bullets, one visual, depth in the notes.

    `inner_retry=False` leaves the retry to the caller: the module retries the whole step once,
    and a retry loop inside the step on top of that is how 51 design calls happened for eight
    slides on a reasoning model (2026-12-18).
    """
    run.specs = dict(getattr(run, "specs", {}) or {})
    only = {x.strip() for x in os.environ.get("AE_ONLY", "").split(",") if x.strip()}
    pending = [s for s in run.plan["sections"] if s["id"] not in run.specs and (not only or s["id"] in only)]
    if len(pending) < len(run.plan["sections"]):
        run.say("design", "استكمال: %d شريحة جاهزة، %d باقي" % (len(run.plan["sections"]) - len(pending), len(pending)))
    wants = visual_plan(run.plan["sections"], run.brief.get("language") or "ar")
    queue = list(pending)
    for rnd in range(1, rounds + 1):
        failed = []
        queue = [q[0] if isinstance(q, tuple) else q for q in queue]
        for group in _batches(queue, batch):
            ids = ", ".join(s["id"] for s in group)
            body = "\n\n".join(_design_prompt(run, s, want=wants.get(s["id"])) for s in group)
            prompt = body + _batch_suffix(run, ids)
            try:
                data = run.ask_json("design", prompt, max_tokens=DESIGN_TOKENS,
                                    temperature=0.45)
                by_id = {s.get("id"): s for s in (data.get("slides") or [])}
            except Exception as exc:  # noqa: BLE001
                run.say("design", "دفعة فشلت (%s)" % exc)
                by_id = {}
            for sec in group:
                spec = by_id.get(sec["id"])
                if not spec:
                    failed.append((sec, [{"code": "design.no_reply", "detail": "لا يوجد رد"}]))
                    run.say("design", "%s: لا يوجد رد" % sec["id"])
                    continue
                spec = normalise_spec(run, sec, spec)
                spec = shape_override(run, sec, spec, wants.get(sec["id"]))
                spec = snap_windows(run, sec, spec)
                spec = fix_timeline_windows(run, sec, spec)
                spec, chart_note = enforce_chart_grounding(run, sec, spec)
                if chart_note:
                    run.say("design", "%s %s" % (sec["id"], chart_note["detail"]))
                spec = no_table(run, sec, spec)
                issues = checks.check_slide_spec(spec, sec, _allowed_for(run, sec), run.plan["glossary"])
                if issues and all(i["code"] in ("spec.table_row_vague", "spec.table_ragged") for i in issues):
                    spec2, changed = repair_table(run, sec, spec)
                    if changed:
                        got = checks.check_slide_spec(spec2, sec, _allowed_for(run, sec), run.plan["glossary"])
                        run.say("design", "%s إصلاح جدول: %d ملاحظة بعد الإصلاح" % (sec["id"], len(got)),
                                issues=[i["code"] for i in got])
                        spec, issues = spec2, got
                run.say("design", "%s جولة %d: %d ملاحظة" % (sec["id"], rnd, len(issues)),
                        issues=[i["code"] for i in issues])
                if issues:
                    failed.append((sec, issues))
                    # a development dump: it must never be able to stop a run, and it is written
                    # next to the engine rather than into whatever directory the caller happens
                    # to be in (a relative write here was fine only on a dev machine)
                    try:
                        _dbg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                 "out", "design_rejects.json")
                        os.makedirs(os.path.dirname(_dbg_path), exist_ok=True)
                        try:
                            with open(_dbg_path, encoding="utf-8") as _fh:
                                dbg = json.load(_fh)
                        except Exception:  # noqa: BLE001
                            dbg = {}
                        dbg[sec["id"]] = {"spec": spec, "issues": issues}
                        with open(_dbg_path, "w", encoding="utf-8") as _fh:
                            json.dump(dbg, _fh, ensure_ascii=False, indent=1)
                    except Exception:  # noqa: BLE001
                        pass
                else:
                    run.specs[sec["id"]] = spec
                    if run.on_progress:
                        run.on_progress()
        queue = failed
        if not queue or not inner_retry:
            break
        still = []
        for sec, issues in queue:
            try:
                data = run.ask_json("design", _design_prompt(run, sec, issues),
                                    section=sec["id"], max_tokens=DESIGN_TOKENS,
                                    temperature=0.4)
                spec = (data.get("slides") or [{}])[0]
                # a retry goes through the same deterministic passes as a first attempt:
                # the shape decision and the sourced phase windows are not optional (R38)
                spec = normalise_spec(run, sec, spec)
                spec = shape_override(run, sec, spec, wants.get(sec["id"]))
                spec = snap_windows(run, sec, spec)
                got = checks.check_slide_spec(spec, sec, _allowed_for(run, sec), run.plan["glossary"])
                run.say("design", "%s إعادة: %d ملاحظة" % (sec["id"], len(got)), issues=[i["code"] for i in got])
                if not got:
                    run.specs[sec["id"]] = spec
                    if run.on_progress:
                        run.on_progress()
                    continue
                still.append((sec, got))
            except Exception as exc:  # noqa: BLE001
                run.say("design", "%s فشل: %s" % (sec["id"], exc))
                still.append((sec, issues))
        queue = still
        if not queue:
            break
    run.blocked = [s["id"] for s in run.plan["sections"] if s["id"] not in run.specs]
    if run.blocked:
        run.say("design", "شرائح لم تجتز البوابة: %s" % run.blocked)
    return run.specs


def redesign(run, rejected):
    """One call rebuilds one rejected slide spec with the critic's blockers quoted.

    One section per call: the free route rejects a prompt over 16,000 characters, and a
    batch of five Arabic design prompts blew straight past it (2026-12-14 13:33).
    """
    if not rejected:
        return []
    fixed = []
    for r in rejected:
        sec = next(s for s in run.plan["sections"] if s["id"] == r["id"])
        issues = [{"code": "review.blocker", "detail": b} for b in (r.get("blockers") or ["الشريحة لم تجتز المراجعة"])]
        block = _design_prompt(run, sec, issues,
                               want=visual_plan([sec], run.brief.get("language") or "ar").get(sec["id"]))
        prompt = block + _batch_suffix(run, sec["id"])
        try:
            data = run.ask_json("rewrite", prompt, max_tokens=DESIGN_TOKENS, temperature=0.4)
            by_id = {s.get("id"): s for s in (data.get("slides") or [])}
        except Exception as exc:  # noqa: BLE001
            run.say("rewrite", "فشلت إعادة التصميم لشريحة %s: %s" % (sec["id"], exc))
            continue
        spec = by_id.get(sec["id"])
        if not spec:
            run.say("rewrite", "%s: لا يوجد رد" % sec["id"])
            continue
        spec = normalise_spec(run, sec, spec)
        spec = shape_override(run, sec, spec,
                              visual_plan([sec], run.brief.get("language") or "ar").get(sec["id"]))
        spec = snap_windows(run, sec, spec)
        spec = fix_timeline_windows(run, sec, spec)
        spec, chart_note = enforce_chart_grounding(run, sec, spec)
        if chart_note:
            run.say("rewrite", "%s %s" % (sec["id"], chart_note["detail"]))
        got = checks.check_slide_spec(spec, sec, _allowed_for(run, sec), run.plan["glossary"])
        run.say("rewrite", "%s: %d ملاحظة" % (sec["id"], len(got)), issues=[i["code"] for i in got])
        if not got:
            run.specs[sec["id"]] = spec
            fixed.append(sec["id"])
            if run.on_progress:
                run.on_progress()
    return fixed


def fallback_spec(run, sec):
    """Deterministic slide built only from verified claims, used when the designer
    cannot pass the gate. No model text, no invented structure, flagged in the report."""
    claims = run.claims.get(sec["id"]) or []
    if not claims:
        return None
    def clip(s, n=70):
        words, out = str(s).split(), ""
        for w in words:
            if len(out) + len(w) + 1 > n:
                break
            out = (out + " " + w).strip()
        # never a mid-word slice, even when the first word is longer than the budget
        return out or (words[0] if words else "")
    bullets = [clip(c["claim_ar"]) for c in claims[:3]]
    notes = " ".join(c["claim_ar"] for c in claims)
    # the fallback is still a slide: the section's own sentences, not a fact grid with a
    # source column. The citation is on the slide's source line (2026-12-19).
    return {"id": sec["id"], "bullets": bullets,
            "visual": {"type": "list",
                       "title": _t(run, "نقاط القسم", "Key points"),
                       "items": [{"label": clip(c["claim_ar"], 104)} for c in claims[:4]]},
            "notes": notes + " (شريحة مبنية آليًا من الحقائق الموثقة، تحتاج مراجعة بشرية.)",
            "fallback": True}


def _cut(text, n):
    """The first n characters, ending on a sentence boundary.

    A hard cut made the critic read a finished note as truncated and reject the section
    for it, which is a fault of the payload, not of the slide."""
    if len(text) <= n:
        return text
    head = text[:n]
    for mark in (". ", "? ", "! "):
        i = head.rfind(mark)
        if i > n * 0.6:
            return head[:i + 1]
    return head


PHASE_BLOCK_EN = "Small/Medium Complete Tear"


def _stage_phases_en(run, sections):
    """The English phase windows, taken from one named protocol in the review (R38, R39).

    The narrative review carries four Appendix B protocols (partial, small/medium
    complete, large complete, massive complete) whose windows differ. Mixing them gives
    overlapping phases, so the list comes from one protocol, and every window is that
    source's own line quoted verbatim. Only the sections that organise phases get them."""
    src = next((sid for sid, s in run.sources.items()
                if PHASE_BLOCK_EN in (s.get("text") or "")), None)
    if not src:
        run.say("phases", "no named protocol block in the English sources")
        return run.claims
    text = run.sources[src]["text"]
    seg = text[text.index(PHASE_BLOCK_EN):]
    nxt = seg.find("Appendix B", 10)
    if nxt != -1:
        seg = seg[:nxt]
    head = re.compile(r"^Phase\s+(\d)\s*:\s*([^,\n]+),\s*weeks?\s*"
                      r"((?:\d+\s*[-\u2013\u2212]\s*\d+)|(?:>\s*\d+))", re.M)
    found = []
    for m in head.finditer(seg):
        line = m.group(0).strip()
        if line not in text:
            continue
        found.append({"n": int(m.group(1)), "name": m.group(2).strip(),
                      "window": m.group(3).strip(), "line": line})
    found.sort(key=lambda f: f["n"])
    kept = []
    for f in found:
        if f["n"] == len(kept) + 1:
            kept.append(f)
    if not kept:
        run.say("phases", "no phase lines matched in %s" % src)
        return run.claims
    run.phase_protocol_en = PHASE_BLOCK_EN
    for sec in sections:
        blob = (" ".join([sec.get("title_ar") or "", sec.get("goal") or ""]
                         + list(sec.get("must_cover") or []))).lower()
        if "phase" not in blob and "week" not in blob:
            continue
        added = 0
        for f in kept:
            claim = "Phase %d: %s, weeks %s" % (f["n"], f["name"], f["window"])
            if claim in [x["claim_ar"] for x in run.claims.get(sec["id"], [])]:
                continue
            run.claims.setdefault(sec["id"], []).append(
                {"claim_ar": claim, "source_id": src, "quote": f["line"], "kind": "phase"})
            added += 1
        run.say("phases", "%s: +%d phase windows (%s)" % (sec["id"], added, PHASE_BLOCK_EN))
        if run.on_progress:
            run.on_progress()
    return run.claims


def stage_phases(run, batch=4):
    """Phase windows with their durations, read straight out of the protocol text (R37).

    A timeline window has to say when a phase runs, and the protocols state it plainly:
    "Phase I Protective Phase / 0-1 Week, Hospital Stay", "Phase II ... Weeks 1-3",
    "Phase III ... (Weeks 3-6)", "Phase IV ... (Weeks 6-12)". Those are exact strings in
    the source, so this pass reads them with a regex and keeps the matched text as the
    quote: no model, nothing invented."""
    only = {x.strip() for x in os.environ.get("AE_ONLY", "").split(",") if x.strip()}
    sections = [s for s in run.plan["sections"] if (not only or s["id"] in only)]
    if (run.brief.get("language") or "ar") != "ar":
        return _stage_phases_en(run, sections)
    head = re.compile(r"Phase\s+([IVX]+)\s*[^\n]{0,60}", re.I)
    win = re.compile(r"(Weeks?\s*\d+\s*[-\u2013\u2212]\s*\d+|\d+\s*[-\u2013\u2212]\s*\d+\s*Weeks?)", re.I)
    found = []
    for sid, src in run.sources.items():
        text = src.get("text") or ""
        for m in head.finditer(text):
            tail = text[m.end():m.end() + 140]
            w = win.search(tail) or win.search(m.group(0))
            if not w:
                continue
            quote = w.group(1)
            if quote not in text:
                continue
            roman = m.group(1).upper()
            if roman not in ("I", "II", "III", "IV", "V"):
                continue
            found.append({"roman": roman, "quote": quote, "source_id": sid})
    for sec in sections:
        added = 0
        for f in found:
            claim = "المرحلة %s: %s" % (f["roman"], f["quote"])
            if claim in [x["claim_ar"] for x in run.claims.get(sec["id"], [])]:
                continue
            # the quote was cut out of the source by the regex above, so membership in the
            # source text is the check; the claim checker normalises whitespace differently
            # and rejects an exact substring it cannot re-find
            if f["quote"] in (run.sources[f["source_id"]].get("text") or ""):
                run.claims.setdefault(sec["id"], []).append(
                    {"claim_ar": claim, "source_id": f["source_id"], "quote": f["quote"], "kind": "phase"})
                added += 1
        run.say("phases", "%s: +%d مدة مرحلة" % (sec["id"], added))
        if run.on_progress:
            run.on_progress()
    return run.claims


def stage_specifics(run, batch=4):
    """Second material pass: measurable specifics only. Phase windows, named tests with
    cut-offs, protocol parameters. Each one must quote its source."""
    done = set(getattr(run, "_spec_done", set()) or set())
    only = {x.strip() for x in os.environ.get("AE_ONLY", "").split(",") if x.strip()}
    sections = [s for s in run.plan["sections"] if s["id"] not in done and (not only or s["id"] in only)]
    for group in _batches(sections, batch):
        blocks = []
        for sec in group:
            chunks = run._retrieve(sec)
            block = "\n\n".join("[%s] %s" % (c["source_id"], " ".join(c["text"].split()[:90])) for c in chunks[:4])
            blocks.append(f"""### {sec['id']} | «{sec['title_ar']}»
الهدف: {sec['goal']}
{block}""")
        prompt = f"""استخرج التفاصيل القابلة للقياس لكل قسم: مدد المراحل، الاختبارات المسماة وحدودها،
معايير الانتقال بأرقامها، وبارامترات البروتوكول (أسبوع، نسبة، درجة، تكرار).

{chr(10).join(blocks)}

أرجع JSON فقط:
{{"sections":[{{"id":"s1","specifics":[{{"text_ar":"المرحلة المبكرة 0 إلى 2 أسبوع بهدف استعادة البسط الكامل","source_id":"...","quote":"..."}}]}}]}}
قواعد: من 3 إلى 5 تفاصيل لكل قسم، كل تفصيل فيه رقم أو اسم (اختبار أو تمرين أو بروتوكول)، وquote منسوخ حرفيًا من المقتطف.
وأضف صراحةً أسماء التمارين أو الأنشطة المسموحة في كل مرحلة بعد الجراحة، والاحتياط المرتبط بكل مرحلة، إن وردت في المقتطفات (R33).
لو المقتطفات لا تحمل تفاصيل قابلة للقياس لقسم ما، أرجع له specifics فارغة ولا تخترع."""
        try:
            data = providers.parse_json(run.ask("specifics", prompt, max_tokens=3200, temperature=0.3))
            by_id = {s.get("id"): (s.get("specifics") or []) for s in (data.get("sections") or [])}
        except Exception as exc:  # noqa: BLE001
            run.say("specifics", "دفعة فشلت: %s" % exc)
            continue
        for sec in group:
            mapped = [{"claim_ar": c.get("text_ar", ""), "source_id": c.get("source_id", ""),
                       "quote": c.get("quote", ""), "kind": "specific"} for c in (by_id.get(sec["id"]) or [])]
            issues, good = checks.check_claims(mapped, sec["id"], {k: v["text"] for k, v in run.sources.items()}, min_claims=0)
            added = 0
            for c in good:
                if c["claim_ar"] not in [x["claim_ar"] for x in run.claims.get(sec["id"], [])]:
                    run.claims.setdefault(sec["id"], []).append(c)
                    added += 1
            done.add(sec["id"])
            run.say("specifics", "%s: +%d تفصيل موثق (%d مرفوض)" % (sec["id"], added, len(issues)))
            if run.on_progress:
                run.on_progress()
    run._spec_done = done
    return run.claims


def _clip(s, n):
    """The first whole words that fit, and never a slice.

    The fallback used to be str(s)[:n], which is how «ing beginning at week 12» reached a
    slide: a sentence cut inside a word reads as a broken fact and no later check can tell
    it from a real one. When not even the first word fits, the word is returned whole and
    the layout gives way, because a long word is a layout problem and a sliced word is a
    lie (2026-12-19).
    """
    words = str(s).split()
    out = ""
    for w in words:
        if len(out) + len(w) + 1 > n:
            break
        out = (out + " " + w).strip()
    if out:
        return out
    return words[0] if words else ""


def repair_table(run, sec, spec):
    """Drop table rows that carry no number, named test or protocol; if too few
    concrete rows survive, rebuild the table from the section's verified numeric
    specifics. Returns (spec, changed)."""
    v = spec.get("visual") or {}
    if v.get("type") != "table":
        return spec, False
    gloss = {g.lower() for g in run.plan["glossary"]}

    def concrete(row):
        j = " ".join(str(c) for c in row)
        return bool(re.search(r"\d", j)) or bool({t.lower() for t in checks.LAT_TOKEN.findall(j)} & gloss)

    rows = [r for r in (v.get("rows") or []) if isinstance(r, list) and concrete(r)]
    if len(rows) >= 3:
        if rows != v.get("rows"):
            v["rows"] = rows
            return spec, True
        return spec, False
    specs = [c for c in run.claims.get(sec["id"], []) if re.search(r"\d", c["claim_ar"])]
    if len(specs) < 3:
        return spec, False
    new_rows = []
    for c in specs[:5]:
        nums = sorted(checks.numbers(c["claim_ar"]))
        new_rows.append([_clip(c["claim_ar"], 36), ", ".join(nums[:2]) or "-",
                         _clip(run.sources[c["source_id"]]["title"].split("—")[0], 18)])
    v["type"] = "table"
    v["headers"] = _t(run, ["البند", "الحد", "المصدر"], ["Item", "Threshold", "Source"])
    v["rows"] = new_rows
    v.setdefault("title", "معايير ومدد من المصادر")
    return spec, True


# A row earns its place only when the number is the point of the row: a time window,
# a measurement with a unit, a percentage, a threshold. A numeral that merely counts
# the parts of a structure ("three phases") is not a criterion and is rejected.
_UNIT_STEMS = ("اسبوع", "أسبوع", "اسابيع", "أسابيع", "شهر", "اشهر", "أشهر", "يوم", "سنه", "سنة", "سنو", "عام", "اعوام", "أعوام",
               "ساع", "دقيق", "بالمئ", "بالمائ", "المئ", "درج", "كجم", "كيلو", "ملم", "مل",
               "مره", "مرة", "نقط", "سم")
_COMPARE = ("أصغر", "اصغر", "أكبر", "اكبر", "أقل", "اقل", "أكثر", "اكثر", "تحت", "فوق", "خلال", "بعد", "قبل")
_STRUCT_STEMS = ("مرحل", "مراحل", "اقسام", "أقسام", "جزء", "أجزاء", "خطو", "نوع", "أنواع",
                 "عامل", "محور", "هدف", "أهداف", "دراس", "مريض", "حاله", "حالات", "تجرب",
                 "مشارك", "رياضي", "لاعب")


def _metric_phrases(text):
    """The number that is the point of the row: a percentage, a degree range, a time
    range with its unit, or a numeral carrying a unit next to a threshold word. A
    numeral that only counts structure ("three phases") returns nothing."""
    flat = text.translate(checks.AR_DIGITS)
    out = []
    pct = ["%s%%" % m.replace(",", ".") for m in _PCT.findall(flat)]
    if pct:
        return pct[:2]
    rng = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:°|درجة)?\s*(?:إلى|الى|–|-|—)\s*(\d+(?:[.,]\d+)?)\s*"
                     r"(°|درجة|درجات|أسبوع|أسابيع|اسبوع|شهر|أشهر|يوم|أيام|سنة|سنوات|عام)")
    for a, b, unit in rng.findall(flat):
        out.append("%s° إلى %s°" % (a, b) if unit == "°" else "%s إلى %s %s" % (a, b, unit))
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s*°", flat):
        item = "%s°" % m.group(1)
        if not any(item.split("°")[0] in x for x in out):
            out.append(item)
    if out:
        return out[:2]
    toks = checks.strip_tashkeel(text).split()
    for i, t in enumerate(toks):
        if not re.search(r"[\d\u0660-\u0669]", t):
            continue
        num = re.sub(r"[^\d\u0660-\u0669.,]", "", t) or t
        for j in range(i + 1, min(i + 2, len(toks))):
            w = toks[j].strip("،.:؛()«»\u064B-\u0652")
            if not w:
                continue
            if any(w.startswith(s2) for s2 in _STRUCT_STEMS):
                break
            if any(w.startswith(s2) for s2 in _UNIT_STEMS):
                prev = toks[i - 1].strip("،.:؛()«»") if i else ""
                if prev in ("من", "إلى", "الى") and i >= 2:
                    prev = toks[i - 2].strip("،.:؛()«»")
                bare = prev[2:] if prev.startswith("ال") else prev
                if bare in _COMPARE:
                    out.append("%s %s %s" % (prev, num, w))
                else:
                    out.append("%s %s" % (num, w))
                break
    return out


_DANGLING = ("بعد", "إلى", "الى", "من", "عن", "في", "على", "مع", "أو", "و", "ثم", "حتى", "أن", "إن")


def _list_label(claim, limit=60):
    """A list item is a whole phrase: the first sentence when it is short enough,
    otherwise a word-boundary clip that never ends on a dangling connector."""
    claim = claim.strip().rstrip(".،")
    head = re.split(r"[.،؛]", claim)[0].strip()
    if len(head) <= limit:
        return head
    out = _clip(claim, limit)
    words = out.split()
    while words and words[-1] in _DANGLING:
        words.pop()
    out = " ".join(words).rstrip(".،")
    return out if len(out) >= 12 else ""


def _similar(a, b):
    if a == b:
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() > 0.72


def build_table_rows(run, sec, n=5):
    """Server-built table rows from verified claims where the number carries a unit or
    a threshold. Near-duplicate rows are dropped, and a claim whose numeral is
    incidental (a count of phases) never becomes a row."""
    rows, seen = [], []   # seen: [(normalised claim, metric set)]
    for c in run.claims.get(sec["id"], []):
        if _META.search(c["claim_ar"]):
            continue
        metrics = _metric_phrases(c["claim_ar"]) or _metric_phrases(c["quote"])
        if not metrics:
            continue
        uniq = []
        for m in metrics:
            if m not in uniq:
                uniq.append(m)
        key = checks.norm(c["claim_ar"])
        if any(_similar(key, sk) for sk, _ in seen):
            continue
        if any(set(uniq) == prev and _similar(key, sk) for sk, prev in seen):
            continue
        primary = uniq[0]
        if any(primary == prev and _similar(key, sk) for sk, prev in seen):
            continue            # the same criterion twice is noise, not a second row
        seen.append((key, set(uniq)))
        rows.append([_clip(c["claim_ar"], 44), primary])
        if len(rows) >= n:
            break
    return rows


def claim_numbers(run, sec):
    """Numbers a chart may show: claim-level only, each one behind a verified quote."""
    allowed = set()
    for c in run.claims.get(sec["id"], []):
        allowed |= checks.numbers(c["claim_ar"]) | checks.numbers(c["quote"])
    return {n.rstrip("%") for n in allowed}


_PCT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:%|بالمئة|بالمائة|في المئة|في المائة)")
_META = re.compile(r"لا توثق|لا توثّق|لا يوجد|لا تحدد|لا تقدّم|لا تقدم|المقتطفات|غير موثق|لا يحدد")


def enforce_chart_grounding(run, sec, spec):
    """A chart ships only when every value is a claim-level number. A value that exists
    only somewhere in a retrieved passage is not grounded, so the server rebuilds the
    visual as a table of the same verified specifics."""
    v = spec.get("visual") or {}
    if v.get("type") not in ("chart", "stats"):
        return spec, None
    allowed = claim_numbers(run, sec)
    vals = (v.get("values") or []) if v.get("type") == "chart" \
        else [it.get("value") for it in (v.get("items") or [])]
    bad = []
    for x in vals:
        if {n.rstrip("%") for n in checks.numbers(str(x))} - allowed:
            bad.append(x)
    if vals and not bad:
        return spec, None
    if (run.brief.get("language") or "ar") != "ar":
        # the English normaliser leaves the spec alone, so the replacement table has to be
        # built here: a bare {"type":"table"} came back with no headers and no rows and the
        # content check refused it three times (s3, stroke brief 2026-12-12 14:44)
        claims = run.claims.get(sec["id"]) or []
        order = list(run.sources)

        def _sname(sid):
            return "[%d]" % (order.index(sid) + 1) if sid in order else ""

        rows = [[_with_number(c["claim_ar"], 60), _sname(c.get("source_id"))] for c in claims[:4]]
        if len(rows) >= 2:
            spec["visual"] = {"type": "table",
                              "title": _t(run, "الحقائق الموثقة لهذا القسم", "Verified facts for this section"),
                              "headers": _t(run, ["الحقيقة", "المصدر"], ["Fact", "Source"]),
                              "rows": rows}
        else:
            spec["visual"] = {"type": "list", "title": _t(run, "نقاط القسم", "Key points"),
                              "items": [{"label": b} for b in (spec.get("bullets") or [])[:4]]}
        return spec, {"code": "spec.chart_value_ungrounded",
                      "detail": "chart values not in the evidence %s, replaced by %s"
                                % (bad, spec["visual"].get("type"))}

    spec["visual"] = {"type": "table"}
    spec = normalise_spec(run, sec, spec)
    return spec, {"code": "spec.chart_value_ungrounded",
                  "detail": "قيم الرسم ليست من الحقائق %s، صار %s" % (bad, spec["visual"].get("type"))}


def normalise_spec(run, sec, spec):
    """The server owns the structure: tables are built from verified specifics, and
    Latin tokens outside the glossary are removed from slide text."""
    if (run.brief.get("language") or "ar") != "ar":
        # This rewriter is Arabic-deck logic end to end: it rebuilds tables from the Arabic
        # claims, sets Arabic headers and strips Latin tokens as foreign. Run on English it
        # mangles the writer's own sentences ("Healing and biological" -> "Healing  biological")
        # and puts Arabic headers on an English slide. In English the writer's spec stands and
        # the spec checks are the gate (R52, 2026-12-11).
        v = spec.get("visual") or {}
        for it in (v.get("items") or []):
            if isinstance(it, dict) and it.get("text") and not (it.get("body") or it.get("note")):
                it["body"] = it["text"]      # a list item's body, whatever the model called it
            if isinstance(it, dict) and v.get("type") == "timeline":
                # the window column already carries the order; a "Phase 1:" prefix spends
                # the label's width on a number the reader can see
                it["label"] = re.sub(r"^\s*Phase\s*\d+\s*[:.\-]\s*", "", str(it.get("label") or ""))
        return spec
    v = spec.get("visual") or {}
    gloss = {g.lower() for g in run.plan["glossary"]} | {"acl", "mri", "rom", "pt", "cm", "kg"}
    phase = (getattr(run, "phase_rows", None) or {}).get(sec["id"])
    if phase and v.get("type") == "table":
        v["rows"] = phase          # the phase table is the slide: do not rebuild it from prose
        return spec
    if v.get("type") == "list" and (v.get("title") or "") == "عوامل ومحاور القسم":
        rows = build_table_rows(run, sec)   # real criteria exist now: a table beats a factor panel
        if len(rows) >= 2:
            v.clear()
            v.update({"type": "table", "title": "معايير ومدد من المصادر",
                      "headers": ["المعيار أو المرحلة", "الحد"], "rows": rows})
        else:                               # rebuild the panel so every item is a whole phrase
            items = []
            for c in run.claims.get(sec["id"], []):
                if _META.search(c["claim_ar"]):
                    continue
                label = _list_label(c["claim_ar"])
                if label and label not in [i["label"] for i in items]:
                    items.append({"label": label})
                if len(items) >= 5:
                    break
            if len(items) >= 3:
                v["items"] = items
    if v.get("type") == "table":
        rows = build_table_rows(run, sec)
        if len(rows) >= 2:
            v["headers"] = ["المعيار أو المرحلة", "الحد"]
            v["rows"] = rows
            v.setdefault("title", "معايير ومدد من المصادر")
        else:  # no numbers in the evidence: a labelled factor panel, not filler rows
            items = []
            for c in run.claims.get(sec["id"], []):
                if _META.search(c["claim_ar"]):
                    continue
                label = _list_label(c["claim_ar"])
                if label:
                    items.append({"label": label})
                if len(items) >= 5:
                    break
            v.clear()
            v.update({"type": "list", "title": "عوامل ومحاور القسم", "items": items})

    def clean(s):
        if not isinstance(s, str):
            return s
        def keep(m):
            return m.group(0) if m.group(0).lower() in gloss else ""
        s = re.sub(r"[A-Za-z][A-Za-z0-9.\-]*", keep, s).replace("  ", " ").strip()
        tail = re.search(r"(?<=[.،])(\S{1,8})$", s)   # a stray tail after a full stop is not text
        if tail and not re.search(r"\d", tail.group(1)) and re.search(r"[\u0621-\u064A]", tail.group(1)):
            s = s[:tail.start()].rstrip(" .،")
        return s

    spec["bullets"] = [clean(b) for b in (spec.get("bullets") or [])]
    for key in ("title", "caption"):
        if v.get(key):
            v[key] = clean(v[key])
    if isinstance(v.get("headers"), list):
        v["headers"] = [clean(h) for h in v["headers"]]
    if isinstance(v.get("rows"), list):
        v["rows"] = [[clean(c) for c in r] for r in v["rows"]]
    return spec
