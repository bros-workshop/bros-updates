import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

FocusScope {
    id: home
    required property var catalog
    required property var readings
    required property string message
    required property string changing
    signal navigate(string area, string key, string option)
    signal changeRadio(string area, bool value)
    signal refresh()
    readonly property bool slim: width < 840
    readonly property bool narrow: width < 1080
    readonly property int space: slim ? 6 : 10
    readonly property int inset: slim ? 13 : narrow ? 18 : 25
    readonly property var large: catalog.first || []
    readonly property var groups: catalog.groups || []
    readonly property var cards: groups.reduce((all, group) => all.concat(group.cards), large)
    readonly property var colors: ["#60f3df","#9db2ff","#e69bff","#ffcd78", "#ffae65"]
    readonly property var hues: ["#fb96b5","#71ccff","#7aefc2","#c3a2ff"]
    readonly property var hints: ({
        wifi: "Choose a network. Turning Wi-Fi off disconnects this computer.",
        bluetooth: "Connect a controller or headphones. Turning Bluetooth off disconnects paired devices.",
        mixer: "Change one app’s volume, mute it or send it to another output.",
        hardware: "See what’s connected and which controls each device supports.",
        afterglow: "Preview the light at night and choose when the screen gets warmer.",
        notifications: "Choose which messages to save and which can interrupt you.",
        osd: "Choose which screen shows messages, and whether volume and brightness show their level.",
        launcher: "Decide whether the launcher remembers what you open and lists it first.",
        caps: "Keep Caps Lock, turn it off or use it as a second Escape key.",
        shortcuts: "Find a shortcut by what it does, edit a key or restore your previous layout.",
        privacy: "Choose which desktop features can use the internet and whether to keep what you copied.",
        updates: "Check your release and choose how you get updates.",
        password: "Choose when to ask for a password and when to pause after wrong guesses.",
        "home-base": "Pick Wi-Fi networks where you swipe to unlock in place of typing your password.",
        saving: "Choose power levels, when the screen locks and sleeps, and what the power button does.",
        clock: "Set the date, the time and the time zone, or have the internet set the clock.",
        report: "Choose what to include when asking for support.",
        notices: "Hold notices back for a while, check the desktop and read the notice log.",
        fit: "Choose the primary button for your mouse.",
        boombox: "Hear each sound, pick your own and set how loud they are.",
        arcade: "Turn game sound and music on or off and set how loud they are.",
        bigbro: "Choose Big Bro’s wake phrase, his voice and what he checks.",
        drip: "Leave windows out of the effects by app, title or size.",
        motion: "Calm the lock screen, window effects, Little Bro, games and notices.",
        studio: "Choose whether Studio waits for Keep or saves each change.",
        boot: "Skip or show the startup menu, and choose how startup hands over to the desktop.",
        apps: "Find, install, remove and update apps.",
        backpack: "Back up your files to a USB drive, or bring them back.",
        walkthrough: "Play a lesson again, change its pace or choose your first-setup route.",
        roam: "Keep Wi-Fi on the strongest signal as you move around."
    })
    property string pointed: ""
    property int start: 0
    property int index: 0
    readonly property int limit: Math.max(3,Math.floor((body.height - 52)/64))
    readonly property string query: clean(find.text)
    readonly property bool searching: query !== ""
    readonly property var matches: search(query)
    function clean(s) { return String(s || "").toLowerCase().replace(/[\s_\u2010\u2011-]+/g,"") }
    function search(q) {
        if (!q) return []
        const output = [], seen = new Set()
        for (const entry of cards.concat(catalog.results || [])) {
            const title = clean(entry.title), detail = clean(entry.detail)
            let score = title === q || detail === q ? 0 : title.startsWith(q) || detail.startsWith(q) ? 1 :
                title.includes(q) || detail.includes(q) ? 2 : clean(entry.terms).includes(q) ? 3 : 9
            if (score === 9) continue
            const route = [entry.id,entry.key,entry.option].join("/")
            if (seen.has(route)) continue
            seen.add(route)
            if (cards.includes(entry)) score -= 0.5
            output.push({entry,score})
        }
        return output.sort((a,b)=>a.score-b.score).map(o=>o.entry)
    }
    function move(amount) {
        if (!matches.length) return
        index = Math.max(0, Math.min(matches.length-1, index+amount))
        start = Math.floor(index/limit) * limit
    }
    // Where one of the large cards is, for the tour's ring around it.
    function quickSpot(id) {
        const card = first.children.find(c => c.objectName === "quick-" + id)
        return card ? Qt.rect(body.x + first.x + card.x, body.y + first.y + card.y, card.width, card.height) : Qt.rect(0,0,0,0)
    }
    function go(e) { if (e?.id) navigate(e.id,e.key || "", e.option || "") }
    function resetSearch() {
        if (!find.text) return false
        find.clear(); find.forceActiveFocus()
        return true
    }
    onQueryChanged: { start = 0; index = 0; pointed = "" }
    onLimitChanged: move(0)
    Keys.onPressed: event => {
        if (event.key === Qt.Key_Escape && resetSearch()) event.accepted = true
        if (event.matches(StandardKey.Find)) { find.forceActiveFocus(); find.selectAll(); event.accepted = true }
    }
    RowLayout {
        id: top
        anchors { top: parent.top; left: parent.left; right: parent.right; margins: home.inset }
        height: home.slim ? 54 : 60; spacing: home.space
        Column {
            spacing: 1
            Layout.preferredWidth: home.slim ? 121 : 197
            Text { text: "Toggles";font.family: "Inter";font.pixelSize: home.slim ? 24 : 29; font.bold: true; color: "#eff6ff"; Accessible.role:Accessible.Heading; Accessible.name:text }
            Text { text: "System settings";font.family: "Inter";font.pixelSize: home.slim ? 12 : 14; color: "#a7bcd1"; Accessible.role:Accessible.StaticText; Accessible.name:text }
        }
        Item { Layout.fillWidth: true; visible: !home.slim }
        TextField {
            id: find; objectName: "find"
            Layout.fillWidth: true; Layout.maximumWidth: 418; Layout.preferredHeight: 42
            leftPadding: 41; rightPadding: text ? 34 : 74
            font.family: "Inter";font.pixelSize: home.slim ? 13 : 15
            color: "#f0f6ff"; placeholderText: "Find a setting"; Accessible.name: placeholderText; placeholderTextColor: "#aec5de"
            focus: true
            background: Glass { focused: find.activeFocus; lit: find.activeFocus }
            SignalArt { x:9; width:26;height:26;anchors.verticalCenter: parent.verticalCenter;name:"search" }
            Text {
                visible: !find.text
                anchors { right: parent.right; rightMargin: 16; verticalCenter: parent.verticalCenter }
                text: "Ctrl+F"; Accessible.ignored: true; color: "#bee1f3"; font.family: "Inter"; font.pixelSize: 12
            }
            AbstractButton {
                HoverHandler { cursorShape: Qt.PointingHandCursor }
                visible: !!find.text
                width: 32; height: parent.height; anchors.right: parent.right
                text: "Clear"; onClicked: home.resetSearch()
                contentItem: Text {text: "×";font.pixelSize:19;color:"#d3e2f6";verticalAlignment: Text.AlignVCenter}
            }
            Keys.onDownPressed: home.move(1)
            Keys.onUpPressed: home.move(-1)
            Keys.onPressed: event => {
                if (event.key === Qt.Key_Escape && home.resetSearch()) event.accepted = true
            }
            onAccepted: if (home.searching) home.go(home.matches[home.index])
        }
        ControlButton { text: "Studio  ›";onClicked: home.navigate("@studio","","");accent: "#e5adff" }
    }
    Rectangle {
        id: spectrum
        anchors { top:top.bottom; topMargin: 9; left: top.left; right:top.right }
        height: 2
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position:0; color:"#55f0d6" }
            GradientStop { position:.25; color:"#59aaff" }
            GradientStop { position:.50; color:"#ae72ff" }
            GradientStop { position:.73; color:"#ff80b0" }
            GradientStop { position:1; color:"#ffce66" }
        }
    }
    Item {
        id: body
        anchors {left: top.left; right: top.right; top: spectrum.bottom; topMargin: home.space + 4
                 bottom: footer.top; bottomMargin: home.space}
        Item {
            anchors.fill: parent; visible: !home.searching && home.cards.length > 0
            Row {
                id: first
                width: parent.width; height: Math.max(home.slim ? 112 : 128, Math.min(196, parent.height - columns.needs(60) - home.space))
                spacing: home.space
                Repeater {
                    model: home.large
                    Entry {
                        required property int index
                        required property var modelData
                        objectName: "quick-" + modelData.id
                        width: (first.width + home.space) / home.large.length - home.space; height: first.height
                        entry: modelData; hero: true; condensed: home.narrow; accent: home.colors[index]
                        stateData: home.readings[entry.id] || {}
                        changing: home.changing === entry.id
                        onSetRadio: want => home.changeRadio(entry.id, want)
                        onClicked: home.go(entry)
                        onPoint: home.pointed = entry.id
                    }
                }
            }
            // One column under each heading. The cards share its height, and the longest column sets their size.
            Row {
                id: columns
                anchors { left: parent.left; right: parent.right; top: first.bottom; topMargin: home.space; bottom: parent.bottom }
                spacing: home.slim ? home.space : home.space + 4
                readonly property int longest: home.groups.reduce((most, group) => Math.max(most, group.cards.length), 1)
                readonly property int title: 26
                readonly property int gap: 6
                readonly property real cellH: Math.min(66, (height - title + gap)/longest - gap)
                function needs(card) { return title + longest * (card + gap) - gap }
                Repeater {
                    model: home.groups
                    Column {
                        id: group
                        required property int index
                        required property var modelData
                        readonly property color hue: home.hues[index % home.hues.length]
                        width: (columns.width + columns.spacing) / home.groups.length - columns.spacing
                        spacing: columns.gap
                        Text {
                            width: parent.width; height: columns.title - columns.gap
                            text: group.modelData.title; textFormat: Text.PlainText; elide: Text.ElideRight
                            font.family: "Inter"; font.weight: Font.DemiBold; font.pixelSize: home.narrow ? 12 : 14
                            color: Qt.lighter(group.hue, 1.15); leftPadding: 3; verticalAlignment: Text.AlignVCenter
                            Accessible.role: Accessible.Heading; Accessible.name: text
                        }
                        Repeater {
                            model: group.modelData.cards
                            Entry {
                                required property var modelData
                                objectName: "control-" + modelData.id
                                width: group.width; height: columns.cellH
                                condensed: home.narrow; entry: modelData; accent: group.hue
                                onClicked: home.go(entry)
                                onPoint: home.pointed = entry.id
                            }
                        }
                    }
                }
            }
        }
        Text {
            anchors.centerIn: parent; color:"#c4d6e8"; visible: !home.cards.length || (home.searching && !home.matches.length)
            text: !home.cards.length ? "Reading settings…" : "No matches. Try a device name or what you want to change."
            Accessible.role: Accessible.StaticText; Accessible.name: text; onVisibleChanged: if (visible) Accessible.announce(text)
            font.family: "Inter"; font.pixelSize: 14
        }
        Column {
            visible: home.searching && home.matches.length > 0
            anchors.fill: parent; spacing: 5
            RowLayout {
                width: parent.width
                Text {
                    Layout.fillWidth: true; color:"#b7c9e6"; font.family:"Inter";font.pixelSize:14
                    text: home.matches.length + (home.matches.length === 1 ? " match" : " matches")
                    // The arrows move the choice while the typing stays in the search field, so say what they land on.
                    readonly property var chosen: home.searching && home.matches[home.index] || null
                    onChosenChanged: if (chosen) Accessible.announce(chosen.title + ", " + chosen.detail + ". " + (home.index + 1) + " of " + text)
                    Accessible.role: Accessible.StaticText; Accessible.name: text
                }
                ControlButton { text:"Previous"; visible: home.matches.length>home.limit; enabled: home.start>0;onClicked:home.move(-home.limit) }
                ControlButton { text:"Next"; visible: home.matches.length>home.limit; enabled: home.start+home.limit<home.matches.length;onClicked:home.move(home.limit) }
            }
            Repeater {
                model: home.matches.slice(home.start, home.start + home.limit)
                AbstractButton {
                    id: hit
                    required property int index
                    required property var modelData
                    objectName: "match-" + index
                    width: body.width;height:58; hoverEnabled:true
                    HoverHandler {cursorShape:Qt.PointingHandCursor}
                    Accessible.name: modelData.title + ", " + modelData.detail
                    background: Glass { lit: hit.hovered || hit.activeFocus; focused: hit.visualFocus || (find.activeFocus && hit.index+home.start === home.index) }
                    contentItem: RowLayout {
                        spacing: 11
                        SignalArt {Layout.leftMargin:10;Layout.preferredWidth:32;Layout.preferredHeight:34;name:hit.modelData.id || hit.modelData.key}
                        Column {
                            Layout.fillWidth:true;spacing:2
                            Text {text:hit.modelData.title; textFormat:Text.PlainText;font.family:"Inter";font.pixelSize:15;font.bold:true;color:"#f0f6ff";width:parent.width;elide:Text.ElideRight}
                            Text {text:hit.modelData.detail;textFormat:Text.PlainText;font.family:"Inter";font.pixelSize:13;color:"#b8cbe0";width:parent.width;elide:Text.ElideRight}
                        }
                        Text {
                            visible:!!hit.modelData.id
                            text:(hit.modelData.id === "@studio" ? "Studio" : hit.modelData.id === "hardware" ? "Hardware" :
                                ["mixer","bluetooth","wifi"].includes(hit.modelData.id) ? "Top Shelf" : "Toggles") + "   ›"
                            font.family:"Inter";font.pixelSize:13;color:"#63ebdc";Layout.rightMargin:15
                        }
                    }
                    onClicked: home.go(modelData)
                    Keys.onReturnPressed: click()
                }
            }
        }
    }
    RowLayout {
        id: footer;height: 38; spacing:8
        anchors {bottom:parent.bottom;bottomMargin: Math.min(14,home.inset);left:top.left;right:top.right}
        Text {
            Layout.fillWidth:true; font.family:"Inter";font.pixelSize:home.slim?11:13;textFormat:Text.PlainText
            text:home.message || (home.searching ? "↑ ↓  Choose     Enter  Open     Esc  Clear" :
                home.hints[home.pointed] || "Choose a control or search by name.")
            color:home.message ? "#ffbc85" : "#b4c6db"
            Accessible.role: Accessible.StaticText; Accessible.name: text
            readonly property string trouble: home.message; onTroubleChanged: if (trouble) Accessible.announce(trouble)
            wrapMode:Text.WordWrap; maximumLineCount:2;elide:Text.ElideRight
        }
        ControlButton { text:"Refresh"; textSize:12;implicitHeight:34;onClicked:home.refresh() }
    }
}
