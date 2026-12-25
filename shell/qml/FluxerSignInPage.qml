import QtQuick
import Mudos

SubPage {
    id: page
    property var network: ({})
    property bool signedIn: !!network.signedIn
    property string account: network.account || ""
    property string code: ""
    property string url: ""
    property string manualUrl: ""
    property bool busy: false
    property string error: ""
    title: qsTr("Fluxer")
    asideMinHeight: 540
    aside: (page.url && !page.signedIn && !page.error) ? {
        title: qsTr("Scan with your phone"),
        about: qsTr("Or open %1 and enter the code.").arg(page.manualUrl.replace(/^https?:\/\//, "")),
        facts: page.code ? [{ label: qsTr("Code"), value: page.code }] : [],
        qr: page.url
    } : null
    hints: (signedIn || error ? [{ button: "a", text: qsTr("Select") }] : [])
           .concat([{ button: "b", text: qsTr("Back") }])

    function start() {
        busy = true
        code = ""
        url = ""
        manualUrl = ""
        error = ""
        Backend.call("social.signIn", { network: "fluxer" }, (r, err) => {
            page.busy = false
            if (err) page.error = err
            else if (r.signedIn) page.signedIn = true
            else {
                page.code = r.code || ""
                page.url = r.url || ""
                page.manualUrl = r.manualUrl || "https://fluxer.com/login?handoff=1"
            }
        })
    }
    Component.onCompleted: if (!signedIn) start()
    Component.onDestruction: if (!signedIn) Backend.call("social.cancelSignIn", { network: "fluxer" })
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "signin.failed" && params.provider === "fluxer") {
                page.code = ""
                page.url = ""
                page.error = params.message || qsTr("Sign-in failed. Try again.")
            } else if (method === "social.changed") {
                const net = (params.networks || []).find(n => n.id === "fluxer")
                if (net) {
                    const justSignedIn = !page.signedIn && net.signedIn
                    page.signedIn = !!net.signedIn
                    page.account = net.account || ""
                    if (justSignedIn) {
                        page.shell.toast(qsTr("Signed in to Fluxer"), "good")
                        page.shell.pop()
                    }
                }
            }
        }
    }

    Backing { target: fluxerBody; padding: 28 }
    Column {
        id: fluxerBody
        readonly property int inset: Theme.bareWallpaper ? 28 : 0   // the panel's edge in line with the title
        x: inset; y: inset
        width: (page.aside ? page.listWidth : Math.min(parent.width, 1050)) - 2 * inset
        spacing: 32
        Text {
            width: parent.width
            wrapMode: Text.WordWrap
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            text: page.signedIn ? (page.account ? qsTr("Signed in as %1").arg(page.account) : qsTr("Signed in to Fluxer"))
                : page.error ? page.error
                : page.code ? qsTr("Allow Mudos in Fluxer on your phone. Your friends and messages then appear in Friends. The code lasts five minutes.")
                : qsTr("Getting a code from Fluxer…")
        }
        BusyDots { visible: page.busy && !page.signedIn }
        MenuList {
            id: menu
            width: parent.width
            backed: false
            focus: visible
            visible: page.signedIn || !!page.error
            items: page.signedIn ? [{ text: qsTr("Sign out"), busy: Busy.text("account:fluxer"), action: () => confirm.ask(qsTr("Sign out of Fluxer?"),
                qsTr("Your other Fluxer devices stay signed in."), qsTr("Sign out"), () => Busy.run("account:fluxer", qsTr("Signing out…"), "social.signOut", { network: "fluxer" }, () => page.shell.pop(page))) }] : [{ text: qsTr("Try again"), action: () => page.start() }]
        }
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
