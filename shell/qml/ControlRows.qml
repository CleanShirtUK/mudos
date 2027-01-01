import QtQuick
import Mudos

// A game's controls as rows that open in place, hard-edged: Steam Input
// layouts, gyro and paddles, its key mapping and the gamepad remapper. The
// editors are the pages other themes show whole; here they only supply their
// rows (rowsOnly) and save each change as it is made. `list` is the MenuList
// that draws them.
Item {
    id: kit
    visible: false
    property var shell
    property string gameId: ""
    property string gameTitle: ""
    property var profile: null          // what the game uses now
    property var list: null
    signal saved(var result)
    readonly property bool steamGame: gameId.startsWith("steam:")
    readonly property bool hasExtras: Gamepad.controllers.some(p => p.gyro || (p.touchpads || 0) > 0 || (p.paddles || 0) > 0)
    readonly property bool own: !!profile && String(profile.id).startsWith("game:")
    // A Steam layout keeps its own name; what is remapped here has a plain one.
    readonly property string layoutName: own && profile.mode === "gamepad" && profile.name && !["Custom", "Custom gamepad", qsTr("Custom gamepad")].includes(profile.name) ? profile.name : ""
    onProfileChanged: { pad.take(profile); keys.take(profile) }

    readonly property var remapRow: ({ key: "remap", text: qsTr("Remap gamepad"), about: qsTr("What each button does in %1.").arg(gameTitle || qsTr("this game")), rows: pad.buttonRows })
    readonly property var extrasRow: Object.assign({ key: "extras", text: qsTr("Gyro, trackpads and paddles") },
        hasExtras ? { about: qsTr("Motion aim, trackpad actions and back buttons."), rows: pad.extraRows }
                  : { enabled: false, value: qsTr("Unavailable"), about: qsTr("This controller has none of these.") })
    readonly property var keysRow: ({ key: "keys", text: qsTr("Edit this game's key mapping"), about: qsTr("Choose which key or click each button sends in this game."), rows: keys.rows })
    readonly property var steamRow: Object.assign({ key: "steam", text: qsTr("Steam Input layouts"), value: layoutName || qsTr("None") },
        !steamGame ? { enabled: false, value: qsTr("Unavailable"), about: qsTr("Only for Steam games.") }
                   : { about: qsTr("Use a layout made by you or other Steam players."), busy: Busy.text("layout:" + gameId),
                       panel: { options: layouts.item ? layouts.item.choices : [{ text: qsTr("Looking…"), enabled: false }], current: layoutName,
                                optionsWidth: 424, beside: layouts.item ? layouts.item.picture : null } })

    GameLayoutEditor {
        id: pad
        bare: true
        rowsOnly: true
        shell: kit.shell
        gameId: kit.gameId
        gameTitle: kit.gameTitle
        section: "all"
        initialProfile: kit.profile
        pickedFrom: kit.list
        pickerHost: kit.list
        onSaved: result => kit.saved(result)
    }
    GamepadProfileEditor {
        id: keys
        bare: true
        rowsOnly: true
        shell: kit.shell
        gameId: kit.gameId
        gameTitle: kit.gameTitle
        initialProfile: kit.profile
        onSaved: result => kit.saved(result)
    }
    Loader {   // asks Steam, so only once its row is opened
        id: layouts
        active: false
        readonly property bool wanted: !!kit.list && kit.list.openKey === "steam"
        onWantedChanged: if (wanted) active = true
        sourceComponent: GameLayoutsPage {
            bare: true
            rowsOnly: true
            shell: kit.shell
            gameId: kit.gameId
            gameTitle: kit.gameTitle
            highlighted: kit.list && kit.list.lit && kit.list.lit.layout || null
            onSaved: result => kit.saved(result)
            onClose: () => {}
        }
    }
}
