#include "gamescope.h"

#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QLoggingCategory>
#include <QProcess>
#include <QQuickWindow>
#include <QSaveFile>
#include <QSocketNotifier>
#include <algorithm>
#include <drm/drm.h>
#include <drm/drm_mode.h>
#include <fcntl.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <cstdlib>
#include <functional>
#include <utility>
#include <xcb/xcb_keysyms.h>
#include <xcb/xtest.h>

Q_LOGGING_CATEGORY(lcGs, "mudos.gamescope")

namespace {
Gamescope *s_instance = nullptr;
}

Gamescope *Gamescope::create(QQmlEngine *, QJSEngine *) {
    QQmlEngine::setObjectOwnership(s_instance, QQmlEngine::CppOwnership);
    return s_instance;
}

Gamescope::Gamescope(QObject *parent) : QObject(parent) {
    s_instance = this;
    m_settle.setSingleShot(true);
    m_settle.setInterval(1200);   // the window in front unchanged this long: settled
    connect(&m_settle, &QTimer::timeout, this, [this] { setSettled(m_gameShown); });
    m_settleCap.setSingleShot(true);
    m_settleCap.setInterval(6000);
    connect(&m_settleCap, &QTimer::timeout, this, [this] { setSettled(m_gameShown); });
    if (!std::getenv("GAMESCOPE_WAYLAND_DISPLAY")) {
        qCInfo(lcGs) << "not running under gamescope; focus control disabled";
        return;
    }
    int screen = 0;
    m_conn = xcb_connect(nullptr, &screen);
    if (xcb_connection_has_error(m_conn)) {
        qCWarning(lcGs) << "cannot open X connection";
        xcb_disconnect(m_conn);
        m_conn = nullptr;
        return;
    }
    auto it = xcb_setup_roots_iterator(xcb_get_setup(m_conn));
    for (int i = 0; i < screen; ++i) xcb_screen_next(&it);
    m_root = it.data->root;
    m_steamGame = atom("STEAM_GAME");
    m_steamOverlay = atom("STEAM_OVERLAY");
    m_externalOverlay = atom("GAMESCOPE_EXTERNAL_OVERLAY");
    m_baseLayer = atom("GAMESCOPECTRL_BASELAYER_APPID");
    m_opacity = atom("_NET_WM_WINDOW_OPACITY");
    m_focusedApp = atom("GAMESCOPE_FOCUSED_APP");
    m_focusedWindow = atom("GAMESCOPE_FOCUSED_WINDOW");
    m_netWmName = atom("_NET_WM_NAME");
    m_utf8 = atom("UTF8_STRING");
    m_refreshFeedback = atom("GAMESCOPE_DISPLAY_REFRESH_RATE_FEEDBACK");
    m_displayIsExternal = atom("GAMESCOPE_DISPLAY_IS_EXTERNAL");
    m_modeListExternal = atom("GAMESCOPE_DISPLAY_MODE_LIST_EXTERNAL");
    m_modeListInternal = atom("GAMESCOPE_DISPLAY_MODE_LIST_INTERNAL");
    m_supportsHdr = atom("GAMESCOPE_DISPLAY_SUPPORTS_HDR");
    m_hdrEnabled = atom("GAMESCOPE_DISPLAY_HDR_ENABLED");
    m_dynamicRefresh = atom("GAMESCOPE_DYNAMIC_REFRESH");
    m_dynamicRefreshExternal = atom("GAMESCOPE_DYNAMIC_REFRESH_EXTERNAL");
    m_modeNudge = atom("GAMESCOPE_DISPLAY_MODE_NUDGE");
    m_xwaylandMode = atom("GAMESCOPE_XWAYLAND_MODE_CONTROL");
    m_ownSize = QSize(it.data->width_in_pixels, it.data->height_in_pixels);
    m_dynamicRefreshGamePresence = atom("GAMESCOPE_DISPLAY_DYNAMIC_REFRESH_BASED_ON_GAME_PRESENCE");

    // Hear about every new top-level window so game windows can be tagged,
    // and about gamescope's focus (root properties) to know what it shows.
    const uint32_t mask = XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY | XCB_EVENT_MASK_PROPERTY_CHANGE;
    xcb_change_window_attributes(m_conn, m_root, XCB_CW_EVENT_MASK, &mask);
    xcb_flush(m_conn);
    m_notifier = new QSocketNotifier(xcb_get_file_descriptor(m_conn), QSocketNotifier::Read, this);
    connect(m_notifier, &QSocketNotifier::activated, this, &Gamescope::readEvents);
    updateBaseLayer();
    updateDisplay();
}

