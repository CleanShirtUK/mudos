#include "artprovider.h"

#include <QBuffer>
#include <QCryptographicHash>
#include <QDateTime>
#include <QDir>
#include <QDirIterator>
#include <QFile>
#include <QFileInfo>
#include <QImage>
#include <QImageReader>
#include <QImageWriter>
#include <QMetaObject>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QRandomGenerator>
#include <QRegularExpression>
#include <QRunnable>
#include <QStandardPaths>
#include <QTimer>
#include <QUrl>

#include <algorithm>
#include <memory>

namespace {

constexpr qint64 kMaxCacheBytes = 512LL * 1024 * 1024;
constexpr qint64 kPruneTargetBytes = 400LL * 1024 * 1024;
constexpr qint64 kMissingTtlSecs = 7LL * 86400;
constexpr int kTransferTimeoutMs = 15000;

QString sha256Hex(const QString &url) {
    return QString::fromLatin1(QCryptographicHash::hash(url.toUtf8(), QCryptographicHash::Sha256).toHex());
}

QSize normalizedTarget(const QSize &requested) {
    if (!requested.isValid() || requested.width() <= 0 || requested.height() <= 0) {
        return QSize(600, 900);
    }
    return QSize(std::clamp(requested.width(), 1, 1920),
                 std::clamp(requested.height(), 1, 1080));
}

QString thumbCachePath(const QString &cacheDir, const QString &hash, const QSize &target) {
    return QStringLiteral("%1/%2/%3_%4x%5.img")
        .arg(cacheDir, hash.left(2), hash, QString::number(target.width()), QString::number(target.height()));
}

QString missingCachePath(const QString &cacheDir, const QString &hash) {
    return QStringLiteral("%1/404/%2/%3.404").arg(cacheDir, hash.left(2), hash);
}

QString steamGridThumbUrl(const QString &url, const QSize &target) {
    if (std::max(target.width(), target.height()) > 600) {
        return QString();
    }
    static const QRegularExpression re(
        QStringLiteral("^https://cdn2\\.steamgriddb\\.com/grid/([a-f0-9]+)\\.(?:png|jpe?g|webp)$"),
        QRegularExpression::CaseInsensitiveOption);
    const QRegularExpressionMatch m = re.match(url);
    if (!m.hasMatch()) {
        return QString();
    }
    return QStringLiteral("https://cdn2.steamgriddb.com/thumb/%1.jpg").arg(m.captured(1));
}

bool supportsWebpWrite() {
    static const bool ok = QImageWriter::supportedImageFormats().contains("webp");
    return ok;
}

QImage decodeAndScale(QIODevice *device, const QSize &target, bool *ok = nullptr) {
    QImageReader reader(device);
    reader.setAutoTransform(true);
    const QSize srcSize = reader.size();
    const QByteArray fmt = reader.format().toLower();
    const bool needsScale = srcSize.isValid()
        && (srcSize.width() > target.width() || srcSize.height() > target.height());

    QSize scaledSize;
    if (needsScale) {
        scaledSize = srcSize.scaled(target, Qt::KeepAspectRatioByExpanding);
        const int cap = std::max(target.width(), target.height()) * 2;
        if (scaledSize.width() > cap || scaledSize.height() > cap) {
            scaledSize = scaledSize.scaled(cap, cap, Qt::KeepAspectRatio);
        }
        // Fast DCT downscale for JPEG inputs.
        if (fmt == "jpeg" || fmt == "jpg") {
            reader.setScaledSize(scaledSize);
        }
    }

    QImage img = reader.read();
    if (img.isNull()) {
        if (ok) *ok = false;
        return QImage();
    }
    if (needsScale && scaledSize.isValid() && (img.width() > scaledSize.width() + 2 || img.height() > scaledSize.height() + 2)) {
        img = img.scaled(scaledSize, Qt::IgnoreAspectRatio, Qt::SmoothTransformation);
    }
    if (ok) *ok = true;
    return img;
}

void writeAtomicThumb(const QString &path, const QImage &img) {
    if (img.isNull()) return;
    QDir().mkpath(QFileInfo(path).path());
    const QString tmp = QStringLiteral("%1.%2.tmp").arg(path, QString::number(QRandomGenerator64::global()->generate(), 16));
    const char *format = "JPEG";
    int quality = 85;
    if (img.hasAlphaChannel()) {
        if (supportsWebpWrite()) {
            format = "WEBP";
            quality = 85;
        } else {
            format = "PNG";
            quality = -1;
        }
    }
    QFile file(tmp);
    if (!file.open(QIODevice::WriteOnly)) {
        return;
    }
    QImageWriter writer(&file, format);
    if (quality >= 0) writer.setQuality(quality);
    const bool written = writer.write(img);
    file.close();
    if (!written) {
        QFile::remove(tmp);
        return;
    }
    if (!QFile::rename(tmp, path)) {
        QFile::remove(path);
        if (!QFile::rename(tmp, path)) {
            QFile::remove(tmp);
        }
    }
}

void pruneCacheDir(const QString &cacheDir, const std::atomic_bool *shuttingDown) {
    struct Entry {
        QString path;
        qint64 size;
        qint64 mtime;
    };
    QVector<Entry> entries;
    qint64 total = 0;
    QDirIterator it(cacheDir, QDir::Files, QDirIterator::Subdirectories);
    while (it.hasNext()) {
        if (shuttingDown && shuttingDown->load()) return;
        it.next();
        const QFileInfo fi = it.fileInfo();
        const QString name = fi.fileName();
        if (name.endsWith(QStringLiteral(".tmp"))) {
            QFile::remove(fi.filePath());
            continue;
        }
        const qint64 sz = fi.size();
        total += sz;
        entries.push_back({fi.filePath(), sz, fi.lastModified().toSecsSinceEpoch()});
    }
    if (total <= kMaxCacheBytes) return;
    std::sort(entries.begin(), entries.end(), [](const Entry &a, const Entry &b) {
        return a.mtime < b.mtime;
    });
    for (const Entry &e : entries) {
        if (total <= kPruneTargetBytes) break;
        if (shuttingDown && shuttingDown->load()) return;
        if (QFile::remove(e.path)) {
            total -= e.size;
        }
    }
}

class ArtResponse;

struct ResponseSlot {
    QMutex lock;
    ArtResponse *response = nullptr;
    bool cancelled = false;
    bool done = false;

