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
    readonly property string searching: qsTr("Searching for Bluetooth controllers…")
    readonly property string noBluetooth: qsTr("Bluetooth is not working here. Plug in a controller with a cable, or use a USB receiver.")
    property string statusText: searching
    property string qrUrl: ""
    property bool btAvailable: true     // false: nothing is searching, so no steps for it

    visible: active && !dismissed
    z: 800

    function notSearching(text) {
        pairedResetTimer.stop()
        root.btAvailable = false
        root.qrUrl = ""             // the phone's list needs the same search
        root.statusText = text
    }
    property int search: 0           // an answer to an earlier search is not this one's
    function startPairing() {
        const mine = ++search
        statusText = searching
        btAvailable = true
        Backend.call("system.bluetoothAutoPair", { active: true, owner: "screen" }, (r, err) => {
            // {active, error}: not active when there is no Bluetooth to search with.
            if (mine !== root.search || !root.visible || (!err && r && r.active !== false)) return
            root.notSearching(err ? qsTr("Mudos can't search for controllers now. Plug one in with a cable, or use a USB receiver.") : root.noBluetooth)
        })
        Backend.call("companion.controllerPairLink", {}, (r, err) => {
            if (!err && r && r.url && root.btAvailable) root.qrUrl = r.url
        })
    }
    // The link ends once a controller was connected through it. If that one
    // went away again while this screen is still up, offer a fresh one.
    function newLink() {
        Backend.call("companion.controllerPairLink", {}, (r, err) => { if (!err && r && r.url) root.qrUrl = r.url })
    }
    function stopPairing() {
        Backend.call("system.bluetoothAutoPair", { active: false, owner: "screen" })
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
        function onConnectedChanged() { if (Backend.connected && root.visible) root.startPairing() }   // a new service searches for nobody
        function onNotification(method, params) {
            if (!root.visible) return
            if (method === "bluetooth.searchStopped") { root.notSearching(root.noBluetooth); return }
            if (method === "bluetooth.pairing" && params && params.name)
                root.statusText = qsTr("Connecting to %1…").arg(params.name)
            else if (method === "bluetooth.paired" && params && params.name) {
                root.statusText = qsTr("%1 is paired. Press any button on it.").arg(params.name)
                pairedResetTimer.restart()
            } else if (method === "bluetooth.pairFailed" && params && params.name) {
                // Stays until the next try: it is what the player can act on.
                pairedResetTimer.stop()
                root.statusText = qsTr("Couldn't connect to %1. Turn on pairing on it again, or plug it in with a cable.").arg(params.name)
            }
        }
    }
    Timer {
        id: pairedResetTimer
        interval: 6000
        onTriggered: if (root.visible) root.statusText = root.searching
    }
    Timer {
        interval: 60000; repeat: true; running: root.visible
        onTriggered: root.newLink()      // the same link while it is unused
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
        height: Math.max(620, words.height + 2 * 56)   // the text decides, in any language
        radius: Theme.radiusLarge
        solid: true

        Row {
            anchors { fill: parent; margins: 56 }
            spacing: 64

            Column {
                id: words
                width: parent.width - (root.qrUrl ? 380 + 64 : 0)
                anchors.verticalCenter: parent.verticalCenter
                spacing: 24

                Text {
                    width: parent.width
                    text: qsTr("No controller connected")
                    wrapMode: Text.WordWrap
                    color: Theme.text
                    font.family: Theme.displayFont
                    font.pixelSize: Theme.textHero * 0.8
                    font.weight: Font.Bold
                }

                Row {
                    width: parent.width
                    spacing: 16
                    BusyDots { id: dots; visible: root.btAvailable; anchors.verticalCenter: parent.verticalCenter; pauseWhenIdle: true }
                    Text {
                        width: parent.width - (dots.visible ? dots.width + parent.spacing : 0)
                        text: root.statusText
                        color: Theme.text
                        font.family: Theme.font
                        font.pixelSize: Theme.textLarge
                        wrapMode: Text.WordWrap
                    }
                }

                Column {
                    width: parent.width
                    visible: root.btAvailable
                    spacing: 12
                    Text {
                        width: parent.width
                        text: qsTr("Turn on pairing on your controller. Mudos does the rest.")
                        color: Theme.text
                        font.family: Theme.font
                        font.pixelSize: Theme.textBody
                        wrapMode: Text.WordWrap
                    }
                    Text {
                        width: parent.width
                        text: [qsTr("Xbox: hold the small button on the top edge until the Xbox logo flashes fast."),
                               qsTr("PlayStation: hold Create (or Share) and the PS button until the light blinks fast."),
                               qsTr("Switch Pro or 8BitDo: hold the small button on the top edge until the lights run back and forth."),
                               qsTr("Or plug one in with a cable.")].join("\n")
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
                    text: qsTr("Not found? Scan this with your phone to choose your controller there.")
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
