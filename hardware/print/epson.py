"""Descriptions for the 278 Epsons whose own files name an owner that grants nothing.

Epson's filter runs these printers too. Their descriptions can't be passed on, so BrOS writes its own from two things: the
name each printer gives over USB, and the free descriptions of the older printers most like it. A new description offers a
paper, a quality or a setting only when every one of those older printers has it. Nothing here comes from the files that
can't be passed on, and pack.py never hands one over. A printer that needs one of those files to be understood stays out:
PF-70, PF-71 and PF-81 have a photo size no free source names.
"""
import re

HEAD = """*PPD-Adobe: "4.3"
*% BrOS wrote this for its own printer collection, from the free descriptions of similar Epsons (epson-inkjet-printer-escpr).
*% It is free: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by
*% the Free Software Foundation; either version 2 of the License, or (at your option) any later version.
*FormatVersion: "4.3"
*FileVersion: "1.0"
*LanguageVersion: English
*LanguageEncoding: ISOLatin1
*PCFileName: "BROSEPS.PPD"
*Manufacturer: "Epson"
*Product: "({name})"
*ModelName: "Epson {name}"
*ShortNickName: "Epson {name}"
*NickName: "Epson {name}, BrOS"
*PSVersion: "(3010.000) 0"
*LanguageLevel: "3"
*ColorDevice: {color}
*DefaultColorSpace: {space}
*FileSystem: False
*1284DeviceID: "MFG:EPSON;MDL:{name};"
*cupsVersion: 1.2
*cupsManualCopies: True
*cupsFilter: "application/vnd.cups-raster 0 epson-escpr-wrapper"
"""

