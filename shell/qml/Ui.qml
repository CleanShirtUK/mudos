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
    // The background of the page on screen (PageArt): drawn into that scene,
    // so glass on the page refracts the page's own art.
    property Item liquidPageArt: null
    // The console's stage (backdrop, pages, overlays), which solid panels
    // keep a picture of as they open, and how many such panels are open.
    property Item liquidStage: null
    // The sub-page whose veil (LiquidFrame) the backdrop draws into that
    // scene, under the page's glass title.
    property Item liquidVeil: null
    // Home's Friends and System spaces: their shade, drawn in that scene.
    property bool liquidShade: false
    property int liquidPanels: 0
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
