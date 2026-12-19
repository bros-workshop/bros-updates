import QtQuick
import QtTest
import "../ui/StudioRoutes.js" as Routes
import "../ui" as Studio

Item {
    TestCase {
        name: "StudioSearch"
        function test_editorWords() {
            const option = {key:"meters", label:"Meters",
                choices:[{value:"ring", label:"Ring", help:"Circular gauge"}],
                entries:[{label:"Network speed"}], fields:[{label:"GPU colors"}]}
            const pages = [{id:"fixture", title:"Fixture",
                navigation:{settingAliases:{meters:["Old name"]}},
                sections:[{title:"Bar", options:[option]}]}]
            for (const word of ["Circular gauge","GPU colors","Network speed","Old name"])
                compare(Routes.index(pages, word)[0].id, "fixture.meters", word)
            compare(Routes.index(pages, "Circular gauge")[0].choice.value, "ring")
        }
    }
    QtObject {
        id: fake
        property var page: ({id: "windows", live_preview: ["fixture"]})
        property bool showroom: false
        property bool numericOption: true
        property bool calm: false
        property var calls: []
        function localUrl(file) { return file; }
        function run(args, reply) {
            if (args[0] === "live-close") reply({ok: true});
            else calls = calls.concat([{args, reply}]);
        }
    }
    Studio.LiveSession { id: session; studio: fake; focused: true }
    TestCase {
        name: "LiveSession"

        function init() {
            session.close();
            fake.calls = [];
            fake.numericOption = true;
        }

        function test_drag() {
            for (let i = 0; i < 12; ++i) {
                session.update("rounding", i, false);
                wait(12);
            }
            compare(fake.calls.length, 1);
            verify(Number(fake.calls[0].args[4]) < 11);
            fake.calls[0].reply({ok: true, image: "intermediate", frames: ["old replay"]});
            compare(session.image, "intermediate");
            compare(session.frames.length, 0);
            tryVerify(() => fake.calls.length === 2);
            compare(fake.calls[1].args[4], "11");
            fake.calls[1].reply({ok: true, image: "latest"});
            compare(session.image, "latest");
        }

        function test_failed_frame_keeps_last_good_image_and_sends_latest() {
            session.update("rounding", 12, false);
            tryVerify(() => fake.calls.length === 1);
            fake.calls[0].reply({ok: true, image: "first"});
            session.update("rounding", 24, false);
            tryVerify(() => fake.calls.length === 2);
            session.update("rounding", 32, false);
            fake.calls[1].reply({ok: false, error: "timeout"});
            compare(session.image, "first");
            compare(session.error, "");
            tryVerify(() => fake.calls.length === 3);
            compare(fake.calls[2].args[4], "32");
            fake.calls[2].reply({ok: true, image: "recovered"});
            compare(session.image, "recovered");
        }

        function test_changed_subject() {
            fake.numericOption = false;
            session.update("theme", "A", true);
            tryVerify(() => fake.calls.length === 1);
            session.update("theme", "B", true);
            session.update("theme", "A", false);
            fake.calls[0].reply({ok: true, image: "stale A"});
            compare(session.image, "");
            tryVerify(() => fake.calls.length === 2);
            fake.calls[1].reply({ok: true, image: "fresh A"});
            compare(session.image, "fresh A");
            session.update("theme", "B", false);
            compare(session.image, "");
            tryVerify(() => fake.calls.length === 3);
            session.close();
            session.update("theme", "B", false);
            tryVerify(() => fake.calls.length === 4);
            fake.calls[2].reply({ok: true, image: "closed session"});
            verify(session.busy);
            compare(session.image, "");
            fake.calls[3].reply({ok: true, image: "new session"});
            compare(session.image, "new session");
        }
    }
}
