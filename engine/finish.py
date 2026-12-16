"""Finish s7 and s8: a delay-to-deficit-to-cost chain on s7, and s8 as a real
summary of the deck's own sections (references already have their own slide).

  python3 finish.py
"""
import json

import checks
import engine
import run as runner

BRIEF = "briefs/acl_rehab.json"

S7 = {"type": "chain", "title": "من تأخر التأهيل إلى ما يكلفه",
      "items": [
          {"label": "تأخر التأهيل", "body": "يرتبط تيبس المفصل بالتحريك المتأخر بعد الجراحة، وتوصي الإرشادات بتأخير الجدول في حالات محددة."},
          {"label": "ما ينتجه", "body": "ضعف العضلة الرباعية قد يستمر سنوات، ويرتبط بنقص البسط واضطراب المشي وضعف الوظيفة."},
          {"label": "ما يكلفه", "body": "الضعف المتبقي يؤثر في ميكانيكا الركبة، ويرتبط بالفصال العظمي وبعدم الرضا عن الجراحة."},
      ]}

S8_BULLETS = [
    "التأهيل متدرج وفردي، والقرار يُبنى على معايير لا على الوقت",
    "أهداف المرحلة الأولى: التورم والحركة وتنشيط الرباعية",
    "العودة للرياضة تحتاج تماثلًا في القوة واختبارات القفز ووقتًا كافيًا",
    "أقوى الإسناد: مدد المراحل ومعايير العودة؛ والمضاعفات تبقى نوعية",
]

S8_VISUAL = {"type": "list", "title": "أربعة مبادئ تلخص العرض",
             "items": [
                 {"label": "التدرج بالمعايير لا بالوقت", "note": "القسم الرابع: الانتقال يعتمد على محطات ومعايير، لا على الجدول الزمني"},
                 {"label": "السيطرة المبكرة على التورم والحركة", "note": "القسم الثالث والخامس: أهداف المرحلة الأولى وتمارين التنشيط"},
                 {"label": "قرار العودة بالاختبارات والتماثل", "note": "القسم السادس: تماثل القوة واختبارات القفز، لا اختبار واحد"},
                 {"label": "العودة بقرار الفريق المعالج", "note": "القسم السادس: الجاهزية تُقيَّم بالأدلة ولا تُفترض بالمدة وحدها"},
             ]}

S8_NOTES = ("الخلاصة التي يخرج بها العرض أن التأهيل بعد إعادة بناء الرباط الصليبي الأمامي مسار متدرج "
            "يقوده القياس لا التقويم: تُضبط أهداف المرحلة الأولى على التورم ومدى الحركة وتنشيط العضلة الرباعية، "
            "ثم يتقدم المريض عبر محطات وظيفية، ثم يُبنى قرار العودة إلى الرياضة على تماثل القوة واختبارات القفز "
            "والمدة الكافية وبقرار الفريق المعالج. وأقوى ما يُسند في هذا العرض بالأرقام هو مدد المراحل ومعايير "
            "العودة، أما آليات الإصابة والمضاعفات فتظل نوعية في المصادر المتاحة، وهذا حد العرض لا خطأ فيه.")


def main():
    brief = json.load(open(BRIEF, encoding="utf-8"))
    st = json.load(open(runner.STATE, encoding="utf-8"))
    run = runner.make_run(brief, runner.load_sources(), st.get("provider"), st)
    for sec in run.plan["sections"]:
        if sec["id"] == "s8":
            sec["title_ar"] = "الخلاصة"

    s7 = st["specs"]["s7"]
    s7["visual"] = S7
    s8 = st["specs"]["s8"]
    s8["bullets"] = S8_BULLETS
    s8["visual"] = S8_VISUAL
    s8["notes"] = S8_NOTES

    for sid, spec in (("s7", s7), ("s8", s8)):
        sec = next(s for s in run.plan["sections"] if s["id"] == sid)
        issues = checks.check_slide_spec(spec, sec, engine._allowed_for(run, sec), run.plan["glossary"])
        print(sid, "gate issues:", [(i["code"], i["detail"][:60]) for i in issues])
    st["plan"] = run.plan
    runner.save_state(st)
    print("installed s7 chain and s8 summary")


if __name__ == "__main__":
    main()
