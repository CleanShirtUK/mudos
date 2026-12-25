#include "boot.h"

#include <QCoreApplication>
#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QProcess>
#include <QQmlEngine>
#include <QRegularExpression>
#include <QSettings>
#include <QStandardPaths>
#include <QTimer>

#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>

namespace {
Boot *s_instance = nullptr;

// The Boot Loader Interface's variables (systemd's, which Limine implements).
const QString kLoaderGuid = QStringLiteral("4a67b082-0a4c-41cf-b6c7-440b29bb8c4f");

QString efiString(const QString &name) {
    const QString dir = qEnvironmentVariable("MUDOS_EFIVARS_DIR", QStringLiteral("/sys/firmware/efi/efivars"));
    QFile f(QStringLiteral("%1/%2-%3").arg(dir, name, kLoaderGuid));
    if (!f.open(QIODevice::ReadOnly)) return {};
    const QByteArray raw = f.readAll().mid(4);   // 4 bytes of attributes, then UTF-16LE
    return QString::fromUtf16(reinterpret_cast<const char16_t *>(raw.constData()), raw.size() / 2);
}

QString readTrimmed(const QString &path) {
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) return {};
    return QString::fromUtf8(f.readAll()).trimmed();
}

bool rejectedContains(const QString &path, const QString &id) {
    if (id.isEmpty()) return false;
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) return false;
    const QList<QByteArray> lines = f.readAll().split('\n');
    for (const QByteArray &line : lines) {
        if (line.isEmpty()) continue;
        const QString entry = QString::fromUtf8(line.split('\t').value(0)).trimmed();
        if (entry == id) return true;
    }
    return false;
}

int readBootRepairSnapshot() {
    const QString path = qEnvironmentVariable("MUDOS_BOOT_REPAIR_MARKER",
                                              QStringLiteral("/run/mudos-boot-repair-pending"));
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) return -1;
    for (const QByteArray &line : f.readAll().split('\n')) {
        if (line.startsWith("snapshot=")) {
            bool ok = false;
            const int snap = QString::fromUtf8(line.mid(9)).trimmed().toInt(&ok);
            if (ok && snap >= 0) return snap;
        }
    }
    return -1;
}

QString readBootRepairState(int bootedSnapshot) {
    const QString path = qEnvironmentVariable("MUDOS_BOOT_REPAIR_MARKER",
                                              QStringLiteral("/run/mudos-boot-repair-pending"));
    QFile f(path);
    if (!f.exists()) return {};
    if (!f.open(QIODevice::ReadOnly)) return QStringLiteral("invalid");
    for (const QByteArray &line : f.readAll().split('\n')) {
        if (line.startsWith("state=")) {
            const QString val = QString::fromUtf8(line.mid(6)).trimmed();
            if (val == QLatin1String("restore-in-progress"))
                return val;
            if (val == QLatin1String("repair-pending") ||
                val == QLatin1String("reboot-pending")) {
                if (bootedSnapshot < 0 || readBootRepairSnapshot() != bootedSnapshot)
                    return QStringLiteral("invalid");
                return val;
            }
            return QStringLiteral("invalid");
        }
    }
    return QStringLiteral("invalid");
}

// Where the session keeps its boot marker (see mudos-session).
QString stateDir() {
    return QStandardPaths::writableLocation(QStandardPaths::GenericStateLocation) + "/mudos";
}

// systemd-escape for a unit instance: "/" becomes "-", anything else that is
// not [A-Za-z0-9:_.] (and a leading ".") becomes \xNN.
QString unitEscape(const QString &s) {
    QString out;
    const QByteArray utf8 = s.toUtf8();
    for (int i = 0; i < utf8.size(); ++i) {
        const char c = utf8[i];
        if (c == '/') out += '-';
        else if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == ':' ||
                 c == '_' || (c == '.' && i > 0))
            out += QLatin1Char(c);
        else out += QStringLiteral("\\x%1").arg(uchar(c), 2, 16, QLatin1Char('0'));
    }
    return out;
}

