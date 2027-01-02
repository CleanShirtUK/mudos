#include "gamepad.h"

#include <QCoreApplication>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMutex>
#include <QGuiApplication>
#include <qpa/qwindowsysteminterface.h>
#include <QInputMethodQueryEvent>
#include <QKeyEvent>
#include <QLoggingCategory>
#include <QQuickItem>
#include <QQuickWindow>
#include <SDL3/SDL.h>
#include <algorithm>
#include <atomic>
#include <utility>
#include <cerrno>
#include <cmath>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

Q_LOGGING_CATEGORY(lcPad, "mudos.gamepad")

namespace {
Gamepad *s_instance = nullptr;

// Virtual buttons for analogue inputs, after SDL's real button range.
constexpr int kTriggerLeft = 1000;
constexpr int kTriggerRight = 1001;
constexpr int kGuide = SDL_GAMEPAD_BUTTON_GUIDE;
// The sticks as virtual 4-way directions so KB/M profiles can map either stick to WASD/Arrows.
constexpr int kStickUp = 1002, kStickDown = 1003, kStickLeft = 1004, kStickRight = 1005;
constexpr int kRStickUp = 1006, kRStickDown = 1007, kRStickLeft = 1008, kRStickRight = 1009;

quint32 keysymForName(const QString &name) {
    static const QHash<QString, quint32> named{
        {QStringLiteral("space"), 0x0020},
        {QStringLiteral("Return"), 0xff0d},
        {QStringLiteral("Escape"), 0xff1b},
        {QStringLiteral("Tab"), 0xff09},
        {QStringLiteral("BackSpace"), 0xff08},
        {QStringLiteral("Delete"), 0xffff},
        {QStringLiteral("Shift_L"), 0xffe1},
        {QStringLiteral("Shift_R"), 0xffe2},
        {QStringLiteral("Control_L"), 0xffe3},
        {QStringLiteral("Control_R"), 0xffe4},
        {QStringLiteral("Alt_L"), 0xffe9},
        {QStringLiteral("Alt_R"), 0xffea},
        {QStringLiteral("Left"), 0xff51},
        {QStringLiteral("Up"), 0xff52},
        {QStringLiteral("Right"), 0xff53},
        {QStringLiteral("Down"), 0xff54},
        {QStringLiteral("Page_Up"), 0xff55},
        {QStringLiteral("Page_Down"), 0xff56},
        {QStringLiteral("Home"), 0xff50},
        {QStringLiteral("End"), 0xff57},
        {QStringLiteral("F1"), 0xffbe}, {QStringLiteral("F2"), 0xffbf},
        {QStringLiteral("F3"), 0xffc0}, {QStringLiteral("F4"), 0xffc1},
        {QStringLiteral("F5"), 0xffc2}, {QStringLiteral("F6"), 0xffc3},
        {QStringLiteral("F7"), 0xffc4}, {QStringLiteral("F8"), 0xffc5},
        {QStringLiteral("F9"), 0xffc6}, {QStringLiteral("F10"), 0xffc7},
        {QStringLiteral("F11"), 0xffc8}, {QStringLiteral("F12"), 0xffc9},
        {QStringLiteral("minus"), 0x002d}, {QStringLiteral("equal"), 0x003d},
        {QStringLiteral("bracketleft"), 0x005b}, {QStringLiteral("bracketright"), 0x005d},
        {QStringLiteral("grave"), 0x0060}, {QStringLiteral("comma"), 0x002c},
        {QStringLiteral("period"), 0x002e}, {QStringLiteral("slash"), 0x002f},
    };
    if (auto it = named.constFind(name); it != named.constEnd()) return *it;
    if (name.size() == 1) {
        const ushort ch = name.at(0).unicode();
        if (ch >= 0x20 && ch <= 0x7e) return ch;
    }
    return 0;
}

QString buttonNameFor(int button) {
    switch (button) {
    case SDL_GAMEPAD_BUTTON_SOUTH: return QStringLiteral("a");
    case SDL_GAMEPAD_BUTTON_EAST: return QStringLiteral("b");
    case SDL_GAMEPAD_BUTTON_WEST: return QStringLiteral("x");
    case SDL_GAMEPAD_BUTTON_NORTH: return QStringLiteral("y");
    case SDL_GAMEPAD_BUTTON_LEFT_SHOULDER: return QStringLiteral("lb");
    case SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER: return QStringLiteral("rb");
    case kTriggerLeft: return QStringLiteral("lt");
    case kTriggerRight: return QStringLiteral("rt");
    case SDL_GAMEPAD_BUTTON_LEFT_STICK: return QStringLiteral("l3");
    case SDL_GAMEPAD_BUTTON_RIGHT_STICK: return QStringLiteral("r3");
    case SDL_GAMEPAD_BUTTON_START: return QStringLiteral("start");
    case SDL_GAMEPAD_BUTTON_BACK: return QStringLiteral("select");
    case SDL_GAMEPAD_BUTTON_DPAD_UP: return QStringLiteral("up");
    case SDL_GAMEPAD_BUTTON_DPAD_DOWN: return QStringLiteral("down");
    case SDL_GAMEPAD_BUTTON_DPAD_LEFT: return QStringLiteral("left");
    case SDL_GAMEPAD_BUTTON_DPAD_RIGHT: return QStringLiteral("right");
    default: return {};
    }
}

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
// A pad the input engine made for games (mudos-inputd, inputd/src/uinput.rs):
// never read as a controller of its own.
bool engineDevice(SDL_JoystickID id) {
    const char *path = SDL_GetGamepadPathForID(id);
    if (!path || qstrncmp(path, "/dev/input/event", 16) != 0) return false;
    QFile phys(QStringLiteral("/sys/class/input/%1/device/phys").arg(QString::fromUtf8(path + 11)));
    return phys.open(QIODevice::ReadOnly) && phys.readAll().startsWith("mudos-inputd");
}

// The engine's button names as SDL's buttons (-1: none the shell reads).
int engineButton(const QString &name) {
    static const QHash<QString, int> map{
        {QStringLiteral("south"), SDL_GAMEPAD_BUTTON_SOUTH}, {QStringLiteral("east"), SDL_GAMEPAD_BUTTON_EAST},
        {QStringLiteral("west"), SDL_GAMEPAD_BUTTON_WEST}, {QStringLiteral("north"), SDL_GAMEPAD_BUTTON_NORTH},
        {QStringLiteral("select"), SDL_GAMEPAD_BUTTON_BACK}, {QStringLiteral("start"), SDL_GAMEPAD_BUTTON_START},
        {QStringLiteral("guide"), SDL_GAMEPAD_BUTTON_GUIDE}, {QStringLiteral("quick"), SDL_GAMEPAD_BUTTON_MISC1},
        {QStringLiteral("up"), SDL_GAMEPAD_BUTTON_DPAD_UP}, {QStringLiteral("down"), SDL_GAMEPAD_BUTTON_DPAD_DOWN},
        {QStringLiteral("left"), SDL_GAMEPAD_BUTTON_DPAD_LEFT}, {QStringLiteral("right"), SDL_GAMEPAD_BUTTON_DPAD_RIGHT},
        {QStringLiteral("lb"), SDL_GAMEPAD_BUTTON_LEFT_SHOULDER}, {QStringLiteral("rb"), SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER},
        {QStringLiteral("l3"), SDL_GAMEPAD_BUTTON_LEFT_STICK}, {QStringLiteral("r3"), SDL_GAMEPAD_BUTTON_RIGHT_STICK},
        {QStringLiteral("l4"), SDL_GAMEPAD_BUTTON_LEFT_PADDLE1}, {QStringLiteral("l5"), SDL_GAMEPAD_BUTTON_LEFT_PADDLE2},
        {QStringLiteral("r4"), SDL_GAMEPAD_BUTTON_RIGHT_PADDLE1}, {QStringLiteral("r5"), SDL_GAMEPAD_BUTTON_RIGHT_PADDLE2},
    };
    return map.value(name, -1);
}

int engineAxis(const QString &name) {
    static const QHash<QString, int> map{
        {QStringLiteral("leftx"), SDL_GAMEPAD_AXIS_LEFTX}, {QStringLiteral("lefty"), SDL_GAMEPAD_AXIS_LEFTY},
        {QStringLiteral("rightx"), SDL_GAMEPAD_AXIS_RIGHTX}, {QStringLiteral("righty"), SDL_GAMEPAD_AXIS_RIGHTY},
        {QStringLiteral("lt"), SDL_GAMEPAD_AXIS_LEFT_TRIGGER}, {QStringLiteral("rt"), SDL_GAMEPAD_AXIS_RIGHT_TRIGGER},
    };
    return map.value(name, -1);
}
}  // namespace

