# Spec 002 — Tiling in thirds

**Status:** locked — Shakil confirmed on 2026-11-27 ("yes"); amended the same day after the Constitution steward's report ("approved") · **Date:** 2026-11-27 · **Scope:** this laptop

**Changed since:** on 2026-12-27 Shakil asked for auto-tiled thirds, when asked rather than by itself. See "Auto tile 1/3 and 2/3".
Later that day: three columns too, and `5` always giving 1/3 and 2/3, however many windows are open.
Then the sides swapped: the window you're in takes the 1/3 on the left.

Put any window into a third, or two thirds, of the screen from the keyboard.
Cinnamon snaps to halves and quarters on its own, but not to thirds.

## The setup

| Part | Choice |
| --- | --- |
| Tool | gTile (`gTile@shuairan`), a Cinnamon extension from Cinnamon Spices |
| Shortcut | Super+G opens the grid; Escape closes it |
| Button | a grid icon on the top bar (`calm-tile@calm-desktop`) does the same as Super+G, through `xdotool` (apt) |
| Layout | layout 2 is "Thirds": three even columns, one row |
| Keys in the grid | arrows move, Shift+arrow widens to two thirds, Enter places |
| Auto tile | `5` (1/3 and 2/3) or `6` (three columns) in the grid, or their buttons, tile the open windows at once |
| Gap | 8 px, even between windows and at the screen edges; none when maximised |
| Motion | gTile's animation off, like the rest of the desktop |

### Auto tile 1/3 and 2/3

The window you're in takes one third, on the left.
All the others share the two thirds on the right, stacked in the top-to-bottom order they already have.
To change which one is on the left, go to another window and press `5` again.
A window on its own is left as it is.

It covers the workspace and screen you're on, and leaves minimised windows alone.
The Screenshot tool never takes a place, in this or in three columns.
Windows stay put until you ask again.

### Auto tile three columns

Always three columns, and every open window gets a place.
Up to three windows take a third each, from the left.
Past three, they stack evenly within the columns, starting from the right: four windows go 1, 1, 2 and five go 1, 2, 2.
They keep the left-to-right order they already have, so pressing it again changes nothing.

## How it's built

`tiling.py` installs gTile from Spices if it's missing.
It sets the Thirds layout and turns gTile on.
Cinnamon writes gTile's settings back while it runs, so the script edits them with gTile switched off.

gTile has no gap setting and no thirds in its auto-tiling, so `gtile-gap-patch.py` adds them to its code.
It also fixes a fault in gTile's clicks.
gTile acted as the mouse went down and hid its grid, so the button never let go of the pointer, and the next click ran that same button again wherever it landed.
Its auto-tile buttons and grid squares now act once the click is finished.
And it carries a fix for a memory leak: gTile left an old copy of itself running after every monitor change.
That fix is [a pull request to gTile](https://github.com/linuxmint/cinnamon-spices-extensions/pull/1185), not merged yet; once gTile ships it, ours steps aside.
Each goes in whole or not at all, and it does nothing if they're already there as written.
When our own code changes, it starts again from gTile's untouched original.
After patching, it switches gTile off and on so they take effect without a logout.
A systemd user watcher (`systemd/gtile-gap-patch.path`) runs it whenever an update replaces gTile, and once at login.
If an update reshapes gTile past patching, a quiet notification says so once for that version, and tiling carries on without whichever is missing.

## Considered

- Cinnamon's own snapping: halves and quarters only.
- A tiling window manager (i3 and the like): powerful, but it changes how every window behaves.
- A script per third on its own key: fewer keys to learn, but a fresh tool to keep.

## Constitution Check

1. **Serves:** I (a key, a glance, done), IX (Cinnamon stays; no new desktop).
2. **Violates:** none, though it isn't small. Two outside additions, chosen by Shakil: gTile (GPL, from Cinnamon's own Spices site, fetched unpinned with no checksum, as Cinnamon itself does) and xdotool (Ubuntu's archive). Four pieces of our own to keep: `tiling.py`, a ~310-line patcher that edits gTile's code, a systemd path and service pair, and the `calm-tile` applet. The patcher is the largest moving part; it undoes by switching the watcher off.
3. **Subtracts:** dragging and resizing windows by hand.
4. **Calm:** no motion, gTile's animation off; a failed patch is a quiet note, never an alarm.