Gamescope::~Gamescope() {
    if (m_keysyms) xcb_key_symbols_free(m_keysyms);
    if (m_conn) xcb_disconnect(m_conn);
}

xcb_atom_t Gamescope::atom(const char *name) {
    auto cookie = xcb_intern_atom(m_conn, 0, uint16_t(strlen(name)), name);
    xcb_intern_atom_reply_t *reply = xcb_intern_atom_reply(m_conn, cookie, nullptr);
    const xcb_atom_t a = reply ? reply->atom : XCB_ATOM_NONE;
    free(reply);
    return a;
}

quint32 Gamescope::appIdFor(const QString &gameId) {
    if (gameId == QLatin1String("system:steam-client")) return kSteamClientAppId;
    // Stable, non-zero, never the home id.
    quint32 h = 2166136261u;
    for (QChar c : gameId) h = (h ^ c.unicode()) * 16777619u;
    h &= 0x7fffffff;
    return (h == 0 || h == kHomeAppId) ? h + 1000 : h;
}

void Gamescope::setCardinal(xcb_window_t window, xcb_atom_t a, const QList<quint32> &values) {
    if (!m_conn) return;
    xcb_change_property(m_conn, XCB_PROP_MODE_REPLACE, window, a, XCB_ATOM_CARDINAL, 32,
                        uint32_t(values.size()), values.constData());
    xcb_flush(m_conn);
}

void Gamescope::registerHome(QQuickWindow *window) {
    if (!m_conn || !window) return;
    const auto id = xcb_window_t(window->winId());
    m_ours.insert(id);
    setCardinal(id, m_steamGame, {kHomeAppId});
}

void Gamescope::registerOverlay(QQuickWindow *window) {
    if (!m_conn || !window) return;
    const auto id = xcb_window_t(window->winId());
    m_ours.insert(id);
    setCardinal(id, m_steamOverlay, {1});
    setCardinal(id, m_opacity, {0});
}

void Gamescope::registerNotifier(QQuickWindow *window) {
    if (!m_conn || !window) return;
    const auto id = xcb_window_t(window->winId());
    m_ours.insert(id);
    setCardinal(id, m_externalOverlay, {1});
}

void Gamescope::setOverlayShown(QQuickWindow *window, bool shown) {
    if (!m_conn || !window) return;
    setCardinal(xcb_window_t(window->winId()), m_opacity, {shown ? 0xffffffffu : 0u});
    if (!shown && m_gameInFront) showGame();
}

void Gamescope::setGame(const QString &id) {
    if (id == m_game) return;
    m_game = id;
    m_gameAppId = id.isEmpty() ? 0 : appIdFor(id);
    m_gameWindows.clear();
    if (id.isEmpty()) m_gameInFront = false;
    else adoptMappedWindows();
    updateBaseLayer();
    updateShown();
    emit gameChanged();
    emit gameInFrontChanged();
}

void Gamescope::setGameInFront(bool v) {
    if (v == m_gameInFront) return;
    m_gameInFront = v;
    updateBaseLayer();
    emit gameInFrontChanged();
}

void Gamescope::showGame() {
    if (!m_gameAppId) return;
    // Reassert the game's base layer even when the requested state is already
    // true. Wine clients can replace or retag windows while the Guide is up.
    for (xcb_window_t window : std::as_const(m_gameWindows)) {
        if (windowCardinal(window, m_steamGame) != m_gameAppId)
            tag(window, m_gameAppId);
    }
    if (m_gameInFront) updateBaseLayer();
    else setGameInFront(true);
    updateShown();
}

void Gamescope::updateBaseLayer() {
    if (!m_conn) return;
    if (m_gameAppId && m_gameInFront)
        setCardinal(m_root, m_baseLayer, {m_gameAppId, kHomeAppId});
    else
        setCardinal(m_root, m_baseLayer, {kHomeAppId});
}

void Gamescope::setQuietWindows(const QStringList &patterns) {
    if (patterns == m_quietPatterns) return;
    m_quietPatterns = patterns;
    m_quiet.clear();
    for (const QString &p : patterns) {
        QRegularExpression re(p);
        if (re.isValid()) m_quiet.append(re);
        else qCWarning(lcGs) << "bad quiet window pattern" << p;
    }
    emit quietWindowsChanged();
    updateShown();
}

