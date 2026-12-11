"""Isolation proof: a second student must not reach the first one's questions,
attachment or answers, by any route including a guessed id, and the attached
file text must not be stored anywhere in the database."""
import os
import json, urllib.request, urllib.error, http.cookiejar, time
B=os.environ.get("SANAD_BASE", "https://sanad-k7j7.onrender.com")
SHA="8320bdd2f9daa307"; PAGE=45
def sess():
    cj=http.cookiejar.CookieJar(); return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
def call(op, path, data=None, method="POST", raw=None, ctype=None):
    if raw is not None: req=urllib.request.Request(B+path, data=raw, headers={"Content-Type":ctype}, method=method)
    else: req=urllib.request.Request(B+path, data=json.dumps(data or {}).encode() if method=="POST" else None, headers={"Content-Type":"application/json"}, method=method)
    try:
        r=op.open(req, timeout=90); b=r.read().decode()
        try: return r.status, json.loads(b)
        except Exception: return r.status, b[:200]
    except urllib.error.HTTPError as e: return e.code, e.read().decode()[:300]
a=sess(); b=sess()
print("login s1:", call(a,"/api/login",{"email":"s1@sanad.test","password":"sanadtest1"})[0])
print("login s2:", call(b,"/api/login",{"email":"s2@sanad.test","password":"sanadtest2"})[0])
content=open("/downloads/isolation-case.txt","rb").read()
bd="----isobound1"
body=(f"--{bd}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"isolation-case.txt\"\r\nContent-Type: text/plain\r\n\r\n").encode()+content+f"\r\n--{bd}--\r\n".encode()
st,res=call(a,"/api/attach",raw=body,ctype=f"multipart/form-data; boundary={bd}")
print("s1 attach:", st, res.get("name") if isinstance(res,dict) else res)
att=res.get("text") if isinstance(res,dict) else ""
req=urllib.request.Request(B+f"/api/books/{SHA}/pages/{PAGE}/ask/stream",
  data=json.dumps({"q":"المريض ده بعد ست أسابيع من تغيير الركبة، إزاي أظبط برنامجه المنزلي؟","attachment_text":att,"attachment_name":"isolation-case.txt"}).encode(),
  headers={"Content-Type":"application/json"}, method="POST")
t0=time.time(); text=""; prov=None
for raw in a.open(req, timeout=90):
    line=raw.decode("utf-8","ignore").strip()
    if not line.startswith("data:"): continue
    d=json.loads(line[5:])
    if d.get("t"):
        text+=d["t"]; prov=d.get("p")
    if d.get("done"): done=d
print("s1 asked, provider:", prov, "seconds:", round(time.time()-t0,2), "chars:", len(text))
print("s1 answer head:", text[:160])
st,q1=call(a,f"/api/books/{SHA}/pages/{PAGE}/questions",method="GET")
print("s1 sees own questions:", st, len(q1.get("questions",[])))
ids=[q["id"] for q in q1.get("questions",[])]
print("s1 question ids:", ids)
st,q2=call(b,f"/api/books/{SHA}/pages/{PAGE}/questions",method="GET")
print("s2 sees questions:", st, len(q2.get("questions",[])), "| any s1 id:", [q["id"] for q in q2.get("questions",[]) if q["id"] in ids])
print("s2 payload contains marker:", "ZQ-ISOLATION-7731" in json.dumps(q2, ensure_ascii=False))
for path in [f"/api/questions/{ids[0]}", "/api/questions/1", f"/api/books/{SHA}/pages/{PAGE}/questions/{ids[0]}"]:
    print("s2 guess", path, "->", call(b,path,method="GET")[0])
print("s2 book view:", call(b,f"/api/books/{SHA}",method="GET")[0], "marker present:", "ZQ-ISOLATION-7731" in json.dumps(call(b,f"/api/books/{SHA}",method="GET")[1], ensure_ascii=False))
anon=sess()
print("anon questions:", call(anon,f"/api/books/{SHA}/pages/{PAGE}/questions",method="GET")[0])
print("anon attach:", call(anon,"/api/attach",raw=body,ctype=f"multipart/form-data; boundary={bd}")[0])

# The marker sweep over every text column in the store is run separately, because
# it needs the database URL:
#   DATABASE_URL=... python3 -c "see tests/README-note in the commit message"
