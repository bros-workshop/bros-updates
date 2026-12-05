"""Draw the original Sounds cover art on a common smoked-glass grid."""

from PIL import Image, ImageDraw


def mouth(im, color):
    """Schwomp's cover motif, drawn at four times the size: its curves and tapered whoosh need the smoothing."""
    zoom = 4
    big = im.resize((im.width * zoom, im.height * zoom), Image.NEAREST)
    draw = ImageDraw.Draw(big)

    def scaled(points):
        return [(x * zoom, y * zoom) for x, y in points]

    def oval(box, **style):
        if "width" in style:
            style["width"] *= zoom
        draw.ellipse([v * zoom for v in box], **style)

    def curve(start, bend, bend2, end, steps=96):
        return [tuple((1 - s) ** 3 * a + 3 * (1 - s) ** 2 * s * b + 3 * (1 - s) * s ** 2 * c + s ** 3 * d
                      for a, b, c, d in zip(start, bend, bend2, end)) for s in (i / steps for i in range(steps + 1))]

    def line(points, fill, width):
        draw.line(scaled(points), fill=fill, width=round(width * zoom), joint="curve")
        for x, y in (points[0], points[-1]):
            oval((x - width / 2, y - width / 2, x + width / 2, y + width / 2), fill=fill)

    # An open mouth: a cupid's bow over a round lower lip.
    lips = (curve((36, 70), (46, 57), (56, 37), (69, 42)) + curve((69, 42), (75, 44), (78, 46), (82, 42))
            + curve((82, 42), (96, 36), (106, 57), (116, 70)) + curve((116, 70), (108, 119), (44, 119), (36, 70)))
    line(lips + lips[:4], "#30385a", 10)
    draw.polygon(scaled(lips), fill="#3b2756")
    oval((53, 57, 99, 96), fill="#0d0a18", outline="#7c5bb0", width=1)
    draw.chord([v * zoom for v in (62, 69, 90, 94)], 22, 158, fill="#e5739b")
    line(lips + lips[:4], color, 4)
    # One long "schw" leaves thin and breathy, swells, and drops onto the "omp".
    whoosh = curve((125, 70), (146, 26), (176, 26), (188, 93), 220)
    for halo, fill in ((3, "#30385a"), (0, color)):
        for i, (x, y) in enumerate(whoosh):
            radius = .6 + 4.4 * (i / (len(whoosh) - 1)) ** 1.6 + halo
            oval((x - radius, y - radius, x + radius, y + radius), fill=fill)
    # The landing: a squashed drop and its ripples on the floor.
    for rx, ry, shade, width in ((34, 11, "#5d4691", 1), (23, 8, "#9c78d4", 2)):
        draw.arc([v * zoom for v in (188 - rx, 103 - ry, 188 + rx, 103 + ry)], -12, 192, fill=shade,
                 width=width * zoom)
    oval((175, 90, 201, 105), fill=color)
    oval((181, 93, 190, 98), fill="#fff4ff")
    for x, y, dx, dy in ((164, 91, -9, -5), (212, 91, 9, -5), (207, 77, 7, -8)):
        line([(x, y), (x + dx, y + dy)], color, 2)
    # Pops.
    for x, y, radius in ((207, 38, 7), (222, 56, 3.5), (126, 98, 4), (141, 110, 2.5)):
        oval((x - radius, y - radius, x + radius, y + radius), outline=color, width=2)
    return big.resize(im.size, Image.BOX)