quint32 Gamescope::rootCardinal(xcb_atom_t a) {
    return windowCardinal(m_root, a);
}

QString Gamescope::rootString(xcb_atom_t a) {
    if (!m_conn || a == XCB_ATOM_NONE) return {};
    auto *reply = xcb_get_property_reply(
        m_conn, xcb_get_property(m_conn, 0, m_root, a, XCB_GET_PROPERTY_TYPE_ANY, 0, 16384), nullptr);
    QString value;
    if (reply && xcb_get_property_value_length(reply) > 0)
        value = QString::fromUtf8(static_cast<const char *>(xcb_get_property_value(reply)),
                                  xcb_get_property_value_length(reply));
    free(reply);
    return value;
}

namespace {
// What the display in use shows now, asked of the kernel (gamescope doesn't
// say): the size of the one active output.
QSize shownMode() {
    const QDir dri(QStringLiteral("/dev/dri"));
    for (const QString &name : dri.entryList({QStringLiteral("card*")}, QDir::System)) {
        const int fd = ::open(dri.filePath(name).toLocal8Bit().constData(), O_RDWR | O_CLOEXEC);
        if (fd < 0) continue;
        QSize size;
        drm_mode_card_res res{};
        if (::ioctl(fd, DRM_IOCTL_MODE_GETRESOURCES, &res) == 0 && res.count_crtcs > 0) {
            QList<quint32> crtcs(res.count_crtcs);
            drm_mode_card_res ask{};
            ask.count_crtcs = res.count_crtcs;
            ask.crtc_id_ptr = quint64(reinterpret_cast<quintptr>(crtcs.data()));
            if (::ioctl(fd, DRM_IOCTL_MODE_GETRESOURCES, &ask) == 0)
                for (quint32 id : std::as_const(crtcs)) {
                    drm_mode_crtc crtc{};
                    crtc.crtc_id = id;
                    if (::ioctl(fd, DRM_IOCTL_MODE_GETCRTC, &crtc) == 0 && crtc.mode_valid) {
                        size = QSize(crtc.mode.hdisplay, crtc.mode.vdisplay);
                        break;
                    }
                }
        }
        ::close(fd);
        if (size.isValid()) return size;
    }
    return {};
}
QString sizeName(const QSize &s) { return s.isValid() ? QStringLiteral("%1x%2").arg(s.width()).arg(s.height()) : QString(); }
QSize sizeOf(const QString &name) {
    const QStringList p = name.split(QLatin1Char('x'));
    return p.size() == 2 ? QSize(p[0].toInt(), p[1].toInt()) : QSize();
}
}  // namespace

// What the menus and games are drawn at follows the display, or they would
// only be scaled to it.
void Gamescope::drawAt(const QSize &size) {
    setCardinal(m_root, m_xwaylandMode, {0u, quint32(size.width()), quint32(size.height()), 0u});
}

// One line a display in the file gamescope reads its choice from.
void Gamescope::saveMode(const QString &size, const QByteArray &info) {
    const auto field = [&](const char *name) {
        const QRegularExpressionMatch m = QRegularExpression(
            QStringLiteral("- %1:[ \\t]*(.*)").arg(QLatin1String(name))).match(QString::fromUtf8(info));
        return m.hasMatch() ? m.captured(1).trimmed() : QString();
    };
    const QString make = field("Display Make"), model = field("Display Model");
    const QString display = !make.isEmpty() && !model.isEmpty() ? make + QLatin1Char(' ') + model
                          : !model.isEmpty() ? model : QStringLiteral("External screen");
    int hz = 0;     // the fastest it has at that size
    static const QRegularExpression re(QStringLiteral("(\\d+x\\d+)@(\\d+)"));
    for (auto it = re.globalMatch(rootString(m_modeListExternal)); it.hasNext();) {
        const auto m = it.next();
        if (m.captured(1) == size) hz = qMax(hz, m.captured(2).toInt());
    }
    const QString path = qEnvironmentVariable("GAMESCOPE_MODE_SAVE_FILE");
    QStringList lines;
    if (QFile old(path); old.open(QIODevice::ReadOnly))
        lines = QString::fromUtf8(old.readAll()).split(QLatin1Char('\n'), Qt::SkipEmptyParts);
    lines.removeIf([&](const QString &l) { return l.startsWith(display + QLatin1Char(':')); });
    lines.append(QStringLiteral("%1:%2@%3").arg(display, size).arg(hz));
    QDir().mkpath(QFileInfo(path).path());
    // Until the player says it is good (keepResolution), what there was before
    // is beside it: a start before that puts it back (mudos-session).
    const QString before = path + QStringLiteral(".before");
    if (!QFile::exists(before) && !QFile::copy(path, before)) { QFile none(before); none.open(QIODevice::WriteOnly); }
    QSaveFile out(path);
    if (!out.open(QIODevice::WriteOnly)) { qCWarning(lcGs) << "cannot keep the resolution in" << path; return; }
    out.write(lines.join(QLatin1Char('\n')).toUtf8() + '\n');
    out.commit();
}

