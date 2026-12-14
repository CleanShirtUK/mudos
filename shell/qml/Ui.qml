pragma Singleton
import QtQuick

// Shell-wide state no single page owns.
QtObject {
    // Side sheets open now (OptionsSheet): the top bar steps back under them.
    property int sheetsOpen: 0
    // Ambient motion (focus glow, animated backdrops) runs while someone is
    // using the console; after a minute without input it pauses, so an idle
    // console stops redrawing 60 times a second (Main.qml sets it).
    property bool ambient: true
    // Pages over the home screen.
    property int pagesOpen: 0
    // Liquid glass: the scene glass refracts (a texture of the backdrop, made
    // by the console window's backdrop), and the game art it shows.
    property Item liquidScene: null
    property var liquidHero: null
    // Active hardware profile ("pc" | "bc250" | "handheld") and touch/handheld state.
    property string hardwareProfile: "pc"
    property bool touchMode: hardwareProfile === "handheld"
    // Artwork addresses that failed to load (404s: some Steam library art and
    // libretro thumbnails), remembered for the session so a card never asks
    // for them again each time it is shown. Plain object: no bindings fire.
    property var missingArt: ({})
    function artMissing(url) { return !!url && missingArt[url] === true }
    function markArtMissing(url) { if (url) missingArt[url] = true }
    property var handheldStatus: ({ supported: false, battery: { present: false, percent: -1, charging: false, watts: 0, minutesRemaining: -1 } })
}
