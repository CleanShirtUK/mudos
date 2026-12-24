import QtQuick
import Mudos

SubPage {
    id: page
    property var service
    property var approval: ({})
    property bool busy: false
    property string problem: ""
    property string migrationMessage: ""
    property bool pendingConfirm: false
    property bool leaving: false
    readonly property bool server: service.id === "nextcloud" || service.id === "webdav"
    title: service.name
    subtitle: "Home Saves"
    asideMinHeight: 620
    aside: approval.url && !migrationMessage ? {
        title: "Scan with your phone",
        about: "Approve on the service's own sign-in page.",
        qr: approval.url,
        facts: approval.code ? [{ label: "Code", value: approval.code }] : []
    } : null
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "saves.homeMigration") page.migrationMessage = (params && params.message) || ""
        }
    }
    onBack: function() {
        if (switchConfirm.visible) { switchConfirm.close(); return true }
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
    function poll(code, skipPull) {
        if (busy || leaving) return
        busy = true
        Backend.call("saves.homeCloudPoll", {code: code, skipPull: !!skipPull}, (r, err) => {
            if (leaving) return
            busy = false
            migrationMessage = ""
            if (err) { problem = err; return }
            if (r && r.needsConfirm) {
                retry.stop()
                pendingConfirm = true
                switchConfirm.ask(
                    qsTr("Could not reach %1").arg(r.oldName || qsTr("previous destination")),
                    r.message || qsTr("Switch anyway using this console's local backups?"),
                    qsTr("Switch anyway"),
                    () => { pendingConfirm = false; page.poll("", true) },
                    true
                )
                return
            }
            if (!r.ready) { retry.restart(); return }
            if (r.migration && r.migration.migrated) {
                shell.toast(
                    r.migration.source === "local"
                        ? qsTr("Switched to %1 with local backups").arg(service.name)
                        : qsTr("Switched to %1 and copied saves from %2").arg(service.name).arg(r.migration.from),
                    "good"
                )
            } else {
                shell.toast(qsTr("Home Saves connected to %1").arg(service.name), "good")
            }
            shell.pop()
        })
    }
    Timer { id: retry; interval: 2500; onTriggered: page.poll("") }
    FormSignIn {
        id: form
        visible: !page.problem && !page.migrationMessage && (page.approval.enterCode || (page.server && !page.approval.url))
        width: page.aside ? page.listWidth : parent.width
        height: parent.height
        fields: page.approval.enterCode ? [{id: "code", label: "Code from Dropbox", kind: "secret"}]
             : [{id: "address", label: "Server address", value: "https://"}].concat(
                   page.service.id === "webdav" ? [{id: "user", label: "User name"},
                       {id: "password", label: "App password", kind: "secret"}] : [])
        message: page.approval.enterCode ? "Enter the code shown on your phone."
               : page.service.id === "webdav" ? "Use the full HTTPS WebDAV address and a separate app password."
               : "Enter the HTTPS address of your Nextcloud server."
        submitText: "Connect"
        busy: page.busy ? qsTr("Connecting…") : ""
        onSubmitted: values => page.approval.enterCode ? page.poll(values.code) : page.start(values)
    }
    Backing { target: cloudStatus }
    Text {
        id: cloudStatus
        visible: !form.visible
        width: page.listWidth
        text: page.problem ? page.problem + " " + qsTr("Press B to go back.")
              : page.migrationMessage ? page.migrationMessage
              : page.approval.url ? qsTr("Waiting for approval. Press B to cancel.") : qsTr("Connecting…")
        wrapMode: Text.WordWrap
        font.family: Theme.font
        font.pixelSize: Theme.textBody
        color: Theme.text
    }
    ConfirmDialog {
        id: switchConfirm
        parent: page
        anchors.fill: parent
        returnFocus: page
        onVisibleChanged: {
            if (!visible && page.pendingConfirm && !page.leaving) {
                Qt.callLater(() => {
                    if (!switchConfirm.visible && page.pendingConfirm && !page.busy && !page.leaving) {
                        page.pendingConfirm = false
                        page.problem = qsTr("Switch cancelled. Your previous destination is unchanged.")
                        Backend.call("saves.homeCloudCancel", {}, () => {})
                    }
                })
            }
        }
    }
}
