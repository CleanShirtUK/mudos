import QtQuick
import Mudos

// Behind every screen without game art, in the theme's layout
// (Theme.part("Backdrop")).
// On a blade (Ui.laid) that is the blade's own face.
Loader {
    active: !Ui.laid(width)
    source: Theme.part("Backdrop")
    asynchronous: false
}
