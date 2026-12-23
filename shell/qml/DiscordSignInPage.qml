import QtQuick
import Mudos

// Signing in to Discord: Discord's own device sign-in. A QR code to approve on
// the phone (or the code, at discord.com/activate). The console never sees
// the password; the page closes itself once Discord says yes.
SubPage {
    id: page
    property var network: ({})
    property string url: ""
    property string code: ""
    property string error: ""
    readonly property bool needsSetup: network.state === "setup"
    title: "Discord"
    hints: [{ button: "b", text: "Back" }]

    function start() {
        error = ""
        Backend.call("social.signIn", { network: "discord" }, (r, err) => {
            if (err) { page.error = err; return }
            page.url = r.url || ""
            page.code = r.code || ""
        })
    }
    Component.onCompleted: if (!needsSetup) start()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "signin.update" && params.provider === "discord") page.url = params.url
            else if (method === "signin.failed" && params.provider === "discord") page.error = params.message || "Discord said no."
            else if (method === "social.changed") {
                const d = (params.networks || []).find(n => n.id === "discord")
                if (d && d.state === "ready") { page.shell.toast("Signed in to Discord", "good"); page.shell.pop() }
            }
        }
    }

    aside: page.url ? {
        title: "Scan with your phone",
        about: "Approve the sign-in in Discord on your phone. Or go to discord.com/activate and enter the code.",
        facts: page.code ? [{ label: "Code", value: page.code }] : [],
        qr: page.url,
        qrCaption: "Point your phone's camera here."
    } : null
    asideMinHeight: 640

    Backing { target: discordBody; padding: 28 }
    Column {
        id: discordBody
        width: page.listWidth
        spacing: 28
        Text {
            width: parent.width
            wrapMode: Text.WordWrap
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            lineHeight: 1.2
            text: page.needsSetup
                ? "Discord isn't set up on this console yet.\n\nIt needs a Discord application of your own (free, from Discord's "
                  + "Developer Portal) and Discord's Social SDK installed on the console. Once that's done, come back here to sign in."
                : page.error ? page.error
                : page.url ? "Your Discord friends, what they're playing, and your direct messages will appear in Friends."
                : "Asking Discord for a sign-in code…"
        }
        BusyDots { visible: !page.needsSetup && !page.url && !page.error }
        MenuList {
            visible: !!page.error
            focus: visible
            width: parent.width
            items: [{ text: "Try again", action: () => page.start() }]
        }
    }
}