// Runs SDL on its own thread so the UI thread never waits on input.
// Analogue sticks and triggers are turned into digital presses here.
class SdlWorker : public QObject {
    Q_OBJECT
public:
    std::atomic_bool stop{false};
    QMutex shakeLock;
    QList<std::pair<int, int>> shakes;    // controller, for how long
    // Buttons to press on the game's pad (tapGame), and whether the engine is there to.
    std::atomic_bool engineUp{false};
    QList<std::pair<QStringList, int>> taps;
    void tap(const QStringList &names, int ms) { QMutexLocker lock(&shakeLock); taps.append({names, ms}); }
    void shake(int id, int ms) { QMutexLocker lock(&shakeLock); shakes.append({id, ms}); }
    // Keyboard-and-mouse mode over a game (B2): the pads are grabbed so the
    // game no longer receives them, and read here instead (SDL's own handle
    // goes quiet while another holds the grab).
    std::atomic_bool grab{false};
    // With the input engine (mudos-inputd) the pads are read from its socket
    // and SDL only stands in when it is not running. Shell mode: the game's
    // pads sit at rest and only the shell hears the controllers (the
    // keyboard, keyboard-and-mouse mode, the menus over a game).
    std::atomic_bool engineShell{true};

    // The game's layout for the engine (the profile's "layout"), sent on
    // every (re)connection.
    void setLayout(const QJsonValue &layout) {
        QMutexLocker lock(&layoutLock);
        if (layout == currentLayout && !layoutDirty) return;
        currentLayout = layout;
        layoutDirty = true;
    }

signals:
    void button(int button, bool pressed, const QString &style);
    void guideLost();
    // kind: 0 = move, 1 = tap/click, 2 = scroll
    void touchpad(int touchpad, int kind, float dx, float dy);
    void volumeKey(const QString &key, bool down);
    void engineMenu(const QVariantMap &menu);
    void controllers(const QVariantList &list);
    void rumbled(int id, bool ok);
    void ready();

public slots:
    void run() {
        SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1");
        // SDL catches SIGINT/SIGTERM and turns them into SDL_EVENT_QUIT; the
        // shell now quits on that (handle()), so a session restart or a
        // shutdown ends it cleanly instead of SIGTERM being swallowed.
        if (!SDL_Init(SDL_INIT_GAMEPAD)) {
            qCCritical(lcPad) << "SDL_Init failed:" << SDL_GetError();
            emit ready();
            return;
        }
        // Pump explicitly: SDL_WaitEvent* without a video subsystem does not
        // reliably pump joystick input. 250 Hz while the player is pressing
        // things, 60 Hz when idle (first press <=16 ms), so an idle console
        // costs almost nothing.
        SDL_Event e;
        quint64 lastInput = 0;
        bool announced = false;
        while (!stop) {
            const quint64 now = SDL_GetTicks();
            if (engineFd < 0 && !engineDisabled && now - lastEngineTry >= 2000) {
                lastEngineTry = now;
                if (connectEngine()) enterEngine();
            }
            QList<std::pair<int, int>> asked;
            {
                QMutexLocker lock(&shakeLock);
                asked.swap(shakes);
                for (auto &[names, ms] : taps)
                    if (engineFd >= 0)
                        queue(QJsonObject{{"t", "tap"}, {"buttons", QJsonArray::fromStringList(names)}, {"ms", ms}});
                taps.clear();
            }
            for (auto [id, ms] : std::as_const(asked)) {
                if (engineFd >= 0 && enginePads.contains(id))    // (it answers)
                    queue(QJsonObject{{"t", "rumble"}, {"ms", ms}, {"id", id & ~kEngineId}});
                else
                    emit rumbled(id, pads.contains(id) && SDL_RumbleGamepad(pads.value(id), 0x5000, 0x9000, ms));
            }
            if (engineFd >= 0) {
                // The engine's pads come from the engine. A pad it does not
                // hold (one it gave back to InputPlumber, or that InputPlumber
                // does not manage) is still SDL's, read and grabbed as ever:
                // the engine's own have no event node SDL could open.
                SDL_PumpEvents();
                while (SDL_PollEvent(&e)) handle(e);
                syncGrab();
                readGrabbed();
                if (!announced) {
                    announced = true;
                    emit ready();
                }
                pollBattery();
                if (!serviceEngine()) leaveEngine();
                continue;
            }
            SDL_PumpEvents();
            while (SDL_PollEvent(&e)) {
                handle(e);
                lastInput = SDL_GetTicks();
            }
            syncGrab();
            if (readGrabbed()) lastInput = SDL_GetTicks();
            if (!announced) {
                announced = true;
                emit ready();
            }
            pollBattery();
            SDL_Delay(SDL_GetTicks() - lastInput < 3000 ? 4 : 16);
        }
        if (engineFd >= 0) ::close(engineFd);
        releaseGrabs(false);
        for (auto *pad : pads) SDL_CloseGamepad(pad);
        SDL_Quit();
    }

private:
    QHash<SDL_JoystickID, SDL_Gamepad *> pads;
    QHash<SDL_JoystickID, QHash<int, bool>> axisDown;  // virtual buttons held by axes
    struct TouchState { bool down = false; float lastX = 0, lastY = 0, startX = 0, startY = 0; quint64 downMs = 0; bool moved = false; };
    QHash<quint64, TouchState> touchState;
    QHash<SDL_JoystickID, int> lastBattery;
    quint64 lastBatteryPoll = 0;

    // A pad read straight from its event node while grabbed, turned into
    // SDL gamepad buttons and axes through SDL's own mapping for it. SDL's
    // Linux joystick numbers buttons, axes and hats in event-code order
    // (buttons from BTN_JOYSTICK up, then the codes below it); the same
    // numbering is rebuilt here so its bindings apply.
    struct Grabbed {
        int fd = -1;
        QHash<int, int> keyIndex, absIndex, hatIndex;
        QHash<int, input_absinfo> absInfo;
        int hats[4] = {0, 0, 0, 0};
        QList<SDL_GamepadBinding> bindings;
        QHash<int, bool> down;          // output buttons held
        QSet<int> axes;                 // output axes moved
    };
    QHash<SDL_JoystickID, Grabbed> grabbed;
    QSet<SDL_JoystickID> grabTried;

    static bool testBit(const unsigned long *bits, int n) {
        return bits[n / (8 * sizeof(long))] & (1UL << (n % (8 * sizeof(long))));
    }

