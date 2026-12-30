# Spec 004 — Calm AI status applet

**Status:** locked — Shakil locked on 2026-12-19 ("locked") after the Constitution steward's report · **Date:** 2026-12-19 · **Scope:** this laptop

**Changed since:** on 2026-12-27 Shakil approved refreshing usage while any `agy` is running, not only the shared server
(off by default, so the reading had stood still since 21 December),
and hook entries in the shape `agy` accepts.
On 2026-12-30 Shakil approved a run-out line in the popover (see Visual design),
and Codex as the third tool, now that it's in daily use here.
Where this spec says "two" or names only `claude` and `agy`, read Codex in as well.

A quiet top-bar icon on Mint Cinnamon showing personal limits,
service health,
and active local sessions for Claude Code, Antigravity and Codex.
Monochrome ink on paper,
zero colour accents,
and nothing that nags.

## Why

Hitting a rolling 5-hour cap cold,
running into a silent provider outage,
or forgetting a background agent session breaks flow.
Checking dashboards or running `/usage` across separate CLIs turns into a small attention tax.
Today this laptop runs Claude Code (`claude`) and Antigravity (`agy`),
each with different windows,
status feeds,
and hooks.

## Architecture (split-cadence thin applet)

Keep Cinnamon's compositor process strictly presentation-only.
Follow the split already proven in `calm-desktop` (`calm-mode@calm-desktop` + `calm-mode.py` + `systemd --user`).

### Files touched

| Path | Role | Runtime / link |
| --- | --- | --- |
| `applet/calm-ai@calm-desktop/` | 16 px top-bar Cairo mark and native `St.Label`/`St.BoxLayout` popover; watches `$XDG_RUNTIME_DIR/calm-ai/` via `Gio.FileMonitor` | Symlinked into `~/.local/share/cinnamon/applets/calm-ai@calm-desktop` plus panel entry; zero HTTP, zero blocking I/O |
| `calm-ai.py` | Collector for `claude` and `agy`; writes atomic `$XDG_RUNTIME_DIR/calm-ai/state.json` | Python 3 stdlib, zero third-party deps |
| `calm-ai-hook.py` | ~20 ms session-state writer; writes PID-guarded `$XDG_RUNTIME_DIR/calm-ai/sessions/*.json` | Python 3 stdlib, exits `0` silently on malformed `stdin` |
| `calm-ai-setup.py` | Idempotent installer for host hook blocks and passive `statusline.py` tee | Python 3 stdlib |
| `systemd/calm-ai-status.{timer,service}` | Slow 7 minute public outage check (plus `agy usage` only while `agy` is running) | Symlinked into `~/.config/systemd/user/` |
| `~/.claude/settings.json` | Claude Code hook entries (`SessionStart`, `UserPromptSubmit`, `Notification`, `PermissionRequest`, `Stop`, `SessionEnd`) pointing to `calm-ai-hook.py` | Existing host config |
| `~/.claude/statusline.py` | Passive tee writing `rate_limits` to `$XDG_STATE_HOME/calm-ai/claude-limits.json` on active turns | Existing host script |
| `codex-setup.py` | Wires Codex: these hooks, the two guards, the skills and a quiet terminal | Python 3 stdlib |
| `~/.codex/hooks.json` | Codex hook entries (`SessionStart`, `UserPromptSubmit`, `PermissionRequest`, `Stop`, `Interrupt`, `SessionEnd`) ending in `codex`, since Codex sends Claude Code's field names; each waits for trust in `/hooks` | Existing host config |
| `~/.gemini/config/hooks.json` | `calm-ai` hook entries (`PreInvocation`, `Stop`, as flat lists; one wrong entry makes `agy` reject the whole file) pointing to `calm-ai-hook.py` | Existing host config |

### Three honest cadences

