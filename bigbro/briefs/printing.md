+++
id = "printing"
kind = "knowledge"
topic = "print"
checked = "2026.12.1+fa587449"
say = [
  "I need to print something",
  "my printer won't print",
  "how do I add a printer",
  "print this page",
  "it can't find the printer",
  "I need a paper copy of my ticket",
  "save this as a PDF",
]
near = { "take a picture of the screen" = "none", "scan a document" = "none", "send a file to my phone" = "phone-photos", "how do I install a printer app" = "none" }
abilities = ["printer.status"]
do = [
  { card = "find a printer", use = "printer.status", back = "nothing" },
  { card = "find a printer", when = "the Printing page offers it", use = "click Find printer", back = "nothing" },
  { card = "paper today", use = "by hand: choose Save as PDF in the app's print window and print it from a phone or another computer", back = "by hand: delete the PDF" },
]

[labels]
"Find printer" = "hardware/ui/Hardware.qml"
"Preview pages" = "hardware/lib/print_window.py"
"Print" = "hardware/lib/print_window.py"
"Save as PDF" = "hardware/lib/print_window.py"
"Search once" = "hardware/lib/print_window.py"
"Set one up in Hardware" = "hardware/lib/print_window.py"

[facts]
"You can still save it as a PDF." = ["hardware/lib/print_window.py", "You can still save it as a PDF."]

[commands]
"bro open hardware" = "hardware"
+++
# Print something

## What they're after

A paper copy or a PDF of the document in front of them. If the printer is unavailable, the window says “You can still save it as a PDF.” Ask where they want to keep the file.

## Look first

1. `printer.status` says whether a printer is set up and what it's waiting for. For the whole picture, `bro open hardware` and choose Printing. It says whether this computer can print at all and whether a printer is set up.
2. The printer. Is it on, is there paper, and is it on the same Wi-Fi? Printers fall off the Wi-Fi and say nothing about it.

## Think

The app owns the document. Only the person can choose to print it. BrOS Print can remember the last printer for this app. Check the selected printer even when there is a default.

## Do

1. Press Control and P together in the app. In BrOS Print, choose the printer, copies and pages. Choose **Preview pages**, check them and press **Print**. To change the range after previewing, cancel and open Print again. Firefox and Writer have their own print windows.
2. If no printer appears, connect it by cable or use the same Wi-Fi. Choose **Search once** or **Set one up in Hardware**. Setup closes Print. In Hardware, click **Find printer** if offered. Check the result with `printer.status`. Return to the app and press Control and P together again.
3. For a file, choose **Save as PDF**. Firefox calls this Save to PDF.
4. If the printer is out of paper, refill the tray. A job already in the queue can wait. If printing is uncertain, check **My print jobs** and the output tray before sending another copy.

## Say

**Spoken:** Press Control and P in the app with your document. Check the printer and pages before you print.

**Written:** Press Control and P together in the app. If you see **Preview pages**, choose it to check the pages before you press **Print**.
