import QtQuick
import Mudos

// What is on the console, ready to play (GameBrowser). Only the kinds, stores
// and systems with something installed are offered.
GameBrowser {
    id: tab
    settingsKey: "library"
    kinds: Sources.kinds(false)
    placeState: (place, count) => count > 0 || tab.narrowed || !tab.shell ? null
        : { text: qsTr("No games installed yet"), detail: tab.shell.firstStepLine,
            action: tab.shell.firstStep, run: () => tab.shell.takeFirstStep() }
}
