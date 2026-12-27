# Spec 005 — Calm previews

**Status:** locked — Shakil locked on 2026-12-27, after the Constitution steward's report · **Date:** 2026-12-27 · **Scope:** this laptop

**Changed since:** on 2026-12-27 Shakil asked for the formats in the Downloads folder, one at a time,
as visual as possible, with more lines where they're needed, "with restraint",
and for folders to open the way archives do. See "More formats".

Press space on a file in Nemo and read it, straight away, as a calm page.
Press space again and it's gone.

## Why

Nemo's own previewer appears to quit each time it closes,
so every preview begins with a start of about 1.3 seconds.
Arrow keys don't move it along,
and code arrives in a dark window with colours that aren't calm's.
macOS Quick Look is the feel to match:
instant, light on its feet, and good to read.

## How it behaves

| Key | What happens |
| --- | --- |
| Space | opens the preview, or closes it |
| Arrows | move through Nemo's list; the preview follows |
| Escape | closes it |
| Enter | opens the file in its app, and closes the preview |
| Wheel or touchpad | scrolls the page |

- **Nemo keeps the keyboard.**
  The preview never takes focus,
  so arrows follow Nemo's own order and stop at the ends of the list.
- **One window.**
  It opens centred over Nemo, stays off the taskbar,
  and keeps its size as files change.
- **It leaves with Nemo.**
  Changing folder or closing that Nemo window closes the preview.
- **No motion.**
  It appears and disappears; nothing fades or slides.

## How it looks

- **Paper or ink**, following the desktop's Applications theme.
- **Markdown** as a finished page:
  Atkinson Hyperlegible for reading, Yrsa for headings, a comfortable line length.
  It starts from the stylesheet already made for the Mac, `qlmarkdown-calm-ink`,
  without its ruled lines under headings, its clay links, or its system-font stand-ins.
  Links are underlined ink.
- **The faces:** Yrsa isn't installed on this laptop, so the page brings it along from calm's `calm-fonts.css`.
  Atkinson Hyperlegible and IBM Plex Mono are installed, and used from there:
  calm's file has one weight of Plex, and code told apart by weight needs two.
- **Code and JSON** in IBM Plex Mono with quiet line numbers.
  Told apart by weight and dim ink, not colour, as on the Mac.
- **Images** fitted to the window on plain paper.
- **PDFs** as page images drawn by `pdftocairo`, which is already installed.
  First page, then the rest by scrolling. A later step, see below.
- **Anything else** gets a small card: name, kind, size, date.

### More formats

| Format | What it shows |
| --- | --- |
| E-books (`.epub`) | the cover, title, author and blurb, then the opening pages |
| Archives (`.zip`, `.cbz`, `.tar` and its compressed kinds) | a contact sheet: pictures, the covers of comics, books and PDFs, small papers of text; then every name and size |
| Folders | the same contact sheet and list, nearest files first; hidden files stay hidden |
| Email (`.eml`) | subject, people and date, then the message with the pictures it carries |
| Fonts | two large letters, a line at four sizes, then the characters, in the script the font was made for |
| Packages (`.deb`) | icon, version, description, and the files it would install |
| Torrents | the files it would bring, and their sizes |

They're read in memory with limits, and nothing is unpacked to disk.
Other people's HTML keeps only its words, plain structure and the pictures it carries.
A zip under another name is still opened as a zip.
A folder is looked through for 0.3 seconds at most, and links to other folders aren't followed.
When there's more than that, it says "More than" and the number it found.

## Architecture

Six pieces, in `calm-desktop`:

| Path | Job |
| --- | --- |
| `preview/calm-preview.py` | Answers as `org.nemo.Preview`; one hidden, warm GTK 3 window holding a WebKitGTK page |
| `preview/formats.py` | Books, archives, folders, email, fonts, packages and torrents, with Python's own library and tools already installed |
| `preview/calm-preview.css` | The look, built on calm's tokens |
| `preview/calm-preview-nemo.py` | Small Nemo extension: passes on selection changes, Escape and Enter, only while a preview is open |
| `preview/org.nemo.Preview.service` | Tells the desktop to start ours instead of Nemo's |
| `autostart/calm-preview.desktop` | Starts it at login, the way `calm-mode` does |

