import QtQuick
import QtQuick.Controls
import "Nav.js" as Nav
import "adaptive" as A

// A page's other settings, one plain row each, under the name of their section. For pages with a build of their own.
Column {
    id:list
    required property OwnPage panel
    property var previous:({})
    spacing:14
    function rowFor(key){for(let i=0;i<parts.count;i++){const row=parts.itemAt(i)?.rowFor(key);if(row)return row}return null}
    component Words:A.Label {height:implicitHeight;fontSizeMode:Text.FixedSize;wrapMode:Text.Wrap;elide:Text.ElideNone}
    Repeater {
        id:parts;model:list.panel.groups
        Column {
            id:group
            required property var modelData
            readonly property bool shut:modelData.closed&&!list.panel.opened[modelData.title]
            function rowFor(key){for(let i=0;i<rows.count;i++)if(rows.itemAt(i)?.key===key)return rows.itemAt(i);return null}
            width:list.width;spacing:2;topPadding:8
            A.Chip {
                visible:group.modelData.closed;quiet:true;height:36;size:15;x:-8
                text:group.modelData.title+(group.shut?"   ›":"   ⌄");accent:list.panel.tint
                onClicked:list.panel.opened=Object.assign({},list.panel.opened,{[group.modelData.title]:group.shut})
                onActiveFocusChanged:if(activeFocus)list.panel.reveal(this)
            }
            A.Label {
                visible:!group.modelData.closed&&!!text;height:32;width:parent.width;leftPadding:4
                text:group.modelData.title;font.pixelSize:15;font.weight:Font.DemiBold;color:Qt.tint("#ffffff",Qt.alpha(list.panel.tint,.62))
            }
            Rectangle {width:parent.width;height:1;color:Qt.alpha(list.panel.tint,.20);visible:!group.shut}
            Repeater {
                id:rows;model:group.shut?[]:group.modelData.keys
                Item {
                    id:row
                    required property string modelData
                    readonly property string key:modelData
                    readonly property var opt:list.panel.fields[key]||({})
                    // `switch` names the two choices a switch stands for: on, then off.
                    readonly property var yes:opt.type==="toggle"?{value:true}:opt.switch?{value:opt.switch[0]}:opt.choices?.length===2?opt.choices.find(c=>c.value===true||c.value==="on"):null
                    readonly property var no:opt.type==="toggle"?{value:false}:opt.switch?{value:opt.switch[1]}:yes?opt.choices.find(c=>c.value===false||c.value==="off"):null
                    readonly property bool binary:!!yes&&!!no
                    readonly property bool picks:!binary&&opt.type==="choice"&&opt.choices?.length>0&&opt.choices.length<6
                    readonly property bool unread:!!list.panel.page.facts_pending&&opt.source==="pending"
                    readonly property var reading:unread?list.previous[key]:opt.current
                    readonly property bool waiting:unread&&(!binary||reading===undefined)
                    readonly property string failed:list.panel.problem(key)
                    readonly property bool under:list.panel.narrow&&picks
                    width:group.width;height:Math.max(60,about.height+26)+(under?46:0)
                    Rectangle {anchors.fill:parent;anchors.margins:1;color:Qt.alpha(list.panel.tint,.10);radius:6;opacity:list.panel.found===row.key?1:0;Behavior on opacity {NumberAnimation {duration:list.panel.app.calm?0:260}}}
                    Column {
                        id:about;x:4;y:row.under?12:(parent.height-height)/2;width:(row.under?parent.width:control.x-24)-x;spacing:3
                        Words {width:parent.width;font.pixelSize:16;font.weight:Font.DemiBold;text:row.opt.label||""}
                        Words {
                            width:Math.min(parent.width,820);font.pixelSize:14;visible:!!text;color:row.failed?"#ffbe95":"#afc8dc"
                            text:row.failed||list.panel.off[row.key]||Nav.sentence(row.opt.help)
                        }
                    }
                    Row {
                        id:control;spacing:6
                        x:row.under?4:parent.width-width-2;y:row.under?about.y+about.height+9:(parent.height-height)/2
                        Switch {
                            id:power;visible:row.binary&&!row.waiting;width:100;height:34;padding:0
                            enabled:!row.unread&&!!row.opt.can_set
                            checked:!!row.yes&&row.reading===row.yes.value;text:checked?"On":"Off"
                            Accessible.name:row.opt.label||"";Accessible.description:row.opt.help||""
                            onActiveFocusChanged:if(activeFocus)list.panel.reveal(row)
                            indicator:Rectangle {
                                width:48;height:25;radius:13;x:power.width-width;y:(power.height-height)/2
                                color:power.checked?"#166266":"#21334b";border.width:power.visualFocus?2:1
                                border.color:power.visualFocus?"white":power.checked?"#64ebd9":"#627797"
                                Rectangle {width:17;height:17;radius:9;y:4;x:power.visualPosition*(parent.width-width-8)+4;color:power.checked?"#80fff0":"#b1c7da"}
                            }
                            contentItem:A.Label {text:power.text;rightPadding:58;horizontalAlignment:Text.AlignRight;font.pixelSize:14;color:power.checked?"#77f2e2":"#bbcede"}
                            onClicked:{
                                const wanted=checked?row.yes.value:row.no.value
                                checked=Qt.binding(()=>!!row.yes&&row.reading===row.yes.value)
                                list.panel.save(row.opt,wanted)
                            }
                        }
                        Repeater {
                            model:row.picks&&!row.unread?row.opt.choices:[]
                            A.Chip {
                                required property var modelData
                                width:Math.max(96,implicitWidth);height:36;size:13;text:modelData.label;hint:Nav.sentence(modelData.help);accent:list.panel.tint
                                picked:row.opt.current===modelData.value;enabled:!!row.opt.can_set
                                Accessible.name:row.opt.label+" "+modelData.label
                                onActiveFocusChanged:if(activeFocus)list.panel.reveal(row)
                                onClicked:list.panel.save(row.opt,modelData.value)
                            }
                        }
                        A.Chip {
                            visible:row.opt.type==="action";width:Math.max(130,implicitWidth);height:36;accent:list.panel.tint
                            text:list.panel.pending(row.key)?"One moment…":row.opt.button||row.opt.label||"";enabled:!list.panel.busy&&!list.panel.off[row.key]
                            Accessible.name:row.opt.label||""
                            onActiveFocusChanged:if(activeFocus)list.panel.reveal(row)
                            onClicked:list.panel.act(row.opt)
                        }
                        A.Label {
                            visible:row.waiting||row.opt.type==="readonly";height:34;font.pixelSize:15;color:"#c5dcea"
                            text:row.unread?"Reading…":Nav.currentLabel(row.opt)||"None yet"
                        }
                        A.Chip {
                            visible:!row.unread&&!row.binary&&!row.picks&&!["action","readonly"].includes(row.opt.type)
                            height:36;text:(Nav.currentLabel(row.opt)||"Open")+"   ›";onClicked:list.panel.host.open({page:list.panel.page,setting:row.opt,single:true})
                            onActiveFocusChanged:if(activeFocus)list.panel.reveal(row)
                        }
                    }
                    Rectangle {width:parent.width;height:1;y:parent.height-1;color:"#1c3145"}
                }
            }
        }
    }
}
