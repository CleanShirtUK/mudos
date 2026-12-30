#pragma once

#include <QMutex>
#include <QQuickAsyncImageProvider>
#include <QSet>
#include <QString>
#include <QThread>
#include <QThreadPool>

#include <atomic>

class ArtFetcher;

// image://art/<percent-encoded http(s) URL>: multi-threaded disk-cached
// thumbnail provider with pre-scaled JPEG/WebP output, persistent 404 caching,
// and SteamGridDB /thumb/ fast-path for cover-sized requests.
class ArtProvider : public QQuickAsyncImageProvider {
public:
    ArtProvider();
    ~ArtProvider() override;

    QQuickImageResponse *requestImageResponse(const QString &id, const QSize &requestedSize) override;

    bool isKnownMissing(const QString &url, const QString &missingPath);
    void markMissing(const QString &url, const QString &missingPath);
    bool isShuttingDown() const { return m_shuttingDown.load(); }

    QString cacheDir() const { return m_cacheDir; }
    QThreadPool *decodePool() { return &m_decodePool; }

private:
    QString m_cacheDir;
    QThreadPool m_decodePool;
    QThread m_netThread;
    ArtFetcher *m_fetcher = nullptr;
    QMutex m_missingMutex;
    QSet<QString> m_missingMem;
    std::atomic_bool m_shuttingDown{false};
};
