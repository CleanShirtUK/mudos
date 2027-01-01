import QtQuick
import Mudos

// Signing in to Discord: Discord's own device sign-in. A QR code to approve on
// the phone (or the code, at discord.com/activate). The console never sees
// the password; the page closes itself once Discord says yes.
SubPage {
    id: page
    category: "accounts"
    property var network: ({})
    property string url: ""
    property string code: ""
    property string error: ""
    readonly property bool needsSetup: network.state === "setup"
    title: "Discord"
    hints: [{ button: "b", text: qsTr("Back") }]

    property int attempt: 0
    function fail(why) { url = ""; code = ""; error = why }   // a dead code is not shown
    function start() {
        const mine = ++attempt
        error = ""
        url = ""
        code = ""
        Backend.call("social.signIn", { network: "discord" }, (r, err) => {
            if (mine !== page.attempt) return
            if (err) { page.error = err; return }
            page.error = ""
            page.url = r.url || ""
            page.code = r.code || ""
        })
    }
    Component.onCompleted: if (!needsSetup) start()
    Connections {
        target: Backend
        function onNotification(method, params) {
            // (With no code up yet, a failure is an earlier attempt's.)
            if (method === "signin.update" && params.provider === "discord") page.url = params.url
            else if (method === "signin.failed" && params.provider === "discord" && page.url) page.fail(params.message || qsTr("Discord refused the sign-in."))
            else if (method === "social.changed") {
                const d = (params.networks || []).find(n => n.id === "discord")
                if (d && d.state === "ready") { page.shell.toast(qsTr("Signed in to Discord"), "good"); page.shell.pop() }
            }
        }
    }

    CodeCard {
        visible: !!page.url
        title: qsTr("Scan with your phone")
        about: qsTr("Allow Mudos in Discord, and your friends and messages appear in Friends.")
        url: page.url
        message: page.code ? qsTr("Or open %1 and enter %2").arg("discord.com/activate").arg(page.code) : ""
    }

    Backing { quiet: true; target: discordBody; padding: Theme.inset }
    Column {
        id: discordBody
        visible: !page.url
        readonly property int inset: Theme.panes ? 24 : Theme.boxed ? Theme.inset : 0   // in line with the title
        x: inset; y: Theme.panes ? 0 : inset
        width: page.listWidth - 2 * inset
        spacing: 28
        Text {
            width: parent.width
            wrapMode: Text.WordWrap
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            lineHeight: 1.2
            text: page.needsSetup
                ? qsTr("Discord is not set up on this console yet. It needs Discord's own software, which Mudos cannot include. The Mudos guide explains how to add it.")
                : page.error ? page.error
                : qsTr("Getting a code from Discord…")
        }
        BusyDots { visible: !page.needsSetup && !page.url && !page.error }
        MenuList {
            visible: !!page.error
            focus: visible
            backed: false
            width: parent.width
            items: [{ text: qsTr("Try again"), action: () => page.start() }]
        }
    }
}
