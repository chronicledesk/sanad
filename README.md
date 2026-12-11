---
title: Sanad
emoji: 📚
colorFrom: indigo
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
---

# Sanad (سند)

A platform for physical therapy students studying English curricula. One page
explained once, served to every student on the same book from Postgres; a
question box that accepts any file.

State lives in Postgres and nowhere else. The web service holds no disk state,
so a restart cannot take an explanation away, and "explained" is a row that
exists rather than a flag that claims one.

## What one student cannot see about another

The page explanation is shared on purpose: it is derived only from the licensed
textbook page and the prompt version, so every student on that book reads the
same row. Everything a student brings is his: his questions, the name of the
file he attached, and the answers he got. They are rows in `questions` keyed by
student, read back only through a query that filters on the student in the
session, and there is no route that takes a question id, so an id cannot be
guessed into another student's answer.

An attached file is read into text for that one request and never written to the
store. Only its name is kept, so the file's contents cannot leak through a
shared row even if the questions table were exposed.

`tests/isolation.py` proves it against a running host: two students, one asks
with an attachment carrying a marker string, the other asks to see it by every
route including guessed ids, then the whole database is swept for the marker.
