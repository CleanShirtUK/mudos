import QtQuick
import Mudos

// Settings, Language and time (hard-edged): the menus' language, the time zone
// (its regions, then the places in one) and how dates and numbers are written.
SubPage {
    id: page
    title: qsTr("Language and time")
    category: "language"
    hints: [{ button: "a", text: qsTr("Change") }, { button: "b", text: qsTr("Back") }]
    property var info: ({ zones: [] })
    loading: !loaded
    onRetry: refresh
    function refresh() {
        Backend.call("system.timezone", {}, (r, e) => { if (page.answered(e || (r ? "" : qsTr("no answer")))) page.info = r })
    }
    Component.onCompleted: refresh()
    readonly property var zones: Array.prototype.slice.call(info.zones || [])
    readonly property var regions: zones.map(z => z.region).filter((r, i, all) => all.indexOf(r) === i)
    readonly property var current: zones.find(z => z.id === info.zone) || null
    readonly property var suggested: info.suggested && info.suggested !== info.zone ? zones.find(z => z.id === info.suggested) || null : null
    // The zone list's own names for the oceans are adjectives ("Indian").
    function regionName(r) {
        return r === "Indian" ? qsTr("Indian Ocean") : r === "Atlantic" ? qsTr("Atlantic Ocean")
             : r === "Pacific" ? qsTr("Pacific Ocean") : r === "Arctic" ? qsTr("Arctic Ocean") : r
    }
    function choose(z) {
        Busy.run("timezone", qsTr("Setting the time zone…"), "system.setTimezone", { zone: z.id }, () => {
            page.info = Object.assign({}, page.info, { zone: z.id })
            page.shell.toast(qsTr("Time zone set: %1").arg(z.city), "good")
        }, { about: z.id })
    }
    function useFormat(id) { if (!Regional.setFormat(id)) page.shell.toast(qsTr("Could not save regional formats"), "bad") }
    // Ahead of the A to Z: most people find theirs without scrolling.
    readonly property var common: ["English", "French", "German", "Spanish", "Italian", "Portuguese", "Dutch", "Polish", "Japanese"].filter(n => Regional.groups.indexOf(n) >= 0)
    function groupRow(name, key) {
        return { key: key + name, text: name,
                 rows: menu.openKid !== key + name ? [{ text: name }]      // read once it is opened: there are hundreds
                     : Regional.formats(name).map(f => ({ key: f.id, text: f.name, inUse: Regional.formatId === f.id, closes: true, hint: qsTr("Use"), action: () => page.useFormat(f.id) })) }
    }

    MenuList {
        id: menu
        focus: true
        anchors.fill: parent
        items: [
            { key: "language", text: qsTr("Language"), enabled: Regional.languages.length > 1,
              value: (Regional.languages.find(l => l.id === Regional.language) || Regional.languages[0] || {}).name || qsTr("System default"),
              about: qsTr("The language of the menus. Games aren't affected."), quiet: true,
              panel: { options: Regional.languages.map(l => ({ text: l.name, value: l.id })), current: Regional.language,
                       pick: id => { if (!Regional.setLanguage(id)) page.shell.toast(qsTr("Could not save language"), "bad") } } },
            { key: "zone", text: qsTr("Time zone"), value: page.current ? page.current.city : "", busy: Busy.text("timezone"),
              about: qsTr("Sets the clock on Home, in saves and in games."), quiet: true,
              rows: (page.suggested ? [{ key: "suggested", text: qsTr("Use %1").arg(page.suggested.city), closes: true, action: () => page.choose(page.suggested) }] : [])
                  .concat(page.regions.map(r => ({ key: "region:" + r, text: page.regionName(r), inUse: !!page.current && page.current.region === r,
                      rows: page.zones.filter(z => z.region === r).map(z => ({ key: z.id, text: z.city, inUse: z.id === page.info.zone, closes: true, hint: qsTr("Use"), action: () => page.choose(z) })) }))) },
            { key: "formats", text: qsTr("Locale"), value: Regional.formatId ? Regional.formatLabel : qsTr("System default"),
              about: qsTr("How the console writes dates, times and numbers."), quiet: true,
              rows: [{ key: "default", text: qsTr("System default"), inUse: !Regional.formatId, closes: true, hint: qsTr("Use"), action: () => page.useFormat("") }]
                  .concat(page.common.map(n => page.groupRow(n, "common:")), Regional.groups.map(n => page.groupRow(n, "group:"))) },
        ]
    }
}
