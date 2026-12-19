import QtQuick
import QtQuick.Controls
import Mudos

// A page an application opened (a sign-in to approve, a store page). A
// running game keeps running behind it; B returns to it. Pages of a store the
// console is signed in to arrive already signed in.
SubPage {
    id: page
    objectName: "consoleWebPage"
    property string url: ""
    property string gameTitle: ""
    property string pageTitle: ""
    property string customBackHint: ""
    property bool failed: false
    property string loadError: ""
    readonly property bool battleNetSession: shell.runningId === "system:battlenet-launcher" || shell.runningId.startsWith("battlenet:")
    property string callbackState: ""
    property bool completionSeen: false
    property bool launcherConfirmed: false
    property bool _dismissed: false
    onUrlChanged: {
        callbackState = ""
        completionSeen = false
        launcherConfirmed = false
        _dismissed = false
    }
    readonly property bool linkActive: page.visible && (!!page.onBackOverride || page.StackView.status === StackView.Active)
    title: page.pageTitle ? page.pageTitle
           : battleNetSession && callbackState === "pending" ? qsTr("Finishing Battle.net sign-in…")
           : battleNetSession && ["waiting", "failed"].includes(callbackState) ? qsTr("Waiting for Battle.net to confirm sign-in")
           : gameTitle ? qsTr("%1 opened a page").arg(gameTitle) : qsTr("Web page")
    readonly property string backHint: page.customBackHint ? page.customBackHint
                                       : gameTitle ? qsTr("Back to game") : qsTr("Back")
    hints: failed ? [{ button: "a", text: qsTr("Retry") }, { button: "b", text: page.backHint }] : web.pointer
        ? [{ button: "a", text: "Click" }, { button: "y", text: "Keyboard" }, { button: "x", text: "Hide pointer" }]
        : [{ button: "a", text: "Select" }, { button: "x", text: "Pointer" }, { button: "y", text: "Keyboard" },
           { button: "b", text: page.backHint }]

    function back() {
        if (page.onBackOverride) { page.onBackOverride(); return }
        shell.pop(page)
        shell.resumeGame()
    }
    property var onBackOverride: null
    onBack: function() { back(); return true }

    function completeDismiss(message) {
        if (page._dismissed || !page.linkActive) return
        page._dismissed = true
        completionTimer.running = false
        confirmDismissTimer.stop()
        page.shell.toast(message, "good")
        page.back()
    }

    // Ground-truth confirmation from the daemon watching Battle.net's own
    // UAuth log inside the Wine prefix: dismiss cleanly even if Blizzard
    // changes how the web page delivers the token.
    Timer {
        id: confirmDismissTimer
        interval: 400
        repeat: false
        onTriggered: page.completeDismiss(qsTr("Signed in to %1").arg(page.gameTitle || qsTr("Battle.net")))
    }

    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method !== "game.authConfirmed" || !params || !page.linkActive) return
            if (params.gameId && params.gameId !== page.shell.runningId) return
            page.launcherConfirmed = true
            page.callbackState = "received"
            console.info("Launcher confirmed sign-in:", params.provider || params.gameId)
            confirmDismissTimer.restart()
        }
    }

    // Battle.net may show completion text before its local callback finishes.
    // Only return once the browser has seen the launcher accept the callback
    // or the launcher log itself has confirmed ReceivedToken.
    // Other games retain their existing completion-page behaviour.
    Timer {
        id: completionTimer
        interval: 1000
        repeat: true
        running: page.linkActive && !page.failed && !!page.gameTitle && !page._dismissed
        onTriggered: web.front.runJavaScript("document.body ? document.body.innerText : ''", (text) => {
            if (page.linkActive && !page._dismissed
                && /close this (window|tab|page)|return to (the|your) (Battle\.net |EA |Ubisoft )?(game|application|app|launcher|client)/i.test(text || "")) {
                page.completionSeen = true
                if (page.battleNetSession && page.callbackState !== "received" && !page.launcherConfirmed) {
                    if (!page.callbackState) page.callbackState = "waiting"
                    return
                }
                page.completeDismiss(page.battleNetSession ? qsTr("Approval sent to %1").arg(page.gameTitle)
                                     : qsTr("Signed in. Back to %1").arg(page.gameTitle))
            }
        })
    }

    WebSignIn {
        id: web
        anchors.fill: parent
        active: page.linkActive && !page.failed
        visible: !page.failed
        focus: !page.failed
        observeBattleNetCallback: page.battleNetSession
        persistSso: true
        url: page.url
        onBattleNetCallback: (state) => {
            if (page.callbackState !== "received" && page.callbackState !== state) {
                page.callbackState = state
                console.info("Battle.net sign-in callback:", state)
                if (state === "received" && page.completionSeen && page.linkActive)
                    page.completeDismiss(qsTr("Approval sent to %1").arg(page.gameTitle || qsTr("Battle.net")))
            }
        }
        onCancelRequested: page.back()
        onPageLoadStarted: page.failed = false
        onPageLoadFailed: (reason) => {
            page.loadError = reason
            page.failed = true
            web.pointer = false
            errorPanel.forceActiveFocus()
        }
    }
    FocusScope {
        id: errorPanel
        anchors.fill: parent
        visible: page.failed
        focus: page.failed
        Column {
            anchors.centerIn: parent
            width: Math.min(parent.width, 900)
            spacing: 20
            Text {
                width: parent.width
                text: qsTr("Could not open this page")
                horizontalAlignment: Text.AlignHCenter
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
            }
            Text {
                width: parent.width
                text: page.loadError || qsTr("Check your network connection and try again.")
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
            }
        }
        Keys.onPressed: (event) => {
            if (Buttons.is(event, Buttons.a)) {
                page.failed = false
                web.front.reload()
                web.forceActiveFocus()
                event.accepted = true
            }
        }
    }
}
