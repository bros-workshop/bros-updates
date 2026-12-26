import QtQuick
import "../adaptive" as A

// A desktop the way BrOS shows it: the bar, one full app and ten-pixel gaps.
Item {
    id:desk
    required property var app
    required property int ruleY
    required property int side
    required property rect photo
    property bool game:false
    // His words come first while he talks.
    property bool hush:false
    property string charge:"82%"
    property color chargeColor:"#c9d8ea"
    property bool plugged:false
    readonly property int wx:10
    readonly property int wy:38
    readonly property int ww:width-20
    readonly property int wh:height-48
    readonly property int column:wx+side+24
    readonly property string wallpaper:app?.ridingDeck?.wallpaper||(app?app.rootPath+"/qoopa/assets/house-stock.jpg":"")
    component Word:Text {Accessible.ignored:true;font.family:"Inter";font.pixelSize:13;color:"#c9d8ea";textFormat:Text.PlainText;verticalAlignment:Text.AlignVCenter;elide:Text.ElideRight}

    Image {
        anchors.fill:parent;source:desk.app?.localUrl(desk.wallpaper)||"";fillMode:Image.PreserveAspectCrop
        sourceSize.width:1400;asynchronous:true;smooth:true
    }
    Rectangle {
        width:parent.width;height:28;color:"#e60d1322"
        Row {
            x:14;y:10;spacing:8
            Repeater {model:4;Rectangle {required property int index;width:index?8:20;height:8;radius:4;color:index?"#4b5b78":"#ffda86"}}
        }
        Word {anchors.centerIn:parent;text:Qt.formatDateTime(new Date(),"ddd, MMM d    h:mm");color:"#e9f2fb";font.weight:Font.DemiBold}
        Row {
            anchors.right:parent.right;anchors.rightMargin:14;height:28;spacing:12
            Word {height:28;text:"";font.family:"Symbols Nerd Font Mono";color:"#8fe6ea"}
            Word {height:28;visible:desk.plugged;text:String.fromCodePoint(0xf140b);font.family:"Symbols Nerd Font Mono";color:desk.chargeColor}
            Word {height:28;text:desk.charge;color:desk.chargeColor}
        }
    }
    Rectangle {
        id:win
        x:desk.wx;y:desk.wy;width:desk.ww;height:desk.wh;radius:12;color:"#f5121a2c";border.width:1.5;border.color:"#6fdde2"
        visible:opacity>0;opacity:desk.game?0:1
        Behavior on opacity {NumberAnimation {duration:220}}
        Word {x:18;height:44;text:"Notes";font.pixelSize:15;font.weight:Font.Bold;color:"#f0f6ff"}
        Word {x:desk.side?desk.side+24:78;height:44;width:parent.width-x-60;text:"Weekend plans";color:"#8fa7c0";opacity:desk.hush?.3:1}
        Word {anchors.right:parent.right;anchors.rightMargin:18;height:44;text:"";font.family:"Symbols Nerd Font Mono";color:"#8fa7c0"}
        Rectangle {y:44;x:1;width:parent.width-2;height:1;color:"#2b3a55"}
        Rectangle {
            visible:desk.side>0;x:1.5;y:45;width:desk.side-2;height:parent.height-46.5;color:"#0e1524";bottomLeftRadius:11
            Column {
                x:10;y:14;spacing:4
                Repeater {
                    model:["Weekend plans","Groceries","Mixtape","Trail map","Garden","Books"]
                    Rectangle {
                        required property string modelData
                        required property int index
                        width:desk.side-22;height:30;radius:7;color:index?"transparent":"#26395a"
                        Word {x:10;height:30;width:parent.width-16;text:parent.modelData;color:parent.index?"#93a8c0":"#eaf4ff";font.weight:parent.index?Font.Normal:Font.DemiBold}
                    }
                }
            }
        }
        Column {
            x:desk.column-desk.wx;y:62;width:parent.width-x-30;spacing:9
            opacity:desk.hush?.22:1
            Behavior on opacity {NumberAnimation {duration:220}}
            Word {text:"Weekend plans";font.pixelSize:21;font.weight:Font.Bold;color:"#f0f6ff";height:26}
            Repeater {
                model:["Pancakes, then the lake trail before noon.","Swing by the record shop for the blue one.","Fix the porch light. Bring the short ladder.","Call Dad about the canoe.","Movie night. Somebody else picks."]
                Row {
                    id:todo
                    required property string modelData
                    required property int index
                    visible:desk.wy+98+(index+1)*26<desk.photo.y-(desk.height<420?4:20);spacing:10
                    Rectangle {width:15;height:15;radius:4;y:1;color:todo.index<2?"#63d7c8":"transparent";border.color:todo.index<2?"#63d7c8":"#5b7390"
                        Word {visible:todo.index<2;anchors.centerIn:parent;text:"✓";font.pixelSize:11;font.weight:Font.Bold;color:"#0c1524"}}
                    Word {text:todo.modelData;height:17;font.pixelSize:14;color:todo.index<2?"#7d93ab":"#cfdeee";font.strikeout:todo.index<2}
                }
            }
        }
        // The picture he climbs.
        Rectangle {
            x:desk.photo.x-desk.wx;y:desk.photo.y-desk.wy;width:desk.photo.width;height:desk.photo.height;radius:6;color:"#0a1220";border.color:"#50708f"
            Image {
                anchors.fill:parent;anchors.margins:3;clip:true;asynchronous:true
                source:desk.app?desk.app.localUrl(desk.app.rootPath+"/qoopa/assets/house-stock.jpg"):"";sourceSize.width:520;fillMode:Image.PreserveAspectCrop
            }
        }
        Rectangle {x:desk.side+1;y:desk.ruleY-desk.wy;width:parent.width-x-1;height:1.5;color:"#41587a"}
        Row {
            x:desk.column-desk.wx;y:desk.ruleY-desk.wy+(win.height-desk.ruleY+desk.wy-18)/2;spacing:20
            Repeater {
                model:["","","","",""]
                Word {required property string modelData;text:modelData;height:18;font.family:"Symbols Nerd Font Mono";color:"#7f97b3"}
            }
        }
    }
    // A game takes the whole screen.
    Rectangle {
        anchors.fill:parent;visible:opacity>0;opacity:desk.game?1:0;color:"#0b2a33"
        Behavior on opacity {NumberAnimation {duration:220}}
        Rectangle {anchors.fill:parent;anchors.margins:22;radius:14;color:"#0f3b43";border.width:2;border.color:"#68e0c4"}
        Rectangle {x:parent.width/2-1;y:22;width:2;height:parent.height-44;color:"#5568e0c4"}
        Rectangle {anchors.centerIn:parent;width:Math.min(170,parent.height*.4);height:width;radius:width/2;color:"transparent";border.width:2;border.color:"#8868e0c4"}
        Rectangle {x:44;y:parent.height*.3;width:11;height:72;radius:6;color:"#f2fbff"}
        Rectangle {x:parent.width-55;y:parent.height*.42;width:11;height:72;radius:6;color:"#f2fbff"}
        Rectangle {x:parent.width*.62;y:parent.height*.34;width:17;height:17;radius:9;color:"#ffda86"}
        Word {anchors.horizontalCenter:parent.horizontalCenter;y:38;text:"3     2";font.pixelSize:30;font.weight:Font.Bold;color:"#f2fbff"}
    }
}
