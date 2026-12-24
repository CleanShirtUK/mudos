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
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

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
        title: "Achievements for emulated games",
        about: "With your RetroAchievements account, games played in the console's emulators earn achievements, "
             + "and each game's page shows how far along you are. Your password is only used once, to sign "
             + "the emulators in; it is not kept. Your web API key is under Settings › Authentication on "
             + "retroachievements.org.",
        facts: [
            { label: "Account", value: page.status.username || "Not signed in", tone: page.status.username ? "" : "warn" },
            { label: "Emulators", value: page.status.emulators ? "Signed in" : "Not signed in",
              tone: page.status.emulators ? "good" : "warn" },
            { label: "Progress on game pages", value: page.status.apiKey ? "On" : "Needs the web API key",
              tone: page.status.apiKey ? "good" : "warn" },
        ],
        note: "Typing the key is easiest from your phone. Save states still work: achievements are earned in softcore." }
    asideMinHeight: 520

    MenuList {
        id: menu
        visible: !page.editing
        width: page.listWidth
        rowHeight: 96
        focus: !page.editing
        items: [{ text: page.status.username ? "Change sign-in" : "Sign in", action: () => page.editing = true },
                { text: qsTr("Sign in from phone or computer"), action: () => page.shell.push(Qt.resolvedUrl("CompanionPage.qml"), { shell: page.shell }) }]
               .concat(page.status.username ? [{ text: "Sign out", danger: true, busy: Busy.text("retro-out"),
                   action: () => Busy.run("retro-out", qsTr("Signing out…"), "achievements.retroSignOut", {}, r => {
                       page.status = r; page.shell.toast("Signed out of RetroAchievements", "good")
                   }) }] : [])
    }

    FormSignIn {
        id: form
        visible: page.editing
        focus: page.editing
        anchors.fill: parent
        submitText: "Sign in"
        busy: Busy.text("retro-in")
        requireAll: false
        message: page.error || "Your user name, then your password, your web API key, or both. A field left empty keeps what is saved."
        error: !!page.error
        fields: [{ id: "username", label: "User name", value: page.status.username || "" },
                 { id: "password", label: "Password", kind: "secret", saved: !!page.status.emulators, savedText: "Signed in" },
                 { id: "apiKey", label: "Web API key", kind: "secret", saved: !!page.status.apiKey }]
        onSubmitted: (values) => {
            page.error = ""
            Busy.run("retro-in", qsTr("Signing in…"), "achievements.retroSignIn", { username: (values.username || "").trim(), password: values.password || "",
                                                         apiKey: (values.apiKey || "").trim() }, r => {
                page.status = r
                page.editing = false
                menu.forceActiveFocus()
                page.shell.toast("Signed in to RetroAchievements as " + r.username, "good")
            }, { limit: 60000, failed: err => page.error = err })
        }
    }
}
