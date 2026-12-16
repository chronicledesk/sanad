"""Prove the acceptance gates actually reject. No model calls, instant.

Run: python3 gate_demo.py
"""
import json

import checks

sec = {"id": "s3", "title_ar": "أسباب الإصابة وعوامل الخطورة",
       "goal": "أن يميز الطالب آليات الإصابة", "must_cover": ["الآليات", "عوامل الخطورة"]}
glossary = ["ACL", "ROM"]
allowed = {"47", "12", "9"}

good = ("- تحدث الإصابة غالبًا في الرياضات التي فيها توقف مفاجئ أو هبوط أو تغيير اتجاه.\n"
        "- الرباط يتأثر بالحركات اللفّية المفاجئة أكثر من التصادم المباشر.\n"
        "- ضعف عضلات الفخذ الخلفية وزيادة الاعتماد على الأمامية يرفع الحمل على الرباط.")

bad_cases = {
    "heading the model wrote itself": "أولاً: أسباب الإصابة:\n" + good,
    "unsourced number": "- نسبة الإصابة بتزيد 63% عند اللاعبين.\n" + good,
    "em dash": "- الرباط يتأثر بالحركات اللفّية المفاجئة — وده اللي بيسبب القطع.\n" + good,
    "English leak": "- Injury happens because of pivoting and landing.\n" + good,
    "mixed direction": "- الإصابة بتحصل في ACLالرباط وقت تغيير الاتجاه.\n" + good,
    "over the length budget": good + "\n- نقطة إضافية طويلة جدًا " + "و" * 200,
}

print("=== stage 3 gate: good body")
issues = checks.check_body(good, sec, allowed, glossary)
print("   issues:", [i["code"] for i in issues] or "none (accepted)")

print("\n=== stage 3 gate: damaged bodies must be rejected")
for name, body in bad_cases.items():
    codes = sorted({i["code"] for i in checks.check_body(body, sec, allowed, glossary)})
    print("   %-32s -> %s" % (name, codes or "NOT CAUGHT"))

print("\n=== stage 5 gate: deck-level duplicate")
dup = {"s3": good, "s4": good}
codes = [i["code"] for i in checks.check_deck(dup, [sec, dict(sec, id="s4")])]
print("   same body on two slides ->", codes or "NOT CAUGHT")

print("\n=== stage 2 gate: quote that is not in the source")
src = {"mayo": "An ACL injury is a tear or sprain of one of the main ligaments in your knee."}
ok_claims = [{"claim_ar": "الرباط الصليبي الأمامي أحد الأربطة الأساسية في الركبة.",
              "source_id": "mayo",
              "quote": "one of the main ligaments in your knee"},
             {"claim_ar": "إصابة الرباط قد تكون تمزقًا أو التواءً.",
              "source_id": "mayo", "quote": "An ACL injury is a tear or sprain"}]
fake = [{"claim_ar": "نسبة الإصابة 70% في لاعبي كرة القدم.", "source_id": "mayo",
         "quote": "70 percent of football players suffer ACL tears"}]
for name, claims in (("grounded claims", ok_claims), ("invented quote", fake)):
    issues, goodc = checks.check_claims(claims, "s1", src)
    print("   %-16s -> kept %d, %s" % (name, len(goodc), [i["code"] for i in issues] or "no issues"))