    void syncGrab() {
        if (!grab) {
            if (!grabbed.isEmpty() || !grabTried.isEmpty()) releaseGrabs();
            return;
        }
        for (auto [id, pad] : pads.asKeyValueRange()) {
            if (grabTried.contains(id)) continue;
            grabTried.insert(id);
            const char *path = SDL_GetGamepadPath(pad);
            if (!path || qstrncmp(path, "/dev/input/event", 16) != 0) {
                qCInfo(lcPad) << "not grabbed (no event node):" << SDL_GetGamepadName(pad);
                continue;
            }
            const int fd = ::open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
            if (fd < 0) continue;
            if (ioctl(fd, EVIOCGRAB, 1) != 0) {
                qCWarning(lcPad) << "could not grab" << path << strerror(errno);
                ::close(fd);
                continue;
            }
            Grabbed g;
            g.fd = fd;
            unsigned long keys[KEY_MAX / (8 * sizeof(long)) + 1] = {};
            unsigned long abs[ABS_MAX / (8 * sizeof(long)) + 1] = {};
            ioctl(fd, EVIOCGBIT(EV_KEY, sizeof keys), keys);
            ioctl(fd, EVIOCGBIT(EV_ABS, sizeof abs), abs);
            int n = 0;
            for (int i = BTN_JOYSTICK; i < KEY_MAX; ++i) if (testBit(keys, i)) g.keyIndex[i] = n++;
            for (int i = 0; i < BTN_JOYSTICK; ++i) if (testBit(keys, i)) g.keyIndex[i] = n++;
            n = 0;
            for (int i = 0; i < ABS_MAX; ++i) {
                if (i == ABS_HAT0X) { i = ABS_HAT3Y; continue; }
                if (!testBit(abs, i)) continue;
                input_absinfo info{};
                if (ioctl(fd, EVIOCGABS(i), &info) == 0 && info.maximum != info.minimum) {
                    g.absInfo[i] = info;
                    g.absIndex[i] = n++;
                }
            }
            n = 0;
            for (int i = ABS_HAT0X; i <= ABS_HAT3Y; i += 2)
                if (testBit(abs, i) || testBit(abs, i + 1)) g.hatIndex[(i - ABS_HAT0X) / 2] = n++;
            int count = 0;
            if (SDL_GamepadBinding **b = SDL_GetGamepadBindings(pad, &count)) {
                for (int i = 0; i < count; ++i) g.bindings.append(*b[i]);
                SDL_free(b);
            }
            grabbed.insert(id, g);
            qCInfo(lcPad) << "grabbed for keyboard-and-mouse mode:" << SDL_GetGamepadName(pad) << path;
        }
    }

    // A button nobody let go of: its pad went, or changed hands. Guide acts on
    // being let go, so it is given up instead: a pad that dropped out with it
    // held opened the menu by itself.
    void letGo(int b, const QString &style) {
        if (b == kGuide) emit guideLost();
        else emit button(b, false, style);
    }

    // Let go of whatever a grabbed pad holds: its buttons and the keys its
    // sticks press. A pad unplugged mid-grab left WASD or the mouse button
    // held, and the on-screen keyboard repeating a key (P2-25).
    void releaseHeld(SDL_JoystickID id, Grabbed &g) {
        for (auto [b, isDown] : g.down.asKeyValueRange())
            if (isDown) letGo(b, style(id));
        g.down.clear();
        for (int a : g.axes) axis(id, a, 0);
    }

    // The keys a pad's sticks hold through SDL, released before it goes.
    void releaseAxes(SDL_JoystickID id) {
        const auto held = axisDown.value(id);
        for (auto [vbutton, isDown] : held.asKeyValueRange())
            if (isDown) emit button(vbutton, false, style(id));
        axisDown.remove(id);
        // Nor does its stick go on moving the pointer.
        for (int i = 0; i < 4; ++i)
            if (stickFrom[i] == id) s_stick[i] = 0;
    }

    void releaseGrabs(bool reopen = true) {
        for (auto [id, g] : grabbed.asKeyValueRange()) {
            releaseHeld(id, g);
            ::close(g.fd);   // ends the grab: the game has the pad again
        }
        if (!grabbed.isEmpty()) qCInfo(lcPad) << "pads released to the game";
        // A button that went down before the grab had its release read on
        // the raw node, so SDL still thinks it is held and would drop its
        // next press (Guide after the quick pointer: v1 review P1-6).
        // Opening the pad again makes SDL read the buttons' real state.
        if (reopen) {
            for (auto id : grabbed.keys()) {
                SDL_Gamepad *pad = pads.value(id);
                if (!pad) continue;
                SDL_CloseGamepad(pad);
                if (SDL_Gamepad *again = SDL_OpenGamepad(id)) {
                    pads[id] = again;
                } else {
                    pads.remove(id);
                    axisDown.remove(id);
                    qCWarning(lcPad) << "could not reopen pad" << id << "after the grab:" << SDL_GetError();
                    publish();
                }
            }
        }
        grabbed.clear();
        grabTried.clear();
    }

    void out(SDL_JoystickID id, Grabbed &g, const SDL_GamepadBinding &b, bool pressed, int value) {
        if (b.output_type == SDL_GAMEPAD_BINDTYPE_BUTTON) {
            const int btn = b.output.button;
            // A release of a button held from before the grab (Guide, for
            // the quick pointer) still goes through.
            if (g.down.value(btn) == pressed && (pressed || g.down.contains(btn))) return;
            g.down[btn] = pressed;
            emit button(btn, pressed, style(id));
        } else if (b.output_type == SDL_GAMEPAD_BINDTYPE_AXIS) {
            g.axes.insert(b.output.axis.axis);
            axis(id, b.output.axis.axis, value);
        }
    }

    bool readGrabbed() {
        bool any = false;
        QList<SDL_JoystickID> gone;
        for (auto [id, g] : grabbed.asKeyValueRange()) {
            input_event ev[64];
            for (;;) {
                const ssize_t r = ::read(g.fd, ev, sizeof ev);
                if (r < 0) {
                    if (errno == ENODEV) gone.append(id);
                    break;
                }
                if (r == 0) break;
                for (size_t i = 0; i < size_t(r) / sizeof(input_event); ++i) {
                    any = true;
                    handleRaw(id, g, ev[i]);
                }
            }
        }
        for (auto id : gone) {
            Grabbed g = grabbed.take(id);
            releaseHeld(id, g);
            ::close(g.fd);
        }
        return any;
    }

    void handleRaw(SDL_JoystickID id, Grabbed &g, const input_event &ev) {
        if (ev.type == EV_KEY && ev.value != 2) {
            const int idx = g.keyIndex.value(ev.code, -1);
            if (idx < 0) return;
            for (const auto &b : g.bindings) {
                if (b.input_type != SDL_GAMEPAD_BINDTYPE_BUTTON || b.input.button != idx) continue;
                const bool on = ev.value != 0;
                out(id, g, b, on, on ? b.output.axis.axis_max : b.output.axis.axis_min);
            }
        } else if (ev.type == EV_ABS && ev.code >= ABS_HAT0X && ev.code <= ABS_HAT3Y) {
            const int base = (ev.code - ABS_HAT0X) / 2;
            if (!g.hatIndex.contains(base)) return;
            const bool isX = (ev.code - ABS_HAT0X) % 2 == 0;
            int &h = g.hats[base];
            if (isX) h = (h & ~(SDL_HAT_LEFT | SDL_HAT_RIGHT)) | (ev.value < 0 ? SDL_HAT_LEFT : ev.value > 0 ? SDL_HAT_RIGHT : 0);
            else h = (h & ~(SDL_HAT_UP | SDL_HAT_DOWN)) | (ev.value < 0 ? SDL_HAT_UP : ev.value > 0 ? SDL_HAT_DOWN : 0);
            const int hat = g.hatIndex.value(base);
            for (const auto &b : g.bindings) {
                if (b.input_type != SDL_GAMEPAD_BINDTYPE_HAT || b.input.hat.hat != hat) continue;
                const bool on = (h & b.input.hat.hat_mask) != 0;
                out(id, g, b, on, on ? b.output.axis.axis_max : b.output.axis.axis_min);
            }
        } else if (ev.type == EV_ABS) {
            const int idx = g.absIndex.value(ev.code, -1);
            if (idx < 0) return;
            const auto &info = g.absInfo[ev.code];
            // To SDL's joystick range, -32768..32767.
            const double t = double(ev.value - info.minimum) / double(info.maximum - info.minimum);
            const int v = std::clamp(int(std::lround(t * 65535.0 - 32768.0)), -32768, 32767);
            for (const auto &b : g.bindings) {
                if (b.input_type != SDL_GAMEPAD_BINDTYPE_AXIS || b.input.axis.axis != idx) continue;
                const int inMin = b.input.axis.axis_min, inMax = b.input.axis.axis_max;
                const bool valid = inMin < inMax ? (v >= inMin && v <= inMax) : (v >= inMax && v <= inMin);
                if (b.output_type == SDL_GAMEPAD_BINDTYPE_BUTTON) {
                    const int mid = inMin + (inMax - inMin) / 2;
                    out(id, g, b, valid && (inMin < inMax ? v >= mid : v <= mid), 0);
                } else {
                    // A half axis outside its range is the other half's to set.
                    if (!valid || inMax == inMin) continue;
                    const int oMin = b.output.axis.axis_min, oMax = b.output.axis.axis_max;
                    const int value = int(oMin + double(v - inMin) * (oMax - oMin) / double(inMax - inMin));
                    out(id, g, b, false, std::clamp(value, -32768, 32767));
                }
            }
        }
    }