int bootedSnapshotNow() {
    // The preview shell (MUDOS_READONLY) can pretend, for screenshots.
    if (qEnvironmentVariableIsSet("MUDOS_READONLY") && qEnvironmentVariableIsSet("MUDOS_PREVIEW_SNAPSHOT"))
        return qEnvironmentVariableIntValue("MUDOS_PREVIEW_SNAPSHOT");
    return Boot::snapshotIn(Boot::procLines(QStringLiteral("/proc/self/mountinfo")));
}

QString kernelName(const QString &kernel) {
    if (kernel.endsWith("-bc250")) return QStringLiteral("BC250 kernel");
    if (kernel.endsWith("-lts")) return QStringLiteral("long-term kernel");
    return QStringLiteral("standard kernel");
}
}  // namespace

// Files in /proc say their size is 0, so QFile::atEnd() is true before the
// first line is read: all of it at once.
QList<QByteArray> Boot::procLines(const QString &path) {
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) return {};
    return f.readAll().split('\n');
}

// The Snapper snapshot / is mounted from (mountinfo's root field
// /@/.snapshots/<N>/snapshot), or -1 on the main system.
int Boot::snapshotIn(const QList<QByteArray> &mountinfo) {
    static const QRegularExpression snap(QStringLiteral(R"(/\.?snapshots/(\d+)/snapshot$)"));
    for (const QByteArray &line : mountinfo) {
        const QList<QByteArray> cols = line.split(' ');
        if (cols.size() < 5 || cols[4] != "/") continue;
        const auto m = snap.match(QString::fromUtf8(cols[3]));
        return m.hasMatch() ? m.captured(1).toInt() : -1;
    }
    return -1;
}

Boot::Boot(bool standalone, QObject *parent) : QObject(parent), m_standalone(standalone) {
    s_instance = this;
    m_reason = qEnvironmentVariable("MUDOS_RECOVERY");
    if (m_standalone && m_reason.isEmpty()) m_reason = QStringLiteral("crashed");
    m_bootedSnapshot = bootedSnapshotNow();
    m_bootRepairState = readBootRepairState(m_bootedSnapshot);
    m_bootRepairNeeded = !m_bootRepairState.isEmpty();
    // The network: a default route is enough to say it is up (the providers'
    // own sign-ins say whether the internet answers).
    auto *timer = new QTimer(this);
    timer->setInterval(1000);
    connect(timer, &QTimer::timeout, this, &Boot::updateOnline);
    timer->start();
    updateOnline();
}

Boot *Boot::create(QQmlEngine *, QJSEngine *) {
    // main() owns it (on the stack). Without this the engine took ownership
    // and deleted it in ~QQmlEngine: every shell exit crashed in free().
    QQmlEngine::setObjectOwnership(s_instance, QQmlEngine::CppOwnership);
    return s_instance;
}

void Boot::updateOnline() {
    bool route = false;
    for (const QByteArray &line : procLines(QStringLiteral("/proc/net/route"))) {
        const QList<QByteArray> cols = line.simplified().split(' ');
        if (cols.size() > 2 && cols[1] == "00000000") { route = true; break; }
    }
    if (route != m_online) {
        m_online = route;
        emit onlineChanged();
    }
}

QString Boot::address() const {
    // A UDP "connect" only picks the route; nothing is sent.
    const int fd = ::socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) return {};
    sockaddr_in to{};
    to.sin_family = AF_INET;
    to.sin_port = htons(9);
    inet_pton(AF_INET, "192.0.2.1", &to.sin_addr);
    QString out;
    if (::connect(fd, reinterpret_cast<sockaddr *>(&to), sizeof to) == 0) {
        sockaddr_in me{};
        socklen_t len = sizeof me;
        char buf[INET_ADDRSTRLEN] = {};
        if (::getsockname(fd, reinterpret_cast<sockaddr *>(&me), &len) == 0 &&
            inet_ntop(AF_INET, &me.sin_addr, buf, sizeof buf))
            out = QString::fromLatin1(buf);
    }
    ::close(fd);
    return out;
}

QVariantList Boot::entries() const {
    return entriesOf(efiString("LoaderEntries").split(QChar(0), Qt::SkipEmptyParts),
                     efiString("LoaderEntrySelected").section(QChar(0), 0, 0));
}

