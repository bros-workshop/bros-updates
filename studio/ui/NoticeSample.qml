import QtQuick
import "adaptive" as A

Item {
    id:sample
    required property var controls
    readonly property bool compact:controls.narrow
    function choice(key){
        const value=controls.inspected?.key===key?controls.inspected.value:controls.value(key)
        return controls.fields[key]?.choices?.find(c=>c.value===value)
    }
    readonly property var seconds:controls.fields["notices.duration"]?.base_seconds
    function holdTime(level){
        return Number((seconds[level]*controls.value("notices.duration")/100).toFixed(2))+" s"
    }
    readonly property var style:choice("notices.enabled")
    readonly property var corner:choice("notices.position")
    readonly property var click:choice("notifications.click")
    readonly property bool timing:controls.showing==="notices.duration"
    CandidateRenderer {
        id:times;studio:sample.controls.app
        option:sample.controls.fields["notices.duration"]||({})
        candidate:sample.controls.value("notices.duration")
        requested:sample.timing
    }
    Column {
        anchors.centerIn:parent;width:parent.width-24;spacing:sample.compact?4:12
        Image {
            width:parent.width;height:Math.min(width*9/16,sample.height-(sample.compact?38:112))
            // In a split, show the actual corner at reading size.
            readonly property bool crop:sample.compact&&!sample.timing
            clip:true
            fillMode:crop?Image.PreserveAspectCrop:Image.PreserveAspectFit
            verticalAlignment:crop&&sample.style?.value&&sample.corner?.value.startsWith("bottom")
                ?Image.AlignBottom:Image.AlignTop
            source:sample.timing&&times.image?times.image:sample.controls.app.localUrl(
                (sample.style?.value?sample.corner:sample.style)?.preview?.image)
        }
        A.Label {
            width:parent.width;height:sample.compact?22:30
            font.pixelSize:sample.compact?15:20;font.weight:Font.DemiBold
            horizontalAlignment:Text.AlignHCenter
            text:[sample.style?.label,sample.corner?.label,sample.seconds?
                "Info "+sample.holdTime("good")+"   ·   Alerts "+sample.holdTime("warn"):""].join("   ·   ")
        }
        A.Label {
            visible:!sample.compact;width:parent.width;height:22;color:"#b9ddea"
            horizontalAlignment:Text.AlignHCenter
            text:times.error||"Click   ·   "+(sample.click?.label||"")
        }
    }
}
