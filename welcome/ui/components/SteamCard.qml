import QtQuick
import QtQuick.Effects
import qs
import "../Glyphs.js" as G

// Steam, streamlined: it installs first and updates itself in the background (hidden, on a special workspace) while
// the tour goes on. "Sign in to Steam now" brings Steam's OWN window forward: Steam asks for the username and
// password (and Steam Guard). Welcome never shows a password field and never sees, stores or logs a credential.
Item {
    id: sc
    property var steam: ({})          // app-queue status().steam (+ signed_in, installed)
    property var item: ({})           // status().items.steam
    property bool chosen: false
    property bool demo: false
    property bool busy: false
    signal signIn()
    implicitHeight: 112

    readonly property string pkg: item && item.state ? item.state : (steam.installed ? "done" : "")
    readonly property bool ready: pkg === "done" || !!steam.installed
    readonly property string phase: {
        if (steam.signed_in) return "signed in ✓ — Steam remembers you";
        if (!ready) {
            if (pkg === "queued") return "Steam is first in line";
            if (pkg === "downloading" || pkg === "installing") return pkg + " Steam · " + Math.round((item.progress || 0) * 100) + " %";
            if (pkg === "failed") return "Steam didn't install: " + (item.why || "see the app log");
            return chosen ? "Steam installs first when you press install" : "tick Steam above to set it up";
        }
        if (steam.prewarm === "needs-network") return "installed · finishes setting up once you're online";
        if (steam.client_phase === "downloading") return "updating itself in the background · " + (steam.percent || 0) + " %";
        if (steam.client_phase === "verifying") return "checking its files";
        if (steam.client_phase === "ready") return "ready to sign in";
        if (steam.prewarm === "started") return "warming up in the background";
        return "installed";
    }

    Chamfer {
        anchors.fill: parent
        cut: 14
        rainbowEdge: sc.ready && !sc.steam.signed_in
        edge: sc.steam.signed_in ? Theme.good : Theme.muted
        edgeOpacity: sc.ready ? 1 : 0.45
        doubleEdge: sc.ready && !sc.steam.signed_in
        inset: 5
        fill: Theme.alpha(Theme.mix(Theme.bg, Theme.rb(5), 0.12), 0.85)
    }
    Row {
        x: 20
        anchors.verticalCenter: parent.verticalCenter
        spacing: 18
        Text {
            text: G.g("brand-steam")
            font.family: Theme.fontGlyph; font.pixelSize: 46
            color: sc.ready ? Theme.hot : Theme.muted
            anchors.verticalCenter: parent.verticalCenter
            layer.enabled: sc.ready
            layer.effect: MultiEffect { shadowEnabled: true; shadowColor: Theme.rb(5); shadowBlur: 0.7; shadowOpacity: 0.9
                                        shadowHorizontalOffset: 0; shadowVerticalOffset: 0; blurMax: 22; autoPaddingEnabled: true }
        }
        Column {
            width: sc.width - 20 - 46 - 18 - btnCol.width - 44
            anchors.verticalCenter: parent.verticalCenter
            spacing: 4
            Row {
                spacing: 10
                Text { text: "Steam"; font.family: Theme.fontUi; font.pixelSize: 20 * Theme.ts; font.weight: Font.Black; color: Theme.hot }
                Text { text: sc.phase + (sc.demo && sc.ready ? "  (demo)" : ""); anchors.baseline: parent.children[0].baseline
                       font.family: Theme.fontHud; font.pixelSize: 13 * Theme.ts; font.letterSpacing: 1.2
                       color: sc.steam.signed_in ? Theme.good : (sc.steam.prewarm === "needs-network" || sc.pkg === "failed" ? Theme.warn : Theme.accent) }
            }
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                text: "Sign in now or at the end — it's optional. Steam's own window asks for your username and password "
                      + "(and a Steam Guard code if you use one). BrOS never sees, keeps or logs them."
                font.family: Theme.fontUi; font.pixelSize: 13 * Theme.ts
                color: Theme.muted
            }
        }
    }
    Column {
        id: btnCol
        anchors.right: parent.right; anchors.rightMargin: 22
        anchors.verticalCenter: parent.verticalCenter
        NeonButton {
            text: sc.steam.signed_in ? "open Steam" : "sign in to Steam now"
            glyph: G.g("brand-steam")
            primary: sc.ready && !sc.steam.signed_in && sc.steam.client_phase === "ready"
            enabled_: sc.ready && sc.steam.prewarm !== "needs-network" && !sc.busy
            onClicked: sc.signIn()
        }
    }
}