- It starts at login and stays running.
  If it ever stops, the next space starts it again.
- `apply.sh` links the pieces in. Nemo itself isn't patched.
- Pygments does the highlighting and markdown-it does the Markdown.
  Both are already installed, as are GTK, WebKitGTK and Nemo's Python support.
- GTK 3, not 4, because GTK 4 dropped the X11 controls for focus, position and taskbar.

## Safety

A preview only reads.
Scripts are off, the network is blocked, and links don't open.
HTML files show as source.
Raw HTML inside Markdown shows as text,
and a remote image shows its description instead.
Nothing about what was previewed is kept.

## Budgets

- **Speed:** space to a readable page within 150 ms typically, and 250 ms at worst,
  for text up to 100 KB once running. Measured over 20 opens.
- **Memory:** under 300 MB at rest, counted without double-counting shared memory.
- **At rest:** no timers, no polling, no processor use.
- **Size:** no fixed number since 2026-12-27; more where a format needs it, with restraint. About 1,230 lines now.
- **Other formats:** the first screen within about half a second; the rest follows.

Rendering alone took 60 to 115 ms in an offscreen test, so the speed budget is a fair stretch.
The memory figure is a target; the test process was larger, but carried extra parts.

## When things don't go well

- **Large file:** highlighting stops at 256 KB and text at 1 MB,
  with a quiet line at the end: "This is the first part of the file."
- **Unreadable or missing file:** the card, with "This one can't be opened from here."
- **Can't be drawn**, such as a damaged image or a locked PDF: the same card and words.
- **Empty file:** the card, with "Nothing in here yet."
- **Text that's really binary:** the card.
- **Several files selected:** the preview shows the first.
- **Arrow held down:** only the file you land on is drawn.

## Build order

1. **Prove the arrow keys**, as a throwaway test.
   Nemo has a selection signal inside its own process, but reading it from an extension is untested.
   If that fails, try the accessibility bus, as Periscope does.
   If both fail, stop and come back to this spec.
2. **Code, JSON, Markdown and images**, with the card for the rest.
   Try it by hand first; it takes over space only once these work and the budgets are met.
3. **PDFs.**

## What it doesn't do

- No sound or video previews yet.
  Nemo's previewer has viewers for these, so this is a real loss: they get the card.
- No editing, searching, or copying from the preview.
- No settings window.

## Subtraction Ladder

1. **Necessity:** a lived need, asked for on 2026-12-27.
2. **Reuse:** nemo-preview was slow to start and has no selection following;
   [Periscope](https://github.com/zissou1983/periscope) (MIT) also exits on close and lists plain text only;
   Sushi is made for Nautilus.
   We borrow Periscope's approach to selection if it's needed, with credit.
3. **Already here:** every tool in the build order is installed; the faces come from calm's `calm-fonts.css`.

## Undo

Remove the three links that `apply.sh` makes (the extension, the service and the autostart entry),
stop calm-preview, and restart Nemo.
nemo-preview is still installed, and answers again.

## Research

`calm-preview`, 2026-12-27, in the private `skill-research` reports.

## Settled at the lock

- **Code is ink only**, told apart by weight.
- **Sound, video and fonts get the card** for now. (Fonts were added later the same day.)

## Constitution Check

1. **Serves:** I (look and leave), IV (sad paths stay gentle), VI (no motion, no alarm),
   VII (only reads), X (local, nothing kept), XI (calm's own faces and page).
2. **Violates:** none. The steward found no breakage on 2026-12-27;
   its five smaller findings are answered in this draft.
3. **Subtracts:** the wait on every preview, the dark window, a settings screen;
   leaves out sound, video and editing.
4. **Calm:** paper and ink both covered; no motion at all, so reduced motion is met;
   large, empty, missing, binary and undrawable files specified above.
