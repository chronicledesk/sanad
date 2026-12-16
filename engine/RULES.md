# Engine rule ledger

Every rule here exists because something failed. Each row: the rule the pipeline now enforces,
where the failure came from, and whether a check enforces it or a human does.
Checks live in `checks.py` (deterministic) and the critic prompt (model). A rule with no check is
a gap, not a rule.

| # | Rule the engine enforces | Source of the rule | Enforced by |
|---|---|---|---|
| R1 | Every number on a slide must trace to a verbatim quote from a fetched source | critic rejections across s2/s5/s6 ("grounded number called unsourced") | `checks.py: number_provenance` + widened claim payload |
| R2 | A table row must carry a number, a named test, or a named protocol with its threshold; drop the row rather than fill it | s6/s4 rejections on filler rows | `checks.py: row_substance` |
| R3 | A phase table must name the protocol/scope each row applies to, not just the phase | s4 rejection 23:0x (Kareem + critic: rows had constraints and criteria but no scope) | `checks.py: phase_scope_column` |
| R4 | A table under a figure/table needs one caption line that closes the question the reader will ask | s4 rejection (6-9 month gap between text and table) | `checks.py: table_caption` |
| R5 | No hand-drawn approximations of anatomy or equipment on a slide going to a clinician | Kareem: crude drawing is worse than none | replaced by R6 (real sourced image) |
| R6 | A slide that makes an anatomical or exercise claim carries a real sourced image from a free-licence source | Kareem 2026-12-10: "no images" | `checks.py: image_required` |
| R7 | Licence must be verified on the file page itself, not from a search snippet, and the author + licence + exact file URL recorded | Kareem 2026-12-10 (sources shown); pipeline rule | `checks.py: image_licence_recorded` + manifest |
| R8 | Every image gets an on-slide attribution line: المصدر: source, author, licence | Kareem 2026-12-10 | `checks.py: image_attribution_present` |
| R9 | An image must be legible at slide size: min 900 px on the long edge after crop, no watermark, no visible JPEG grain | Kareem 2026-12-10 (faded/dead complaint) | `checks.py: image_resolution` |
| R10 | Every slide carrying a figure or a number carries a source line. No exceptions | Kareem 2026-12-10 | `checks.py: slide_source_line` |
| R11 | Palette contrast: white ground, near-black ink, one saturated primary, one warm accent; body text must clear 7:1 contrast, no beige card fills, no hairline grey rules | Kareem 2026-12-10 ("colours faded and dead") | `checks.py: contrast_audit` |
| R12 | Type hierarchy must differ in size and weight between section label, title and body (label ~14pt caps, title 34-40pt, body 16-18pt) | Kareem 2026-12-10 (design too weak) | `checks.py: type_scale` |
| R13 | When the critic calls a grounded number unsourced, widen the evidence it sees before rewriting content | s2/s5 loop 2026-12-10 | critic payload builder |
| R14 | A run that cannot reach the bar emits no file: retry, then report what is missing and why | Main 2026-12-10 23:16 | `run.py: hard_gate` (exit 3, no assemble) |
| R15 | Each critic rejection is logged as a named rule with its evidence before the section is rebuilt | Main 2026-12-10 23:16 | `run.py: log_rejection` -> `out/rejections.jsonl` |
| R16 | Text may not overflow its block into the next label: blocks are laid out from measured line counts, not equal thirds | s5/s9 renders 2026-12-10 23:26 (labels overlapping bodies) | `preflight.py: TEXT_COLLISION` + `deck_v2.Deck.blocks` |
| R17 | An Arabic digit range carries direction marks; no range is left to bidi | AR phase table showing 2-0 for 0-2; AR summary caption 3-6 | `preflight.py: BIDI_RANGE` + `rng()` |
| R18 | Image credit lines stay in Latin on both decks: an Arabic credit line scrambles author against licence | AR s4/s5 credit renders 2026-12-10 | `preflight.py: IMAGE_CREDIT` + content rule |
| R19 | References: 14pt floor, one line each, URL cut to the article path, title trimmed by measuring the finished line so it cannot wrap | Main 2026-12-10 23:26 ("8.5pt is not readable") | `preflight.py: TYPE_FLOOR` + `ref_line` |
| R20 | Every slide carrying a picture or a unit-bearing number carries a source line, and every picture carries a licence line at its own edge or in the footer | s5 shipped with no source line at all | `preflight.py: SLIDE_SOURCE_LINE`, `IMAGE_CREDIT` |
| R21 | A deck that fails the gate is not written: the builder saves to a temp file, gates it, and only then moves it into place | Main 2026-12-10 23:16 ("a run that cannot reach the bar must not emit a file") | `deck_v2.Deck.save` + `preflight.py` |
| R22 | The gate is itself tested: six fixtures, one clean and five broken, each must produce its named code | a gate nobody tests is a warning | `qa/gate_test.py` (6/6) |

