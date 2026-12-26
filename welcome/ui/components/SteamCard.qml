import QtQuick
import QtQuick.Effects
import qs
import "../Glyphs.js" as G

// Release-provisioned Steam updates itself in the background (hidden, on a special workspace) while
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
    signal openApps()
    implicitHeight: 112

    readonly property string pkg: item && item.state ? item.state : (steam.installed ? "done" : "")
    readonly property bool available: steam.prewarm !== "unavailable"
    readonly property bool ready: available && (pkg === "done" || !!steam.installed)
    readonly property string phase: {
        if (!available) return "not included";
        if (steam.signed_in) return "signed in ✓ — Steam remembers you";
        if (!ready) {
            if (pkg === "queued") return "Steam is first in line";
            if (pkg === "downloading" || pkg === "installing") return pkg + " Steam · " + Math.round((item.progress || 0) * 100) + " %";
            if (pkg === "failed") return "Steam didn't install: " + (item.why || "see the app log");
            return chosen ? "Steam installs first when you press install" : "tick Steam above to set it up";
        }
        if (steam.prewarm === "needs-network") return "in BrOS · finishes setting up once you're online";
        if (steam.client_phase === "downloading") return "updating itself in the background · " + (steam.percent || 0) + " %";
        if (steam.client_phase === "verifying") return "checking its files";
        if (steam.client_phase === "ready") return "ready to sign in";
        if (steam.prewarm === "started") return "getting ready in the background";
        return "in BrOS";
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
                width: parent.width
                spacing: 10
                Text { Accessible.role: Accessible.Heading; Accessible.name: text; id: steamTitle; text: "Steam"; font.family: Theme.fontUi; font.pixelSize: 20 * Theme.ts; font.weight: Font.Black
                       color: sc.available ? Theme.hot : Theme.muted }
                Text { Accessible.role: Accessible.StaticText; Accessible.name: text; text: sc.phase + (sc.demo && sc.ready ? "  (demo)" : ""); anchors.baseline: parent.children[0].baseline
                       width: Math.max(0, parent.width - steamTitle.width - parent.spacing); elide: Text.ElideRight
                       font.family: Theme.fontHud; font.pixelSize: 13 * Theme.ts; font.letterSpacing: 1.2
                       color: !sc.available ? Theme.muted : sc.steam.signed_in ? Theme.good : (sc.steam.prewarm === "needs-network" || sc.pkg === "failed" ? Theme.warn : Theme.accent) }
            }
            Text {
                Accessible.role: Accessible.StaticText; Accessible.name: text
                width: parent.width
                wrapMode: Text.WordWrap
                text: !sc.available ? "This BrOS installation doesn't include Steam. Get it in Apps." :
                      (sc.steam.client_phase === "ready" || sc.steam.signed_in ? "" : "Steam gets its own files from Valve once. ")
                      + "Sign in now or at the end — it's optional. Steam's own window asks for your username and password "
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
            text: !sc.available ? "Get Steam" : sc.steam.signed_in ? "open Steam" : "sign in to Steam now"
            glyph: G.g(sc.available ? "brand-steam" : "apps")
            primary: sc.ready && !sc.steam.signed_in && sc.steam.client_phase === "ready"
            enabled_: !sc.available || (sc.ready && sc.steam.prewarm !== "needs-network" && !sc.busy)
            onClicked: sc.available ? sc.signIn() : sc.openApps()
        }
    }
}
