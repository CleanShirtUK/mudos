import QtQuick
import Mudos

// What is on the console, ready to play, by source: all, each store, one chip
// per emulated system (local ROMs and ROM libraries such as RomM together),
// then ports by kind (recompilations, PC ports, free games). Only sources
// with something installed get a chip.
GameBrowser {
    id: tab
    settingsKey: "library"
    chips: Sources.library()
}
