import QtQuick
import QtQuick.Controls
import Mudos

// Signs in to a provider without a keyboard or mouse.
//  * webview: the provider's own login page, driven by the d-pad (spatial focus)
//    and the on-screen keyboard; the redirect carrying the authorisation code is
//    captured automatically, so nothing is ever copied by hand.
//  * qr: a code to scan with the provider's phone app.
SubPage {
    id: page
    property var provider: ({})
    property var request: null      // {method, url, capture, message, session}
    property string error: ""
    property bool finishing: false
    title: "Sign in to " + (provider.name || "")
    hints: request && request.method === "form" ? [{ button: "a", text: "Select" }, { button: "b", text: "Cancel" }]
           : !(request && request.method === "webview") ? [{ button: "b", text: "Cancel" }]
           : web.item && web.item.pointer
           ? [{ button: "a", text: "Click" }, { button: "y", text: "Keyboard" }, { button: "x", text: "Hide pointer" }]
           : [{ button: "a", text: "Select" }, { button: "x", text: "Pointer" }, { button: "y", text: "Keyboard" },
              { button: "b", text: "Cancel" }]

    Component.onCompleted: {
        Backend.call("library.signIn", { provider: provider.id }, function (result, err) {
            if (err) page.error = err
            else page.request = result
        })
    }

    function complete(captured) {
        if (finishing) return
        finishing = true
        Backend.call("library.completeSignIn",
                     { provider: provider.id, captured: captured, session: request.session || "" },
                     function (r, err) {
                         if (err) { page.error = err; page.finishing = false; return }
                         page.finished = true
                         page.shell.toast("Signed in to " + page.provider.name, "good")
                         page.shell.pop(page)
                     })
    }

    // Leaving before finishing abandons the attempt (stops a pending QR login).
    property bool finished: false
    StackView.onRemoved: if (!finished) Backend.call("library.cancelSignIn", { provider: provider.id })

    // The provider reports success itself for QR sign-in.
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (!params || params.provider !== page.provider.id) return
            if (method === "signin.update" && page.request)      // QR codes rotate
                page.request = Object.assign({}, page.request, { url: params.url })
            else if (method === "signin.failed")
                page.error = params.message
        }
        function onProvidersChanged() {
            if (page.finished || !page.request || page.request.method !== "qr") return
            const p = Backend.providers.find(x => x.id === page.provider.id)
            if (p && p.account) {
                page.finished = true
                page.shell.toast("Signed in to " + p.name, "good")
                page.shell.pop(page)
            }
        }
    }

    Text {
        visible: !!page.error && !(page.request && page.request.method === "form")
        anchors.centerIn: parent
        width: parent.width * 0.7
        text: page.error
        color: Theme.bad
        font.family: Theme.font
        font.pixelSize: Theme.textBody
        wrapMode: Text.WordWrap
        horizontalAlignment: Text.AlignHCenter
    }
    BusyDots {
        anchors.centerIn: parent
        visible: !page.error && (!page.request || page.finishing)
    }

    // ---- QR --------------------------------------------------------------
    Column {
        visible: !page.error && !!page.request && page.request.method === "qr"
        anchors.centerIn: parent
        spacing: 36
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            width: 440; height: 440
            radius: Theme.radius
            color: "white"
            Image {
                anchors { fill: parent; margins: 24 }
                source: page.request && page.request.method === "qr" ? "image://qr/" + encodeURIComponent(page.request.url) : ""
                smooth: false
                fillMode: Image.PreserveAspectFit
            }
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            width: 900
            text: page.request ? page.request.message : ""
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
        }
    }

    // ---- form (server address, pairing code) ---------------------------------
    FormSignIn {
        anchors.fill: parent
        visible: !page.finishing && !!page.request && page.request.method === "form"
        focus: visible
        fields: page.request && page.request.fields ? page.request.fields : []
        message: page.error ? page.error : page.request ? page.request.message : ""
        error: !!page.error
        onSubmitted: (values) => { page.error = ""; page.complete(JSON.stringify(values)) }
    }

    // ---- web view (only created for web sign-in; Chromium is heavy) ------------
    Loader {
        id: web
        anchors.fill: parent
        readonly property bool wanted: !!page.request && page.request.method === "webview"
        active: wanted
        visible: wanted && !page.error && !page.finishing
        focus: visible
        sourceComponent: WebSignIn {
            active: web.visible
            focus: true
            url: page.request.url
            capture: page.request.capture
            onCaptured: (value) => page.complete(value)
            onCancelRequested: page.shell.pop()
        }
    }
}
