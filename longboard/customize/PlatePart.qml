import QtQuick

// A piece of a PlateSheet, at its real size unless it is stretched. `skip` leaves out its left end.
ShaderEffect {
    id: piece
    required property var sheet
    required property string name
    property real skip: 0
    readonly property var spot: sheet.plan?.parts[name] || [0, 0, 0, 0]
    readonly property vector4d part: sheet.plan ? Qt.vector4d((spot[0] + skip) / sheet.plan.width, spot[1] / sheet.plan.height,
        (spot[2] - skip) / sheet.plan.width, spot[3] / sheet.plan.height) : Qt.vector4d(0, 0, 0, 0)
    width: spot[2] - skip
    height: spot[3]
    visible: sheet.ready
    fragmentShader: Qt.resolvedUrl("plates.frag.qsb")
    property var plate0: sheet.images.itemAt(0)
    property var plate1: sheet.images.itemAt(1)
    property var plate2: sheet.images.itemAt(2)
    property var plate3: sheet.images.itemAt(3)
    property var plate4: sheet.images.itemAt(4)
    property var plate5: sheet.images.itemAt(5)
    property var plate6: sheet.images.itemAt(6)
    property var plate7: sheet.images.itemAt(7)
    property matrix4x4 paint0: sheet.paints[0]
    property matrix4x4 paint1: sheet.paints[1]
    property matrix4x4 paint2: sheet.paints[2]
    property matrix4x4 paint3: sheet.paints[3]
    property matrix4x4 paint4: sheet.paints[4]
    property matrix4x4 paint5: sheet.paints[5]
    property matrix4x4 paint6: sheet.paints[6]
    property matrix4x4 paint7: sheet.paints[7]
}
