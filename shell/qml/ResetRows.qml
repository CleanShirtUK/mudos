import QtQuick
import Mudos

// Restart to recovery, Reset settings (settings and preferences, setup again;
// games, saves and sign-ins stay) and Erase everything (all that is the
// player's, as a new console): the rows, and what each asks first. Both erase
// twice asked, both restart the console. The recovery menu has the same.
Item {
    id: resets
    property var shell
    property Item host: parent          // the page the questions cover
    property Item returnFocus: null
    property bool working: false
    visible: false

    function twice(question, body, yes, run) {
        confirm.ask(question, body, qsTr("Continue"), () => Qt.callLater(() =>
            confirm.ask(qsTr("Are you sure?"), qsTr("This cannot be undone. The console restarts as soon as you confirm."), yes, () => {
                resets.working = true
                run()
                resets.shell.toast(qsTr("Working. The console restarts by itself."), "info")
            }, true)), true)
    }
    readonly property var items: [
        { text: qsTr("Restart to recovery"),
          enabled: !resets.working,
          action: () => confirm.ask(qsTr("Restart to the repair menu?"),
              qsTr("The console restarts. From there you can start it as usual, or go back to how it was before an update."),
              qsTr("Restart"), () => { resets.working = true; Sounds.play("power-off"); Boot.restartToRecovery() }, false),
          panel: { title: qsTr("Restart to recovery"),
                   about: qsTr("Opens the repair menu, where you can undo an update. Nothing is erased.") } },
        { text: qsTr("Reset settings"),
          enabled: !resets.working,
          action: () => resets.twice(qsTr("Reset settings?"),
              Ui.hardwareProfile === "bc250"
              ? qsTr("Everything you chose in Mudos goes back to how it was, with the BC-250's cores, speeds and fan, and setup runs again. Your games, saves, sign-ins and downloads stay.")
              : qsTr("Everything you chose in Mudos goes back to how it was, and setup runs again. Your games, saves, sign-ins and downloads stay."),
              qsTr("Reset and restart"), () => Boot.resetMudos()),
          panel: { title: qsTr("Reset settings"),
                   about: qsTr("Clears every setting, including each game's options and controls. Keeps games, saves and sign-ins.") } },
        { text: Boot.hasInstaller ? qsTr("Reinstall Mudos") : qsTr("Erase everything"),
          danger: true,
          enabled: !resets.working,
          action: () => Boot.hasInstaller ? confirm.ask(qsTr("Restart into the installer?"),
              qsTr("Nothing is erased until you confirm the reinstall there."),
              qsTr("Restart"), () => { resets.working = true; Boot.reinstall() }, true)
            : resets.twice(qsTr("Erase everything?"),
              qsTr("Your games, sign-ins, Wi-Fi networks, paired controllers, settings, the earlier versions of the system, and the saves kept only on this console are erased. Saves kept online by a store or on a computer at home are not touched."),
              qsTr("Erase everything and restart"), () => Boot.factoryRestore()),
          panel: { title: Boot.hasInstaller ? qsTr("Reinstall Mudos") : qsTr("Erase everything"),
                   about: Boot.hasInstaller ? qsTr("Installs Mudos again from the copy kept on this console.")
                                            : qsTr("Clears the built-in drive, sign-ins and Wi-Fi. Keeps games on other drives and saves stored elsewhere.") } },
    ]
    ResetFailure { onHappened: (title, text) => { resets.working = false; resets.shell.notice(title, text) } }
    ConfirmDialog { id: confirm; parent: resets.host; anchors.fill: parent; returnFocus: resets.returnFocus }
}
