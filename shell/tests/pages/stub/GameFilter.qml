import QtQuick

ListModel {
    property string provider: ""
    property string platform: ""
    property string sort: ""
    property string genre: ""
    property string search: ""
    property bool installedOnly: false
    property bool playedOnly: false
    property bool notInstalledOnly: false
    property bool favouritesOnly: false
    property bool hiddenOnly: false
    property int revision: 0
}
