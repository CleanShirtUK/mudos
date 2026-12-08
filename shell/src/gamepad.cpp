#include "gamepad.h"

#include <QCoreApplication>
#include <QGuiApplication>
#include <qpa/qwindowsysteminterface.h>
#include <QKeyEvent>
#include <QLoggingCategory>
#include <QQuickItem>
#include <QQuickWindow>
#include <SDL3/SDL.h>
#include <algorithm>
#include <atomic>
#include <cmath>

Q_LOGGING_CATEGORY(lcPad, "mudos.gamepad")

namespace {
Gamepad *s_instance = nullptr;

// Virtual buttons for analogue inputs, after SDL's real button range.
constexpr int kTriggerLeft = 1000;
constexpr int kTriggerRight = 1001;
constexpr int kGuide = SDL_GAMEPAD_BUTTON_GUIDE;
// The left stick as a d-pad: own ids, so mouse mode can tell it from the real d-pad.
constexpr int kStickUp = 1002, kStickDown = 1003, kStickLeft = 1004, kStickRight = 1005;

// Latest stick positions of whichever controller moved last (mouse mode).
std::atomic_int s_stick[4];  // left x, left y, right x, right y

QString styleFor(SDL_Gamepad *pad) {
    switch (SDL_GetGamepadType(pad)) {
    case SDL_GAMEPAD_TYPE_PS3:
    case SDL_GAMEPAD_TYPE_PS4:
    case SDL_GAMEPAD_TYPE_PS5:
        return QStringLiteral("playstation");
    case SDL_GAMEPAD_TYPE_NINTENDO_SWITCH_PRO:
    case SDL_GAMEPAD_TYPE_NINTENDO_SWITCH_JOYCON_LEFT:
    case SDL_GAMEPAD_TYPE_NINTENDO_SWITCH_JOYCON_RIGHT:
    case SDL_GAMEPAD_TYPE_NINTENDO_SWITCH_JOYCON_PAIR:
        return QStringLiteral("nintendo");
    default:
        return QStringLiteral("xbox");
    }
}
}  // namespace

// Runs SDL on its own thread so the UI thread never waits on input.
// Analogue sticks and triggers are turned into digital presses here.
class SdlWorker : public QObject {
    Q_OBJECT
public:
    std::atomic_bool stop{false};
    std::atomic_int rumbleMs{0};

signals:
    void button(int button, bool pressed, const QString &style);
    void controllers(const QVariantList &list);

public slots:
    void run() {
        SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1");
        if (!SDL_Init(SDL_INIT_GAMEPAD)) {
            qCCritical(lcPad) << "SDL_Init failed:" << SDL_GetError();
            return;
        }
        // Pump explicitly: SDL_WaitEvent* without a video subsystem does not
        // reliably pump joystick input. 250 Hz while the player is pressing
        // things, 60 Hz when idle (first press <=16 ms), so an idle console
        // costs almost nothing.
        SDL_Event e;
        quint64 lastInput = 0;
        while (!stop) {
            if (int ms = rumbleMs.exchange(0); ms > 0) {
                for (auto [id, pad] : pads.asKeyValueRange())
                    SDL_RumbleGamepad(pad, 0x5000, 0x9000, ms);
            }
            SDL_PumpEvents();
            while (SDL_PollEvent(&e)) {
                handle(e);
                lastInput = SDL_GetTicks();
            }
            pollBattery();
            SDL_Delay(SDL_GetTicks() - lastInput < 3000 ? 4 : 16);
        }
        for (auto *pad : pads) SDL_CloseGamepad(pad);
        SDL_Quit();
    }

private:
    QHash<SDL_JoystickID, SDL_Gamepad *> pads;
    QHash<SDL_JoystickID, QHash<int, bool>> axisDown;  // virtual buttons held by axes
    QHash<SDL_JoystickID, int> lastBattery;
    quint64 lastBatteryPoll = 0;

