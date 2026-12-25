// Quickshell's qs: URLs bypass Qt's disk cache. Keep this bootstrap small
// and give the compiler a local file URL in both the installer and launcher.
import QtQuick
import Quickshell

ShellRoot {
    id: bootstrap
    property var windowRoot
    Component.onCompleted: {
        const path = Quickshell.env("STUDIO_QML").split("/").map(encodeURIComponent).join("/")
        const component = Qt.createComponent("file://" + path, Component.PreferSynchronous)
        if (component.status !== Component.Ready) {
            console.error(component.errorString())
            Qt.callLater(() => Qt.exit(1))
        } else if (Quickshell.env("STUDIO_COMPILE_ONLY") === "1") {
            // Do not instantiate a window, read the model or start providers.
            Qt.callLater(() => Qt.quit())
        } else {
            windowRoot = component.createObject(bootstrap)
            if (!windowRoot) Qt.callLater(() => Qt.exit(1))
        }
    }
}