1. **Instant (hooks, zero network, zero battery).**
   Claude Code and Antigravity hooks write per-session JSON files into `$XDG_RUNTIME_DIR/calm-ai/sessions/`.
   Each record stores its PID so crashed or killed terminals self-prune cleanly instead of leaving ghost sessions.
   `~/.claude/statusline.py` tees `rate_limits` (`five_hour` and `seven_day` percentages and `resets_at`) into `$XDG_STATE_HOME/calm-ai/claude-limits.json` on every active turn.
2. **Slow background timer (7 minutes, cheap public HTTP only).**
   Polls unauthenticated public status JSON only for detected tools,
   using `ETag` / `If-None-Match` (`status.claude.com`) and `Last-Modified` (`status.cloud.google.com` and Google Workspace `appsstatus`) conditional requests.
   Cold payload total is ~90 KB gzipped and ~0 KB on HTTP 304.
   Calls `agy usage --json` (4.5 to 6.4 s, in the background) on the timer only while an `agy` process is running,
   read from `/proc`. With no `agy` open, it stays asleep.
3. **Scoped `agy` refresh and lazy popover open.**
   `Stop`-hook quota refresh runs strictly on `agy` hooks (never Claude hooks) and only while `agy` is running;
   when asleep, it leaves the cached figure and shows its last-known age.
   Opening the popover renders the cached `state.json` immediately with zero spinner and zero manual Refresh button.
   If `agy` is running and cache is over 2 minutes stale (or `agy` has never been fetched yet, single-flight locked),
   `applet.js` spawns one async refresh via `Gio.Subprocess`.

## Supported tools on this laptop

Check presence with `shutil.which` (and `~/.local/bin/<tool>` for minimal `systemd --user` `PATH`) and local config so either tool hides quietly if removed or signed out.
No speculative registry or unused future-CLI code (Article VIII, Amendment 8).

