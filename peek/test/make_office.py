"""Small Office files with the insides Microsoft's own have, for make-files.py. Written by hand; nobody's own files."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import io, zipfile
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
KIND = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


def types(parts):
    """What each part is, the way the whole file has to say it."""
    main = "application/vnd.openxmlformats-officedocument."
    kind = {"word/document": "wordprocessingml.document.main", "word/styles": "wordprocessingml.styles", "word/numbering": "wordprocessingml.numbering", "xl/workbook": "spreadsheetml.sheet.main",
            "xl/worksheets": "spreadsheetml.worksheet", "xl/shared": "spreadsheetml.sharedStrings", "xl/styles": "spreadsheetml.styles", "ppt/presentation": "presentationml.presentation.main",
            "ppt/slides/": "presentationml.slide", "ppt/slideLayouts": "presentationml.slideLayout", "ppt/slideMasters": "presentationml.slideMaster", "ppt/theme": "theme"}
    lines = "".join(f'<Override PartName="/{n}" ContentType="{main}{v}+xml"/>' for n in parts for k, v in kind.items() if n.startswith(k) and n.endswith(".xml"))
    return ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Default Extension="xml" ContentType="application/xml"/><Default Extension="jpeg" ContentType="image/jpeg"/>{lines}</Types>')


def pack(path, parts):
    first = next((n for n in parts if n in ("word/document.xml", "xl/workbook.xml", "ppt/presentation.xml")), None)
    if first:
        parts = {"[Content_Types].xml": types(parts), "_rels/.rels": rels(("rId1", "officeDocument", first))} | parts
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data if isinstance(data, bytes) else '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + data)


def rels(*items):
    return '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(
        f'<Relationship Id="{i}" Type="{KIND}{k}" Target="{t}"/>' for i, k, t in items) + "</Relationships>"


def jpeg(im, size):
    data = io.BytesIO()
    im.resize(size).save(data, "JPEG", quality=88)
    return data.getvalue()


def word(path, picture):
    def p(text, style="", more=""):
        return f'<w:p><w:pPr>{f"""<w:pStyle w:val="{style}"/>""" if style else ""}{more}</w:pPr>{text}</w:p>'

    def r(text, how=""):
        return f'<w:r>{f"<w:rPr>{how}</w:rPr>" if how else ""}<w:t xml:space="preserve">{text}</w:t></w:r>'

    def item(text, n, level=0):
        return p(r(text), "ListParagraph", f'<w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="{n}"/></w:numPr>')
    cells = [("Part", "How many", "Cost"), ("Plywood", "6 sheets", "$210"), ("Screws", "400", "$31"), ("Coping", "1 pipe", "$48")]
    table = "<w:tbl>" + "".join("<w:tr>" + ("<w:trPr><w:tblHeader/></w:trPr>" if not i else "") + "".join(
        f"<w:tc>{p(r(c, '<w:b/>' if not i else ''))}</w:tc>" for c in row) + "</w:tr>" for i, row in enumerate(cells)) + "</w:tbl>"
    body = (p(r("The backyard ramp"), "Title") + p(r("Four feet tall, built over two weekends"), "Subtitle") + p(r("What we need"), "Heading1") +
            p(r("A quarter pipe with ") + r("real coping", "<w:b/>") + r(", which is ") + r("not", "<w:i/>") + r(" a broom handle. The ") + r("hard part", '<w:color w:val="C0392B"/>') + r(" is the curve.")) +
            item("Six sheets of plywood", 1) + item("three thick", 1, 1) + item("three thin", 1, 1) + item("One steel pipe", 1) + p(r("In what order"), "Heading2") +
            item("Cut the sides", 2) + item("Set the frame", 2) + item("Bend the skin", 2) + table +
            p('<w:r><w:drawing><wp:inline xmlns:wp="x"><wp:extent cx="4572000" cy="2571750"/><a:blip xmlns:a="y" r:embed="rId9"/></wp:inline></w:drawing></w:r>', "", '<w:jc w:val="center"/>') +
            p(r("Helmets on, always, also when nobody is looking. " * 12)))
    level = lambda n, kind, text: f'<w:abstractNum w:abstractNumId="{n}">' + "".join(
        f'<w:lvl w:ilvl="{i}"><w:numFmt w:val="{kind}"/><w:lvlText w:val="{text}"/><w:pPr><w:ind w:left="{720 * (i + 1)}" w:hanging="360"/></w:pPr></w:lvl>' for i in range(3)) + "</w:abstractNum>"
    style = lambda i, name, inner, base="Normal": f'<w:style w:type="paragraph" w:styleId="{i}"><w:name w:val="{name}"/><w:basedOn w:val="{base}"/>{inner}</w:style>'
    pack(path, {
        "word/document.xml": f'<w:document {W} {R}><w:body>{body}<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:left="1440" w:right="1440"/></w:sectPr></w:body></w:document>',
        "word/_rels/document.xml.rels": rels(("rId9", "image", "media/image1.jpeg")),
        "word/media/image1.jpeg": jpeg(picture, (960, 540)),
        "word/numbering.xml": f'<w:numbering {W}>{level(0, "bullet", "&#61623;")}{level(1, "decimal", "%1.")}<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num></w:numbering>',
        "word/styles.xml": f'<w:styles {W}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri"/><w:sz w:val="22"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="160" w:line="259"/></w:pPr></w:pPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>' +
        style("Title", "Title", '<w:pPr><w:spacing w:after="0"/></w:pPr><w:rPr><w:sz w:val="56"/></w:rPr>') + style("Subtitle", "Subtitle", '<w:rPr><w:color w:val="5A5A5A"/><w:sz w:val="26"/></w:rPr>') +
        style("Heading1", "heading 1", '<w:pPr><w:spacing w:before="240" w:after="60"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:color w:val="2F5496"/><w:sz w:val="32"/></w:rPr>') +
        style("Heading2", "heading 2", '<w:pPr><w:spacing w:before="160" w:after="60"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:color w:val="2F5496"/><w:sz w:val="26"/></w:rPr>') +
        style("ListParagraph", "List Paragraph", '<w:pPr><w:spacing w:after="40"/></w:pPr>') + "</w:styles>"})


def sheet(path):
    words, rows = [], []

    def w(text):
        words.append(text)
        return len(words) - 1
    top = "".join(f'<c r="{c}1" s="4" t="s"><v>{w(t)}</v></c>' for c, t in zip("ABCDE", ("Item", "Bought", "Price", "Share", "Paid")))
    rows.append(f'<row r="1">{top}</row>')
    for i, (name, price) in enumerate([("Plywood, thick", 128.5), ("Plywood, thin", 81.4), ("Two-by-fours", 64), ("Screws", 31.25), ("Coping", 48), ("Paint", 22.9), ("Snacks", 1240.75)] * 9, 2):
        rows.append(f'<row r="{i}"><c r="A{i}" t="s"><v>{w(name)}</v></c><c r="B{i}" s="1"><v>{46100 + i}</v></c><c r="C{i}" s="2"><v>{price}</v></c><c r="D{i}" s="3"><v>{price / 1700:.6f}</v></c><c r="E{i}" t="b"><v>{i % 2}</v></c></row>')
    two = f'<row r="1"><c r="A1" s="4" t="s"><v>{w("Who chipped in this year")}</v></c></row><row r="3"><c r="B3" t="inlineStr"><is><t>The shop</t></is></c><c r="C3" s="2"><v>400</v></c></row>'
    S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    pack(path, {
        "xl/workbook.xml": f'<workbook {S} {R}><sheets><sheet name="Costs" sheetId="1" r:id="rId1"/><sheet name="Friends" sheetId="2" r:id="rId2"/><sheet name="Notes" sheetId="3" state="hidden" r:id="rId2"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": rels(("rId1", "worksheet", "worksheets/sheet1.xml"), ("rId2", "worksheet", "worksheets/sheet2.xml")),
        "xl/worksheets/sheet1.xml": f'<worksheet {S}><sheetData>{"".join(rows)}</sheetData></worksheet>',
        "xl/worksheets/sheet2.xml": f'<worksheet {S}><sheetData>{two}</sheetData></worksheet>',
        "xl/sharedStrings.xml": f'<sst {S}>' + "".join(f"<si><t>{t}</t></si>" for t in words) + "</sst>",
        "xl/styles.xml": f'<styleSheet {S}><numFmts><numFmt numFmtId="164" formatCode="&quot;$&quot;#,##0.00"/></numFmts><fonts><font><sz val="11"/></font><font><b/><sz val="11"/></font></fonts>'
        '<fills><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF38D9DE"/></patternFill></fill></fills>'
        '<cellXfs><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="164"/><xf numFmtId="9"/><xf numFmtId="0" fontId="1" fillId="1"/></cellXfs></styleSheet>'})


def slides(path, picture):
    def place(x, y, w, h):
        return f'<a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'

    def seat(kind, idx="", where="", text=""):
        return (f'<p:sp><p:nvSpPr><p:cNvPr id="2" name=""/><p:cNvSpPr/><p:nvPr><p:ph type="{kind}"{f""" idx="{idx}" """ if idx else ""}/></p:nvPr></p:nvSpPr><p:spPr>{where}</p:spPr>'
                f"<p:txBody><a:bodyPr/><a:lstStyle/>{text or '<a:p/>'}</p:txBody></p:sp>").replace('type="" ', "")

    def par(text, level=0, how=""):
        return f'<a:p><a:pPr lvl="{level}"/><a:r><a:rPr lang="en-US"{how}/><a:t>{text}</a:t></a:r></a:p>'
    slide = lambda inner: f'<p:sld {A} {P} {R}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>{inner}</p:spTree></p:cSld></p:sld>'
    first = seat("ctrTitle", text=par("The backyard ramp")) + seat("subTitle", "1", text=par("Four feet tall, two weekends"))
    second = (seat("title", text=par("What it takes")) + seat("", "1", text=par("Six sheets of plywood") + par("three thick, three thin", 1) + par("One steel pipe") + par("Two weekends without rain")) +
              f'<p:pic><p:nvPicPr/><p:blipFill><a:blip r:embed="rId2"/></p:blipFill><p:spPr>{place(6700000, 1825625, 4600000, 2587500)}<a:prstGeom prst="roundRect"/></p:spPr></p:pic>'
              f'<p:sp><p:nvSpPr/><p:spPr>{place(6700000, 4650000, 4600000, 900000)}<a:prstGeom prst="roundRect"/><a:solidFill><a:schemeClr val="accent2"/></a:solidFill></p:spPr>'
              f'<p:txBody><a:bodyPr anchor="ctr"/><a:p><a:pPr algn="ctr"/><a:r><a:rPr sz="2000" b="1"><a:solidFill><a:schemeClr val="bg1"/></a:solidFill></a:rPr><a:t>$1,617 in all</a:t></a:r></a:p></p:txBody></p:sp>')
    color = lambda n, v: f'<a:{n}><a:srgbClr val="{v}"/></a:{n}>'
    layout = lambda inner: f'<p:sldLayout {A} {P}><p:cSld><p:spTree>{inner}</p:spTree></p:cSld></p:sldLayout>'
    levels = "".join(f'<a:lvl{i + 1}pPr marL="{228600 + 457200 * i}" indent="-228600"><a:lnSpc><a:spcPct val="90000"/></a:lnSpc><a:spcBef><a:spcPts val="{1000 if not i else 500}"/></a:spcBef><a:buChar char="•"/>'
                     f'<a:defRPr sz="{2800 - 400 * i}"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/></a:defRPr></a:lvl{i + 1}pPr>' for i in range(3))
    pack(path, {
        "ppt/presentation.xml": f'<p:presentation {A} {P} {R}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:sldIdLst><p:sldId id="256" r:id="rId2"/><p:sldId id="257" r:id="rId3"/></p:sldIdLst><p:sldSz cx="12192000" cy="6858000"/></p:presentation>',
        "ppt/_rels/presentation.xml.rels": rels(("rId1", "slideMaster", "slideMasters/slideMaster1.xml"), ("rId2", "slide", "slides/slide1.xml"), ("rId3", "slide", "slides/slide2.xml")),
        "ppt/slides/slide1.xml": slide(first), "ppt/slides/slide2.xml": slide(second),
        "ppt/slides/_rels/slide1.xml.rels": rels(("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml")),
        "ppt/slides/_rels/slide2.xml.rels": rels(("rId1", "slideLayout", "../slideLayouts/slideLayout2.xml"), ("rId2", "image", "../media/image1.jpeg")),
        "ppt/media/image1.jpeg": jpeg(picture, (960, 540)),
        "ppt/slideLayouts/slideLayout1.xml": layout(seat("ctrTitle", "", place(1524000, 1122363, 9144000, 2387600)).replace("<a:bodyPr/><a:lstStyle/>", '<a:bodyPr anchor="b"/><a:lstStyle><a:lvl1pPr algn="ctr"><a:defRPr sz="6000"/></a:lvl1pPr></a:lstStyle>') +
                                                    seat("subTitle", "1", place(1524000, 3602038, 9144000, 1655762)).replace("<a:lstStyle/>", '<a:lstStyle><a:lvl1pPr marL="0" indent="0" algn="ctr"><a:buNone/><a:defRPr sz="2400"/></a:lvl1pPr></a:lstStyle>')),
        "ppt/slideLayouts/slideLayout2.xml": layout(seat("title") + seat("", "1", place(838200, 1825625, 5400000, 4351338))),
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": rels(("rId1", "slideMaster", "../slideMasters/slideMaster1.xml")),
        "ppt/slideLayouts/_rels/slideLayout2.xml.rels": rels(("rId1", "slideMaster", "../slideMasters/slideMaster1.xml")),
        "ppt/slideMasters/slideMaster1.xml": f'<p:sldMaster {A} {P} {R}><p:cSld><p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg><p:spTree>' +
        seat("title", "", place(838200, 365125, 10515600, 1325563)).replace("<a:bodyPr/>", '<a:bodyPr anchor="ctr"/>') + seat("body", "1", place(838200, 1825625, 10515600, 4351338)) +
        f'<p:sp><p:nvSpPr/><p:spPr>{place(0, 6700000, 12192000, 158000)}<a:prstGeom prst="rect"/><a:gradFill><a:gsLst><a:gs pos="0"><a:schemeClr val="accent1"/></a:gs><a:gs pos="100000"><a:schemeClr val="accent2"/></a:gs></a:gsLst><a:lin ang="0"/></a:gradFill></p:spPr></p:sp>'
        '</p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent1" accent4="accent2" accent5="accent1" accent6="accent2" hlink="accent1" folHlink="accent2"/><p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/><p:sldLayoutId id="2147483650" r:id="rId2"/></p:sldLayoutIdLst><p:txStyles><p:titleStyle><a:lvl1pPr><a:lnSpc><a:spcPct val="90000"/></a:lnSpc><a:buNone/><a:defRPr sz="4400"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mj-lt"/></a:defRPr></a:lvl1pPr></p:titleStyle>'
        f"<p:bodyStyle>{levels}</p:bodyStyle></p:txStyles></p:sldMaster>",
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": rels(("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml"), ("rId2", "slideLayout", "../slideLayouts/slideLayout2.xml"), ("rId9", "theme", "../theme/theme1.xml")),
        "ppt/theme/theme1.xml": f'<a:theme {A}><a:themeElements><a:clrScheme><a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1><a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>{color("dk2", "44546A")}{color("lt2", "E7E6E6")}{color("accent1", "FF922B")}{color("accent2", "B669FF")}'
        '</a:clrScheme><a:fontScheme><a:majorFont><a:latin typeface="Calibri Light"/></a:majorFont><a:minorFont><a:latin typeface="Calibri"/></a:minorFont></a:fontScheme></a:themeElements></a:theme>'})


def book(path, picture):
    H = 'xmlns="http://www.w3.org/1999/xhtml"'
    chapter = lambda n, name: f"<html {H}><head><title>{name}</title></head><body><h1>{name}</h1>" + "".join(
        f"<p>The river was low that summer, and you could ride the <em>whole</em> wall if you were quick&nbsp;about it. We were quick about it, number {n}.{i}.</p>" for i in range(9)) + "</body></html>"
    pack(path, {
        "META-INF/container.xml": '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/book.opf"/></rootfiles></container>',
        "OEBPS/book.opf": '<package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>The Low River</dc:title><dc:creator>Someone Local</dc:creator></metadata><manifest>'
        '<item id="c" href="cover.xhtml"/><item id="a" href="one.xhtml"/><item id="b" href="two.xhtml"/></manifest><spine><itemref idref="c"/><itemref idref="a"/><itemref idref="b"/></spine></package>',
        "OEBPS/cover.xhtml": f'<html {H}><body><div><img src="cover.jpg" alt=""/></div></body></html>', "OEBPS/cover.jpg": jpeg(picture, (420, 560)),
        "OEBPS/one.xhtml": chapter(1, "Low water"), "OEBPS/two.xhtml": chapter(2, "High water")})
