import QtQuick
import Mudos

// Settings, Sound (hard-edged): how loud the console is and where the sound
// goes, then the menus' own sounds.
SubPage {
    id: page
    title: qsTr("Sound")
    category: "sound"
    hints: [{ button: "a", text: qsTr("Change") }, { button: "b", text: qsTr("Back") }]
    readonly property var levels: [0.25, 0.4, 0.6, 0.8, 1.0]
    ConsoleControls { id: controls; shell: page.shell; Component.onCompleted: refresh() }
    MenuList {
        focus: true
        anchors.fill: parent
        items: [
            controls.volumeRow,
            controls.sinkRow,
            { text: qsTr("Interface sounds"),
              panel: Object.assign({ about: qsTr("Sounds in the menus. Games aren't affected.") }, Ui.onOff(Sounds.enabled, on => { Sounds.enabled = on })) },
            { text: qsTr("Interface volume"), enabled: Sounds.enabled, value: qsTr("%1%").arg(Format.number(Math.round(Sounds.level * 100))),
              panel: { about: qsTr("How loud the menu sounds are. Games aren't affected."),
                       options: page.levels.map(l => ({ text: qsTr("%1%").arg(Format.number(Math.round(l * 100))), value: l })),
                       current: page.levels.find(l => l >= Sounds.level - 0.001) || 1, pick: l => { Sounds.level = l } } },
        ]
    }
}
