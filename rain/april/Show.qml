import QtQuick
import "words.js" as W

// The April prank, in one window it draws by itself. rain/april.py starts it and rain/april/shell.qml shows it.
//
// It only draws. It changes no setting, file, window or sound, takes no key somebody types elsewhere, and goes with its
// program. Every beat waits for its time and for the person; nobody who only watches waits for more than their own.
Item {
    id: show
    property var setup: ({})                    // from rain/april.py: palette, deck, font, root, calm, lineup, bar, clock, hour, pet
    property real speed: 1                      // tests run it faster
    property bool frozen: false                 // tests stop it for a picture
    signal keys(bool wanted)                    // a field was clicked, or left
    signal over(string how)                     // the last card was answered

    // ---- the look: the Deck being ridden, Pipe Up's own geometry
    readonly property var pal: Object.assign({
        bg: "#0b0d12", surface: "#161a22", fg: "#e8ecf4", muted: "#8b93a7", accent: "#38d9de", accent2: "#b669ff",
        rainbow: ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]
    }, setup.palette || {})
    readonly property var rainbow: pal.rainbow && pal.rainbow.length ? pal.rainbow : [pal.accent, pal.accent2]
    readonly property bool calm: !!setup.calm
    readonly property bool plain: GraphicsInfo.api === GraphicsInfo.Software   // no glow where the card can't draw it
    readonly property string face: setup.font || "Inter"
    readonly property string mono: "JetBrains Mono"
    readonly property string hud: hudFont.status === FontLoader.Ready ? hudFont.name : face
    FontLoader { id: hudFont; source: setup.root ? "file://" + setup.root + "/bouncer/fonts/chakra-petch/ChakraPetch-Medium.ttf" : "" }
    function asset(name) { return setup.root ? "file://" + setup.root + "/pipeup/assets/" + name : "" }
    function col(c) { return typeof c === "string" ? Qt.color(c) : c }
    function alpha(c, a) { c = col(c); return Qt.rgba(c.r, c.g, c.b, a) }
    function mix(a, b, f) { a = col(a); b = col(b); return Qt.rgba(a.r + (b.r - a.r) * f, a.g + (b.g - a.g) * f, a.b + (b.b - a.b) * f, a.a + (b.a - a.a) * f) }
    function rb(i) { return Qt.color(rainbow[((i % rainbow.length) + rainbow.length) % rainbow.length]) }
    // The loud colors of the later cards are nobody's Deck.
    readonly property var loud: ["#ff2d78", "#ffd400", "#00d26a", "#2d7dff", "#ff7a00"]
    readonly property real barHeight: setup.bar ?? 42
    property int ads: 0                         // the banners under the bar. Everything else stays below them
    readonly property real ceiling: barHeight + ads * 60
    readonly property real unit: Math.min(1, height / 720, width / 1200)

    // ---- the pace
    property real t: 0                          // seconds since the first card
    property real touched: -9                   // when somebody last clicked or typed in here
    property int acts: 0                        // what must finish first: the terms, a reel, Big Bro's answer
    readonly property int performing: acts + (field && t - touched < 6 ? 1 : 0)     // and somebody who types
    property int shown: 0                       // fake cards this run has shown
    property bool ended: false
    property bool pillUp: false
    property bool extrasPlayed: false
    property bool guarded: false
    property var next: (setup.lineup || []).slice()
    property var latest: null                   // the beat that came last
    property var cards: []                      // full cards on the screen, oldest first
    property var closes: []
    readonly property real hardStop: 180
    readonly property int most: 4
    signal beat(real dt)                        // ten times a second, for whoever is on the screen

    function touch() { touched = t }
    function clear(spare) {
        return performing === 0 && t - touched >= 1.5
            && (!latest || latest.answered || latest.name !== "crate" && t - latest.born >= (latest.name === "clock" ? 2 : 5))
    }
    Timer {
        interval: 100; repeat: true; running: !show.ended && !show.frozen
        onTriggered: {
            const dt = .1 * show.speed
            show.t += dt
            show.beat(dt)
            show.advance()
        }
    }
    // Nothing holds this up, not even somebody who never stops typing.
    Timer { interval: show.hardStop * 1000 / show.speed; running: !show.ended && !show.frozen; onTriggered: show.finish("stop") }
    function advance() {
        if (ended || !next.length || t < next[0][1] || !clear()) return
        const [name] = next[0]
        if (name === "pop-up-limit" && cards.some(c => c.name === "cancel" && !c.finished)) return
        next = next.slice(1)
        play(name)
        if (next.length && next[0][0] === "littlebro-sponsored") callPet()
    }
    readonly property var parts: ({license: licenseCard, corner: cornerLine, banner: bannerStrip, cookie: cookieCard, "bigbro-premium": bigbroCard,
        crate: crateCard, "littlebro-sponsored": littleBro, cancel: cancelCard, rgb: rgbCard, "pop-up-limit": planCard})
    function play(name) {
        const part = parts[name] || wordCard
        const made = part.createObject(name === "corner" ? floor : name === "littlebro-sponsored" ? front : stage, parts[name] ? {name: name} : {name: name, spec: W.cards[name]})
        made.born = t
        if (name === "extras") extrasPlayed = true
        if (name !== "corner") latest = made
        return made
    }
    // Full cards say when they come and go.
    function came(card) {
        ++shown
        cards = cards.concat([card])
        if (cards.filter(c => !c.leaving).length > most) {
            const old = cards.find(c => !c.leaving && !c.stays && c !== card) || cards.find(c => !c.leaving && c !== card && c.name !== "license")
            if (old) old.giveUp()
        }
    }
    function went(card) { cards = cards.filter(c => c !== card) }
    function closedByHand(card) {
        closes = closes.filter(at => t - at < 3).concat([t])
        if (guarded || ended || pillUp || !(t - card.born < .7 || closes.length >= 3)) return
        guarded = true
        play("broguard")
    }
    function anyParting() {
        const pool = W.partings.concat(extrasPlayed ? [W.lateParting] : [])
        return pool[Math.floor(Math.random() * pool.length)]
    }
    // The badge "now with AI" on everything fake, one a second.
    property int spread: 0
    property int badges: 0
    function badge() { return ++badges }

    // ---- fields: they take keys only after a click inside them, and count them. Nothing here reads which key it was.
    property var field: null
    function enter(who) { touch(); if (field === who) return; field = who; keys(true); listener.forceActiveFocus() }
    function leaveField() { if (!field) return; field = null; keys(false) }
    readonly property bool awake: Window.active // whether the keyboard is ours. A click anywhere else gives it back
    onAwakeChanged: if (!awake) leaveField()
    FocusScope {
        id: listener
        focus: true
        Keys.onPressed: event => {
            event.accepted = true
            if (event.key === Qt.Key_Escape) return show.leave()
            if (!show.field) return
            show.touch()
            if (event.matches(StandardKey.Paste)) show.field.paste()
            else if (event.key === Qt.Key_Backspace) show.field.back()
            else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) show.field.enter()
            else if (event.text !== "" && !(event.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))) show.field.key()
        }
    }

    // ---- the end
    property bool quiet: false
    property double endedAt: 0
    function leave() {
        // One press can arrive twice: from the desktop, and from a field that has the keyboard.
        if (ended) { if (Date.now() - endedAt > 400) answer("escape"); return }
        finish("escape")
    }
    function finish(how) {
        if (ended) return
        quiet = how === "quiet" || how === "escape" && !pillUp
        ended = true
        endedAt = Date.now()
        leaveField()
        for (const c of cards) c.destroy()
        cards = []
        const company = !quiet && !!pet && pet.stays()
        if (!pet && wire) wire.stop()
        for (const layer of [floor, stage, front, sheet]) for (const c of [...layer.children]) { if (c.afterwards) c.afterwards(); else c.destroy() }
        revealCard.createObject(top, {quiet: quiet, company: company})
    }
    function answer(how) { over(how) }
    function openTerms(section) {
        if (sheet.children.length) return
        touch()
        leaveField()
        termsSheet.createObject(sheet, {section: section})
    }
    // "Remind me later" is five seconds.
    function later() { laterAt = t + 5 }
    property real laterAt: 0
    onTChanged: if (laterAt && t >= laterAt && t - touched >= 1.5 && !performing && !ended) { laterAt = 0; licenseCard.createObject(stage, {again: true}).born = t }
    property var pill: null
    property var pet: null                      // Little Bro, while he is here
    readonly property int petTall: Math.round(112 * Math.max(.86, unit))
    readonly property var petSetup: Object.assign({desk: [width, height], height: petTall, density: Math.min(2, dpr), deck: setup.deck || null,
        half: pillHalf, lines: W.littlebro}, setup.pet || {})
    // The first time, a graphics driver takes seconds over him. So his program starts one card early.
    function callPet() { if (wire && !pet) { wire.start(); wire.write(JSON.stringify({warm: petSetup}) + "\n") } }
    property var wire: null                     // to the program that draws him. shell.qml has it
    property real dpr: 1
    readonly property real pillHalf: pillSize.advanceWidth / 2 + 22
    TextMetrics { id: pillSize; text: W.pill; font.family: show.face; font.pixelSize: 16; font.weight: Font.DemiBold }
    function spare() { quickCard.createObject(front, {name: "diagonals", order: 0}).born = t }
    function dropPill(x, y) {                   // from the crate, or with Little Bro behind it
        if (pillUp || ended) return null
        pillUp = true
        return pill = pillButton.createObject(front, x === undefined ? {} : {from: Qt.point(x, y)})
    }
    function buy() {                            // the plan chart sells one more pop-up
        const order = ["thanks", "smaller-pop-up", "blocker"], n = sold++
        if (n < order.length) quickCard.createObject(front, {name: order[n], order: n})
    }
    property int sold: 0

    Item { id: floor; anchors.fill: parent }
    Item { id: stage; anchors.fill: parent }
    Item { id: front; anchors.fill: parent }
    Item { id: sheet; anchors.fill: parent }
    Item { id: top; anchors.fill: parent }
    property alias last: last
    Item { id: last; anchors.fill: parent }     // Little Bro's last line, in front of the reveal
    // What takes clicks. Everywhere else the desktop does.
    function solid() {
        const out = []
        for (const layer of [floor, stage, front, sheet, top]) for (const c of layer.children) if (c.solids) out.push(...c.solids); else if (c.solid) out.push(c)
        return out
    }

    Component { id: licenseCard; License {} }
    Component { id: cornerLine; Corner {} }
    Component { id: bannerStrip; Banner {} }
    Component { id: cookieCard; Cookie {} }
    Component { id: wordCard; Words {} }
    Component { id: bigbroCard; BigBro {} }
    Component { id: crateCard; Crate {} }
    Component { id: littleBro; LittleBro {} }
    Component { id: cancelCard; Cancel {} }
    Component { id: rgbCard; Rgb {} }
    Component { id: planCard; Plans {} }
    Component { id: quickCard; Quick {} }
    Component { id: termsSheet; Terms {} }
    Component { id: revealCard; Reveal {} }
    Component { id: pillButton; Pill {} }
}
