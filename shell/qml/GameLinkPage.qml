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
    title: (gameTitle || "The game") + " opened a page"
    hints: web.pointer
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
        running: page.StackView.status === StackView.Active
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
        active: page.StackView.status === StackView.Active
        focus: true
        url: page.url
        onCancelRequested: page.back()
    }
}
