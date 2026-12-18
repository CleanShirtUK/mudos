import QtQuick
import QtQuick.Controls
import Mudos

// A page the running game opened (a sign-in to approve, a store page). The
// game keeps running behind it; B goes back to it. Pages of a store the
// console is signed in to arrive already signed in.
SubPage {
    id: page
    property string url: ""
    property string gameTitle: ""
    property bool failed: false
    property string loadError: ""
    readonly property bool linkActive: page.visible && (!!page.onBackOverride || page.StackView.status === StackView.Active)
    title: qsTr("%1 opened a page").arg(gameTitle || qsTr("The game"))
    hints: failed ? [{ button: "a", text: qsTr("Retry") }, { button: "b", text: qsTr("Back to game") }] : web.pointer
        ? [{ button: "a", text: "Click" }, { button: "y", text: "Keyboard" }, { button: "x", text: "Hide pointer" }]
        : [{ button: "a", text: "Select" }, { button: "x", text: "Pointer" }, { button: "y", text: "Keyboard" },
           { button: "b", text: "Back to game" }]

    function back() {
        if (page.onBackOverride) { page.onBackOverride(); return }
        shell.pop()
        shell.resumeGame()
    }
    property var onBackOverride: null
    onBack: function() { back(); return true }

    // Sign-in pages end with "close this window and return to the game":
    // do that for the player.
    Timer {
        interval: 1000
        repeat: true
        running: page.linkActive && !page.failed
        onTriggered: web.front.runJavaScript("document.body ? document.body.innerText : ''", (text) => {
            if (/close this (window|tab|page)|return to the (game|application|app)/i.test(text || "")) {
                running = false
                page.shell.toast("Signed in. Back to " + (page.gameTitle || "the game"), "good")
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
        url: page.url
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
