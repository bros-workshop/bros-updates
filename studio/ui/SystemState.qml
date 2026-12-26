import QtQuick
import QtQuick.Controls
import "adaptive" as A

// The same snapshot drives the switches and this readout. Never count a
// pending write, a default from the catalog or a missing reading as consent.
Flickable {
    id:view
    required property var controls
    readonly property var fields:controls.fields
    readonly property bool compact:controls.narrow
    readonly property bool privacy:controls.page.id==="privacy"
    readonly property bool loading:!!controls.page.facts_pending
    readonly property string problem:controls.page.fact_error||""
    readonly property var rows:privacy?controls.page.main_controls.map(k=>fields[k]).filter(o=>o.shell_key):[]
    readonly property var allowed:rows.filter(o=>controls.known(o)&&!["off","none"].includes(o.current))
    readonly property bool condensed:compact&&allowed.length>1
    readonly property var stopped:rows.filter(o=>controls.known(o)&&["off","none"].includes(o.current))
    readonly property var unknown:rows.filter(o=>!controls.known(o))
    readonly property var check:fields["update.result"]||({})
    readonly property bool edge:fields["update.channel"]?.current==="edge"
    readonly property int packageCount:check.package_count||0
    function disclosure(o){
        const selected=o.choices.find(c=>c.value===o.current)
        return selected?.help||o.help||o.label
    }
    function names(list){
        return list.map(o=>o.short_label||o.label).join("  ·  ")
    }
    clip:true
    contentWidth:width
    contentHeight:body.height+2*inset
    readonly property int inset:compact?20:24
    boundsBehavior:Flickable.StopAtBounds
    ScrollBar.vertical:ScrollBar {}
    component Line: A.Label {
        width:parent.width
        height:implicitHeight
        fontSizeMode:Text.FixedSize
        wrapMode:Text.Wrap
        color:"#c5dcea"
    }
    component Heading: Line {
        font.pixelSize:view.compact?17:22
        font.weight:Font.DemiBold
        color:"#f1fcff"
    }
    Column {
        id:body
        x:view.inset;y:view.compact?view.inset:Math.min(44,Math.max(view.inset,(view.height-height)/2))
        width:view.width-2*x
        spacing:view.compact?5:14
        Heading {
            visible:view.loading||!!view.problem
            text:view.loading?"Reading settings…":view.problem
        }
        Column {
            width:parent.width;visible:view.privacy&&!view.loading&&!view.problem
            spacing:body.spacing
            Heading {
                text:"What the desktop can send"
            }
            Line {
                visible:!view.allowed.length
                text:view.unknown.length?"Some permissions are unavailable.":"All desktop requests listed here are off."
            }
            Line {
                visible:view.condensed;color:"#8effe7"
                text:view.allowed.map(o=>view.disclosure(o)).join("  ·  ")
            }
            Repeater {
                model:view.condensed?[]:view.allowed
                Row {
                    required property var modelData
                    width:parent.width;spacing:10
                    A.Label {
                        width:22;height:detail.height
                        text:"↗";color:"#67f4db";font.pixelSize:21
                    }
                    Line {
                        id:detail;width:parent.width-32
                        text:view.disclosure(parent.modelData)
                        color:"#8effe7";font.pixelSize:view.compact?14:17
                    }
                }
            }
            Rectangle {visible:!!view.stopped.length||!!view.unknown.length;width:parent.width;height:1;color:"#44637b"}
            Column {
                width:parent.width;spacing:6;visible:!!view.stopped.length
                Heading {text:"Requests turned off"}
                Line {text:view.names(view.stopped);lineHeight:1.25}
            }
            Line {
                visible:!!view.unknown.length;color:"#ffd091"
                text:"Unavailable   ·   "+view.names(view.unknown)
            }
        }
        Column {
            width:parent.width;visible:!view.privacy&&!view.loading&&!view.problem
            spacing:body.spacing
            Line {
                text:"Installed   ·   "+(view.fields["update.channel"]?.choices?.find(c=>c.value===view.fields["update.channel"].current)?.label||"Channel unavailable")
                color:"#92e6ed";font.weight:Font.DemiBold
            }
            Item {
                width:parent.width;height:installed.height
                Heading {
                    id:installed;width:parent.width-(read.visible?read.width+8:0)
                    font.pixelSize:view.compact?21:32
                    text:view.fields["update.version"]?.source==="now"?"BrOS "+view.fields["update.version"].current:"Version unavailable"
                }
                A.Chip {
                    id:read;objectName:"read-the-notes"
                    visible:!!view.check.own_notes?.length&&!view.controls.installing&&!view.controls.restart
                    anchors.right:parent.right;anchors.verticalCenter:parent.verticalCenter
                    width:138;height:view.compact?28:34;text:"Read the notes"
                    onClicked:view.controls.editorView.host.select("notes")
                }
            }
            Rectangle {width:parent.width;height:1;color:"#44637b"}
            Row {
                width:parent.width;spacing:8
                readonly property var stamp:view.check.checked_at||view.controls.job.checked_at
                visible:!!stamp||view.edge||view.check.current!=="No check yet"||again.visible
                Line {
                    width:parent.width-(again.visible?again.width+8:0)
                    anchors.verticalCenter:parent.verticalCenter
                    text:(view.edge?"Last Stable check":"Last check")+"   ·   "+
                        (parent.stamp?Qt.formatDateTime(new Date(parent.stamp*1000),"MMM d, yyyy  ·  h:mm AP"):"No check recorded")
                }
                A.Chip {
                    id:again
                    visible:view.controls.secondaryCheck
                    width:108;height:view.compact?28:34;text:view.controls.checkLabel
                    enabled:!view.controls.busy
                    onClicked:view.controls.checkNow()
                }
            }
            Heading {
                text:view.controls.installing?"Installing BrOS"+(view.check.tag?" "+view.check.tag:""):
                    ["restart","done"].includes(view.controls.job.state)&&!view.check.checked_at?view.controls.job.undo?"Previous release is back":"Update installed":
                    view.check.source==="now"?view.check.current:"Check result unavailable"
                color:view.check.failed?"#ffbe95":"#83f3da"
            }
            Line {
                visible:!!text
                text:view.check.available?view.fields["update.summary"]?.current||"":
                    !view.check.checked_at?view.controls.job.summary||"":""
            }
            Line {
                visible:view.packageCount>0
                text:view.packageCount+(view.packageCount===1?" package":" packages")+" waiting"
            }
            Line {
                visible:!!text
                text:view.check.graphics||""
            }
        }
    }
}
