# Spec 006 — Live stats on the top bar

**Status:** locked — Shakil locked on 2026-12-29, after the Constitution steward's report · **Date:** 2026-12-29 · **Scope:** this laptop

**Amended 2026-12-29:** Shakil asked for one unified applet in place of four, once the four were on the bar.
The four menus became one, and their app lists became one table.

One applet in the manner of iStat Menus:
CPU, memory, network and battery.
Live ink marks in the bar,
and the detail one click away.

## Why

Shakil used iStat Menus on a Mac for over ten years and reads this kind of bar without thinking.
This laptop is a T480s with limited power and a worn battery,
so knowing what is using it up is a daily need.
On 2026-12-29 the battery held 38% of its original charge after 1,492 cycles,
and at 21 W a half charge was worth about half an hour.
Mint's battery menu says none of that.

## In the bar

One applet beside the clock, where Mint's battery applet sat.
Left to right, in panel ink, no colour:

| Mark | What it is | Changes |
| --- | --- | --- |
| CPU | 36 px graph, last 54 seconds | every 3 seconds |
| Memory | 15 px pie, ink is what's in use | every 3 seconds |
| Network | 36 px graph, down above the line, up below | every 3 seconds |
| Battery | Mint's battery icon and time left, `1:42` | when UPower reports, about every 30 seconds |

On battery the figure is time left.
While charging, the icon carries a small bolt and the figure is time until full.
Full, or plugged in and holding, it's the icon alone.

Each update is one plain redraw.
Nothing slides, fades or blinks.
Each half of the network graph scales to its own recent peak, with a floor of 100 KB/s so a quiet line looks quiet.

## In the menu

Opens on click, about 376 px wide and 735 px tall, in the type and spacing of calm-ai's menu.
Top to bottom:

- **CPU:** use now, its graph, one bar per core, then temperature, fan speed and time slowed by heat since startup.
- **Memory:** in use, its pie, then pressure in words and swap:
  `Not slowing anything down` or `Apps waited on it 4% of the last minute`.
- **Network:** down now, its graph, then up now and totals since startup.
- **Battery:** time left (`Full in 0:50` while charging, `Plugged in, full` when done),
  charge over the last 12 hours, then charge, watts and health
  (`holds 38% of its original charge · 1,492 cycles`).
- **Busiest apps:** one table, with CPU, memory and network side by side.
  Six apps, ranked by their biggest share of any one of the three, then `Everything else`.
  CPU is a share of the whole processor, so the column adds up to the figure at the top.
- **Mint's own controls:** screen and keyboard brightness, power mode, Bluetooth device batteries, Power Settings.
  Scrolling on the applet still changes brightness.

While the menu is open its figures update every 3 seconds, in place; the table keeps its size.

## How it's built

| Path | Role |
| --- | --- |
| `applet/calm-stats@calm-desktop/applet.js` | extends Mint's battery applet, so its controls are Mint's code, not a copy; adds the marks and the detail |
| `applet/calm-stats@calm-desktop/readings.js` | the sums and the words, plain functions the tests can run |
| `calm-stats.py` | the app table and the sensors, Python stdlib; runs only while the menu is open |
| `calm-stats-bar.py` | puts the applet where Mint's battery sits; `--mint` puts Mint's back |
| `tests/test_calm_stats.py` | tests for all of the above but the drawing |

- **Bar readings** come from `/proc/stat`, `/proc/meminfo`, `/proc/pressure/memory` and `/proc/net/dev`,
  read asynchronously.
- **Battery** comes from UPower over D-Bus, history included. Nothing is polled or stored.
- **Temperature, fan and heat** are read only while the menu is open;
  the fan alone takes 0.7 ms, more than everything in the bar together.
- **The app table** comes from one helper, started when the menu opens and stopped when it closes.
  Network use per app comes from `ss`, without root.
- **At rest:** updates stop while the screen is locked.

