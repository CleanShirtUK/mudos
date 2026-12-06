#pragma once

#include <QObject>
#include <QPointer>
#include <QQmlEngine>
#include <QSet>
#include <xcb/xcb.h>

struct _XCBKeySymbols;

class QQuickWindow;
class QSocketNotifier;

// Talks to gamescope (run with -e) through X11 window properties:
//   STEAM_GAME                     which "app" a window belongs to
//   STEAM_OVERLAY                  marks our Guide window as the overlay layer
//   GAMESCOPECTRL_BASELAYER_APPID  which app gamescope should put in front
// Uses its own XCB connection so it never disturbs Qt's.
class Gamescope : public QObject {
    Q_OBJECT
    QML_ELEMENT
    QML_SINGLETON
    Q_PROPERTY(bool available READ available CONSTANT)
    Q_PROPERTY(QString game READ game WRITE setGame NOTIFY gameChanged)        // running game id or ""
    Q_PROPERTY(bool gameInFront READ gameInFront WRITE setGameInFront NOTIFY gameInFrontChanged)
    Q_PROPERTY(bool gameHasWindow READ gameHasWindow NOTIFY gameHasWindowChanged)

public:
    // Not 769: that is the id Valve's Steam client puts on its own windows,
    // and gamescope would then show Steam's window as the console's home
    // whenever a headless Steam backend opens one.
    static constexpr quint32 kHomeAppId = 0x6d756400;   // "mud\0"

    // No default argument: a default-constructible singleton would be
    // instantiated a second time by QML instead of going through create().
    explicit Gamescope(QObject *parent);
    static Gamescope *create(QQmlEngine *, QJSEngine *);
    ~Gamescope() override;

    bool available() const { return m_conn != nullptr; }
    QString game() const { return m_game; }
    void setGame(const QString &id);
    bool gameInFront() const { return m_gameInFront; }
    void setGameInFront(bool v);
    bool gameHasWindow() const { return m_gameHasWindow; }

    Q_INVOKABLE void registerHome(QQuickWindow *window);
    Q_INVOKABLE void registerOverlay(QQuickWindow *window);
    // Gamescope keeps painting an overlay's last frame after it unmaps, so the
    // overlay stays mapped and is shown/hidden through its opacity (as Steam does).
    Q_INVOKABLE void setOverlayShown(QQuickWindow *window, bool shown);

public slots:
    // Synthetic pointer and keyboard input for the game in front (controller
    // "mouse mode"), injected through XTest on gamescope's X server.
    void fakeMotion(int dx, int dy);
    void fakeButton(int button, bool down);   // X buttons: 1 left, 3 right, 4-7 wheel
    void fakeKey(quint32 keysym, bool down);

signals:
    void gameChanged();
    void gameInFrontChanged();
    void gameHasWindowChanged();

private:
    void readEvents();
    void tag(xcb_window_t window, quint32 appId);
    void setCardinal(xcb_window_t window, xcb_atom_t atom, const QList<quint32> &values);
    void updateBaseLayer();
    xcb_atom_t atom(const char *name);
    static quint32 appIdFor(const QString &gameId);

    xcb_connection_t *m_conn = nullptr;
    xcb_window_t m_root = 0;
    QSocketNotifier *m_notifier = nullptr;
    _XCBKeySymbols *m_keysyms = nullptr;
    xcb_atom_t m_steamGame = 0, m_steamOverlay = 0, m_baseLayer = 0, m_opacity = 0;
    QSet<xcb_window_t> m_ours;
    QString m_game;
    quint32 m_gameAppId = 0;
    bool m_gameInFront = false;
    bool m_gameHasWindow = false;
    // The game's top-level windows, newest last: the controller pointer stays
    // inside the newest (gamescope scales it to the screen, X does not).
    QList<xcb_window_t> m_gameWindows;
    double m_restX = 0, m_restY = 0;   // sub-pixel motion carried over
    bool pointerBounds(int &x, int &y, int &w, int &h);
};
