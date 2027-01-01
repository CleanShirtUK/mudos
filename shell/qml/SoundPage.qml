import QtQuick
import Mudos

// Settings, Sound (hard-edged): how loud the console is and where the sound
// goes, then the menus' own sounds.
SubPage {
    id: page
    title: qsTr("Sound")
    category: "sound"
    hints: [{ button: "a", text: qsTr("Change") }].concat(menu.lit && menu.lit.key === "volume" ? controls.muteHint : [], [{ button: "b", text: qsTr("Back") }])
    ConsoleControls { id: controls; shell: page.shell; Component.onCompleted: refresh() }
    MenuList {
        id: menu
        focus: true
        anchors.fill: parent
        items: [
            controls.volumeRow,
            controls.sinkRow,
            { text: qsTr("Interface sounds"), quiet: true,
              panel: Object.assign({ about: qsTr("Sounds in the menus. Games aren't affected.") }, Ui.onOff(Sounds.enabled, on => { Sounds.enabled = on })) },
            { text: qsTr("Interface volume"), enabled: Sounds.enabled, edits: "a", value: qsTr("%1%").arg(Format.number(Math.round(Sounds.level * 100))),
              adjust: d => { Sounds.level = Math.max(0.05, Math.min(1, Math.round(Sounds.level * 20 + d) / 20)) } },
        ]
    }
}