    void handle(const SDL_Event &e) {
        switch (e.type) {
        case SDL_EVENT_GAMEPAD_ADDED:
            if (auto *pad = SDL_OpenGamepad(e.gdevice.which)) {
                pads.insert(e.gdevice.which, pad);
                qCInfo(lcPad) << "connected:" << SDL_GetGamepadName(pad);
                publish();
            }
            break;
        case SDL_EVENT_GAMEPAD_REMOVED:
            if (auto *pad = pads.take(e.gdevice.which)) {
                SDL_CloseGamepad(pad);
                axisDown.remove(e.gdevice.which);
                publish();
            }
            break;
        case SDL_EVENT_GAMEPAD_BUTTON_DOWN:
        case SDL_EVENT_GAMEPAD_BUTTON_UP:
            emit button(e.gbutton.button, e.gbutton.down, style(e.gbutton.which));
            break;
        case SDL_EVENT_GAMEPAD_AXIS_MOTION:
            axis(e.gaxis.which, e.gaxis.axis, e.gaxis.value);
            break;
        default:
            break;
        }
    }

    void axis(SDL_JoystickID id, int axis, int value) {
        auto &held = axisDown[id];
        auto set = [&](int vbutton, bool down) {
            if (held.value(vbutton) == down) return;
            held[vbutton] = down;
            emit button(vbutton, down, style(id));
        };
        // Hysteresis: press at 60 %, release below 35 %, so a resting stick never chatters.
        const auto engaged = [](int v, bool was) { return was ? std::abs(v) > 11500 : std::abs(v) > 19700; };
        switch (axis) {
        case SDL_GAMEPAD_AXIS_LEFTX:
            s_stick[0] = value;
            set(kStickLeft, value < 0 && engaged(value, held.value(kStickLeft)));
            set(kStickRight, value > 0 && engaged(value, held.value(kStickRight)));
            break;
        case SDL_GAMEPAD_AXIS_LEFTY:
            s_stick[1] = value;
            set(kStickUp, value < 0 && engaged(value, held.value(kStickUp)));
            set(kStickDown, value > 0 && engaged(value, held.value(kStickDown)));
            break;
        case SDL_GAMEPAD_AXIS_RIGHTX:
            s_stick[2] = value;
            break;
        case SDL_GAMEPAD_AXIS_RIGHTY:
            s_stick[3] = value;
            break;
        case SDL_GAMEPAD_AXIS_LEFT_TRIGGER:
            set(kTriggerLeft, engaged(value, held.value(kTriggerLeft)));
            break;
        case SDL_GAMEPAD_AXIS_RIGHT_TRIGGER:
            set(kTriggerRight, engaged(value, held.value(kTriggerRight)));
            break;
        }
    }

    QString style(SDL_JoystickID id) const {
        auto *pad = pads.value(id);
        return pad ? styleFor(pad) : QStringLiteral("xbox");
    }

    void pollBattery() {
        const quint64 now = SDL_GetTicks();
        if (now - lastBatteryPoll < 30000) return;
        lastBatteryPoll = now;
        bool changed = false;
        for (auto [id, pad] : pads.asKeyValueRange()) {
            int percent = -1;
            SDL_GetGamepadPowerInfo(pad, &percent);
            if (lastBattery.value(id, -2) != percent) {
                lastBattery[id] = percent;
                changed = true;
            }
        }
        if (changed) publish();
    }

    void publish() {
        QVariantList list;
        for (auto [id, pad] : pads.asKeyValueRange()) {
            int percent = -1;
            const SDL_PowerState power = SDL_GetGamepadPowerInfo(pad, &percent);
            list.append(QVariantMap{{"id", int(id)},
                                    {"name", QString::fromUtf8(SDL_GetGamepadName(pad))},
                                    {"style", styleFor(pad)},
                                    {"battery", percent},
                                    {"wired", power == SDL_POWERSTATE_NO_BATTERY || power == SDL_POWERSTATE_CHARGING
                                                  || power == SDL_POWERSTATE_CHARGED},
                                    {"player", SDL_GetGamepadPlayerIndex(pad)}});
        }
        emit controllers(list);
    }
};

Gamepad *Gamepad::create(QQmlEngine *, QJSEngine *) {
    QQmlEngine::setObjectOwnership(s_instance, QQmlEngine::CppOwnership);
    return s_instance;
}

