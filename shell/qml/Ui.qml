pragma Singleton
import QtQuick

// Shell-wide state no single page owns.
QtObject {
    // Side sheets open now (OptionsSheet): the top bar steps back under them.
    property int sheetsOpen: 0
    // Pages over the home screen.
    property int pagesOpen: 0
    // Liquid glass: the scene glass refracts (a texture of the backdrop, made
    // by the console window's backdrop), and the game art it shows.
    property Item liquidScene: null
    property var liquidHero: null
}
