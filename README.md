```
   calm · desktop
   ink on paper, all the way down
```

The calm desktop for a Linux Mint Cinnamon laptop.
Cinnamon stays; what's left on it is quiet, still, and dressed in calm's ink and paper.

Part of the calm suite — it inherits calm's Constitution, identity, and voice (see [`CLAUDE.md`](./CLAUDE.md)).

## What it does

Two themes, calm-ink and calm-paper, rebuilt from Mint's own Mint-Y.
Atkinson Hyperlegible across the interface.
No animations, no badges, small quiet notification popups, nothing on the desktop but the wallpaper: calm's lamp, raised in plaster.
Nemo with less chrome, space to read any file as a calm page ([spec 005](./docs/specs/005-calm-preview.md)), and Firefox with AI blocked and calm-firefox's declutter.
A macOS-like layout: a slim top bar and a centred Plank Reloaded dock, both in ink or paper.
The menu button and the boot screen wear calm's desk light instead of Mint's logo.
Workspaces One, Two and Three, more when wanted, shown as small screens beside the menu; Super+number goes there and Super+Shift+number sends a window.
Windows tile into even thirds with gTile (Super+G, then 2, or the grid button on the top bar), with an 8 px gap between them.
A small Still Vessel icon on the top bar shows Claude Code, Antigravity and Codex limits, confirmed outages, and active local sessions ([spec 004](./docs/specs/004-calm-ai.md)).
Grok shows there too, as its weekly usage only ([spec 007](./docs/specs/007-grok.md)).
CPU, memory, network and battery show live beside the clock, in the manner of iStat Menus, with one menu for the detail ([spec 006](./docs/specs/006-live-stats.md)).

The decision behind it: [`docs/specs/001-calm-desktop.md`](./docs/specs/001-calm-desktop.md).

## Depends on

- **[calm-firefox](https://github.com/therealshakil/calm-firefox)** holds everything about Firefox:
  prefs (`user.js`) and stylesheets (`chrome/`).
  It's its own repo because it serves any Firefox, on any OS.
  `apply.sh` clones it into `~/Projects/calm-firefox` if missing, pulls it if present, and links it into the profile.
  A Firefox change goes there; the wiring stays here.
- **[calm-wallpapers](https://github.com/therealshakil/calm-wallpapers)** holds the wallpapers.
  The current pair is [In the plaster](https://github.com/therealshakil/calm-wallpapers/blob/main/docs/specs/desk-light/002-in-the-plaster.md), day and night.
  `apply.sh` clones it into `~/Projects/calm-wallpapers` if missing and pulls it if present;
  `calm-mode.py` names the pair in use, so changing it is two lines there.

## Use

The dock needs Plank Reloaded, installed once from its official repository:

```sh
sudo sh /home/shakil/Projects/calm-desktop/install-plank.sh
```

The tiling button needs xdotool, also installed once:

```sh
pkexec apt install -y xdotool
```

The boot screen needs your password, once:

```sh
pkexec sh /home/shakil/Projects/calm-desktop/boot-screen.sh
```

Then run this once, and again after a Mint upgrade or a reinstall:

```sh
sh /home/shakil/Projects/calm-desktop/apply.sh
```

Then restart Firefox so it reads its calm prefs.
Ladybird, if installed, is calmed through its own settings; it is skipped while open.

Light, mixed, or dark: click the sun-and-moon switch on the top bar.
Mixed is paper apps under an ink top bar and dock; calm-ink is the default.
The apps half carries the wallpaper (the plaster pair, day or night), icons, and apps' colour scheme;
the desktop half carries the top bar and the dock.
The Themes window works too, and each half follows its own setting.
Or switch from a terminal:

```sh
python3 -I /home/shakil/Projects/calm-desktop/calm-mode.py mixed
```

## Undo

Every Cinnamon setting goes back with one line:

```sh
dconf load /org/cinnamon/ < /home/shakil/Projects/calm-desktop/docs/cinnamon-before-2026-11-25.dconf
```

Timeshift also takes a snapshot every evening, so nothing here is out of reach.
