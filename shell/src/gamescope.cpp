#include "gamescope.h"

#include <QLoggingCategory>
#include <QQuickWindow>
#include <QSocketNotifier>
#include <cstdlib>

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
    m_baseLayer = atom("GAMESCOPECTRL_BASELAYER_APPID");
    m_opacity = atom("_NET_WM_WINDOW_OPACITY");

    // Hear about every new top-level window so game windows can be tagged.
    const uint32_t mask = XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY;
    xcb_change_window_attributes(m_conn, m_root, XCB_CW_EVENT_MASK, &mask);
    xcb_flush(m_conn);
    m_notifier = new QSocketNotifier(xcb_get_file_descriptor(m_conn), QSocketNotifier::Read, this);
    connect(m_notifier, &QSocketNotifier::activated, this, &Gamescope::readEvents);
    updateBaseLayer();
}

Gamescope::~Gamescope() {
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

void Gamescope::setOverlayShown(QQuickWindow *window, bool shown) {
    if (!m_conn || !window) return;
    setCardinal(xcb_window_t(window->winId()), m_opacity, {shown ? 0xffffffffu : 0u});
}

void Gamescope::setGame(const QString &id) {
    if (id == m_game) return;
    m_game = id;
    m_gameAppId = id.isEmpty() ? 0 : appIdFor(id);
    if (m_gameHasWindow) {
        m_gameHasWindow = false;
        emit gameHasWindowChanged();
    }
    if (id.isEmpty()) m_gameInFront = false;
    updateBaseLayer();
    emit gameChanged();
    emit gameInFrontChanged();
}

void Gamescope::setGameInFront(bool v) {
    if (v == m_gameInFront) return;
    m_gameInFront = v;
    updateBaseLayer();
    emit gameInFrontChanged();
}

void Gamescope::updateBaseLayer() {
    if (!m_conn) return;
    if (m_gameAppId && m_gameInFront)
        setCardinal(m_root, m_baseLayer, {m_gameAppId, kHomeAppId});
    else
        setCardinal(m_root, m_baseLayer, {kHomeAppId});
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
            if (m_gameAppId && !m_ours.contains(map->window)) {
                tag(map->window, m_gameAppId);
                if (!m_gameHasWindow && !map->override_redirect) {
                    m_gameHasWindow = true;
                    emit gameHasWindowChanged();
                }
            }
        }
        free(event);
    }
    if (xcb_connection_has_error(m_conn)) {
        qCWarning(lcGs) << "X connection lost";
        m_notifier->setEnabled(false);
    }
}
