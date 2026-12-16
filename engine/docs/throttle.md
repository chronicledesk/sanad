# What a deck costs on the free route

Measured on the Arabic brief (meniscus rehab, 8 sections, 12-slide plan) on 2026-12-14.

## The rate
The free route answers one reply per 45 seconds per IP, and caps a day at 100 replies per IP.
A request that arrives sooner returns HTTP 402 with `Retry after Ns`.

## Measured on this run
- 79 logged call attempts, 21 of them successful replies, 53 throttled 402s.
- 183.7 seconds of actual model time across those 21 replies. The waiting is the cost, not the thinking.
- Wall clock from brief to the last review vote: about 55 minutes, and the deck was not built yet.

## What a finished deck needs
Replies needed for one 12-slide deck with 8 sections:
- plan 1, sources 0 (fetched, not generated), claims 8-16 (some sections need a second pass),
- design 8-16, review 16 (two votes each), rewrites up to 16 at two per section, decide/assemble 0.
So roughly 50-65 replies when things go well, 90+ when the critic pushes back.

## The number to give him
At one reply per 45 seconds, the floor is 45 s x 60 replies = 45 minutes of pure waiting, and a
realistic run is 1.5 to 2.5 hours. A single deck also uses 60-80 of the 100 daily replies, so the
free route serves one deck per day per IP, with no headroom for a retry the same day.

Paid tier is the only way this serves a real student at volume. That is a decision for him, not
something to solve in the engine.

## Update, 2026-12-15
The free route now enforces "one reply every 45 seconds" per network, and it counts the first
call of a process too. Practical consequence for the entry point: with `AE_MIN_INTERVAL=46`,
one `make.py` invocation inside a 95-second window advances roughly one or two stages, so a
fresh 8-section Arabic brief needs on the order of ten to fifteen invocations (about two hours
of wall clock) before it reaches assemble. That is the number to quote for a real student run.
Lowering AE_MIN_INTERVAL does not help: the route answers 402 and the adapter's short retries
just burn the window.

## Open issue, 2026-12-15 12:45
Three `make.py` invocations with `AE_MIN_INTERVAL=46`, each given 112 seconds, produced no output
and no state file for a fresh brief. A bare two-call probe at 50-second spacing succeeds twice in
a row, so the route itself is fine. That points at the brief stage making more provider calls than
the window allows, or at the process spending its window on a call before `brief_from_text`.
Next step is to time `brief_from_text` call by call (wrap `providers.call` and print stage plus
elapsed) and count how many calls that one stage needs. Until that number is known, do not read a
silent invocation as a broken engine.