    bool isCancelled() {
        QMutexLocker locker(&lock);
        return cancelled || done || !response;
    }
};

class ArtResponse : public QQuickImageResponse {
public:
    ArtResponse() : m_slot(std::make_shared<ResponseSlot>()) {
        m_slot->response = this;
    }

    ~ArtResponse() override {
        QMutexLocker locker(&m_slot->lock);
        m_slot->response = nullptr;
        m_slot->cancelled = true;
    }

    std::shared_ptr<ResponseSlot> slot() const { return m_slot; }

    QQuickTextureFactory *textureFactory() const override {
        QMutexLocker locker(&m_dataLock);
        if (m_image.isNull()) return nullptr;
        return QQuickTextureFactory::textureFactoryForImage(m_image);
    }

    QString errorString() const override {
        QMutexLocker locker(&m_dataLock);
        return m_error;
    }

    void cancel() override {
        QMutexLocker locker(&m_slot->lock);
        m_slot->cancelled = true;
        if (!m_slot->done) {
            m_slot->done = true;
            emit finished();
        }
    }

    static void deliverImage(const std::shared_ptr<ResponseSlot> &slot, const QImage &image) {
        QMutexLocker locker(&slot->lock);
        if (slot->cancelled || slot->done || !slot->response) return;
        slot->done = true;
        {
            QMutexLocker dl(&slot->response->m_dataLock);
            slot->response->m_image = image;
        }
        emit slot->response->finished();
    }