// ids: "<system>.<kernel>" and "<system>.Snapshots.<N>-----<date>.<kernel>",
// the main system's kernel first (the BC-250's own wherever it is). What the
// system calls itself differs: CachyOS, or Arch-Linux on Mudos's own install.
QVariantList Boot::entriesOf(const QStringList &ids, const QString &selected) {
    static const QRegularExpression kernelId(QStringLiteral(R"(^([^.]+)\.(linux[^.]*)$)"));
    static const QRegularExpression snap(
        QStringLiteral(R"(\.Snapshots\.(\d+)-+(\d{4}-\d\d-\d\d)-(\d\d)-(\d\d)-\d\d\.(.+)$)"));
    QString system = selected.contains('.') ? selected.section('.', 0, 0) : QString();
    QString main;
    for (const QString &id : ids) {
        const auto m = kernelId.match(id);
        if (!m.hasMatch()) continue;
        if (system.isEmpty()) system = m.captured(1);
        if (m.captured(1) == system && (main.isEmpty() || (m.captured(2).endsWith("-bc250") && !main.endsWith("-bc250"))))
            main = m.captured(2);
    }
    QVariantList kernels;
    QMap<int, QVariantMap> snapshots;
    for (const QString &id : ids) {
        if (id.section('.', 0, 0) != system) continue;
        QVariantMap e{{"id", id}, {"current", id == selected}};
        if (const auto m = snap.match(id); m.hasMatch()) {
            // One row for each: with the main system's kernel if it has it.
            const int number = m.captured(1).toInt();
            const bool own = m.captured(5) == main;
            if (!own && (main.endsWith("-bc250") || snapshots.contains(number))) continue;
            const QDateTime when = QDateTime::fromString(m.captured(2) + " " + m.captured(3) + ":" + m.captured(4),
                                                         "yyyy-MM-dd HH:mm");
            e["title"] = "As it was on " + when.toString("d MMMM 'at' HH:mm");
            e["detail"] = "Snapshot " + m.captured(1) + ", read-only: for rescue";
            snapshots.insert(number, e);
        } else if (const auto k = kernelId.match(id); k.hasMatch()) {
            const QString kernel = k.captured(2);
            QString name = kernelName(kernel);
            name[0] = name[0].toUpper();
            e["title"] = name;
            e["detail"] = kernel == main ? "The normal start" : "The same system with CachyOS's " + kernelName(kernel);
            kernels.append(e);
        }
    }
    for (auto it = snapshots.cend(); it != snapshots.cbegin();) kernels.append(*--it);   // newest first
    return kernels;
}

// A read-only shell (MUDOS_READONLY: the preview beside the console, or the
// UI fuzzer) must not change the console: it gets the same polkit rights as
// the real one, so power, restart and mudos-helper actions stop here.
static bool readOnly(const char *what) {
    if (!qEnvironmentVariableIsSet("MUDOS_READONLY")) return false;
    qInfo("read-only shell: %s not done", what);
    return true;
}

void Boot::helper(const QString &action) {
    if (readOnly(qPrintable("mudos-helper " + action))) return;
    // Root's part (mudos-helper), which polkit lets the console user start.
    QProcess::startDetached("systemctl", {"start", "--no-block", "mudos-helper@" + unitEscape(action) + ".service"});
}

