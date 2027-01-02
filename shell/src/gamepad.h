#pragma once

#include <QElapsedTimer>
#include <QHash>
#include <QObject>
#include <QPointer>
#include <QQmlEngine>
#include <QQuickItem>
#include <QQuickWindow>
#include <QSet>
#include <QThread>
#include <QTimer>
#include <QVariantMap>

// Reads every connected controller through SDL3 and turns it into UI input.
//
// Buttons become key events delivered along the Qt Quick focus chain of the
// target window, so ordinary QML Keys handlers, KeyNavigation and the web view
// work unchanged. Delivery does not depend on X input focus, which gamescope
// gives to the game while one is running.
//
// While `passthrough` is set (a game is in front), only the Guide button is
// acted on; everything else belongs to the game.
class Gamepad : public QObject {
    Q_OBJECT
    QML_ELEMENT
    QML_SINGLETON
    Q_PROPERTY(bool passthrough READ passthrough WRITE setPassthrough NOTIFY passthroughChanged)
    Q_PROPERTY(QQuickWindow *target READ target WRITE setTarget NOTIFY targetChanged)
    // When set and visible, sees every press before the focus chain (used by
    // the sign-in web view and the on-screen keyboard to claim buttons), unless
    // a dialog over its page (the item it is in) has the focus.
    Q_PROPERTY(QQuickItem *interceptor READ interceptor WRITE setInterceptor NOTIFY interceptorChanged)
    Q_PROPERTY(QString style READ style NOTIFY styleChanged)  // xbox | playstation | nintendo
    // The last input came from a real keyboard (or a mouse, with no controller
    // connected): hints name its keys.
    Q_PROPERTY(bool keyboard READ keyboard NOTIFY keyboardChanged)
    Q_PROPERTY(QVariantList controllers READ controllers NOTIFY controllersChanged)
    Q_PROPERTY(bool ready READ ready NOTIFY readyChanged)
    // The display is off for idleness: the press that wakes it does nothing
    // else (an unseen A would start whatever is focused).
    Q_PROPERTY(bool blanked MEMBER m_blanked NOTIFY blankedChanged)
    // While a game is in front, active Gamepad Mode profile (mode: "gamepad" | "kbm",
    // leftStick, rightStick, relativeMouse, mouseSpeed, bindings).
    Q_PROPERTY(bool mouseMode READ mouseMode WRITE setMouseMode NOTIFY mouseModeChanged)
    Q_PROPERTY(QVariantMap profile READ profile WRITE setProfile NOTIFY profileChanged)
    // A pointer inside one of our own items (the sign-in web view): the left
    // stick moves it, pointerClick() clicks, the right stick scrolls. Real
    // mouse events, so pages see an ordinary mouse. Position is in item
    // coordinates.
    Q_PROPERTY(QQuickItem *pointerItem READ pointerItem WRITE setPointerItem NOTIFY pointerItemChanged)
    Q_PROPERTY(QPointF pointerPos READ pointerPos NOTIFY pointerPosChanged)
    // When true in item-pointer mode (web browsing), matches BUILTIN_KBM:
    // right stick moves the cursor and left stick scrolls.
    Q_PROPERTY(bool pointerKbmMode READ pointerKbmMode WRITE setPointerKbmMode NOTIFY pointerKbmModeChanged)

public:
    // Key codes QML sees. Face/shoulder buttons use F13+ so they never clash
    // with a real keyboard.
    enum Key {
        KeyA = Qt::Key_Return, KeyB = Qt::Key_Escape, KeyX = Qt::Key_F13, KeyY = Qt::Key_F14,
        KeyLB = Qt::Key_F15, KeyRB = Qt::Key_F16, KeyLT = Qt::Key_F17, KeyRT = Qt::Key_F18,
        KeyStart = Qt::Key_F19, KeySelect = Qt::Key_F20, KeyR3 = Qt::Key_F21,
    };
    Q_ENUM(Key)

    // No default argument: a default-constructible singleton would be
    // instantiated a second time by QML instead of going through create().
    explicit Gamepad(QObject *parent);
    static Gamepad *create(QQmlEngine *, QJSEngine *);
    ~Gamepad() override;

    bool passthrough() const { return m_passthrough; }
    void setPassthrough(bool v);
    QQuickWindow *target() const { return m_target; }
    void setTarget(QQuickWindow *w);
    Q_INVOKABLE void focusTarget();
    QQuickItem *interceptor() const { return m_interceptor; }
    void setInterceptor(QQuickItem *item);
    Q_INVOKABLE void registerKeyboard(QQuickItem *item);
    Q_INVOKABLE void unregisterKeyboard(QQuickItem *item);
    Q_INVOKABLE void syncKeyboard();
    // Close every visible on-screen keyboard of the target window, as B
    // would (each emits closed()): Quick Settings, the power menu and
    // dialogs take the controller (P2-29).
    Q_INVOKABLE void closeKeyboards();
    QString style() const { return m_style; }
    QVariantList controllers() const { return m_controllers; }
    bool ready() const { return m_ready; }
    bool keyboard() const { return m_keyboard; }
    // Every event of the app, before its receiver: a real keyboard's keys
    // become the buttons of Buttons.qml. True: dealt with here.
    bool deskInput(QObject *receiver, QEvent *event);
    bool mouseMode() const { return m_mouseMode; }
    void setMouseMode(bool v);
    QVariantMap profile() const { return m_profile; }
    void setProfile(const QVariantMap &p);

