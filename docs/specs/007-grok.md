# Spec 007 — Grok usage on the top bar

**Status:** locked 2026-12-30, narrowed 2027-01-01 at Shakil's request · **Scope:** this laptop

The Still Vessel notices Grok and shows how much of its weekly allowance is left.
That is all calm-desktop does for Grok.

The first version also tracked Grok's sessions, marked its outages and changed the shared guards.
Those changes reached into Claude Code, so they were cut.

Spec 004 stays the applet's law.

## What it does

- **Detection:** `grok` is on `PATH` or at `~/.local/bin/grok`, and `~/.grok/` exists.
- **Usage:** `grok usage --json`, only while a `grok` process of this user is running.
  The call takes about 12 seconds and gets 25.
- **The row:** the weekly pie only. Low, paused and refilled read as in spec 004.

## Quiet paths

- **Grok is missing:** the row hides.
- **Grok is closed:** the last figure stays, with its age.
- **The call fails:** dim `unavailable`, and the last figure stays.

## Not this

- No Grok hooks, sessions or status feed.
- Nothing added to `~/.claude/settings.json` for Grok.
- No reading of Grok credential files.

## Honest limits

- Grok can read Claude Code's settings by itself and run the hooks it finds there.
  The guards among them don't recognise its payloads, so treat a Grok session as unguarded.

## Undo

Remove Grok from `calm-ai.py`, its test and the empty line in the applet.

## Constitution Check

1. **Serves:** I (one more row in a glance), IX (no new package, and nothing runs for Grok while it is closed).
2. **Violates:** none.
3. **Subtracts:** session tracking, the outage feed and the guard changes.
4. **Calm:** steady, low, unavailable and hidden states follow spec 004.