void Boot::finished() {
    if (readOnly("boot finished")) return;   // the real console's start is not ours to settle
    QFile::remove(stateDir() + "/boot-pending");
    // The first good start after a kernel update: keep the new kernel,
    // accept the intended fallback (matching both fallback marker and booted
    // entry), or clear a previously rejected build that just booted cleanly.
    const QString trial = qEnvironmentVariable("MUDOS_UPDATE_TRIAL", QStringLiteral("/var/lib/mudos/update-trial"));
    const QString rejected = qEnvironmentVariable("MUDOS_REJECTED_KERNEL", QStringLiteral("/var/lib/mudos/rejected-kernel"));
    const bool hasTrial = QFile::exists(trial);
    const bool hasRejected = QFile::exists(rejected);
    if (!hasTrial && !hasRejected) return;
    const QString selected = efiString(QStringLiteral("LoaderEntrySelected")).section(QChar(0), 0, 0);
    if (selected.isEmpty()) return;
    const QString trialId = hasTrial ? readTrimmed(trial) : QString();
    if (hasTrial && selected == trialId) {
        helper(QStringLiteral("trial-ok"));
        return;
    }
    // Check intended fallback BEFORE historical rejection cleanup so an older
    // rejection for the same loader ID (e.g. A1 rejected, A2 is fallback for B1)
    // never preempts trial-fallback-ok.
    if (hasTrial && m_reason == QLatin1String("update") && m_bootedSnapshot < 0) {
        const QString fallbackId = readTrimmed(trial + QStringLiteral("-fallback"));
        if (!fallbackId.isEmpty() && selected == fallbackId && selected != trialId) {
            const QString action = QStringLiteral("trial-fallback-ok");
            if (readOnly(qPrintable("mudos-helper " + action))) return;
            const QString unit = QStringLiteral("mudos-helper@") + unitEscape(action) + QStringLiteral(".service");
            auto *start = new QProcess(this);
            connect(start, &QProcess::errorOccurred, this, [this, start](QProcess::ProcessError error) {
                if (error != QProcess::FailedToStart) return;
                start->deleteLater();
                m_trialFallbackError = true;
                qWarning("mudos-helper trial-fallback-ok could not be started");
                emit trialFallbackFailed(0);
            });
            connect(start, &QProcess::finished, this, [this, start, unit](int code, QProcess::ExitStatus) {
                start->deleteLater();
                if (code == 0) return;
                QProcess show;
                show.start("systemctl", {"show", "-p", "ExecMainStatus", "--value", unit});
                show.waitForFinished(3000);
                const int status = show.readAllStandardOutput().trimmed().toInt();
                m_trialFallbackError = true;
                qWarning("mudos-helper trial-fallback-ok failed (exit %d)", status);
                emit trialFallbackFailed(status);
            });
            start->start("systemctl", {"start", unit});
            return;
        }
    }
    if (hasRejected && rejectedContains(rejected, selected)) {
        helper(QStringLiteral("trial-ok"));
    }
}

void Boot::setBootRepairState(const QString &state) {
    const bool needed = !state.isEmpty();
    if (needed == m_bootRepairNeeded && state == m_bootRepairState) return;
    m_bootRepairNeeded = needed;
    m_bootRepairState = state;
    emit bootRepairNeededChanged();
}

void Boot::syncBootRepairState() {
    const QString state = readBootRepairState(m_bootedSnapshot);
    if (!state.isEmpty()) setBootRepairState(state);
}

void Boot::startEntry(const QString &id) {
    // The player leaves this start on purpose: one that stood in recovery is
    // no unfinished start, and the next one, if it is good, goes to Home.
    if (!readOnly("boot entry")) QFile::remove(stateDir() + "/boot-pending");
    helper("boot:" + id);
}

void Boot::restoreSnapshot(int id) {
    if (id < 0 || id != m_bootedSnapshot) return;
    syncBootRepairState();
    if (m_bootRepairNeeded) {
        emit resetFailed(QStringLiteral("keep"), 5);
        return;
    }
    ask(QStringLiteral("restore-snapshot:%1").arg(id), QStringLiteral("keep"));
}

bool Boot::repairBootConfig() {
    if (m_bootedSnapshot < 0) {
        emit resetFailed(QStringLiteral("keep"), 2);
        return false;
    }
    syncBootRepairState();
    if (m_bootRepairState != QLatin1String("repair-pending") &&
        m_bootRepairState != QLatin1String("reboot-pending")) {
        emit resetFailed(QStringLiteral("keep"), 2);
        return false;
    }
    const int savedSnap = readBootRepairSnapshot();
    if (savedSnap != m_bootedSnapshot) {
        emit resetFailed(QStringLiteral("keep"), 2);
        return false;
    }
    ask(QStringLiteral("repair-boot-config"), QStringLiteral("keep"));
    return true;
}

