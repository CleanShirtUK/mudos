pragma Singleton
import QtQuick

QtObject {
    property string format: "en_GB"
    property string formatId: ""
    property string formatLabel: ""
    property var languages: []
    property var groups: []
    function formats(group) { return [] }
}
