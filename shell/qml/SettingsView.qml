import QtQuick
import Mudos

// Settings, hard-edged: every setting of the console, one category and one row
// away.
PagesView {
    id: tab
    title: qsTr("Settings")
    pages: Panes.settings
}
