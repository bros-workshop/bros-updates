import QtQuick
import QtQuick.Controls
import QtTest
import Quickshell
import Quickshell.Io

Item {
    id: test
    required property var editor
    required property var display
    required property var session
    required property var studio
    property var handle
    property var previous
    property int phase: 0
    property int step: 0
    property double tick: 0
    property int worst: 0
    property int movingFrames: 0
    property int peakStep: 0
    property int pings: 0
    property int inputLag: 0
    // Test the GUI event loop independently of the animation clock and its vsync.
    Process {
        running: test.phase < 3
        command: ["python3", "-ISu", "-c", "import time\nwhile True:\n print(time.time_ns() // 1000000)\n time.sleep(.008)"]
        stdout: SplitParser {
            onRead: data => {
                const sent = Number(data);
                if (test.phase === 1 && sent >= test.started) {
                    test.pings++;
                    const lag = Date.now() - sent;
                    if (lag > test.inputLag) {
                        test.inputLag = lag;
                        test.peakStep = test.step;
                    }
                }
            }
        }
    }
    property double started: 0
    Connections {
        target: test.display
        function onStatusChanged() {
            if (test.phase === 1 && test.handle.pressed && test.display.status === Image.Ready)
                test.movingFrames++;
        }
    }
    property double x0: 0
    property double x1: 0
    TestEvent { id: events }
    Timer {
        interval: 12
        running: test.phase < 3
        repeat: true
        onTriggered: {
            if (studio.option.key !== "window.rounding" || !editor.item) return;
            if (test.phase === 0) {
                // Start when the harness has finished resizing the test window.
                if (editor.Window.window.width !== Number(Quickshell.env("STUDIO_TEST_WIDTH"))
                    || editor.Window.window.height !== Number(Quickshell.env("STUDIO_TEST_HEIGHT"))) return;
                test.handle = Array.from(editor.item.children).find(x => x instanceof Slider);
                test.previous = studio.option.current;
                test.x0 = test.handle.handle.x + test.handle.handle.width/2;
                test.x1 = test.handle.width * (test.handle.position > .5 ? .25 : .72);
                events.mousePress(test.handle,test.x0,test.handle.height/2,Qt.LeftButton,Qt.NoModifier,-1);
                test.tick = test.started = Date.now();
                test.phase++;
                return;
            }
            if (test.phase === 1) {
                const now = Date.now();
                test.worst = Math.max(test.worst,now-test.tick);
                test.tick = now;
                test.step++;
                const x = test.x0 + (test.x1-test.x0)*Math.min(1, test.step/180);
                events.mouseMove(test.handle,x,test.handle.height/2,-1,Qt.LeftButton,Qt.NoModifier);
                if (test.step === 180) {
                    events.mouseRelease(test.handle,x,test.handle.height/2,Qt.LeftButton,Qt.NoModifier,-1);
                    test.phase++;
                }
                return;
            }
            if (session.error) console.error("LIVE_ERROR", session.error);
            if (!session.image || session.busy || session.pending || !display.visible || display.status !== Image.Ready) return;
            if (test.inputLag > 50) console.error("LIVE_ERROR", "GUI event took", test.inputLag, "ms");
            if (test.pings < 100) console.error("LIVE_ERROR", "missing event-loop measurements");
            if (test.movingFrames < 2) console.error("LIVE_ERROR", "fewer than two in-drag frames", test.movingFrames);
            if (studio.option.current !== test.previous || session.candidate !== test.handle.value || session.candidate === test.previous)
                console.error("LIVE_ERROR", "draft did not stay isolated");
            else
                console.log("LIVE_DRAG", JSON.stringify({frame:session.image,initial:test.previous,value:test.handle.value,animationGapMs:test.worst,guiLatencyMs:test.inputLag,peakStep:test.peakStep,pings:test.pings,movingFrames:test.movingFrames}));
            test.phase++;
        }
    }
}