## Cost

A monitor on a slow laptop has to cost nearly nothing.

- Measured on 2026-12-29: 0.24 ms to read the four bar files, 0.03 ms to draw one graph.
- **Budget:** at most 1% of one core with the menu closed.
- Measured live the same day: about 0.4%, 0.31% in Cinnamon and 0.05% in Xorg.
  The applet was run 30 times faster and compared with resting, four times over, to stand clear of other activity.
- If it ever goes over, the 3 seconds becomes 5; still over, it comes off the bar.

## Honest limits

- Waiting on disk isn't counted as CPU use.
  On this laptop Linux reported 28% waiting while the disk was busy 11% of the time.
- Per-app network use covers TCP connections in Shakil's own apps.
  The rest, such as QUIC video and system services, shows in the `Everything else` row.
- Linux gives no watts per app, so the table says busiest, not hungriest.
- Time left is worked out from the last five minutes' use, so it settles instead of jumping.
  For the first minute after unplugging it shows the percentage.

## Sad paths

- **A sensor is missing:** it's left out of the line. If a bar reading fails, the marks go to dim ink.
- **The helper fails:** the menu shows everything else, with `App list unavailable` in the table.
- **No battery reading:** Mint's applet falls back to brightness; the marks stay.
- **Battery low:** the time left goes bold under 15 minutes. No red, no blinking.
  Mint's own low-battery notice comes from its settings service, not the applet, so it stays.
- **The applet breaks:** `calm-stats-bar.py --mint` puts Mint's back.

## Not this

- No disk, GPU or weather. The disk is 39% full, and Linux gives little detail on this GPU.
- No history kept, no alerts, no quit buttons, no settings page.
- No tuning of power or heat limits. The applets show; they don't change anything
  beyond the brightness and power mode Mint's applet already offers.

## Subtraction Ladder

1. **Necessity:** a ten-year habit, and a battery that needs watching.
2. **Reuse:** four of Cinnamon's ready-made applets came close.
   Multi-Core System Monitor (updated 2026-12-23) graphs CPU, memory, network and battery health,
   but its README describes tooltips and coloured graphs, with no app lists.
   Sensors Monitor covers temperature and fan in a 75 KB applet.
   Power Consumption Display shows watts alone, last updated 2025-10-09.
   Battery Applet with Monitoring (BAMS) shows percentage and alerts.
   All four together would still leave no app lists and four different looks.
   What is reused: Mint's battery applet, calm-ai's palette and type, UPower's own history.
3. **Native:** `/proc`, UPower, `ss` and Python stdlib. No new packages.

## Scoped exception

calm's stillness and spec 004's `zero ticking` rule don't fit a live graph.
Shakil chose live graphs over still icons on 2026-12-29.
`CLAUDE.md` records it as:
`live CPU, memory and network marks on the top bar, and figures in their open menu, redrawn every 3 seconds without animation (spec 006)`.
It covers those and nothing else.
It knowingly applies with animations turned off, as they are on this laptop:
that setting stops movement between states, and these marks have none, only a new state.

## Undo

`calm-stats-bar.py --mint` puts Mint's battery applet back in the same place.
Right-click and Remove alone would leave the bar with no battery or brightness control.

## Constitution Check

1. **Serves:** I (a glance answers it), VI (ink only, no red, no alerts),
   VII (reads only, apart from the controls Mint already had),
   IX (no new packages, a stated cost budget), X (nothing stored, nothing sent).
2. **Violates:** the ban on looping motion, in part: marks and an open menu that redraw every 3 seconds.
   Held as the scoped exception above.
3. **Subtracts:** Mint's battery applet. Leaves out disk, GPU, weather, history, alerts and settings.
4. **Calm:** no animation at any time, reduced motion covered by name in the exception, updates stop while locked,
   charging, full and on-battery states specified,
   and missing readings, a failed helper, low battery and a broken applet each have a quiet state.