# The older printers (by the name in their ID), how the new names end, what the new ones differ in, and the new names.
# "edges": no borderless paper, because the older printers belong to another line. "mono": black ink only.
# "letter": these feed A3, and Epson's filter knows Letter for every printer. The older ones list only A sizes.
LINES = (
    (r"XP-(?!202).*", " Series", (), """
        XP-55, XP-65, XP-211 214 216, XP-212 213, XP-215 217, XP-220, XP-225, XP-235, XP-240, XP-243 245 247, XP-255 257,
        XP-310, XP-312 313 315, XP-320, XP-322 323 325, XP-330, XP-332 335, XP-340, XP-342 343 345, XP-352 355, XP-410,
        XP-412 413 415, XP-420, XP-422 423 425, XP-430, XP-432 435, XP-440, XP-442 445, XP-452 455, XP-510, XP-520, XP-530,
        XP-540, XP-600, XP-610, XP-620, XP-630, XP-640, XP-700, XP-710, XP-720, XP-760, XP-800, XP-810, XP-820, XP-830, XP-860,
        XP-900, XP-950, XP-960, XP-2100, XP-2150, XP-2200, XP-3100, XP-3150, XP-3200, XP-4100, XP-4150, XP-4200, XP-4250,
        XP-7100"""),
    (r"WF-[23].*", " Series", (), """
        WF-100, WF-110, WF-2110, WF-2630, WF-2650, WF-2660, WF-2750, WF-2760, WF-2810, WF-2820, WF-2830, WF-2840, WF-2850,
        WF-2870, WF-2910, WF-2930, WF-2940, WF-2950, WF-2970, WF-3620, WF-3640"""),
    (r"WF-[23].*", " Series", ("edges",), """
        WF-4630, WF-4640, WF-5110, WF-5190, WF-5620, WF-5690, WF-6090, WF-6530, WF-6590, WF-8010, WF-8090, WF-8510, WF-8590,
        WF-R4640, WF-R5190, WF-R5690, WF-R8590"""),
    (r"WF-7.*", " Series", ("letter",), "WF-7110, WF-7610, WF-7620"),
    (r"WP-4.*", " Series", ("mono",), "WP-M4011, WP-M4015, WP-M4095, WP-M4521, WP-M4525, WP-M4595"),
    # The tank printers have no older line of their own, so they get what the XP and WF lines share.
    (r"(XP-(?!202)|WF-[23]).*", " Series", ("edges",), """
        ET-1110, ET-1810, ET-2400, ET-2500, ET-2550, ET-2600, ET-2610, ET-2650, ET-2700, ET-2710, ET-2720, ET-2750, ET-2760,
        ET-2800, ET-2810, ET-2820, ET-2850, ET-2860, ET-2870, ET-4500, ET-4550, ET-4700, ET-4800, ET-7700, ET-7750, ET-16500,
        L364, L375, L385, L386, L395, L396, L405, L455, L475, L485, L486, L495, L565, L575, L605, L655, L805, L810, L850,
        L1110, L1270, L1455, L3050, L3060, L3070, L3100, L3110, L3150, L3160, L3250, L3260, L3270, L3280, L4150, L4160, L4260,
        L4350, L5190, L5290, L5310, L7160, L7180, ST-2000, ST-C2100, EC-C110"""),
    (r"(M20|WF-M).*", " Series", ("mono",), """
        M1100, M1120, M2110, M2120, ET-M1100, ET-M1120, ET-M2120, WF-M1130, WF-M5190, WF-M5690, PX-S155, PX-S160T, PX-S170T,
        PX-S170UT, PX-M160T"""),
    (r"(M20|WF-M).*", "", ("mono",), "PX-S350, PX-M350F"),
    (r"EP-[789].*", " Series", (), """
        EP-10VA, EP-30VA, EP-306, EP-315, EP-706A, EP-707A, EP-708A, EP-709A, EP-710A, EP-711A, EP-712A, EP-713A, EP-714A,
        EP-715A, EP-716A, EP-717A, EP-719A, EP-776A, EP-777A, EP-806A, EP-807A, EP-808A, EP-810A, EP-811A, EP-812A, EP-813A,
        EP-814A, EP-815A, EP-816A, EP-817A, EP-819A, EP-906F, EP-907F, EP-M476T, EP-M552T, EP-M553T, EP-M570T"""),
    (r"EP-4004|WF-7.*", " Series", (), "EP-976A3, EP-977A3, EP-978A3, EP-979A3, EW-M970A3T"),
    (r"PX-\d+[AF].*", " Series", (), "PX-046A, PX-047A, PX-048A, PX-049A, PX-436A, PX-437A"),
    (r"PX-\d+[AF].*", " Series", ("edges",), """
        PX-S05, PX-S06, PX-S505, PX-S7050, PX-M7050, EW-052A, EW-056A, EW-456A, EW-M571T, EW-M660FT, EW-M770T, EW-M5071FT"""),
    (r"PX-\d+[AF].*", "", ("edges",), """
        PX-S740, PX-S840, PX-S840X, PX-S860, PX-S5040, PX-S7050PS, PX-S7050X, PX-M650A, PX-M650F, PX-M740F, PX-M741F, PX-M840F,
        PX-M840FX, PX-M860F, PX-M5040F, PX-M5041F, PX-M7050FP, PX-M7050FX"""),
    (r"E-.*", " Series", (), "E-370, E-840, E-850"),
    (r"PictureMate.*", " Series", (), "PM-400"),
)
LETTER = "Letter", "Letter 8 1/2 x 11 in", "612.0 792.0", "8.4 8.4 603.6 783.6"


def models():
    for likes, ending, differs, names in LINES:
        for name in names.split(","):
            yield likes, differs, " ".join(name.split()) + ending


