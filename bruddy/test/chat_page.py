"""A drawing of a single chat workspace. Synthetic and free of private app data."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from PIL import Image, ImageDraw
_tg_s.path.insert(0, _tg_o.path.dirname(__file__))
from desktop_scene import text


def page(typing=False):
    pic = Image.new("RGB", (1260, 639), "#211d22")
    d = ImageDraw.Draw(pic)
    ink, mute, fine = "#e6dfe2", "#aba1aa", "#40383e"

    def label(x, y, words, size=14, color=ink, bold=False):
        text(d, x, y, words, size, color, bold)

    def line(points, color=mute, width=1):
        d.line(points, fill=color, width=width)

    d.rectangle((0, 0, 294, 639), "#261f21")
    line((294, 0, 294, 638), fine)
    d.ellipse((20, 22, 32, 34), outline=mute, width=2)
    line((31, 33, 36, 38), mute, 2)
    label(46, 30, "Search", 15, mute)
    line([(226, 37), (226, 23), (232, 23), (235, 26), (243, 26), (243, 37), (226, 37)])
    d.rounded_rectangle((260, 23, 273, 37), 2, outline=mute)
    line((266, 31, 276, 21), mute, 2)
    label(19, 306, "Working", 13, mute, True)
    label(242, 306, "3    ⌄", 13, mute)
    for i, (title, when) in enumerate([("A night under the stars", "now"), ("Trail conditions", "8m"),
                                       ("Check the packing list", "15m"), ("Pick the campsite", "1h"),
                                       ("Sunday on the lake", "2d"), ("Train times", "4d")]):
        y = 345+38*i+(41 if i >= 3 else 0)
        if not i:
            d.rounded_rectangle((9, y-17, 283, y+17), 8, fill="#423437")
        if i == 3:
            label(19, y-39, "Recent", 13, mute, True)
        d.ellipse((21,y-4,29,y+4), fill="#ebb182" if i < 3 else None, outline=mute)
        label(40,y,title,14,ink if not i else "#c6b9c0")
        label(243,y,when,12,mute)
    label(20,610,"⚙   Settings",14,mute)
    label(328,29,"A night under the stars",16,ink,True)
    label(1124,29,"Share     · · ·",14,mute)
    line((295,56,1259,56),fine)
    d.rounded_rectangle((640,74,1194,137),17,fill="#4a342e")
    label(661,94,"What should I look for in the sky this weekend?")
    label(661,117,"We’ll be at the lake, miles from the nearest town.")
    label(368,224,"Worked for 1m 24s",14,mute)
    line((364,264,1194,264),fine)
    label(368,293,"✧   Start with Orion",15,ink,True)
    label(368,322,"Find three bright stars in a row. That’s the belt.",14)
    label(368,345,"Just below it, look for the hazy glow of the Orion Nebula.",14)
    line((364,402,1194,402),fine)
    label(368,433,"✧   Follow the belt",15,ink,True)
    label(368,462,"Trace those stars down to Sirius, or up toward Taurus.",14)
    d.rounded_rectangle((345,511,1214,619),16,fill="#2c282e",outline="#55494f")
    label(368,540,"What can we see with binoculars?" if typing else "Ask a follow-up",15,ink if typing else mute)
    if typing:
        line((623,531,623,550),ink,2)
    label(368,590,"+    Attach",14,mute)
    label(1046,590,"Default  ⌄",13,mute)
    d.ellipse((1159,572,1194,607),fill="#e2b292")
    line((1176,598,1176,582),"#2b2020",2)
    line([(1169,589),(1176,582),(1183,589)],"#2b2020",2)
    return pic


def moving_page(y, words=0):
    pic = Image.new("RGB", (1260, 639), "#211d22")
    d = ImageDraw.Draw(pic)
    if y:
        d.line((120,y,1194,y), "#71606b")
        d.rounded_rectangle((165,y+10,450,y+41), 12, fill="#4a342e")
        text(d, 180, y+25, "Which stars are visible tonight?", 14)
    if words:
        text(d, 360, 116, "Start with the three bright stars in a row."[:words], 14)
    d.line((530,414,1194,414), "#71606b")
    return pic


def check_ground(helper):
    import subprocess
    for second in (232, None):
        pages = [moving_page(264)]*6 + [moving_page(248), moving_page(second)]
        pages += [moving_page(210+i%3*8, 4*i) for i in range(1,10)]
        data = b"".join(pic.convert("RGBA").tobytes() for pic in pages)
        rows = subprocess.check_output([helper,"--ground"],input=data).decode().splitlines()
        assert rows[:5] == ["waiting"]*5, rows
        assert rows[5].split()[4] == "264.00" and rows[6].endswith(" ride"), rows
        assert rows[7].endswith(" fall"), rows
        assert all(row.split()[4]=="414.00" for row in rows[7:]), rows


def column_page(left=0, right=420, width=1911, height=1014, scroll=0, control=None):
    """Anonymous geometry. The reading width is capped and both panels can move."""
    x=left+60
    start=max(x+24, (width+left-right+207)//2-552)
    end=min(width-right-42,start+1104)
    pic=Image.new("RGBA",(width,height),"#1c1e24")
    d=ImageDraw.Draw(pic)
    for a,b in ((0,left),(width-right-42,width)):
        if b<=a or (a and not right):
            continue
        d.rectangle((a,0,b-1,height),"#252731")
        for y in range(110,height-60,63):
            d.rounded_rectangle((a+10,y,b-11,y+36),5,"#343948")
            d.line((a+27,y+17,b-45,y+17),"#939aa9",3)
    d.rectangle((0,0,width,73),"#252731")
    d.line((x+8,106,x+8,height-95),"#484e62",2)
    for y in range(130,height-100,123):
        d.ellipse((x,y,x+16,y+16),"#9aafcd")
    for y in range(102-scroll,height-252,109):
        if y<78: continue
        d.rounded_rectangle((start,y,end,y+81),10,"#282d39")
        for j in range(3):
            line=y+18+j*21
            d.line((start+16,line,end-110-135*j,line),"#9ca3b3",4)
    d.rounded_rectangle((start,height-221,end,height-21),17,"#343948",outline="#616e7e",width=2)
    d.rounded_rectangle((end-80,height-84,end-22,height-42),9,"#759fef")
    if control:
        d.rectangle(control,"#75c2f0")
    return pic, (x+20,start-5)


def columns(helper, pages, actor=72, scale=1):
    import subprocess
    w,h=pages[0].size
    data=b"".join(pic.tobytes() for pic in pages)
    normal=(round(w/scale),round(h/scale))
    rows=subprocess.check_output([helper,"--column",*map(str,(w,h,*normal,actor))],input=data)
    return [[] if row=="none" else row.rstrip("|").split("|") for row in rows.decode().splitlines()]


def check_columns(helper):
    import subprocess
    lanes = int(subprocess.check_output([helper, "--lanes"]))
    for left,right in ((0,420),(0,0),(278,0),(278,420)):
        pic,(a,b)=column_page(left,right)
        steady,scroll=columns(helper,[pic,column_page(left,right,scroll=65)[0]])
        assert steady==scroll
        if b-a<108:
            assert not steady
            continue
        assert len(steady)==6,(a,b,steady)
        points=[tuple(map(float,c.split()[3:5])) for c in steady]
        assert all(a<=x-54<x+54<=b and 74<y-99<y+3<=1014 for x,y in points)
        assert max(y for x,y in points)-min(y for x,y in points)>680
        x,y=points[0]
        for side in (-50,50):
            control=(x+side-3,y-96,x+side+3,y+1)
            changed,=columns(helper,[column_page(left,right,control=control)[0]])
            for cue in changed:
                assert abs(float(cue.split()[3])-x-side)>54
    # Slide each sidebar through intermediate widths. Reopening and
    # closing should never grant a seat on the moving timeline or chat.
    for layouts in ([(l,420) for l in range(0,301,30)], [(278,r) for r in range(0,431,43)]):
        pages=[column_page(l,r) for l,r in layouts]
        answers=columns(helper,[pic for pic,_ in pages])
        for (_, (a,b)), cues in zip(pages,answers):
            for row in cues:
                x=float(row.split()[3])
                assert a<=x-54<x+54<=b, (a,b,row)
    # A larger window can leave room for a camp between two open panels.
    wide,(a,b)=column_page(278,420,width=2280)
    assert len(columns(helper,[wide])[0])==6
    for width in (740,954,1180):
        assert columns(helper,[column_page(0,0,width)[0]])==[[]]
    for scale in (1.25,1.5,2):
        pic, (a,b)=column_page()
        choices,=columns(helper,[pic],scale=scale)
        if lanes >= 64:
            assert len(choices)==(6 if scale<2 else 0)
            if scale==2:
                assert len(columns(helper,[pic],48,scale)[0])==6
        for cue in choices:
            x,y=map(float,cue.split()[3:5])
            assert a<=(x-54)*scale<(x+54)*scale<=b and (y-99)*scale>74
    for actor in (48,72,96):
        pic,_=column_page(0,0,width=1512)
        assert len(columns(helper,[pic],actor)[0])==6


def check(helper):
    check_columns(helper)
    check_ground(helper)
    import subprocess
    clear = page()
    full = clear.copy()
    d = ImageDraw.Draw(full)
    for y in range(64,295,23):
        text(d, 21, y, "Another conversation in the list", 14, "#e7dede")
    box = Image.new("RGB",clear.size,"#211d22")
    card = ImageDraw.Draw(box)
    card.rectangle((150,202,700,402),fill="#4a342e",outline="#886655")
    card.line((150,403,906,403),fill="#555555")
    blocked = box.copy()
    text(ImageDraw.Draw(blocked), 730, 274, "New text in the way", 14)
    pages = [clear]*4+[full,box,blocked]
    data = b"".join(pic.convert("RGBA").tobytes() for pic in pages)
    frames = subprocess.check_output([helper,"--interior"],input=data,text=False).decode().split("end\n")
    first = frames[0].splitlines()
    assert {float(row.split()[2]) for row in first if row.startswith("rail ")} == {264,402}, first
    assert any(row.startswith("bar ") and float(row.split()[2])==511 for row in first)
    assert any(row.startswith("room ") and float(row.split()[1])<240 for row in first)
    assert not any(row.startswith("room ") and float(row.split()[1])<240 for row in frames[4].splitlines())
    assert "roundtrip" in frames[5] and "roundtrip" not in frames[6], frames[5:7]
    assert frames[1].rstrip().endswith(" run")
    assert " room " in frames[2].splitlines()[-1] and " bar " in frames[3].splitlines()[-1]


if __name__ == "__main__":
    check(_tg_s.argv[1])
