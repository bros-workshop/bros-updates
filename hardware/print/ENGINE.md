# BrOS's print engine

A driverless printer, which is nearly every printer sold since about 2015, says what it accepts and takes
finished pages over the network or USB. BrOS now does that talking itself, in [core/pin/engine](../../core/pin/engine).

One small process starts when a job starts, sends the pages, stays until the paper is out and exits.
It runs as the `cups` account with no system rights. Nothing listens and nothing waits between jobs.

## What it does

| Step | File | What happens |
| --- | --- | --- |
| Find | `mdns.py` | Asks the local network for printers and looks up their `.local` names. Sends only when asked. |
| Ask | `ipp.py` | Reads what the printer accepts. Speaks IPP 2.0, 1.1 and encrypted IPP. Every question has one time limit. |
| Choose | `job.py` | Sends PDF first, then Apple Raster (what phones send), then PWG Raster. Moves on if a printer can’t read one. |
| Draw | `pages.py` | Poppler draws in a locked box and this file packs the pages. |
| Follow | `job.py` | Reports paper, jams, trays, ink and sign-ins in Hardware’s plain words. |

Pages that may have left are never sent twice. The printer never learns the document’s name or who printed it. It sees “BrOS”.

## What it replaces

- `ipptool` for asking printers about themselves.
- CUPS’s `ipp` program for sending pages.
- The raster filters for drawing them.
- `ippfind` and Avahi for finding printers. Avahi gets a turn only when nobody answers.

If the engine breaks before any page has left, CUPS’s own renderer and sender print the job as before.
A printer that answers in a way the engine can’t follow is asked again with `ipptool`.
An Undo can take the engine away and leave CUPS’s side in place. Printing then goes through CUPS’s own renderer until
the next update brings the engine back.

## What stays from CUPS, and why

- **The queue.** Firefox, LibreOffice and every other app already print to it. It wakes for a job and leaves after 30 seconds.
- **The option list.** `lpadmin -m everywhere` still turns a printer’s answers into the choices apps show.
- **Page layout.** `pdftopdf` handles page ranges, several pages per sheet and fitting to the paper.
- **Old USB printers.** They keep CUPS’s USB program and the filters their drivers need.

## Order of the pieces

1. **Driverless printers.** Done here.
2. **The packed drivers.** [pack.py](pack.py) builds them. They add 2.3 MB and set up 2,267 known printers. [LICENSES.md](LICENSES.md) says what each group allows.
   Their source has to ship with them, and `sources.py` puts it there. brlaser and Epson’s ESC/P-R came on December 24, 2026.
3. **Laser printers with no PostScript, over USB.** Done. All 64 that name nothing better speak PCL 6, which CUPS can’t write, so
   [rastertopclxl.py](rastertopclxl.py) does. An unlisted laser goes by the languages in its own ID: PostScript, then PCL 6, then PCL 5e
   with CUPS’s own description. 84 Xerox Phasers print through the first of these. Label printers wait: the 22 known ones are Brother
   P-touch printers, and CUPS ships nothing for them.
4. **BrOS’s own descriptions for more Epsons.** Done for 278 in [epson.py](epson.py). It copies nothing from Epson’s unclear files. A
   printer gets the papers, qualities and settings that every similar older Epson has, so some can do more than BrOS offers:
   two-sided printing on most, trays, and borderless paper on the tank and office lines.
5. **Retire Avahi and its root helper** once the finder has worked on real Wi-Fi.
6. **Lay out pages here.** That drops five packages, about 2 MB.
7. **Replace the CUPS queue** last. It’s the biggest part (5.5 MB) and works well.

## The next drivers

Read on December 24, 2026 from each project’s source and Debian’s build of it. “Adds” counts USB printers that nothing
else packed then could set up. Some of them also print driverless, which their USB ID doesn’t say.

| Driver | License | Adds | Packed size | Source to carry | What it needs |
| --- | --- | ---: | ---: | ---: | --- |
| Epson ESC/P-R 1.8.10 | GPL | 671 | 286 KB | 5.8 MB | Packed for the 327 that are clear. 281 have a description that also names Adobe and grants nothing. BrOS wrote its own for 278 of those. Foomatic lists the other 63 without a USB ID in Epson’s files. |
| brlaser 6.2.8 | GPL 2 or later | 92 | 18 KB | 29 KB | Packed. It showed that CUPS’s page renderer printed white on black, so BrOS ships [a fixed one](README.md#the-page-renderer). |
| foo2zjs, May 2020 | GPL 2 or later | 48 | 102 KB | 588 KB | A BrOS wrapper, because its own one needs Ghostscript. 9 HP LaserJets also need HP’s closed firmware each time they’re switched on. |
| SpliX 2.0.1 | GPL 2 | 6 | 33 KB | 284 KB | USB IDs. It names 84 models and no IDs. |

## How it was checked

CUPS’s own pretend printer ran on this PC with no network, once per page format. Each document went through
the old path and the engine, and CUPS’s own library read back what the printer received. Page count, paper size,
direction and all four margins matched within a hundredth of an inch. That covered Letter, A4, landscape, mixed pages, a photo,
two-sided and two copies.

| Three text pages at 600 dpi | Old path | Engine |
| --- | ---: | ---: |
| Black and white, PWG Raster | 6.5 s, 8.0 MB | 3.2 s, 2.8 MB |
| Color, Apple Raster | 7.8 s, 12.3 MB | 3.1 s, 5.6 MB |

The packed drivers were checked the same way on December 24, 2026. Each of the 278 Epsons ran a drawn page through Epson’s own filter in its
box, and the bytes were read back and drawn. So were text, photo, landscape, mixed and two-sided pages in PCL 6, and text in PCL 5e. With the
[repaired renderer](README.md#the-page-renderer), ink landed within a hundredth of an inch of the document and black was solid.
No real printer has printed any of them yet. The Epsons’ 360 dots per inch come from Epson’s library, which counts on them in every printer.

[test_print_engine.py](../test/test_print_engine.py) keeps the parts a person would meet: paper out, a printer that’s off,
a dropped connection, a sign-in, cancel from either side and a printer that can’t read its first format.
