import QtQuick
import QtQuick.Controls
import qs

// One stable target for the current job. A completion occupies the same line, never the answer.
Item {
    id: strip
    required property var session
    readonly property var jobs: session.jobs
    readonly property var items: jobs.items || []
    readonly property var news: jobs.news
    readonly property var current: items.find(item => item.id === session.view.jobId) || items[0] || ({})
    readonly property color tint: news ? (news.state === "done" ? Theme.good : Theme.amber) : Theme.bright
    readonly property bool multiple: items.length > 1
    readonly property bool measured: !news && current.fraction != null
    readonly property string newsId: news?.id || ""
    visible: !!news || items.length > 0
    onNewsIdChanged: {
        dismiss.stop()
        if (newsId && session.expanded) dismiss.start()
    }
    Timer {
        id: dismiss
        interval: 8500
        onTriggered: {
            if (over.hovered || panel.activeFocus || action.activeFocus) restart()
            else if (strip.newsId) strip.session.jobEvent({seen: strip.newsId})
        }
    }
    HoverHandler { id: over }
    Rectangle {
        width: parent.width; height: 1
        color: Theme.hairline
    }
    Action {
        id: count
        y: 6
        height: parent.height - 12
        visible: strip.multiple || (!!strip.news && strip.items.length > 0)
        text: strip.jobs.count || ""
        glyph: "clock"
        onTriggered: strip.session.send({type: "job"})
    }
    AbstractButton {
        id: panel
        x: count.visible ? count.width + 10 : 0
        width: action.x - x - 6
        height: parent.height - 6; y: 3
        focusPolicy: Qt.StrongFocus
        hoverEnabled: true
        Accessible.name: [name.text, step.text, eta.text].filter(Boolean).join(" ")
        onClicked: strip.session.send({type: "job", id: strip.newsId || strip.current.id})
        HoverHandler { cursorShape: Qt.PointingHandCursor }
        Keys.onReturnPressed: click()
        background: Rectangle {
            radius: 10
            color: Theme.alpha(strip.tint, panel.hovered || panel.visualFocus ? .09 : 0)
            border.color: panel.visualFocus ? strip.tint : "transparent"
        }
        contentItem: Item {
            Ink {
                height: parent.height
                x: 5
                icon: strip.news ? (strip.news.state === "done" ? "check" : "drive") : "usb"
                font.pixelSize: 18
                color: strip.tint
            }
            Ink {
                id: name
                x: 34; height: parent.height
                width: Math.min(implicitWidth, strip.news ? parent.width - x - 12 : parent.width * .33)
                text: strip.news?.line || strip.current.label || ""
                font.weight: Font.DemiBold
                color: strip.news ? strip.tint : Theme.ink
            }
            Ink {
                id: step
                x: name.x + name.width + 16; height: parent.height
                width: Math.max(0, track.x - x - 16)
                visible: !strip.news
                text: strip.news ? "" : strip.current.step || ""
                color: Theme.secondary
                font.pixelSize: 14
            }
            Rectangle {
                id: track
                x: eta.x - width - 16
                width: strip.measured ? Math.round(parent.width * .145) : 0
                height: 4; radius: 2
                anchors.verticalCenter: parent.verticalCenter
                visible: strip.measured
                color: Theme.alpha(Theme.ink, .13)
                Rectangle {
                    width: parent.width * (strip.current.fraction || 0)
                    height: parent.height; radius: 2
                    color: strip.tint
                }
            }
            Ink {
                id: eta
                height: parent.height
                anchors.right: parent.right; anchors.rightMargin: 12
                color: strip.tint; font.pixelSize: 14
                width: Math.min(implicitWidth, parent.width * .28)
                text: strip.measured ? strip.current.left || "" : ""
            }
        }
    }
    Action {
        id: action
        y: 6; height: parent.height - 12
        anchors.right: parent.right
        text: strip.news?.action || Theme.w.jobStop || ""
        glyph: strip.news ? (strip.news.state === "done" ? "folder" : "restore") : "close"
        tint: strip.news ? strip.tint : Theme.secondary
        enabled: !strip.session.waiting && (!!strip.news || !strip.current.stopping)
        onTriggered: {
            if (strip.news) strip.session.send({type: "job", id: strip.newsId, next: true})
            else strip.session.jobEvent({stop: strip.current.id})
        }
    }
}
