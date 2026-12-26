import QtQuick
import qs
import "../Glyphs.js" as G

// One option of a chapter, drawn by its layout: cards, tiles, big-tiles, chips, segmented, timeline, slider,
// hexes, button, toggle. Opt-in rows (glitch) stay folded behind a labeled header and ask before they stick.
Column {
    id: ov
    property var opt: ({})
    property var siblings: ({})        // option id -> current value (for `when`)
    property real avail: 520
    property bool busy: false
    signal pick(var value)
    signal tryIt(var value)
    signal previewed(var value)
    signal action()
    spacing: 10
    width: avail
    visible: whenOk()

    property bool unfolded: !opt.opt_in
    property bool compact: false       // a short screen (shell: under 860 logical px): flatter glyph cards
    property real maxHeight: 100000    // the room on one options page: a taller grid pages itself (‹ 1 / 3 ›)
    property int gpage: 0
    property real cellH: 0             // a tile's real height (set by the first tile once it is laid out)
    function setCell(h) { if (Math.abs(h - cellH) > 0.5) cellH = h }
    readonly property int rowsFit: cellH > 0 ? Math.max(1, Math.floor((maxHeight - grid.y + grid.spacing) / (cellH + grid.spacing))) : 1000
    readonly property int perPage: Math.max(1, grid.columns * rowsFit)
    readonly property int gpages: opt.choices ? Math.max(1, Math.ceil(opt.choices.length / perPage)) : 1
    onGpagesChanged: { if (gpage >= gpages) gpage = gpages - 1; showCurrent() }
    onOptChanged: showCurrent()
    function showCurrent() {
        if (!opt.choices || gpages <= 1) return;
        for (var i = 0; i < opt.choices.length; i++) if (eq(opt.choices[i].value, opt.current)) { gpage = Math.floor(i / perPage); return; }
    }
    property var pendingValue: undefined

    function whenOk() {
        if (!opt.when) return true;
        for (var k in opt.when) if (siblings[k] !== opt.when[k]) return false;
        return true;
    }
    function eq(a, b) {
        if (typeof a === "number" && typeof b === "number") return Math.abs(a - b) < 1e-6;
        return a === b || JSON.stringify(a) === JSON.stringify(b);
    }
    function choose(v) {
        if (eq(v, opt.current)) return;            // already in effect: nothing to run (an opt-in "no" never clobbers)
        if (opt.opt_in && opt.confirm && v !== (opt.choices.length ? opt.choices[0].value : undefined) && !eq(v, opt.current)) {
            pendingValue = v;
            return;
        }
        pick(v);
    }

    property int moves: 0
    Loader {
        active: ov.opt.id === "route" && !!ov.opt.paths
        visible: active
        width: parent.width
        sourceComponent: Component {
            TourChoice {
                opt: ov.opt
                compact: ov.compact
                moves: ov.moves
                onChoose: value => ov.choose(value)
            }
        }
    }

    // header
    Row {
        width: parent.width
        spacing: 10
        visible: !opt.paths && opt.layout !== "button" && opt.layout !== "slider"
        Text {
            activeFocusOnTab: !!opt.opt_in
            Accessible.role: opt.opt_in ? Accessible.Button : Accessible.Heading
            Accessible.name: (opt.label || "") + (opt.opt_in ? (ov.unfolded ? ", open" : ", closed") : "")
            Accessible.onPressAction: if (opt.opt_in) ov.unfolded = !ov.unfolded
            Keys.onReturnPressed: ov.unfolded = !ov.unfolded
            Keys.onSpacePressed: ov.unfolded = !ov.unfolded
            objectName: "lbl:opt"
            text: (opt.label || "").toUpperCase() + (opt.opt_in ? (ov.unfolded ? "  ▾" : "  ▸") : "")
            font.family: Theme.fontHud
            font.pixelSize: 12 * Theme.ts
            font.letterSpacing: 2.4
            color: activeFocus ? Theme.hot : opt.opt_in ? Theme.warn : Theme.label
            MouseArea { anchors.fill: parent; enabled: !!opt.opt_in; cursorShape: Qt.PointingHandCursor; onClicked: ov.unfolded = !ov.unfolded }
        }
        Row {
            visible: ov.gpages > 1 && grid.visible
            spacing: 4
            Chip { small: true; text: "‹"; Accessible.name: "Earlier choices"; enabled_: ov.gpage > 0; onClicked: ov.gpage-- }
            Text { Accessible.role: Accessible.StaticText; Accessible.name: "Page " + (ov.gpage + 1) + " of " + ov.gpages; objectName: "lbl:gpage"; text: (ov.gpage + 1) + " / " + ov.gpages; color: Theme.muted; font.family: Theme.fontHud; font.pixelSize: 12 * Theme.ts
                   anchors.verticalCenter: parent.verticalCenter; leftPadding: 4; rightPadding: 4 }
            Chip { small: true; text: "›"; Accessible.name: "More choices"; enabled_: ov.gpage < ov.gpages - 1; onClicked: ov.gpage++ }
        }
        Text {
            Accessible.role: Accessible.StaticText; Accessible.name: text
            visible: !opt.available
            text: opt.why || ""
            font.family: Theme.fontUi; font.pixelSize: 12 * Theme.ts; font.italic: true
            color: Theme.alpha(Theme.warn, 0.85)
        }
    }
    Text {
        Accessible.role: Accessible.StaticText; Accessible.name: text
        visible: (opt.help || "") !== "" && opt.layout !== "button" && ov.unfolded && opt.layout !== "slider"
        width: parent.width
        text: opt.help || ""
        wrapMode: Text.WordWrap
        font.family: Theme.fontUi; font.pixelSize: 13 * Theme.ts
        color: Theme.label
    }

    // ---------------------------------------------------------------- cards / tiles / big tiles
    Grid {
        id: grid
        visible: !opt.paths && ov.unfolded && ["cards", "tiles", "big-tiles"].indexOf(opt.layout) >= 0
        width: parent.width
        readonly property bool glyphs: !!opt.choices && opt.choices.length > 0 && !opt.choices.some(function (c) { return c.image; })
        readonly property bool glyphCards: opt.layout === "cards" && glyphs
        columns: opt.cols ? Math.max(1, Math.min(opt.cols, Math.floor((width + spacing) / 96))) : opt.layout === "big-tiles" ? 2 : (glyphCards ? Math.min(4, opt.choices.length)
                 : (opt.layout === "cards" ? 3 : (glyphs ? Math.min(5, Math.max(3, opt.choices.length)) : (opt.choices && opt.choices.length > 6 ? 4 : 3))))
        spacing: 14
        property real cw: (width - (columns - 1) * spacing) / columns
        Repeater {
            id: gridRep
            model: grid.visible ? (ov.gpages > 1 ? opt.choices.slice(ov.gpage * ov.perPage, (ov.gpage + 1) * ov.perPage) : opt.choices) : []
            Tile {
                width: grid.cw
                index_: index + ov.gpage * ov.perPage
                // deferred: setting cellH synchronously re-entered rowsFit while it was still propagating
                // (gpages -> a new grid page -> a new first tile -> cellH -> rowsFit: a binding loop)
                onHeightChanged: if (index === 0 && height > 0) Qt.callLater(ov.setCell, height)
                Component.onCompleted: if (index === 0 && height > 0) Qt.callLater(ov.setCell, height)
                title: modelData.label || String(modelData.value)
                sub: modelData.help || ""
                image: modelData.image || ""
                anim: modelData.anim || ""
                optInMotion: !!modelData.opt_in || !!opt.opt_in
                glyph: G.g(modelData.glyph || (opt.layout === "cards" ? "star" : "sparkle"))
                ratio: opt.ratio ? opt.ratio : !modelData.image ? (grid.glyphCards ? (ov.compact ? 2.1 : 1.45) : 1.5) : 16 / 9
                glyphPx: modelData.glyph_px || 0
                selected: ov.eq(modelData.value, opt.current)
                pick: !!modelData.pick
                showSub: opt.show_sub !== false
                subLines: opt.id === "deck" ? 2 : 1
                tryText: opt.try_label || "see it live"
                tryable: opt.try
                busy: ov.busy && selected
                enabled_: opt.available
                onClicked: ov.choose(modelData.value)
                onTried: ov.tryIt(modelData.value)
            }
        }
    }

    // ---------------------------------------------------------------- chips / segmented / timeline / toggle
    Flow {
        id: flow
        visible: ov.unfolded && (["chips", "segmented", "timeline"].indexOf(opt.layout) >= 0 || opt.type === "toggle") && opt.layout !== "slider"
        width: parent.width
        spacing: opt.layout === "segmented" ? 0 : 8
        Repeater {
            model: flow.visible ? (opt.type === "toggle" ? [{ value: true, label: "On" }, { value: false, label: "Off" }] : opt.choices) : []
            Chip {
                text: modelData.label || String(modelData.value)
                glyph: modelData.glyph ? G.g(modelData.glyph) : ""
                selected: ov.eq(modelData.value, opt.current)
                pick: opt.type === "toggle" ? ov.eq(modelData.value, opt.pick) : !!modelData.pick
                enabled_: opt.available
                small: opt.layout === "timeline"
                tint: opt.opt_in ? Theme.warn : Theme.accent
                onClicked: { ov.choose(modelData.value); if (opt.try && opt.try_action === undefined && opt.layout !== "segmented") {} }
            }
        }
    }
    // free text (Bouncer's slide text, the welcome line): any words, applied with Enter or "use it"
    Row {
        id: freeRow
        visible: ov.unfolded && !!opt.text && opt.available
        spacing: 8
        readonly property bool custom: typeof opt.current === "string" && opt.current !== "" &&
            !(opt.choices || []).some(function (c) { return ov.eq(c.value, opt.current) || String(c.label || "").toLowerCase() === String(opt.current).toLowerCase(); })
        Item {
            width: Math.min(340, ov.avail - useBtn.width - 8); height: 40
            Chamfer {
                anchors.fill: parent
                cut: Theme.chamferSmall
                rainbowEdge: freeRow.custom
                edge: field.activeFocus ? Theme.accent : Theme.muted
                edgeOpacity: field.activeFocus || freeRow.custom ? 1 : 0.4
                doubleEdge: field.activeFocus
                inset: 3.5
                fill: Theme.alpha(Theme.bg, 0.5)
            }
            TextInput {
                id: field
                activeFocusOnTab: true
                Accessible.name: (opt.label || "") + ", your own words"
                anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14
                verticalAlignment: TextInput.AlignVCenter
                clip: true
                text: freeRow.custom ? opt.current : ""
                color: Theme.hot
                selectionColor: Theme.alpha(Theme.accent, 0.5)
                font.family: Theme.fontUi; font.pixelSize: 15 * Theme.ts
                maximumLength: (opt.text && opt.text.max_chars) || 120
                onAccepted: if (text.trim() !== "") ov.pick(text.trim())
            }
            Text {
                anchors.fill: field
                verticalAlignment: Text.AlignVCenter
                visible: field.text === "" && !field.activeFocus
                text: (opt.text && opt.text.placeholder) || "or type your own"
                color: Theme.alpha(Theme.muted, 0.85); font.family: Theme.fontUi; font.pixelSize: 14 * Theme.ts; font.italic: true
                elide: Text.ElideRight
            }
            MouseArea { anchors.fill: parent; cursorShape: Qt.IBeamCursor; onClicked: field.forceActiveFocus() }
        }
        NeonButton { id: useBtn; text: "use it"; quiet: true; enabled_: field.text.trim() !== ""; onClicked: ov.pick(field.text.trim()) }
    }
    // the try row for chip options that can be tried (effects, saver)
    Row {
        visible: ov.unfolded && opt.try && (opt.layout === "chips" || opt.type === "toggle")
        spacing: 8
        NeonButton { text: opt.try_label || "try it"; glyph: G.g("player-play"); quiet: true; onClicked: ov.tryIt(opt.current) }
    }

    // ---------------------------------------------------------------- slider
    NeonSlider {
        visible: opt.layout === "slider"
        width: parent.width
        label: opt.label || ""
        from: opt.min || 0
        to: opt.max || 1
        step: opt.step || 0.05
        unit: opt.unit || ""
        value: typeof opt.current === "number" ? opt.current : (opt.min || 0)
        pickValue: typeof opt.pick === "number" ? opt.pick : NaN
        onMoved: v => ov.previewed(v)
        onCommitted: v => ov.pick(v)
    }

    // ---------------------------------------------------------------- hexes (Peace Out pucks)
    Row {
        id: hexes
        visible: opt.layout === "hexes"
        spacing: 6
        Repeater {
            model: hexes.visible ? opt.choices : []
            Hex {
                width: (ov.avail - 3 * 6) / 4
                size: Math.min(96, (ov.avail - 18) / 4 * 0.8)
                glyph: G.g(modelData.glyph || "star")
                title: modelData.label
                sub: modelData.help || ""
                tint: Theme.rb(index * 2 + 3)
                selected: ov.eq(modelData.value, opt.current)
                pick: !!modelData.pick
                onClicked: ov.choose(modelData.value)
            }
        }
    }

    // ---------------------------------------------------------------- action
    Row {
        visible: opt.layout === "button" || opt.type === "action"
        spacing: 10
        NeonButton {
            text: opt.label || ""
            glyph: G.g("player-play")
            enabled_: opt.available
            onClicked: ov.action()
        }
        Text { Accessible.role: Accessible.StaticText; Accessible.name: text; visible: !opt.available; text: opt.why || ""; color: Theme.alpha(Theme.warn, 0.85); font.family: Theme.fontUi; font.pixelSize: 12
               anchors.verticalCenter: parent.verticalCenter }
    }
    Text {
        Accessible.role: Accessible.StaticText; Accessible.name: text
        visible: (opt.layout === "button" || opt.type === "action") && (opt.help || "") !== ""
        width: parent.width
        text: opt.help || ""
        wrapMode: Text.WordWrap
        font.family: Theme.fontUi; font.pixelSize: 12 * Theme.ts
        color: Theme.muted
    }

    // ---------------------------------------------------------------- the opt-in confirm
    Row {
        visible: ov.pendingValue !== undefined
        spacing: 10
        Text { Accessible.role: Accessible.StaticText; Accessible.name: text; onVisibleChanged: if (visible && text) Accessible.announce(text); text: opt.confirm || ""; color: Theme.warn; font.family: Theme.fontUi; font.pixelSize: 13 * Theme.ts; width: ov.avail - 200
               wrapMode: Text.WordWrap; anchors.verticalCenter: parent.verticalCenter }
        Chip { text: "Keep it"; small: true; tint: Theme.warn; onClicked: { ov.pick(ov.pendingValue); ov.pendingValue = undefined } }
        Chip { text: "Nah"; small: true; onClicked: ov.pendingValue = undefined }
    }
}