Not mechanised, checked by eye on the render pass: dead space. `preflight.py: DEAD_SPACE` only catches the gross case (a slide with 40+ words whose content stops above 5.2in); judging whether a specific empty region is a fault stays with the human review.

## Gate status, 2026-12-10 23:38

| path | gate | notes |
|---|---|---|
| `deck_v2.py` (the delivered EN/AR deck) | pass, 0 issues | gated inside `Deck.save()` |
| `run.py --stage assemble` (engine path, `assemble.py`) | **refused, 107 blockers** (106 TYPE_FLOOR, 1 BIDI_RANGE) | the stage builds, gates, then deletes the file and exits 3. Nothing is emitted. |

The engine path is below the bar and now says so instead of shipping. To reach it, in this order:

1. **Layout on the measured-block system.** `assemble.py` sets type by hand (body 11.5-17pt, labels 12-13.5pt) and pads with a sand card and a grey rule, the two things Kareem rejected. It needs `deck_v2.Deck` primitives: `header()`, `blocks()` for measured line counts, `ref_line()` for references.
2. **Licence and source metadata.** The engine has no per-image licence record and no per-slide source line, so `IMAGE_CREDIT` and `SLIDE_SOURCE_LINE` would fire even after the type is fixed. `sources/manifest.json` needs `licence`, `licence_url`, `author`, `file_page` per image, and each section spec needs its source line.
3. **References.** Currently one slide, 10.5pt title over an 8pt URL. The delivered deck's split at 15pt with the article path is the standard.

| R23 | Text taller than the box that holds it is a fault, even when no two boxes overlap: each paragraph is measured against its own box | TKA draft s5: a label sat on the previous block's body because the line measured as fitting when it wrapped | `preflight.py: TEXT_OVERFLOW` + `render_engine.wl` (0.94 safety factor on every measurement) |
| R24 | A slide whose content stops high is a fault even when nothing collides. A short reference list fills its slide by spreading the gaps, and never by dropping below 15pt | TKA references slide: five sources left half the page blank | `preflight.py: DEAD_SPACE` + `render_engine.refs` |
| R25 | Latin lines are laid out left-to-right even on an Arabic slide. In an RTL paragraph the reference numbers reverse and the line reads [3] · [2] · [1] | TKA s4 source line, ACL smoke s4 | `render_engine` source lines and references use `ltr=True` |
| R26 | A picture is placed only when its licence record exists as data: author, licence, licence URL, file page, all four, plus the file on disk. Otherwise the renderer falls back to text rather than ship a picture whose credit it cannot state | parent 2026-12-10 23:38 | `assets/images.json` + `render_engine.licensable` + `qa/image_test.py` (2/2) |
| R27 | The engine's own renderer is the only path that writes a deck, and it writes to a temp file, gates it, and refuses | parent 2026-12-10 23:38 | `run.py --stage assemble` -> `render_engine.build` |

## Gate status, 2026-12-11 00:00

| path | gate | notes |
|---|---|---|
| `deck_v2.py` (the delivered EN/AR deck) | pass, 0 issues | gated inside `Deck.save()` |
| `assemble.py` (the old engine layout) | refused, 107 blockers | superseded by `render_engine.py`; kept only as a record of what was wrong |
| `render_engine.py` (the engine path) | pass, 0 issues | TKA brief, 12 slides. Six of eight sections were still deterministic fallback specs at the time of the run: the free LLM tier the engine uses allows 100 replies a day per IP and it was spent on the ACL run. Design resumes when it resets at 00:00 UTC. |

Fixtures: `qa/gate_test.py` 7/7 (clean, type floor, collision, text overflow, image credit, slide source, bidi range). `qa/image_test.py` 2/2 (credited picture placed, uncredited picture refused).

## Rules added from the TKA critic round, 2026-12-11 02:40

