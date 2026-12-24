import QtQuick
import Mudos

// What is on the console, ready to play, by source: all, each PC store, then
// one chip per emulated system, newest system first (local ROMs and ROM
// libraries such as RomM together). Only sources with something installed
// get a chip.
GameBrowser {
    id: tab
    settingsKey: "library"
    chips: Sources.library()
    chipState: (chip, count) => count > 0 || tab.narrowed || !tab.shell ? null
        : { text: qsTr("No games installed yet"), detail: tab.shell.firstStepLine,
            action: tab.shell.firstStep, run: () => tab.shell.takeFirstStep() }
}
