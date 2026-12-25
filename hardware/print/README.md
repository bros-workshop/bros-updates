# Local printing

The factory and offline builder both read core/component.json. Leave sealed historical inventories alone.
For the fixed generation, obtain the signed Arch extra archives named in stock.json from the November 26
2026 snapshot and authenticate each against the distribution keyring before staging. Keep the corresponding
source, packaging recipes and license notices with the release. The source links identify packaging inputs,
not a substitute for distributing corresponding source.

Run tools/testguard run --write-dir OUTPUT python3 -IB hardware/print/check.py INPUT OUTPUT with absolute
paths to a read-only input directory and an empty output directory. This rebuilds twice, checks the pinned
hashes and walks the actual libalpm file lists in a disposable root. packages.json maps each stock addition
to the payload for the signed generation. Use the original Arch signature for python-pycups. The other seven
are one-for-one house replacements, with no install script or backup entry. Their membership requires stock
additions in the profile before applying house_rows. Include payloads, source pins and rebuilt databases
through the release operator. The updater accepts only known outgoing stock records alongside their replacements.

The core root hook supplies units and policy. Nothing enables cups.service, cups.path, cups-browsed or
ipp-usb.service. The Unix socket wakes CUPS, and the device rule starts the USB bridge on attachment.
The printer search service (bros-printer-search) runs as root to start and stop Avahi. It has no capabilities,
network or devices, and can write nowhere.
ipp-usb runs as root too. Its limits leave it USB devices, /var/ipp-usb, /var/log/ipp-usb and connections from this
PC. They act on files, sockets and system calls, never on which USB commands a printer is sent. They were tried with a
make-believe printer (dummy_hcd and FunctionFS): plugging in twice, a 20 MB job, both kinds of reset, and usblp handing over.
The configured scheduler idle timeout is 30 seconds after scheduler cleanup. Libraries and filters have no independent processes.
USB device memory depends on the attached devices. A sleeping scheduler and detached USB have no userspace
processes. Check actual service state and listeners after installation and after the last job.

## Shipping in 12.3

12.3 ships the eight packages without the offline driver pack. Driverless printing covers network and
IPP USB printers, and CUPS's generic PostScript description covers legacy USB printers that speak it.
[printing-overlay.json](printing-overlay.json) holds what the release manifest needs: the eight
`additions`, their signed `additional_packages` rows with Arch archive locators, and the seven
`house_packages` rows with complete source and build records. Membership changes, so add the
additions to the candidate manifest and rebuild the full matrix, then run the stager's `house` step
with each receipt and `--attach-sources`. The eight source archives, 24,826,907 bytes in all, travel
as release attachments pinned in `core/update/publish-assets.json`, outside the update pack. The
packages add 10,209,372 bytes to the pack. Don't apply the older printer deferral patch.

## Corresponding source

[sources.py](sources.py) builds one source archive per package from the local source store
(`recipe-NAME/recipe-NAME-TAG.tar.gz` and `source-NAME/FILE`). Each archive holds the Arch recipe,
the upstream files it names, the BrOS repack tool for the `bros-` packages, `SOURCE.md` and
`SHA256SUMS`. Every upstream file must match the recipe's checksum. For each `bros-` package it also
writes the house build receipt that `core/tools/fixed-release-stage.py house --house-package` reads.
`plan` lists what is still missing without writing anything.

```sh
python3 -IB hardware/print/sources.py plan "$STORE"
python3 -IB hardware/print/sources.py assemble "$STORE" "$PACKAGES" "$OUTPUT" --reproduced
```

Use `--reproduced` only after check.py rebuilt the same packages twice. The archives travel in the
release commit, so measure the pack budget with them included.

## Package notices

The [stock package list](stock.json) identifies the Arch Linux builds, hashes and packaging recipes.
The [BrOS repackaging tool](build.py) keeps upstream binaries and notices, moves service and
configuration templates aside and supplies the replacements under `bros-` names. The Python
bindings stay in their original package. The table lists the base package metadata and the
notice paths in these builds. The paths under `/usr/share/licenses/` use the upstream names.