Gamepad::Gamepad(QObject *parent) : QObject(parent) {
    s_instance = this;
    auto *worker = new SdlWorker;
    m_worker = worker;
    worker->moveToThread(&m_thread);
    connect(&m_thread, &QThread::started, worker, &SdlWorker::run);
    connect(&m_thread, &QThread::finished, worker, &QObject::deleteLater);
    connect(worker, &SdlWorker::button, this, &Gamepad::onButton, Qt::QueuedConnection);
    connect(worker, &SdlWorker::controllers, this, &Gamepad::onControllers, Qt::QueuedConnection);
    m_thread.setObjectName("sdl-gamepad");
    // A second shell previewing the UI beside the console's own must not
    // answer the console's controllers.
    if (!qEnvironmentVariableIsSet("MUDOS_NO_GAMEPAD")) m_thread.start();

    m_repeat.setTimerType(Qt::PreciseTimer);
    connect(&m_repeat, &QTimer::timeout, this, &Gamepad::onRepeat);

    m_pointer.setTimerType(Qt::PreciseTimer);
    m_pointer.setInterval(8);  // ~120 Hz pointer updates, only while mouse mode is live
    connect(&m_pointer, &QTimer::timeout, this, &Gamepad::onPointerTick);

    m_guideHold.setSingleShot(true);
    m_guideHold.setInterval(800);
    connect(&m_guideHold, &QTimer::timeout, this, [this] {
        m_guideHeldFired = true;
        emit guideHeld();
    });
}

Gamepad::~Gamepad() {
    static_cast<SdlWorker *>(m_worker)->stop = true;
    m_thread.quit();
    m_thread.wait(500);
}

void Gamepad::setPassthrough(bool v) {
    if (v == m_passthrough) return;
    m_passthrough = v;
    if (v && m_repeatKey) release(m_repeatKey);
    updatePointerTimer();
    emit passthroughChanged();
}

void Gamepad::setMouseMode(bool v) {
    if (v == m_mouseMode) return;
    m_mouseMode = v;
    updatePointerTimer();
    emit mouseModeChanged();
}

bool Gamepad::itemPointer() const {
    return m_pointerItem && !m_passthrough && m_pointerItem->window();
}

void Gamepad::setPointerItem(QQuickItem *item) {
    if (item == m_pointerItem) return;
    m_pointerItem = item;
    if (item) {
        m_pointerPos = QPointF(item->width() / 2, item->height() / 2);
        emit pointerPosChanged();
        sendMouse(QEvent::MouseMove, Qt::NoButton, Qt::NoButton);
    }
    updatePointerTimer();
    emit pointerItemChanged();
}

void Gamepad::sendMouse(QEvent::Type type, Qt::MouseButtons state, Qt::MouseButton button) {
    if (!itemPointer()) return;
    QQuickWindow *window = m_pointerItem->window();
    const QPointF local = m_pointerItem->mapToScene(m_pointerPos);
    QWindowSystemInterface::handleMouseEvent<QWindowSystemInterface::SynchronousDelivery>(
        window, local, window->mapToGlobal(local), state, button, type);
}

void Gamepad::pointerClick() {
    sendMouse(QEvent::MouseButtonPress, Qt::LeftButton, Qt::LeftButton);
    sendMouse(QEvent::MouseButtonRelease, Qt::NoButton, Qt::LeftButton);
}

void Gamepad::updatePointerTimer() {
    const bool live = (m_mouseMode && m_passthrough) || itemPointer();
    if (live && !m_pointer.isActive()) {
        m_accX = m_accY = m_accScroll = 0;
        m_pointerClock.start();
        m_pointer.start();
    } else if (!live && m_pointer.isActive()) {
        m_pointer.stop();
        for (int b : {1, 3}) emit pointerButton(b, false);   // never leave a button held
    }
}

namespace {
// Stick deflection (-32768..32767) to -1..1 with a dead zone and a curve that
// keeps small movements precise.
double shaped(int raw) {
    constexpr double dead = 7000, full = 32767;
    const double mag = std::abs(double(raw));
    if (mag <= dead) return 0;
    const double t = std::min(1.0, (mag - dead) / (full - dead));
    return std::copysign(t * t, double(raw));
}
}  // namespace

