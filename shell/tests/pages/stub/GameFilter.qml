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
    // A test that wants games puts them in Backend.games.all.
    function ids() {
        const q = search.toLowerCase()
        return (Backend.games && Backend.games.all || []).filter(g => !provider && g.title.toLowerCase().includes(q)
            && (!installedOnly || g.installed) && (!notInstalledOnly || !g.installed)).map(g => g.id)
    }
}
