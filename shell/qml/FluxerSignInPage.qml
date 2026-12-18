import QtQuick
import Mudos

SubPage {
    id: page
    property var network: ({})
    property bool signedIn: !!network.signedIn
    property string account: network.account || ""
    property string code: ""
    property bool busy: false
    property string error: ""
    title: qsTr("Fluxer")
    hints: (signedIn || error ? [{ button: "a", text: qsTr("Select") }] : [])
           .concat([{ button: "b", text: qsTr("Back") }])

    function start() {
        busy = true
        code = ""
        error = ""
        Backend.call("social.signIn", { network: "fluxer" }, (r, err) => {
            page.busy = false
            if (err) page.error = err
            else if (r.signedIn) page.signedIn = true
            else page.code = r.code || ""
        })
    }
    Component.onCompleted: if (!signedIn) start()
    Component.onDestruction: if (!signedIn) Backend.call("social.cancelSignIn", { network: "fluxer" })
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "signin.failed" && params.provider === "fluxer") {
                page.code = ""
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

    Column {
        width: Math.min(parent.width, 1050)
        spacing: 32
        Text {
            width: parent.width
            wrapMode: Text.WordWrap
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            text: page.signedIn ? (page.account ? qsTr("Signed in as %1").arg(page.account) : qsTr("Signed in to Fluxer"))
                : page.error ? page.error
                : page.code ? qsTr("On another device, open fluxer.com in your browser. Choose ‘Signing in on another device?’, sign in, and enter this code to approve the console.")
                : qsTr("Requesting a sign-in code from Fluxer…")
        }
        Rectangle {
            visible: !!page.code && !page.signedIn
            width: parent.width
            height: 150
            radius: Theme.radius
            color: Theme.surfaceHigh
            Text {
                anchors.centerIn: parent
                text: page.code
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textHero
                font.weight: Font.DemiBold
            }
        }
        Text {
            visible: !!page.code && !page.signedIn
            width: parent.width
            wrapMode: Text.WordWrap
            text: qsTr("The approval code expires after five minutes.")
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
        BusyDots { visible: page.busy && !page.signedIn }
        MenuList {
            width: parent.width
            focus: visible
            visible: page.signedIn || !!page.error
            items: page.signedIn ? [{ text: qsTr("Sign out"), action: () => confirm.ask(qsTr("Sign out of Fluxer?"),
                qsTr("Your other Fluxer devices stay signed in."), qsTr("Sign out"), () => Backend.call("social.signOut", { network: "fluxer" }, (r, err) => {
                    if (err) page.shell.toast(err, "bad")
                    else page.shell.pop()
                })) }] : [{ text: qsTr("Try again"), action: () => page.start() }]
        }
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent }
}
