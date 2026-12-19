import QtQuick
import ".." as Studio
import "../Nav.js" as Nav
import "../StudioRoutes.js" as Routes
Item {
    id:b
    required property var host
    property int selection:0
    readonly property var entries:host.entries
    readonly property var current:entries[selection]||entries[0]
    readonly property bool external:!!current&&(!!current.link||host.route(current.page,current.setting)!==host.product.toLowerCase())
    readonly property string destination:current?.link?.args[0]==="hardware"?"Hardware":current?.link?current.link.title:host.toggles?"Studio":"Toggles"
    readonly property int count:Math.max(1,Math.floor((height-58)/61))
    readonly property int first:Math.floor(selection/count)*count
    readonly property var active:current?.link?[null,current.link.title,current.link.subtitle]:Nav.info(current?.page||{})
    readonly property var page:host.studio.pages.find(p=>p.id===host.category)
    readonly property string title:page?Nav.pageTitle(page):"Search"
    property alias tiles:results
    function move(key){
        if(![Qt.Key_Down,Qt.Key_Up,Qt.Key_PageDown,Qt.Key_PageUp,Qt.Key_Return,Qt.Key_Enter].includes(key))return false
        if(key===Qt.Key_Return||key===Qt.Key_Enter){host.open(current);return true}
        const by=(key===Qt.Key_Down||key===Qt.Key_Up)?1:count
        selection=Math.max(0,Math.min(entries.length-1,selection+([Qt.Key_Down,Qt.Key_PageDown].includes(key)?by:-by)))
        return true
    }
    onEntriesChanged:if(selection>=entries.length)selection=0
    Chip {x:0;y:4;width:84;text:"‹ Back";onClicked:b.host.back()}
    Label {x:98;width:parent.width-x-180;height:41;font.pixelSize:21;font.weight:Font.DemiBold;text:b.title}
    Row {
        anchors.right:parent.right;spacing:6;y:3
        Chip {width:38;text:"‹";enabled:b.first>0;onClicked:b.move(Qt.Key_PageUp)}
        Label {width:75;height:34;horizontalAlignment:Text.AlignHCenter;text:b.entries.length?(b.first+1)+"–"+Math.min(b.first+b.count,b.entries.length)+" / "+b.entries.length:"0"}
        Chip {width:38;text:"›";enabled:b.first+b.count<b.entries.length;onClicked:b.move(Qt.Key_PageDown)}
    }
    Column {
        id:stack;y:49;width:parent.width*(b.host.split ? .56 : .53);height:parent.height-y;spacing:4
        Repeater {
            id:results
            model:b.entries.slice(b.first,b.first+b.count)
            Chip {
                id:row
                required property int index
                required property var modelData
                readonly property var info:modelData.link?[null,modelData.link.title,modelData.link.subtitle]:Nav.info(modelData.page)
                readonly property string subject:modelData.link||modelData.whole?info[2]||info[1]:modelData.setting.short_label||modelData.setting.label
                readonly property int at:b.first+index
                width:stack.width;height:Math.floor((stack.height+4)/b.count)-4
                Accessible.name:info[1]+", "+subject
                picked:b.selection===at
                onHoveredChanged:if(hovered)b.selection=at
                onActiveFocusChanged:if(activeFocus)b.selection=at
                contentItem:Item {
                    Mark {id:mark;width:39;height:width;anchors.verticalCenter:parent.verticalCenter;name:row.modelData.link?.icon||row.modelData.page.id}
                    Label {
                        x:46;y:1;width:parent.width-x-6;height:parent.height*.51
                        font.weight:Font.DemiBold;text:Nav.title(row.info[1],row.subject)
                    }
                    Label {
                        x:46;y:parent.height*.51;width:parent.width-x-6;height:parent.height*.48
                        font.pixelSize:13;color:"#add0df"
                        text:row.modelData.link?row.modelData.link.words||"Open "+row.modelData.link.title:
                            row.modelData.whole?"Open the page":[row.info[2],row.modelData.choice?.label||row.modelData.activeLayout?.label||row.modelData.group].filter(Boolean).join("   /   ")
                    }
                }
                onClicked:b.host.open(modelData)
            }
        }
    }
    Item {
        id:detail;x:stack.width+12;width:parent.width-x;y:stack.y;height:stack.height;visible:!!b.current
        Prism {anchors.fill:parent;beam:true}
        Label {x:15;y:10;width:parent.width-30;height:33;text:b.active[1]||"";font.pixelSize:24;font.weight:Font.DemiBold}
        Label {x:15;y:43;width:parent.width-30;height:22;color:"#9de8e1";text:b.active[2]||""}
        Loader {
            id:cartridge
            anchors.fill:sample
            active:b.visible&&b.current?.page?.id==="arcade"&&!b.current.whole&&
                ["arcade.cartridges.volume","arcade.cartridges.sound","arcade.sound"].includes(b.current.setting?.key)
            // A search from another page only has the list of Arcade controls.
            // Request this page once, after Studio has finished replacing its model.
            readonly property bool waiting:active&&!!b.current?.page?.facts_pending
            onWaitingChanged:if(waiting)Qt.callLater(readCartridge)
            function readCartridge(){
                const app=b.host.studio
                const page=app.pages.find(p=>p.id==="arcade")
                if(!waiting||!page?.facts_pending||page.facts_requested)return
                page.facts_requested=true
                app.refreshFacts(page,app.generation)
            }
            sourceComponent:Studio.CartridgePreview {
                studio:b.host.studio;page:b.current?.page||({});option:b.current?.setting||({})
                candidate:b.current?.page?.facts_pending||b.current?.page?.fact_error?undefined:b.current?.setting?.current
            }
        }
        Image {
            id:sample;x:12;y:74;width:parent.width-24;height:Math.min(parent.height*.48,width*.73)
            visible:!cartridge.active
            fillMode:Image.PreserveAspectFit
            asynchronous:true;mipmap:true;sourceSize.width:880
            readonly property string preview:Routes.preview(b.host.studio,b.current)
            source:b.current?.page?.id==="bigbro"&&(b.current.whole||!preview)
                   ?Qt.resolvedUrl("crystal.png"):preview
        }
        Mark {
            visible:!cartridge.active&&sample.status!==Image.Ready;anchors.centerIn:sample
            name:b.current?.link?.icon||b.current?.page?.id||""
            width:Math.min(132,sample.height);height:width
        }
        Label {
            id:name;x:15;y:sample.y+sample.height+5;width:parent.width-30;height:45
            text:b.current?.whole?"All of its settings":b.current?.activeLayout?"On the bar · "+b.current.activeLayout.label:b.current?.choice?.label||b.current?.setting?.short_label||b.current?.setting?.label||b.current?.link?.subtitle||""
            font.weight:Font.DemiBold;font.pixelSize:19;wrapMode:Text.Wrap;maximumLineCount:2
        }
        Label {
            x:name.x;y:name.y+name.height;width:name.width;height:Math.max(0,parent.height-y-(away.visible?44:10))
            text:cartridge.active&&cartridge.item?.group?"Set all games together. Then change Survivors or Cartridges separately.":
                cartridge.active&&cartridge.item?.muted?(cartridge.item.level?"Level "+cartridge.item.candidate+" · ":"")+
                    (!cartridge.item.audio.cartridges?"Cartridge sound is off. ":"")+
                    (cartridge.item.audio.volume.current===0?"Raise Cartridge volume above 0.":""):
                b.current?.whole?"":b.current?.choice?.help||b.current?.activeLayout?.help||b.current?.setting?.help||""
            verticalAlignment:Text.AlignTop;font.pixelSize:14;color:"#bdd7e8";wrapMode:Text.Wrap
        }
        // The picture opens the result too. There is no second button to find.
        MouseArea {anchors.fill:parent;cursorShape:Qt.PointingHandCursor;onClicked:b.host.open(b.current)}
        Label {
            id:away;visible:b.external;x:15;y:parent.height-40;height:30;width:parent.width-30
            text:"Opens in "+b.destination+" ↗";color:"#9de8e1";font.pixelSize:14
        }
    }
    Label {
        visible:!b.entries.length
        anchors.centerIn:parent;text:"No matching settings. Try another name."
    }
}
