import QtQuick
import QtTest
import "../ui/adaptive" as Adaptive

// Runs without graphics acceleration, so the panes here are the plain-stroke ones.
TestCase {
    id: test
    name: "StageGlass"
    when: windowShown
    width: 400; height: 300
    visible: true
    Rectangle { anchors.fill: parent; color: "black" }
    Component { id: pane; Adaptive.Prism { width: 400; height: 300; body: "#204060" } }

    function test_cutGlassWithoutAcceleration() {
        const glass = createTemporaryObject(pane, test, {edge: "#ffce79", beam: true})
        verify(glass.plain)
        let shot
        tryVerify(() => { shot = grabImage(glass); return shot.blue(200, 150) > 60 })
        verify(shot.blue(2, 2) < 40, "the lit corner is cut away")
        verify(shot.blue(398, 298) < 40, "and the one across from it")
        fuzzyCompare(shot.blue(200, 150), 96, 12)
    }
    function test_pictureClearsTheCuts() {
        const glass = createTemporaryObject(pane, test, {picture: true})
        verify(2 * glass.clear >= glass.cut.x + glass.bevel * Math.SQRT2)
    }
    function test_neonNeedsRoom() {
        compare(createTemporaryObject(pane, test, {}).sign, 0)
        verify(createTemporaryObject(pane, test, {room: Qt.rect(0, 0, 160, 120)}).sign < 70)
        verify(createTemporaryObject(pane, test, {room: Qt.rect(14, 200, 880, 700)}).sign > 150)
    }
    function test_everySignHasItsPlaceInTheShader() {
        const signs = ["backpack", "apps", "signal", "steps", "gauge", "bell", "plug", "battery", "wifi"]
        const glass = createTemporaryObject(pane, test, {room: Qt.rect(14, 200, 500, 700)})
        for (const shape of signs) {
            glass.shape = shape
            verify(glass.shapes.includes(shape) && glass.sign >= 24, shape)
        }
        compare(glass.shapes, signs, "glass.frag numbers them in this order")
    }
    function test_aLampWarmsUpAndRests() {
        const glass = createTemporaryObject(pane, test, {plain: false, calm: true, shape: "bell", lamps: [1, 0], room: Qt.rect(14, 60, 380, 230)})
        compare(glass.burning, Qt.vector4d(1, 0, 1, 1))
        glass.lamps = [0, 1]
        compare(glass.burning, Qt.vector4d(0, 1, 1, 1), "at once with less motion")
        glass.calm = false
        glass.lamps = [1, 1]
        verify(glass.burning.x < 1)
        tryCompare(glass, "warm", 1)
        compare(glass.burning, Qt.vector4d(1, 1, 1, 1))
    }
    function test_lightRunsOnceThenRests() {
        const glass = createTemporaryObject(pane, test, {plain: false, calm: false, answer: "opened"})
        verify(glass.run < 1)
        tryCompare(glass, "run", 1)
        glass.answer = "picked"
        tryVerify(() => glass.run < 1)
        glass.calm = true
        compare(glass.run, 1)
    }
    function test_reducedMotionStaysStill() {
        const glass = createTemporaryObject(pane, test, {plain: false, answer: "opened"})
        glass.answer = "picked"
        wait(60)
        compare(glass.run, 0)
    }
    function test_hardwareSharesTheFile() {
        const own = Qt.createComponent("../../hardware/ui/Prism.qml")
        compare(own.status, Component.Ready, own.errorString())
    }
}
