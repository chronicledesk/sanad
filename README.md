# Sanad (سند)

A platform for physical therapy students studying English curricula. One page
explained once, served to every student on the same book from Postgres; a
question box that accepts any file; agents that fail independently.

State lives in Postgres and nowhere else. The web service holds no disk state,
so a restart cannot take an explanation away, and "explained" is a row that
exists rather than a flag that claims one.
