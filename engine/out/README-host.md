The packaged engine reads two files relative to its root at import time:
sources/manifest.json (shipped) and out/state.json (a development artefact that was
not shipped, read by deck_v2.py at module level). deck_v2's only reader of it is the
hardcoded demo builder content(), which the brief-driven pipeline does not call, so an
empty object is enough for the import to succeed. This is a host-side shim, not pipeline
state: nothing on the new run path reads it.
