pragma Singleton
import QtQuick
import Mudos

// What the left pane of a hard-edged screen holds (PaneView): the categories
// of Settings and of a game's own screens, each with the page that is its
// right pane. Put a new setting where people would look for it.
QtObject {
    readonly property var consoleOnlySettings: ["network", "controllers", "display", "storage", "remote", "sunshine", "updates", "bc250", "about"]
    readonly property var settings: [
        { key: "network", text: qsTr("Network"), page: "NetworkPage.qml" },
        { key: "controllers", text: qsTr("Controllers"), page: "ControllersPage.qml" },
        { key: "display", text: qsTr("Display and sleep"), page: "DisplaySleepPage.qml", props: { part: "display" } },
        { key: "sound", text: qsTr("Sound"), page: "SoundPage.qml" },
        { key: "appearance", text: qsTr("Appearance"), page: "AppearancePage.qml", props: { part: "looks" } },
        { key: "storage", text: qsTr("Storage"), page: "StoragePage.qml" },
        { key: "accounts", text: qsTr("Accounts"), page: "AccountsPage.qml" },
        { key: "saves", text: qsTr("Saves"), page: "HomeSavesPage.qml" },
        { key: "performance", text: qsTr("Performance"), page: "FrameGenPage.qml", props: { part: "performance" } },
        { key: "framegen", text: qsTr("Post-processing"), page: "FrameGenPage.qml", props: { part: "framegen" } },
        { key: "proton", text: qsTr("Proton"), page: "RunnersPage.qml" },
        { key: "artwork", text: qsTr("Artwork"), page: "MetadataPage.qml" },
        { key: "remote", text: qsTr("Remote access and companion"), page: "RemoteAccessPage.qml" },
        { key: "sunshine", text: qsTr("Sunshine"), page: "StreamingPage.qml" },
        { key: "language", text: qsTr("Language and time"), page: "LanguagePage.qml" },
        { key: "updates", text: qsTr("Updates"), page: "UpdatesPage.qml" },
    ].concat(Ui.hardwareProfile === "bc250" ? [{ key: "bc250", text: qsTr("BC-250 hardware"), page: "Bc250TuningPage.qml" }] : [],
             [{ key: "about", text: qsTr("About and reset"), page: "AboutPage.qml" }],
             Theme.bladed ? [{ key: "power", text: qsTr("Power"), page: "PowerPage.qml" }] : [])
     .filter(item => !Ui.desktopMode || !consoleOnlySettings.includes(item.key))

    // A game's own screens, from More... on its page.
    function game(offers) {
        return [
            { key: "manage", text: qsTr("Manage game"), page: "GameManagePage.qml" },
            { key: "launch", text: qsTr("Launch options"), page: "GameLaunchOptionsPage.qml" },
            { key: "performance", text: qsTr("Performance"), page: "GameManagePage.qml", props: { part: "performance" } },
            { key: "controls", text: qsTr("Controls"), page: "GameManagePage.qml", props: { part: "controls" } },
            { key: "artwork", text: qsTr("Artwork"), page: "ArtworkPage.qml" },
            { key: "mods", text: qsTr("Mods"), page: "ModsPage.qml" },
            { key: "achievements", text: qsTr("Achievements"), page: "AchievementsPage.qml" },
        ].filter(r => offers[r.key] !== false)
    }
    // The menu over a running game.
    function inGame(hasAchievements) {
        return [
            { key: "game", text: qsTr("This game"), page: "InGamePage.qml", props: { part: "game" } },
            { key: "quick", text: qsTr("Quick settings"), page: "InGamePage.qml", props: { part: "quick" } },
            { key: "performance", text: qsTr("Performance"), page: "InGamePage.qml", props: { part: "performance" } },
            { key: "controls", text: qsTr("Controls"), page: "InGamePage.qml", props: { part: "controls" } },
            hasAchievements ? { key: "achievements", text: qsTr("Achievements"), page: "AchievementsPage.qml" } : null,
            { key: "friends", text: qsTr("Friends"), page: "FriendsPane.qml" },
            { key: "power", text: qsTr("Power"), page: "InGamePage.qml", props: { part: "power" } },
        ].filter(r => r)
    }
    // The networks friends are on.
    function friends(networks) {
        return [{ key: "", text: qsTr("All friends"), page: "FriendsPane.qml" }]
            .concat((networks || []).map(n => ({ key: n.id, text: Format.providerName(n.id), page: "FriendsPane.qml", props: { network: n.id } })))
    }
    // The areas of the main bar, in the order the bumpers go through them.
    readonly property var areas: Theme.bladed
        ? ["home", "installed", "owned", "store", "friends", "settings"]
        : ["home", "installed", "owned", "store", "search", "friends", "downloads", "settings", "power"]
    readonly property var areaNames: ({ home: qsTr("Home"), installed: qsTr("Installed"), owned: qsTr("Owned"), store: qsTr("Store"),
                                        search: qsTr("Search"), friends: qsTr("Friends"), downloads: qsTr("Downloads"),
                                        settings: qsTr("Settings"), power: qsTr("Power") })
    // Where the bumpers go from one, for the hints.
    function beside(area) {
        return [["lb", Nav.beside(area, -1)], ["rb", Nav.beside(area, 1)]].filter(s => s[1]).map(s => ({ button: s[0], text: areaNames[s[1]] }))
    }
}
