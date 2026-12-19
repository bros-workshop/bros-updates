"""Original BrOS desktop scores. One line per event, in listening order.

Each gesture is onset/[instrument:]pitch/duration[/velocity]. Times are in
milliseconds and velocity is linear percent. + voices a chord, > draws a
continuous slide. A bare pitch selects that pack's lead instrument.
"""

BOOK = {
    # Upright answers a vibraphone. The brush moves into the beat like a
    # breath. The same Dm7 G7 Cmaj9 voicing opens the long and short versions.
    "jazz": """
login 0/bass:D2/348 48/F4+C5/335/70 220/brush:D3/244/22 377/bass:G2/263/90 413/B3+F4/245/70 578/A4/148/58 714/bass:C3/521 758/E4+B4+D5/641/80
notification 0/B4/146/75 105/E5/187/92
lock 0/bass:E2/229 135/rim:G4/102/78
charger-in 0/bass:D3/144 91/bass:F3>A3/209/85 158/A4/173/47
unlock 0/bass:B2/236 94/E4+A4/282/76 163/D5/304/56
volume-tick 0/rim:B4/52
screenshot 0/rim:D4/76 46/rim:A4/89/75 64/G4/135/54
charger-out 0/A4/141/63 87/bass:A3>D3/204
low-battery 0/bass:Eb3/202 240/bass:E3/218/87 255/Bb3/203/46
update-available 0/bass:A2/157 119/bass:Bb2/152/84 264/bass:B2/240 297/D4+F4+A4/331/72
deck 0/bass:E2/207 123/Bb3+D4/247/78 193/G4/232/68
send-level 0/bass:C3/273 24/G4+Bb4/246/70
denied 0/mute:Ab3>G3/115 148/mute:G3>Eb3/159/92
power-menu 0/bass:A2/245 40/rim:D4/88/53
sleep 0/E4+B4/431 70/brush:D3/316/22 222/bass:A2/347/64
logout 0/bass:G2/177 155/bass:Gb2/159/86 325/bass:F2/324 365/A3+E4/384/73
reboot 0/bass:G2/179 159/bass:B2/144/82 353/bass:C3/244 390/E4+G4/294/64
shutdown 0/bass:C3/206 174/bass:B2/155/75 336/bass:C2/546 346/G3+E4/512/67 462/brush:D3/283/18
kickflip 0/rim:F4/74 71/bass:A2/129 183/Eb4/146/82
window-open 0/rim:G4/61 36/B4/66/75
window-close 0/bass:G3/115 25/brush:D3/78/42
workspace 0/bass:F3>A3/98
usb-in 0/rim:G4/62 53/D5/141/87
usb-out 0/D5/108 91/rim:G4/92/90
welcome 0/bass:D2/444 49/F4+C5/466/75 352/bass:F2/284/78 487/brush:D3/315/26 601/bass:A2/183/69 784/bass:G2/412 832/B3+F4/426/75 1064/D5/223/52 1173/bass:Ab2/228/77 1427/bass:G2/181 1589/bass:C3/470 1641/E4+B4+D5/714/80 2108/bass:B2/294/74 2255/G4/198/55 2421/bass:C3/602 2496/G3+B3+E4+A4/1024/83
""",
    # Warm tape piano. Shell voicings keep the top of the chord open.
    # The opening melody descends D–C–A against a delayed Gm7 to Fmaj9.
    "lofi": """
login 0/G3+F4+Bb4/741 47/D5/504/59 407/C5/258/54 621/F3+E4+G4/942 683/A4/818/71 715/dust:F3/624/10
notification 0/E4/172 118/G4+C5/214/78
lock 0/stop:D3+F4+A4/332
charger-in 0/F3/169 112/A3+C4+G4/271/93
unlock 0/A3/185 134/F3+D4+G4/346/91
volume-tick 0/C5/65
screenshot 0/key:G4/64 41/E4+A4/142/80
charger-out 0/C4+E4/179 94/E4>Bb3/214/85
low-battery 0/E4+F4/189/85 264/F4/260
update-available 0/A3+D4/244 129/G4/139/65 261/G3+C4+E4/328
deck 0/C4+E4/179 134/D4+G4/246/85 182/A4/219/52
send-level 0/D3+A3+E4/287
denied 0/C#4+G4/115 161/C4+Gb4/131/88
power-menu 0/C3+E3+Bb3/307
sleep 0/Bb3+F4+A4/631 215/D4/414/50
logout 0/F3+E4+A4/377 294/D3+F4+A4+C5/512/81
reboot 0/F3+Ab3+C4/253 372/F3+A3+C4+G4/467
shutdown 0/stop:F3+A3+C4+E4/1242 44/stop:A4/1034/40 48/dust:F3/833/8
kickflip 0/G3/147 96/C4/139/76 160/D4/182/87
window-open 0/A4/108
window-close 0/F4>D4/123
workspace 0/G4/99 32/key:C4/50/28
usb-in 0/key:G4/69 51/E5/141/78
usb-out 0/E5/100 81/key:G4/86/82
welcome 0/D3+F4+A4+C5/1157 18/dust:F3/2788/12 539/E5/367/52 873/G3+F4+Bb4/880 942/D5/636/66 1427/Bb4/325/57 1736/C3+E4+Bb4/837 1824/G4/455/54 2293/A4/240/56 2571/F3+E4+G4/1239 2653/A4+C5/1124/58
""",
    # A short and a long pulse recur as the opening pickup, then in half time.
    "arcade": """
login 0/C4/94 73/G4/159 221/A4/93/78 302/C5/180 326/triangle:C3/273/73 476/E5/264/72
notification 0/G4/79 78/D5/149/90
lock 0/G4/72 65/E4/72/85 131/triangle:C4/107
charger-in 0/triangle:C4/119 95/G4/154/88
unlock 0/triangle:C4/96 81/E4/83 152/C5/164/86
volume-tick 0/triangle:G4/54
screenshot 0/B4/49 36/F4/49 80/triangle:D5/87
charger-out 0/G4/92/85 94/triangle:C4/143
low-battery 0/E4/139 191/E4/72/85 269/triangle:D4/157
update-available 0/C4/87 77/G4/166 229/D5/93/75 310/E5/157/70
deck 0/F4/115 80/A4/99/80 162/D4+B4/165/88
send-level 0/triangle:G3/223 23/D4+G4/153
denied 0/F#4/86 132/F4/96 139/triangle:B3/99/68
power-menu 0/triangle:A3/205 41/E4/106/64
sleep 0/A4/144/80 118/E4/158/72 234/triangle:A3/292
logout 0/E5/101/79 92/C5/97 185/A4/121/81 291/triangle:G4/223
reboot 0/G4/100 89/C4/114/84 278/C4/78 345/G4/162
shutdown 0/C5/93 73/G4/159 221/E4/93/80 302/triangle:C3/346 316/C4/191/56
kickflip 0/E4/72 58/G4/76 108/C5/82 178/G4/116
window-open 0/E4/55 47/G4/60
window-close 0/G4/57 51/triangle:E4/70
workspace 0/triangle:D4/95 36/A4/55/45
usb-in 0/triangle:G4/53 40/triangle:C5/86
usb-out 0/triangle:C5/53 53/triangle:G4/85
welcome 0/C4/94 73/G4/159 221/A4/93/78 302/C5/180 326/triangle:C3/273/73 476/E5/251/72 701/triangle:F3/251 731/A4/97 811/C5/166 1036/triangle:G3/297 1109/B4/97/78 1190/D5/172 1376/G4/93/84 1525/triangle:C3/652 1537/C4/165 1683/G4/286 1915/E4+C5/503/78
""",
    # Glass. A water drop and a lighter reflection. Leave on two
    # staggered dyads, switch off in one low bloom with no extra attacks.
    "glass": """
login 0/D4/509 128/A4/433/72 291/E5/362/61 466/F#4+A4+D5/653/93
notification 0/A4/164 106/B4/187/85 130/F#5/148/34
lock 0/A4/157 79/D4/187
charger-in 0/E4/151 92/B4+F#5/236/79
unlock 0/D4/193 89/A4/219/80 152/D5/251/64
volume-tick 0/F#5/59
screenshot 0/frost:C5/71 44/G5/157/81
charger-out 0/B4>G4/209 94/E4/188/75
low-battery 0/G4+F#4/176 252/F#4/223
update-available 0/E4/175 156/G4/189/82 302/D5+E4/301
deck 0/G4+D5/201 148/A4+E5/238/93
send-level 0/D4+A4+E5/292
denied 0/C#4+D4/147 154/frost:D4/96/76
power-menu 0/E4+B4/286 49/frost:E5/138/25
sleep 0/F#4+C#5/434 220/E4/472/70
logout 0/A4+E5/303 253/D4+A4/379/89
reboot 0/E4/193 143/C#4/171/86 329/A4+A3/382
shutdown 0/B3+F#4/897 43/D4/579/60 50/frost:B3/645/23
kickflip 0/C#5/113 89/E5>A4/238
window-open 0/A4>D5/106
window-close 0/E4>A3/117
workspace 0/F#4/76 36/C#5/76/61
usb-in 0/frost:F#4/81 56/D5/129
usb-out 0/D5/114 96/frost:F#4/92
welcome 0/D4/1131 254/A4/709/72 577/E5/666/63 891/F#4+A4+D5/914 1524/B4/546/80 1827/A4/462/62 2223/G3+D4/1271 2391/A4/1081/61 2619/F#4+B4/1154/68
""",
    # CRT. A tuning coil draws a pitch arc. A narrow soft halo follows.
    "crt": """
login 0/relay:E4/113/52 31/A2>E3/464 338/B3/414/68 475/E4/521/62 492/hiss:E4/361/14
notification 0/relay:B3/90/67 69/E4/224 105/B4/157/53
lock 0/E3>B2/192 123/relay:G3/95/34
charger-in 0/C3>G3/265 154/C4/179/59
unlock 0/B2>E3/184 81/halo:A3/313 171/E4/245/54
volume-tick 0/relay:B4/55
screenshot 0/hiss:E4/92/52 48/relay:C4/137
charger-out 0/C4>G3/217 96/halo:C3/195/69
low-battery 0/B2+C3/189 251/B2+C3/221/89
update-available 0/E3/173 148/relay:E4/79/68 225/A3+C#4/305
deck 0/F3>A3/239 53/hiss:B3/233/25 152/B3+F#4/241/75
send-level 0/A2/125 102/E3/195
denied 0/G#3+D4/137 166/G#3>D3/129/93
power-menu 0/halo:A2/246 24/E3/182/65
sleep 0/E3+B3/552 48/hiss:E3/375/10
logout 0/E3/203 152/A2/274/88 341/relay:B3/133/65
reboot 0/E3>B2/183 264/relay:B3/82/57 277/B2>E3/278
shutdown 0/G3>C3/732 42/hiss:C3/558/20 201/halo:C3/594/65
kickflip 0/G3>D4>G3/337 108/hiss:G4/146/21
window-open 0/E3>A3/116
window-close 0/A3>E3/122 36/hiss:E3/76/29
workspace 0/B3/104
usb-in 0/relay:A4/70 47/B3>D4/129
usb-out 0/D4>B3/113 102/relay:A4/69
welcome 0/relay:E4/114/50 45/A2>E3/782 449/halo:B2/985/74 537/hiss:A4/865/10 971/B3/1094/81 1147/E4/897/60 1630/A3/896 2129/B3+D#4+G#4/1447/82
""",
    # Skate. Every pitched sound is the same slab at different strike
    # positions. Let the wheels decelerate through the last impact.
    "skate": """
login 0/wheel:G2>D3/453/77 151/G3/169 265/rail:D3/319/59 580/axle:G2/271 644/D3/177/65
notification 0/A3/122/79 101/D4/184 127/axle:D3/121/27
lock 0/G3/114/83 52/axle:D3/154
charger-in 0/D3/158 97/A3/208/89 134/wheel:G2>D3/176/50
unlock 0/wheel:D3/331/72 78/A3/115 207/E4/152/85
volume-tick 0/D4/53
screenshot 0/B3/67 49/E4/114
charger-out 0/A3/132 91/D3/173 125/wheel:D3>G2/151/39
low-battery 0/axle:G2/166 177/D3/103/65 328/axle:G2/191
update-available 0/G3/141 142/D4/151/81 261/E4/202 287/wheel:D3/165/44
deck 0/D3/144 96/A3/135/86 222/D4/214
send-level 0/G3/118 79/rail:D3/201/46 154/D4/149/68
denied 0/rail:E3/156/52 19/E3/84/63 139/axle:C3/126
power-menu 0/axle:A2/218 20/E3/114/48
sleep 0/wheel:D3>A2/457 79/G3/145/42
logout 0/axle:D3/152 93/wheel:D3>G2/524/85
reboot 0/D3/162 154/axle:A2/172/83 302/wheel:G2>D3/317/88
shutdown 0/wheel:A2>F2/661 266/rail:C3>F2/439/66 497/axle:F2/166/62
kickflip 0/D4/106 84/rail:G3/184/56 270/axle:G2/185
window-open 0/B3/93
window-close 0/axle:D3/117
workspace 0/wheel:G3/106
usb-in 0/A3/66 47/E4/118
usb-out 0/E4/79 71/A3/123
welcome 0/wheel:G2>D3/1088 502/G3/181 692/rail:D3/581/61 1314/axle:G2/272 1421/D3/197/56 1651/wheel:D3>G2/1411 2102/G3/172 2249/D4/161/85 2431/E4/244 2820/axle:G2/289 2881/G3/315/68
""",
    # Kalimba. Alternating thumbs around a center tine.
    "kalimba": """
login 0/C4/306 94/E4/315/70 221/G4/368/94 411/D5/389/73 609/A4/424/56 704/E4+G4/491
notification 0/E4/143/84 105/A4/195
lock 0/G4/132 86/C4/154
charger-in 0/C4/135 89/G4/205 135/C5/165/59
unlock 0/C4/167 83/E4/174/81 175/G4/255
volume-tick 0/D5/63
screenshot 0/G4/69 42/D5/134
charger-out 0/C5/121 88/G4/121/84 164/C4/162
low-battery 0/A3/183 236/A3/226 259/E4/192/45
update-available 0/E4/193 111/A4/213/86 252/D5+G4/309
deck 0/E4+A4/216 129/G4+C5/236/85
send-level 0/C4/223 44/G4/207/86 86/D5/188/57
denied 0/E4+D4/111 139/D4/135
power-menu 0/A3+E4/257
sleep 0/A4/315 173/G4/289/72 333/E4/316/65
logout 0/C5/195 146/A4/195/78 290/E4/178/70 409/G4/297
reboot 0/G4/167 123/C4/151 291/E4/126/85 379/G4/237
shutdown 0/G4/277 214/E4/256/85 411/C4/405/75 446/G3/356/62
kickflip 0/E4/107 66/A4/129 136/D5/117/78 215/A4/146/65
window-open 0/A4/99
window-close 0/E4/114
workspace 0/G4/76 39/A4/72/70
usb-in 0/G4/85 51/C5/147
usb-out 0/C5/83 61/G4/144
welcome 0/C4/582 249/E4/473/75 418/G4/531 634/D5/552/79 912/A4/433/69 1123/E4+G4/587 1491/C4/425 1636/G4/485/74 1847/C5/468/89 2041/E5/375/71 2233/D5/455/78 2545/G3+C4/731 2628/E4/629/77 2776/G4+C5/719/70
""",
    # Club. The upper note in each bass response is part of the score.
    # A short clave on the offbeat reads even when the kick falls away.
    "club": """
login 0/kick:G1/206 61/G2/331/89 155/hat:D4/94/37 185/clave:D4/81/62 313/chop:Bb3+D4/184/82 477/kick:D2/177/87 520/D3/224 640/hat:D4/86/37 677/chop:F3+A3/235/84 802/G2/316
notification 0/clave:G4/91/70 83/chop:D4+G4/175
lock 0/kick:G1/164 9/chop:G3/112/73 114/clave:D4/85/57
charger-in 0/G2/172 11/clave:G3/75/54 112/chop:D4/188 123/D3/167/80
unlock 0/G2/246 95/clave:D4/83/60 157/chop:G3+Bb3+D4/206
volume-tick 0/clave:D4/56
screenshot 0/clave:F4/63 46/clave:Bb4/111
charger-out 0/chop:D4/131 91/D3>G2/213 128/clave:G3/91/53
low-battery 0/G2/156 14/chop:Ab3/129/65 245/G2/193 267/chop:G3/164/71
update-available 0/kick:G1/149 19/chop:G3/126 154/clave:D4/79/76 264/chop:Bb3+F4/251 303/F2/234/87
deck 0/chop:F3+C4/172 145/kick:G1/205 175/chop:G3+Bb3+D4/211
send-level 0/G2/247 31/chop:Bb3+D4/168/83
denied 0/chop:Ab3+D4/106 142/chop:G3+Db4/122
power-menu 0/kick:D2/213 31/chop:A3/193/63
sleep 0/F2>D2/442 56/chop:A3/289/69
logout 0/chop:D4/133 162/chop:Bb3/153 303/clave:G3/85/63 386/G2/274
reboot 0/kick:D2/164 38/chop:A3/133/74 309/kick:G1/181 340/chop:G3+D4/212
shutdown 0/kick:G1/242 22/chop:G3+D4/269 196/G2>D2/518 253/chop:F3/297/58
kickflip 0/clave:G3/79 83/chop:D4/144 182/kick:G1/165
window-open 0/chop:D4/104
window-close 0/chop:G3/117
workspace 0/clave:G3/68 44/chop:D4/62/64
usb-in 0/clave:G3/71 54/chop:G4/128
usb-out 0/chop:G4/97 86/clave:G3/86
welcome 0/kick:G1/242 65/G2/477/86 186/hat:D4/113/37 201/clave:D4/103/65 372/chop:Bb3+D4/236 560/hat:D4/107/34 597/clave:G4/105/64 748/kick:D2/231 790/D3/381 935/hat:D4/127/36 957/chop:F3+A3/248/87 1296/clave:D4/112/77 1310/hat:D4/101/33 1499/kick:G1/246 1562/G2/447/85 1686/hat:D4/120/35 1846/chop:G3+Bb3/311 2058/hat:D4/124/33 2074/chop:D4/202/75 2253/kick:F1/242 2292/F2/294 2440/hat:D4/109/34 2476/clave:C4/109/75 2701/G2/593 2732/chop:G3+Bb3+D4/513
""",
    # Console. A slow pad makes room around a small, fast on-screen reply.
    "console": """
login 0/D3+A3+E4/1158 135/star:A4/421/67 474/F#4/867/85 754/star:E5/546/48 924/G3+D4/811/89
notification 0/star:G4/177 107/star:D5/202/90
lock 0/star:F#4/109 82/D3/193
charger-in 0/D3>A3/277 143/star:E4/206/74
unlock 0/star:D4/146 91/A3+E4/316 180/star:F#4/233/62
volume-tick 0/star:D5/56
screenshot 0/star:A4/69 41/star:E5/124/81
charger-out 0/star:A4/183 112/star:E4/185/91
low-battery 0/B3+C4/196 264/B3/229 291/star:B3/153/55
update-available 0/star:D4/181 145/star:A4/147/87 251/E4+G4/369
deck 0/D4+A4/231 148/G3+B3/271 221/star:D5/177/48
send-level 0/star:D4/108 79/star:F#4/116/86 167/star:A4/147
denied 0/gate:C4+F#4/106 144/gate:B3+F4/124/92
power-menu 0/A3+E4/339
sleep 0/B3+F#4/586 174/D4/446/74
logout 0/star:A4/213 172/star:F#4/222/81 327/D3+A3/487
reboot 0/A3>D3/246 312/D3>A3/322 409/star:E4/217/71
shutdown 0/D3+A3+F#4/908 187/A3>D3/746/75
kickflip 0/star:A4>D5>A4/275 151/E4/192/66
window-open 0/star:E4>A4/109
window-close 0/star:G4>D4/126
workspace 0/A3+E4/120
usb-in 0/star:A4/82 56/star:C#5/121
usb-out 0/star:C#5/83 61/star:A4/123
welcome 0/D3+A3+E4/2214 201/star:A4/784/65 594/F#4/1437/69 985/star:E5/536/58 1552/star:B4/619/55 1853/G3+D4/1939 2227/A4/1473/71 2583/star:D5/884/62 2741/B3+F#4/1413/67
""",
}
