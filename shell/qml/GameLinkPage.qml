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
    property bool failed: false
    property string loadError: ""
    readonly property bool battleNetSession: shell.runningId === "system:battlenet-launcher" || shell.runningId.startsWith("battlenet:")
    property string callbackState: ""
    onUrlChanged: callbackState = ""
    readonly property bool linkActive: page.visible && (!!page.onBackOverride || page.StackView.status === StackView.Active)
    title: battleNetSession && callbackState === "pending" ? qsTr("Finishing Battle.net sign-in…")
           : battleNetSession && ["waiting", "failed"].includes(callbackState) ? qsTr("Waiting for Battle.net to confirm sign-in")
           : gameTitle ? qsTr("%1 opened a page").arg(gameTitle) : qsTr("Web page")
    readonly property string backHint: gameTitle ? qsTr("Back to game") : qsTr("Back")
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

    // Battle.net may show completion text before its local callback finishes.
    // Only return once the browser has seen the launcher accept the callback.
    // Other games retain their existing completion-page behaviour.
    Timer {
        interval: 1000
        repeat: true
        running: page.linkActive && !page.failed && !!page.gameTitle
        onTriggered: web.front.runJavaScript("document.body ? document.body.innerText : ''", (text) => {
            if (page.linkActive && /close this (window|tab|page)|return to (the|your) (Battle\.net )?(game|application|app)/i.test(text || "")) {
                if (page.battleNetSession && page.callbackState !== "received") {
                    if (!page.callbackState) page.callbackState = "waiting"
                    return
                }
                running = false
                page.shell.toast(page.battleNetSession ? qsTr("Approval sent to %1").arg(page.gameTitle)
                                     : qsTr("Signed in. Back to %1").arg(page.gameTitle), "good")
                page.back()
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
        url: page.url
        onBattleNetCallback: (state) => {
            if (page.callbackState !== "received" && page.callbackState !== state) {
                page.callbackState = state
                console.info("Battle.net sign-in callback:", state)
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