| # | Rule | Source | Where it is enforced |
|---|---|---|---|
| R28 | A section's visual must carry the section's own must_cover detail, not a title and a caption. A diagram spec with no items, labels or anatomy is a rejected section even when it renders cleanly. | critic, review1 on s2 (TKA) | `engine.visual_plan`: `diagram` requires items; a bare caption falls back to a list |
| R29 | A timeline row must name the activity or exercise and the precaution for that stage. "Choosing exercises is individualised" is not a stage entry. | critic, review1 on s4 (TKA) | `engine.shape_override` timeline builder: a row without an activity/precaution field is dropped |
| R30 | The assemble gate must audit what the engine actually renders from. Auditing an empty body map reports "no body assembled" for every section and makes the gate unreachable for every engine-built deck. | this run, 02:40 | open: `engine.decide` still calls `checks.check_deck(run.bodies, ...)`; needs the spec audit or the engine preflight as the deck audit |

## Gate status, 2026-12-11 02:40

| path | gate | notes |
|---|---|---|
| `render_engine.py` (engine path, TKA brief) | preflight pass, 0 issues, 12 slides | built with `--force`: the review gate refused because `state["review"]` is written by the legacy body-based path. Critic verdict: deck reject, s2 and s4 rejected on content (R28, R29). |
| review gate (`--stage assemble` without `--force`) | refusing, correctly | refuses every engine-built deck until R30 is fixed |

## Rules added from the TKA round of 2026-12-11 03:10

| # | Rule | Source | Where it is enforced |
|---|---|---|---|
| R31 | A single critic call is not a gate. Two consecutive rounds on identical content flipped the verdict for both open sections (s2 accepted at 8/8/7/8 then rejected; s4 accepted at 8/8/7/8 then rejected as vague). A section passes only on a majority of two or three critic calls at temperature 0.1. | this run, 03:08 | open: `engine._critic` uses one call; needs majority voting |
| R32 | A list visual shows the section's own sentences, never clipped labels. A shortened label throws away the detail the critic scores as depth. | critic on s2, 03:08 | `engine.shape_override`, list branch |
| R33 | A timeline row names a concrete exercise or activity and its precaution. "وفق القدرة" and "حسب التقييم" are not stage content. | critic on s4, 03:08 | open: needs an exercise-level specifics pass per stage |
| R34 | A section whose must_cover names physical objects (implant components, soft-tissue changes) needs a sourced picture. No amount of text satisfies "the visual must show the components". | critic on s2, 03:06 and 03:08 | open: `render_engine` can place a credited picture, but the spec validator has no image type and `assets/images.json` has no implant picture |

## Gate status, 2026-12-11 03:10

| path | gate | notes |
|---|---|---|
| `render_engine.py` (engine path, TKA brief) | preflight pass, 0 issues, 12 slides | built with `--force` |
| review gate | refusing | decision is now purely critic-driven (R30 fixed: audit no longer reports missing bodies). 7 of 8 sections accepted; s2 and s4 rejected on content, and both flip between rounds (R31) |

## Update, 2026-12-11 03:13

| # | Rule | Source | Where it is enforced |
|---|---|---|---|
| R31 | A section passes only when both of two independent critic reviews accept it (unanimity, median scores). One sample is not a gate: on identical content two rounds both accepted and rejected the same section. | this run, 03:12 | `engine.critic_all(votes=2)`; the verdict is now stable and unanimous on s2 and s4 |
| R35 | Retrieval must surface the passages that name exercises when a section's brief asks for exercises. The boost added at 03:13 is not sufficient on its own: the protocol sources do name ankle pumps, heel slides, quad sets, straight leg raise and gait training (lahey-tka.md, sanford-tka.md), yet the s4 chunks still do not carry them, so the writer never sees them. | this run, 03:13 | open: `engine._retrieve` exercise boost needs measuring chunk rank, not just a score bonus |

## Gate status, 2026-12-11 03:13

| path | gate | notes |
|---|---|---|
| `render_engine.py` (engine path, TKA brief) | preflight pass, 0 issues, 12 slides | built with `--force` |
| review gate (2-of-2) | refusing, unanimous | s2: the visual describes the implant components instead of showing them (needs a sourced picture, R34). s4: no named exercise per stage, because retrieval never surfaced the protocol passages that name them (R35) |

## Update, 2026-12-11 03:18

