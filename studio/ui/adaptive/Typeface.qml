import QtQuick

// A font shown by its own name, in itself. Large, with a line of words and numbers under it.
Item {
    id: face
    property string family: ""
    // Every letter as wide as the next: the letters that are easy to mix up tell these apart.
    property bool mono: false
    property bool large: false
    Rectangle { anchors.fill: parent; color: "#151a23" }
    Text {
        id: name
        x: parent.width * .06; width: parent.width * .88
        y: face.large ? parent.height * .14 : 0; height: face.large ? parent.height * .36 : parent.height * .72
        text: face.family
        color: "#edf2ff"; font.family: face.family; font.pixelSize: Math.max(12, Math.round(height * (face.large ? .7 : .62)))
        fontSizeMode: Text.Fit; minimumPixelSize: 11
        wrapMode: Text.WordWrap; maximumLineCount: 2; lineHeight: .95
        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
    }
    Text {
        x: name.x; width: name.width
        y: name.y + name.height; height: parent.height - y - parent.height * .08
        text: face.large ? face.mono ? "0Oo  1lI|  {}[]()  =>  !=\nSphinx of black quartz, judge my vow." : "Sphinx of black quartz, judge my vow.\n0123456789" : face.mono ? "0Oo 1lI {}" : "Aa Gg Rr 27"
        color: "#9fb4c8"; font.family: face.family
        font.pixelSize: face.large ? Math.round(face.height * .062) : Math.max(11, Math.round(face.height * .13))
        fontSizeMode: Text.HorizontalFit; minimumPixelSize: 10
        horizontalAlignment: Text.AlignHCenter; lineHeight: 1.35
    }
}
