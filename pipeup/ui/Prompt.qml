import QtQuick
import qs

// The body of an ask: the question, one field (a line, or the masked secret), a hint line and the two actions.
// Enter accepts once the answer fits; otherwise the field shakes and the hint says why. Escape cancels (the window).
FocusScope {
    id: p
    property var request: ({})
    readonly property bool secret: request.kind === "secret"
    signal accepted(string value)
    signal canceled()
    implicitHeight: col.implicitHeight
    focus: true

    property bool tried: false
    readonly property var re: {
        if (!request.pattern) return null
        try { return new RegExp("^(?:" + request.pattern + ")$") } catch (e) { return null }
    }
    readonly property string value: field.item ? field.item.text.trim() : ""
    readonly property bool valid: value !== "" && (re === null || re.test(value))

    function submit() {
        if (!field.item) return
        if (!valid) {
            tried = true
            field.item.nudge()
            return
        }
        const answer = field.item.text.trim()
        if (secret) field.item.clear()
        accepted(answer)
    }

    Column {
        id: col
        width: parent.width
        spacing: 14

        Text {
            width: parent.width
            visible: text !== ""
            Accessible.role: Accessible.StaticText
            Accessible.name: text
            text: p.request.prompt || ""
            wrapMode: Text.Wrap
            font.family: Theme.fontUi
            font.pixelSize: 15
            lineHeight: 1.25
            color: Theme.label
        }
        Loader {
            id: field
            width: parent.width
            focus: true
            sourceComponent: p.secret ? secretField : lineField
        }
        Text {
            width: parent.width
            height: 16
            elide: Text.ElideRight
            readonly property bool alarm: p.tried && !p.valid
            Accessible.role: Accessible.StaticText
            Accessible.name: text
            Accessible.ignored: text === ""
            onAlarmChanged: if (alarm) Accessible.announce(text)
            text: alarm ? (p.value === "" ? "Type or paste it first." : (p.request.invalid || "That doesn't look right."))
                        : (p.secret ? "Hold the eye to check it. Otherwise only the count shows." : "")
            font.family: Theme.fontUi
            font.pixelSize: 13
            color: alarm ? Theme.warn : Theme.alpha(Theme.label, 0.8)
        }
        Item {
            width: parent.width
            height: 42
            Row {
                anchors.right: parent.right
                spacing: 12
                NeonButton {
                    text: p.request.cancel || "Cancel"
                    key: "Esc"
                    onActivated: p.canceled()
                }
                NeonButton {
                    text: p.request.accept || "OK"
                    key: "Enter"
                    primary: true
                    ready: p.valid
                    onActivated: p.submit()
                }
            }
        }
    }

    Component {
        id: lineField
        LineField {
            focus: true
            label: p.request.prompt || p.request.title || ""
            text: p.request.initial || ""
            placeholder: p.request.placeholder || ""
            mono: !!p.request.mono
            wrong: p.tried && !p.valid
            onSubmit: p.submit()
            onTextChanged: if (p.valid) p.tried = false
        }
    }
    Component {
        id: secretField
        SecretField {
            focus: true
            label: p.request.prompt || p.request.title || "Password"
            wrong: p.tried && !p.valid
            onSubmit: p.submit()
            onTextChanged: if (p.valid) p.tried = false
        }
    }
}
