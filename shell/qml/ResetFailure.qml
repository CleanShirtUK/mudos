import QtQuick
import Mudos

// What to tell the player when a reset, an erase, a reinstall or keeping an
// earlier version did not go ahead (Boot.resetFailed; exit codes of system/lib/mudos-reset). Used by
// System › Reset and the recovery menu.
QtObject {
    id: failure
    signal happened(string title, string text)
    function title(mode) {
        return mode === "settings" ? qsTr("The settings were not reset")
             : mode === "reinstall" ? qsTr("Nothing was erased")
             : mode === "keep" ? qsTr("This version could not be kept")
             : qsTr("The console was not erased")
    }
    function text(mode, code) {
        if (mode === "reinstall")   // it only starts the installer, and never erases
            return code === 3 ? qsTr("This console has no installer that can be used. To reinstall Mudos, start the console from a Mudos USB stick.")
                              : qsTr("The installer could not be started. You can also reinstall Mudos from a USB stick.")
        if (mode === "keep")
            return qsTr("The console still runs it for now. Try again.")
        if (code === 2)   // the helper doesn't know it: older than this screen
            return qsTr("Nothing was changed. Update Mudos, then try again.")
        if (code === 4)
            return qsTr("The console is running an earlier version. Keep it or go back to the latest version, then erase.")
        if (code <= 0)    // it could not be asked, or not what became of it
            return qsTr("Restart the console, then try again.")
        return mode === "settings" ? qsTr("It stopped before the end. Try again.")
                                   : qsTr("It stopped before the end, so some things may be gone already. Try again.")
    }
    property Connections heard: Connections {
        target: Boot
        function onResetFailed(mode, code) { failure.happened(failure.title(mode), failure.text(mode, code)) }
    }
}
