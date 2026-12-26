import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs as Dialogs
import QtQuick.Layouts
import "Nav.js" as Nav
import "adaptive" as A

ColumnLayout {
    id: editor
    required property var option
    required property color borderColor
    required property color fallbackColor
    signal submit(var value)
    signal draft(var value)
    signal invalid(string message)

    readonly property string candidateText: edit.text
    readonly property bool typed: edit.text !== initial
    // A preset has its tile. The field is for words of your own.
    readonly property var preset: (option.choices || []).find(c => c.value === option.current)
    readonly property bool colorList: option.format === "color-list"
    readonly property bool singleColor: ["color", "color-alpha"].includes(option.format)
    readonly property string initial: {
        if (preset) return "";
        if (colorList && Array.isArray(option.current))
            return option.current.join(", ");
        if (option.format === "json-object")
            return JSON.stringify(option.current ?? {});
        return String(option.current ?? "");
    }
    readonly property var colors: edit.text.trim() ? edit.text.split(",").map(s => s.trim()) : []
    readonly property int maxColors: option.max_items ?? (option.key === "palette.rainbow" ? 8 : 10)
    property int pickerIndex: 0
    property bool allowAlpha: false
    property bool keepAlpha: false

    onOptionChanged: if (edit) edit.text = initial
    onInitialChanged: if (edit) edit.text = initial

    function draftText() {
        if (edit.text === initial) return;
        if (colorList) {
            if (colors.length && colors.every(c => /^#[0-9a-f]{6}([0-9a-f]{2})?$/i.test(c)))
                draft(colors);
        } else if (option.format === "json-object") {
            try { draft(JSON.parse(edit.text)); } catch (_) {}
        } else if (!singleColor || /^#[0-9a-f]{6}([0-9a-f]{2})?$/i.test(edit.text)) {
            draft(edit.text);
        }
    }
    function commit() {
        if (!typed) return;
        const value = edit.text;
        if (!value || (colorList && !value.trim())) {
            if (colorList && option.min_items)
                invalid("Enter at least " + option.min_items + " colors.");
            else if (option.empty_is_value === true || option.can_unset)
                submit("");
            else
                invalid("Enter a value.");
            return;
        }
        if (option.format === "json-object") {
            try {
                const object = JSON.parse(value);
                if (!object || typeof object !== "object" || Array.isArray(object))
                    throw new Error();
                submit(object);
            } catch (_) {
                invalid("Enter a JSON object.");
            }
        } else {
            submit(colorList ? colors : value);
        }
    }

    function pick(index) {
        pickerIndex = index;
        const value = colorList ? (colors[index] || "") : edit.text;
        keepAlpha = option.color_alpha !== false && (option.format === "color-alpha" || /^#[\da-f]{8}$/i.test(value));
        allowAlpha = (colorList && option.color_alpha !== false) || keepAlpha;
        colorPicker.selectedColor = /^#[\da-f]{8}$/i.test(value) ? "#" + value.slice(7, 9) + value.slice(1, 7) :
            /^#[\da-f]{6}$/i.test(value) ? value : fallbackColor;
        colorPicker.open();
    }

    function colorHex(value) {
        return Math.round(value * 255).toString(16).padStart(2, "0");
    }

    RowLayout {
        Layout.fillWidth: true
        TextField {
            id: edit
            Layout.fillWidth: true
            text: editor.initial
            placeholderText: editor.preset?.label || editor.option.placeholder || ""
            selectByMouse: true
            implicitHeight: 36
            leftPadding: 12; rightPadding: 12
            font.family: "Inter"; font.pixelSize: 14
            color: "#ecf8ff"; placeholderTextColor: "#a5c4d8"
            selectionColor: "#236b81"; selectedTextColor: "white"
            background: Rectangle { color: "#0a1728"; radius: 8; border.color: edit.activeFocus ? "#63f6f5" : "#36526a" }
            Accessible.name: editor.option.label || "Value"
            onTextChanged: if (edit.text !== editor.initial) editor.draftText()
            onAccepted: editor.commit()
        }
        A.Chip {
            visible: editor.singleColor
            text: "Pick color…"
            onClicked: editor.pick(0)
        }
        A.Chip {
            visible: ["directory", "image", "sound"].includes(editor.option.picker)
            text: "Browse…"
            onClicked: editor.option.picker === "directory" ? folderPicker.open() : filePicker.open()
        }
        A.Chip {
            visible: editor.typed
            primary: true
            text: "Save"
            onClicked: editor.commit()
        }
    }

    Flow {
        Layout.fillWidth: true
        visible: editor.colorList
        spacing: 5
        Repeater {
            model: editor.colors
            delegate: A.Chip {
                id: swatch
                required property string modelData
                required property int index
                text: modelData
                Accessible.name: "Edit color " + (index + 1) + " " + modelData
                onClicked: editor.pick(index)
                contentItem: RowLayout {
                    spacing: 7
                    Rectangle {
                        Layout.leftMargin: 5
                        Layout.preferredWidth: 14
                        Layout.preferredHeight: 14
                        radius: 3
                        border.color: editor.borderColor
                        color: /^#[\da-f]{8}$/i.test(swatch.modelData)
                            ? "#" + swatch.modelData.slice(7, 9) + swatch.modelData.slice(1, 7)
                            : /^#[\da-f]{6}$/i.test(swatch.modelData) ? swatch.modelData : "transparent"
                    }
                    Label { text: swatch.modelData; color: "#d3dff1"; font.family: "Inter"; font.pixelSize: 13; Layout.rightMargin: 5 }
                }
            }
        }
        A.Chip {
            text: "Add color…"
            enabled: editor.colors.length < editor.maxColors
            onClicked: editor.pick(editor.colors.length)
        }
    }

    Dialogs.ColorDialog {
        id: colorPicker
        title: "Pick a color"
        options: editor.allowAlpha ? Dialogs.ColorDialog.ShowAlphaChannel : 0
        onAccepted: {
            const selected = selectedColor;
            const rgb = "#" + editor.colorHex(selected.r) + editor.colorHex(selected.g) + editor.colorHex(selected.b);
            const value = rgb + (editor.keepAlpha || selected.a < 1 ? editor.colorHex(selected.a) : "");
            if (editor.colorList) {
                const result = editor.colors.slice();
                result[editor.pickerIndex] = value;
                edit.text = result.join(", ");
            } else {
                edit.text = value;
            }
        }
    }
    Dialogs.FolderDialog {
        id: folderPicker
        onAccepted: edit.text = decodeURIComponent(selectedFolder.toString().replace(/^file:\/\//, ""))
    }
    Dialogs.FileDialog {
        id: filePicker
        nameFilters: [editor.option.picker === "sound" ? Nav.sounds : "Images (*.png *.jpg *.jpeg *.webp *.avif *.bmp *.gif *.svg)", "All files (*)"]
        onAccepted: edit.text = decodeURIComponent(selectedFile.toString().replace(/^file:\/\//, ""))
    }
}