| Upstream package | Arch version | Declared terms and notices |
| --- | --- | --- |
| CUPS | `2:2.4.20-1` | Apache 2.0 with LLVM exception, BSD 3-Clause, Zlib and BSD 2-Clause. See `cups/LICENSE` and `cups/NOTICE`. |
| cups-filters | `2.0.1-3` | Apache 2.0 with LLVM exception. See `cups-filters/COPYING` and `cups-filters/NOTICE`. |
| ipp-usb | `0.9.34-2` | BSD 2-Clause. See `ipp-usb/LICENSE`. |
| libpaper | `2.2.8-1` | LGPL 2.0 or later, LGPL 2.1 or later, GPL 3.0 or later, MIT, FSFAP and `LicenseRef-Public-Domain`. See `libpaper/COPYING`, `COPYING-GPL-3` and `COPYING-MIT` in that directory. |
| libcupsfilters | `2.2.1.r108.g3bf18925-1` | Apache 2.0 with LLVM exception. See `libcupsfilters/COPYING` and `libcupsfilters/NOTICE`. |
| libppd | `2.1.1-2` | Apache 2.0 with LLVM exception. See `libppd/COPYING` and `libppd/NOTICE`. |
| PDFio | `1.6.6-1` | Apache 2.0 with LLVM exception. See `pdfio/LICENSE` and `pdfio/NOTICE`. |
| python-pycups | `2.0.4-5` | GPL 2.0 or later. See `/usr/lib/python3.14/site-packages/pycups-2.0.4.dist-info/licenses/COPYING`. |

When included, the offline pack travels inside `bros-cups-filters`. Its [four inputs](drivers.json)
are Foomatic DB and Foomatic DB PPDs (both `3:20260904-1`), Gutenprint `5.3.5-1` and HP HPLIP
`2:3.26.6-2`. The [pack builder](pack.py) retains each package’s `COPYING` under
`/usr/share/bros-print/pack/usr/share/licenses/` in the `foomatic-db`, `foomatic-db-ppds`,
`gutenprint` and `hplip` directories. The installed `/usr/share/bros-print/pack/sources.json`
lists their hashes, project links and package license fields.

Keep the notices inside each printer description when extracting or repacking it. Foomatic
explicitly points to those comments for individual terms. HPLIP directs readers to the source
file headers and lists separate terms for proprietary plug-ins. The offline pack excludes those
plug-ins. Review the selected HP files and `LicenseRef-hplip` against the matching source before
distribution. Keep the corresponding source, recipes and notices with each released binary.

## Optional official USB driver

Hardware offers HP HPLIP 3.26.6 for the exact HP DeskJet 1510, 2540, 2600, 2700, 3630 and 3700 series
IEEE 1284 IDs. All six list plugin=0 and fw-download=False. A click fetches the pinned 23,770,908-byte
Arch Linux Archive package. Only the requesting user opens the archive. The root helper checks both
extracted hashes and the connected device again before adding a private queue. An existing setup remains
available. Removal requires no unfinished jobs and checks the queue URI against the original. The wrapper
accepts raster on standard input only, refuses any account except cups and uses bubblewrap with private
namespaces, no home, no system bus and no network. No daemon or vendor setup program is installed.

HP LaserJet 1020 firmware loading, HP plug-in-only models, online activation and installers that require
privileged scripts are unsupported. Epson ESC/P-R2 and other binary-only paths need reviewed redistribution
terms, exact pins and confinement tests before inclusion. A network printer would need a BrOS transport
separate from its filter. Keep the driverless path or save as PDF for those printers.

## Building the offline driver set

Give pack.py the directory containing the four archives in drivers.json and an empty output
directory. Keep that result read-only during the package build. Use a second empty directory for
the finished packages. The final PACK argument to check.py includes the driver set in bros-cups-filters.
Omitting it builds a baseline for the size comparison.

```sh
tools/testguard run --write-dir "$PACK" python3 -IB hardware/print/pack.py "$DRIVERS" "$PACK"
tools/testguard run --write-dir "$OUTPUT" python3 -IB hardware/print/check.py "$INPUT" "$OUTPUT" "$PACK"
```

