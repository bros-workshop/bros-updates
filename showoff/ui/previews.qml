//@ pragma Env QSG_RENDER_LOOP = threaded
import QtQuick
import Quickshell
import Quickshell.Io
import qs

ShellRoot {
    id: root
    settings.watchFiles: false
    property var cue: ({})
    FileView {
        path: Quickshell.env("FILM_MARKET")
        watchChanges: true
        onFileChanged: reload()
        onLoaded: root.cue = JSON.parse(text())
    }
    FloatingWindow {
        title: "bro-showoff-nightmarket"
        implicitWidth: 1280
        implicitHeight: 720
        FilmFrame {
            anchors.fill: parent
            command: JSON.parse(Quickshell.env("FILM_COMMAND"))
            cue: root.cue
        }
    }
}
