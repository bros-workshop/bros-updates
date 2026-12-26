import QtQuick

// Text that a screen reader reads too.
Text {
    Accessible.role: Accessible.StaticText
    Accessible.name: text
    Accessible.ignored: text === ""
}
