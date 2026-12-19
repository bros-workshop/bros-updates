import QtQuick

// Preview the same three color ramps as Top Shelf, using the active Deck.
Row {
    id:strip
    required property var panel
    property string meter:""
    property string scheme:""
    property real level:1
    readonly property var palette:panel?.app.palette||({})
    readonly property string mode:scheme||panel?.value("meter_color_overrides")?.[meter]
        ||(["temp","gputemp","watts"].includes(meter)?"heat":panel?.value("meter_colors"))||"deck"
    readonly property var stops:mode==="heat"?[palette.good,palette.good,palette.warn,palette.bad]
        :mode==="accent"?[palette.accent,palette.accent2]:palette.rainbow||[]
    spacing:width>100?3:1
    Repeater {
        model:strip.stops.length?8:0
        Rectangle {
            required property int index
            readonly property real at:index*(strip.stops.length-1)/7
            readonly property color start:strip.stops[Math.floor(at)]||"transparent"
            readonly property color end:strip.stops[Math.ceil(at)]||"transparent"
            width:Math.max(1,(strip.width-7*strip.spacing)/8);height:strip.height
            radius:Math.min(1.5,width/4)
            color:Qt.tint(start,Qt.alpha(end,at-Math.floor(at)))
            opacity:index<Math.round(strip.level*8)?1:.17
        }
    }
}
