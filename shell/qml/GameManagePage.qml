import QtQuick
import Mudos

// Three of a game's own screens, hard-edged (Panes.game): Manage game,
// Performance and Controls. `owner` is the GameDetailPage they are for, which
// knows the game and makes the changes.
SubPage {
    id: page
    property string part: "manage"
    property var owner
    property string gameId: ""
    property string gameTitle: ""
    readonly property var game: owner && owner.game || ({})
    zone: "installed"
    title: part === "manage" ? qsTr("Manage game") : part === "performance" ? qsTr("Performance") : qsTr("Controls")
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    // The row that is changing says so itself.
    function change(key, text, method, params, done) {
        Busy.run("more:" + gameId, text, method, Object.assign({ gameId: gameId }, params), done, { about: key })
    }
    readonly property var changing: Busy.about("more:" + gameId)
    function marked(rows) {
        return rows.map(r => changing && r.key === changing ? Object.assign({}, r, { busy: Busy.text("more:" + gameId) }) : r)
    }

    readonly property var manageRows: {
        const g = game, o = owner
        if (!g.id) return []
        const drives = o.otherDrives
        return [
            { key: "favourite", text: g.favourite ? qsTr("Remove from favourites") : qsTr("Add to favourites"),
              about: g.favourite ? "" : qsTr("Marks this game as one of your favourites."),
              action: () => page.change("favourite", g.favourite ? qsTr("Removing from favourites…") : qsTr("Adding to favourites…"),
                                        "library.setFavourite", { favourite: !g.favourite }) },
        ].concat(!drives.length ? [] : [
            { key: "move", text: qsTr("Move to another drive"), value: qsTr("On %1").arg(g.storageName || qsTr("Internal storage")), busy: Busy.text("move:" + g.id),
              panel: { options: drives.map(d => {
                  const fits = !d.free || d.free >= o.moveNeeds
                  return { text: d.name, value: d.id, enabled: fits, detail: qsTr("%1 free").arg(Format.bytes(d.free || 0)) }
              }), current: "", pick: id => o.moveGame(id, confirm) } }], [
            { key: "refresh", text: qsTr("Refresh artwork and details"), about: qsTr("Looks this game up again. Keeps artwork you chose."),
              action: () => page.change("refresh", qsTr("Asking for its info…"), "metadata.refresh", {}, () => shell.toast(qsTr("Looking up %1…").arg(g.title), "info")) },
            { key: "hide", text: g.hidden ? qsTr("Stop hiding this game") : qsTr("Hide this game"),
              about: g.hidden ? "" : qsTr("Hides it from Home, Installed, Owned and search. To bring it back, open Options, Show, Hidden games."),
              action: () => page.change("hide", g.hidden ? qsTr("Showing it again…") : qsTr("Hiding it…"), "library.setHidden", { hidden: !g.hidden }) },
        ], o.hasMore ? [{ key: "about", text: qsTr("About this game"), opens: true, action: () => o.openAbout() }] : [],
        !o.canUninstall ? [] : [
            { key: "uninstall", text: qsTr("Uninstall"), value: Format.bytes(g.installSize), busy: Busy.text("uninstall:" + g.id), action: () => o.askUninstall(confirm) }])
    }

    readonly property var performanceRows: {
        const o = owner, fg = o && o.frameGen, pg = o && o.perfGame
        return [
            Object.assign({ key: "framegen", text: qsTr("Frame generation"), pending: !fg }, fg && fg.reason
                ? { value: qsTr("Not set up"), about: qsTr("Adds extra frames so this game looks smoother. Needs Lossless Scaling."), opens: true,
                    action: () => shell.openSettings("performance", "framegen") }
                : { panel: Object.assign({ about: fg && fg.emulated ? qsTr("Emulated games run slower with it") : qsTr("Adds extra frames so this game looks smoother. Needs Lossless Scaling.") },
                                         Ui.onOff(!!fg && fg.enabled, v => page.change("framegen", qsTr("Changing…"), "framegen.setGame", { mode: v ? "on" : "off" }, r => o.frameGen = r))) }),
            { key: "overlay", text: qsTr("Performance overlay"), pending: !pg,
              panel: { current: pg ? String(pg.level) : "default",
                       options: [{ value: "default", text: qsTr("Same as Settings"), detail: pg && pg.level === "default" ? shell.perfLevelName(pg.effective) : "" }]
                           .concat([0, 1, 2, 3, 4].map(l => ({ value: String(l), text: shell.perfLevelName(l) }))),
                       pick: v => page.change("overlay", qsTr("Changing…"), "perfoverlay.setGame", { level: v === "default" ? v : parseInt(v) }, r => o.perfGame = r) } },
        ]
    }

    readonly property var pads: owner && owner.gamepadGame || null
    readonly property var typeRow: {
        const gg = pads, custom = gg && gg.mode === "custom"
        return { key: "type", text: qsTr("Controller type"), pending: !gg,
                 panel: { about: qsTr("What the game sees: a gamepad, or a keyboard and mouse."), current: gg ? gg.mode : "default",
                          options: [{ value: "default", text: qsTr("Recommended") }]
                              .concat(custom ? [{ value: "custom", text: gg.profile.mode === "kbm" ? qsTr("Custom keyboard and mouse") : controls.item && controls.item.layoutName || qsTr("Custom gamepad") }] : [],
                                      ((gg && gg.profiles) || []).map(p => ({ value: p.id, text: p.name }))),
                          pick: v => page.change("type", qsTr("Changing…"), "gamepad.setGame", { mode: v }, r => owner.gamepadGame = r) } }
    }
    Loader {
        id: controls
        active: page.part === "controls" && !!page.pads
        sourceComponent: ControlRows {
            shell: page.shell
            gameId: page.gameId
            gameTitle: page.gameTitle
            profile: page.pads.profile
            list: menu
            onSaved: result => page.owner.gamepadGame = result
        }
    }

    MenuList {
        id: menu
        focus: true
        width: page.listWidth
        height: parent.height
        items: page.marked(page.part === "manage" ? page.manageRows : page.part === "performance" ? page.performanceRows
             : [page.typeRow].concat(controls.item ? [controls.item.steamRow, controls.item.extrasRow, controls.item.keysRow, controls.item.remapRow] : []))
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
