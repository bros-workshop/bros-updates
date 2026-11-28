import QtQuick
import QtTest
import Quickshell

Item {
    id: test
    required property var studio
    required property var stage
    required property var grid
    readonly property string targetValue: Quickshell.env("STUDIO_TEST_VALUE")
    readonly property string targetKey: Quickshell.env("STUDIO_TEST_KEY")
    property int phase: 0
    property int generationBeforeKeep: 0
    property string waveform: ""
    property double visibleSince: 0
    property var initialValue
    TestEvent { id: events }

    function button(item, label) {
        if (item.visible && item.text === label && item.clicked) return item;
        for (const child of item.children) {
            const found = button(child, label);
            if (found) return found;
        }
        return null;
    }
    function click(label) {
        const control = button(stage, label);
        if (control) events.mouseClick(control, control.width/2, control.height/2, Qt.LeftButton, Qt.NoModifier, -1);
    }
    function response(args, result) {
        if (args[1] !== "boombox" || args[2] !== targetKey || args[3] !== JSON.stringify(targetValue)) return;
        if (args[0] !== "audition" && args[0] !== "set") return;
        if (!result.ok || (args[0] === "set" && phase !== 3))
            console.error("JAZZ_ERROR", args, result.error || "unexpected write");
        else if (args[0] === "audition" && phase === 1) phase = 2;
        else if (args[0] === "set" && phase === 3) phase = 4;
    }
    Timer {
        repeat: true
        interval: 100
        running: test.targetKey === "welcome_chime" && test.phase < 5
        onTriggered: {
            if (studio.option.key !== test.targetKey || studio.choice.value !== test.targetValue
                || !studio.shown.waveform?.image && !studio.soundPreview.image) return;
            if (test.phase === 0) {
                if (!test.visibleSince) {
                    test.visibleSince = Date.now();
                    test.waveform = studio.still;
                    test.initialValue = studio.option.current;
                }
                if (Date.now() - test.visibleSince < 3000) return;
                if (studio.still !== test.waveform) console.error("JAZZ_ERROR", "waveform changed while resting");
                test.phase = 1;
                test.click("▶  Play");
            } else if (test.phase === 2) {
                if (studio.option.current !== test.initialValue) console.error("JAZZ_ERROR", "audition changed current value");
                test.generationBeforeKeep = studio.generation;
                test.phase = 3;
                test.click("Keep it");
            } else if (test.phase === 4 && studio.generation > test.generationBeforeKeep
                       && studio.option.current === test.targetValue) {
                // Keep the selected tile in view for the screenshot.
                const i = studio.option.choices.findIndex(c => c.value === test.targetValue);
                grid.positionViewAtIndex(i, GridView.Contain);
                console.log("JAZZ_KEEP", JSON.stringify({key: test.targetKey, value: studio.option.current,
                    label: studio.choice.label, prior: test.initialValue,
                    duration: studio.shown.waveform?.duration_ms || studio.soundPreview.duration_ms}));
                test.phase = 5;
            }
        }
    }
}