| # | Rule | Source | Where it is enforced |
|---|---|---|---|
| R35 | PDF-derived sources must be chunked by joining short lines into paragraphs. Splitting on newlines and keeping only 20-word paragraphs dropped ohsu, sanford and lahey from the index entirely: 3 of 10 sources were invisible to every stage, which is why s4 could not name a single exercise while the protocols list ankle pumps, heel slides, quad sets and gait training. | this run, 03:14 | `engine._chunks`, fixed: 535 chunks from 7 sources -> 643 chunks from all 10, 10 exercise passages now reachable |
| R36 | The critic must read the claims the slide actually leans on, not the first ten. A number the slide shows that is missing from the evidence is rejected as unsupported even when the claim is verified. | this run, 03:16 | `engine._evidence_for`, fixed: evidence is chosen by matching the spec's numbers, then filled to 14 |
| R37 | A timeline window must carry a duration or a measured criterion, not a relative phrase. "بعد المرحلة الحادة" is not a window. | critic on s4, 03:18 | enforced at 03:20: `checks` code `spec.timeline_relative_window` plus a design-prompt rule. The model's next attempt was rejected by the new check, which is the gate working: s4 needs phase durations (0-2 weeks, 2-6 weeks) extracted from the protocol sources before it can pass |

## Gate status, 2026-12-11 03:18

| path | gate | notes |
|---|---|---|
| `render_engine.py` (engine path, TKA brief) | preflight pass, 0 issues, 12 slides | last built with `--force` at 03:09, before the s4 timeline gained named exercises |
| review gate (2-of-2) | refusing | 7 of 8 sections accepted. s2: needs a sourced picture (R34). s4: the timeline now names ankle pumps, heel slides, long-arc quads and ROM targets, but its windows are relative phrases instead of phase criteria (R37) |

## Update, 2026-12-11 03:51

