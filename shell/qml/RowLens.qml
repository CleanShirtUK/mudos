import QtQuick
import Mudos

// Liquid: the chosen row of a plain list, as one lens that flows from row to
// row on the list's Backing (as Friends and System's menu). The list sets
// highlightFollowsCurrentItem off, and its rows draw no box of their own:
// see DownloadsPage and AchievementsPage.
FlowLens {
    property Item view: null
    target: view ? view.currentItem : null
    live: !!view && view.activeFocus && !!target
    z: 0
    radius: Theme.radius
    refraction: 46
    aberration: 0.8
    tint: Theme.fade(Theme.accent, 0.38)
    opacity: live && (!target || target.opacity > 0.5) ? 1 : 0
}