void Gamepad::onPointerTick() {
    const double dt = std::min(0.05, m_pointerClock.restart() / 1000.0);
    constexpr double pointerSpeed = 1400;  // px/s at full deflection
    constexpr double scrollSpeed = 14;     // wheel steps/s at full deflection
    m_accX += shaped(s_stick[0]) * pointerSpeed * dt;
    m_accY += shaped(s_stick[1]) * pointerSpeed * dt;
    const int dx = int(m_accX), dy = int(m_accY);
    m_accX -= dx;
    m_accY -= dy;
    if (itemPointer()) {
        // Our own pointer: scaled to the item (authored at 1920 wide).
        const double scale = m_pointerItem->window()->width() / 1920.0;
        if (dx || dy) {
            const QPointF p(std::clamp(m_pointerPos.x() + dx / scale, 0.0, m_pointerItem->width() - 1),
                            std::clamp(m_pointerPos.y() + dy / scale, 0.0, m_pointerItem->height() - 1));
            if (p != m_pointerPos) {
                m_pointerPos = p;
                emit pointerPosChanged();
                sendMouse(QEvent::MouseMove, Qt::NoButton, Qt::NoButton);
            }
            emit anyInput();
        }
        m_accScroll += shaped(s_stick[3]) * scrollSpeed * dt;
        while (std::abs(m_accScroll) >= 1) {
            QQuickWindow *window = m_pointerItem->window();
            const QPointF local = m_pointerItem->mapToScene(m_pointerPos);
            const int step = m_accScroll < 0 ? 120 : -120;
            QWindowSystemInterface::handleWheelEvent(window, local, window->mapToGlobal(local),
                                                     QPoint(0, step), QPoint(0, step));
            m_accScroll -= std::copysign(1.0, m_accScroll);
        }
        return;
    }
    if (dx || dy) {
        emit pointerMotion(dx, dy);
        emit anyInput();
    }
    m_accScroll += shaped(s_stick[3]) * scrollSpeed * dt;
    while (std::abs(m_accScroll) >= 1) {
        const int button = m_accScroll < 0 ? 4 : 5;   // up : down
        emit pointerButton(button, true);
        emit pointerButton(button, false);
        m_accScroll -= std::copysign(1.0, m_accScroll);
    }
}

// Mouse mode: A/RT left click, X/LT right click, B Escape, Y/Start Enter,
// d-pad arrows, RB Tab, LB Shift+Tab, Select Backspace.
void Gamepad::mouseButton(int button, bool pressed) {
    auto key = [&](quint32 keysym) { emit pointerKey(keysym, pressed); };
    switch (button) {
    case SDL_GAMEPAD_BUTTON_SOUTH: case kTriggerRight: emit pointerButton(1, pressed); break;
    case SDL_GAMEPAD_BUTTON_WEST: case kTriggerLeft: emit pointerButton(3, pressed); break;
    case SDL_GAMEPAD_BUTTON_EAST: key(0xff1b); break;                       // Escape
    case SDL_GAMEPAD_BUTTON_NORTH: case SDL_GAMEPAD_BUTTON_START: key(0xff0d); break;  // Return
    case SDL_GAMEPAD_BUTTON_BACK: key(0xff08); break;                       // BackSpace
    case SDL_GAMEPAD_BUTTON_DPAD_UP: key(0xff52); break;
    case SDL_GAMEPAD_BUTTON_DPAD_DOWN: key(0xff54); break;
    case SDL_GAMEPAD_BUTTON_DPAD_LEFT: key(0xff51); break;
    case SDL_GAMEPAD_BUTTON_DPAD_RIGHT: key(0xff53); break;
    case SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER: key(0xff09); break;             // Tab
    case SDL_GAMEPAD_BUTTON_LEFT_SHOULDER:                                  // Shift+Tab
        if (pressed) emit pointerKey(0xffe1, true);
        key(0xff09);
        if (!pressed) emit pointerKey(0xffe1, false);
        break;
    default: break;   // left stick moves the pointer, right stick scrolls
    }
}

void Gamepad::setTarget(QQuickWindow *w) {
    if (w != m_target) {
        if (m_repeatKey) release(m_repeatKey);
        m_target = w;
        emit targetChanged();
    }
    focusTarget();
}

// There is no keyboard or mouse, so window focus belongs to us, not to the
// X server: gamescope moves X focus between windows (and to games) as it
// pleases. Make the target Qt's focus window so activeFocus, focus scopes
// and highlights all behave as if it had been clicked.
void Gamepad::focusTarget() {
    QQuickWindow *window = m_target;
    if (!window || !window->isVisible() || QGuiApplication::focusWindow() == window) return;
    QWindowSystemInterface::handleFocusWindowChanged<QWindowSystemInterface::SynchronousDelivery>(
        window, Qt::ActiveWindowFocusReason);
}

