import QtQuick
import Mudos

// System › Reset (F23): Reset Mudos (settings and preferences, setup again;
// games, saves and sign-ins stay) and Factory restore (everything of the
// player's, as a new console). Each is asked twice; both restart the console.
// The recovery menu has the same two.
SubPage {
    id: page
    title: qsTr("Reset")
    property bool working: false
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    Component.onCompleted: list.forceActiveFocus()

    function twice(question, body, yes, run) {
        confirm.ask(question, body, qsTr("Continue"), () => Qt.callLater(() =>
            confirm.ask(qsTr("Are you sure?"), qsTr("This cannot be undone. The console restarts as soon as you confirm."), yes, () => {
                page.working = true
                run()
                page.shell.toast(qsTr("Working. The console restarts by itself."), "info")
            }, true)), true)
    }

    readonly property var items: [
        { text: qsTr("Restart to recovery"), subtitle: qsTr("Opens the repair menu. Nothing is erased"),
          enabled: !page.working,
          action: () => confirm.ask(qsTr("Restart to the repair menu?"),
              qsTr("The console restarts. From there you can start it as usual, or go back to how it was before an update."),
              qsTr("Restart"), () => { page.working = true; Sounds.play("power-off"); Boot.restartToRecovery() }, false),
          panel: { title: qsTr("Restart to recovery"),
                   about: qsTr("For when something is wrong: go back to how the console was before an update, or use the standard theme."),
                   note: qsTr("If the console does not reach Home, hold View and Menu while it starts to get there.") } },
        { text: qsTr("Reset settings"), subtitle: qsTr("Keeps your games, saves and sign-ins"),
          enabled: !page.working,
          action: () => page.twice(qsTr("Reset settings?"),
              Ui.hardwareProfile === "bc250"
              ? qsTr("Everything you chose in Mudos goes back to how it was, with the BC-250's cores, speeds and fan, and setup runs again. Your games, saves, sign-ins and downloads stay.")
              : qsTr("Everything you chose in Mudos goes back to how it was, and setup runs again. Your games, saves, sign-ins and downloads stay."),
              qsTr("Reset and restart"), () => Boot.resetMudos()),
          panel: { title: qsTr("Reset settings"),
                   about: qsTr("The theme, the home screen and everything else you chose go back to how they were, and setup runs again. Your games, saves, sign-ins and downloads stay.") } },
        { text: Boot.hasInstaller ? qsTr("Reinstall Mudos") : qsTr("Erase everything"),
          subtitle: Boot.hasInstaller ? qsTr("Restarts into the installer") : qsTr("Makes the console like new"), danger: true,
          enabled: !page.working,
          action: () => Boot.hasInstaller ? confirm.ask(qsTr("Restart into the installer?"),
              qsTr("Nothing is erased until you confirm the reinstall there."),
              qsTr("Restart"), () => { page.working = true; Boot.reinstall() }, true)
            : page.twice(qsTr("Erase everything?"),
              qsTr("Your games, sign-ins, Wi-Fi networks, paired controllers, settings, the earlier versions of the system, and the saves kept only on this console are erased. Saves kept online by a store or on a computer at home are not touched."),
              qsTr("Erase everything and restart"), () => Boot.factoryRestore()),
          panel: { title: Boot.hasInstaller ? qsTr("Reinstall Mudos") : qsTr("Erase everything"),
                   about: Boot.hasInstaller ? qsTr("Installs Mudos again from the copy kept on this console.")
                                            : qsTr("For giving the console away, or starting from nothing. Your games, sign-ins and settings are erased, and so are saves kept only on this console."),
                   note: qsTr("Saves kept online by a store, or on a computer at home, stay there.") } },
    ]
    aside: (items[list.currentIndex] || items[0]).panel

    MenuList {
        id: list
        width: page.listWidth
        focus: true
        items: page.items
    }
    ResetFailure { onHappened: (title, text) => { page.working = false; page.shell.notice(title, text) } }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: list }
}
