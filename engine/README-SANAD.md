# assignment engine — drop-in module for Sanad

Everything the module needs to run is in this archive. The integration spec is
`sanad_engine/SPEC.md`; this file is the five-line version.

## Dependencies
- Python 3.10+
- `python-pptx`, `Pillow` (`pip install python-pptx Pillow`)
- Noto Sans Arabic fonts on the host: `/usr/share/fonts/truetype/noto/NotoSansArabic-{Regular,Bold}.ttf`
  (Debian/Ubuntu: `apt-get install fonts-noto-core`). Without them Arabic measures wrong and the
  layout gate refuses the deck.
- Optional: LibreOffice (`soffice`) only if you want the PDF. The PPTX does not need it.

## Mount
```python
from sanad_engine import create_app
ae_app = create_app(key_provider=get_key, job_store=my_store)
# get_key(name) answers for "groq", "groq_model", "gemini", "gemini_model",
#   "cloudflare", "cloudflare_model", "cloudflare_account_id"; None for anything else.
# my_store: optional, six methods documented in sanad_engine/stores.py, so job state can live in
#   your own table instead of the process. Omit it for a single worker.
# werkzeug.middleware.dispatcher.DispatcherMiddleware(app.wsgi_app, {"/internal/assignment-engine": ae_app})
```

## Verify before exposing anything
```bash
python -m sanad_engine.selftest      # no model call, no quota, four checks
```

## One run, no server
```python
from sanad_engine import generate
r = generate("إعادة التأهيل بعد جراحة إعادة بناء الرباط الصليبي الأمامي، من 10 إلى 12 سلايد",
             key_provider=get_key)
open("/tmp/deck.pptx", "wb").write(r["pptx"])
```
`r` also carries `reason`, `calls`, `seconds`, `slides`, `review` and `flagged`.

## What not to touch
`out/` and `sources_*` are working directories the engine creates per run. The module gives each
run its own temp directory and deletes it, so the host filesystem needs nothing from you.