void Gamepad::setInterceptor(QQuickItem *item) {
    if (item == m_interceptor) return;
    m_interceptor = item;
    emit interceptorChanged();
}

void Gamepad::rumble(int durationMs) { static_cast<SdlWorker *>(m_worker)->rumbleMs = durationMs; }

void Gamepad::onControllers(const QVariantList &list) {
    qCDebug(lcPad) << "controllers" << list.size();
    m_controllers = list;
    emit controllersChanged();
}

void Gamepad::onButton(int button, bool pressed, const QString &style) {
    qCDebug(lcPad) << "button" << button << pressed;
    if (pressed) emit anyInput();
    if (button == kGuide) {
        if (pressed) {
            m_guideHeldFired = false;
            m_guideHold.start();
        } else if (m_guideHold.isActive() || !m_guideHeldFired) {
            m_guideHold.stop();
            if (!m_guideHeldFired) emit guidePressed();
        }
        return;
    }
    if (m_passthrough) {
        if (m_mouseMode) mouseButton(button, pressed);
        return;
    }
    if (pressed && style != m_style) {
        m_style = style;
        emit styleChanged();
    }

    if (itemPointer() && button >= kStickUp && button <= kStickRight) return;
    int key = 0;
    switch (button) {
    case SDL_GAMEPAD_BUTTON_SOUTH: key = KeyA; break;
    case SDL_GAMEPAD_BUTTON_EAST: key = KeyB; break;
    case SDL_GAMEPAD_BUTTON_WEST: key = KeyX; break;
    case SDL_GAMEPAD_BUTTON_NORTH: key = KeyY; break;
    case SDL_GAMEPAD_BUTTON_LEFT_SHOULDER: key = KeyLB; break;
    case SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER: key = KeyRB; break;
    case kTriggerLeft: key = KeyLT; break;
    case kTriggerRight: key = KeyRT; break;
    case SDL_GAMEPAD_BUTTON_START: key = KeyStart; break;
    case SDL_GAMEPAD_BUTTON_BACK: key = KeySelect; break;
    case SDL_GAMEPAD_BUTTON_DPAD_UP: case kStickUp: key = Qt::Key_Up; break;
    case SDL_GAMEPAD_BUTTON_DPAD_DOWN: case kStickDown: key = Qt::Key_Down; break;
    case SDL_GAMEPAD_BUTTON_DPAD_LEFT: case kStickLeft: key = Qt::Key_Left; break;
    case SDL_GAMEPAD_BUTTON_DPAD_RIGHT: case kStickRight: key = Qt::Key_Right; break;
    default: return;
    }
    pressed ? press(key) : release(key);
}

void Gamepad::press(int key) {
    sendKey(key, true, false);
    const bool repeats = key == Qt::Key_Up || key == Qt::Key_Down || key == Qt::Key_Left
                         || key == Qt::Key_Right || key == KeyLB || key == KeyRB;
    if (repeats) {
        m_repeatKey = key;
        m_repeat.start(380);  // initial delay, then onRepeat speeds up
    }
}

void Gamepad::release(int key) {
    if (key == m_repeatKey) {
        m_repeat.stop();
        m_repeatKey = 0;
    }
    sendKey(key, false, false);
}

void Gamepad::onRepeat() {
    if (!m_repeatKey) return;
    m_repeat.setInterval(70);
    sendKey(m_repeatKey, true, true);
}

void Gamepad::sendKey(int key, bool pressed, bool autoRepeat) {
    QQuickWindow *window = m_target;
    if (!window || !window->isVisible()) return;
    const auto type = pressed ? QEvent::KeyPress : QEvent::KeyRelease;

    if (m_interceptor && m_interceptor->isVisible() && m_interceptor->window() == window) {
        QKeyEvent event(type, key, Qt::NoModifier, QString(), autoRepeat);
        QCoreApplication::sendEvent(m_interceptor, &event);
        if (event.isAccepted()) return;
    }

    focusTarget();
    QKeyEvent event(type, key, Qt::NoModifier, QString(), autoRepeat);
    QCoreApplication::sendEvent(window, &event);
}

#include "gamepad.moc"