def facts(body):
    """What a free description says its printer can do. Every value keeps the name Epson's filter knows it by."""
    text = body.decode("latin1")

    def choices(keyword):
        return re.findall(r'(?m)^\*' + keyword + r' ([^/:\s]+)(?:/([^:\r\n]*))?:(?:[ \t]*"([^"]*)")?', text)

    areas = {name: area for name, _, area in choices("ImageableArea")}
    return {
        "name": re.search(r'(?m)^\*1284DeviceID:[^\r\n]*MDL:([^;]*);', text)[1],
        "dpi": sorted(set(re.findall(r"HWResolution\[(\d+)", text))),
        "PageSize": [(name, label, re.search(r"PageSize\s*\[([\d. ]+)\]", code)[1], areas[name])
                     for name, label, code in choices("PageSize")],
        "MediaType": [(name, label) for name, label, _ in choices("MediaType")],
        "Ink": [(name, label) for name, label, _ in choices("Ink")],
        "Duplex": [(name, label) for name, label, _ in choices("Duplex")],
        "first": dict(re.findall(r"(?m)^\*Default(PageSize|MediaType):\s*(\S+)", text))}


def shared(rows, option):
    """The choices every row has, in the first row's order. One name must mean the same thing in all of them."""
    kept = [choice for choice in rows[0][option] if all(any(choice[0] == other[0] for other in row[option]) for row in rows)]
    for choice in kept:
        if any(other[0] == choice[0] and other[2:] != choice[2:] for row in rows for other in row[option]):
            raise ValueError(f"Two meanings for {choice[0]}")
    return kept


def menu(option, title, order, first, rows):
    yield f"*OpenUI *{option}/{title}: PickOne\n*OrderDependency: {order} AnySetup *{option}\n*Default{option}: {first}\n"
    for name, label, code in rows:
        yield f'*{option} {name}/{label}: "{code and f"<</{code}>>setpagedevice"}"\n'
    yield f"*CloseUI: *{option}\n"


def describe(name, differs, rows):
    pages, media, inks, duplex = (shared(rows, option) for option in ("PageSize", "MediaType", "Ink", "Duplex"))
    dpi, = {tuple(row["dpi"]) for row in rows}
    dpi, = dpi
    if "edges" in differs:
        pages = [page for page in pages if not page[0].startswith("T")]
    if "letter" in differs:
        pages.append(LETTER)
    if "mono" in differs:
        inks = [ink for ink in inks if ink[0] == "MONO"]
    color = "COLOR" in dict(inks)

    def first(option, choices):
        """What most of the older printers start with."""
        starts = [row["first"][option] for row in rows]
        return max((choice[0] for choice in choices), key=starts.count)

    size, kind = first("PageSize", pages), first("MediaType", media)
    out = [HEAD.format(name=name, color=color, space="RGB" if color else "Gray")]
    for option in "PageSize", "PageRegion":
        out += menu(option, "Paper Size", 10, size, [(page, label, f"{option}[{area}]/ImagingBBox null")
                                                     for page, label, area, _ in pages])
    out.append(f"*DefaultImageableArea: {size}\n")
    out += (f'*ImageableArea {page}/{label}: "{edges}"\n' for page, label, _, edges in pages)
    out.append(f"*DefaultPaperDimension: {size}\n")
    out += (f'*PaperDimension {page}/{label}: "{area}"\n' for page, label, area, _ in pages)
    out += menu("MediaType", "Paper Type", 20, kind, [(paper, label, f"HWResolution[{dpi} {dpi}]") for paper, label in media])
    out += menu("Ink", "Color", 30, "COLOR" if color else "MONO", [
        (ink, label, f"cupsBitsPerColor 8/cupsColorOrder 0/cupsColorSpace {int(ink == 'COLOR')}/cupsCompression 1")
        for ink, label in inks])
    if duplex:
        # Epson's filter reads the choice by name and turns the back of the sheet itself.
        out += menu("Duplex", "Two-Sided", 40, "None", [(way, label, "") for way, label in duplex])
    out.append(f"*DefaultResolution: {dpi}dpi\n*DefaultFont: Courier\n*Font Courier: Standard \"(1.05)\" Standard ROM\n")
    return "".join(out).encode("latin1")


def written(bodies):
    """Every new description, from the free ones."""
    known = [facts(body) for body in bodies]
    for likes, differs, name in models():
        rows = [row for row in known if re.fullmatch(likes, row["name"])]
        if not rows:
            raise ValueError(f"No free description is like {name}")
        yield name, describe(name, differs, rows)