void Gamescope::setResolution(const QString &size) {
    if (!m_conn || !m_resolutions.contains(size)) { emit resolutionSet(size, false); return; }
    m_wanted = size;
    auto *info = new QProcess(this);
    const auto asked = [this, info, size] {
        info->deleteLater();
        saveMode(size, info->readAllStandardOutput());
        setCardinal(m_root, m_modeNudge, {1u});
        checkResolution(20);
    };
    connect(info, &QProcess::finished, this, asked);
    connect(info, &QProcess::errorOccurred, this, [asked](QProcess::ProcessError e) { if (e == QProcess::FailedToStart) asked(); });
    info->start(QStringLiteral("gamescopectl"), {});
}

void Gamescope::keepResolution() {
    QFile::remove(qEnvironmentVariable("GAMESCOPE_MODE_SAVE_FILE") + QStringLiteral(".before"));
}

// gamescope changes the display some frames later.
void Gamescope::checkResolution(int tries) {
    QTimer::singleShot(150, this, [this, tries] {
        const bool there = sizeName(shownMode()) == m_wanted;
        if (!there && tries > 0) { checkResolution(tries - 1); return; }
        if (there) { drawAt(sizeOf(m_wanted)); m_resized = true; }
        else qCWarning(lcGs) << "the display did not change to" << m_wanted;
        updateDisplay();
        emit resolutionSet(m_wanted, there);
    });
}

void Gamescope::updateDisplay() {
    if (!m_conn) return;
    const int rate = int(rootCardinal(m_refreshFeedback));
    const bool external = rootCardinal(m_displayIsExternal) != 0;
    const QString modes = rootString(external ? m_modeListExternal : m_modeListInternal);
    const QSize now = shownMode();
    // (A handheld's own display is fitted on its side.)
    const QString shown = sizeName(external || now.width() >= now.height() ? now : now.transposed());
    QStringList sizes;
    if (external && qEnvironmentVariableIsSet("GAMESCOPE_MODE_SAVE_FILE")) {
        static const QRegularExpression size(QStringLiteral("(\\d+x\\d+)@"));
        for (auto s = size.globalMatch(modes); s.hasNext();) {
            const QString name = s.next().captured(1);
            if (sizeOf(name).height() >= 720 && !sizes.contains(name)) sizes.append(name);   // (the menus need that much)
        }
        std::sort(sizes.begin(), sizes.end(), [](const QString &a, const QString &b) {
            const QSize x = sizeOf(a), y = sizeOf(b);
            return x.width() * x.height() > y.width() * y.height();
        });
    }
    // Docked where a resolution was chosen before, or back on its own display.
    if (external && !m_resized && shown != m_resolution && QFileInfo::exists(qEnvironmentVariable("GAMESCOPE_MODE_SAVE_FILE"))) {
        QFile kept(qEnvironmentVariable("GAMESCOPE_MODE_SAVE_FILE"));
        if (kept.open(QIODevice::ReadOnly) && QString::fromUtf8(kept.readAll()).contains(QLatin1Char(':') + shown + QLatin1Char('@'))) {
            drawAt(now);
            m_resized = true;
        }
    } else if (!external && m_resized) {
        drawAt(m_ownSize);
        m_resized = false;
    }
    QSet<int> unique;
    // The rates it has at the size it shows.
    const QRegularExpression re(external && !shown.isEmpty() && modes.contains(shown + QLatin1Char('@'))
                                ? QRegularExpression::escape(shown) + QStringLiteral("@(\\d+(?:\\.\\d+)?)")
                                : QStringLiteral("@(\\d+(?:\\.\\d+)?)"));
    auto it = re.globalMatch(modes);
    while (it.hasNext()) {
        const auto m = it.next();
        bool ok = false;
        const double v = m.captured(1).toDouble(&ok);
        if (!ok) continue;
        const int hz = qRound(v);
        if (hz >= 24 && hz <= 360) unique.insert(hz);
    }
    if (!external && unique.isEmpty() && rate > 0) {
        const int cap = qMax(rate, 60);
        for (int step : {120, 90, 60, 50, 45, 40}) {
            if (step <= cap) unique.insert(step);
        }
    }
    if (rate >= 24 && rate <= 360) unique.insert(rate);
    QList<int> sorted = unique.values();
    std::sort(sorted.begin(), sorted.end(), std::greater<int>());
    QVariantList list;
    list.reserve(sorted.size());
    for (int hz : sorted) list.append(hz);
    const bool hdr = rootCardinal(m_supportsHdr) != 0;
    if (hdr && !m_hdrSupported) {
        // Output goes to HDR only while a game shows it: the menus and every
        // other game stay as they are on any display.
        QProcess::startDetached(QStringLiteral("gamescopectl"), {QStringLiteral("hdr_content_driven"), QStringLiteral("1")});
        setCardinal(m_root, m_hdrEnabled, {1u});
        qCInfo(lcGs) << "the display takes HDR: on for games that use it";
    }
    if (rate != m_refreshRate || list != m_refreshRates || hdr != m_hdrSupported || shown != m_resolution || sizes != m_resolutions) {
        m_resolution = shown;
        m_resolutions = sizes;
        m_hdrSupported = hdr;
        m_refreshRate = rate;
        m_refreshRates = list;
        emit displayChanged();
    }
}

