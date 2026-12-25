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
    QFile f(QStringLiteral("/sys/firmware/efi/efivars/%1-%2").arg(name, kLoaderGuid));
    if (!f.open(QIODevice::ReadOnly)) return {};
    const QByteArray raw = f.readAll().mid(4);   // 4 bytes of attributes, then UTF-16LE
    return QString::fromUtf16(reinterpret_cast<const char16_t *>(raw.constData()), raw.size() / 2);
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

// The Snapper snapshot / is mounted from (mountinfo's root field
// /@/.snapshots/<N>/snapshot), or -1 on the main system.
int snapshotFromMountinfo() {
    // The preview shell (MUDOS_READONLY) can pretend, for screenshots.
    if (qEnvironmentVariableIsSet("MUDOS_READONLY") && qEnvironmentVariableIsSet("MUDOS_PREVIEW_SNAPSHOT"))
        return qEnvironmentVariableIntValue("MUDOS_PREVIEW_SNAPSHOT");
    QFile f(QStringLiteral("/proc/self/mountinfo"));
    if (!f.open(QIODevice::ReadOnly)) return -1;
    static const QRegularExpression snap(QStringLiteral(R"(/\.?snapshots/(\d+)/snapshot$)"));
    while (!f.atEnd()) {
        const QList<QByteArray> cols = f.readLine().split(' ');
        if (cols.size() < 5 || cols[4] != "/") continue;
        const auto m = snap.match(QString::fromUtf8(cols[3]));
        return m.hasMatch() ? m.captured(1).toInt() : -1;
    }
    return -1;
}

QString kernelName(const QString &kernel) {
    if (kernel.endsWith("-bc250")) return QStringLiteral("BC250 kernel");
    if (kernel.endsWith("-lts")) return QStringLiteral("long-term kernel");
    return QStringLiteral("standard kernel");
}
}  // namespace

Boot::Boot(bool standalone, QObject *parent) : QObject(parent), m_standalone(standalone) {
    s_instance = this;
    m_reason = qEnvironmentVariable("MUDOS_RECOVERY");
    if (m_standalone && m_reason.isEmpty()) m_reason = QStringLiteral("crashed");
    m_bootedSnapshot = snapshotFromMountinfo();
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
    QFile f(QStringLiteral("/proc/net/route"));
    bool route = false;
    if (f.open(QIODevice::ReadOnly)) {
        f.readLine();   // header
        while (!f.atEnd()) {
            const QList<QByteArray> cols = f.readLine().simplified().split(' ');
            if (cols.size() > 2 && cols[1] == "00000000") { route = true; break; }
        }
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
    const QString selected = efiString("LoaderEntrySelected").section(QChar(0), 0, 0);
    static const QRegularExpression snap(
        QStringLiteral(R"(\.Snapshots\.(\d+)-+(\d{4}-\d\d-\d\d)-(\d\d)-(\d\d)-\d\d\.(.+)$)"));
    QVariantList kernels, snapshots;
    for (const QString &id : efiString("LoaderEntries").split(QChar(0), Qt::SkipEmptyParts)) {
        QVariantMap e{{"id", id}, {"current", id == selected}};
        if (const auto m = snap.match(id); m.hasMatch()) {
            // Snapshots of the BC250 kernel only: the others are the same day again.
            if (!m.captured(5).endsWith("-bc250")) continue;
            const QDateTime when = QDateTime::fromString(m.captured(2) + " " + m.captured(3) + ":" + m.captured(4),
                                                         "yyyy-MM-dd HH:mm");
            e["title"] = "As it was on " + when.toString("d MMMM 'at' HH:mm");
            e["detail"] = "Snapshot " + m.captured(1) + ", read-only: for rescue";
            e["order"] = m.captured(1).toInt();
            snapshots.append(e);
        } else if (id.startsWith("CachyOS.") && id.count('.') == 1) {
            const QString kernel = id.section('.', 1);
            QString name = kernelName(kernel);
            name[0] = name[0].toUpper();
            e["title"] = name;
            e["detail"] = kernel.endsWith("-bc250") ? "The normal start" : "The same system with CachyOS's " + kernelName(kernel);
            kernels.append(e);
        }
    }
    std::sort(snapshots.begin(), snapshots.end(),
              [](const QVariant &a, const QVariant &b) { return a.toMap()["order"].toInt() > b.toMap()["order"].toInt(); });
    return kernels + snapshots;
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
    // The first good start after a kernel update: keep the new kernel.
    if (QFile::exists("/var/lib/mudos/update-trial")) helper("trial-ok");
}

void Boot::startEntry(const QString &id) { helper("boot:" + id); }

void Boot::restoreSnapshot(int id) {
    if (id < 0 || id != m_bootedSnapshot) return;
    helper(QStringLiteral("restore-snapshot:%1").arg(id));
}

void Boot::restartToRecovery() {
    if (readOnly("restart to recovery")) return;
    QDir().mkpath(stateDir());
    QFile f(stateDir() + "/recovery-next");
    f.open(QIODevice::WriteOnly);
    f.close();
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
void Boot::reset(const QString &mode) {
    if (readOnly(qPrintable("mudos-reset " + mode))) {
        if (qEnvironmentVariableIsSet("MUDOS_PREVIEW_RESET_EXIT"))   // for pictures of it
            QTimer::singleShot(500, this, [this, mode] { emit resetFailed(mode, qEnvironmentVariableIntValue("MUDOS_PREVIEW_RESET_EXIT")); });
        return;
    }
    const QString unit = "mudos-helper@" + unitEscape("mudos-reset:" + mode) + ".service";
    auto *start = new QProcess(this);
    connect(start, &QProcess::errorOccurred, this, [this, start, mode](QProcess::ProcessError error) {
        if (error != QProcess::FailedToStart) return;   // else finished() follows
        start->deleteLater();
        emit resetFailed(mode, 0);
    });
    connect(start, &QProcess::finished, this, [this, start, mode, unit](int code, QProcess::ExitStatus) {
        start->deleteLater();
        if (code == 0) return;
        QProcess show;
        show.start("systemctl", {"show", "-p", "ExecMainStatus", "--value", unit});
        show.waitForFinished(3000);
        emit resetFailed(mode, show.readAllStandardOutput().trimmed().toInt());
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
