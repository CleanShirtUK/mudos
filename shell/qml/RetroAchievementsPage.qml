import QtQuick
import Mudos

// The player's RetroAchievements account: emulated games earn achievements
// (the password is swapped for the emulators' token, never kept) and game
// pages show progress (the web API key). Typed here or from a phone.
SubPage {
    id: page
    title: page.formOnly ? qsTr("Sign in to %1").arg("RetroAchievements") : "RetroAchievements"
    property var status: ({})
    property bool editing: false
    property bool formOnly: false     // hard-edged: the rest of this page is under its row in Accounts
    category: "accounts"
    property string error: ""
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => refresh()
    function refresh() { Backend.call("achievements.retroStatus", {}, (r, err) => { if (page.answered(err)) page.status = r }) }
    Component.onCompleted: refresh()
    Connections {
        target: Backend
        function onNotification(method, params) { if (method === "achievements.retroChanged") page.status = params }
    }
    onEditingChanged: Qt.callLater(() => { if (page.editing) form.forceActiveFocus(); else menu.forceActiveFocus() })
    onBack: function() {
        if (page.editing && !page.formOnly) { page.editing = false; return true }
        return false
    }

    aside: page.editing ? null : menu.selected && menu.selected.panel || ({})

    MenuList {
        id: menu
        visible: !page.editing
        width: page.listWidth
        focus: !page.editing
        readonly property string free: qsTr("Games from older consoles earn achievements with a free retroachievements.org account.")
        readonly property var account: page.status.username ? [{ label: qsTr("Account"), value: page.status.username }] : []
        items: [{ text: page.status.username ? qsTr("Change the sign-in") : qsTr("Sign in here"), action: () => page.editing = true,
                  panel: { title: page.status.username ? qsTr("Change the sign-in") : qsTr("Sign in here"), about: free, facts: account } },
                { text: qsTr("Sign in from phone or computer"), action: () => page.shell.push(Qt.resolvedUrl("CompanionPage.qml"), { shell: page.shell }),
                  panel: { title: qsTr("Sign in from phone or computer"), about: free, facts: account } },
                { text: qsTr("Earning achievements"),
                  panel: { title: qsTr("Earning achievements"), about: qsTr("Shows whether your account can earn achievements. Hardcore mode is not supported."),
                           facts: [{ label: qsTr("Status"), value: page.status.emulators ? qsTr("On") : qsTr("Needs your password") }] } },
                { text: qsTr("Progress on game pages"),
                  panel: { title: qsTr("Progress on game pages"), about: qsTr("Shows whether game pages can show your progress."),
                           facts: [{ label: qsTr("Status"), value: page.status.apiKey ? qsTr("On") : qsTr("Needs your web API key") }] } }]
               .concat(page.status.username ? [{ text: qsTr("Sign out"), busy: Busy.text("retro-out"),
                   panel: { title: qsTr("Sign out"), facts: account },
                   action: () => confirm.ask(qsTr("Sign out of %1?").arg("RetroAchievements"),
                       qsTr("Games stop earning achievements until you sign in again. The ones you have stay."), qsTr("Sign out"),
                       () => Busy.run("retro-out", qsTr("Signing out…"), "achievements.retroSignOut", {}, r => {
                           page.status = r; page.shell.toast(qsTr("Signed out of %1").arg("RetroAchievements"), "good")
                       })) }] : [])
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }

    FormSignIn {
        id: form
        visible: page.editing
        focus: page.editing
        anchors.fill: parent
        submitText: qsTr("Sign in")
        busy: Busy.text("retro-in")
        requireAll: false
        message: page.error || qsTr("The password turns on achievements. The web API key shows your progress on game pages. An empty field keeps what is saved.")
        error: !!page.error
        fields: [{ id: "username", label: qsTr("User name"), value: page.status.username || "" },
                 { id: "password", label: qsTr("Password"), kind: "secret", saved: !!page.status.emulators, savedText: qsTr("Signed in") },
                 { id: "apiKey", label: qsTr("Web API key"), kind: "secret", saved: !!page.status.apiKey }]
        onSubmitted: (values) => {
            page.error = ""
            Busy.run("retro-in", qsTr("Signing in…"), "achievements.retroSignIn", { username: (values.username || "").trim(), password: values.password || "",
                                                         apiKey: (values.apiKey || "").trim() }, r => {
                page.status = r
                if (page.formOnly) page.shell.pop(page)
                else { page.editing = false; menu.forceActiveFocus() }
                page.shell.toast(qsTr("Signed in as %1").arg(r.username), "good")
            }, { limit: 60000, failed: err => page.error = err })
        }
    }
}