void Gamescope::setRefreshRate(int hz) {
    if (!m_conn) return;
    if (hz != 0 && (hz < 24 || hz > 360)) return;
    const bool external = rootCardinal(m_displayIsExternal) != 0;
    // 0 lets the chosen rate apply on Home as well as in games; 1 restores Auto.
    setCardinal(m_root, m_dynamicRefreshGamePresence, {hz > 0 ? 0u : 1u});
    setCardinal(m_root, external ? m_dynamicRefreshExternal : m_dynamicRefresh, {quint32(hz)});
    qCInfo(lcGs) << "display refresh rate set to" << hz << "Hz (external:" << external << ")";
}

quint32 Gamescope::windowCardinal(xcb_window_t window, xcb_atom_t a) {
    if (!m_conn) return 0;
    auto *reply = xcb_get_property_reply(
        m_conn, xcb_get_property(m_conn, 0, window, a, XCB_ATOM_CARDINAL, 0, 1), nullptr);
    quint32 value = 0;
    if (reply && xcb_get_property_value_length(reply) >= 4)
        value = *static_cast<quint32 *>(xcb_get_property_value(reply));
    free(reply);
    return value;
}

QString Gamescope::windowName(xcb_window_t window) {
    for (auto [prop, type] : {std::pair{m_netWmName, m_utf8}, std::pair{xcb_atom_t(XCB_ATOM_WM_NAME), xcb_atom_t(XCB_ATOM_STRING)}}) {
        auto *reply = xcb_get_property_reply(
            m_conn, xcb_get_property(m_conn, 0, window, prop, type, 0, 256), nullptr);
        QString name;
        if (reply && xcb_get_property_value_length(reply) > 0)
            name = QString::fromUtf8(static_cast<const char *>(xcb_get_property_value(reply)),
                                     xcb_get_property_value_length(reply));
        free(reply);
        if (!name.isEmpty()) return name;
    }
    return {};
}

void Gamescope::updateShown() {
    bool shown = false;
    quint32 window = 0;
    if (m_conn && m_gameAppId && rootCardinal(m_focusedApp) == m_gameAppId) {
        shown = true;
        window = rootCardinal(m_focusedWindow);
        if (!m_quiet.isEmpty()) {
            const QString name = windowName(window);
            for (const auto &re : m_quiet)
                if (re.match(name).hasMatch()) { shown = false; break; }
        }
    }
    if (shown != m_gameShown) {
        m_gameShown = shown;
        if (shown) m_settleCap.start(); else m_settleCap.stop();
        emit gameShownChanged();
    }
    // A different window in front (or none): unsettled until it stays.
    if (!shown) {
        m_settle.stop();
        m_shownWindow = 0;
        setSettled(false);
    } else if (window != m_shownWindow) {
        m_shownWindow = window;
        setSettled(false);
        m_settle.start();
    }
}

