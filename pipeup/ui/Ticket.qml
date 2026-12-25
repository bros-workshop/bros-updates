import QtQuick
import QtCore
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import qs

FocusScope {
    id: view
    required property var request
    signal action(var value)
    signal canceled()
    readonly property bool choosingFolder: folder.visible
    readonly property string page: request.page
    readonly property bool compose: page === "compose"
    readonly property bool review: page === "review"
    readonly property bool detail: page === "detail"
    readonly property bool reviewing: review || detail
    readonly property var shots: request.shots || []
    readonly property var categories: request.categories || []

    function choose(which, value) {
        action({action: which, value: value === undefined ? "" : value,
                description: compose ? description.text : "", name: compose ? reporter.text : "",
                category: compose ? category.currentValue : ""})
    }

    // Closing the writing page hands over what was written, so the next report can start with it.
    function leave() { if (compose) choose("cancel"); else canceled() }

    FolderDialog {
        id: folder
        title: "Choose a folder or USB drive"
        options: FolderDialog.DontUseNativeDialog
        currentFolder: StandardPaths.writableLocation(StandardPaths.HomeLocation)
        acceptLabel: "Export here"
        onAccepted: view.choose("export", selectedFolder.toString())
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.leftMargin: 1
        anchors.rightMargin: 1
        anchors.topMargin: 1
        anchors.bottomMargin: 1
        spacing: 12

        TicketLabel {
            Layout.fillWidth: true
            visible: text.length > 0
            text: view.request.notice || ""
            color: Theme.warn
        }
        TicketLabel {
            Layout.fillWidth: true
            visible: text.length > 0
            heading: true
            text: view.request.summary || ""
        }

        TicketLabel {
            Layout.fillWidth: true
            visible: text.length > 0
            text: view.request.guidance || ""
            color: Theme.fg
        }

        TextField {
            visible: view.detail
            Layout.fillWidth: true
            text: view.request.ticketId || ""
            readOnly: true
            selectByMouse: true
            font.family: Theme.fontMono
            color: Theme.fg
            padding: 9
            background: Rectangle {
                radius: 6
                color: Theme.alpha(Theme.bg, 0.90)
                border.color: Theme.accent
            }
            Accessible.name: "Ticket ID"
        }

        Rectangle {
            visible: view.page === "delivery"
            Layout.fillWidth: true
            Layout.preferredHeight: disclosure.implicitHeight + 24
            radius: 7
            color: Theme.mix(Theme.bg, Theme.accent, 0.16)
            border.color: Theme.accent
            TicketLabel {
                id: disclosure
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 12
                text: view.request.disclosure || ""
                color: Theme.fg
            }
        }

        ScrollView {
            id: body
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: availableWidth
            contentHeight: fields.implicitHeight
            clip: true
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            ScrollBar.vertical: ScrollBar {
                policy: body.contentHeight > body.availableHeight ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                minimumSize: 0.09
                contentItem: Rectangle { implicitWidth: 5; radius: 3; color: Theme.label; opacity: 1 }
            }

            ColumnLayout {
                id: fields
                width: body.availableWidth - 12
                height: implicitHeight
                spacing: 12

                TicketLabel {
                    Layout.fillWidth: true
                    visible: view.compose
                    text: "What happened, and what were you trying to do?"
                    heading: true
                }
                TextArea {
                    id: description
                    visible: view.compose
                    Layout.fillWidth: true
                    Layout.preferredHeight: 112
                    text: view.request.description || ""
                    placeholderText: "Describe what went wrong in your own words."
                    wrapMode: TextEdit.Wrap
                    textFormat: TextEdit.PlainText
                    font.family: Theme.fontUi
                    font.pixelSize: 16
                    color: Theme.fg
                    placeholderTextColor: Theme.label
                    selectionColor: Theme.accent
                    selectedTextColor: Theme.bg
                    padding: 12
                    background: Rectangle {
                        radius: 7
                        color: Theme.alpha(Theme.bg, 0.85)
                        border.color: description.activeFocus ? Theme.accent : Theme.muted
                    }
                }
                RowLayout {
                    visible: view.compose
                    Layout.fillWidth: true
                    spacing: 16
                    ColumnLayout {
                        Layout.fillWidth: true
                        TicketLabel { text: "Problem area"; heading: true }
                        ComboBox {
                            id: category
                            Layout.fillWidth: true
                            model: view.categories
                            textRole: "label"
                            valueRole: "key"
                            palette.base: Theme.surface
                            palette.text: Theme.fg
                            palette.button: Theme.surface
                            palette.buttonText: Theme.fg
                            palette.highlight: Theme.accent
                            background: Rectangle {
                                implicitHeight: 34
                                radius: 5
                                color: Theme.alpha(Theme.bg, 0.85)
                                border.color: category.activeFocus ? Theme.accent : Theme.muted
                            }
                            Component.onCompleted: currentIndex = Math.max(0, indexOfValue(view.request.category || "general"))
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        TicketLabel { text: "Your name (optional)"; heading: true }
                        TextField {
                            id: reporter
                            Layout.fillWidth: true
                            text: view.request.name || ""
                            placeholderText: "Name to show developers"
                            maximumLength: 160
                            color: Theme.fg
                            placeholderTextColor: Theme.label
                            padding: 7
                            background: Rectangle {
                                radius: 5
                                color: Theme.alpha(Theme.bg, 0.85)
                                border.color: reporter.activeFocus ? Theme.accent : Theme.muted
                            }
                        }
                    }
                }

                TicketLabel {
                    Layout.fillWidth: true
                    visible: view.compose
                    text: "Screenshots  ·  " + view.shots.length + " added"
                    heading: true
                }
                TicketLabel {
                    Layout.fillWidth: true
                    visible: view.compose
                    text: "Pick up to three regions or windows. Check each image before including it."
                }
                Flow {
                    Layout.fillWidth: true
                    Layout.preferredHeight: childrenRect.height
                    spacing: 10
                    visible: view.compose && view.shots.length < 3
                    NeonButton { text: "Pick a region"; onActivated: view.choose("region") }
                    NeonButton { text: "Pick a window"; onActivated: view.choose("window") }
                }

                GridLayout {
                    Layout.fillWidth: true
                    visible: view.shots.length > 0
                    columns: view.page === "preview" ? 1 : Math.max(1, Math.min(view.shots.length, Math.floor(width / 270)))
                    rowSpacing: 9
                    columnSpacing: 9
                    Repeater {
                        model: view.shots
                        delegate: Rectangle {
                            id: shot
                            required property var modelData
                            required property int index
                            Layout.fillWidth: true
                            Layout.minimumWidth: 220
                            Layout.preferredHeight: view.page === "preview" ? Math.max(210, body.height - 16) : 204
                            radius: 7
                            color: Theme.bg
                            border.color: Theme.muted
                            Image {
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.bottom: actions.visible ? actions.top : parent.bottom
                                anchors.margins: 7
                                source: shot.modelData
                                fillMode: Image.PreserveAspectFit
                                cache: false
                            }
                            RowLayout {
                                id: actions
                                anchors.bottom: parent.bottom
                                anchors.horizontalCenter: parent.horizontalCenter
                                anchors.bottomMargin: 6
                                visible: view.page !== "preview"
                                spacing: 12
                                TicketLabel { text: "Shot " + (shot.index + 1); heading: true }
                                NeonButton { text: "View"; onActivated: view.choose("view", shot.index) }
                                NeonButton {
                                    visible: view.compose || view.review
                                    text: "Remove"
                                    onActivated: view.choose("remove", shot.index)
                                }
                            }
                        }
                    }
                }
                TicketLabel {
                    Layout.fillWidth: true
                    visible: view.compose
                    text: "Diagnostics"
                    heading: true
                }
                TicketLabel {
                    Layout.fillWidth: true
                    visible: view.compose
                    text: "Optional. Includes BrOS version, hardware summary, the doctor check and selected recent logs. Review the text before saving."
                }
                NeonButton {
                    visible: view.compose
                    text: view.request.diagnostics ? "Remove diagnostics" : "Collect diagnostics"
                    onActivated: view.choose(view.request.diagnostics ? "omit-diagnostics" : "diagnostics")
                }
                Repeater {
                    model: view.request.sections || []
                    delegate: ColumnLayout {
                        id: section
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 6
                        RowLayout {
                            Layout.fillWidth: true
                            TicketLabel {
                                Layout.fillWidth: true
                                heading: true
                                text: section.modelData.label
                            }
                            NeonButton {
                                visible: view.review && section.modelData.label === "Diagnostics"
                                text: "Remove"
                                onActivated: view.choose("omit-diagnostics")
                            }
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: field.implicitHeight + 24
                            radius: 7
                            color: Theme.alpha(Theme.bg, 0.85)
                            border.color: Theme.muted
                            TextEdit {
                                id: field
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 12
                                text: section.modelData.text
                                textFormat: TextEdit.PlainText
                                readOnly: true
                                selectByMouse: true
                                wrapMode: TextEdit.Wrap
                                font.family: section.modelData.mono ? Theme.fontMono : Theme.fontUi
                                font.pixelSize: 15
                                color: Theme.fg
                                selectionColor: Theme.accent
                                selectedTextColor: Theme.bg
                            }
                        }
                    }
                }
                Repeater {
                    model: (view.page === "list" || view.page === "windows") ? (view.request.tickets || []) : []
                    delegate: RowLayout {
                        id: entry
                        required property var modelData
                        Layout.fillWidth: true
                        TicketLabel {
                            Layout.fillWidth: true
                            heading: true
                            text: entry.modelData.label
                        }
                        NeonButton {
                            text: view.page === "windows" ? "Capture" : "Open"
                            onActivated: view.choose("open", entry.modelData.address || entry.modelData.id)
                        }
                    }
                }
                TicketLabel {
                    Layout.fillWidth: true
                    visible: view.page === "list" && !(view.request.tickets || []).length
                    text: "Your saved and sent tickets will appear here."
                }
            }
        }

        Flow {
            Layout.fillWidth: true
            Layout.preferredHeight: childrenRect.height
            spacing: 10
            layoutDirection: Qt.RightToLeft

            NeonButton {
                visible: view.page !== "error" && view.page !== "windows" && !(view.page === "preview" && view.request.candidate === true)
                primary: !view.detail
                text: view.compose ? "Review ticket" : view.review ? "Save ticket" :
                      view.page === "preview" ? "Back" : view.page === "delivery" ? "Queue for delivery" :
                      view.page === "metered" ? "Send on this connection" : view.detail ? "Done" : "Report a problem"
                onActivated: view.compose ? view.choose("review") : view.review ? view.choose("save") :
                    view.page === "preview" ? view.choose("back") :
                    view.page === "delivery" ? view.choose("queue") :
                    view.page === "metered" ? view.choose("metered") :
                    view.detail ? view.canceled() : view.choose("new")
            }
            NeonButton {
                visible: view.detail
                text: "Export to folder"
                onActivated: folder.open()
            }
            NeonButton {
                visible: view.detail && (view.request.state === "saved" || view.request.state === "queued")
                primary: true
                text: view.request.state === "queued" ? "Try delivery" : "Send to BrOS…"
                onActivated: view.choose("delivery")
            }
            NeonButton {
                visible: view.detail && view.request.state === "sent"
                primary: true
                text: "Check for replies"
                onActivated: view.choose("refresh")
            }
            NeonButton {
                visible: view.detail
                text: "My tickets"
                onActivated: view.choose("list")
            }
            NeonButton {
                visible: view.compose || view.page === "list" || view.page === "error" || view.page === "windows"
                text: view.compose ? "Cancel" : "Close"
                onActivated: view.leave()
            }
            NeonButton {
                visible: view.review || view.page === "delivery" || view.page === "metered"
                text: view.review ? "Edit ticket" : "Back"
                onActivated: view.choose("back")
            }
            NeonButton {
                visible: view.page === "preview" && view.request.candidate === true
                primary: true
                text: "Include screenshot"
                onActivated: view.choose("include")
            }
            NeonButton {
                visible: view.page === "preview" && view.request.candidate === true
                text: "Discard screenshot"
                onActivated: view.choose("back")
            }
        }
    }

    Component.onCompleted: if (compose) description.forceActiveFocus()
}
