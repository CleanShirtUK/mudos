import QtQuick
import Mudos

// Behind every screen without game art, in the theme's layout
// (Theme.part("Backdrop")).
Loader {
    source: Theme.part("Backdrop")
    asynchronous: false
}