def cover(path, pack, color):
    width, height = 256, 144
    im = Image.new("RGB", (width, height), "#090d19")
    draw = ImageDraw.Draw(im)
    for y in range(0, height, 4):
        draw.line((0, y, width, y), fill="#121726")
    for x in range(16, width, 16):
        draw.line((x, 0, x, height), fill="#131829")
    draw.polygon([(12, 24), (25, 11), (243, 11), (243, 120), (230, 133), (12, 133)],
                 fill="#141828", outline="#303c56", width=1)
    for y in range(15, 133, 4):
        draw.line((27, y, 229, y), fill="#1b2233")

    def edge(coords, width=2):
        draw.line(coords, fill="#30385a", width=width + 6, joint="curve")
        draw.line(coords, fill=color, width=width, joint="curve")

    if pack == "glass":
        for x, y in [(82, 72), (130, 60), (174, 78)]:
            diamond = [(x - 26, y), (x, y - 35), (x + 26, y), (x, y + 35), (x - 26, y)]
            draw.polygon(diamond, fill="#174452")
            edge(diamond)
            edge([(x, y - 35), (x + 9, y + 9), (x, y + 35)], 1)
    elif pack == "arcade":
        edge([(39, 104), (73, 104), (73, 82), (113, 82), (113, 57), (154, 57), (154, 38), (216, 38)], 4)
        for x, y in [(84, 32), (180, 90), (206, 68)]:
            draw.rectangle((x, y, x + 7, y + 7), fill=color)
    elif pack == "crt":
        edge([(69, 36), (187, 36), (198, 48), (198, 95), (187, 107), (69, 107),
              (58, 95), (58, 48), (69, 36)])
        for y in range(45, 104, 6):
            draw.line((68, y, 188, y), fill="#36552d")
        edge([(76, 72), (107, 72), (116, 63), (124, 85), (134, 58), (145, 72), (181, 72)], 2)
    elif pack == "skate":
        edge([(49, 93), (69, 101), (88, 97), (172, 50), (196, 44), (211, 31)], 4)
        for x, y in [(83, 107), (178, 62)]:
            draw.ellipse((x - 9, y - 9, x + 9, y + 9), outline=color, width=3)
        for x, y in [(179, 84), (204, 79), (215, 68)]:
            draw.line((x, y, x + 12, y - 7), fill="#c66954", width=2)
    elif pack == "lofi":
        edge([(50, 40), (204, 40), (214, 50), (214, 100), (42, 100), (42, 50), (50, 40)])
        draw.rectangle((66, 53, 190, 83), fill="#563545", outline=color, width=1)
        for x in (92, 164):
            draw.ellipse((x - 11, 57, x + 11, 79), outline=color, width=3)
            draw.ellipse((x - 3, 65, x + 3, 71), fill="#fff4d2")
        draw.line((105, 68, 151, 68), fill="#a97473", width=2)
    elif pack == "jazz":
        points = [(84, 99), (94, 57), (141, 43), (137, 71), (162, 74), (178, 60), (199, 76),
                  (189, 97), (146, 107), (107, 109), (84, 99)]
        draw.polygon(points, fill="#3c2937")
        edge(points)
        edge([(96, 65), (175, 39), (186, 42)], 4)
        for x in range(56, 81, 8):
            draw.line((x, 99, x + 22, 93), fill="#c08455")
    elif pack == "kalimba":
        edge([(57, 64), (77, 111), (179, 111), (199, 64)])
        for i, drop in enumerate((57, 47, 35, 25, 35, 47, 57)):
            x = 73 + i * 18
            edge([(x, 38), (x, 101 - drop // 2)], 3)
        edge([(128, 25), (128, 15)], 1)
    elif pack == "club":
        for x, h in [(36, 15), (58, 24), (80, 50), (102, 75), (124, 94),
                     (146, 74), (168, 51), (190, 28), (212, 12)]:
            draw.rectangle((x, 109 - h, x + 8, 109), fill=color if h >= 45 else "#76264b")
        edge([(31, 109), (224, 109)], 1)
    elif pack == "console":
        for i in range(4):
            inset = 13 * i
            edge([(60 + inset, 105), (103 + inset, 46 - 6 * i), (153 - inset, 46 - 6 * i),
                  (196 - inset, 105)], 2 if i < 3 else 1)
        draw.polygon([(128, 51), (134, 62), (128, 74), (122, 62)], fill="#f0f2ff")
    elif pack == "voice-bro":
        # Stage microphone with three angled grille bands.
        draw.rounded_rectangle((61, 37, 103, 96), radius=20, fill="#432e30", outline=color, width=3)
        for y in (47, 54, 61):
            draw.line((69, y + 3, 95, y), fill=color, width=2)
        draw.arc((51, 49, 113, 104), 0, 180, fill=color, width=3)
        edge([(82, 104), (82, 115), (100, 115)], 2)
        edge([(121, 74), (132, 74), (138, 62), (145, 88), (153, 43), (162, 96),
              (170, 61), (177, 82), (183, 70), (192, 74), (209, 74)])
    elif pack == "voice-neutral":
        edge([(51, 42), (205, 42), (205, 92), (89, 92), (69, 108), (69, 92),
              (51, 92), (51, 42)])
        for x, height in enumerate((3, 9, 15, 11, 4, 5, 13, 18, 8, 4, 9, 5)):
            xpos = 67 + 11 * x
            draw.line((xpos, 67 - height, xpos, 67 + height), fill=color, width=4)
    elif pack == "schwomp":
        im = mouth(im, color)
    else:
        edge([(99, 61), (118, 61), (140, 42), (140, 104), (118, 86), (99, 86), (99, 61)])
        edge([(154, 58), (178, 88)], 3)
    im.save(path, optimize=True)
