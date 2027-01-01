#pragma once

#include <QObject>
#include <QPointer>
#include <QQmlEngine>
#include <QRegularExpression>
#include <QStringList>
#include <QTimer>
#include <QSet>
#include <QSize>
#include <QVariantList>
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
    // Gamescope is showing the game itself (its window, or a question for the
    // player): not the console, and not one of quietWindows.
    Q_PROPERTY(bool gameShown READ gameShown NOTIFY gameShownChanged)
    // Shown, and the same window in front for a moment (F21): launchers,
    // setup and splash windows that come and go before the game's own are
    // covered, and the cover lifts once the window has settled.
    Q_PROPERTY(bool gameSettled READ gameSettled NOTIFY gameSettledChanged)
    // Title patterns of the game's windows that need nothing from the player
    // (answered by the console, progress boxes): they never count as shown.
    Q_PROPERTY(QStringList quietWindows READ quietWindows WRITE setQuietWindows NOTIFY quietWindowsChanged)
    // Display refresh rate (Hz) reported by gamescope and selectable modes.
    Q_PROPERTY(int refreshRate READ refreshRate NOTIFY displayChanged)
    Q_PROPERTY(QVariantList refreshRates READ refreshRates NOTIFY displayChanged)
    // What the display shows now ("1920x1080"), and what it can be set to, the
    // largest first. gamescope takes another only on an external display (a
    // handheld's own has the one), and only from a session that says where the
    // choices are kept (GAMESCOPE_MODE_SAVE_FILE, mudos-session).
    Q_PROPERTY(QString resolution READ resolution NOTIFY displayChanged)
    Q_PROPERTY(QStringList resolutions READ resolutions NOTIFY displayChanged)
    Q_PROPERTY(bool hdrSupported READ hdrSupported NOTIFY displayChanged)      // the connected display takes HDR

public:
    // Not 769: that is the id Valve's Steam client puts on its own windows,
    // and gamescope would then show Steam's window as the console's home
    // whenever a headless Steam backend opens one.
    static constexpr quint32 kHomeAppId = 0x6d756400;   // "mud\0"
    // The Valve Steam client tags its own windows STEAM_GAME 769. When the
    // client itself is what runs (its sign-in, "system:steam-client"), that is
    // the id gamescope must show.
    static constexpr quint32 kSteamClientAppId = 769;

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
    bool gameShown() const { return m_gameShown; }
    bool gameSettled() const { return m_gameSettled; }
    QStringList quietWindows() const { return m_quietPatterns; }
    void setQuietWindows(const QStringList &patterns);
    int refreshRate() const { return m_refreshRate; }
    QVariantList refreshRates() const { return m_refreshRates; }
    bool hdrSupported() const { return m_hdrSupported; }

    QString resolution() const { return m_resolution; }
    QStringList resolutions() const { return m_resolutions; }
    Q_INVOKABLE void setRefreshRate(int hz);
    // Answers with resolutionSet: whether the display shows it.
    Q_INVOKABLE void setResolution(const QString &size);
    Q_INVOKABLE void keepResolution();       // it is good: see saveMode

    Q_INVOKABLE void registerHome(QQuickWindow *window);
    Q_INVOKABLE void registerOverlay(QQuickWindow *window);
    // A window gamescope draws over everything, games included, that never
    // takes input (as performance overlays are): notices during a game.
    Q_INVOKABLE void registerNotifier(QQuickWindow *window);
    // Gamescope keeps painting an overlay's last frame after it unmaps, so the
    // overlay stays mapped and is shown/hidden through its opacity (as Steam does).
    Q_INVOKABLE void setOverlayShown(QQuickWindow *window, bool shown);
    Q_INVOKABLE void showGame();

public slots:
    // Synthetic pointer and keyboard input for the game in front (Gamepad Mode
    // KB/M emulation & custom profiles), injected through XTest on gamescope's X server.
    void fakeMotion(int dx, int dy, bool relative = false);
    void fakeButton(int button, bool down);   // X buttons: 1 left, 3 right, 4-7 wheel
    void fakeKey(quint32 keysym, bool down);
    void fakeTapKey(quint32 keysym);
    void fakeText(const QString &text);
    // The X focus is the shell itself (Home), not a game or client window:
    // typed keys would come back to the shell as gamepad keys (v1 review P1-5).
    bool shellFocused();

signals:
    void gameChanged();
    void gameInFrontChanged();
    void gameShownChanged();
    void gameSettledChanged();
    void quietWindowsChanged();
    void displayChanged();
    void resolutionSet(const QString &size, bool ok);

private:
    void readEvents();
    void tag(xcb_window_t window, quint32 appId);
    void adoptMappedWindows();
    bool isSteamClient(xcb_window_t window);
    void setCardinal(xcb_window_t window, xcb_atom_t atom, const QList<quint32> &values);
    void updateBaseLayer();
    void updateShown();
    void updateDisplay();
    QString windowName(xcb_window_t window);
    QString rootString(xcb_atom_t atom);
    quint32 rootCardinal(xcb_atom_t atom);
    quint32 windowCardinal(xcb_window_t window, xcb_atom_t atom);
    xcb_atom_t atom(const char *name);
    static quint32 appIdFor(const QString &gameId);

    xcb_connection_t *m_conn = nullptr;
    xcb_window_t m_root = 0;
    QSocketNotifier *m_notifier = nullptr;
    _XCBKeySymbols *m_keysyms = nullptr;
    xcb_atom_t m_steamGame = 0, m_steamOverlay = 0, m_baseLayer = 0, m_opacity = 0;
    xcb_atom_t m_externalOverlay = 0;
    xcb_atom_t m_focusedApp = 0, m_focusedWindow = 0, m_netWmName = 0, m_utf8 = 0;
    xcb_atom_t m_refreshFeedback = 0, m_displayIsExternal = 0;
    xcb_atom_t m_modeListExternal = 0, m_modeListInternal = 0;
    xcb_atom_t m_dynamicRefresh = 0, m_dynamicRefreshExternal = 0;
    xcb_atom_t m_dynamicRefreshGamePresence = 0;
    xcb_atom_t m_supportsHdr = 0, m_hdrEnabled = 0;
    bool m_hdrSupported = false;
    xcb_atom_t m_modeNudge = 0, m_xwaylandMode = 0;
    QString m_resolution, m_wanted;
    QStringList m_resolutions;
    QSize m_ownSize;              // what the menus and games were drawn at to begin with
    bool m_resized = false;
    void saveMode(const QString &size, const QByteArray &info);
    void drawAt(const QSize &size);
    void checkResolution(int tries);
    int m_refreshRate = 0;
    QVariantList m_refreshRates;
    QSet<xcb_window_t> m_ours;
    QString m_game;
    quint32 m_gameAppId = 0;
    bool m_gameInFront = false;
    bool m_gameShown = false;
    bool m_gameSettled = false;
    quint32 m_shownWindow = 0;     // the focused window when last looked at
    QTimer m_settle;
    QTimer m_settleCap;            // shown this long: settled, whatever comes and goes
    void setSettled(bool v);
    QStringList m_quietPatterns;
    QList<QRegularExpression> m_quiet;
    // The game's top-level windows, newest last: the controller pointer stays
    // inside the newest (gamescope scales it to the screen, X does not).
    QList<xcb_window_t> m_gameWindows;
    double m_restX = 0, m_restY = 0;   // sub-pixel motion carried over
    bool pointerBounds(int &x, int &y, int &w, int &h);
};
