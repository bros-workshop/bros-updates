import QtQuick
import QtQuick.Controls
import "adaptive" as A

// Only an explicit pick (or the saved Deck) can be edited. Hover and arrow previews never retarget a button.
Row {
    id: actions
    required property var editor
    readonly property var app: editor.app
    readonly property var selected: editor.draft ? app.choice : editor.savedChoice
    readonly property bool asking: sheet.visible
    readonly property bool narrow: editor.width < 595
    visible: editor.deck && !editor.host.detail && selected?.personal_deck === true
        && selected.value !== "current" && selected.value !== "."
    enabled: !editor.blocked && !editor.comparing && !editor.partial
    spacing: 6
    rightPadding: narrow ? 0 : 12
    A.Chip {
        objectName: "rename-deck"; text: "Rename"; visible: !actions.narrow
        Accessible.name: text + " " + (actions.selected?.label || "")
        onClicked: actions.ask("rename")
    }
    A.Chip {
        objectName: "delete-deck"; text: "Delete"; visible: !actions.narrow
        Accessible.name: text + " " + (actions.selected?.label || "")
        onClicked: actions.ask("delete")
    }
    A.Chip {
        objectName: "edit-deck"; text: "Edit Deck"; visible: actions.narrow
        Accessible.name: text + " " + (actions.selected?.label || "")
        onClicked: actions.ask("choose")
    }

    function ask(mode) {
        if (!visible || !enabled || asking || !selected?.personal_deck) return
        sheet.target = selected.value
        sheet.label = selected.label || selected.value
        sheet.thumb = selected.sample?.picture || ""
        sheet.expected = app.ridingDeck.name || ""
        sheet.job = mode
        sheet.fallback = selected.delete_fallback || ""
        field.text = sheet.label
        sheet.open()
    }
    function commit() {
        if (!asking || !enabled || sheet.job === "choose" || !proceed.enabled) return
        const p = editor.page, o = editor.opt, id = app.rideId
        if (Object.values(app.pending).some(Boolean)) return
        const args = ["deck-" + sheet.job, sheet.target]
        if (sheet.renaming) args.push(field.text.trim())
        else args.push("--confirmed")
        args.push("--expected-deck", sheet.expected)
        sheet.close()
        app.pending = Object.assign({}, app.pending, {[id]: true})
        app.run(args, result => {
            // A hook can fail after a change. Always read the owner again.
            app.mark(p, o, result.ok ? "" : result.error)
            const history = Object.assign({}, app.history)
            if (history[id]?.value === sheet.target || history[id]?.savedDeck === sheet.target) {
                delete history[id]
                app.history = history
            }
            app.load(false, id, () => app.pending = Object.assign({}, app.pending, {[id]: false}))
        })
    }
    Popup {
        id: sheet
        objectName: "deck-question"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(490, parent.width - 34)
        padding: 28
        focus: true; modal: true; dim: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        Overlay.modal: Rectangle { color: "#ad050918" }
        property string target: ""
        property string label: ""
        property string thumb: ""
        property string expected: ""
        property string job: ""
        property string fallback: ""
        readonly property bool renaming: job === "rename"
        readonly property string nextId: field.text.trim().toLowerCase().split(/\s+/).join("-")
        readonly property string problem: {
            if (!renaming) return ""
            if (!/^[a-z0-9][a-z0-9-]{0,39}$/.test(nextId)) return "Use up to 40 letters, numbers or spaces."
            if (nextId === target) return ""
            if (actions.editor.choices.some(c => c.value === nextId)) return "That name is taken. Try another."
            return ""
        }
        // A second tap on Edit Deck must not confirm a newly opened question.
        Timer { id: pauseDelete; interval: 400 }
        onOpened: focusFirst()
        function focusFirst() {
            if (job === "delete") pauseDelete.restart()
            if (renaming) { field.forceActiveFocus(); field.selectAll() }
            else cancel.forceActiveFocus(Qt.TabFocusReason)
        }
        background: A.Prism {
            edge: "#6bffeb"; side: sheet.job === "delete" ? "#ff8054" : "#bc90ff"
            beam: true; rays: .27; calm: actions.app.calm
        }
        contentItem: Column {
            spacing: 16
            Row {
                spacing: 15; width: parent.width
                Rectangle {
                    id: preview
                    visible: !!sheet.thumb && parent.width > 290
                    width: 106; height: 62; color: "#0a1323"; border.color: "#756bffeb"
                    Image {
                        anchors.fill: parent; anchors.margins: 2; clip: true
                        source: actions.app.localUrl(sheet.thumb)
                        sourceSize.width: 240; fillMode: Image.PreserveAspectCrop
                    }
                }
                Column {
                    width: parent.width - (preview.visible ? preview.width + 15 : 0)
                    anchors.verticalCenter: parent.verticalCenter; spacing: 4
                    A.Label {
                        width: parent.width; text: "Your Deck"; color: "#78eddf"; font.weight: Font.DemiBold; font.pixelSize: 14
                    }
                    A.Label {
                        width: parent.width; text: sheet.job === "choose" ? sheet.label :
                            sheet.renaming ? "Rename " + sheet.label : "Delete " + sheet.label + "?"
                        font.weight: Font.Bold; font.pixelSize: 21; minimumPixelSize: 15
                        wrapMode: Text.Wrap; maximumLineCount: 3; Accessible.role: Accessible.Heading
                    }
                }
            }
            Rectangle {
                width: parent.width; height: 44; visible: sheet.renaming; radius: 5
                color: "#091427"
                border.color: sheet.problem ? "#ffbb79" : field.activeFocus ? "#6bffeb" : "#556a7f"
                TextInput {
                    id: field
                    objectName: "deck-name"
                    anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12
                    verticalAlignment: TextInput.AlignVCenter; clip: true; selectByMouse: true; activeFocusOnTab: true
                    font.family: "Inter"; font.pixelSize: 17; color: "#f5fbff"
                    selectionColor: "#77eee5"; selectedTextColor: "#091427"
                    Accessible.name: "New Deck name"; Accessible.description: help.text
                    onAccepted: if (proceed.enabled) actions.commit()
                }
            }
            A.Label {
                id: help; width: parent.width; visible: sheet.job !== "choose"
                fontSizeMode: Text.FixedSize; font.pixelSize: 15; wrapMode: Text.Wrap
                color: sheet.problem ? "#ffca93" : "#c8ddea"
                text: sheet.renaming ? sheet.problem || "Your settings go with it." :
                    (sheet.expected === sheet.target ? (sheet.fallback ? sheet.fallback + " takes over. " : "You’re riding it, so BrOS will switch Decks. ") : "") +
                    "To undo this, say “bro bring back my Deck.”"
            }
            Row {
                // The second tap lands away from Delete even after the pause ends.
                anchors.right: parent.right
                layoutDirection: sheet.job === "choose" ? Qt.LeftToRight : Qt.RightToLeft
                spacing: 8
                A.Chip {
                    id: proceed; objectName: "deck-submit"
                    width: 104; height: 38; size: 14
                    text: sheet.renaming ? "Rename" : "Delete"
                    primary: sheet.renaming; accent: "#6bffeb"
                    enabled: sheet.renaming ? !sheet.problem && sheet.nextId !== sheet.target : sheet.job === "choose" || !pauseDelete.running
                    contentItem: A.Label {
                        text: proceed.text; font.pixelSize: 14; font.weight: Font.DemiBold; horizontalAlignment: Text.AlignHCenter
                        color: sheet.renaming ? "#061625" : "#ffad9e"
                    }
                    onClicked: {
                        if (sheet.job === "choose") { sheet.job = "delete"; sheet.focusFirst() }
                        else actions.commit()
                    }
                }
                A.Chip {
                    objectName: "deck-pick-rename"
                    visible: sheet.job === "choose"; text: "Rename"; size: 14; height: 38
                    onClicked: { sheet.job = "rename"; sheet.focusFirst() }
                }
                A.Chip {
                    id: cancel; objectName: "deck-cancel"; text: "Cancel"; height: 38; size: 14; width: 94
                    onClicked: sheet.close()
                }
            }
        }
    }
}