| # | Rule | Source | Where it is enforced |
|---|---|---|---|
| R38 | A timeline's windows come from one protocol's own phase list, in order, taken from the source text by regex and quote-verified. The writer rounds windows to tidier numbers ("1-2 weeks" for the protocol's 1-3) and the critic rejects that as unsupported. | critic on s4, 03:44 | `engine.stage_phases` (deterministic extraction) + `engine.snap_windows`, applied after design and redesign |
| R39 | When the source set carries two protocols with different phase lists (Lahey 0-1 / 1-3 / 3-6 / 6-12 weeks, Sanford 0-3 / 3-6 / 6-9), the slide must name the protocol it follows. Otherwise the critic reads the divergence as an error in the slide. | critic on s4, 03:49 | open: add the protocol name to the timeline title or the source note |
| R40 | A section's bullets must not contradict its own visual. "Progression is not time-based" beside a dated timeline is the kind of internal contradiction the critic rejects. | critic on s4, 03:46 | `engine` redesign prompt, fixed |

## Gate status, 2026-12-11 03:51

| path | gate | notes |
|---|---|---|
| `render_engine.py` (engine path, TKA brief) | preflight pass, 0 issues, 12 slides | rebuilt 03:50 with `--force`; slide 6 now shows named exercises with sourced phase windows |
| review gate (2-of-2) | refusing | 7 of 8 sections accepted. s2 needs a sourced picture (R34). s4: the timeline is now correct and sourced, but it follows Lahey's phase list while the source set also carries Sanford's, and the slide does not say which (R39) |

## The deck that passed, 2026-12-11 03:56

| path | gate | notes |
|---|---|---|
| `render_engine.py` (engine path, TKA brief) | **passed, no `--force`** | review gate: 2-of-2 reviews, 0 sections rejected, 0 audit issues, deck verdict accept. Preflight: 0 issues, 12 slides. |

| # | Rule | Source | Where it is enforced |
|---|---|---|---|
| R41 | The deck verdict follows the merged sections. A first-round reject used to outlive the sections it rejected, so a clean rewrite could never clear the gate. | this run, 03:56 | `run.py` review2 merge, fixed |
| R42 | An image slide's source line runs under the text column only. Across the full width it collides with the picture's credit band at the foot of the image. | gate, slide 4, 03:53 | `render_engine.image_slide`, fixed |
| R43 | Three credit lines at 12pt need a 0.92in band and a 5.5in line measure, or the first line wraps and prints over the second. | visual check, slide 4, 03:53 | `deck_v2.side_image` + `render_engine.image_slide`, fixed |
| R44 | The image spec type needs a licence key; the key is metadata, not slide text, so it is excluded from the stray-Latin scan. | this run, 03:53 | `checks` `spec.image_no_key` + `visual_text` exclusion |

## English path, 2026-12-11 12:05

| # | Rule | Source | Where it is enforced |
|---|---|---|---|
| R45 | The output language belongs in the prompt's JSON example, not only in an instruction. An Arabic prompt whose example value is Arabic ("claim_ar": "حقيقة بالعربي") comes back Arabic even with a front-loaded English instruction; swapping the example value to English fixed it in one call. The same applies to the slide-design example. | this run, 12:00 | `engine._material_prompt`, fixed |
| R46 | The validator measures the share of the deck's own script and flips the stray-script rule with it, so Arabic in an English deck is the fault. | this run, 11:47 | `checks.script_share`, `spec.stray_arabic` |
| R47 | An English deck renders Arial and measures with Liberation Sans, which is metric-compatible with Arial. | this run, 11:47 | `deck_v2.use_latin_metrics`, called from `render_engine.build` |

State at 12:05: briefs/rcr_rehab.json (English, rotator cuff repair, 8 sections), sources_rcr (5 English sources), plan done in English, **material complete: 41 verified claims across 8 sections** (6/4/5/5/6/6/4/5). Design not yet run: a two-section design call exceeds the 110s tool cap, so the next run runs it one section per call.

## English path, 2026-12-11 19:27

| # | Rule | Source | Where it is enforced |
|---|---|---|---|
| R48 | Character budgets in the spec check scale with the deck's language (x1.35 for English). The budgets were set on Arabic slides; an English slide with the same content failed on length alone. | this run, 19:27 | `checks._cap`, applied to bullets, timeline fields |
| R49 | The design prompt has an English twin (`DESIGN_PROMPT_EN`) with English example values. With the Arabic prompt and an English postscript the model returned Arabic content; with the English prompt and English examples it returns English. | this run, 19:18 | `engine._design_prompt` picks by `brief.language` |
| R50 | Shapes the engine builds itself (verified-facts table, key-points list) take their titles from `_t(run, ar, en)`, not from a hardcoded Arabic string. | this run, 19:22 | `engine._t` |

Open at 19:27, English design of the RCR brief:
- `spec.bullet_short` fires on English bullets of two words. The English floor is a word count; English bullets are telegraphic and the floor should be characters, not words.
- `spec.stray_arabic` still fires on one field per attempt; the source has not been isolated yet.
- `spec.unsourced_number` on the retry: a number in the slide that is not in that section's claims.
- Cost: one section attempt is two design rounds, about 100 seconds, so the eight sections need roughly thirteen minutes of design before review starts.

State: plan and material complete (41 verified English claims), specs still empty.

## English deck that passed, 2026-12-11 21:00

| path | gate | notes |
|---|---|---|
| `render_engine.py` (engine path, RCR brief) | **passed, no `--force`** | review: two votes per section, s3 rejected twice on content and rebuilt, review2 accept with 0 blockers, audit 0. Preflight: 0 issues, 13 slides. |

| # | Rule | Source | Where it is enforced |
|---|---|---|---|
| R54 | The critic must read the whole speaker note, not its first 600-800 characters. A truncated note reads as an unfinished slide and rejects good work: s1 went from reject to 9/9/9/9 with the full note. | old agent, 20:34 | `engine._critic_one`: `_cut(notes, 1800)` at a sentence boundary, one section per call to stay under the free tier's 16k-character cap |
| R55 | A word wider than its box breaks mid-word in the render ("Immediatel / y"). Every value and column is sized from the measured width of its longest word, not from the box. | visual check, slide 5, 20:58 | `render_engine.wwidth` in `stats_body` and `table_body` + `preflight: WORD_BREAK` |
| R56 | A list of label+body blocks that does not fit the slide splits across slides by measurement, not by a fixed item count. Five takeaway blocks ran over the source line and cut the last item. | visual check, slide 8, 20:58 | `render_engine._paginate` + `preflight: BELOW_FLOOR` |
| R57 | An English phase timeline is two columns (phase and window, then allowed/avoid), not four: four narrow columns forced the table below the 20pt body floor and the deck was refused. | preflight refusals, 20:52-20:57 | `render_engine.section_slide`, English timeline branch |
