import download as _download


max_connections = 10  # 定义最大并发线程数，可根据网速调整

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
    'Cookie': ''
}


def _active_headers(req_headers=None):
    if req_headers is not None:
        return req_headers
    if (headers.get('Cookie') or '').strip():
        return headers
    if (_download.headers.get('Cookie') or '').strip():
        return _download.headers
    return headers


def download_img(url, referer, i, mode, **kwargs):
    kwargs.setdefault('req_headers', _active_headers())
    return _download.download_img(url, referer, i, mode, **kwargs)


def download_img_1(url, referer, mode, **kwargs):
    kwargs.setdefault('req_headers', _active_headers())
    return _download.download_img_1(url, referer, mode, **kwargs)


def crawler_ranking(url, page, mode, **kwargs):
    kwargs.setdefault('max_workers', max_connections)
    kwargs.setdefault('req_headers', _active_headers())
    return _download.crawler_ranking(url, page, mode, **kwargs)


def crawler_users(url, mode, **kwargs):
    kwargs.setdefault('max_workers', max_connections)
    kwargs.setdefault('req_headers', _active_headers())
    return _download.crawler_users(url, mode, **kwargs)


def crawler_latest(url, page, mode, **kwargs):
    kwargs.setdefault('max_workers', max_connections)
    kwargs.setdefault('req_headers', _active_headers())
    return _download.crawler_latest(url, page, mode, **kwargs)
