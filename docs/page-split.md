# Splitting a page explanation into sections

Status: designed, not built. Written 2026-12-19 after walking page 7 of a
640-page book with nothing pre-warmed.

## Why

Measured on the live host, in the page, timestamps from `performance.now()`:

- Before: gist at 2,222 ms, first body token at 95,268 ms, then the whole
  13,449-byte body inside 1.2 s. The provider returns a finished completion and
  the server chops it afterwards, so streaming bought nothing.
- That attempt died at the 8,000-token ceiling with `Unterminated string`, the
  client threw the stream away and fell back to a second full generation. The
  student waited two minutes and got a page served from the store, not from the
  stream.
- After the provider swap (Groq first) and a ceiling that fits a page: gist
  2,437 ms, first body token 3,417 ms, complete at 6,717 ms. Fast enough.

So the split is not for speed. It is for failure isolation: today one bad
section loses the whole page and costs a second full generation.

## What changes

### Protocol

`POST /api/books/<sha>/pages/<page>/explain/stream` stops sending
`{"t": "<partial json>"}`. The client no longer reconstructs JSON from a partial
stream; that was only ever possible because there was one object being written.

Named events, in order:

```
{"gist": "..."}                                  # unchanged, fast model, ~2.5 s
{"part": "overview", "text": "..."}              # progressive, replaces itself
{"part": "section", "i": 0, "heading": "...", "text": "..."}
{"part": "section", "i": 1, ...}
{"part": "section", "i": 2, ...}
{"part": "terms", ...}                           # after the sections
{"part": "quiz", ...}
{"done": {<the same payload shape as today>}, "provider": "groq"|"gemini"}
```

The stored payload keeps today's shape (`title`, `overview`, `sections`,
`key_points`, `terms`, `quiz`, `closing`) so nothing downstream changes: the
page renderer, the English side, and the store all keep working.

### Calls

1. One small call: title, overview, and the headings of at most three sections.
   Small enough to come back in a couple of seconds, and it is what the student
   sees first after the gist.
2. One call per section, each with its own token ceiling, streamed as it is
   written. Section bodies are 120 to 150 words, so no call goes near a ceiling.
   Once the headings are known the section calls start together, not one after
   another: run in sequence, four calls is four times the wait for the last one,
   and run together the page costs roughly its slowest section rather than their
   sum.

   The stream still emits sections in page order. A section that finishes early
   waits for its turn in the stream rather than jumping ahead, so the student
   reading top to bottom never has section three while section one is empty.
3. One call for terms, key points and quiz together.

Four or five calls per page instead of one. That is the price, and it is paid
once per page per prompt version, because the payload is stored.

### Failure rules

- A section that fails is retried once. If it fails again the section renders
  with «القسم ده مش جاي دلوقتي» in its place, and the rest of the page stays.
- There is never a fallback to a second full generation. That fallback is what
  turned a slow page into a dead one.
- A page is stored only when the overview and at least one section arrived. A
  partial page is served as a partial page, never written to the store as if it
  were complete.
- The provider that produced the payload is recorded, not assumed. That is
  already fixed at `01daf0d`.

### Prompt

The overview gets its own explicit line instead of relying on rule 2. On page 13
under v3 the sections obeyed rule 2 and the overview ignored it, so the one
sentence directly under the title still read «الصفحة بتوضح أهم الأدوات...».
Rule for the overview: open on the fact, never on the page.
