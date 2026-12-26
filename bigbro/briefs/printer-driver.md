+++
id = "printer-driver"
kind = "troubleshooting"
topic = "driver"
checked = "2026.12.5+d9dd76e7"
say = [
  "where do I download the driver for my printer",
  "does my old Brother printer work on this",
  "my printer came with a driver CD",
  "the Epson site has no driver for this",
  "do I need to install printer software",
  "is there a driver for this printer",
  "my ancient LaserJet needs a driver",
  "what driver does my printer need",
]
near = { "I need to print something" = "printing", "my printer isn't showing up" = "printing", "print double sided" = "printing", "what graphics driver do I have" = "none" }
abilities = ["printer.status"]
do = [
  { card = "plug it in", when = "the printer is older than about 2015", use = "by hand: connect the printer to this PC with a USB cable and switch it on", back = "by hand: unplug the cable" },
  { card = "see it", use = "printer.status", back = "nothing" },
]

[facts]
"since about 2015" = ["hardware/print/ENGINE.md", "A driverless printer, which is nearly every printer sold since about 2015, says what it accepts and takes"]
"2,267" = ["hardware/print/ENGINE.md", "They add 2.3 MB and set up 2,267 known printers."]
"only over USB" = ["hardware/print/README.md", "Network setup remains driverless. Legacy matching runs on local USB after driverless discovery."]
"never guesses" = ["hardware/print/README.md", "Hardware skips ambiguous entries, unknown models and missing"]
"no network" = ["hardware/print/README.md", "in a bubblewrap box with no network, no home folder and no other printer’s settings, and they never"]
"sees \"BrOS\"" = ["hardware/print/ENGINE.md", "It sees “BrOS”."]

[commands]
"bro add a printer" = "hardware printer"
+++
# A driver for the printer

## What they're after

Paper out of the printer they already own. They've been taught that a printer needs a driver, so they're on the maker's site looking for one. Ask: **Roughly how old is it, and is it on Wi-Fi or a cable?**

## Look first

1. `printer.status` says whether a printer is already set up and what it's waiting for.
2. The age. Before or after about 2015 is close enough.
3. The connection it has today: Wi-Fi, the network cable, or USB.

Age and connection together decide this. Neither one does alone.

## Think

There's nothing to download, in either case.

**A newer printer** needs no driver at all. Nearly every printer sold since about 2015 tells the computer what it accepts, and BrOS does that talking itself, over Wi-Fi or USB. If one of these doesn't show, the trouble is the network, and `brief printing` has it.

**An older printer** does need a driver, and BrOS already carries it: 2,267 older printers are known, Brother, Canon, Epson and HP among them. The catch is where BrOS looks. An old printer is recognized only over USB. On Wi-Fi it can't say what it is, so it never appears, however long they search.

So the link is: *an old printer* and *it's on Wi-Fi*. Windows found it there because Windows had the maker's software. Here the answer is a USB cable, and the printer sets itself up.

The tempting answer is the maker's Linux download. It's a page of packages built for other systems and an installer that wants the administrator password. That's an evening, and it can stop working at the next update. BrOS's own drivers each run shut in a box with no network and no home folder, and the printer only sees "BrOS".

If the printer isn't one BrOS knows, it doesn't appear. BrOS never guesses with a driver for a similar model, which is how a printer ends up spitting out pages of symbols.

## Do

1. **Plug it in.** A USB cable from the printer to this PC, printer switched on. Unplugging it is the way back.
2. **See it.** `printer.status` should name it once it's set up. `bro add a printer` opens the Printing page if they'd rather watch.
3. **Print.** Control and P in any app. `brief printing` covers the window.
4. **If BrOS doesn't know it.** Save the page as a PDF and print it from a phone or another computer. That's in `brief printing` too.

## Say

**Spoken:** Don't download anything. Plug it into this PC with a USB cable and it sets itself up.

**Written:** You don't need the driver from Brother's site. BrOS carries drivers for 2,267 older printers, and yours is from 2011, so it's likely one of them. It only recognizes an old printer over USB, which is why the Wi-Fi search found nothing. Plug the cable in and it sets itself up.
