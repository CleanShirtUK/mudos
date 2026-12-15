import QtQuick
import Mudos

// Shown automatically when no controller is connected: turns on continuous
// Bluetooth auto-pairing for gamepads AND shows a one-time QR code to let the
// player pick/pair a controller manually from a phone if needed. Dismisses the
// instant any controller connects.
FocusScope {
    id: root
    property var shell
    property bool active: false
    property bool dismissed: false
    property string statusText: "Searching for Bluetooth controllers…"
    property string qrUrl: ""
    property bool btAvailable: true

    visible: active && !dismissed
    z: 800

    function startPairing() {
        statusText = "Searching for Bluetooth controllers…"
        Backend.call("system.bluetoothAutoPair", { active: true }, (r, err) => {
            if (err) root.statusText = "Connect a USB controller, or scan the QR code to pair manually."
            else if (r && r.available === false) {
                root.btAvailable = false
                root.statusText = "Bluetooth adapter not detected — plug in a USB controller or receiver."
            }
        })
        Backend.call("companion.controllerPairLink", {}, (r, err) => {
            if (!err && r && r.url) root.qrUrl = r.url
        })
    }
    function stopPairing() {
        Backend.call("system.bluetoothAutoPair", { active: false })
    }

    // Set while this screen holds the focus it took: when it closes on its
    // own (a controller connected), Home gets it back. Only B did that, so a
    // newly paired controller didn't reach Home until B was pressed.
    property bool tookFocus: false

    onVisibleChanged: {
        if (visible) {
            startPairing()
            forceActiveFocus()
            tookFocus = true
        } else {
            stopPairing()
            if (tookFocus && shell) shell.focusContent()
            tookFocus = false
        }
    }
    Component.onDestruction: if (visible) stopPairing()

    Connections {
        target: Backend
        function onNotification(method, params) {
            if (!root.visible) return
            if (method === "bluetooth.discovered" && params && params.name)
                root.statusText = "Found " + params.name + "…"
            else if (method === "bluetooth.pairing" && params && params.name)
                root.statusText = "Pairing with " + params.name + "…"
            else if (method === "bluetooth.paired" && params && params.name) {
                root.statusText = params.name + " paired — waiting for controller input…"
                pairedResetTimer.restart()
            }
        }
    }
    Timer {
        id: pairedResetTimer
        interval: 6000
        onTriggered: if (root.visible) root.statusText = "Searching for Bluetooth controllers…"
    }

    // Keyboard escape hatch for testing / keyboard-only users
    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_Escape || Buttons.is(event, Buttons.b)) {
            root.tookFocus = false
            root.dismissed = true
            if (shell) shell.focusContent()
            event.accepted = true
        }
    }

    Rectangle {
        anchors.fill: parent
        color: Theme.fade(Theme.background, 0.92)
    }

    PanelSurface {
        anchors.centerIn: parent
        width: 1220
        height: 620
        radius: Theme.radiusLarge
        solid: true

        Row {
            anchors { fill: parent; margins: 56 }
            spacing: 64

            Column {
                width: parent.width - (root.qrUrl ? 380 + 64 : 0)
                anchors.verticalCenter: parent.verticalCenter
                spacing: 24

                Row {
                    spacing: 16
                    BusyDots { anchors.verticalCenter: parent.verticalCenter; pauseWhenIdle: true }
                    Text {
                        text: "PAIRING MODE ACTIVE"
                        color: Theme.accent
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        font.weight: Font.Bold
                        font.letterSpacing: 2.5
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }

                Text {
                    width: parent.width
                    text: "No controller connected"
                    color: Theme.text
                    font.family: Theme.displayFont
                    font.pixelSize: Theme.textHero * 0.8
                    font.weight: Font.Bold
                }

                Text {
                    width: parent.width
                    text: root.statusText
                    color: Theme.good
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                    wrapMode: Text.WordWrap
                }

                Column {
                    width: parent.width
                    spacing: 12
                    Text {
                        width: parent.width
                        text: "Put your controller into Bluetooth pairing mode and Mudos will pair it automatically:"
                        color: Theme.text
                        font.family: Theme.font
                        font.pixelSize: Theme.textBody
                        wrapMode: Text.WordWrap
                    }
                    Text {
                        width: parent.width
                        text: "• Xbox: Press and hold the Sync button (top) until the Xbox logo flashes rapidly.\n"
                              + "• PlayStation: Hold Create/Share + PS button until the light bar blinks.\n"
                              + "• Switch Pro / 8BitDo: Hold the Sync button until the LEDs chase.\n"
                              + "• Or plug in any USB controller or wireless dongle."
                        color: Theme.textDim
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        wrapMode: Text.WordWrap
                        lineHeight: 1.35
                    }
                }
            }

            Column {
                visible: root.qrUrl !== ""
                width: 380
                anchors.verticalCenter: parent.verticalCenter
                spacing: 16

                Rectangle {
                    width: 340
                    height: 340
                    anchors.horizontalCenter: parent.horizontalCenter
                    radius: Theme.radius
                    color: "white"
                    Image {
                        anchors { fill: parent; margins: 20 }
                        source: root.qrUrl ? "image://qr/" + encodeURIComponent(root.qrUrl) : ""
                        sourceSize: Qt.size(300, 300)
                        smooth: false
                        fillMode: Image.PreserveAspectFit
                    }
                }
                Text {
                    width: parent.width
                    text: "Need to pick a controller manually?\nScan with your phone"
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    lineHeight: 1.25
                }
            }
        }
    }
}
