import QtQuick
import QtQuick.Controls
import "Nav.js" as Nav
import "adaptive" as A

// A page whose work is done by buttons. On the left, what is true now, in its owner's words, over the page's own neon sign.
// On the right, each action as a card with a real button, then the page's settings as rows.
// A page asks for it with `action_page` (docs/ADDING-AN-OPTION.md).
OwnPage {
    id:panel
    scroll:pageScroll;stack:pageStack
    taken:plan.cards||[]
    // Yellow over dark blue turns to mud, so the first card is washed with the page's other color then.
    function muddy(c){return c.hslHue>.04&&c.hslHue<.21}
    readonly property color wash:muddy(side)?tint:side
    readonly property var gone:said?said.hide||[]:plan.hide||[]
    readonly property var cards:(plan.cards||[]).filter(k=>fields[k]&&!gone.includes(k))
    function where(key){for(let i=0;i<cardList.count;i++)if(cardList.itemAt(i)?.key===key)return cardList.itemAt(i);return rows.rowFor(key)}

    component Words:A.Label {height:implicitHeight;fontSizeMode:Text.FixedSize;wrapMode:Text.Wrap;elide:Text.ElideNone}
    component Cut:GlassButton {page:panel}

    Item {
        id:stage
        width:panel.narrow?parent.width-14:540;height:panel.narrow?Math.min(210,parent.height*.4):parent.height
        A.Prism {
            anchors.fill:parent;edge:panel.tint;side:panel.side;body:"#081322";beam:true;calm:panel.app.calm;rays:panel.narrow?.45:1
            shape:panel.plan.sign||"";lamps:panel.said?.lamps||panel.plan.lamps||[1,1,1,1]
            room:panel.narrow?Qt.rect(width-Math.min(330,width*.36)-20,10,Math.min(330,width*.36),height-20)
                :Qt.rect(14,words.y+words.height,width-28,height-words.y-words.height-14)
            answer:[panel.page.id,panel.said?.title,panel.said?.detail].join()
        }
        Column {
            id:words
            x:panel.narrow?30:26;y:panel.narrow?Math.max(26,(parent.height-height)/2):34
            width:panel.narrow?parent.width-Math.min(330,parent.width*.36)-70:parent.width-2*x;spacing:9
            Words {
                width:parent.width;font.pixelSize:panel.narrow?23:27;font.weight:Font.DemiBold;color:"#f1fcff";lineHeight:1.08
                text:panel.said?.title||panel.plan.title||""
            }
            Words {
                width:parent.width;font.pixelSize:16;color:panel.said?.warn?"#ffd091":"#c5dcea"
                text:panel.said?.detail||panel.plan.detail||"";visible:!!text
            }
        }
    }
    Flickable {
        id:pageScroll
        x:panel.narrow?0:stage.width+22;y:panel.narrow?stage.height+14:0
        width:parent.width-x;height:parent.height-y-(foot.visible?46:0)
        clip:true;boundsBehavior:Flickable.StopAtBounds
        contentWidth:width;contentHeight:pageStack.height+6
        ScrollBar.vertical:ScrollBar {}
        Column {
            id:pageStack;width:pageScroll.width-14;spacing:14;y:panel.narrow?0:4
            Repeater {
                id:cardList;model:panel.cards
                Item {
                    id:card
                    required property int index
                    required property string modelData
                    readonly property string key:modelData
                    readonly property var opt:panel.fields[key]||({})
                    readonly property bool lead:index===0
                    readonly property string blocked:panel.off[key]||""
                    readonly property string failed:panel.problem(key)
                    // Few cards take more room. Many keep their button beside the words, so they all fit in half a screen.
                    readonly property bool roomy:!panel.narrow&&panel.cards.length<4
                    readonly property bool under:panel.narrow&&panel.cards.length<4
                    width:pageStack.width
                    height:under?text.height+push.height+50:Math.max(roomy?panel.cards.length<3?164:140:panel.narrow?104:116,text.height+44)
                    A.Prism {
                        anchors.fill:parent;edge:panel.tint;side:panel.side;calm:panel.app.calm
                        body:card.lead?Qt.tint("#0b1a2b",Qt.alpha(panel.wash,.07)):"#0b1828"
                        beam:card.lead||panel.found===card.key||over.hovered;rays:card.lead?.4:0
                        answer:panel.found===card.key
                    }
                    HoverHandler {id:over}
                    A.Mark {
                        id:mark;x:panel.narrow?14:card.roomy?26:18;width:panel.narrow?58:card.roomy?92:78;height:width
                        y:card.under?14:(parent.height-height)/2;name:card.opt.mark||panel.page.id;tint:card.blocked?"#64798c":String(card.lead?panel.tint:Qt.tint(panel.tint,Qt.alpha(panel.side,Math.min(1,card.index/Math.max(1,panel.cards.length-1)))))
                    }
                    Column {
                        id:text
                        x:mark.x+mark.width+(panel.narrow?8:12);y:card.under?20:(card.height-height)/2;spacing:5
                        width:(card.under?parent.width-24:push.x-24)-x
                        Words {width:parent.width;font.pixelSize:20;font.weight:Font.DemiBold;text:card.opt.label||"";color:card.blocked?"#a9bccb":"#f1fcff"}
                        Words {
                            width:Math.min(parent.width,760);font.pixelSize:15;lineHeight:1.12
                            color:card.failed?"#ffbe95":card.blocked?"#93a9ba":"#afc8dc"
                            text:card.failed||card.blocked||Nav.sentence(card.opt.help)
                        }
                    }
                    Cut {
                        id:push;objectName:"act:"+card.key;lead:card.lead
                        width:card.under?200:panel.narrow?160:196;height:panel.narrow?42:50
                        x:card.under?text.x:parent.width-width-(panel.narrow?20:26);y:card.under?text.y+text.height+12:(parent.height-height)/2
                        text:panel.pending(card.key)?"One moment…":card.opt.button||card.opt.label||""
                        Accessible.name:(card.opt.label||"")+". "+text;Accessible.description:card.opt.help||""
                        enabled:!panel.busy&&!card.blocked
                        onClicked:panel.act(card.opt)
                    }
                }
            }
            SettingRows {id:rows;panel:panel;width:pageStack.width}
        }
    }
    PageFoot {id:foot;panel:panel;x:pageScroll.x;y:parent.height-38;width:pageScroll.width-14}
}