The builder checks every archive hash. Blocks hold up to 8 MiB of uncompressed descriptions in
archive order. The reader verifies each description against the SHA-256 of the original PPD text,
including line endings. The original gzip envelope is discarded. The build reads all 7,262 files
back, covering 720,837,445 bytes. The 6,749 Foomatic descriptions and notices occupy 8,262,625 bytes,
the 513 HP descriptions, filter and notices add 513,848 bytes and the shared index uses 332,105 bytes.
Gutenprint includes the driver, modules, tuning data, compiled translations and notices. All four
inputs together consume 80,504,806 download bytes. The package comparison below includes compression
of all these parts and the packaged source references.

| Package | Compressed bytes | When it runs |
| --- | ---: | --- |
| bros-cups | 5,518,816 | Socket activation, then idle exit |
| bros-cups-filters | 10,767,338 | Per job, including the offline drivers |
| bros-ipp-usb | 2,595,147 | With an attached IPP USB device |
| bros-libpaper | 51,504 | Loaded by clients |
| bros-libcupsfilters | 627,488 | Loaded by filters |
| bros-libppd | 350,020 | Loaded by filters |
| bros-pdfio | 792,439 | Loaded by clients |
| python-pycups | 69,463 | Loaded by Hardware and notices |
| Total | 20,772,215 | No printing processes at rest without a printer |

Without the pack, bros-cups-filters occupies 212,778 bytes. The pack adds 10,554,560 bytes.
Poppler is in the factory system. The Ghostscript and MuPDF conversion tables stay outside
the active MIME directory to avoid selecting an absent renderer.

## What was tested

The index has 1,588 distinct manufacturer and model pairs. With all bundled filters available,
981 give one match without a language declaration. Replaying every pair with explicit PostScript
support gives 1,431 matches across the three families. Those are lookup tests, not counts of
devices that advertise PostScript. Hardware skips ambiguous entries, unknown models and missing
filters. Network setup remains driverless. Legacy matching runs on local USB after driverless discovery.

Twelve simulated IDs produced print data from a PDF in isolation. The Brother DCP-7025, DCP-7045N
and DCP-8020 cases explicitly declared PostScript. Canon BJC-50, BJC-55 and BJC-80 used Gutenprint.
The six DeskJet models above used confined hpcups. The offline HP path uses the same pinned HP
filter as the optional download. Selecting the download on these models is not a newer driver.
No sheet feeding, tray choice, margins, duplex behavior or color reproduction was physically tested.

For the guest check, install the stock packages, print a PDF, change cupsd.conf, then replace the
seven stock packages. Verify printing and both completed jobs. Undo should restore the stock packages
and configuration and still allow a third job. Repeat with power cut after the package transaction,
before activation. Verify a second print after recovery. Only CUPS has an install script in the
reviewed stock archives, with no removal function. The installed ipp-usb record has a configuration
backup. The script and hook flags are disabled on the committing handle.

Before shipping, publish corresponding source for the exact binaries with the release, review HP's
mixed license terms and verify payloads against the signed generation. The test generation used local
files, a fixture journal and the real transaction and recovery functions. It did not exercise a signed
release, the desktop's Undo command or automatic recovery dispatch at boot.

## Limits by vendor

- HP LaserJet 1020 needs firmware loading after a cold start. The print filter alone cannot do that.
- HP plug-in-only models require a separate licensed component outside the audited free HP payload.
- Epson ESC/P-R 2 contains proprietary code. No reviewed pin, redistribution terms or confinement proof is available here.
- Brother and Canon models that require a vendor setup script or proprietary service need a reviewed filter-only alternative. The tested free drivers above remain usable.
- Other vendor drivers that require online activation, a privileged installer or direct network access from inside a filter are outside this catalog. No blanket maker exclusion is necessary.

## Physical checks

1. Open Hardware with a USB printer, then connect the same printer by Wi-Fi on a trusted home network.
   Check that only one entry appears. Reconnect with a different address and print from Firefox and Writer.
2. Print a short document with a distinct first and last page. Run out of paper before starting,
   refill the tray and check for one copy. Open the cover or induce a safe paper-out using the tray.
3. Interrupt a multipage job after a page emerges. Confirm that reconnecting alone never prints
   a second copy and that only the owner sees the document name. Choose the full reprint once.
4. Check paper size, printable area, color, orientation, both sides and the loaded tray against a known good print.
5. On an exact catalog match, try the HP option and the return action. On an unknown USB printer,
   check that no similar-looking driver was selected.
