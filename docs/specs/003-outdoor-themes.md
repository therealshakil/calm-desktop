# Spec 003 — Outdoor themes

**Status:** draft proposal, waiting on a sun test and your lock · **Date:** 2026-11-29 · **Scope:** this laptop

Two more themes for working outside.
calm-day for bright sun, calm-dusk for shade and evening.
Same ink, same paper, same clay, set further apart.

## Why

calm-paper reads too soft outdoors.
Reflected light lands on ink and paper alike,
so every contrast slides toward 1:1,
and no ink can beat the ceiling of (1 + R) / R.
The words start high enough to survive.
What vanishes first is everything in between: borders, captions, the selected row.

Estimated effective contrast, with reflected light R as a share of the screen's white
(sun ≈ 0.3 on a matte panel, shade ≈ 0.1; estimates, not measurements):

| Part | paper, sun | day, sun | ink, shade | dusk, shade |
| --- | --- | --- | --- | --- |
| Words | 4.0 | 4.2 | 8.2 | 9.7 |
| Captions | 2.9 | 3.7 | 3.5 | 6.3 |
| Lines | 1.4 | 2.6 | 1.1 | 1.9 |
| Selected row | 1.2 | 3.7 | 1.0 | 1.5 |
| Clay | 2.6 | 3.3 | 5.7 | 6.7 |

Dark-on-light stays the right polarity in bright light
([Buchner, Mayr & Brandt 2009](https://madoc.bib.uni-mannheim.de/26118/);
[Dobres et al. 2017](https://pubmed.ncbi.nlm.nih.gov/28166901/)).
Glare lifts the black level and flattens contrast
([NIST, daylight readability](https://www.nist.gov/node/756926)).
Outdoor UI guidance favours fewer low-contrast mid-tones and heavier strokes
([Qt, design for the conditions of use](https://www.qt.io/software-insights/embedded-ux-design-principles-design-for-the-conditions-of-use)).

The preview and the council's read:
[Outdoor themes](https://claude.ai/artifact/GEx7NGFRbNeQXE7NmSmWkz).

## The themes

calm-day is calm-paper with its mid-tones pulled toward ink.
Text goes to full ink (Mint-Y draws it at 87%, insensitive at 50%; the day build raises both).
The selected row inverts, paper on ink, so it can't wash out.
Clay deepens to `8A3F16`.

calm-dusk is calm-ink with its greys lifted.
Ground a shade deeper, bone-white a shade brighter, lines and captions raised.
Clay lifts to `F4C49E`.

Draft ramps for `build-themes.py`, to be tuned by the sun test:

```python
DAY = [(0.00, "0B0907"), (0.19, "1A1713"), (0.45, "3F3A31"), (0.70, "5E574A"), (0.80, "80786A"),
       (0.88, "BDB39F"), (0.93, "E6DFD0"), (0.97, "F7F4EC"), (1.00, "FFFDF8")]
DUSK = [(0.00, "0B0907"), (0.09, "14110E"), (0.125, "1B1814"), (0.18, "2A251F"), (0.22, "3A342A"),
        (0.45, "7A7262"), (0.65, "BDB4A2"), (0.86, "E8E1D2"), (1.00, "FAF6EC")]
```

## How it's built

Two more entries in `THEMES`, `CLAY` and `NOTE_COLOURS`.
Generated like paper and ink, never hand-edited.
calm-day takes calm-mono-light icons, calm-dusk takes calm-mono-dark.
calm-mode.py gains `day` and `dusk`; the applet reaches them in one tap, no menu to read.
Wallpaper, dock and login screen follow as they do now.

## Set aside

- A heavier interface weight: only Regular and Bold are installed, and Bold is coarse. Try it in the sun test, not by default.
- More text scale: already at 1.2.
- A mode flag on calm-paper instead of a theme: the theme pipeline already does this with one ramp, and a flag is a second mechanism.

## Open

- The sun test: apply calm-day outdoors for ten minutes, screen at full brightness, and judge the borders and selected rows, not the words. Values lock after that.
- Dusk was the council's weakest case. Shade is easy, and light polarity holds even there. It stays because you asked for the pair. If calm-ink copes in the evening, dusk's lifted greys might belong in calm-ink itself.
- R ≈ 0.3 is assumed, not measured on this panel.
- Whether calm-mode's `toggle` should know about day and dusk, or leave them to the applet.

## Constitution Check

1. **Serves:** I (glanceable outdoors too), VI (no alarm colour; hierarchy by weight and inversion, not hue), the ND-readability floor.
2. **Violates:** none. No new deps; two ramps in an existing generator.
3. **Subtracts:** no new mechanism, no new colours, no font change; dusk could later fold back into calm-ink.
4. **Calm:** every switch undoes in one tap; the themes rebuild from Mint-Y like the others.
