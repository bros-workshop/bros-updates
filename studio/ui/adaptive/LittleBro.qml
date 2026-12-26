import QtQuick
import QtQuick.Effects

// Neutral pose from figure-previews, with transparent edges for the ledge.
// Rows are House, Skater and More Skater. Columns follow heads.MATERIALS.
// costumes.png has the same rows and holds only the cloth, so one picture fits every head. The top hat covers a part
// of his head, so figures-hat.png is all of him again (figure-previews.py --home draws both).
Image {
    id:figure
    required property var fields
    required property string deck
    readonly property string head:fields["bruddy.head"]?.current||""
    readonly property var heads:["fire","aurora","golden-era","hellfire","hackerman","vaporwave","zalgo","gamergirl","business","ring","cats","abracadabro","moonshine"]
    readonly property int material:head==="match"?(deck==="hyperborea"?1:Math.max(0,heads.indexOf(deck))):heads.indexOf(head)
    readonly property int body:fields["bruddy.body"]?.current!=="skater"?0:fields["bruddy.more_skater"]?.current===true?2:1
    readonly property string worn:fields["bruddy.costume"]?.current||"none"
    readonly property int costume:["scarf","hoodie","tie"].indexOf(worn==="match"?({hyperborea:"scarf",zalgo:"hoodie",business:"tie"})[deck]:worn)
    readonly property bool awake:fields["bruddy.enabled"]?.current==="on"
    visible:material>=0&&!!fields["bruddy.enabled"]
    readonly property bool hat:fields["bruddy.hat"]?.current===true
    source:Qt.resolvedUrl(hat?"figures-hat.png":"figures.png");fillMode:Image.PreserveAspectFit;mipmap:true
    sourceClipRect:Qt.rect(144*Math.max(0,material),136*body,144,136)
    opacity:awake?1:.25
    Image {
        visible:figure.costume>=0
        anchors.fill:parent;fillMode:Image.PreserveAspectFit;mipmap:true
        source:visible?Qt.resolvedUrl("costumes.png"):""
        sourceClipRect:Qt.rect(144*Math.max(0,figure.costume),136*figure.body,144,136)
    }
    // The switch changes how brightly the saved body and head appear.
    // The software scene graph uses opacity alone.
    layer.enabled:!awake && GraphicsInfo.api !== GraphicsInfo.Software
    layer.effect:MultiEffect {saturation:-1}
}
