import QtQuick
import QtQuick.Effects
import Quickshell
import qs
import qs.components
import "../Glyphs.js" as G

// Apps: bundles of Fit-style squircle tiles (deck-tinted glass, gloss, rim light), size and where it comes from
// on each, the BrOS pick star on recommended apps. Picks queue in the background; the rail shows progress afterwards.
Item {
    id: apps
    property var catalog: ({ bundles: [] })
    property var chosen: ({})              // id -> true
    property var status: ({ items: {} })
    property bool queued: false
    property bool signingIn: false
    readonly property bool realBackend: catalog.backend === "real" || status.backend === "real"
    readonly property var steamItem: (status.items || {}).steam || ({})
    readonly property var steam: status.steam || ({})
    readonly property bool steamReady: steamItem.state === "done" || !!steam.installed
    readonly property bool steamWanted: steamReady || !!chosen.steam || !!steamItem.state
    readonly property string steamChip: {
        if (!steamWanted || steam.signed_in) return "";
        if (steam.prewarm === "needs-network") return "Steam setup needs internet";
        if (steam.client_phase === "ready") return "Steam is ready to sign in";
        if (steam.client_phase === "downloading") return "Steam warming up · " + (steam.percent || 0) + " %";
        if (steam.prewarm === "started") return "Steam warming up";
        return "";
    }
    signal changed()
    signal said(string text, bool bad)
    signal opened()                   // a window that needs the screen and the keys

    function refresh() { Engine.call("apps_status", {}, function (r) { if (r.ok) apps.status = r.status; }); }
    function openApps(search) {
        if (Quickshell.env("HYPRBRO_NO_LIVE") === "1") {
            apps.said("(test) Apps would open here", false);
            return;
        }
        Quickshell.execDetached(["env", "HYPRBRO_APPS_QUERY=" + (search || ""), Quickshell.env("WELCOME_DIR") + "/../apps/bin/bro-apps"]);
        apps.opened();
    }
    function signIn() {
        signingIn = true;
        Engine.call("steam_sign_in", {}, function (r) {
            signingIn = false;
            if (!r.ok) apps.said(r.error, true);
            else apps.said(r.opened === "dry" ? "(test) Steam's window would come forward here" : "Steam's window is up: sign in there", false);
            if (r.ok && r.opened !== "dry") apps.opened();
            refresh();
        });
    }

    function load() {
        Engine.call("apps_catalog", {}, function (r) {
            if (!r.ok) return;
            catalog = r.catalog;
            var c = {};
            catalog.bundles.forEach(function (b) { b.items.forEach(function (it) { if (it.installed || it.chosen) c[it.id] = true; }); });
            chosen = c;
        });
    }
    function toggle(b, it) {
        if (it.installed || !it.available) return;
        var c = Object.assign({}, chosen);
        if (!b.multi) b.items.forEach(function (x) { if (!x.installed) delete c[x.id]; });
        if (c[it.id]) delete c[it.id]; else c[it.id] = true;
        chosen = c;
    }
    function picksOnly() {
        var c = {};
        catalog.bundles.forEach(function (b) { b.items.forEach(function (it) { if ((it.pick && it.available) || it.installed) c[it.id] = true; }); });
        chosen = c;
    }
    // Chosen and not on its way yet. One that failed can be tried again.
    function waiting(it) {
        var st = (status.items || {})[it.id];
        return !!chosen[it.id] && it.available && !it.installed && (!st || st.state === "failed" || st.state === "canceled");
    }
    function total() {
        var mb = 0, n = 0;
        catalog.bundles.forEach(function (b) { b.items.forEach(function (it) { if (waiting(it)) { mb += it.size_mb || 0; n++; } }); });
        return { mb: mb, n: n };
    }
    function install() {
        var ids = [];
        catalog.bundles.forEach(function (b) { b.items.forEach(function (it) { if (waiting(it)) ids.push(it.id); }); });
        if (!ids.length) return;
        Engine.call("apps_queue", { items: ids }, function (r) { if (r.ok) { status = r.status; queued = true; apps.changed() } else apps.said(r.error, true) });
    }
    function fmt(mb) { return mb >= 1000 ? (mb / 1000).toFixed(1) + " GB" : mb + " MB" }
    onVisibleChanged: if (visible && Engine.ready) { load(); refresh(); }

    ScrollCue { target: fl; z: 3 }
    Flickable {
        id: fl
        objectName: "viewport-apps"
        anchors.fill: parent
        anchors.rightMargin: 14
        contentHeight: col.height
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        Column {
            id: col
            width: fl.width
            spacing: 18
            NeonButton {
                text: "Open Apps"
                glyph: G.g("apps")
                onClicked: apps.openApps()
            }
            Repeater {
                model: apps.catalog.bundles
                Column {
                    id: bcol
                    width: col.width
                    spacing: 9
                    property var bundle: modelData
                    Row {
                        spacing: 10
                        Text { text: G.g(bundle.glyph || "apps"); font.family: Theme.fontGlyph; font.pixelSize: 17; color: Theme.rb(index); anchors.verticalCenter: parent.verticalCenter }
                        Text { Accessible.role: Accessible.Heading; Accessible.name: bundle.title; objectName: "lbl:bundle"; text: bundle.title.toUpperCase(); font.family: Theme.fontHud; font.pixelSize: 13 * Theme.ts; font.letterSpacing: 2.4; color: Theme.fg
                               anchors.verticalCenter: parent.verticalCenter }
                        Star { visible: !!bundle.star; size: 13; anchors.verticalCenter: parent.verticalCenter }
                        Text { Accessible.role: Accessible.StaticText; Accessible.name: text; text: bundle.blurb || ""; font.family: Theme.fontUi; font.pixelSize: 12 * Theme.ts; color: Theme.muted; anchors.verticalCenter: parent.verticalCenter }
                    }
                    SteamCard {
                        visible: bcol.bundle.id === "gaming"
                        width: Math.min(parent.width, 980)
                        steam: apps.steam
                        item: apps.steamItem
                        chosen: !!apps.chosen.steam
                        demo: !!apps.status.demo
                        busy: apps.signingIn
                        onSignIn: apps.signIn()
                        onOpenApps: apps.openApps("Steam")
                    }
                    Flow {
                        width: parent.width
                        spacing: 10
                        Repeater {
                            model: bundle.items
                            Item {
                                id: app
                                activeFocusOnTab: true
                                Accessible.role: Accessible.CheckBox
                                Accessible.name: it.name + (it.pick ? ", BrOS pick" : "")
                                Accessible.description: [state.text, it.blurb].filter(Boolean).join(". ")
                                Accessible.checkable: true
                                Accessible.checked: on
                                Accessible.onPressAction: apps.toggle(bcol.bundle, it)
                                Accessible.onToggleAction: apps.toggle(bcol.bundle, it)
                                Keys.onReturnPressed: apps.toggle(bcol.bundle, it)
                                Keys.onSpacePressed: apps.toggle(bcol.bundle, it)
                                onActiveFocusChanged: if (activeFocus) {
                                    const top = mapToItem(fl.contentItem, 0, 0).y;
                                    fl.contentY = Math.max(0, Math.min(top, Math.max(fl.contentY, top + height - fl.height)));
                                }
                                property var it: modelData
                                property bool on: !!apps.chosen[it.id]
                                property var st: (apps.status.items || {})[it.id]
                                readonly property int cols: Math.max(1, Math.floor((bcol.width + 10) / 262))
                                width: Math.floor((bcol.width - (cols - 1) * 10) / cols); height: 64
                                Chamfer {
                                    anchors.fill: parent
                                    cut: 10
                                    rainbowEdge: app.on && !app.it.installed
                                    edge: am.containsMouse || app.activeFocus ? Theme.accent : Theme.muted
                                    edgeOpacity: app.on || app.activeFocus ? 1 : (am.containsMouse ? 0.8 : 0.28)
                                    doubleEdge: app.on && !app.it.installed
                                    inset: 4
                                    fill: app.on ? Theme.alpha(Theme.accent, 0.12) : Theme.alpha(Theme.bg, 0.4)
                                }
                                // the squircle app tile (Fit's look: glass, gloss, rim light)
                                Item {
                                    id: sq
                                    x: 9; anchors.verticalCenter: parent.verticalCenter
                                    width: 44; height: 44
                                    Rectangle {
                                        id: plate
                                        anchors.fill: parent
                                        radius: 13
                                        gradient: Gradient {
                                            GradientStop { position: 0; color: Theme.mix(Theme.bg, Theme.rb(index + 3), 0.55) }
                                            GradientStop { position: 1; color: Theme.mix(Theme.bg, Theme.rb(index + 4), 0.18) }
                                        }
                                        border.color: Theme.alpha(Theme.hot, 0.28)
                                        border.width: 1
                                    }
                                    Rectangle { x: 3; y: 2; width: parent.width - 6; height: parent.height * 0.45; radius: 11
                                                gradient: Gradient { GradientStop { position: 0; color: Theme.alpha(Theme.hot, 0.28) } GradientStop { position: 1; color: "transparent" } } }
                                    Image {
                                        id: ic
                                        anchors.centerIn: parent
                                        width: 30; height: 30
                                        sourceSize.width: 64
                                        source: app.it.icon ? Quickshell.iconPath(app.it.icon, true) : ""
                                        visible: status === Image.Ready
                                        smooth: true
                                    }
                                    Text {
                                        anchors.centerIn: parent
                                        visible: !ic.visible
                                        text: G.g(app.it.glyph || "apps")
                                        font.family: Theme.fontGlyph; font.pixelSize: 23
                                        color: Theme.hot
                                    }
                                }
                                Column {
                                    anchors.left: sq.right; anchors.leftMargin: 11
                                    anchors.right: parent.right; anchors.rightMargin: 8
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: 2
                                    Row {
                                        spacing: 6
                                        Text { objectName: "lbl:app"; text: app.it.name; font.family: Theme.fontUi; font.pixelSize: 14 * Theme.ts; font.weight: Font.Bold
                                               color: app.on ? Theme.hot : Theme.fg; elide: Text.ElideRight; wrapMode: Text.Wrap; maximumLineCount: 2
                                               lineHeight: 0.92
                                               width: Math.min(implicitWidth, app.width - 9 - 44 - 11 - 8 - 18) }
                                        Star { visible: !!app.it.pick; size: 12; anchors.verticalCenter: parent.verticalCenter }
                                    }
                                    Text {
                                        id: state
                                        width: parent.width
                                        text: app.it.installed ? "already here" : !app.it.available ? "not included" :
                                              (app.st ? (app.st.state === "done" ? "installed" + (apps.status.demo ? " (demo)" : "") : app.st.state === "failed" ? app.st.why || "didn’t install"
                                                                 : app.st.state + (app.st.progress ? " " + Math.round(app.st.progress * 100) + " %" : ""))
                                                      : app.it.where === "flathub" ? "from Flathub" : apps.fmt(app.it.size_mb || 0) + (app.it.where === "stick" ? "  ·  on the stick" : "  ·  needs internet"))
                                        font.family: Theme.fontUi; font.pixelSize: 11 * Theme.ts
                                        color: app.it.installed ? Theme.good : app.it.available && app.it.where === "stick" ? Theme.accent : Theme.muted
                                        elide: Text.ElideRight
                                    }
                                }
                                // progress underline
                                Rectangle {
                                    visible: !!app.st && ["done", "canceled", "failed"].indexOf(app.st.state) < 0
                                    anchors.bottom: parent.bottom; anchors.bottomMargin: 2; x: 4
                                    height: 2; width: (parent.width - 8) * (app.st ? app.st.progress : 0)
                                    color: Theme.accent
                                }
                                ToolTipLine { visible: am.containsMouse; text: app.it.blurb || ""; anchors.bottom: parent.top; anchors.bottomMargin: 4 }
                                MouseArea { id: am; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: { app.forceActiveFocus(); apps.toggle(bcol.bundle, app.it) } }
                            }
                        }
                    }
                }
            }
        }
    }
    // progress (and Steam's warm-up) while Welcome is open: every 2 s on this chapter, every 6 s elsewhere; never
    // when nothing is queued on the stub
    Timer {
        interval: apps.visible ? 2000 : 6000; repeat: true
        running: Engine.ready && (apps.queued || apps.realBackend)
        onTriggered: apps.refresh()
    }
}
