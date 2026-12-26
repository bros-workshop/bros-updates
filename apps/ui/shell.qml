import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

ShellRoot {
    id: app
    readonly property string root: Quickshell.env("HYPRBRO_ROOT")
    property var palette: ({})
    readonly property color base: palette.bg || "#0b1018"
    readonly property color panel: palette.surface || "#171e29"
    readonly property color ink: palette.fg || "#eef3ff"
    readonly property color muted: Qt.tint(ink, Qt.alpha(palette.muted || "#8b93a7", 0.78))
    readonly property color accent: palette.accent || "#45ded7"
    readonly property color accent2: palette.accent2 || "#ae79ff"
    readonly property color problem: palette.warn || "#ffcf65"
    readonly property color danger: actionTone(palette.bad || "#ff8585")
    readonly property color caution: contrast(problem, panel) >= 4.5 ? problem : ink
    property string face: "Inter"
    property bool yours: false
    property string submitted: Quickshell.env("HYPRBRO_APPS_QUERY")
    property var selected: null
    property bool offline: false
    property bool flatpakMissing: false
    readonly property int lineSpacing: 6
    property bool confirmingRemoval: false
    property bool cancelPending: false
    readonly property bool canCancelDownload: operation === "add" && detail.startsWith("Downloading ")
    property bool ready: false
    property real percent: -1
    property var rows: []
    property string status: ""
    property string error: ""
    property string detail: ""
    property string operation: ""
    property string activeRef: ""
    property string activeScope: ""
    property bool preserveStatus: false
    property string wanted: ""
    readonly property bool changing: ["add", "remove", "refresh", "import", "use"].includes(operation)

    function luminance(color) {
        const linear = v => v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
        return 0.2126 * linear(color.r) + 0.7152 * linear(color.g) + 0.0722 * linear(color.b);
    }

    function contrast(a, b) {
        const x = luminance(a);
        const y = luminance(b);
        return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
    }

    function actionTone(preferred: color): color {
        const gap = Math.abs(accent.hslHue - preferred.hslHue);
        if ((accent.hslSaturation < 0.2 || Math.min(gap, 1 - gap) >= 0.12) &&
                contrast(preferred, Qt.tint(panel, Qt.alpha(preferred, 0.15))) >= 4.5)
            return preferred;
        // Warm amber remains distinct from the pink and red deck accents.
        return "#ffe38a";
    }

    function portableSize(bytes) {
        if (bytes < 1000)
            return bytes + " B";
        if (bytes < 1000000)
            return Math.round(bytes / 1000) + " KB";
        return (bytes / 1000000).toFixed(1) + " MB";
    }

    function deckPath() {
        const state = Quickshell.env("HYPRBRO_STATE") ||
            (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/hyprbro";
        return Quickshell.env("HYPRBRO_DECK") || state + "/deck.json";
    }

    FileView {
        id: deck
        path: app.deckPath()
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: {
            try {
                const value = JSON.parse(text());
                app.palette = value.palette || {};
                app.face = (value.fit?.font_ui || "Inter").replace(/ \d+$/, "");
            } catch (e) {}
        }
    }

    Component.onCompleted: {
        field.text = submitted;
        reloadRows(false);
    }

    function selectInstalled(entry) {
        app.selected = Object.assign({}, app.selected ?? {}, entry);
        app.ready = false;
        app.confirmingRemoval = false;
        app.error = "";
        app.status = "";
        dispatch("details", entry.ref, entry.scope, false);
    }

    function closeDetails() {
        app.selected = null;
        app.confirmingRemoval = false;
        app.ready = false;
        app.error = "";
        app.status = "";
    }

    function showTab(owned) {
        if (worker.running || (yours && owned))
            return;
        closeDetails();
        if (!owned && !yours) {
            field.text = "";
            submitted = "";
        }
        yours = owned;
        reloadRows(false);
        if (!yours)
            Qt.callLater(() => { if (!app.yours && !app.selected) field.forceActiveFocus(Qt.TabFocusReason); });
    }

    function search() {
        if (worker.running)
            return;
        closeDetails();
        submitted = field.text.trim();
        reloadRows(false);
    }

    // Apps was asked for again while it is open. An add or remove in progress stays on screen.
    IpcHandler {
        target: "apps"
        function find(words: string): void { app.find(words) }
    }

    function find(words) {
        if (!words || changing)
            return;
        field.text = words;
        if (worker.running) {
            wanted = words;
            return;
        }
        yours = false;
        search();
    }

    function reloadRows(keep, reloadCatalog = false) {
        if (!keep)
            offline = false;
        if (!keep) {
            rows = [];
            status = "";
            error = "";
        }
        if (yours)
            dispatch("list", "", "", keep);
        else if (submitted)
            dispatch("search", submitted, "", keep, reloadCatalog);
        else
            dispatch("browse", "", "", keep, reloadCatalog);
    }

    function dispatch(action, ref, scope, keep, reloadCatalog = false) {
        if (worker.running)
            return;
        operation = action;
        activeRef = ref;
        activeScope = scope;
        confirmingRemoval = false;
        cancelPending = false;
        preserveStatus = keep;
        detail = "";
        percent = -1;
        if (!keep) {
            error = "";
            status = "";
        }
        worker.command = [root + "/apps/bin/bro-apps", action, "--json"]
            .concat(reloadCatalog ? ["--reload-catalog"] : [])
            .concat(action === "import" ? ["--portable-kind", scope] : scope ? ["--scope", scope] : [])
            .concat(ref ? ["--", ref] : []);
        worker.running = true;
    }

    Process {
        id: worker
        stdout: SplitParser {
            onRead: data => {
                try {
                    const event = JSON.parse(data);
                    if (event.offline)
                        app.offline = true;
                    if (event.rows !== null) {
                        if (app.operation === "details") {
                            const entry = event.rows[0];
                            if (entry.installed && !app.selected) {
                                app.selected = null;
                                Qt.callLater(() => app.reloadRows(false));
                            } else {
                                app.selected = Object.assign({}, app.selected ?? {}, entry);
                            }
                        } else {
                            app.flatpakMissing = !!event.flatpak_missing;
                            app.rows = event.rows;
                        }
                    }
                    if (event.progress && !app.cancelPending) {
                        app.detail = event.message;
                        app.percent = event.percent ?? -1;
                    } else if (event.error) {
                        app.error = event.message;
                    } else if (!app.preserveStatus && !event.flatpak_missing && event.message) {
                        app.status = event.message;
                    }
                } catch (e) {
                    app.error = "Could not read the app manager’s response.";
                }
            }
        }
        onExited: (code, exitStatus) => {
            const action = app.operation;
            const ref = app.activeRef;
            const refresh = app.changing;
            app.operation = "";
            app.detail = "";
            app.percent = -1;
            if (code !== 0 && !app.error)
                app.error = "The app manager stopped before finishing.";
            if (code === 0 && action === "add" && app.selected) {
                app.selected = Object.assign({}, app.selected, { installed: true });
                app.rows = app.rows.map(row => row.ref === ref ? Object.assign({}, row, { installed: true }) : row);
                app.ready = true;
            } else if (code === 0 && action === "use" && app.selected) {
                // The games are in BrOS's Steam. Offer to remove the app they came from.
                app.selected = Object.assign({}, app.selected, { movable: false, moved: app.status });
                app.confirmingRemoval = app.selected.scope === "user";
                Qt.callLater(() => backButton.forceActiveFocus(Qt.TabFocusReason));
            } else if (refresh && code === 0 && (action === "remove" || !app.selected)) {
                app.selected = null;
                Qt.callLater(() => app.reloadRows(true));
            }
            if (app.wanted) {
                const words = app.wanted;
                app.wanted = "";
                Qt.callLater(() => app.find(words));
            }
        }
    }

    Window {
        id: win
        visible: true
        title: "Apps · BrOS"
        width: 740
        height: 550
        minimumWidth: 570
        minimumHeight: 390
        color: app.base
        onClosing: close => {
            close.accepted = !app.changing;
            if (close.accepted)
                Qt.quit();
        }

        FileDialog {
            id: portableFile
            property string kind: "appimage"
            title: kind === "appimage" ? "Choose an AppImage" : "Choose the app’s executable"
            nameFilters: kind === "appimage" ? ["AppImages (*.AppImage *.appimage)"] : ["All files (*)"]
            onAccepted: app.dispatch("import", selectedFile.toString(), kind, false)
        }

        Shortcut {
            sequences: ["Return", "Escape"]
            enabled: app.confirmingRemoval && app.selected?.scope === "portable"
            onActivated: app.confirmingRemoval = false
        }

        Popup {
            id: portablePicker
            anchors.centerIn: Overlay.overlay
            width: Math.min(win.width - 48, 460)
            padding: 20
            modal: true
            dim: true
            focus: true
            Overlay.modal: Rectangle { color: Qt.alpha(app.base, 0.75) }
            background: Rectangle {
                color: app.panel
                border.color: app.accent
            }
            contentItem: ColumnLayout {
                spacing: 12
                Says {
                    Layout.fillWidth: true
                    color: app.ink
                    font.family: app.face
                    font.pixelSize: 20
                    font.weight: Font.DemiBold
                    text: "Add a portable app"
                }
                Says {
                    Layout.fillWidth: true
                    color: app.muted
                    font.family: app.face
                    font.pixelSize: 14
                    wrapMode: Text.WordWrap
                    text: "Apps copies the app into your account. It runs with its own files and no network access."
                }
                AppButton {
                    Layout.fillWidth: true
                    text: "Choose an AppImage"
                    accent: app.accent; ink: app.ink
                    prominent: true
                    onClicked: {
                        portablePicker.close();
                        portableFile.kind = "appimage";
                        portableFile.open();
                    }
                }
                AppButton {
                    Layout.fillWidth: true
                    text: "Choose an executable"
                    accent: app.accent; ink: app.ink
                    onClicked: {
                        portablePicker.close();
                        portableFile.kind = "folder";
                        portableFile.open();
                    }
                }
                Says {
                    Layout.fillWidth: true
                    color: app.muted
                    font.family: app.face
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                    text: "For an unpacked app, Apps copies its entire folder."
                }
                AppButton {
                    text: "Cancel (Esc)"
                    accent: app.accent; ink: app.ink
                    onClicked: portablePicker.close()
                }
            }
        }

        Rectangle {
            id: content
            anchors.fill: parent
            color: app.base

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 24
                spacing: 16

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 9
                    Says {
                        text: "Apps"
                        Layout.fillWidth: true
                        font.family: app.face
                        font.pixelSize: 33
                        font.weight: Font.DemiBold
                        color: app.ink
                    }
                    AppButton {
                        text: "Discover"; accent: app.accent; ink: app.ink
                        prominent: !app.yours; selected: !app.yours; enabled: !worker.running
                        onClicked: app.showTab(false)
                    }
                    AppButton {
                        text: "Your apps"; accent: app.accent; ink: app.ink
                        prominent: app.yours; selected: app.yours; enabled: !worker.running
                        onClicked: app.showTab(true)
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 2
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0; color: app.accent }
                        GradientStop { position: 0.48; color: app.accent2 }
                        GradientStop { position: 1; color: Qt.alpha(app.accent2, 0.12) }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    visible: !app.yours && !app.selected
                    TextField {
                        id: field
                        Layout.fillWidth: true
                        Layout.preferredHeight: 41
                        font.family: app.face
                        font.pixelSize: 15
                        placeholderText: "Search apps by name or purpose"
                        Accessible.name: placeholderText
                        placeholderTextColor: app.muted
                        color: app.ink
                        selectByMouse: true
                        focus: true
                        leftPadding: 14
                        readOnly: worker.running
                        onAccepted: app.search()
                        background: Rectangle {
                            color: app.panel
                            border.width: 1
                            border.color: field.activeFocus ? app.accent : Qt.alpha(app.ink, 0.16)
                        }
                    }
                    AppButton {
                        text: "Search"; accent: app.accent; ink: app.ink
                        prominent: true; enabled: !worker.running
                        onClicked: app.search()
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: false
                    visible: app.flatpakMissing && !app.selected
                    spacing: 12
                    Rectangle {
                        Layout.preferredWidth: 3
                        Layout.fillHeight: true
                        color: app.caution
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Says {
                            color: app.caution
                            font.family: app.face
                            font.pixelSize: 15
                            font.weight: Font.DemiBold
                            text: "Flatpak is missing"
                        }
                        Says {
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            color: app.ink
                            font.family: app.face
                            font.pixelSize: 14
                            text: "This page can’t check or manage Flatpak apps. You can still browse and use portable apps."
                        }
                    }
                    AppButton {
                        text: "Check again"; accent: app.accent; ink: app.ink
                        enabled: !worker.running
                        onClicked: app.reloadRows(false)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    visible: app.yours && !app.selected
                    Says {
                        Layout.fillWidth: true
                        color: app.muted
                        font.family: app.face
                        font.pixelSize: 14
                        text: app.flatpakMissing ? (app.rows.some(row => row.scope === "native") ? "Steam and portable apps" : "Portable apps")
                            : app.rows.length === 1 ? "1 installed app" : app.rows.length + " installed apps"
                    }
                    AppButton {
                        text: "Add portable app"; accent: app.accent; ink: app.ink
                        prominent: app.flatpakMissing
                        selected: portablePicker.opened
                        enabled: !worker.running
                        onClicked: portablePicker.open()
                    }
                    AppButton {
                        visible: !app.flatpakMissing
                        text: "Check and update Flatpak apps"; accent: app.accent; ink: app.ink
                        prominent: true; enabled: !worker.running && app.rows.some(row => row.scope === "user")
                        onClicked: app.dispatch("refresh", "", "", false)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    visible: app.offline && !app.selected
                    Says {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        font.family: app.face
                        color: app.problem
                        font.pixelSize: 14
                        text: "Offline. You can open installed apps. Connect to install or refresh."
                    }
                    AppButton {
                        text: "Try again"; accent: app.accent; ink: app.ink
                        enabled: !worker.running
                        onClicked: app.reloadRows(false, true)
                    }
                }

                ScrollView {
                    id: detailView
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: !!app.selected
                    contentWidth: availableWidth
                    clip: true
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    ScrollBar.vertical.policy: ScrollBar.AsNeeded

                    Rectangle {
                        width: Math.max(0, Math.min(680, detailView.availableWidth - 12))
                        height: detailContent.implicitHeight + 44
                        color: app.panel
                        border.color: Qt.alpha(app.ink, 0.16)

                        ColumnLayout {
                            id: detailContent
                            anchors.top: parent.top
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.margins: 22
                            spacing: app.lineSpacing
                            RowLayout {
                                spacing: 12
                                Image {
                                    visible: status === Image.Ready
                                    Layout.preferredWidth: 42
                                    Layout.preferredHeight: 42
                                    source: app.selected?.icon || ""
                                    fillMode: Image.PreserveAspectFit
                                }
                                Says {
                                    Layout.fillWidth: true
                                    font.family: app.face
                                    font.pixelSize: 23
                                    font.weight: Font.DemiBold
                                    color: app.ink
                                    textFormat: Text.PlainText
                                    text: app.selected?.name || ""
                                }
                            }
                            Says {
                                Layout.fillWidth: true
                                color: app.ink
                                font.family: app.face
                                font.pixelSize: 15
                                wrapMode: Text.WordWrap
                                textFormat: Text.PlainText
                                text: app.selected?.description || ""
                            }
                            Says {
                                Layout.fillWidth: true
                                font.family: app.face
                                font.pixelSize: 14
                                color: app.muted
                                textFormat: Text.PlainText
                                wrapMode: Text.WordWrap
                                visible: !app.selected?.installed || !!app.selected?.publisher
                                text: (app.selected?.publisher || "Publisher not listed") + " · Flathub"
                                    + (app.selected?.verified ? " verified" : "")
                            }
                            Says {
                                Layout.fillWidth: true
                                color: app.ink
                                font.family: app.face
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                textFormat: Text.PlainText
                                visible: !!app.selected?.size || (!!app.selected && !app.selected.installed)
                                text: app.selected?.size
                                    ? app.selected.size + " app download. The first app may take longer to download."
                                    : "Download size unavailable."
                            }
                            Says {
                                Layout.fillWidth: true
                                color: app.muted
                                font.family: app.face
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                textFormat: Text.PlainText
                                visible: !!app.selected?.access || app.selected?.scope === "portable"
                                text: app.selected?.scope === "portable"
                                    ? "Portable app · " + (app.selected.kind === "appimage" ? "AppImage" : "App folder") +
                                        " · " + app.portableSize(app.selected.size_bytes)
                                    : app.selected?.access ? "Declared access · " + app.selected.access : ""
                            }
                            Says {
                                Layout.fillWidth: true
                                visible: !!app.selected?.installed && !!app.selected?.access &&
                                    app.selected.scope !== "portable"
                                color: app.muted
                                font.family: app.face
                                font.pixelSize: 13
                                wrapMode: Text.WordWrap
                                text: "Your settings and permissions granted while using the app can change its access."
                            }
                            Says {
                                Layout.fillWidth: true
                                visible: !!app.selected?.movable && !app.changing
                                color: app.ink
                                font.family: app.face
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                text: "BrOS comes with Steam now. Your games, saves and sign-in can move over in a moment. Everything stays on this drive, and nothing is downloaded again."
                            }
                            Says {
                                Layout.fillWidth: true
                                visible: !!app.selected && (!app.selected.installed || app.ready)
                                color: app.ink
                                font.family: app.face
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                text: "Installs in your account. No system changes or password."
                            }
                            Says {
                                Layout.fillWidth: true
                                visible: !!text
                                color: app.error || app.confirmingRemoval ? app.caution : app.accent
                                font.family: app.face
                                font.pixelSize: 15
                                font.weight: Font.DemiBold
                                wrapMode: Text.WordWrap
                                textFormat: Text.PlainText
                                id: said
                                onTextChanged: if (visible && said.text) Accessible.announce(said.text)
                                text: app.error || app.detail || (app.confirmingRemoval && app.selected?.moved
                                    ? app.selected.moved + " Remove the other Steam? Nothing you need is left in it."
                                    : app.confirmingRemoval
                                    ? "Remove " + (app.selected?.name || "") + "? " +
                                        (app.selected?.scope === "portable"
                                            ? "Apps removes its copy and launcher. Your app data stays in your account."
                                            : "Your app data will be kept.")
                                    : app.ready ? (app.selected?.name || "") + " is ready." : app.status)
                            }
                            ProgressBar {
                                Layout.fillWidth: true
                                visible: app.changing
                                indeterminate: app.changing && app.percent < 0
                                from: 0
                                to: 100
                                value: Math.max(0, app.percent)
                                palette.base: app.base
                                palette.highlight: app.accent
                            }
                            RowLayout {
                                Layout.topMargin: 10
                                spacing: 8
                                AppButton {
                                    visible: !app.confirmingRemoval && !app.canCancelDownload &&
                                        !(app.cancelPending && worker.running)
                                    text: app.selected?.installed ? "Open" : app.error ? "Try again" : "Install"
                                    accent: app.accent; ink: app.ink
                                    prominent: !app.selected?.movable
                                    enabled: !worker.running
                                    onClicked: {
                                        if (app.selected.installed)
                                            app.dispatch("open", app.selected.ref, app.selected.scope, false);
                                        else
                                            app.dispatch("add", app.selected.ref, "user", false);
                                    }
                                }
                                AppButton {
                                    visible: !!app.selected?.movable && !app.confirmingRemoval
                                    text: "Use the Steam in BrOS"; accent: app.accent; ink: app.ink
                                    prominent: true
                                    enabled: !worker.running
                                    onClicked: app.dispatch("use", "steam", "", false)
                                }
                                AppButton {
                                    visible: app.yours && app.selected?.scope === "user" && !app.confirmingRemoval &&
                                        !app.selected?.movable
                                    text: "Check and update"; accent: app.accent; ink: app.ink
                                    enabled: !worker.running
                                    onClicked: app.dispatch("refresh", app.selected.ref, "user", false)
                                }
                                AppButton {
                                    id: backButton
                                    text: app.confirmingRemoval ? "Keep app" : "Back"
                                    prominent: app.confirmingRemoval
                                    selected: app.confirmingRemoval && activeFocus
                                    accent: app.accent; ink: app.ink
                                    enabled: !worker.running
                                    onClicked: {
                                        if (app.confirmingRemoval)
                                            app.confirmingRemoval = false;
                                        else
                                            app.closeDetails();
                                    }
                                }
                                AppButton {
                                    visible: app.canCancelDownload || app.cancelPending && worker.running
                                    text: "Cancel"; accent: app.accent; ink: app.ink
                                    enabled: !app.cancelPending
                                    onClicked: {
                                        app.cancelPending = true;
                                        app.detail = "Canceling download…";
                                        worker.signal(2);
                                    }
                                }
                                Item { Layout.fillWidth: true }
                                AppButton {
                                    id: removeButton
                                    visible: app.yours && ["user", "portable"].includes(app.selected?.scope)
                                    text: app.confirmingRemoval ? "Remove" : "Remove app…"
                                    accent: app.danger; ink: app.danger
                                    prominent: app.confirmingRemoval && app.selected?.scope !== "portable"
                                    enabled: !worker.running
                                    onClicked: {
                                        if (app.confirmingRemoval)
                                            app.dispatch("remove", app.selected.ref, app.selected.scope, false);
                                        else {
                                            app.error = "";
                                            app.status = "";
                                            app.confirmingRemoval = true;
                                            backButton.forceActiveFocus(Qt.TabFocusReason);
                                        }
                                    }
                                }
                            }
                            Says {
                                Layout.fillWidth: true
                                visible: app.confirmingRemoval && app.selected?.scope === "portable"
                                text: "Enter or Esc keeps the app."
                                color: app.muted
                                font.family: app.face
                                font.pixelSize: 13
                            }
                        }
                    }
                }

                ListView {
                    id: results
                    visible: !app.selected && (worker.running || app.rows.length > 0 || app.offline)
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: app.rows
                    clip: true
                    spacing: 2
                    activeFocusOnTab: false
                    ScrollBar.vertical: ScrollBar {
                        policy: results.contentHeight > results.height ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
                        palette.mid: app.accent
                    }
                    delegate: Rectangle {
                        id: tile
                        required property var modelData
                        required property int index
                        readonly property var entry: modelData
                        readonly property bool working: app.changing && app.activeRef === entry.ref &&
                            app.activeScope === entry.scope
                        readonly property bool openingNative: entry.scope === "native" && app.activeScope === "native" &&
                            app.activeRef === entry.ref && app.operation === "open"
                        width: results.width - (results.contentHeight > results.height ? 12 : 0)
                        height: 68
                        color: working ? Qt.tint(app.panel, Qt.alpha(app.accent, 0.09)) : app.panel

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 15
                            anchors.rightMargin: 12
                            spacing: 13

                            Rectangle {
                                readonly property color tone: (tile.entry.id.length % 2) ? app.accent2 : app.accent
                                Layout.preferredWidth: 38
                                Layout.preferredHeight: 38
                                color: Qt.alpha(tone, 0.08)
                                border.color: Qt.alpha(tone, 0.31)
                                Text {
                                    Accessible.ignored: true
                                    anchors.centerIn: parent
                                    visible: icon.status !== Image.Ready
                                    color: parent.tone
                                    font.family: app.face
                                    font.pixelSize: 18
                                    font.weight: Font.DemiBold
                                    text: tile.entry.name.slice(0, 1).toUpperCase()
                                }
                                Image {
                                    id: icon
                                    anchors.centerIn: parent
                                    width: 29; height: 29
                                    source: tile.entry.icon || (tile.entry.installed
                                        ? Quickshell.iconPath(tile.entry.id, true) : "")
                                    visible: status === Image.Ready
                                    asynchronous: true
                                }
                            }

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: app.lineSpacing
                                Says {
                                    Layout.fillWidth: true
                                    color: app.ink
                                    font.family: app.face
                                    font.pixelSize: 16
                                    font.weight: Font.DemiBold
                                    elide: Text.ElideRight
                                    text: tile.entry.name
                                        + (tile.entry.branch && tile.entry.branch !== "stable" ? " · " + tile.entry.branch : "")
                                    textFormat: Text.PlainText
                                }
                                Says {
                                    Layout.fillWidth: true
                                    color: tile.entry.id.endsWith("Canary") ? app.problem : app.muted
                                    font.family: app.face
                                    font.pixelSize: 13
                                    elide: Text.ElideRight
                                    text: tile.entry.id.endsWith("Canary") ? "Test version · Preview changes before Discord gets them"
                                        : tile.entry.description || (app.flatpakMissing ? "Saved result" : "Installed Flatpak app")
                                    textFormat: Text.PlainText
                                }
                                Says {
                                    Layout.fillWidth: true
                                    visible: tile.entry.scope === "system" || !!text
                                    color: app.muted
                                    font.family: app.face
                                    font.pixelSize: 12
                                    elide: Text.ElideRight
                                    textFormat: Text.PlainText
                                    text: tile.entry.scope === "native" ? (app.activeScope === "native" && app.activeRef === tile.entry.ref
                                        && app.status ? "In BrOS · " + app.status : "In BrOS")
                                        : tile.entry.scope === "system" ? "System Flatpak"
                                        : tile.entry.scope === "portable" ? "Portable app"
                                        : tile.entry.id === "com.valvesoftware.Steam" && tile.entry.installed ? "Flatpak"
                                        : [tile.entry.category, tile.entry.publisher,
                                           tile.entry.verified ? "Flathub verified" : ""].filter(Boolean).join(" · ")
                                }
                            }
                            Says {
                                visible: app.flatpakMissing && !tile.entry.installed
                                color: app.muted
                                font.family: app.face
                                font.pixelSize: 13
                                text: "Needs Flatpak"
                            }
                            AppButton {
                                visible: app.yours && ["user", "system", "portable"].includes(tile.entry.scope)
                                text: "Manage"; accent: app.accent; ink: app.ink
                                Accessible.name: "Manage " + tile.entry.name
                                onActiveFocusChanged: if (activeFocus) results.positionViewAtIndex(tile.index, ListView.Contain)
                                enabled: !worker.running
                                onClicked: app.selectInstalled(tile.entry)
                            }
                            AppButton {
                                text: tile.openingNative ? "Opening…" : tile.entry.installed ? "Open" : "Details"
                                Accessible.name: tile.openingNative ? "Opening " + tile.entry.name
                                    : tile.entry.installed ? "Open " + tile.entry.name : "Details of " + tile.entry.name
                                onActiveFocusChanged: if (activeFocus) results.positionViewAtIndex(tile.index, ListView.Contain)
                                accent: app.accent; ink: app.ink
                                prominent: true
                                visible: tile.entry.installed || (!app.flatpakMissing && !app.offline)
                                enabled: !worker.running
                                onClicked: {
                                    if (tile.entry.installed)
                                        app.dispatch("open", tile.entry.ref, tile.entry.scope, false);
                                    else if (tile.entry.ref)
                                        app.dispatch("details", tile.entry.ref, "user", false);
                                    else {
                                        field.text = tile.entry.name;
                                        app.search();
                                    }
                                }
                            }
                        }
                    }
                }

                Item {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: !app.selected && !worker.running && !app.rows.length && !app.offline

                    Column {
                        width: parent.width
                        anchors.centerIn: parent
                        anchors.verticalCenterOffset: -18
                        spacing: 10

                        Says {
                            width: parent.width
                            horizontalAlignment: Text.AlignHCenter
                            font.family: app.face
                            font.pixelSize: 19
                            font.weight: Font.DemiBold
                            color: app.ink
                            text: app.error ? "Couldn’t show apps"
                                : app.flatpakMissing ? (app.yours ? "No portable apps yet" : "No matches")
                                : app.yours ? "No apps installed yet" : "Nothing found"
                        }
                        Says {
                            width: parent.width
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.WordWrap
                            color: app.muted
                            font.family: app.face
                            font.pixelSize: 14
                            text: app.error || (app.yours && app.flatpakMissing ? "Choose Add portable app to use an AppImage or app folder."
                                : app.yours ? "Find something you like in Discover."
                                : "Check the spelling or try another word.")
                        }
                        AppButton {
                            anchors.horizontalCenter: parent.horizontalCenter
                            visible: !!app.error || !(app.flatpakMissing && app.yours)
                            text: app.error ? "Try again" : !app.yours && app.submitted ? "Clear search" : "Browse Discover"
                            accent: app.accent; ink: app.ink
                            onClicked: {
                                if (app.error)
                                    app.reloadRows(false);
                                else
                                    app.showTab(false);
                            }
                        }
                    }
                }
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 1
                    visible: !app.selected && !!statusLine.text
                    color: Qt.alpha(app.ink, 0.13)
                }
                Says {
                    id: statusLine
                    Layout.fillWidth: true
                    Layout.minimumHeight: 22
                    visible: !app.selected && !!text
                    color: app.error ? app.caution : worker.running ? app.accent : app.muted
                    font.family: app.face
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                    text: app.offline || (!worker.running && !app.rows.length) ? "" :
                        app.error || app.detail || (app.activeScope === "native" ? "" : app.status) ||
                        (worker.running && app.activeScope !== "native" ? "Working…" : "")
                    textFormat: Text.PlainText
                    onTextChanged: if (visible) Accessible.announce(statusLine.text)
                }
            }
        }
    }
}
