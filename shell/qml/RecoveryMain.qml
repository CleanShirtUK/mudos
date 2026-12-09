import QtQuick
import QtQuick.Window
import Mudos

// mudos-shell --recovery: the recovery menu alone, straight on the screen,
// when the console session keeps failing (mudos-recovery.service).
Window {
    id: win
    visible: true
    visibility: Window.FullScreen
    width: 1920
    height: 1080
    color: "#0b0d12"
    title: "Mudos recovery"

    RecoveryMenu {
        id: menu
        anchors.centerIn: parent
        scale: Math.min(win.width / width, win.height / height)
        focus: true
        onContinued: Boot.restartConsole()
    }
    Component.onCompleted: {
        Gamepad.target = win
        menu.forceActiveFocus()
    }
}
