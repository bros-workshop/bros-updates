import QtQuick
import QtQuick.Controls as C
import QtQuick.Dialogs as Dialogs
import "../Nav.js" as Nav

// Words of your own, typed straight onto the picture. The presets, where there are any, wait below.
Column {
    id:words
    required property var editorView
    readonly property var opt:editorView.opt
    readonly property var value:editorView.adjustment??opt.current??""
    readonly property var preset:editorView.choices.find(c=>c.value===words.value)
    // The stage picks the part of a song, so the field holds the file alone.
    readonly property string text:preset?"":opt.picker==="sound"?String(value).replace(/#t=[\d.]+$/,""):String(value)
    function say(value){editorView.adjustment=value===(opt.current??"")?undefined:value}
    spacing:9
    Row {
        width:parent.width;spacing:7
        C.TextField {
            id:field;objectName:"words"
            width:parent.width-(browse.visible?browse.width+7:0);height:41
            enabled:!words.editorView.blocked&&!!words.opt.can_set
            leftPadding:13;rightPadding:13;selectByMouse:true
            font.family:"Inter";font.pixelSize:16
            color:"#ecf8ff";placeholderTextColor:"#a5c4d8";selectionColor:"#236b81";selectedTextColor:"white"
            placeholderText:words.preset?.label||words.opt.placeholder||words.opt.default||"Type here"
            Accessible.name:words.opt.label||""
            background:Rectangle {color:"#0a1728";radius:8;border.color:field.activeFocus?"#63f6f5":"#36526a"}
            onTextEdited:words.say(text)
            onAccepted:words.editorView.saveDraft()
            Component.onCompleted:text=words.text
            Connections {
                target:words
                function onTextChanged(){if(field.text!==words.text)field.text=words.text}
            }
        }
        Chip {id:browse;visible:["image","sound"].includes(words.opt.picker);width:92;height:41;text:"Browse…";onClicked:files.open()}
    }
    Flow {
        width:parent.width;spacing:6;visible:words.editorView.choices.length>0
        Repeater {
            model:words.editorView.choices
            Chip {
                required property var modelData
                text:modelData.label;picked:modelData.value===words.value
                onClicked:words.say(modelData.value)
            }
        }
    }
    Label {
        visible:!words.editorView.compact;width:parent.width;topPadding:5
        text:Nav.sentence(words.opt.help);color:"#b4cddd";font.pixelSize:14;wrapMode:Text.Wrap;fontSizeMode:Text.FixedSize
    }
    Dialogs.FileDialog {
        id:files
        nameFilters:[words.opt.picker==="sound"?Nav.sounds:"Images (*.png *.jpg *.jpeg *.webp *.avif *.bmp)","All files (*)"]
        onAccepted:words.say(decodeURIComponent(selectedFile.toString().replace(/^file:\/\//,"")))
    }
}
