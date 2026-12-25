pragma Singleton
import QtQuick

QtObject {
    property bool online: true
    property string address: ""
    property bool hasInstaller: false
    property int bootedSnapshot: 0
    property string reason: ""
    property bool standalone: false
}