void Gamescope::setSettled(bool v) {
    if (v == m_gameSettled) return;
    m_gameSettled = v;
    emit gameSettledChanged();
}

// The Valve Steam client's own windows (WM_CLASS "steam", including the
// steamwebhelper ones) are never a game's, even when they appear while one
// runs: the client maps its main window when it starts a game. Tagged as the
// game, gamescope showed the Steam desktop window instead of the launch screen
// while the game loaded (Clustertruck: ~30 s). Proton games are
// "steam_app_<id>", so they still count.
bool Gamescope::isSteamClient(xcb_window_t window) {
    auto *reply = xcb_get_property_reply(
        m_conn, xcb_get_property(m_conn, 0, window, XCB_ATOM_WM_CLASS, XCB_ATOM_STRING, 0, 64), nullptr);
    bool steam = false;
    if (reply && xcb_get_property_value_length(reply) > 0) {
        const QByteArray raw(static_cast<const char *>(xcb_get_property_value(reply)),
                             xcb_get_property_value_length(reply));
        for (const QByteArray &part : raw.split('\0'))
            if (part.compare("steam", Qt::CaseInsensitive) == 0
                || part.compare("steamwebhelper", Qt::CaseInsensitive) == 0) steam = true;
    }
    free(reply);
    return steam;
}

// A native game can map its window before the shell hears that it started
// (RELIVE, UAT 2026-12-21: mapped at +0.6 s, the shell busy for 4 s). Its
// MapNotify came while no game was set, so it was never tagged, never
// "shown", and the launch cover stayed over the game. On setGame, take the
// windows already up that are nobody's yet: not ours, not the Steam client's,
// not tagged (a window tagged for another app is not this game's).
void Gamescope::adoptMappedWindows() {
    if (!m_conn || !m_gameAppId) return;
    auto *tree = xcb_query_tree_reply(m_conn, xcb_query_tree(m_conn, m_root), nullptr);
    if (!tree) return;
    const xcb_window_t *children = xcb_query_tree_children(tree);
    const int count = xcb_query_tree_children_length(tree);
    const bool steamClientRuns = m_gameAppId == kSteamClientAppId;
    for (int i = 0; i < count; ++i) {
        const xcb_window_t win = children[i];
        if (m_ours.contains(win) || windowCardinal(win, m_steamGame) != 0) continue;
        auto *attrs = xcb_get_window_attributes_reply(m_conn, xcb_get_window_attributes(m_conn, win), nullptr);
        const bool viewable = attrs && attrs->map_state == XCB_MAP_STATE_VIEWABLE;
        const bool overrideRedirect = attrs && attrs->override_redirect;
        free(attrs);
        if (!viewable || (!steamClientRuns && isSteamClient(win))) continue;
        tag(win, m_gameAppId);
        if (!overrideRedirect) {
            m_gameWindows.removeAll(win);
            m_gameWindows.append(win);
        }
        qCInfo(lcGs) << "adopted window" << Qt::hex << win << "already mapped for" << m_game;
    }
    free(tree);
    xcb_flush(m_conn);
}

void Gamescope::tag(xcb_window_t window, quint32 appId) {
    setCardinal(window, m_steamGame, {appId});
}