    void handle(const SDL_Event &e) {
        switch (e.type) {
        case SDL_EVENT_QUIT:
            // SIGTERM or SIGINT (SDL's handlers took them): quit cleanly, as
            // the default action would have, from the application's thread.
            qCInfo(lcPad) << "asked to stop (SIGTERM/SIGINT); quitting";
            QMetaObject::invokeMethod(QCoreApplication::instance(), &QCoreApplication::quit, Qt::QueuedConnection);
            break;
        case SDL_EVENT_GAMEPAD_ADDED:
            if (engineDevice(e.gdevice.which)) break;
            if (auto *pad = SDL_OpenGamepad(e.gdevice.which)) {
                pads.insert(e.gdevice.which, pad);
                qCInfo(lcPad) << "connected:" << SDL_GetGamepadName(pad);
                publish();
            }
            break;
        case SDL_EVENT_GAMEPAD_REMOVED:
            if (grabbed.contains(e.gdevice.which)) {
                Grabbed g = grabbed.take(e.gdevice.which);
                releaseHeld(e.gdevice.which, g);
                ::close(g.fd);
            }
            releaseAxes(e.gdevice.which);
            if (auto *pad = pads.take(e.gdevice.which)) {
                SDL_CloseGamepad(pad);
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
        case SDL_EVENT_GAMEPAD_TOUCHPAD_DOWN:
        case SDL_EVENT_GAMEPAD_TOUCHPAD_MOTION:
        case SDL_EVENT_GAMEPAD_TOUCHPAD_UP: {
            const int numPads = pads.value(e.gtouchpad.which)
                                    ? SDL_GetNumGamepadTouchpads(pads.value(e.gtouchpad.which)) : 1;
            const int phase = e.type == SDL_EVENT_GAMEPAD_TOUCHPAD_DOWN ? 0
                              : e.type == SDL_EVENT_GAMEPAD_TOUCHPAD_MOTION ? 1 : 2;
            touch(e.gtouchpad.which, e.gtouchpad.touchpad, numPads, phase, e.gtouchpad.x, e.gtouchpad.y);
            break;
        }
        default:
            break;
        }
    }

    // A finger on a trackpad (phase 0 down, 1 moving, 2 up), turned into the
    // shell's gestures: moves, scrolls and taps.
    void touch(quint32 which, int tp, int numPads, int phase, float x, float y) {
        const quint64 key = (quint64(which) << 16) | quint64(tp & 0xffff);
        auto &st = touchState[key];
        if (phase == 0) {
            st = {true, x, y, x, y, SDL_GetTicks(), false};
        } else if (phase == 1 && st.down) {
            const float dx = x - st.lastX;
            const float dy = y - st.lastY;
            st.lastX = x;
            st.lastY = y;
            if (std::abs(x - st.startX) > 0.03f || std::abs(y - st.startY) > 0.03f) st.moved = true;
            if (std::abs(dx) > 0.0005f || std::abs(dy) > 0.0005f) {
                // On dual-trackpad handhelds (Steam Deck): touchpad 0 = left scroll, touchpad 1 = right pointer.
                // On single-trackpad controllers (DualSense): touchpad 0 = pointer.
                const int kind = (numPads >= 2 && tp == 0) ? 2 : 0;
                emit touchpad(tp, kind, dx, dy);
            }
        } else if (phase == 2) {
            const quint64 elapsed = SDL_GetTicks() - st.downMs;
            if (st.down && !st.moved && elapsed < 260) {
                emit touchpad(tp, 1, 0.0f, 0.0f);
                haptic(numPads >= 2 && tp == 0 ? "left" : "right", "click");
            }
            st.down = false;
        }
    }

    // --- the input engine ------------------------------------------------
    int engineFd = -1;
    bool engineDisabled = qEnvironmentVariableIsSet("MUDOS_NO_INPUT_ENGINE");
    bool engineRefusedLogged = false;
    quint64 lastEngineTry = 0;
    quint64 engineConnectedAt = 0;
    QByteArray engineIn, engineOut;
    int engineModeSent = -1;    // 0 game, 1 shell, -1 not yet told
    QMutex layoutLock;
    QJsonValue currentLayout;
    bool layoutDirty = true;
    struct EnginePad { QString style; int touchpads = 0; QSet<int> down; };
    QHash<int, EnginePad> enginePads;
    QVariantList engineList;    // the engine's pads, as it describes them
    static constexpr int kEngineId = 0x40000000;

    void haptic(const char *side, const char *kind) {
        if (engineFd < 0 || !engineShell) return;   // a game's trackpads are its own
        queue(QJsonObject{{"t", "haptic"}, {"side", side}, {"kind", kind}});
    }

    void queue(const QJsonObject &o) {
        engineOut += QJsonDocument(o).toJson(QJsonDocument::Compact);
        engineOut += '\n';
    }

    bool connectEngine() {
        const QByteArray path = qEnvironmentVariable("MUDOS_INPUT_SOCKET",
                                                     QStringLiteral("/run/mudos-input/shell.sock")).toLocal8Bit();
        const int fd = ::socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
        if (fd < 0) return false;
        sockaddr_un addr{};
        addr.sun_family = AF_UNIX;
        qstrncpy(addr.sun_path, path.constData(), sizeof addr.sun_path);
        if (::connect(fd, reinterpret_cast<sockaddr *>(&addr), sizeof addr) != 0) {
            ::close(fd);
            return false;
        }
        engineFd = fd;
        engineUp = true;
        engineConnectedAt = SDL_GetTicks();
        return true;
    }

    // The engine has the pads it can take; SDL's go as the engine takes them
    // (InputPlumber removes their event nodes).
    void enterEngine() {
        qCInfo(lcPad) << "reading the controllers from the input engine";
        touchState.clear();
        engineIn.clear();
        engineOut.clear();
        engineModeSent = -1;
        {
            QMutexLocker lock(&layoutLock);
            layoutDirty = true;
        }
        engineList.clear();
        publish();
    }

    // The engine went away: let go of what its pads held and read SDL's.
    void leaveEngine() {
        ::close(engineFd);
        engineFd = -1;
        engineUp = false;
        for (auto [id, pad] : enginePads.asKeyValueRange()) {
            for (int b : pad.down) letGo(b, pad.style);
            releaseAxes(id);
        }
        enginePads.clear();
        engineList.clear();
        touchState.clear();
        // Dropped at once: the engine refused this shell (a preview, say).
        if (SDL_GetTicks() - engineConnectedAt < 500) {
            if (!engineRefusedLogged) qCWarning(lcPad) << "the input engine refused this shell: reading SDL";
            engineRefusedLogged = true;
        } else {
            qCWarning(lcPad) << "lost the input engine: reading SDL until it is back";
        }
        int count = 0;
        if (SDL_JoystickID *ids = SDL_GetGamepads(&count)) {
            for (int i = 0; i < count; ++i) {
                if (engineDevice(ids[i]) || pads.contains(ids[i])) continue;
                if (auto *pad = SDL_OpenGamepad(ids[i])) pads.insert(ids[i], pad);
            }
            SDL_free(ids);
        }
        publish();
    }

    // Talk to the engine for up to 8 ms; false once it is gone.
    bool serviceEngine() {
        const int mode = engineShell ? 1 : 0;
        if (mode != engineModeSent) {
            queue(QJsonObject{{"t", "mode"}, {"mode", mode ? "shell" : "game"}});
            engineModeSent = mode;
        }
        {
            QMutexLocker lock(&layoutLock);
            if (layoutDirty) {
                queue(QJsonObject{{"t", "layout"}, {"layout", currentLayout}});
                layoutDirty = false;
            }
        }
        while (!engineOut.isEmpty()) {
            const ssize_t n = ::send(engineFd, engineOut.constData(), engineOut.size(), MSG_NOSIGNAL);
            if (n > 0) engineOut.remove(0, int(n));
            else if (n < 0 && (errno == EAGAIN || errno == EINTR)) break;
            else return false;
        }
        pollfd p{engineFd, POLLIN, 0};
        if (::poll(&p, 1, 8) <= 0) return true;
        char buf[8192];
        for (;;) {
            const ssize_t n = ::recv(engineFd, buf, sizeof buf, 0);
            if (n > 0) { engineIn.append(buf, int(n)); continue; }
            if (n == 0) return false;
            if (errno == EAGAIN) break;
            if (errno != EINTR) return false;
        }
        qsizetype end;
        while ((end = engineIn.indexOf('\n')) >= 0) {
            const QJsonObject m = QJsonDocument::fromJson(engineIn.left(end)).object();
            engineIn.remove(0, end + 1);
            engineMessage(m);
        }
        return engineIn.size() < (1 << 16);
    }

    void engineMessage(const QJsonObject &m) {
        const QString t = m.value("t").toString();
        // Apart from SDL's joystick ids, which count up from 1.
        const int id = m.value("id").toInt() | kEngineId;
        if (t == QLatin1String("b")) {
            auto &pad = enginePads[id];
            const QString name = m.value("b").toString();
            const bool down = m.value("v").toInt() != 0;
            // A trackpad's click is a tap of it.
            if (name == QLatin1String("rpad_click") || name == QLatin1String("cpad_click")) {
                if (down) {
                    emit touchpad(name == QLatin1String("rpad_click") ? 1 : 0, 1, 0.0f, 0.0f);
                    haptic(name == QLatin1String("rpad_click") ? "right" : "both", "click");
                }
                return;
            }
            const int b = engineButton(name);
            if (b < 0) return;
            if (down) pad.down.insert(b); else pad.down.remove(b);
            emit button(b, down, pad.style);
        } else if (t == QLatin1String("a")) {
            const int a = engineAxis(m.value("a").toString());
            if (a >= 0) axis(SDL_JoystickID(id), a, m.value("v").toInt());
        } else if (t == QLatin1String("tp")) {
            const auto &pad = enginePads[id];
            const int tp = m.value("tp").toInt();
            const bool down = m.value("down").toBool();
            const quint64 key = (quint64(id) << 16) | quint64(tp & 0xffff);
            const bool was = touchState.value(key).down;
            const int phase = down ? (was ? 1 : 0) : 2;
            if (!down && !was) return;
            touch(quint32(id), tp, std::max(pad.touchpads, 1), phase,
                  float(m.value("x").toDouble()), float(m.value("y").toDouble()));
        } else if (t == QLatin1String("key")) {
            emit volumeKey(m.value("key").toString(), m.value("v").toInt() != 0);
        } else if (t == QLatin1String("menu")) {
            // A touch or radial menu the game's layout opened, moved or closed.
            emit engineMenu(m.toVariantMap());
        } else if (t == QLatin1String("rumbled")) {
            emit rumbled(id, m.value("ok").toBool());
        } else if (t == QLatin1String("pads")) {
            QHash<int, EnginePad> now;
            QVariantList list;
            for (const QJsonValue v : m.value("pads").toArray()) {
                const QJsonObject p = v.toObject();
                const int pid = p.value("id").toInt() | kEngineId;
                EnginePad pad = enginePads.value(pid);
                pad.style = p.value("style").toString(QStringLiteral("xbox"));
                pad.touchpads = p.value("touchpads").toInt();
                now.insert(pid, pad);
                QVariantMap entry = p.toVariantMap();
                entry.insert(QStringLiteral("id"), pid);
                list.append(entry);
            }
            for (auto [pid, pad] : enginePads.asKeyValueRange()) {
                if (now.contains(pid)) continue;
                for (int b : pad.down) letGo(b, pad.style);
                releaseAxes(pid);
            }
            enginePads = now;
            engineList = list;
            publish();
        }
    }

    SDL_JoystickID stickFrom[4] = {};    // whose value each of s_stick is

    void axis(SDL_JoystickID id, int axis, int value) {
        if (axis >= SDL_GAMEPAD_AXIS_LEFTX && axis <= SDL_GAMEPAD_AXIS_RIGHTY) stickFrom[axis] = id;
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
            set(kRStickLeft, value < 0 && engaged(value, held.value(kRStickLeft)));
            set(kRStickRight, value > 0 && engaged(value, held.value(kRStickRight)));
            break;
        case SDL_GAMEPAD_AXIS_RIGHTY:
            s_stick[3] = value;
            set(kRStickUp, value < 0 && engaged(value, held.value(kRStickUp)));
            set(kRStickDown, value > 0 && engaged(value, held.value(kRStickDown)));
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
        if (engineFd >= 0) return enginePads.value(int(id)).style.isEmpty() ? QStringLiteral("xbox")
                                                                            : enginePads.value(int(id)).style;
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
        QVariantList list = engineList;
        for (auto [id, pad] : pads.asKeyValueRange()) {
            int percent = -1;
            const SDL_PowerState power = SDL_GetGamepadPowerInfo(pad, &percent);
            list.append(QVariantMap{{"id", int(id)},
                                    {"name", QString::fromUtf8(SDL_GetGamepadName(pad))},
                                    {"style", styleFor(pad)},
                                    // (A Bluetooth controller's is its address.)
                                    {"address", QString::fromUtf8(SDL_GetGamepadSerial(pad)).toUpper()},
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
    connect(worker, &SdlWorker::guideLost, this, &Gamepad::onGuideLost, Qt::QueuedConnection);
    connect(worker, &SdlWorker::touchpad, this, &Gamepad::onTouchpad, Qt::QueuedConnection);
    connect(worker, &SdlWorker::volumeKey, this, &Gamepad::volumeKey, Qt::QueuedConnection);
    connect(worker, &SdlWorker::engineMenu, this, &Gamepad::engineMenu, Qt::QueuedConnection);
    connect(worker, &SdlWorker::controllers, this, &Gamepad::onControllers, Qt::QueuedConnection);
    connect(worker, &SdlWorker::rumbled, this, &Gamepad::rumbled, Qt::QueuedConnection);
    connect(worker, &SdlWorker::ready, this, &Gamepad::onWorkerReady, Qt::QueuedConnection);
    m_thread.setObjectName("sdl-gamepad");
    // A second shell previewing the UI beside the console's own must not
    // answer the console's controllers.
    if (!qEnvironmentVariableIsSet("MUDOS_NO_GAMEPAD")) m_thread.start();
    else m_ready = true;

    // gamescope moves the X focus a moment after the base layer changes, which
    // took the highlight out of a menu just opened, and its first press with it.
    if (qEnvironmentVariableIsSet("GAMESCOPE_WAYLAND_DISPLAY"))
        connect(qGuiApp, &QGuiApplication::focusWindowChanged, this, &Gamepad::focusTarget, Qt::QueuedConnection);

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
    if (!v) releaseAllVirtual();
    updatePointerTimer();
    emit passthroughChanged();
}

void Gamepad::setMouseMode(bool v) {
    if (v == m_mouseMode) return;
    releaseAllVirtual();
    m_mouseMode = v;
    updatePointerTimer();
    emit mouseModeChanged();
}

// The profile's layout to the input engine (inputd/src/layout.rs). A
// keyboard-and-mouse profile is the shell's to play: the engine holds the
// game's pad at rest then (shell mode), so it gets none.
void Gamepad::sendLayout() {
    if (!m_worker) return;
    const bool kbm = m_profile.value(QStringLiteral("mode")).toString() == QStringLiteral("kbm");
    const QVariant layout = m_profile.value(QStringLiteral("layout"));
    static_cast<SdlWorker *>(m_worker)->setLayout(kbm || !layout.isValid() ? QJsonValue()
                                                   : QJsonValue::fromVariant(layout));
}

void Gamepad::setProfile(const QVariantMap &p) {
    if (p == m_profile) return;
    if (m_quickPointer) {   // takes effect when Guide is let go
        m_savedProfile = p;
        m_savedMouseMode = p.value(QStringLiteral("mode")).toString() == QStringLiteral("kbm");
        emit profileChanged();
        return;
    }
    releaseAllVirtual();
    m_profile = p;
    const bool kbm = p.value(QStringLiteral("mode")).toString() == QStringLiteral("kbm");
    sendLayout();
    if (kbm != m_mouseMode) {
        m_mouseMode = kbm;
        emit mouseModeChanged();
    }
    updatePointerTimer();
    emit profileChanged();
}

void Gamepad::emitTrackedKey(quint32 keysym, bool down) {
    if (!keysym) return;
    if (down) {
        if (m_heldKeys.contains(keysym)) return;
        m_heldKeys.insert(keysym);
    } else {
        if (!m_heldKeys.remove(keysym)) return;
    }
    emit pointerKey(keysym, down);
}

void Gamepad::emitTrackedButton(int button, bool down) {
    if (button == 4 || button == 5) {
        if (down) {
            emit pointerButton(button, true);
            emit pointerButton(button, false);
        }
        return;
    }
    if (down) {
        if (m_heldButtons.contains(button)) return;
        m_heldButtons.insert(button);
    } else {
        if (!m_heldButtons.remove(button)) return;
    }
    emit pointerButton(button, down);
}

void Gamepad::releaseAllVirtual() {
    const auto keys = m_heldKeys;
    m_heldKeys.clear();
    for (quint32 ks : keys) emit pointerKey(ks, false);
    const auto btns = m_heldButtons;
    m_heldButtons.clear();
    for (int b : btns) emit pointerButton(b, false);
}

void Gamepad::emitAction(const QString &action, bool pressed) {
    if (action.isEmpty()) return;
    if (action.startsWith(QStringLiteral("mouse:"))) {
        bool ok = false;
        const int btn = action.mid(6).toInt(&ok);
        if (ok && btn >= 1 && btn <= 7) emitTrackedButton(btn, pressed);
        return;
    }
    if (action.startsWith(QStringLiteral("key:"))) {
        const QStringList parts = action.mid(4).split(QLatin1Char('+'), Qt::SkipEmptyParts);
        if (parts.isEmpty()) return;
        if (pressed) {
            for (const QString &part : parts) emitTrackedKey(keysymForName(part), true);
        } else {
            for (int i = parts.size() - 1; i >= 0; --i) emitTrackedKey(keysymForName(parts[i]), false);
        }
    }
}

QQuickItem *Gamepad::activeKeyboard() const {
    QQuickWindow *window = m_target;
    if (!window || !window->isVisible()) return nullptr;
    for (int i = m_keyboards.size() - 1; i >= 0; --i) {
        QQuickItem *kb = m_keyboards.at(i);
        if (!kb || !kb->isVisible() || kb->window() != window) continue;
        // The web page's own, opened late behind a dialog.
        if (webCovered() && m_interceptor->parentItem()->isAncestorOf(kb)) continue;
        return kb;
    }
    return nullptr;
}

// A dialog over the page has the controller: the focus is neither in the page
// nor on something the page is in.
bool Gamepad::covered(const QQuickItem *page) const {
    const QQuickItem *focus = page && page->window() ? page->window()->activeFocusItem() : nullptr;
    return focus && focus->isVisible() && focus != page && !page->isAncestorOf(focus) && !focus->isAncestorOf(page);
}

bool Gamepad::webCovered() const { return m_interceptor && covered(m_interceptor->parentItem()); }

bool Gamepad::itemPointer() const {
    return m_pointerItem && !m_passthrough && !webCovered() && !activeKeyboard() && m_pointerItem->window();
}

void Gamepad::setPointerItem(QQuickItem *item) {
    if (item == m_pointerItem) return;
    m_pointerItem = item;
    if (item) {
        // The stick is the pointer's from here, its release included: one held
        // as the page opened went on pressing Down after it was let go.
        m_repeat.stop();
        m_repeatKey = 0;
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

void Gamepad::setPointerKbmMode(bool v) {
    if (v == m_pointerKbmMode) return;
    m_pointerKbmMode = v;
    emit pointerKbmModeChanged();
}

void Gamepad::pointerClick() {
    sendMouse(QEvent::MouseButtonPress, Qt::LeftButton, Qt::LeftButton);
    sendMouse(QEvent::MouseButtonRelease, Qt::NoButton, Qt::LeftButton);
}

void Gamepad::pointerRightClick() {
    sendMouse(QEvent::MouseButtonPress, Qt::RightButton, Qt::RightButton);
    sendMouse(QEvent::MouseButtonRelease, Qt::NoButton, Qt::RightButton);
}

void Gamepad::pointerMiddleClick() {
    sendMouse(QEvent::MouseButtonPress, Qt::MiddleButton, Qt::MiddleButton);
    sendMouse(QEvent::MouseButtonRelease, Qt::NoButton, Qt::MiddleButton);
}

void Gamepad::updatePointerTimer() {
    // Keep the physical pad grabbed for the entire KB/M session — including
    // while GameLinkPage or OnScreenKeyboard is open over an unfrozen launcher
    // (B2): releasing the grab while a launcher runs behind the browser lets
    // Wine's winedevice.exe read B presses and cancel Battle.net's OAuth popup.
    const bool kbActive = activeKeyboard() != nullptr;
    if (m_worker) {
        auto *worker = static_cast<SdlWorker *>(m_worker);
        worker->grab = m_mouseMode || kbActive;
        // The input engine's mode: the game has the pads only while it is in
        // front with no keyboard, keyboard-and-mouse mode or menu over it.
        worker->engineShell = !(m_passthrough && !m_mouseMode && !kbActive);
    }
    const bool live = (m_mouseMode && m_passthrough) || itemPointer();
    if (live && !m_pointer.isActive()) {
        m_accX = m_accY = m_accScroll = 0;
        m_pointerClock.start();
        m_pointer.start();
    } else if (!live && m_pointer.isActive()) {
        m_pointer.stop();
        releaseAllVirtual();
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
    if (itemPointer()) {
        constexpr double pointerSpeed = 1400;
        constexpr double scrollSpeed = 14;
        const int moveX = m_pointerKbmMode ? s_stick[2] : s_stick[0];
        const int moveY = m_pointerKbmMode ? s_stick[3] : s_stick[1];
        const int scrollY = m_pointerKbmMode ? s_stick[1] : s_stick[3];
        m_accX += shaped(moveX) * pointerSpeed * dt;
        m_accY += shaped(moveY) * pointerSpeed * dt;
        const int dx = int(m_accX), dy = int(m_accY);
        m_accX -= dx;
        m_accY -= dy;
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
        m_accScroll += shaped(scrollY) * scrollSpeed * dt;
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
    if (!m_mouseMode || !m_passthrough || activeKeyboard()) return;

    const QString leftMode = m_profile.value(QStringLiteral("leftStick"), QStringLiteral("mouse")).toString();
    const QString rightMode = m_profile.value(QStringLiteral("rightStick"), QStringLiteral("scroll")).toString();
    const bool rel = m_profile.value(QStringLiteral("relativeMouse"), false).toBool();
    const double pointerSpeed = m_profile.value(QStringLiteral("mouseSpeed"), 1400.0).toDouble();
    constexpr double scrollSpeed = 14;

    double mx = 0, my = 0, sy = 0;
    if (leftMode == QStringLiteral("mouse")) { mx += shaped(s_stick[0]); my += shaped(s_stick[1]); }
    if (rightMode == QStringLiteral("mouse")) { mx += shaped(s_stick[2]); my += shaped(s_stick[3]); }
    if (leftMode == QStringLiteral("scroll")) sy += shaped(s_stick[1]);
    if (rightMode == QStringLiteral("scroll")) sy += shaped(s_stick[3]);

    m_accX += mx * pointerSpeed * dt;
    m_accY += my * pointerSpeed * dt;
    const int dx = int(m_accX), dy = int(m_accY);
    m_accX -= dx;
    m_accY -= dy;
    if (dx || dy) {
        emit pointerMotion(dx, dy, rel);
        emit anyInput();
    }
    m_accScroll += sy * scrollSpeed * dt;
    while (std::abs(m_accScroll) >= 1) {
        const int button = m_accScroll < 0 ? 4 : 5;   // up : down
        emit pointerButton(button, true);
        emit pointerButton(button, false);
        m_accScroll -= std::copysign(1.0, m_accScroll);
    }
}

void Gamepad::mouseButton(int button, bool pressed) {
    // Stick-to-keys (WASD / Arrows) when configured on left or right stick.
    auto stickDir = [&](const QString &mode, int dir) {
        if (mode == QStringLiteral("wasd")) {
            static const char *keys[4] = {"key:w", "key:s", "key:a", "key:d"};
            emitAction(QString::fromLatin1(keys[dir]), pressed);
        } else if (mode == QStringLiteral("arrows")) {
            static const char *keys[4] = {"key:Up", "key:Down", "key:Left", "key:Right"};
            emitAction(QString::fromLatin1(keys[dir]), pressed);
        }
    };
    if (button >= kStickUp && button <= kStickRight) {
        stickDir(m_profile.value(QStringLiteral("leftStick"), QStringLiteral("mouse")).toString(), button - kStickUp);
        return;
    }
    if (button >= kRStickUp && button <= kRStickRight) {
        stickDir(m_profile.value(QStringLiteral("rightStick"), QStringLiteral("scroll")).toString(), button - kRStickUp);
        return;
    }

    // Active profile binding table (if populated).
    const QVariantMap bindings = m_profile.value(QStringLiteral("bindings")).toMap();
    if (!bindings.isEmpty()) {
        const QString bname = buttonNameFor(button);
        if (!bname.isEmpty()) emitAction(bindings.value(bname).toString(), pressed);
        return;
    }

    // Fallback default cursor bindings (e.g. setup/sign-in pointer before a profile is loaded).
    auto key = [&](quint32 keysym) { emitTrackedKey(keysym, pressed); };
    switch (button) {
    case SDL_GAMEPAD_BUTTON_SOUTH: case kTriggerRight: emitTrackedButton(1, pressed); break;
    case SDL_GAMEPAD_BUTTON_WEST: case kTriggerLeft: emitTrackedButton(3, pressed); break;
    case SDL_GAMEPAD_BUTTON_EAST: key(0xff1b); break;                       // Escape
    case SDL_GAMEPAD_BUTTON_NORTH: case SDL_GAMEPAD_BUTTON_START: key(0xff0d); break;  // Return
    case SDL_GAMEPAD_BUTTON_BACK: key(0xff08); break;                       // BackSpace
    case SDL_GAMEPAD_BUTTON_DPAD_UP: key(0xff52); break;
    case SDL_GAMEPAD_BUTTON_DPAD_DOWN: key(0xff54); break;
    case SDL_GAMEPAD_BUTTON_DPAD_LEFT: key(0xff51); break;
    case SDL_GAMEPAD_BUTTON_DPAD_RIGHT: key(0xff53); break;
    case SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER: key(0xff09); break;             // Tab
    case SDL_GAMEPAD_BUTTON_LEFT_SHOULDER:                                  // Shift+Tab
        if (pressed) emitTrackedKey(0xffe1, true);
        key(0xff09);
        if (!pressed) emitTrackedKey(0xffe1, false);
        break;
    default: break;
    }
}

void Gamepad::setTarget(QQuickWindow *w) {
    if (w != m_target) {
        if (m_repeatKey) release(m_repeatKey);
        m_target = w;
        // A dialog over a web page stops its pointer, and gives it back.
        disconnect(m_focusWatch);
        if (w) m_focusWatch = connect(w, &QQuickWindow::activeFocusItemChanged, this, &Gamepad::updatePointerTimer);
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

void Gamepad::registerKeyboard(QQuickItem *item) {
    if (!item) return;
    m_keyboards.removeIf([item](const QPointer<QQuickItem> &p) { return p.isNull() || p == item; });
    m_keyboards.append(item);
    updatePointerTimer();
}

void Gamepad::unregisterKeyboard(QQuickItem *item) {
    m_keyboards.removeIf([item](const QPointer<QQuickItem> &p) { return p.isNull() || p == item; });
    updatePointerTimer();
}

void Gamepad::closeKeyboards() {
    QQuickWindow *window = m_target;
    if (!window) return;                  // a game has the controller
    const auto keyboards = m_keyboards;   // closing one may unregister it
    for (const QPointer<QQuickItem> &kb : keyboards) {
        if (kb && kb->isVisible() && kb->window() == window)
            QMetaObject::invokeMethod(kb.data(), "closed");
    }
    syncKeyboard();
}

void Gamepad::syncKeyboard() {
    m_keyboards.removeIf([](const QPointer<QQuickItem> &p) { return p.isNull(); });
    if (m_repeatKey) {
        m_repeat.stop();
        m_repeatKey = 0;
    }
    updatePointerTimer();
}

bool Gamepad::tapGame(const QStringList &buttons, int durationMs) {
    auto *worker = static_cast<SdlWorker *>(m_worker);
    if (!worker->engineUp) return false;
    worker->tap(buttons, durationMs);
    return true;
}

void Gamepad::setKeyboard(bool v) {
    if (v == m_keyboard) return;
    m_keyboard = v;
    emit keyboardChanged();
}

bool Gamepad::deskInput(QObject *receiver, QEvent *event) {
    // Only what the window system sent: the pad's own presses are sent by us.
    if (!event->spontaneous()) return false;
    const auto type = event->type();
    if (type == QEvent::MouseButtonPress) {
        if (m_controllers.isEmpty()) setKeyboard(true);
        return false;
    }
    if (type != QEvent::KeyPress && type != QEvent::KeyRelease) return false;
    QQuickWindow *window = m_target;
    if (!window || receiver != window) return false;
    auto *e = static_cast<QKeyEvent *>(event);
    setKeyboard(true);
    if (e->modifiers() & (Qt::ControlModifier | Qt::AltModifier | Qt::MetaModifier)) return false;
    // An open on-screen keyboard: typed straight in (it tells by the text).
    if (QQuickItem *kb = activeKeyboard()) {
        QKeyEvent typed(type, e->key(), e->modifiers(), e->text(), e->isAutoRepeat());
        QCoreApplication::sendEvent(kb, &typed);
        return true;
    }
    const bool web = m_interceptor && m_interceptor->isVisible() && m_interceptor->window() == window && !webCovered();
    if (web) {      // the page has the keyboard; Escape still leaves it
        if (e->key() != Qt::Key_Escape) return false;
        sendKey(KeyB, type == QEvent::KeyPress, e->isAutoRepeat());
        return true;
    }
    if (const QObject *focus = QGuiApplication::focusObject()) {
        QInputMethodQueryEvent ask(Qt::ImEnabled);
        QCoreApplication::sendEvent(const_cast<QObject *>(focus), &ask);
        if (ask.value(Qt::ImEnabled).toBool()) return false;    // a text field
    }
    if (e->key() == Qt::Key_Home) {
        if (type == QEvent::KeyPress && !e->isAutoRepeat()) emit guidePressed();
        return true;
    }
    static const QHash<int, int> buttons{
        {Qt::Key_X, KeyX}, {Qt::Key_Y, KeyY},
        {Qt::Key_Q, KeyLB}, {Qt::Key_E, KeyRB}, {Qt::Key_PageUp, KeyLB}, {Qt::Key_PageDown, KeyRB},
        {Qt::Key_BracketLeft, KeyLT}, {Qt::Key_BracketRight, KeyRT},
        {Qt::Key_M, KeyStart}, {Qt::Key_V, KeySelect},
    };
    const int button = buttons.value(e->key());
    if (!button) return false;
    QKeyEvent pressed(type, button, Qt::NoModifier, QString(), e->isAutoRepeat());
    QCoreApplication::sendEvent(window, &pressed);
    return true;
}

void Gamepad::rumble(int id, int durationMs) { static_cast<SdlWorker *>(m_worker)->shake(id, durationMs); }

void Gamepad::onControllers(const QVariantList &list) {
    qCDebug(lcPad) << "controllers" << list.size();
    m_controllers = list;
    emit controllersChanged();
}

void Gamepad::onWorkerReady() {
    if (m_ready) return;
    m_ready = true;
    emit readyChanged();
}

void Gamepad::onTouchpad(int /*touchpad*/, int kind, float dx, float dy) {
    emit anyInput();
    if (m_passthrough && !activeKeyboard()) {
        if (m_mouseMode) {
            if (kind == 0) {
                emit pointerMotion(int(dx * 1200.0f), int(dy * 900.0f), true);
            } else if (kind == 1) {
                emit pointerButton(1, true);
                emit pointerButton(1, false);
            } else if (kind == 2 && std::abs(dy) > 0.015f) {
                const int btn = dy < 0 ? 4 : 5;
                emit pointerButton(btn, true);
                emit pointerButton(btn, false);
            }
        }
        return;
    }
    if (activeKeyboard() || webCovered()) return;
    if (kind == 0) {
        emit touchpadPointerUsed();
        if (itemPointer()) {
            const double nx = std::clamp(m_pointerPos.x() + double(dx) * m_pointerItem->width() * 0.9,
                                         0.0, m_pointerItem->width() - 1.0);
            const double ny = std::clamp(m_pointerPos.y() + double(dy) * m_pointerItem->height() * 0.9,
                                         0.0, m_pointerItem->height() - 1.0);
            const QPointF p(nx, ny);
            if (p != m_pointerPos) {
                m_pointerPos = p;
                emit pointerPosChanged();
                sendMouse(QEvent::MouseMove, Qt::NoButton, Qt::NoButton);
            }
        }
    } else if (kind == 1) {
        emit touchpadClicked();
    } else if (kind == 2 && itemPointer()) {
        QQuickWindow *window = m_pointerItem->window();
        const QPointF local = m_pointerItem->mapToScene(m_pointerPos);
        const int step = int(-dy * 900.0f);
        if (step != 0) {
            QWindowSystemInterface::handleWheelEvent(window, local, window->mapToGlobal(local),
                                                     QPoint(0, step), QPoint(0, step));
        }
    }
}

void Gamepad::onButton(int button, bool pressed, const QString &style) {
    qCDebug(lcPad) << "button" << button << pressed;
    const bool wasBlanked = m_blanked;
    if (pressed) { setKeyboard(false); emit anyInput(); }
    if (pressed && wasBlanked) { m_wakePresses.insert(button); return; }
    if (!pressed && m_wakePresses.remove(button)) return;
    if (button == kGuide) {
        const bool wasDown = std::exchange(m_guideDown, pressed);
        if (pressed) {
            m_guideHeldFired = false;
            m_guideHold.start();
        } else if (!wasDown) {      // given up already (onGuideLost)
        } else if (m_quickPointer) {
            endQuickPointer();      // neither the guide nor the power menu
        } else if (m_guideHold.isActive() || !m_guideHeldFired) {
            m_guideHold.stop();
            if (!m_guideHeldFired) emit guidePressed();
        }
        return;
    }
    if (button == SDL_GAMEPAD_BUTTON_WEST) {
        if (pressed && m_guideDown) {
            m_guideHold.stop();
            m_guideHeldFired = true;
            m_swallowXRelease = true;
            qCInfo(lcPad) << "guide+x: keyboard requested";
            emit guideKeyboardRequested();
            return;
        }
        if (!pressed && m_swallowXRelease) {
            m_swallowXRelease = false;
            return;
        }
    }
    // The on-screen keyboard comes first: while it is open over a running
    // game or launcher (Battle.net's sign-in), every button types on it and
    // none reaches the game as a mouse button.
    if (m_passthrough && !activeKeyboard()) {
        // Guide held and the right stick moved (F1): a pointer for as long
        // as Guide is held, before its hold opens the power menu.
        if (pressed && !m_quickPointer && m_guideHold.isActive()
            && button >= kRStickUp && button <= kRStickRight)
            startQuickPointer();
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
    case SDL_GAMEPAD_BUTTON_RIGHT_STICK:
        if (itemPointer()) key = KeyR3;
        else return;
        break;
    case SDL_GAMEPAD_BUTTON_DPAD_UP: case kStickUp: key = Qt::Key_Up; break;
    case SDL_GAMEPAD_BUTTON_DPAD_DOWN: case kStickDown: key = Qt::Key_Down; break;
    case SDL_GAMEPAD_BUTTON_DPAD_LEFT: case kStickLeft: key = Qt::Key_Left; break;
    case SDL_GAMEPAD_BUTTON_DPAD_RIGHT: case kStickRight: key = Qt::Key_Right; break;
    default: return;
    }
    pressed ? press(key) : release(key);
}

// Guide's controller went while it was held: neither the guide nor the power menu.
void Gamepad::onGuideLost() {
    if (m_wakePresses.remove(kGuide) || !m_guideDown) return;
    m_guideDown = false;
    m_guideHold.stop();
    if (m_quickPointer) endQuickPointer();
}

void Gamepad::startQuickPointer() {
    m_guideHold.stop();
    m_guideHeldFired = true;
    releaseAllVirtual();
    m_savedProfile = m_profile;
    m_savedMouseMode = m_mouseMode;
    m_profile = QVariantMap{
        {QStringLiteral("id"), QStringLiteral("quick-pointer")},
        {QStringLiteral("mode"), QStringLiteral("kbm")},
        {QStringLiteral("leftStick"), QStringLiteral("none")},
        {QStringLiteral("rightStick"), QStringLiteral("mouse")},
        {QStringLiteral("relativeMouse"), false},
        {QStringLiteral("mouseSpeed"), 1200},
        {QStringLiteral("bindings"), QVariantMap{
            {QStringLiteral("a"), QStringLiteral("mouse:1")}, {QStringLiteral("rt"), QStringLiteral("mouse:1")},
            {QStringLiteral("b"), QStringLiteral("mouse:3")}, {QStringLiteral("lt"), QStringLiteral("mouse:3")}}},
    };
    m_mouseMode = true;
    m_quickPointer = true;
    qCInfo(lcPad) << "quick pointer on";
    updatePointerTimer();   // grabs the pads too: the game sees none of it
}

void Gamepad::endQuickPointer() {
    releaseAllVirtual();
    m_profile = m_savedProfile;
    m_mouseMode = m_savedMouseMode;
    m_quickPointer = false;
    qCInfo(lcPad) << "quick pointer off";
    updatePointerTimer();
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

    if (QQuickItem *kb = activeKeyboard()) {
        QKeyEvent event(type, key, Qt::NoModifier, QString(), autoRepeat);
        QCoreApplication::sendEvent(kb, &event);
        return;
    }

    if (m_interceptor && m_interceptor->isVisible() && m_interceptor->window() == window && !webCovered()) {
        QKeyEvent event(type, key, Qt::NoModifier, QString(), autoRepeat);
        QCoreApplication::sendEvent(m_interceptor, &event);
        if (event.isAccepted()) return;
    }

    focusTarget();
    QKeyEvent event(type, key, Qt::NoModifier, QString(), autoRepeat);
    QCoreApplication::sendEvent(window, &event);
}

#include "gamepad.moc"