    static void deliverError(const std::shared_ptr<ResponseSlot> &slot, const QString &error) {
        QMutexLocker locker(&slot->lock);
        if (slot->cancelled || slot->done || !slot->response) return;
        slot->done = true;
        {
            QMutexLocker dl(&slot->response->m_dataLock);
            slot->response->m_error = error;
        }
        emit slot->response->finished();
    }

private:
    std::shared_ptr<ResponseSlot> m_slot;
    mutable QMutex m_dataLock;
    QImage m_image;
    QString m_error;
};

struct Waiter {
    std::shared_ptr<ResponseSlot> slot;
    QString cachePath;
    QSize targetSize;
};

class DecodeBytesTask : public QRunnable {
public:
    DecodeBytesTask(ArtProvider *provider, QByteArray data, QList<Waiter> waiters)
        : m_provider(provider), m_data(std::move(data)), m_waiters(std::move(waiters)) {
        setAutoDelete(true);
    }

    void run() override {
        if (m_provider->isShuttingDown()) return;
        for (const Waiter &w : m_waiters) {
            if (m_provider->isShuttingDown()) return;
            if (w.slot->isCancelled()) continue;
            QBuffer buf(&m_data);
            buf.open(QIODevice::ReadOnly);
            bool ok = false;
            const QImage img = decodeAndScale(&buf, w.targetSize, &ok);
            if (!ok || img.isNull()) {
                ArtResponse::deliverError(w.slot, QStringLiteral("Failed to decode image"));
                continue;
            }
            writeAtomicThumb(w.cachePath, img);
            ArtResponse::deliverImage(w.slot, img);
        }
    }

private:
    ArtProvider *m_provider;
    QByteArray m_data;
    QList<Waiter> m_waiters;
};

}  // namespace

class ArtFetcher : public QObject {
    Q_OBJECT
public:
    explicit ArtFetcher(ArtProvider *provider) : m_provider(provider) {}

public slots:
    void init() {
        m_nam = new QNetworkAccessManager(this);
        m_nam->setTransferTimeout(kTransferTimeoutMs);
        m_nam->setRedirectPolicy(QNetworkRequest::NoLessSafeRedirectPolicy);
        m_abortTimer = new QTimer(this);
        m_abortTimer->setInterval(200);
        connect(m_abortTimer, &QTimer::timeout, this, &ArtFetcher::checkCancelled);
    }

    void fetch(const QString &origUrl, const QString &missingPath, const QString &cachePath,
               const QSize &targetSize, const std::shared_ptr<ResponseSlot> &slot) {
        if (!m_nam || m_provider->isShuttingDown()) {
            ArtResponse::deliverError(slot, QStringLiteral("Shutting down"));
            return;
        }
        if (slot->isCancelled()) return;

        auto it = m_inFlight.find(origUrl);
        if (it != m_inFlight.end()) {
            it->waiters.push_back({slot, cachePath, targetSize});
            return;
        }

        const QString thumb = steamGridThumbUrl(origUrl, targetSize);
        Pending pending;
        pending.origUrl = origUrl;
        pending.missingPath = missingPath;
        pending.tryingThumb = !thumb.isEmpty();
        pending.waiters.push_back({slot, cachePath, targetSize});
        m_inFlight.insert(origUrl, std::move(pending));
        startReply(origUrl, thumb.isEmpty() ? origUrl : thumb);
        if (m_abortTimer && !m_abortTimer->isActive()) m_abortTimer->start();
    }

    void shutdown() {
        if (m_abortTimer) m_abortTimer->stop();
        const auto keys = m_inFlight.keys();
        for (const QString &k : keys) {
            Pending p = m_inFlight.take(k);
            if (p.reply) {
                p.reply->disconnect(this);
                p.reply->abort();
                p.reply->deleteLater();
            }
            for (const Waiter &w : p.waiters) {
                ArtResponse::deliverError(w.slot, QStringLiteral("Shutting down"));
            }
        }
        delete m_nam;
        m_nam = nullptr;
    }

private:
    struct Pending {
        QString origUrl;
        QString missingPath;
        bool tryingThumb = false;
        QNetworkReply *reply = nullptr;
        QList<Waiter> waiters;
    };

