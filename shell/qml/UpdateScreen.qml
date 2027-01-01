import QtQuick
import Mudos

// Full-screen, non-interruptible overlay while Mudos or system updates run
// (modeled on Bc250TestScreen.qml). Survives mudosd restarts, suppresses
// reconnect/controller prompts, shows clean live progress, and restarts cleanly.
FocusScope {
    id: root
    property var shell
    property var status: ({})
    property bool updating: false
    property bool restarting: false
    property bool finishing: false
    property bool failed: false
    property string failureText: ""
    property string pendingScope: ""
    property bool tookFocus: false

    readonly property var run: (status && status.run) || ({})
    readonly property string scope: String(run.scope || pendingScope || "")
    readonly property string latestLog: {
        const log = run.log
        if (!log || !log.length) return ""
        return cleanLog(log[log.length - 1])
    }
    readonly property bool active: updating || restarting || finishing || failed

    visible: active
    z: 900

    function cleanLog(line) {
        return String(line || "").replace(/\x1b\[[0-9;]*m/g, "").trim()
    }

    function refresh() {
        Backend.call("updates.status", {}, (r, e) => {
            if (!e && r) root.take(r)
        })
    }

    function begin(updateScope) {
        pendingScope = updateScope || ""
        failed = false
        failureText = ""
        restarting = false
        finishing = false
        updating = true
        refresh()
    }

    function beginRestart(kind) {
        failed = false
        failureText = ""
        updating = false
        finishing = false
        restarting = true
        restartDelay.restartKind = kind || "reboot"
        triggerRestart(restartDelay.restartKind)
    }

    function abortStart() {
        if (updating && !(run && run.state === "running"))
            updating = false
    }

    function triggerRestart(kind) {
        Backend.call("updates.restart", { kind: kind || "reboot" }, (r, e) => {
            if (e) {
                root.restarting = false
                root.failed = true
                root.failureText = String(e)
            }
        })
    }

    function take(st) {
        root.status = st || ({})
        const r = (root.status && root.status.run) || ({})
        if (r.state === "running") {
            root.updating = true
            root.failed = false
            root.finishing = false
            root.restarting = false
        } else if (root.updating && r.state === "done") {
            root.updating = false
            if (root.status.restart) {
                root.restarting = true
                restartDelay.restartKind = root.status.restart
                restartDelay.restart()
            } else {
                root.finishing = true
                finishDelay.restart()
            }
        } else if (root.updating && r.state === "failed") {
            root.updating = false
            root.failed = true
            root.failureText = r.error || root.status.lastResult || qsTr("The update did not finish. Try again later.")
        }
    }

    Component.onCompleted: if (Backend.connected) refresh()
    Connections {
        target: Backend
        function onConnectedChanged() { if (Backend.connected) root.refresh() }
        function onNotification(method, params) {
            if (method === "updates.changed" && params) root.take(params)
        }
    }
    Timer {
        interval: 1500
        repeat: true
        running: root.updating && Backend.connected
        onTriggered: root.refresh()
    }
    Timer {
        id: restartDelay
        property string restartKind: "reboot"
        interval: 1200
        onTriggered: root.triggerRestart(restartKind)
    }
    Timer {
        id: finishDelay
        interval: 1200
        onTriggered: {
            root.finishing = false
            if (root.shell) root.shell.toast(qsTr("Update installed"), "good")
        }
    }
    Timer {
        interval: 180000
        running: root.active && !Backend.connected
        onTriggered: if (root.shell) root.shell.showRecovery()
    }

    onVisibleChanged: {
        if (visible) { forceActiveFocus(); tookFocus = true }
        else { if (tookFocus && shell) shell.focusContent(); tookFocus = false }
    }
    onActiveFocusChanged: {
        if (visible && !activeFocus)
            Qt.callLater(() => { if (root.visible) root.forceActiveFocus() })
    }
    Keys.onPressed: (event) => {
        if (root.failed && (Buttons.is(event, Buttons.a) || Buttons.is(event, Buttons.b) || event.key === Qt.Key_Return)) {
            root.failed = false
            root.failureText = ""
        }
        event.accepted = true
    }

    Backdrop { anchors.fill: parent }
    MouseArea { anchors.fill: parent }

    Item {
        id: card
        anchors.centerIn: parent
        width: 1100
        height: column.implicitHeight + 120
        Glass { anchors.fill: parent; solid: true }

        Column {
            id: column
            anchors.centerIn: parent
            width: parent.width - 140
            spacing: 26

            Text {
                text: root.scope === "system" ? qsTr("System update") : qsTr("Mudos update")
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                font.weight: Font.DemiBold
                font.capitalization: Font.AllUppercase
                font.letterSpacing: 1.5
            }
            Text {
                width: parent.width
                text: root.failed ? qsTr("The update did not finish")
                    : root.restarting ? qsTr("Restarting…")
                    : root.finishing ? qsTr("Update installed")
                    : root.scope === "system" ? qsTr("Updating system")
                    : qsTr("Updating Mudos")
                color: Theme.text
                font.family: Theme.displayFont
                font.pixelSize: Theme.textHero * 0.7
                font.weight: Font.Bold
                wrapMode: Text.WordWrap
            }
            Text {
                width: parent.width
                text: !Backend.connected ? qsTr("Restarting console services…")
                    : root.restarting ? (restartDelay.restartKind === "session" ? qsTr("Restarting the console's screen…") : qsTr("Restarting the console…"))
                    : root.finishing ? qsTr("Up to date")
                    : root.failed ? (root.failureText || qsTr("The update did not finish. Try again later."))
                    : (root.run.stage || qsTr("Preparing update…"))
                color: root.failed ? Theme.bad : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
                wrapMode: Text.WordWrap
            }
            ProgressStrip {
                visible: !root.failed
                width: parent.width
                height: 14
                value: root.restarting || root.finishing ? 1.0
                     : (root.run.progress !== undefined && root.run.progress >= 0 ? root.run.progress : -1)
            }
            Text {
                width: parent.width
                visible: !root.failed && !root.restarting && !root.finishing && !!root.latestLog
                text: root.latestLog
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                elide: Text.ElideRight
            }
            Text {
                width: parent.width
                text: root.failed
                    ? Theme.panes ? qsTr("Your previous version is unchanged. You can try again from Settings, Updates.") : qsTr("Your previous version is unchanged. You can try again from System › Updates.")
                    : qsTr("Do not turn off the console. It will restart automatically when the update finishes.")
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                wrapMode: Text.WordWrap
            }
            HintBar {
                seated: true
                visible: root.failed
                anchors.right: parent.right
                hints: [{ button: "a", text: qsTr("Continue") }]
            }
        }
    }
}
