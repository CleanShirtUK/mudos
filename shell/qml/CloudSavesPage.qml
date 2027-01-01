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
    category: "saves"
    title: Theme.panes ? qsTr("Sign in to %1").arg(service.name) : service.name
    subtitle: qsTr("Saves")
    CodeCard {
        id: codeCard
        visible: !!page.approval.url && !page.migrationMessage && !page.problem
        title: qsTr("Scan with your phone")
        about: qsTr("Then allow Mudos on the page that opens.")
        url: page.approval.url || ""
        message: page.approval.code ? qsTr("Code: %1").arg(page.approval.code) : ""
    }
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
                    qsTr("Could not reach %1").arg(r.oldName || qsTr("the place used before")),
                    r.message || qsTr("Switch anyway, with the copies on this console?"),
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
                        ? qsTr("Saves are now copied to %1").arg(service.name)
                        : qsTr("Saves are now copied to %1, with those from %2").arg(service.name).arg(r.migration.from),
                    "good"
                )
            } else {
                shell.toast(qsTr("Saves are now copied to %1").arg(service.name), "good")
            }
            shell.pop()
        })
    }
    Timer { id: retry; interval: 2500; onTriggered: page.poll("") }
    FormSignIn {
        id: form
        visible: !page.problem && !page.migrationMessage && (page.approval.enterCode || (page.server && !page.approval.url))
        width: parent.width
        height: parent.height
        fields: page.approval.enterCode ? [{id: "code", label: qsTr("Code from %1").arg(page.service.name), kind: "secret"}]
             : [{id: "address", label: qsTr("Server address"), value: "https://"}].concat(
                   page.service.id === "webdav" ? [{id: "user", label: qsTr("User name")},
                       {id: "password", label: qsTr("App password"), kind: "secret"}] : [])
        message: page.approval.enterCode ? qsTr("Enter the code shown on your phone.")
               : page.service.id === "webdav" ? qsTr("The full address starts with https. Make a separate password for Mudos in your server's settings.")
               : qsTr("The address you open Nextcloud with. It starts with https.")
        submitText: qsTr("Connect")
        busy: page.busy ? qsTr("Connecting…") : ""
        onSubmitted: values => page.approval.enterCode ? page.poll(values.code) : page.start(values)
    }
    Backing { quiet: true; target: cloudStatus; padding: Theme.inset }
    Text {
        id: cloudStatus
        readonly property int inset: Theme.boxed ? Theme.inset : 0   // the panel's edge in line with the title
        x: inset; y: inset
        visible: !form.visible && !codeCard.visible
        width: page.listWidth - 2 * inset
        text: page.problem ? page.problem
              : page.migrationMessage ? page.migrationMessage
              : page.approval.url ? qsTr("Waiting for you to allow it on your phone…") : qsTr("Connecting…")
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
                        page.problem = qsTr("Nothing was changed.")
                        Backend.call("saves.homeCloudCancel", {}, () => {})
                    }
                })
            }
        }
    }
}