    void startReply(const QString &origUrl, const QString &fetchUrl) {
        auto it = m_inFlight.find(origUrl);
        if (it == m_inFlight.end() || !m_nam) return;

        QNetworkRequest req{QUrl(fetchUrl)};
        req.setAttribute(QNetworkRequest::Http2AllowedAttribute, true);
        req.setAttribute(QNetworkRequest::RedirectPolicyAttribute, QNetworkRequest::NoLessSafeRedirectPolicy);
        req.setTransferTimeout(kTransferTimeoutMs);
        req.setHeader(QNetworkRequest::UserAgentHeader, QStringLiteral("mudos-shell"));
        QNetworkReply *reply = m_nam->get(req);
        it->reply = reply;

        connect(reply, &QNetworkReply::finished, this, [this, origUrl, reply] {
            onFinished(origUrl, reply);
        });
    }

    void onFinished(const QString &origUrl, QNetworkReply *reply) {
        reply->deleteLater();
        auto it = m_inFlight.find(origUrl);
        if (it == m_inFlight.end() || it->reply != reply) {
            return;
        }
        it->reply = nullptr;

        const bool hasLive = std::any_of(it->waiters.cbegin(), it->waiters.cend(),
                                         [](const Waiter &w) { return !w.slot->isCancelled(); });
        if (!hasLive) {
            m_inFlight.erase(it);
            stopTimerIfIdle();
            return;
        }

        const int httpStatus = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
        if (reply->error() != QNetworkReply::NoError) {
            if (it->tryingThumb) {
                it->tryingThumb = false;
                startReply(origUrl, origUrl);
                return;
            }
            Pending p = m_inFlight.take(origUrl);
            stopTimerIfIdle();
            if (httpStatus == 404 || httpStatus == 410 || httpStatus == 403) {
                m_provider->markMissing(p.origUrl, p.missingPath);
            }
            const QString err = reply->errorString();
            for (const Waiter &w : p.waiters) {
                ArtResponse::deliverError(w.slot, err);
            }
            return;
        }

        QByteArray data = reply->readAll();
        if (data.isEmpty()) {
            if (it->tryingThumb) {
                it->tryingThumb = false;
                startReply(origUrl, origUrl);
                return;
            }
            Pending p = m_inFlight.take(origUrl);
            stopTimerIfIdle();
            for (const Waiter &w : p.waiters) {
                ArtResponse::deliverError(w.slot, QStringLiteral("Empty image response"));
            }
            return;
        }

        Pending p = m_inFlight.take(origUrl);
        stopTimerIfIdle();
        if (m_provider->isShuttingDown()) return;
        m_provider->decodePool()->start(new DecodeBytesTask(m_provider, std::move(data), std::move(p.waiters)));
    }

    void checkCancelled() {
        for (auto it = m_inFlight.begin(); it != m_inFlight.end();) {
            const bool hasLive = std::any_of(it->waiters.cbegin(), it->waiters.cend(),
                                             [](const Waiter &w) { return !w.slot->isCancelled(); });
            if (!hasLive) {
                QNetworkReply *reply = it->reply;
                it = m_inFlight.erase(it);
                if (reply) {
                    reply->disconnect(this);
                    reply->abort();
                    reply->deleteLater();
                }
            } else {
                ++it;
            }
        }
        stopTimerIfIdle();
    }

    void stopTimerIfIdle() {
        if (m_inFlight.isEmpty() && m_abortTimer && m_abortTimer->isActive()) {
            m_abortTimer->stop();
        }
    }

    ArtProvider *m_provider;
    QNetworkAccessManager *m_nam = nullptr;
    QTimer *m_abortTimer = nullptr;
    QHash<QString, Pending> m_inFlight;
};

namespace {

class LookupTask : public QRunnable {
public:
    LookupTask(ArtProvider *provider, ArtFetcher *fetcher, QString url, QString hash,
               QSize target, std::shared_ptr<ResponseSlot> slot)
        : m_provider(provider), m_fetcher(fetcher), m_url(std::move(url)),
          m_hash(std::move(hash)), m_target(target), m_slot(std::move(slot)) {
        setAutoDelete(true);
    }

