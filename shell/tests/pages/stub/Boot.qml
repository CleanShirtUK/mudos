pragma Singleton
import QtQuick

QtObject {
    property bool online: true
    property string address: ""
    property bool hasInstaller: false
    property int bootedSnapshot: 0
    property bool bootRepairNeeded: false
    property string bootRepairState: ""
    property bool trialFallbackError: false
    signal trialFallbackFailed(int code)
    function repairBootConfig() { return true }
    property string reason: ""
    property bool standalone: false
}
