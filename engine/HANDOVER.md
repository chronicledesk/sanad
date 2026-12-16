# Assignment engine — handover

A multi-stage pipeline that takes an assignment brief and produces a presentation deck,
with a gate that can refuse to emit a file. Built for Kareem (PT student, PTR 314).

## What is here

| path | what it is |
|---|---|
| `run.py` | the stage runner: `plan, material, specifics, phases, design, review1, rewrite, review2, assemble` |
| `engine.py` | stages, prompts, claim verification, critic, the spec checks' input |
| `render_engine.py` | the renderer: every block placed by measured line count, then gated |
| `preflight.py` | the deck gate (type floor, collisions, overflow, image credit, source line, bidi, dead space) |
| `checks.py` | the content gate (claims, plan, slide specs), language-aware since 2026-12-11 |
| `deck_v2.py` | the deck primitives (Arabic and Latin metrics) |
| `qa/` | fixtures for the gate: `gate_test.py` 7/7, `image_test.py` 2/2, `shape_test.py` 4/4 |
| `RULES.md` | every rule the gates enforce, with its source (critic finding, user instruction, run) |
| `briefs/` | `tka_rehab.json` (Arabic, delivered), `rcr_rehab.json` (English, in progress) |
| `sources_tka/`, `sources_rcr/` | fetched sources with manifests |
| `assets/images.json` | licence records for every picture the renderer may place |
| `out/state-<brief>.json` | per-brief pipeline state: plan, claims, specs, review verdict |

## How to run it

    python3 run.py --brief briefs/rcr_rehab.json --sources sources_rcr --stage plan
    python3 run.py --brief briefs/rcr_rehab.json --sources sources_rcr --stage material
    AE_ONLY=s3 python3 run.py --brief briefs/rcr_rehab.json --sources sources_rcr --stage design
    python3 run.py --brief briefs/rcr_rehab.json --sources sources_rcr --stage review1 --slice a
    python3 run.py --brief briefs/rcr_rehab.json --sources sources_rcr --stage review1 --slice b
    python3 run.py --brief briefs/rcr_rehab.json --sources sources_rcr --stage rewrite
    python3 run.py --brief briefs/rcr_rehab.json --sources sources_rcr --stage review2
    python3 run.py --brief briefs/rcr_rehab.json --sources sources_rcr --stage assemble   # refuses unless the review gate passed

One design section per command: a section takes 55-105s and long calls get cut off.
State is saved per stage, so a cut-off call can simply be re-run.

The LLM is the keyless free tier: one reply per ~45s per IP, and it caps per day.
`providers.py` owns the pacing and the fallbacks.

## Where the two decks stand

- `out/tka-rehab-ar.pptx` — Arabic, 12 slides, **passed its own gate with no --force**
  (2-of-2 critic reviews accept, 0 audit issues, preflight 0). Delivered 2026-12-11 03:56.
- `briefs/rcr_rehab.json` — English, rotator cuff repair, 8 sections. Plan and material
  are done (41 verified claims); design is accepted for s1 and s2; s3 onward are missing.

## What is open

1. Design s3-s8 for the English brief. s3 ("Rehabilitation Phases") fails its spec check on
   timeline windows: the model writes relative phrases ("after the acute phase") and R37
   requires a duration or a measured criterion. `engine.stage_phases` can extract phase
   windows from the protocol text by regex, but on `sources_rcr` it returned duplicated
   windows (I and II both week 4-6), so `snap_windows` could not order them. Fix the
   extractor's de-duplication, or give the design prompt the durations explicitly.
2. Then review1 a/b, rewrite, review2, and `--stage assemble` with no `--force`.
3. Render every slide, look at all of them, then send the deck and a contact sheet.

## Pushing this repo

This tree was committed locally (`git init`, one commit, 166 files). It has **no remote and
no credentials**: the sandbox has no `gh` login, no SSH key and no token, and the Instinct
GitHub integration is not connected. To publish it, from a machine with credentials:

    cd assignment-engine
    git remote add origin git@github.com:chronicledesk/<repo>.git
    git push -u origin HEAD

Nothing in this repo touches the live site. The site and its page-generation path were
explicitly out of scope.

## Status, 2026-12-11 21:00 (English path complete)

- `out/rcr-rehab-en.pptx` — English, rotator cuff repair, **13 slides, passed its own gate with no
  `--force`**. Review: two votes per section, s3 rejected twice on content and rebuilt, review2
  accept with 0 blockers, audit 0. Preflight: 0 issues. PDF and per-slide PNGs in `out/qa/`.
- The Arabic TKA deck is unchanged and still the earlier reference: `out/tka-rehab-ar.pptx`.
- The critic needs one section per call on the free tier: a two-section payload with full notes
  exceeds the provider's 16k-character cap (HTTP 413) and every retry burns the command window.
- `AE_SECTIONS=s1,s2 AE_PART=a1 python3 run.py ... --stage review1 --slice a` reviews a chosen pair
  and saves the result under its own part name; the parts are merged by hand into `verdict1`.
- Rules added this session: R51-R57 in `RULES.md`.
- The tree is published at github.com/chronicledesk/assignment-engine (private). Push with the
  deploy key at `~/.ssh/chronicledesk_deploy`:
  `GIT_SSH_COMMAND="ssh -i ~/.ssh/chronicledesk_deploy" git push git@github.com:chronicledesk/assignment-engine.git HEAD:refs/heads/main`
  (the workspace git remote itself is managed and cannot be repointed).