void Boot::restartToRecovery() {
    if (readOnly("restart to recovery")) return;
    QDir().mkpath(stateDir());
    QFile f(stateDir() + "/recovery-next");
    if (f.open(QIODevice::WriteOnly)) f.close();
    restart();
}

void Boot::showBootMenuNextTime() { helper("bootmenu"); }
void Boot::textConsole() { helper("console"); }

void Boot::resetAppearance() {
    QSettings settings;
    settings.remove("appearance");
    settings.sync();
}

void Boot::restartConsole() {
    if (readOnly("console restart")) return;
    if (m_standalone) {
        // Starting the session stops this one (they conflict).
        QProcess::startDetached("systemctl", {"reset-failed", "mudos-session.service"});
        QProcess::startDetached("systemctl", {"start", "--no-block", "mudos-session.service"});
    } else {
        // reset-failed first: a crash-looped service refuses a plain restart.
        QProcess::startDetached("sh", {"-c", "systemctl --user reset-failed mudosd.service; "
                                             "systemctl --user restart mudosd.service"});
        QCoreApplication::exit(0);   // the session starts again around a new shell
    }
}

void Boot::coresStock() {
    helper("bc250-cores:stock");
    helper("bc250-safe-defaults");
}
void Boot::coresRetry() { helper("bc250-cores:retry"); }
// Both run as root (mudos-reset through mudos-helper) and end in a restart.
void Boot::resetMudos() { reset("settings"); }
bool Boot::hasInstaller() const {
    // Both marks, as mudos-reset asks (use_on_disk_installer): with only the
    // first it would erase in place, not start the installer.
    return QFile::exists("/usr/lib/mudos/recovery-installed") && QFile::exists("/usr/lib/mudos/recovery-boot-safe");
}

// "erase", not "factory": that one is for older shells, and starts the
// installer (or refuses) wherever one was ever kept.
void Boot::factoryRestore() { reset("erase"); }
// The installer asks before it erases anything; without a good one this does
// nothing, and never erases in place as "factory" does.
void Boot::reinstall() { reset("reinstall"); }

// Waits for the answer, to say so when nothing came of it (a restart is the
// answer when it did). exit code: mudos-reset's, 0 when it never ran.
void Boot::reset(const QString &mode) { ask("mudos-reset:" + mode, mode); }

void Boot::ask(const QString &action, const QString &mode) {
    if (readOnly(qPrintable("mudos-helper " + action))) {
        if (qEnvironmentVariableIsSet("MUDOS_PREVIEW_RESET_EXIT"))   // for pictures of it
            QTimer::singleShot(500, this, [this, mode] { emit resetFailed(mode, qEnvironmentVariableIntValue("MUDOS_PREVIEW_RESET_EXIT")); });
        return;
    }
    const QString unit = "mudos-helper@" + unitEscape(action) + ".service";
    auto *start = new QProcess(this);
    connect(start, &QProcess::errorOccurred, this, [this, start, mode](QProcess::ProcessError error) {
        if (error != QProcess::FailedToStart) return;   // else finished() follows
        start->deleteLater();
        emit resetFailed(mode, 0);
    });
    connect(start, &QProcess::finished, this, [this, start, mode, unit](int code, QProcess::ExitStatus) {
        start->deleteLater();
        if (code == 0) {
            if (mode == QLatin1String("keep")) setBootRepairState(readBootRepairState(m_bootedSnapshot));
            return;
        }
        QProcess show;
        show.start("systemctl", {"show", "-p", "ExecMainStatus", "--value", unit});
        show.waitForFinished(3000);
        const int status = show.readAllStandardOutput().trimmed().toInt();
        if (mode == QLatin1String("keep") && status == 5) {
            const QString state = readBootRepairState(m_bootedSnapshot);
            setBootRepairState(state.isEmpty() ? QStringLiteral("repair-pending") : state);
        }
        emit resetFailed(mode, status);
    });
    start->start("systemctl", {"start", unit});
}

void Boot::restart() {
    if (readOnly("reboot")) return;
    QProcess::startDetached("systemctl", {"reboot"});
}
void Boot::powerOff() {
    if (readOnly("power off")) return;
    QProcess::startDetached("systemctl", {"poweroff"});
}
