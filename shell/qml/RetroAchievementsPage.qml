import QtQuick
import Mudos

// The player's RetroAchievements account: emulated games earn achievements
// (the password is swapped for the emulators' token, never kept) and game
// pages show progress (the web API key). Typed here or from a phone.
SubPage {
    id: page
    title: "RetroAchievements"
    property var status: ({})
    property bool editing: false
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
        if (page.editing) { page.editing = false; return true }
        return false
    }

    aside: page.editing ? null : {
        title: qsTr("Achievements for older games"),
        about: qsTr("With a free account from retroachievements.org, games from older consoles earn achievements here. Your password is used once and not kept."),
        facts: !page.status.username ? [] : [
            { label: qsTr("Account"), value: page.status.username },
            { label: qsTr("Earning achievements"), value: page.status.emulators ? qsTr("On") : qsTr("Needs your password") },
            { label: qsTr("Progress on game pages"), value: page.status.apiKey ? qsTr("On") : qsTr("Needs your web API key") },
        ],
        note: page.status.apiKey ? "" : qsTr("To see your progress on game pages, also copy the web API key from Settings, Authentication on that website.") }

    MenuList {
        id: menu
        visible: !page.editing
        width: page.listWidth
        rowHeight: 96
        focus: !page.editing
        items: [{ text: page.status.username ? qsTr("Change the sign-in") : qsTr("Sign in here"), action: () => page.editing = true },
                { text: qsTr("Sign in from phone or computer"), action: () => page.shell.push(Qt.resolvedUrl("CompanionPage.qml"), { shell: page.shell }) }]
               .concat(page.status.username ? [{ text: qsTr("Sign out"), busy: Busy.text("retro-out"),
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
                page.editing = false
                menu.forceActiveFocus()
                page.shell.toast(qsTr("Signed in as %1").arg(r.username), "good")
            }, { limit: 60000, failed: err => page.error = err })
        }
    }
}