| Tool | Detection | Personal limits | Outage status | Active sessions |
| --- | --- | --- | --- | --- |
| Claude Code | `claude` present and `~/.claude/` exists | Passive `statusline.py` tee (`rate_limits` 5h and 7d, official since v2.1.80); zero OAuth reads, zero 429s | `status.claude.com/api/v2/summary.json` (929 B gzip, `ETag`) | Claude lifecycle hooks, PID-checked |
| Antigravity (`agy`) | `agy` present and signed in | Official `agy usage --json` (1,863 B, 4.5 to 6.4 s; run only while `agy` is running, or once if unseeded) | `status.cloud.google.com/incidents.json` (53 KB gzip, `Last-Modified`, `Vertex Gemini API`) plus `www.google.com/appsstatus/dashboard/incidents.json` (35 KB gzip, `Last-Modified`, consumer/Workspace `Gemini`) | `~/.gemini/config/hooks.json`, PID-checked; busy only, since `agy` has no hook for waiting |
| Codex | `~/.codex/auth.json` exists (never opened; `codex` lives under nvm, outside the timer's `PATH`) | The newest `rate_limits` in its own session logs, `~/.codex/sessions/`; no network, no token, and no conversation text kept | `status.openai.com/api/v2/summary.json` (`Codex API` and `CLI` only; no `ETag`, so a small full fetch) | `~/.codex/hooks.json`, PID-checked |

### Honest limits and failure handling

- **Why unofficial Claude OAuth polling is excluded.**
  Anthropic's Consumer ToS bars third-party widgets from extracting or reusing `~/.claude/.credentials.json` OAuth tokens outside official Claude clients.
  In addition, `/api/oauth/usage` aggressively returns HTTP 429.
  Passive `statusline.py` is server-authoritative, official, and ToS-safe.
- **Claude Code post-reset blindness.**
  Passive `statusline.py` cannot see turns burned only on `claude.ai` web while Claude Code is closed.
  When `now > resets_at` with no newer turn,
  the row prints `reset · next turn` in dim ink rather than faking `100%`.
  Antigravity's cached reading follows the same rule once its window's reset time passes.
  Age appears beside the tool name only when stale (`6h ago`, threshold > 30 minutes).
- **Codex between turns.**
  Its logs change only when it works on this laptop,
  so use elsewhere shows after the next local turn, and the age line says how old the figure is.
  Only the 5-hour and weekly windows are shown; any other length is left out.
  Some sessions run through a shared background process,
  so a terminal killed while waiting for approval can stay listed until Codex ends the session, about 30 minutes.
- **Local failures vs confirmed outages.**
  A failed `agy usage --json` call (timeout, expired sign-in, or CLI error) shows dim ink (`unavailable` in the popover, last-known or `Offline` on the bar),
  never the `Outage` mark.
  Only confirmed incidents from `status.claude.com`, `status.openai.com`, `status.cloud.google.com`, or Google Workspace `appsstatus` trigger the `Outage` mark.
- **Unreadable state and malformed hooks (sad paths).**
  If `state.json` is missing or corrupt JSON,
  `applet.js` catches the error quietly and renders the empty/offline popover state without throwing in Cinnamon.
  If hook `stdin` is malformed, truncated, or missing fields,
  `calm-ai-hook.py` absorbs the error and exits `0` silently so Claude Code and `agy` are never blocked (Article IV).

## Visual design and calm states

- **Top-bar mark (Still Vessel, chosen 2026-12-19).**
  A 16 px single-ink stoneware tea bowl stored under `applet/calm-ai@calm-desktop/icons/` and painted via Cairo (`St.DrawingArea`) so it follows `calm-ink` and `calm-paper` immediately.
  - `Steady` (healthy headroom, idle, busy, or waiting): half-full vessel in panel ink (`#26231E` or `#ECE6D8` thinned ~4%).
  - `Low / paused` (remaining `<= 15%` or paused): thin meniscus above the foot in panel ink (`#26231E` or `#ECE6D8`).
  - `Outage` (confirmed provider incident): empty bowl with one centered orb in panel ink (`#26231E` or `#ECE6D8`).
  - `Offline / empty / local unavailable`: empty bowl in dim ink (`#6B6456` or `#9A9080`).
  - Precedence when triggers overlap: `Outage > Low / paused > Steady > Offline`.
- **Popover anatomy (280 px grid, 312 px with padding: a compact grid of pies).**
  Amended 2026-12-21, Shakil approved ("build it"):
  in daily use the bare `82% · 04:40` did not read at a glance (used or left? what happens at 04:40?),
  so each limit became a small picture.
  `5-hour` and `Weekly` head two columns, once.
  Each tool is one row: name and meta, then one 26 px Cairo pie per window.
  The ink slice is what's left, filling clockwise from 12 like a clock.
  (A time-left mark on the rim was tried and dropped on 2026-12-21: at 26 px it read as a handle, not a mark.)
  Beside each pie, the percentage and the refill clock.
  Low reads bold, paused is an empty rim, and a window that refilled since the last reading is a dim full disc marked `full again · next turn`.
  An extra Antigravity pool, when touched, takes its own row.
  Amended 2026-12-30, Shakil approved: when a window would run out before it refills,
  one more dim line sits under the refill clock, `out ~14:20`, or `out ~Thu` on another day.
  Otherwise nothing shows, and the bar mark never changes for it.
  The 5-hour forecast uses the pace since the window opened;
  the weekly one uses the last 24 hours, or the average so far until a day of readings is saved.
  Times round up to ten minutes, and nothing shows in the first tenth of a window.
  The collector keeps about a day of weekly readings in `$XDG_STATE_HOME/calm-ai/history.json`, on this laptop only.
  Sessions keep the rule below, with a filled dot for waiting and a hollow one for busy.
  The collector adds `window`, `pool`, `rem`, `reset` and `state` to each row; `label`, `val` and `tone` stay for `--print`.
  Native `St.Label` and `St.BoxLayout` actors in Atkinson Hyperlegible,
  matching Mint Cinnamon's native popup menus.
  Three sizes (13 px tool name and figures, 12 px headers, clocks and meta) and two weights (regular and bold).
  `outage` meta and low/paused values use bold panel ink with zero colour accents.
  Zero bars,
  zero SVG dividers,
  zero header (`Your AI`),
  zero footer note,
  zero `steady` labels,
  zero untouched `100%` pools,
  and zero fresh timestamps.
  Silence means steady.
  `14 px` of whitespace separates providers (10 px block plus 4 px row);
  one `1 px` rule appears only when active sessions exist (project name left, `<tool> · <state>` right, no `"Active sessions"` heading).
  Waiting sessions appear in panel ink inside the popover only, keeping the top bar quiet.
- **Zero motion.**
  Zero transitions or animations in `applet.js` and `stylesheet.css` (matching `apply.sh`'s `enable-animations false`),
  zero manual Refresh button,
  zero ticking seconds,
  zero notification badges.

## Subtraction Ladder

1. **Necessity.**
   Real lived need across two active CLIs, confirmed live during design.
2. **Reuse.**
   Checked `claude-usage@mtwebster` (Claude-only, traffic-light bar text, unofficial `/api/oauth/usage`) and CodexBar Linux (Qt6 + compiled core, no `agy`).
   Reuses `calm-desktop`'s own `applet.js` + Python stdlib + `systemd --user` pattern,
   native `St.Label`/`St.BoxLayout` menu widgets,
   `~/.claude/statusline.py`,
   `agy usage --json`,
   and existing hook files.
3. **Stdlib / native.**
   Python 3 standard library and Cinnamon native GJS (`St.DrawingArea` for the 16 px bar mark only, `Gio.FileMonitor`, `Gio.Subprocess`).
   Zero external packages.

## Constitution Check

1. **Serves:** I (glanceable, finite, no manual-refresh treadmill),
   II (defends rest: waiting sessions keep the bar steady),
   IV (remaining headroom, no guilt or debt framing; malformed hooks absorbed silently),
   VI (monochrome ink on paper, zero colour accents, local errors kept dim, zero badges or motion),
   VIII (supports only `claude`, `agy` and `codex`; zero speculative registry),
   IX (stdlib Python + thin GJS with native menu widgets, zero new deps, `agy usage` only while `agy` is running),
   X (local-only state, no OAuth scraping, no telemetry),
   XI (hand-built Still Vessel mark and clock-face pies, quiet intentional typography, no templated chrome).
2. **Violates:** none.
   Checked against all eleven Articles and Banned patterns.
3. **Subtracts:** cuts colour accents, bars, SVG dividers, repeated window labels (headed once), header, footer, steady labels, untouched 100% pools, fresh timestamps, and speculative future-CLI code;
   declines Qt6/CodexBar, unofficial OAuth polling, and waking `agy` when none is open.
4. **Calm:** six states specified in both `calm-paper` and `calm-ink` (`Now`, `Steady` with waiting session kept ink, `Outage`, `Post-reset`, `Offline`, `Empty`) plus sad paths for corrupt/missing `state.json` and malformed hook `stdin`;
   zero transitions or animations in `applet.js` and `stylesheet.css` (matching Cinnamon's `enable-animations false`);
   complete undo removes the applet panel entry and `~/.local/share/cinnamon/applets/calm-ai@calm-desktop` symlink,
   disables and removes the two `~/.config/systemd/user/calm-ai-status.*` symlinks,
   removes the `calm-ai` hook blocks in `~/.claude/settings.json`, `~/.gemini/config/hooks.json` and `~/.codex/hooks.json`,
   reverts the tee lines in `~/.claude/statusline.py`,
   and deletes `$XDG_RUNTIME_DIR/calm-ai` and `$XDG_STATE_HOME/calm-ai`.
