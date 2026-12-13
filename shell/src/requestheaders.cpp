#include "requestheaders.h"

#include <QtWebEngineQuick/QQuickWebEngineProfile>

RequestHeaders::RequestHeaders(QObject *parent) : QWebEngineUrlRequestInterceptor(parent) {}

RequestHeaders::~RequestHeaders()
{
    if (m_profile) m_profile->setUrlRequestInterceptor(nullptr);
}

QObject *RequestHeaders::profile() const { return m_profile; }

void RequestHeaders::setProfile(QObject *profile)
{
    auto *p = qobject_cast<QQuickWebEngineProfile *>(profile);
    if (p == m_profile) return;
    if (m_profile) m_profile->setUrlRequestInterceptor(nullptr);
    m_profile = p;
    if (m_profile) m_profile->setUrlRequestInterceptor(this);
    emit profileChanged();
}

QUrl RequestHeaders::url() const
{
    QMutexLocker locked(&m_lock);
    return m_url;
}

void RequestHeaders::setUrl(const QUrl &url)
{
    {
        QMutexLocker locked(&m_lock);
        if (url == m_url) return;
        m_url = url;
    }
    emit urlChanged();
}

QVariantMap RequestHeaders::headers() const
{
    QMutexLocker locked(&m_lock);
    return m_headers;
}

void RequestHeaders::setHeaders(const QVariantMap &headers)
{
    {
        QMutexLocker locked(&m_lock);
        m_headers = headers;
    }
    emit headersChanged();
}

void RequestHeaders::interceptRequest(QWebEngineUrlRequestInfo &info)
{
    if (info.resourceType() != QWebEngineUrlRequestInfo::ResourceTypeMainFrame) return;
    QMutexLocker locked(&m_lock);
    if (m_url.isEmpty() || info.requestUrl() != m_url) return;
    for (auto it = m_headers.cbegin(); it != m_headers.cend(); ++it)
        info.setHttpHeader(it.key().toUtf8(), it.value().toString().toUtf8());
}
