import QtQuick
import QtQuick.Effects
import Quickshell
import Quickshell.Wayland
import Quickshell.Io
import qs
import qs.components
import "Glyphs.js" as G

// DESIGN MOCK of the pre-desktop BrOS installer (see welcome/INSTALLER-DESIGN.md). Not an installer: it draws the
// screens with Welcome's own components, so the engineering agent has pixel targets in the same language (Calamares
// can host QML pages). `qs -p ui/installer-mock.qml ipc call installer go disk` switches screens.
ShellRoot {
    id: root
    property string screenId: Quickshell.env("INSTALLER_SCREEN") || "welcome"
    property real hold: 0
    readonly property var steps: ["welcome", "wifi", "where", "disk", "you", "summary", "installing", "done"]
    readonly property var stepNames: ["Hello", "Wi-Fi", "Where", "Disk", "You", "Check", "Install", "Done"]

    PanelWindow {
        color: Theme.bg
        anchors { top: true; bottom: true; left: true; right: true }
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "bros-installer-mock"

        Item {
            id: sc
            anchors.fill: parent
            // the stage: a deep field with the deck's light, the ring far away (no desktop exists yet)
            Rectangle {
                anchors.fill: parent
                gradient: Gradient {
                    GradientStop { position: 0.0; color: "#0b0d16" }
                    GradientStop { position: 0.6; color: "#0a0b12" }
                    GradientStop { position: 1.0; color: "#120a1c" }
                }
            }
            Ring { size: Math.min(sc.width, sc.height) * 1.1; anchors.centerIn: parent; anchors.horizontalCenterOffset: sc.width * 0.32; opacity: 0.16; thickness: 6 }
            Image { anchors.fill: parent; source: Theme.asset("grain.png"); fillMode: Image.Tile; opacity: 0.5 }
            Text { x: 46; y: 34; text: "BrOS"; font.family: Theme.fontUi; font.pixelSize: 26; font.weight: Font.Black; color: Theme.hot }
            Text { x: 118; y: 44; text: "INSTALLER · 2026.11 FULL SEND"; font.family: Theme.fontHud; font.pixelSize: 13; font.letterSpacing: 3; color: Theme.muted }

            // the step rail (Top Shelf gems with names)
            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                y: 40
                spacing: 22
                Repeater {
                    model: root.steps.length
                    Row {
                        spacing: 8
                        property int i: index
                        property int at: root.steps.indexOf(root.screenId)
                        Rectangle { width: 11; height: 11; rotation: 45; anchors.verticalCenter: parent.verticalCenter
                                    color: i < at ? Theme.rb(i) : (i === at ? Theme.hot : "transparent"); border.color: i === at ? Theme.hot : Theme.rb(i); border.width: 1.3 }
                        Text { text: root.stepNames[i].toUpperCase(); font.family: Theme.fontHud; font.pixelSize: 12; font.letterSpacing: 2
                               color: i === at ? Theme.hot : Theme.muted; anchors.verticalCenter: parent.verticalCenter }
                    }
                }
            }

            GlassCard {
                id: card
                width: Math.min(1180, sc.width - 160)
                height: sc.height - 190
                anchors.horizontalCenter: parent.horizontalCenter
                y: 96
                Loader {
                    anchors.fill: parent
                    anchors.margins: 40
                    sourceComponent: ({ welcome: sWelcome, wifi: sWifi, where: sWhere, disk: sDisk, you: sYou, summary: sSummary,
                                        installing: sInstalling, done: sDone })[root.screenId]
                }
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom; anchors.bottomMargin: 30
                text: "DESIGN MOCK — welcome/INSTALLER-DESIGN.md · Esc goes back · Enter goes on · every screen has plain words under the bro line"
                font.family: Theme.fontHud; font.pixelSize: 12; font.letterSpacing: 1.5; color: Theme.alpha(Theme.muted, 0.7)
            }
        }
    }

    component Head: Column {
        property string kicker: ""
        property string title: ""
        property string sub: ""
        width: parent ? parent.width : 800
        spacing: 8
        Text { text: kicker; font.family: Theme.fontHud; font.pixelSize: 13; font.letterSpacing: 3.2; color: Theme.accent }
        Text { text: title; font.family: Theme.fontUi; font.pixelSize: 44; font.weight: Font.Black; color: Theme.hot; width: parent.width; wrapMode: Text.WordWrap }
        Text { text: sub; font.family: Theme.fontUi; font.pixelSize: 17; color: Theme.muted; width: parent.width; wrapMode: Text.WordWrap }
    }
    component Foot: Row {
        property string next: "next"
        property bool danger: false
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        spacing: 10
        NeonButton { text: "back"; quiet: true; glyph: G.g("left") }
        NeonButton { text: next; primary: true; glyph: G.g("right") }
    }
    component Field: Column {
        property string label: ""
        property string value: ""
        property string hint: ""
        property bool focused: false
        spacing: 6
        width: 420
        Text { text: label.toUpperCase(); font.family: Theme.fontHud; font.pixelSize: 12; font.letterSpacing: 2.4; color: Theme.muted }
        Chamfer {
            width: parent.width; height: 46; cut: 10
            rainbowEdge: focused; edge: Theme.muted; edgeOpacity: focused ? 1 : 0.4; doubleEdge: focused; inset: 4
            fill: Theme.alpha(Theme.bg, 0.6)
            Text { x: 16; anchors.verticalCenter: parent.verticalCenter; text: value; font.family: Theme.fontUi; font.pixelSize: 17; color: Theme.hot }
        }
        Text { visible: hint !== ""; text: hint; font.family: Theme.fontUi; font.pixelSize: 12; color: Theme.alpha(Theme.muted, 0.9) }
    }
    component Gems: Row {
        property int n: 9
        spacing: 7
        Repeater {
            model: n
            Text { text: "◆"; font.pixelSize: 22; color: Theme.rb(index); style: Text.Outline; styleColor: Theme.alpha(Theme.hot, 0.4)
                   y: index === n - 1 ? -4 : 0 }
        }
    }
    component Check: Row {
        property string label: ""
        property string value: ""
        property string level: "ok"      // ok | warn | bad
        spacing: 12
        Text { text: level === "ok" ? "●" : (level === "warn" ? "▲" : "■"); color: level === "ok" ? Theme.good : (level === "warn" ? Theme.warn : Theme.bad)
               font.pixelSize: 14; anchors.verticalCenter: parent.verticalCenter }
        Text { text: label; width: 150; font.family: Theme.fontHud; font.pixelSize: 14; font.letterSpacing: 1.5; color: Theme.muted }
        Text { text: value; font.family: Theme.fontUi; font.pixelSize: 15; color: Theme.fg }
    }

    // ------------------------------------------------------------------------------------------------ screens
    Component {
        id: sWelcome
        Item {
            Ring { id: rg; size: 150; anchors.horizontalCenter: parent.horizontalCenter }
            Column {
                anchors.top: rg.bottom; anchors.topMargin: 20
                width: parent.width
                spacing: 12
                Text { anchors.horizontalCenter: parent.horizontalCenter; text: "welcome to BrOS."; font.family: Theme.fontUi; font.pixelSize: 52; font.weight: Font.Black; color: Theme.hot }
                Text { anchors.horizontalCenter: parent.horizontalCenter; text: "Two steps: put BrOS on this machine, then make it yours. Nothing is written until you say \"send it\"."
                       font.family: Theme.fontUi; font.pixelSize: 17; color: Theme.muted }
                Item { width: 1; height: 14 }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 40
                    Column {
                        spacing: 10
                        Text { text: "LANGUAGE"; font.family: Theme.fontHud; font.pixelSize: 12; font.letterSpacing: 2.4; color: Theme.muted }
                        Repeater {
                            model: [["English (US)", true], ["Español", false], ["Deutsch", false], ["Français", false], ["Português (BR)", false], ["日本語", false]]
                            Chip { width: 300; text: modelData[0]; selected: modelData[1]; glyph: modelData[1] ? G.g("check") : "" }
                        }
                        Text { text: "guessed from the keyboard and the clock — change it any time"; font.family: Theme.fontUi; font.pixelSize: 12; color: Theme.muted }
                    }
                    Column {
                        spacing: 10
                        width: 420
                        Text { text: "YOUR RIG"; font.family: Theme.fontHud; font.pixelSize: 12; font.letterSpacing: 2.4; color: Theme.muted }
                        Check { label: "CPU"; value: "8 threads · AVX2 · fine" }
                        Check { label: "GRAPHICS"; value: "NVIDIA RTX 4060 + Intel · drivers included" }
                        Check { label: "MEMORY"; value: "16 GB" }
                        Check { label: "DISK"; value: "1 TB NVMe · Windows on it (ride along OK)" }
                        Check { label: "POWER"; value: "battery 82 % · plug in to install"; level: "warn" }
                        Check { label: "NETWORK"; value: "Wi-Fi found · not connected yet"; level: "warn" }
                        Check { label: "SECURE BOOT"; value: "off · good"; }
                        Item { width: 1; height: 8 }
                        Row {
                            spacing: 8
                            Chip { text: "bigger text"; small: true; glyph: G.g("eye") }
                            Chip { text: "high contrast"; small: true }
                            Chip { text: "less motion"; small: true }
                            Chip { text: "read it to me"; small: true }
                        }
                    }
                }
            }
            Foot { next: "let's go" }
        }
    }
    Component {
        id: sWifi
        Item {
            Head { id: h; kicker: "01 · GET ONLINE"; title: "Hook it up."; sub: "Wi-Fi makes the install fresher and adds the extras. No Wi-Fi? BrOS installs from the stick — you can connect later." }
            Column {
                anchors.top: h.bottom; anchors.topMargin: 28
                spacing: 10
                Repeater {
                    model: [["SampleNet-5G", 4, true, true], ["SampleNet", 3, true, false], ["Starbucks Guest", 2, false, false], ["DIRECT-printer", 1, true, false]]
                    Chamfer {
                        width: 620; height: 52; cut: 10
                        rainbowEdge: modelData[3]; edge: Theme.muted; edgeOpacity: modelData[3] ? 1 : 0.35; doubleEdge: modelData[3]; inset: 4
                        fill: modelData[3] ? Theme.alpha(Theme.accent, 0.12) : Theme.alpha(Theme.bg, 0.4)
                        Row {
                            x: 18; anchors.verticalCenter: parent.verticalCenter; spacing: 14
                            Row { spacing: 3; anchors.verticalCenter: parent.verticalCenter
                                  Repeater { model: 4; Rectangle { width: 5; height: 6 + index * 5; anchors.bottom: parent.bottom; color: index < modelData[1] ? Theme.accent : Theme.alpha(Theme.fg, 0.15) } } }
                            Text { text: modelData[0]; font.family: Theme.fontUi; font.pixelSize: 17; font.weight: Font.Bold; color: Theme.hot; width: 380 }
                            Text { text: modelData[2] ? "🔒" : "open"; font.pixelSize: 14; color: Theme.muted }
                        }
                    }
                }
            }
            Column {
                x: 690; anchors.top: h.bottom; anchors.topMargin: 28
                spacing: 12
                Text { text: "PASSWORD FOR SampleNet-5G"; font.family: Theme.fontHud; font.pixelSize: 12; font.letterSpacing: 2.4; color: Theme.muted }
                Chamfer {
                    width: 400; height: 52; cut: 10; rainbowEdge: true; doubleEdge: true; inset: 4; fill: Theme.alpha(Theme.bg, 0.6)
                    Gems { x: 16; anchors.verticalCenter: parent.verticalCenter; n: 11 }
                }
                Text { width: 400; wrapMode: Text.WordWrap; text: "Passwords are typed as gems (the lock screen's look). Shown once, never logged, handed to NetworkManager over its own API."
                       font.family: Theme.fontUi; font.pixelSize: 13; color: Theme.muted }
                Chip { text: "install offline from the stick instead"; glyph: G.g("usb") }
            }
            Foot { next: "connect" }
        }
    }
    Component {
        id: sWhere
        Item {
            Head { id: h; kicker: "02 · WHERE YOU ARE"; title: "Your clock and your keys."; sub: "Found from the network. Check it, fix it if it's off." }
            Chamfer {
                anchors.top: h.bottom; anchors.topMargin: 26
                width: 640; height: 330; cut: 18; rainbowEdge: false; edge: Theme.muted; edgeOpacity: 0.4
                fill: Theme.alpha(Theme.bg, 0.5)
                // a schematic world in scanlines with the neon pin
                Repeater {
                    model: 22
                    Rectangle { x: 24; y: 24 + index * 13; width: 592 * (0.45 + 0.5 * Math.abs(Math.sin(index * 0.7))); height: 2; color: Theme.alpha(Theme.accent, 0.10 + 0.05 * (index % 3)) }
                }
                Rectangle { x: 168; y: 128; width: 18; height: 18; radius: 9; color: Theme.hot
                            layer.enabled: true; layer.effect: MultiEffect { shadowEnabled: true; shadowColor: Theme.accent; shadowBlur: 1; shadowOpacity: 1; blurMax: 30; autoPaddingEnabled: true; shadowHorizontalOffset: 0; shadowVerticalOffset: 0 } }
                Text { x: 196; y: 120; text: "Los Angeles · 10:42"; font.family: Theme.fontHud; font.pixelSize: 18; color: Theme.hot }
            }
            Column {
                x: 690; anchors.top: h.bottom; anchors.topMargin: 26
                spacing: 18
                Field { label: "Time zone"; value: "America/Los_Angeles"; hint: "from the network · type to search" }
                Field { label: "Keyboard"; value: "English (US)"; hint: "detected from the keys you just pressed" }
                Field { label: "Try your keyboard"; value: "the quick brown fox · @#$ ñ"; focused: true; hint: "type here before you set a password" }
            }
            Foot {}
        }
    }
    Component {
        id: sDisk
        Item {
            Head { id: h; kicker: "03 · WHERE BrOS GOES"; title: "Ride along, or full send?"; sub: "Both are automatic. You'll see exactly what changes before anything is written." }
            Row {
                anchors.top: h.bottom; anchors.topMargin: 26
                spacing: 24
                Chamfer {
                    width: 520; height: 380; cut: 18; rainbowEdge: true; doubleEdge: true; inset: 6
                    fill: Theme.alpha(Theme.accent, 0.10)
                    Column {
                        x: 26; y: 22; width: parent.width - 52; spacing: 10
                        Row { spacing: 12
                              Text { text: G.g("windows"); font.family: Theme.fontGlyph; font.pixelSize: 30; color: Theme.accent }
                              Text { text: "Ride along"; font.family: Theme.fontUi; font.pixelSize: 30; font.weight: Font.Black; color: Theme.hot }
                              Star { size: 18; anchors.verticalCenter: parent.verticalCenter } }
                        Text { width: parent.width; wrapMode: Text.WordWrap; text: "Keep Windows. BrOS takes some of the free space, and the power menu's \"Switch teams\" goes back to Windows any time."
                               font.family: Theme.fontUi; font.pixelSize: 15; color: Theme.fg }
                        Item { width: 1; height: 6 }
                        Text { text: "BEFORE"; font.family: Theme.fontHud; font.pixelSize: 11; font.letterSpacing: 2; color: Theme.muted }
                        Row { spacing: 2
                              Rectangle { width: 22; height: 30; color: "#3a4150" }
                              Rectangle { width: 430; height: 30; color: "#2a6db0"; Text { anchors.centerIn: parent; text: "Windows · 1 TB · 610 GB free"; color: "white"; font.pixelSize: 12; font.family: Theme.fontUi } } }
                        Text { text: "AFTER"; font.family: Theme.fontHud; font.pixelSize: 11; font.letterSpacing: 2; color: Theme.muted }
                        Row { spacing: 2
                              Rectangle { width: 22; height: 30; color: "#3a4150" }
                              Rectangle { width: 250; height: 30; color: "#2a6db0"; Text { anchors.centerIn: parent; text: "Windows 550 GB"; color: "white"; font.pixelSize: 12; font.family: Theme.fontUi } }
                              Rectangle { width: 178; height: 30
                                          gradient: Gradient { orientation: Gradient.Horizontal; GradientStop { position: 0; color: Theme.rb(0) } GradientStop { position: 0.5; color: Theme.rb(3) } GradientStop { position: 1; color: Theme.rb(6) } }
                                          Text { anchors.centerIn: parent; text: "BrOS 450 GB"; color: "black"; font.pixelSize: 12; font.weight: Font.Bold; font.family: Theme.fontUi } } }
                        NeonSlider { width: 452; label: "space for BrOS"; from: 60; to: 600; step: 10; value: 450; unit: "GB" }
                    }
                }
                Chamfer {
                    width: 520; height: 380; cut: 18; rainbowEdge: false; edge: Theme.bad; edgeOpacity: 0.75; inset: 6
                    fill: Theme.alpha(Theme.bad, 0.05)
                    Column {
                        x: 26; y: 22; width: parent.width - 52; spacing: 10
                        Row { spacing: 12
                              Text { text: G.g("fire"); font.family: Theme.fontGlyph; font.pixelSize: 30; color: Theme.bad }
                              Text { text: "Full send"; font.family: Theme.fontUi; font.pixelSize: 30; font.weight: Font.Black; color: Theme.hot } }
                        Text { width: parent.width; wrapMode: Text.WordWrap; text: "Erase this whole disk and give it all to BrOS. Windows and every file on this disk are gone. Back up first."
                               font.family: Theme.fontUi; font.pixelSize: 15; color: Theme.fg }
                        Item { width: 1; height: 6 }
                        Text { text: "TYPE THE DISK'S NAME TO UNLOCK THIS"; font.family: Theme.fontHud; font.pixelSize: 11; font.letterSpacing: 2; color: Theme.muted }
                        Chamfer { width: 452; height: 44; cut: 8; rainbowEdge: false; edge: Theme.bad; edgeOpacity: 0.5; fill: Theme.alpha(Theme.bg, 0.6)
                                  Text { x: 14; anchors.verticalCenter: parent.verticalCenter; text: "Samsung 990 PRO 1TB"; color: Theme.alpha(Theme.fg, 0.35); font.pixelSize: 15; font.family: Theme.fontUi } }
                    }
                }
            }
            Column {
                anchors.bottom: parent.bottom; anchors.bottomMargin: 70
                spacing: 8
                Text { text: "SAFETY CHECKS"; font.family: Theme.fontHud; font.pixelSize: 12; font.letterSpacing: 2.4; color: Theme.muted }
                Row { spacing: 26
                      Check { label: "BITLOCKER"; value: "off"; }
                      Check { label: "FAST STARTUP"; value: "on · turn it off in Windows first"; level: "warn" }
                      Check { label: "BACKED UP?"; value: "I have a backup"; level: "warn" } }
                Row { spacing: 10
                      Chip { text: "lock the vault (encrypt BrOS)"; small: true; glyph: G.g("lock") }
                      Chip { text: "how do I turn off Fast Startup?"; small: true } }
            }
            Foot { next: "ride along" }
        }
    }
    Component {
        id: sYou
        Item {
            Head { id: h; kicker: "04 · YOU"; title: "Who's riding?"; sub: "Your name, this computer's name, and the password you'll unlock it with." }
            Grid {
                anchors.top: h.bottom; anchors.topMargin: 30
                columns: 2; columnSpacing: 40; rowSpacing: 22
                Field { label: "Your name"; value: "Demo" }
                Field { label: "Computer name"; value: "demo-bros"; hint: "how it shows up on your network · letters, digits, dashes" }
                Field { label: "Username"; value: "demo"; hint: "lowercase · from your name" }
                Column {
                    spacing: 6; width: 420
                    Text { text: "PASSWORD"; font.family: Theme.fontHud; font.pixelSize: 12; font.letterSpacing: 2.4; color: Theme.muted }
                    Chamfer { width: 420; height: 46; cut: 10; rainbowEdge: true; doubleEdge: true; inset: 4; fill: Theme.alpha(Theme.bg, 0.6)
                              Gems { x: 16; anchors.verticalCenter: parent.verticalCenter; n: 12 } }
                    Text { text: "strong · 12 characters · this is also your admin password"; font.family: Theme.fontUi; font.pixelSize: 12; color: Theme.good }
                }
                Item { width: 1; height: 1 }
                Column {
                    spacing: 6; width: 420
                    Text { text: "ONE MORE TIME"; font.family: Theme.fontHud; font.pixelSize: 12; font.letterSpacing: 2.4; color: Theme.muted }
                    Chamfer { width: 420; height: 46; cut: 10; rainbowEdge: false; edge: Theme.good; edgeOpacity: 0.8; fill: Theme.alpha(Theme.bg, 0.6)
                              Gems { x: 16; anchors.verticalCenter: parent.verticalCenter; n: 12 } }
                    Text { text: "match ✓"; font.family: Theme.fontUi; font.pixelSize: 12; color: Theme.good }
                }
            }
            Row { anchors.bottom: parent.bottom; anchors.bottomMargin: 70; spacing: 10
                  Chip { text: "log in automatically"; small: true }
                  Chip { text: "ask for my password (recommended)"; small: true; selected: true } }
            Foot {}
        }
    }
    Component {
        id: sSummary
        Item {
            Head { id: h; kicker: "05 · LAST LOOK"; title: "Here's what happens."; sub: "Nothing has been written yet. Hold the button to send it." }
            Column {
                anchors.top: h.bottom; anchors.topMargin: 24
                spacing: 12
                Repeater {
                    model: [["drive", "Windows shrinks from 1 TB to 550 GB. Your files stay."], ["usb", "BrOS gets 450 GB (btrfs, snapshots on) and boots with Limine."],
                            ["windows", "The boot menu gets BrOS and Windows; \"Switch teams\" in the power menu goes back."],
                            ["account", "You: Demo (demo) on demo-bros, password protected."], ["world", "Los Angeles time · English (US) · SampleNet-5G."],
                            ["apps", "Then: the desktop, Welcome, and the apps you pick — about 10 minutes."]]
                    Row { spacing: 14
                          Text { text: G.g(modelData[0]); font.family: Theme.fontGlyph; font.pixelSize: 20; color: Theme.rb(index) }
                          Text { text: modelData[1]; font.family: Theme.fontUi; font.pixelSize: 17; color: Theme.fg } }
                }
            }
            // hold to send it: Peace Out's charging ring
            Item {
                anchors.right: parent.right; anchors.rightMargin: 40
                anchors.verticalCenter: parent.verticalCenter
                width: 230; height: 260
                Ring { id: hr; size: 200; anchors.horizontalCenter: parent.horizontalCenter; sweep: 360 * 0.62 }
                Text { anchors.centerIn: hr; text: "send it"; font.family: Theme.fontUi; font.pixelSize: 30; font.weight: Font.Black; color: Theme.hot }
                Text { anchors.top: hr.bottom; anchors.topMargin: 14; anchors.horizontalCenter: parent.horizontalCenter
                       text: "hold Enter (or click and hold) · 1.6 s"; font.family: Theme.fontHud; font.pixelSize: 13; color: Theme.muted }
            }
            Row { anchors.right: parent.right; anchors.bottom: parent.bottom; spacing: 10
                  NeonButton { text: "back"; quiet: true; glyph: G.g("left") } }
        }
    }
    Component {
        id: sInstalling
        Item {
            Ring { id: pr; size: 260; anchors.horizontalCenter: parent.horizontalCenter; y: 10; sweep: 360 * 0.47 }
            Text { anchors.centerIn: pr; text: "47 %"; font.family: Theme.fontHud; font.pixelSize: 44; color: Theme.hot }
            Column {
                anchors.top: pr.bottom; anchors.topMargin: 18
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 8
                Text { anchors.horizontalCenter: parent.horizontalCenter; text: "Laying down the base…"; font.family: Theme.fontUi; font.pixelSize: 34; font.weight: Font.Black; color: Theme.hot }
                Text { anchors.horizontalCenter: parent.horizontalCenter; text: "about 6 minutes left · 1.2 GB from the stick, 0.4 GB downloading"; font.family: Theme.fontUi; font.pixelSize: 16; color: Theme.muted }
            }
            Row {
                anchors.bottom: parent.bottom; anchors.bottomMargin: 70
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 18
                Repeater {
                    model: [["fire", "Close a window with three fingers up. It burns."], ["cube", "Your desktops are a cube. Swipe and it turns."], ["shield", "Anything weird? SUPER + CTRL + ALT + B. Instantly plain."]]
                    Chamfer {
                        width: 330; height: 110; cut: 12; rainbowEdge: index === 0; doubleEdge: index === 0; edge: Theme.muted; edgeOpacity: index === 0 ? 1 : 0.35; inset: 4
                        fill: Theme.alpha(Theme.bg, 0.5)
                        Row { x: 18; anchors.verticalCenter: parent.verticalCenter; spacing: 14
                              Text { text: G.g(modelData[0]); font.family: Theme.fontGlyph; font.pixelSize: 34; color: Theme.rb(index * 2 + 1) }
                              Text { width: 240; wrapMode: Text.WordWrap; text: modelData[1]; font.family: Theme.fontUi; font.pixelSize: 15; color: Theme.fg } }
                    }
                }
            }
            Row { anchors.right: parent.right; anchors.bottom: parent.bottom; spacing: 10
                  NeonButton { text: "show the log"; quiet: true } }
        }
    }
    Component {
        id: sDone
        Item {
            Ring { id: dr; size: 200; anchors.horizontalCenter: parent.horizontalCenter; y: 20 }
            Text { anchors.centerIn: dr; text: "BrOS"; font.family: Theme.fontUi; font.pixelSize: 40; font.weight: Font.Black; color: Theme.hot }
            Column {
                anchors.top: dr.bottom; anchors.topMargin: 26
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 12
                Text { anchors.horizontalCenter: parent.horizontalCenter; text: "Sent."; font.family: Theme.fontUi; font.pixelSize: 56; font.weight: Font.Black; color: Theme.hot }
                Text { anchors.horizontalCenter: parent.horizontalCenter; text: "Restart into BrOS. Pull the stick when the screen goes dark. Welcome picks it up from there."
                       font.family: Theme.fontUi; font.pixelSize: 17; color: Theme.muted }
            }
            Row { anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; spacing: 12
                  NeonButton { text: "restart into BrOS"; primary: true; glyph: G.g("power") }
                  NeonButton { text: "stay in the live session"; quiet: true } }
        }
    }

    IpcHandler {
        target: "installer"
        function go(id: string): void { root.screenId = id }
    }
}
