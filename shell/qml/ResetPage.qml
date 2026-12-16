import QtQuick
import Mudos

// System › Reset (F23): Reset Mudos (settings and preferences, setup again;
// games, saves and sign-ins stay) and Factory restore (everything of the
// player's, as a new console). Each is asked twice; both restart the console.
// The recovery menu has the same two.
SubPage {
    id: page
    title: "Reset"
    property bool working: false
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]
    Component.onCompleted: list.forceActiveFocus()

    function twice(question, body, yes, run) {
        confirm.ask(question, body, "Continue", () => Qt.callLater(() =>
            confirm.ask("Are you sure?", "This cannot be undone. The console restarts as soon as you confirm.", yes, () => {
                page.working = true
                run()
                page.shell.toast("Working… the console restarts by itself.", "info")
            }, true)), true)
    }

    readonly property var items: [
        { text: "Reset Mudos", subtitle: "Settings back to the start, and setup again",
          enabled: !page.working,
          action: () => page.twice("Reset Mudos?",
              "Mudos's settings and preferences go back to how they were at the start: theme, layout, frame generation, "
              + "the overlay, the home screen" + (Ui.hardwareProfile === "bc250" ? ", and the BC-250's tuning (back to stock)" : "")
              + ". Setup runs again. Your games, saves, sign-ins and downloads stay.",
              "Reset and restart", () => Boot.resetMudos()),
          panel: { title: "Reset Mudos",
                   about: "For a fresh start without losing anything you have: games, saves, sign-ins and downloads stay. "
                        + "Everything you chose in Mudos goes back to how it was, and setup runs again.",
                   note: "The recovery menu has this too, for a console that will not reach Home." } },
        { text: "Factory restore", subtitle: Boot.hasInstaller ? "Restart into the installer" : "Erase everything of yours", danger: true,
          enabled: !page.working,
          action: () => Boot.hasInstaller ? confirm.ask("Start the on-disk installer?",
              "The console restarts into the installer. Your data stays until you confirm the reinstall there.",
              "Restart into installer", () => Boot.factoryRestore(), true)
            : page.twice("Factory restore?",
              "Everything of yours is erased from this console: games, saves kept only here, sign-ins, Wi-Fi networks, "
              + "paired controllers and all settings. Saves in a store's cloud or on your home server are not touched. "
              + "The console then starts as new, at setup.",
              "Erase everything and restart", () => Boot.factoryRestore()),
          panel: { title: "Factory restore",
                   about: Boot.hasInstaller ? "Reinstall Mudos from the recovery partition." : "Before giving the console away, or to start again from nothing: the console as it was "
                        + "after it was installed.",
                   note: "Saves in Steam Cloud, Epic, GOG, RomM or on your home server stay there." } },
    ]
    aside: (items[list.currentIndex] || items[0]).panel

    MenuList {
        id: list
        width: page.listWidth
        focus: true
        items: page.items
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: list }
}