void Gamescope::readEvents() {
    while (xcb_generic_event_t *event = xcb_poll_for_event(m_conn)) {
        const uint8_t type = event->response_type & 0x7f;
        if (type == XCB_MAP_NOTIFY) {
            const auto *map = reinterpret_cast<xcb_map_notify_event_t *>(event);
            // Only one game runs at a time, so any window that is not ours and
            // appears while it runs is the game's (launchers, Wine, Flatpak
            // sandboxes all included, whatever their PID namespace).
            // (The Steam client's windows are the "game" only when the client
            // itself was launched: its sign-in. Steam tags them 769 itself;
            // tagging them too made the two fight, and the sign-in window
            // stayed hidden behind the launch screen.)
            const bool steamClientRuns = m_gameAppId == kSteamClientAppId;
            if (m_gameAppId && !m_ours.contains(map->window)
                && (steamClientRuns || !isSteamClient(map->window))) {
                tag(map->window, m_gameAppId);
                if (!map->override_redirect) {
                    m_gameWindows.removeAll(map->window);
                    m_gameWindows.append(map->window);
                }
            }
        }
        if (type == XCB_PROPERTY_NOTIFY) {
            const auto *prop = reinterpret_cast<xcb_property_notify_event_t *>(event);
            if (prop->window == m_root) {
                if (prop->atom == m_focusedApp || prop->atom == m_focusedWindow)
                    updateShown();
                if (prop->atom == m_supportsHdr || prop->atom == m_refreshFeedback || prop->atom == m_displayIsExternal
                    || prop->atom == m_modeListExternal || prop->atom == m_modeListInternal)
                    updateDisplay();
            }
        }
        if (type == XCB_UNMAP_NOTIFY || type == XCB_DESTROY_NOTIFY) {
            const xcb_window_t win = type == XCB_UNMAP_NOTIFY
                ? reinterpret_cast<xcb_unmap_notify_event_t *>(event)->window
                : reinterpret_cast<xcb_destroy_notify_event_t *>(event)->window;
            if (m_gameWindows.removeAll(win) > 0 && m_gameInFront && m_gameAppId && !m_gameWindows.isEmpty()) {
                // Closing a modal/child dialog (e.g. Eden's controller applet)
                // can leave the remaining main game window unfocused under gamescope.
                xcb_set_input_focus(m_conn, XCB_INPUT_FOCUS_POINTER_ROOT, m_gameWindows.last(), XCB_CURRENT_TIME);
                xcb_flush(m_conn);
                showGame();
            }
        }
        free(event);
    }
    if (xcb_connection_has_error(m_conn)) {
        qCWarning(lcGs) << "X connection lost";
        m_notifier->setEnabled(false);
    }
}

bool Gamescope::pointerBounds(int &x, int &y, int &w, int &h) {
    // Use the actual focused window (a launcher may have multiple dialogs).
    // Fall back to its newest mapped top-level window during a focus change.
    if (m_shownWindow && m_gameWindows.removeAll(m_shownWindow))
        m_gameWindows.append(m_shownWindow);
    while (!m_gameWindows.isEmpty()) {
        const xcb_window_t win = m_gameWindows.last();
        auto *geo = xcb_get_geometry_reply(m_conn, xcb_get_geometry(m_conn, win), nullptr);
        auto *pos = geo ? xcb_translate_coordinates_reply(
                              m_conn, xcb_translate_coordinates(m_conn, win, m_root, 0, 0), nullptr)
                        : nullptr;
        if (geo && pos && geo->width > 1 && geo->height > 1) {
            x = pos->dst_x; y = pos->dst_y; w = geo->width; h = geo->height;
            free(geo); free(pos);
            return true;
        }
        free(geo); free(pos);
        m_gameWindows.removeLast();   // gone
    }
    return false;
}

void Gamescope::fakeMotion(int dx, int dy, bool relative) {
    if (!m_conn || (!dx && !dy)) return;
    int x, y, w, h;
    if (relative || !m_gameAppId || !pointerBounds(x, y, w, h)) {
        // detail 1: relative motion (needed for 3D camera / mouse-look and when no window bounds).
        xcb_test_fake_input(m_conn, XCB_MOTION_NOTIFY, 1, XCB_CURRENT_TIME, XCB_NONE, int16_t(dx), int16_t(dy), 0);
        xcb_flush(m_conn);
        return;
    }
    // Gamescope scales the game's window to the screen, but X input is in the
    // window's own size: move in screen-sized steps scaled to the window, and
    // never leave it (outside it, clicks would land on the console behind).
    auto *ptr = xcb_query_pointer_reply(m_conn, xcb_query_pointer(m_conn, m_root), nullptr);
    if (!ptr) return;
    const double scale = double(w) / 1920.0;
    m_restX += dx * scale;
    m_restY += dy * scale;
    const int stepX = int(m_restX), stepY = int(m_restY);
    m_restX -= stepX;
    m_restY -= stepY;
    const int nx = qBound(x, ptr->root_x + stepX, x + w - 1);
    const int ny = qBound(y, ptr->root_y + stepY, y + h - 1);
    free(ptr);
    // detail 0: absolute. Gamescope places absolute positions relative to the
    // focused window, so send them in its coordinates.
    xcb_test_fake_input(m_conn, XCB_MOTION_NOTIFY, 0, XCB_CURRENT_TIME, m_root,
                        int16_t(nx - x), int16_t(ny - y), 0);
    xcb_flush(m_conn);
}

