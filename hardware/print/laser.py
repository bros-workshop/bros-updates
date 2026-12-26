"""The two descriptions for lasers that speak PCL 6 (PCL XL): black, and color. rastertopclxl.py is their filter."""
from hardware.print.epson import menu

FILTER = "/usr/share/bros-print/pack/filters/rastertopclxl"
EDGE = 12  # Points no laser prints on, along each side. CUPS's own PCL description keeps the same distance.
PAPER = (("Letter", "Letter", 612, 792), ("Legal", "Legal", 612, 1008), ("Executive", "Executive", 522, 756), ("A4", "A4", 595, 842),
         ("A5", "A5", 420, 595), ("B5", "B5 (JIS)", 516, 729), ("Env10", "Envelope #10", 297, 684), ("EnvDL", "Envelope DL", 312, 624),
         ("EnvC5", "Envelope C5", 459, 649), ("EnvMonarch", "Envelope Monarch", 279, 540))
HEAD = """*PPD-Adobe: "4.3"
*% BrOS wrote this for its own printer collection.
*% It is free: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by
*% the Free Software Foundation; either version 2 of the License, or (at your option) any later version.
*FormatVersion: "4.3"
*FileVersion: "1.0"
*LanguageVersion: English
*LanguageEncoding: ISOLatin1
*PCFileName: "{file}"
*Manufacturer: "Generic"
*Product: "(PCL 6)"
*ModelName: "{name}"
*ShortNickName: "{name}"
*NickName: "{name}, BrOS"
*PSVersion: "(3010.000) 0"
*LanguageLevel: "3"
*ColorDevice: {color}
*DefaultColorSpace: {space}
*FileSystem: False
*cupsVersion: 1.2
*cupsManualCopies: True
*cupsFilter: "application/vnd.cups-raster 0 {filter}"
"""


def describe(color):
    name = "PCL 6 Color Printer" if color else "PCL 6 Printer"
    out = [HEAD.format(file="BROSPXLC.PPD" if color else "BROSPXL.PPD", name=name, color=color, space="RGB" if color else "Gray",
                       filter=FILTER)]
    for option in "PageSize", "PageRegion":
        out += menu(option, "Paper Size", 10, "Letter", [(size, label, f"{option}[{w} {h}]/ImagingBBox null") for size, label, w, h in PAPER])
    out.append("*DefaultImageableArea: Letter\n")
    out += (f'*ImageableArea {size}/{label}: "{EDGE} {EDGE} {w - EDGE} {h - EDGE}"\n' for size, label, w, h in PAPER)
    out.append("*DefaultPaperDimension: Letter\n")
    out += (f'*PaperDimension {size}/{label}: "{w} {h}"\n' for size, label, w, h in PAPER)
    # The numbers are the language's own names for the trays.
    out += menu("InputSlot", "Paper Source", 20, "Auto", [(slot, label, f"MediaPosition {tray}") for slot, label, tray in (
        ("Auto", "Automatic", 1), ("Upper", "Tray 1", 4), ("Lower", "Tray 2", 5), ("Tray", "Multipurpose Tray", 3), ("Manual", "Manual Feed", 2))])
    out += menu("Resolution", "Resolution", 30, "600dpi", [(f"{dpi}dpi", f"{dpi} DPI", f"HWResolution[{dpi} {dpi}]") for dpi in (300, 600)])
    black = "Gray", "Black and White", "cupsBitsPerColor 1/cupsColorOrder 0/cupsColorSpace 3/cupsCompression 0"
    full = "RGB", "Color", "cupsBitsPerColor 8/cupsColorOrder 0/cupsColorSpace 1/cupsCompression 0"
    out += menu("ColorModel", "Color", 40, "RGB" if color else "Gray", [full, black] if color else [black])
    out += menu("Duplex", "Two-Sided", 50, "None", [("None", "Off", "Duplex false"), ("DuplexNoTumble", "Long Edge", "Duplex true/Tumble false"),
                                                    ("DuplexTumble", "Short Edge", "Duplex true/Tumble true")])
    out.append('*DefaultFont: Courier\n*Font Courier: Standard "(1.05)" Standard ROM\n')
    return "".join(out).encode()
