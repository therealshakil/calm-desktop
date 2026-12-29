# Spec 006 — Live stats on the top bar

**Status:** locked — Shakil locked on 2026-12-29, after the Constitution steward's report · **Date:** 2026-12-29 · **Scope:** this laptop

Four small applets in the manner of iStat Menus:
CPU, memory, network and battery.
A live ink graph in the bar,
and the detail one click away.

## Why

Shakil used iStat Menus on a Mac for over ten years and reads this kind of bar without thinking.
This laptop is a T480s with limited power and a worn battery,
so knowing what is using it up is a daily need.
On 2026-12-29 the battery held 38% of its original charge after 1,492 cycles,
and at 21 W a half charge was worth about half an hour.
Mint's battery menu says none of that.

## In the bar

![The bar and the four menus, in calm-ink and calm-paper](./006-live-stats.png)

A drawing, not a screenshot; most of its readings are invented.

Left to right, in panel ink, no colour:

| Applet | Mark | Changes |
| --- | --- | --- |
| CPU | 36 px graph, last 54 seconds | every 3 seconds |
| Memory | 14 px pie, ink is what's in use | every 3 seconds |
| Network | 36 px graph, down above the line, up below | every 3 seconds |
| Battery | small battery and time left, `1:42` | when UPower reports, about every 30 seconds |

CPU, memory and network sit at the start of the bar's right side.
Battery takes the place of Mint's.

On battery the figure is time left.
While charging, the battery mark carries a small bolt and the figure is time until full.
Full, or plugged in and holding, it's the mark alone.

Each update is one plain redraw.
Nothing slides, fades or blinks.
The network graph scales to its own recent peak, with a floor of 100 KB/s so a quiet line looks quiet.

## In the menus

Each opens on click, about 300 px wide, in the type and spacing of calm-ai's menu.
App lists show five rows at most.
While a menu is open its figures update every 3 seconds, in place; rows don't resize the menu.

- **CPU:** usage now, one short bar per core, temperature, fan speed,
  time slowed by heat since startup, busiest apps.
- **Memory:** in use, swap in use, and one plain line on pressure:
  `Memory isn't slowing anything down` or `Apps waited on memory 4% of the last minute`.
  Then the apps using most.
- **Network:** down and up now, totals since startup, busiest apps.
- **Battery:** charge, watts, time left (`Full in 0:50` while charging, `Plugged in, full` when done), charge over the last 12 hours,
  health (`holds 38% of its original charge · 1,492 cycles`), busiest apps by CPU.
  Below a rule, everything Mint's applet does today:
  screen and keyboard brightness, power mode, Bluetooth device batteries, Power Settings.
  Scrolling on it still changes brightness.

## How it's built

| Path | Role |
| --- | --- |
| `applet/calm-cpu@calm-desktop/` and `calm-memory`, `calm-network`, `calm-battery` | one thin applet each, so any one can be moved or removed alone |
| `applet/calm-stats/` | shared drawing, reading and styles, linked into each |
| `calm-stats.py` | the app lists, Python stdlib; runs only while a menu is open |
| `calm-battery.py` | puts our battery applet where Mint's sits; `--mint` puts Mint's back |
| `apply.sh` | three `calm-applet.py` lines and one `calm-battery.py` line |

- **Bar readings** come from `/proc/stat`, `/proc/meminfo`, `/proc/pressure/memory` and `/proc/net/dev`,
  read asynchronously.
- **Battery** comes from UPower over D-Bus, history included. Nothing is polled or stored.
- **Temperature, fan and heat** are read only while the CPU menu is open;
  the fan alone takes 0.7 ms, more than everything in the bar together.
- **App lists** come from one helper, started when a menu opens and stopped when it closes.
  Network use per app comes from `ss`, without root.
- **At rest:** updates stop while the screen is locked.

## Cost

A monitor on a slow laptop has to cost nearly nothing.

- Measured on 2026-12-29: 0.24 ms to read the four bar files, 0.03 ms to draw one graph.
- Not yet measured: what Cinnamon spends putting the redrawn graphs on screen.
- **Budget:** the four applets add at most 1% of one core with menus closed.
  Measured before and after on the live desktop.
  Over budget, the 3 seconds becomes 5; still over, the applets come off the bar.

## Honest limits

- Waiting on disk isn't counted as CPU use.
  On this laptop Linux reported 28% waiting while the disk was busy 11% of the time.
- Per-app network use covers TCP connections in Shakil's own apps.
  The rest, such as QUIC video and system services, shows as one `Everything else` row.
- Linux gives no watts per app, so the battery menu says busiest, not hungriest.
- Time left is worked out from the last five minutes' use, so it settles instead of jumping.
  For the first minute after unplugging it shows the percentage.

## Sad paths

- **A reading is missing:** its row is left out. If a whole source fails, the mark goes to dim ink.
- **The helper fails:** the menu shows everything but the app list, with `App list unavailable` in dim ink.
- **No battery reading:** the applet shows brightness and power mode alone.
- **Battery low:** the time left goes bold under 15 minutes. No red, no blinking.
  Mint's own low-battery notice comes from its settings service, not the applet, so it stays.
- **Our battery applet breaks:** `calm-battery.py --mint` puts Mint's back.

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
   What is reused: calm-ai's pie, palette and menu styles, `calm-applet.py`, UPower's own history.
3. **Native:** `/proc`, UPower, `ss` and Python stdlib. No new packages.

## Scoped exception

calm's stillness and spec 004's `zero ticking` rule don't fit a live graph.
Shakil chose live graphs over still icons on 2026-12-29.
`CLAUDE.md` records it as:
`live CPU, memory and network marks on the top bar, and figures in their open menus and the battery's, redrawn every 3 seconds without animation (spec 006)`.
It covers those and nothing else.
It knowingly applies with animations turned off, as they are on this laptop:
that setting stops movement between states, and these marks have none, only a new state.

## Undo

Right-click CPU, memory or network, then Remove.
For battery, run `calm-battery.py --mint` instead;
Remove alone would leave the bar with no battery or brightness control.

## Constitution Check

1. **Serves:** I (a glance answers it), VI (ink only, no red, no alerts),
   VII (reads only, apart from the controls Mint already had),
   IX (no new packages, a stated cost budget), X (nothing stored, nothing sent).
2. **Violates:** the ban on looping motion, in part: marks and open menus that redraw every 3 seconds.
   Held as the scoped exception above.
3. **Subtracts:** Mint's battery applet. Leaves out disk, GPU, weather, history, alerts and settings.
4. **Calm:** no animation at any time, reduced motion covered by name in the exception, updates stop while locked,
   charging, full and on-battery states specified,
   and missing readings, a failed helper, low battery and a broken applet each have a quiet state.
