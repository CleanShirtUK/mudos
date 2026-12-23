import QtQuick
import Mudos

// Unified Home feed: recently played installed games, recently installed games
// (with "Installed" badge), and recently added Available games (with "New"
// badge), deduplicated and ordered so fresh activity is front and center.
Item {
    id: feed
    visible: false
    property string runningId: ""
    property int maxItems: 24
    property int maxAvailable: 6

    GameFilter {
        id: played
        installedOnly: true
        sort: "recent"
    }
    GameFilter {
        id: installed
        installedOnly: true
        sort: "installed"
    }
    GameFilter {
        id: available
        notInstalledOnly: true
        sort: "added"
    }

    readonly property var items: {
        // React to any model update
        played.revision; installed.revision; available.revision; Backend.games.revision
        const now = Date.now() / 1000
        const recentWindow = 14 * 86400
        const out = []
        const seen = {}
        const push = (g, badge, tone) => {
            if (!g || !g.id || seen[g.id]) return
            seen[g.id] = true
            out.push({ game: g, badge: badge || "", badgeTone: tone || "accent" })
        }

        // 1. Currently running game first
        if (feed.runningId) {
            const rg = Backend.games.get(feed.runningId)
            if (rg && rg.id) push(rg, "Playing", "good")
        }

        // 2. Newly installed games (installed within 14d and not played since install)
        const newlyInstalled = []
        for (let i = 0; i < Math.min(installed.count, 12); i++) {
            const g = installed.get(i)
            const insAt = g.installedAt || 0
            if (insAt > 0 && (now - insAt) <= recentWindow && (!g.lastPlayed || insAt > g.lastPlayed))
                newlyInstalled.push(g)
        }
        for (let i = 0; i < Math.min(newlyInstalled.length, 4); i++)
            push(newlyInstalled[i], "Installed", "good")

        // 3. Recently played installed games (also badge if freshly installed)
        for (let i = 0; i < Math.min(played.count, feed.maxItems); i++) {
            const g = played.get(i)
            const insAt = g.installedAt || 0
            const freshInstall = insAt > 0 && (now - insAt) <= recentWindow && !g.lastPlayed
            push(g, freshInstall ? "Installed" : "", freshInstall ? "good" : "accent")
            if (out.length >= feed.maxItems - feed.maxAvailable) break
        }

        // 4. Recently added Available (not yet installed) games with "New" badge
        let addedAvail = 0
        for (let i = 0; i < available.count && addedAvail < feed.maxAvailable && out.length < feed.maxItems; i++) {
            const g = available.get(i)
            if (!g || !g.id || g.unsupported) continue
            push(g, "New", "accent")
            addedAvail++
        }

        return out
    }
    readonly property int count: items.length
    // The rows' model, keyed by game (Ui.syncKeys): a library change moves or
    // adds only what changed, the selection staying on its game (no pop-in).
    readonly property ListModel model: ListModel {}
    onItemsChanged: Ui.syncKeys(model, items.map(e => String(e.game.id)))
    Component.onCompleted: Ui.syncKeys(model, items.map(e => String(e.game.id)))
    function entryFor(key) { return items.find(e => String(e.game.id) === key) || ({ game: ({}), badge: "", badgeTone: "accent" }) }
}
