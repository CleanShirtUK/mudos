import QtQuick
import Mudos

SubPage {
    id: page
    property var service
    property var approval: ({})
    property bool busy: false
    property string problem: ""
    property bool leaving: false
    readonly property bool server: service.id === "nextcloud" || service.id === "webdav"
    title: service.name
    subtitle: "Home Saves"
    asideMinHeight: 620
    aside: approval.url ? {
        title: "Scan with your phone",
        about: "Approve on the service's own sign-in page.",
        qr: approval.url,
        facts: approval.code ? [{ label: "Code", value: approval.code }] : []
    } : null
    onBack: function() {
        leaving = true
        retry.stop()
        Backend.call("saves.homeCloudCancel", {}, () => {})
        return false
    }
    Component.onCompleted: {
        if (server) form.forceActiveFocus()
        else { forceActiveFocus(); start({}) }
    }
    function start(values) {
        if (busy) return
        busy = true
        Backend.call("saves.homeCloudStart", Object.assign({kind: service.id}, values), (r, err) => {
            if (leaving) return
            busy = false
            if (err) { problem = err; return }
            approval = r
            if (r.enterCode) Qt.callLater(() => form.forceActiveFocus())
            else retry.restart()
        })
    }
    function poll(code) {
        if (busy || leaving) return
        busy = true
        Backend.call("saves.homeCloudPoll", {code: code}, (r, err) => {
            if (leaving) return
            busy = false
            if (err) { problem = err; return }
            if (!r.ready) { retry.restart(); return }
            shell.toast("Home Saves connected to " + service.name, "good")
            shell.pop()
        })
    }
    Timer { id: retry; interval: 2500; onTriggered: page.poll("") }
    FormSignIn {
        id: form
        visible: !page.problem && (page.approval.enterCode || (page.server && !page.approval.url))
        width: page.aside ? page.listWidth : parent.width
        height: parent.height
        fields: page.approval.enterCode ? [{id: "code", label: "Code from Dropbox", kind: "secret"}]
             : [{id: "address", label: "Server address", value: "https://"}].concat(
                   page.service.id === "webdav" ? [{id: "user", label: "User name"},
                       {id: "password", label: "App password", kind: "secret"}] : [])
        message: page.approval.enterCode ? "Enter the code shown on your phone."
               : page.service.id === "webdav" ? "Use the full HTTPS WebDAV address and a separate app password."
               : "Enter the HTTPS address of your Nextcloud server."
        submitText: page.busy ? "Connecting…" : "Connect"
        onSubmitted: values => page.approval.enterCode ? page.poll(values.code) : page.start(values)
    }
    Text {
        visible: !form.visible
        width: page.listWidth
        text: page.problem ? page.problem + " Press B to go back."
              : page.approval.url ? "Waiting for approval. Press B to cancel." : "Connecting…"
        wrapMode: Text.WordWrap
        font.family: Theme.font
        font.pixelSize: Theme.textBody
        color: Theme.text
    }
}
