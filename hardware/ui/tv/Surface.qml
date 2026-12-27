import QtQuick
import Quickshell
import Quickshell.Wayland

// Keep the editor in the Hardware process. Closing Hardware destroys the
// controller pipe too. Never migrate the grid to the default output.
PanelWindow {
    id:panel
    required property string rootPath
    required property string port
    required property string layoutToken
    required property var output
    signal finished(bool kept,string notice)
    readonly property bool attached: !!output && output.name===port && Quickshell.screens.includes(output)
    screen:output
    visible:attached && !editor.closed
    anchors { top:true;bottom:true;left:true;right:true }
    exclusionMode:ExclusionMode.Ignore
    color:"transparent"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace:"bros-tv-calibration"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive
    onAttachedChanged:if(!attached) editor.fail()
    TvCalibration {
        id:editor
        anchors.fill:parent
        rootPath:panel.rootPath
        port:panel.port
        layoutToken:panel.layoutToken
        onFinished:(kept,notice)=>panel.finished(kept,notice)
    }
}