    void run() override {
        if (m_provider->isShuttingDown() || m_slot->isCancelled()) return;
        const QString cachePath = thumbCachePath(m_provider->cacheDir(), m_hash, m_target);
        if (QFileInfo::exists(cachePath)) {
            QImageReader reader(cachePath);
            const QImage img = reader.read();
            if (!img.isNull()) {
                ArtResponse::deliverImage(m_slot, img);
                return;
            }
            QFile::remove(cachePath);
        }
        const QString missingPath = missingCachePath(m_provider->cacheDir(), m_hash);
        if (m_provider->isKnownMissing(m_url, missingPath)) {
            ArtResponse::deliverError(m_slot, QStringLiteral("Artwork not found"));
            return;
        }
        if (m_provider->isShuttingDown() || m_slot->isCancelled()) return;
        QMetaObject::invokeMethod(m_fetcher, "fetch", Qt::QueuedConnection,
                                  Q_ARG(QString, m_url),
                                  Q_ARG(QString, missingPath),
                                  Q_ARG(QString, cachePath),
                                  Q_ARG(QSize, m_target),
                                  Q_ARG(std::shared_ptr<ResponseSlot>, m_slot));
    }

private:
    ArtProvider *m_provider;
    ArtFetcher *m_fetcher;
    QString m_url;
    QString m_hash;
    QSize m_target;
    std::shared_ptr<ResponseSlot> m_slot;
};

}  // namespace

ArtProvider::ArtProvider()
    : m_cacheDir(QStandardPaths::writableLocation(QStandardPaths::CacheLocation) + QStringLiteral("/art-thumbs")) {
    qRegisterMetaType<std::shared_ptr<ResponseSlot>>("std::shared_ptr<ResponseSlot>");
    QDir().mkpath(m_cacheDir);
    const int threads = std::clamp(QThread::idealThreadCount(), 4, 8);
    m_decodePool.setMaxThreadCount(threads);

    m_fetcher = new ArtFetcher(this);
    m_fetcher->moveToThread(&m_netThread);
    QObject::connect(&m_netThread, &QThread::finished, m_fetcher, &QObject::deleteLater);
    m_netThread.start();
    QMetaObject::invokeMethod(m_fetcher, "init", Qt::BlockingQueuedConnection);

    m_decodePool.start(QRunnable::create([dir = m_cacheDir, this] {
        pruneCacheDir(dir, &m_shuttingDown);
    }), -1);
}

ArtProvider::~ArtProvider() {
    m_shuttingDown.store(true);
    if (m_fetcher && m_netThread.isRunning()) {
        QMetaObject::invokeMethod(m_fetcher, "shutdown", Qt::BlockingQueuedConnection);
        m_netThread.quit();
        m_netThread.wait();
    }
    m_decodePool.waitForDone();
}

bool ArtProvider::isKnownMissing(const QString &url, const QString &missingPath) {
    {
        QMutexLocker locker(&m_missingMutex);
        if (m_missingMem.contains(url)) return true;
    }
    const QFileInfo fi(missingPath);
    if (!fi.exists()) return false;
    const qint64 age = fi.lastModified().secsTo(QDateTime::currentDateTimeUtc());
    if (age >= 0 && age < kMissingTtlSecs) {
        QMutexLocker locker(&m_missingMutex);
        m_missingMem.insert(url);
        return true;
    }
    QFile::remove(missingPath);
    return false;
}

void ArtProvider::markMissing(const QString &url, const QString &missingPath) {
    {
        QMutexLocker locker(&m_missingMutex);
        m_missingMem.insert(url);
    }
    QDir().mkpath(QFileInfo(missingPath).path());
    QFile file(missingPath);
    if (file.open(QIODevice::WriteOnly)) {
        file.close();
    }
}

QQuickImageResponse *ArtProvider::requestImageResponse(const QString &id, const QSize &requestedSize) {
    auto *response = new ArtResponse();
    const QString url = QUrl::fromPercentEncoding(id.toUtf8());
    if (m_shuttingDown.load() || !(url.startsWith(QStringLiteral("http://")) || url.startsWith(QStringLiteral("https://")))) {
        ArtResponse::deliverError(response->slot(), QStringLiteral("Invalid artwork URL"));
        return response;
    }
    const QSize target = normalizedTarget(requestedSize);
    const QString hash = sha256Hex(url);
    m_decodePool.start(new LookupTask(this, m_fetcher, url, hash, target, response->slot()));
    return response;
}

#include "artprovider.moc"