void Gamescope::fakeButton(int button, bool down) {
    if (!m_conn) return;
    xcb_test_fake_input(m_conn, down ? XCB_BUTTON_PRESS : XCB_BUTTON_RELEASE, uint8_t(button),
                        XCB_CURRENT_TIME, XCB_NONE, 0, 0, 0);
    xcb_flush(m_conn);
}

void Gamescope::fakeKey(quint32 keysym, bool down) {
    if (!m_conn) return;
    if (!m_keysyms) m_keysyms = xcb_key_symbols_alloc(m_conn);
    xcb_keycode_t *codes = xcb_key_symbols_get_keycode(m_keysyms, keysym);
    if (!codes) return;
    const xcb_keycode_t code = codes[0];
    free(codes);
    if (code == XCB_NO_SYMBOL) return;
    xcb_test_fake_input(m_conn, down ? XCB_KEY_PRESS : XCB_KEY_RELEASE, code, XCB_CURRENT_TIME,
                        XCB_NONE, 0, 0, 0);
    xcb_flush(m_conn);
}

bool Gamescope::shellFocused() {
    if (!m_conn) return true;
    const quint32 app = rootCardinal(m_focusedApp);
    return app == 0 || app == kHomeAppId;
}

void Gamescope::fakeTapKey(quint32 keysym) {
    if (!m_conn) return;
    // Never type into the shell itself: Return comes back as A (the Home
    // keyboard's Done pressed itself forever) and a late one lands on a tile.
    if (shellFocused()) {
        qCInfo(lcGs) << "typed key dropped: the shell has the X focus";
        return;
    }
    if (!m_keysyms) m_keysyms = xcb_key_symbols_alloc(m_conn);
    xcb_keycode_t *codes = xcb_key_symbols_get_keycode(m_keysyms, keysym);
    if (!codes) return;
    xcb_keycode_t code = XCB_NO_SYMBOL;
    bool needShift = false;
    for (int i = 0; codes[i] != XCB_NO_SYMBOL; ++i) {
        const xcb_keycode_t c = codes[i];
        if (xcb_key_symbols_get_keysym(m_keysyms, c, 0) == keysym) {
            code = c;
            needShift = false;
            break;
        }
        if (code == XCB_NO_SYMBOL && xcb_key_symbols_get_keysym(m_keysyms, c, 1) == keysym) {
            code = c;
            needShift = true;
        }
    }
    if (code == XCB_NO_SYMBOL) code = codes[0];
    free(codes);
    if (code == XCB_NO_SYMBOL) return;

    xcb_keycode_t shiftCode = XCB_NO_SYMBOL;
    if (needShift) {
        xcb_keycode_t *sc = xcb_key_symbols_get_keycode(m_keysyms, 0xffe1 /* XK_Shift_L */);
        if (sc) {
            shiftCode = sc[0];
            free(sc);
        }
    }
    if (needShift && shiftCode != XCB_NO_SYMBOL) {
        xcb_test_fake_input(m_conn, XCB_KEY_PRESS, shiftCode, XCB_CURRENT_TIME, XCB_NONE, 0, 0, 0);
        xcb_flush(m_conn);
    }
    xcb_test_fake_input(m_conn, XCB_KEY_PRESS, code, XCB_CURRENT_TIME, XCB_NONE, 0, 0, 0);
    xcb_flush(m_conn);
    xcb_test_fake_input(m_conn, XCB_KEY_RELEASE, code, XCB_CURRENT_TIME, XCB_NONE, 0, 0, 0);
    xcb_flush(m_conn);
    if (needShift && shiftCode != XCB_NO_SYMBOL) {
        xcb_test_fake_input(m_conn, XCB_KEY_RELEASE, shiftCode, XCB_CURRENT_TIME, XCB_NONE, 0, 0, 0);
        xcb_flush(m_conn);
    }
}

void Gamescope::fakeText(const QString &text) {
    if (!m_conn || text.isEmpty()) return;
    for (const QChar ch : text) {
        const ushort u = ch.unicode();
        if (u >= 0x20 && u <= 0x7e) {
            fakeTapKey(quint32(u));
        } else if (u == '\n' || u == '\r') {
            fakeTapKey(0xff0d);   // XK_Return
        } else if (u == '\t') {
            fakeTapKey(0xff09);   // XK_Tab
        }
    }
}
