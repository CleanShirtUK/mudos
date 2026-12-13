#pragma once

#include <QMutex>
#include <QObject>
#include <QPointer>
#include <QQmlEngine>
#include <QUrl>
#include <QVariantMap>
#include <QWebEngineUrlRequestInterceptor>

class QQuickWebEngineProfile;

// Extra HTTP headers for one page: added to the top-level request for `url`
// in `profile`'s views, and to nothing else (not its images or scripts, not
// the pages it goes on to). A sign-in page some backends host here needs
// them (Microsoft's, for Xbox); a plain web view cannot set request headers.
class RequestHeaders : public QWebEngineUrlRequestInterceptor
{
    Q_OBJECT
    QML_ELEMENT
    Q_PROPERTY(QObject *profile READ profile WRITE setProfile NOTIFY profileChanged)
    Q_PROPERTY(QUrl url READ url WRITE setUrl NOTIFY urlChanged)
    Q_PROPERTY(QVariantMap headers READ headers WRITE setHeaders NOTIFY headersChanged)

public:
    explicit RequestHeaders(QObject *parent = nullptr);
    ~RequestHeaders() override;

    QObject *profile() const;
    void setProfile(QObject *profile);
    QUrl url() const;
    void setUrl(const QUrl &url);
    QVariantMap headers() const;
    void setHeaders(const QVariantMap &headers);

    void interceptRequest(QWebEngineUrlRequestInfo &info) override;

signals:
    void profileChanged();
    void urlChanged();
    void headersChanged();

private:
    QPointer<QQuickWebEngineProfile> m_profile;
    mutable QMutex m_lock;      // the page's requests may be seen off the UI thread
    QUrl m_url;
    QVariantMap m_headers;
};