    QQuickItem *pointerItem() const { return m_pointerItem; }
    void setPointerItem(QQuickItem *item);
    QPointF pointerPos() const { return m_pointerPos; }
    bool pointerKbmMode() const { return m_pointerKbmMode; }
    void setPointerKbmMode(bool v);
    Q_INVOKABLE void pointerClick();
    Q_INVOKABLE void pointerRightClick();
    Q_INVOKABLE void pointerMiddleClick();

    // Shakes one controller (its `id` in controllers), and only that one.
    // `rumbled` says whether it could: a controller without motors, or one
    // that has gone, could not.
    Q_INVOKABLE void rumble(int id, int durationMs);
    // Presses these together on the pad the game sees, and lets go (an
    // emulator's own menu, from the Guide): "select", "start"… Names as the
    // input engine's. False without the engine: the game reads the pad itself.
    Q_INVOKABLE bool tapGame(const QStringList &buttons, int durationMs = 150);
    // A press and release, as the pad sends them (previews: MUDOS_PREVIEW_SEQ "keys").
    Q_INVOKABLE void tap(int key) { sendKey(key, true, false); sendKey(key, false, false); }

signals:
    void passthroughChanged();
    void targetChanged();
    void interceptorChanged();
    void styleChanged();
    void keyboardChanged();
    void controllersChanged();
    void readyChanged();
    void blankedChanged();
    void guidePressed();
    void guideHeld();       // ~0.8 s hold: quick power menu
    void guideKeyboardRequested();   // Guide + X: toggle on-screen keyboard anywhere
    void anyInput();        // for idle/dim tracking
    void rumbled(int id, bool ok);
    void mouseModeChanged();
    void profileChanged();
    void pointerItemChanged();
    void pointerPosChanged();
    void pointerKbmModeChanged();
    // Gamepad Mode (KB/M emulation & custom profiles) output -> Gamescope XTest.
    void pointerMotion(int dx, int dy, bool relative);
    void pointerButton(int button, bool down);
    void pointerKey(quint32 keysym, bool down);
    // Steam Deck / DualSense trackpad integration (#28)
    void touchpadPointerUsed();
    void touchpadClicked();
    // A handheld's own volume or mute key (the input engine passes them on
    // in every mode): "volume_up", "volume_down" or "mute".
    void volumeKey(const QString &key, bool down);
    // A touch or radial menu of the game's layout: {source, open, kind, rows,
    // cols, count, labels, at} (inputd's layout.rs). Drawn over the game.
    void engineMenu(const QVariantMap &menu);

private slots:
    void onButton(int button, bool pressed, const QString &style);
    void onGuideLost();
    void onTouchpad(int touchpad, int kind, float dx, float dy);
    void onControllers(const QVariantList &list);
    void onWorkerReady();
    void onRepeat();
    void onPointerTick();

private:
    void sendLayout();
    void sendKey(int key, bool pressed, bool autoRepeat);
    void setKeyboard(bool v);
    void press(int key);
    void release(int key);
    void mouseButton(int button, bool pressed);
    void emitAction(const QString &action, bool pressed);
    void emitTrackedKey(quint32 keysym, bool down);
    void emitTrackedButton(int button, bool down);
    void releaseAllVirtual();
    void startQuickPointer();
    void endQuickPointer();
    void updatePointerTimer();
    bool itemPointer() const;
    QQuickItem *activeKeyboard() const;
    bool covered(const QQuickItem *page) const;
    bool webCovered() const;        // the interceptor's page (a web sign-in)
    void sendMouse(QEvent::Type type, Qt::MouseButtons state, Qt::MouseButton button);

    QThread m_thread;
    QObject *m_worker = nullptr;
    bool m_passthrough = false;
    QPointer<QQuickWindow> m_target;
    QMetaObject::Connection m_focusWatch;
    QPointer<QQuickItem> m_interceptor;
    QList<QPointer<QQuickItem>> m_keyboards;
    QString m_style = QStringLiteral("xbox");
    QVariantList m_controllers;
    bool m_ready = false;
    bool m_keyboard = false;
    QTimer m_repeat;
    int m_repeatKey = 0;
    QTimer m_guideHold;
    bool m_guideDown = false;
    bool m_guideHeldFired = false;
    bool m_blanked = false;
    QSet<int> m_wakePresses;    // pressed to wake the display: their release too is swallowed
    bool m_swallowXRelease = false;
    bool m_mouseMode = false;
    QVariantMap m_profile;
    // Guide + right stick in a game (F1): the profile and mode it replaced.
    bool m_quickPointer = false;
    QVariantMap m_savedProfile;
    bool m_savedMouseMode = false;
    QSet<quint32> m_heldKeys;
    QSet<int> m_heldButtons;
    QTimer m_pointer;
    QElapsedTimer m_pointerClock;
    double m_accX = 0, m_accY = 0, m_accScroll = 0;
    QPointer<QQuickItem> m_pointerItem;
    QPointF m_pointerPos;
    bool m_pointerKbmMode = false;
};
