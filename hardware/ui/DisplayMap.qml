import QtQuick
import "."

// Coordinates here and on the wire are logical pixels, including for rotated screens.
Item {
    id: map
    required property var screens
    required property string selected
    required property bool locked
    required property int extra
    signal picked(string port)
    signal placed(var arrangement)
    clip: true

    readonly property bool mirrored: screens.some(s => !!s.mirror)
    readonly property bool movable: !locked && !mirrored && boxes.length > 1
    function tint(n) {
        return ["#54f6ff", "#c096ff", "#ff77ae", "#ffca65", "#70ffc3"][(n - 1) % 5]
    }
    function box(s) {
        return {port: s.port, x: s.x, y: s.y,
                w: Math.round((s.transform % 2 ? s.height : s.width) / s.scale),
                h: Math.round((s.transform % 2 ? s.width : s.height) / s.scale)}
    }
    readonly property var boxes: {
        let end = 0
        return screens.filter(s => !s.off).map(s => {
            const b = box(s)
            // Copies share one desktop. Lay the physical panels out as a strip for selection.
            if (mirrored) { b.x = end; b.y = 0; end += b.w }
            return b
        })
    }
    function fit(list) {
        const minX = Math.min(...list.map(b => b.x))
        const minY = Math.min(...list.map(b => b.y))
        const span = Math.max(1, ...list.map(b => b.x + b.w - minX))
        const rise = Math.max(1, ...list.map(b => b.y + b.h - minY))
        const ratio = Math.max(.001, Math.min((width - 40) / span, (height - 28) / rise))
        return {ratio, x: (width - span*ratio)/2 - minX*ratio, y: (height - rise*ratio)/2 - minY*ratio}
    }
    // Fit the drop preview independently so reaching outside the original row
    // is visible without changing the coordinate system under the pointer.
    readonly property var base: fit(boxes)
    readonly property var frame: preview ? fit(preview) : base

    // Attach an output to its nearest free edge. Test aligned corners too: an
    // intervening screen may occupy the direct path. Always leave a mouse crossing.
    function nearest(b, fixed, tolerance) {
        let best = Infinity, result
        function consider(x, y) {
            const distance = Math.hypot(x - b.x, y - b.y)
            if (distance >= best || fixed.some(a => x < a.x+a.w && x+b.w > a.x &&
                                                     y < a.y+a.h && y+b.h > a.y)) return
            result = Object.assign({}, b, {x, y})
            best = distance
        }
        function along(v, size, start, length) {
            const reach = Math.min(80, size, length)
            const options = [start, start+length-size, Math.round(start+(length-size)/2)]
            if (!options.some(n => Math.abs(n-v) < tolerance))
                options.push(Math.max(start+reach-size, Math.min(v, start+length-reach)))
            return options
        }
        for (const a of fixed) {
            for (const y of along(b.y, b.h, a.y, a.h)) {
                consider(a.x-b.w, y)
                consider(a.x+a.w, y)
            }
            for (const x of along(b.x, b.w, a.x, a.w)) {
                consider(x, a.y-b.h)
                consider(x, a.y+a.h)
            }
        }
        return result
    }
    function join(pieces) {
        const remaining = pieces.slice(), fixed = [remaining.shift()]
        while (remaining.length) {
            let index = 0, next, best = Infinity
            remaining.forEach((b, i) => {
                const p = nearest(b, fixed, 0)
                const distance = Math.hypot(p.x-b.x, p.y-b.y)
                if (distance < best) { best = distance; next = p; index = i }
            })
            fixed.push(next)
            remaining.splice(index, 1)
        }
        return fixed
    }
    function arrange(list, pieces) {
        return list.map(s => {
            const b = pieces.find(p => p.port === s.port)
            return b ? Object.assign({}, s, {x: b.x, y: b.y}) : s
        })
    }
    function resize(list) {
        if (mirrored || boxes.length < 2) return list
        return arrange(list, join(list.filter(s => !s.off).map(box)))
    }
    function swap(b, other) {
        return join(boxes.map(p => p === b ? Object.assign({}, b, {x: other.x, y: other.y}) :
                                  p === other ? Object.assign({}, other, {x: b.x, y: b.y}) : p))
    }
    function arrow(b, dx, dy) {
        const others = boxes.filter(a => a !== b)
        const distance = a => Math.hypot(a.x-b.x, a.y-b.y)
        others.sort((a, c) => distance(a) - distance(c))
        const neighbor = others.find(a => dx ? (a.x-b.x)*dx > 0 && a.y+a.h > b.y && a.y < b.y+b.h
                                              : (a.y-b.y)*dy > 0 && a.x+a.w > b.x && a.x < b.x+b.w)
        if (neighbor) { placed(arrange(screens, swap(b, neighbor))); return }
        const a = others[0]
        const moved = Object.assign({}, b, {x: dx < 0 ? a.x-b.w : dx > 0 ? a.x+a.w : a.x,
                                           y: dy < 0 ? a.y-b.h : dy > 0 ? a.y+a.h : a.y})
        placed(arrange(screens, join([a, moved, ...others.slice(1)])))
    }
    property var preview: null
    property string dragging: ""
    onScreensChanged: cancel()
    onLockedChanged: cancel()
    function cancel() { dragging = ""; preview = null }
    function dropAt(b, dx, dy, cursor) {
        const moved = Object.assign({}, b, {x: b.x+Math.round(dx/base.ratio), y: b.y+Math.round(dy/base.ratio)})
        const others = boxes.filter(a => a !== b)
        const hit = others.find(a => Math.abs(cursor.x - base.x - (a.x+a.w/2)*base.ratio) < a.w*base.ratio*.32 &&
                                     Math.abs(cursor.y - base.y - (a.y+a.h/2)*base.ratio) < a.h*base.ratio*.36)
        if (hit) return swap(b, hit)
        const target = nearest(moved, others, 7/base.ratio)
        return join([target, ...others])
    }
    function focusFirst() {
        const idx = boxes.findIndex(b => b.port === selected)
        tiles.itemAt(Math.max(0, idx))?.forceActiveFocus(Qt.TabFocusReason)
    }

    Canvas {
        anchors.fill: parent
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onAvailableChanged: requestPaint()
        onPaint: {
            const c = getContext("2d")
            c.reset()
            c.fillStyle = "#466486"
            for (let x = (width/2)%22; x < width; x += 22)
                for (let y = (height/2)%22; y < height; y += 22)
                    c.fillRect(Math.floor(x), Math.floor(y), 1, 1)
        }
    }
    Repeater {
        id: tiles
        model: map.boxes.length
        delegate: Item {
            id: tile
            required property int index
            readonly property var b: map.boxes[index]
            readonly property var s: map.screens.find(item => item.port === b?.port)
            readonly property bool chosen: !!s && map.selected === s.port
            readonly property color hue: map.tint(s?.number || 1)
            readonly property bool lifted: map.dragging === s?.port
            readonly property var slot: map.preview?.find(a => a.port === b?.port) || b
            readonly property string caption: s?.internal ? "Laptop" : s?.port || ""
            objectName: "output-" + (s?.port || "")
            x: slot ? Math.round(map.frame.x + slot.x*map.frame.ratio) : 0
            y: slot ? Math.round(map.frame.y + slot.y*map.frame.ratio) : 0
            width: Math.round((b?.w || 0) * map.frame.ratio)
            height: Math.round((b?.h || 0) * map.frame.ratio)
            z: lifted ? 3 : chosen ? 2 : 1
            activeFocusOnTab: !map.locked
            Accessible.role: Accessible.RadioButton
            Accessible.name: "Display " + s?.number + ", " + s?.label + ", " + s?.port
            Accessible.description: map.movable ? "Use arrow keys to move. Tab selects the next display." : ""
            Accessible.checked: chosen
            Accessible.onPressAction: if (!map.locked) forceActiveFocus(Qt.TabFocusReason)
            onActiveFocusChanged: if (activeFocus && s) map.picked(s.port)
            Keys.onPressed: event => {
                if (event.key === Qt.Key_Escape && map.dragging) { map.cancel(); event.accepted = true; return }
                if (map.movable && event.key >= Qt.Key_Left && event.key <= Qt.Key_Down) {
                    if (!event.isAutoRepeat)
                        map.arrow(b, Number(event.key === Qt.Key_Right)-Number(event.key === Qt.Key_Left),
                                   Number(event.key === Qt.Key_Down)-Number(event.key === Qt.Key_Up))
                    event.accepted = true
                }
            }

            Canvas {
                anchors.fill: parent
                anchors.margins: -9
                readonly property var redraw: [width, height, tile.hue, tile.chosen, tile.activeFocus,
                                                pointer.containsMouse, tile.lifted]
                onRedrawChanged: requestPaint()
                onAvailableChanged: requestPaint()
                onPaint: {
                    const c = getContext("2d"), w = width-24, h = height-24, hue = tile.hue
                    c.reset()
                    if (w < 5 || h < 5) return
                    c.save()
                    c.translate(12, 12)
                    const k = Math.min(11, w*.1, h*.14)
                    function outline() {
                        c.beginPath()
                        for (const [x,y] of [[k,0],[w,0],[w,h-k],[w-k,h],[0,h],[0,k]]) c.lineTo(x,y)
                        c.closePath()
                    }
                    outline()
                    const lit = tile.chosen || pointer.containsMouse
                    if (lit) {
                        for (const n of [15, 10, 6]) {
                            c.lineWidth = n
                            c.strokeStyle = Qt.alpha(hue, .055)
                            c.stroke()
                        }
                    }
                    c.save()
                    c.clip()
                    const sky = c.createLinearGradient(0,0,w,h*.6)
                    sky.addColorStop(0,Qt.darker(hue,lit ? 2.6 : 4))
                    sky.addColorStop(.53,"#0c1932")
                    sky.addColorStop(1,Qt.darker(hue,lit ? 1.7 : 2.5))
                    c.fillStyle = sky
                    c.fillRect(0,0,w,h)
                    const dawn = c.createRadialGradient(w*.82,h*.52,0,w*.82,h*.52,w*.32)
                    dawn.addColorStop(0,Qt.alpha(hue,.86))
                    dawn.addColorStop(.48,Qt.alpha(hue,.2))
                    dawn.addColorStop(1,Qt.alpha(hue,0))
                    c.fillStyle = dawn
                    c.fillRect(0,0,w,h)
                    c.fillStyle = Qt.alpha("#020e2c",.18)
                    for (let y=2; y<h; y+=4) c.fillRect(0,y,w,1)
                    function fold(points, color) {
                        c.beginPath()
                        for (const [x,y] of points) c.lineTo(w*x,h*y)
                        c.closePath()
                        c.fillStyle = color
                        c.fill()
                    }
                    fold([[0,.83],[.25,.49],[.74,.91],[1,.27],[1,1],[0,1]], Qt.alpha(hue,.23))
                    fold([[.25,.49],[.74,.91],[.35,1]],Qt.alpha("#0a1230",.54))
                    fold([[0,.4],[.29,.86],[.55,.7],[.76,.81],[1,.6],[1,1],[0,1]],"#09162e")
                    fold([[0,.4],[.29,.86],[0,1]],Qt.alpha(hue,.29))
                    fold([[.76,.81],[1,.6],[1,1]],Qt.alpha(hue,.2))
                    fold([[.7,0],[1,0],[1,.37],[.46,.55]],Qt.alpha("#ffffff",.07))
                    fold([[0,.4],[.29,.86],[0,.43]],Qt.alpha(hue,.75))
                    fold([[.76,.81],[1,.6],[1,.62]],Qt.alpha(hue,.85))
                    c.fillStyle = Qt.alpha("#d9ffff", .76)
                    for (const [x,y] of [[.15,.3],[.28,.18],[.69,.23],[.79,.36],[.23,.42]]) {
                        c.fillRect(x*w-1.6, y*h, 4, 1)
                        c.fillRect(x*w, y*h-1.6, 1, 4)
                    }
                    c.restore()
                    outline()
                    c.lineWidth = tile.chosen ? 2.8 : 1.2
                    c.strokeStyle = Qt.alpha(hue, lit ? 1 : .72)
                    c.stroke()
                    if (tile.chosen) {
                        c.beginPath()
                        c.moveTo(0,h*.45); c.lineTo(0,k); c.lineTo(k,0); c.lineTo(w*.29,0)
                        c.moveTo(w,h*.55); c.lineTo(w,h-k); c.lineTo(w-k,h); c.lineTo(w*.71,h)
                        c.lineWidth = tile.activeFocus ? 3.4 : 2
                        c.strokeStyle = "white"
                        c.stroke()
                    }
                    c.restore()
                }
            }
            Column {
                anchors.centerIn: parent
                Ink {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: tile.s?.number || ""
                    font.weight: Font.Black
                    pixels: Math.max(10, Math.min(54, tile.height*.4, tile.width*.5))
                    style: Text.Outline
                    styleColor: "#151831"
                }
                Ink {
                    anchors.horizontalCenter: parent.horizontalCenter
                    visible: tile.height > 79 + map.extra*3 && implicitWidth < tile.width-23
                    text: tile.caption
                    color: "white"
                    pixels: 13 + map.extra
                    font.weight: Font.Bold
                    style: Text.Outline
                    styleColor: "#0b1227"
                }
            }
            MouseArea {
                id: pointer
                anchors.fill: parent
                enabled: !map.locked
                hoverEnabled: true
                preventStealing: true
                cursorShape: !map.movable ? Qt.PointingHandCursor : pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                property point origin
                onPressed: mouse => {
                    tile.forceActiveFocus(Qt.MouseFocusReason)
                    map.picked(tile.s.port)
                    origin = mapToItem(map, mouse.x, mouse.y)
                }
                onPositionChanged: mouse => {
                    if (!pressed || !map.movable || !tile.b) return
                    const p = mapToItem(map, mouse.x, mouse.y)
                    const dx = p.x-origin.x, dy = p.y-origin.y
                    if (Math.hypot(dx,dy) < 5 && !tile.lifted) return
                    map.dragging = tile.b.port
                    map.preview = map.dropAt(tile.b, dx, dy, p)
                }
                onCanceled: map.cancel()
                onReleased: {
                    const layout = map.preview
                    map.cancel()
                    if (layout && map.movable) map.placed(map.arrange(map.screens, layout))
                }
            }
        }
    }
}
