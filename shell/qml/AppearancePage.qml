import QtQuick
import Mudos

// System › Appearance: the theme, its accent colour, and how the menus move and
// sound. What a row can be set to is beside it, a theme with its picture.
SubPage {
    id: page
    title: qsTr("Appearance")
    property string part: ""    // "looks": without the sounds, which are in Sound (hard-edged)
    category: "appearance"
    hints: [{ button: "a", text: qsTr("Change") }, { button: "b", text: qsTr("Back") }]
    aside: menu.selected && menu.selected.panel || ({})

    readonly property var levels: [0.25, 0.4, 0.6, 0.8, 1.0]
    readonly property var shownLevel: levels.find(l => l >= Sounds.level - 0.001) || 1

    Component {   // the theme looked at, beside the list of them
        id: preview
        Item {
            readonly property var choice: parent ? parent.choice : null
            implicitHeight: 292
            height: 292
            Image {
                anchors.fill: parent
                source: parent.choice && parent.choice.image || ""
                sourceSize: Qt.size(960, 600)
                fillMode: Image.PreserveAspectCrop
                verticalAlignment: Image.AlignTop
                asynchronous: true
            }
        }
    }
    MenuList {
        id: menu
        focus: true
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: page.listWidth
        items: [
            { text: qsTr("Theme"),
              panel: { title: qsTr("Theme"), about: qsTr("Changes how every menu looks. Games aren't affected."), beside: preview, optionsWidth: 736, current: Themes.current, pick: id => { Themes.current = id },
                       options: Themes.available.map(t => ({ text: t.name, value: t.id, image: t.preview || "" })),
                       note: Themes.problems.length ? qsTr("Some of this theme could not be used: %1").arg(Themes.problems.join("; ")) : "" } },
            Theme.flavours.length > 1 ? { text: qsTr("Accent colour"),
              panel: { title: qsTr("Accent colour"), current: Theme.currentFlavour.id, pick: id => { Theme.flavour = id },
                       options: Theme.flavours.map(f => ({ text: f.name, value: f.id, swatch: f.color })) } } : null,
            { text: qsTr("Interface motion"),
              panel: { title: qsTr("Interface motion"), about: qsTr("How much the menus move. Games aren't affected."),
                       options: [{ text: qsTr("Full"), value: false }, { text: qsTr("Reduced"), value: true }],
                       current: Motion.reduced, pick: on => { Motion.reduced = on } } },
            { text: qsTr("Interface sounds"),
              panel: Object.assign({ title: qsTr("Interface sounds"), about: qsTr("Sounds in the menus. Games aren't affected.") },
                                   Ui.onOff(Sounds.enabled, on => { Sounds.enabled = on })) },
            { text: qsTr("Interface volume"), enabled: Sounds.enabled,
              panel: { title: qsTr("Interface volume"), about: qsTr("How loud the menu sounds are. Games aren't affected."),
                       options: page.levels.map(l => ({ text: qsTr("%1%").arg(Format.number(Math.round(l * 100))), value: l })),
                       current: page.shownLevel, pick: l => { Sounds.level = l } } },
        ].filter((x, i) => x && (page.part !== "looks" || i < 3))
    }
}
