# Licenses in the driver collection

Read on December 24, 2026 from the six archives in [drivers.json](drivers.json). Counts are what [pack.py](pack.py) keeps.

| Files | License | May BrOS pass it on? | What goes with it |
| --- | --- | --- | --- |
| 305 PostScript printer files: Canon, Epson, Gestetner, HP, Kyocera, Lanier, NRG, Océ, Ricoh, Samsung, Savin, Utax | MIT, in each file | Yes | The notice in the file. The file is its own source. |
| 212 PostScript printer files: Brother, Océ, Oki, Sharp | GPL 2 or later, in each file | Yes | The notice in the file and `foomatic-db-ppds/COPYING`. The file is its own source. |
| 35 PostScript printer files: Lexmark | Lexmark’s own terms, in each file. They work like the 3-clause BSD license. | Yes | The notice in the file. Lexmark’s name can’t be used to promote BrOS. |
| The index of printer IDs, made from Foomatic’s database | GPL 2 or later | Yes | The `foomatic-db` archive (766,432 bytes) and pack.py |
| Gutenprint’s driver, filter, library, 9 modules and printer data | GPL 2 or later. Three small dot tables carry no notice and fall under the package’s `COPYING`. | Yes, with its source | Gutenprint 5.3.5’s source, Arch’s recipe and `gutenprint/COPYING` |
| HP’s filter, `hpcups` | GPL 2 as a whole, from BSD, GPL and JPEG Group code | Yes, with its source | HPLIP 3.26.6’s source without its ready-built programs, Arch’s recipe, `hplip/COPYING` and `hplip/NOTICE` |
| 513 HP printer files for that filter | None in the files. HP says all of HPLIP is under the GPL, MIT or BSD license, and all three allow this. Treat them as GPL 2, the strictest. | Yes, with its source | The same HPLIP source, which they’re generated from |
| brlaser’s filter, for 100 Brother printers | GPL 2 or later, in each of its 9 source files | Yes, with its source | brlaser 6.2.8’s source, BrOS’s recipe and `brlaser/COPYING` |
| 100 Brother printer files for that filter | Made from brlaser’s own list, which is under the same license. They carry no notice themselves. | Yes, with its source | The same source |
| Epson’s ESC/P-R filter and its library | GPL 2 or later. See “Epson’s source”. | Yes, with its source | ESC/P-R 1.8.10’s source, BrOS’s recipe, `epson-escpr/COPYING` and `epson-escpr/README` |
| 341 Epson printer files for that filter | GPL 2 or later, in each file | Yes | The notice in the file and Epson’s source |
| 278 more Epson printer files for that filter | GPL 2 or later. BrOS makes them from the 341 above. | Yes | The notice in the file, [epson.py](epson.py) and Epson’s source |
| Two PCL 6 printer files | GPL 2 or later. BrOS wrote them. | Yes | The notice in the file. The file is its own source. |
| The PCL 6 filter | MIT, like all of BrOS’s own code | Yes | The filter is its own source. |

## Left out

- **281 Epson ESC/P-R files.** They name Adobe as an owner too, and Adobe grants nothing in them. BrOS wrote its own for 278 of
  the printers. It used only their names and what the 341 free files say about similar models. PF-70, PF-71 and PF-81 stay out, because no free
  source names their photo size.
- **14 Epson files.** Epson grants the MIT license, but the file also names Adobe as an owner and Adobe grants nothing in it.
- **4 Samsung files** (ML-2570, ML-4550, ML-4555 and SCX-6x20). An older notice in the same file says it may not be passed on.
- **1 HP DesignJet 800 file.** A second owner allows unchanged copies only, and the file was changed.
- **HP’s plug-ins and firmware.** They’re proprietary. Only models that need neither are kept.
- **Gutenprint’s translations.** Nothing in BrOS could open them.

pack.py checks each PostScript file for a whole license sentence and leaves out any file that raises one of these doubts.

## Size and printers

| Collection | Adds to the package | Known printers |
| --- | ---: | ---: |
| Everything above | 2,344,358 bytes | 2,267 |
| Without brlaser, Epson and PCL 6 | 2,122,936 bytes | 1,501 |
| Foomatic only | 731,781 bytes | 562 |

The source that has to travel with a release is 41.8 MB for everything and 1.2 MB for Foomatic only.

## HP’s source

Read from HP’s own HPLIP 3.26.6 archive. Its checksum matches Arch’s recipe and SourceForge, and HP’s signature on it is good.

- **The filter’s code is free.** 115 files go into `hpcups`. 80 carry HP’s 3-clause BSD license, 6 carry GPL 2 or later and 3 come from
  the Independent JPEG Group, under its own free license. The other 26, mostly tables, say nothing and fall under HP’s copyright record.
- **HP’s archive isn’t clean.** It also holds 11 ready-built programs: two ImageProcessor libraries, eight printer plug-ins and `locatedriver`.
  Ten have no source and no license. None may go into anything BrOS publishes. [sources.py](sources.py) takes them out, names them in
  `SOURCE.md` and stops if it ever finds another. Debian takes out nine of them the same way.
- **The filter needs none of them.** Built from the trimmed archive, it printed the same bytes as the packaged one for a printer of each
  of the six languages the packed models use.

## Epson’s source

Epson’s download page refused a plain download, so this is Debian’s copy of the 1.8.10 archive. Its checksum is the one in Debian’s signed
package record, and that signature is good. No second distributor with a checksum for this version was found.

- **Epson puts the whole package under the GPL.** Its README says so, `COPYING` is GPL 2 and Epson owns every file.
- **Not every file repeats it.** 13 of the 48 source files say GPL 2 or later. 31, with all of the library among them, say only
  “All rights reserved”, and 4 say nothing. Debian passes the same files on under the GPL.

## Where the other archives come from

- **Gutenprint 5.3.5** has no signature. Fedora’s own SHA-512 for the archive matches ours, and so does Arch’s SHA-256. Debian has no 5.3.5.
- **brlaser 6.2.8** matches the checksum its project publishes, Arch’s user recipe and Debian’s signed package record.
