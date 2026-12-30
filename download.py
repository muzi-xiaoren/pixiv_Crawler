from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import time
from urllib.parse import urlsplit
import requests
from requests.adapters import HTTPAdapter


headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
    'Cookie': ''
}

DEFAULT_MAX_WORKERS = 5
DEFAULT_TIMEOUT = 15
DEFAULT_MAX_RETRIES = 3
DEFAULT_RETRY_BACKOFF = 1.0
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def _create_session(max_workers=DEFAULT_MAX_WORKERS):
    pool_size = max(2, int(max_workers) + 1)
    session = requests.Session()
    adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size)
    session.mount('https://', adapter)
    session.mount('http://', adapter)
    return session


def _resolve_api_base(url, api_base=None):
    if api_base:
        return api_base.rstrip('/')
    parts = urlsplit(url)
    if parts.scheme and parts.netloc:
        return f'{parts.scheme}://{parts.netloc}'
    return 'https://www.pixiv.net'


def _filename_from_url(url):
    path = urlsplit(url).path
    name = path.rsplit('/', 1)[-1] if path else ''
    return name or url.rsplit('/', 1)[-1]


def _request_with_retry(session, url, *, req_headers, timeout=DEFAULT_TIMEOUT,
                        max_retries=DEFAULT_MAX_RETRIES, backoff=DEFAULT_RETRY_BACKOFF,
                        stream=False):
    attempts = max(1, int(max_retries))
    for attempt in range(1, attempts + 1):
        try:
            response = session.get(url, headers=req_headers, timeout=timeout, stream=stream)
        except requests.exceptions.RequestException as exc:
            if attempt < attempts:
                print(f'请求异常，准备第 {attempt + 1} 次重试: {url} ({exc})')
                time.sleep(backoff * (2 ** (attempt - 1)))
                continue
            print(f'请求失败（已重试 {attempts} 次）: {url} ({exc})')
            return None

        if response.status_code == 200:
            return response

        status = response.status_code
        response.close()
        if status in _RETRYABLE_STATUS_CODES and attempt < attempts:
            print(f'请求返回 HTTP {status}，准备第 {attempt + 1} 次重试: {url}')
            time.sleep(backoff * (2 ** (attempt - 1)))
            continue

        if status in (401, 403):
            print(f'请求被拒绝 (HTTP {status}): {url}。请检查 download.py 中的 Cookie 是否有效、Referer/User-Agent 是否完整。')
        elif status == 404:
            print(f'资源不存在 (HTTP 404): {url}')
        else:
            print(f'请求失败 (HTTP {status}): {url}')
        return None
    return None


def _fetch_json(session, url, *, req_headers=None, timeout=DEFAULT_TIMEOUT,
                max_retries=DEFAULT_MAX_RETRIES, backoff=DEFAULT_RETRY_BACKOFF):
    active_headers = dict(headers if req_headers is None else req_headers)
    response = _request_with_retry(
        session, url, req_headers=active_headers, timeout=timeout,
        max_retries=max_retries, backoff=backoff, stream=False,
    )
    if response is None:
        return None
    try:
        data = response.json()
    except ValueError as exc:
        print(f'解析 JSON 响应失败: {url} ({exc})')
        return None
    finally:
        response.close()

    if not isinstance(data, dict):
        print(f'接口返回格式异常（非 JSON 对象）: {url}')
        return None
    if data.get('error'):
        message = data.get('message') or '未知接口错误'
        print(f'Pixiv 接口返回错误: {message}（若提示未登录或权限不足，请检查 download.py 中的 Cookie）')
        return None
    return data


def _remove_if_exists(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _download_image(url, referer, save_path, *, session=None, req_headers=None,
                    timeout=DEFAULT_TIMEOUT, max_retries=DEFAULT_MAX_RETRIES,
                    backoff=DEFAULT_RETRY_BACKOFF):
    if not url or not isinstance(url, str):
        print(f'原图链接缺失，无法下载 ({referer})。可能是未登录或 Cookie 失效导致受限作品未返回原图地址。')
        return 'failed'

    filename = os.path.basename(save_path)
    if os.path.exists(save_path) and os.path.getsize(save_path) > 0:
        print(f'{filename} 存在，已跳过')
        return 'skipped'

    parent = os.path.dirname(save_path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    base_headers = headers if req_headers is None else req_headers
    # 下载图片不附带 Cookie，避免把登录凭证发给图片服务器
    headers_download = {
        'User-Agent': base_headers.get('User-Agent') or headers['User-Agent'],
        'Referer': str(referer),
    }

    own_session = session is None
    active_session = _create_session(1) if own_session else session
    tmp_path = save_path + '.part'
    attempts = max(1, int(max_retries))
    try:
        for attempt in range(1, attempts + 1):
            response = _request_with_retry(
                active_session, url, req_headers=headers_download, timeout=timeout,
                max_retries=max_retries, backoff=backoff, stream=True,
            )
            if response is None:
                return 'failed'
            try:
                total_bytes = 0
                with open(tmp_path, 'wb') as file:
                    for chunk in response.iter_content(chunk_size=65536):
                        if chunk:
                            file.write(chunk)
                            total_bytes += len(chunk)
                if total_bytes == 0:
                    raise ValueError('下载响应为空')
                os.replace(tmp_path, save_path)
                return 'downloaded'
            except (requests.exceptions.RequestException, ValueError) as exc:
                # 传输中断或内容为空时重新下载整张图片
                _remove_if_exists(tmp_path)
                if attempt == attempts:
                    print(f'下载图片失败（已尝试 {attempts} 次）{filename}: {exc}')
                    return 'failed'
                print(f'下载中断，准备第 {attempt + 1} 次尝试 {filename}: {exc}')
            except OSError as exc:
                _remove_if_exists(tmp_path)
                print(f'写入图片失败 {filename}: {exc}')
                return 'failed'
            finally:
                response.close()
            time.sleep(backoff * (2 ** (attempt - 1)))
        return 'failed'
    finally:
        if own_session:
            active_session.close()


def download_img(url, referer, i, mode, *, session=None, req_headers=None,
                 timeout=DEFAULT_TIMEOUT, max_retries=DEFAULT_MAX_RETRIES,
                 backoff=DEFAULT_RETRY_BACKOFF):  # 获取到图片url后定义个函数用于下载
    if not url or not isinstance(url, str):
        print(f'第 {i} 张原图链接缺失，跳过下载 ({referer})。请检查 Cookie 是否有效。')
        return 'failed'
    name = f'{i}_{_filename_from_url(url)}'
    save_path = os.path.join(mode, name)
    return _download_image(
        url, referer, save_path, session=session, req_headers=req_headers,
        timeout=timeout, max_retries=max_retries, backoff=backoff,
    )


def download_img_1(url, referer, mode, *, session=None, req_headers=None,
                   timeout=DEFAULT_TIMEOUT, max_retries=DEFAULT_MAX_RETRIES,
                   backoff=DEFAULT_RETRY_BACKOFF):  # 获取到图片url后定义个函数用于下载
    if not url or not isinstance(url, str):
        print(f'原图链接缺失，跳过下载 ({referer})。请检查 Cookie 是否有效。')
        return 'failed'
    name = _filename_from_url(url)
    save_path = os.path.join(mode, name)
    return _download_image(
        url, referer, save_path, session=session, req_headers=req_headers,
        timeout=timeout, max_retries=max_retries, backoff=backoff,
    )


def _collect_futures(futures, pre_failed=0):
    summary = {'downloaded': 0, 'skipped': 0, 'failed': pre_failed}
    for future in as_completed(futures):
        try:
            status = future.result()
        except Exception as exc:
            print(f'下载任务发生未预期异常: {exc}')
            status = 'failed'
        if status in summary:
            summary[status] += 1
        else:
            summary['failed'] += 1
    return summary


def crawler_ranking(url, page, mode, *, max_workers=DEFAULT_MAX_WORKERS,
                    timeout=DEFAULT_TIMEOUT, max_retries=DEFAULT_MAX_RETRIES,
                    backoff=DEFAULT_RETRY_BACKOFF, request_interval=0.5,
                    api_base=None, req_headers=None):
    os.makedirs(mode, exist_ok=True)
    base = _resolve_api_base(url, api_base)
    active_headers = headers if req_headers is None else req_headers
    workers = max(1, int(max_workers))
    with _create_session(workers) as session:
        payload = _fetch_json(session, url, req_headers=active_headers,
                              timeout=timeout, max_retries=max_retries, backoff=backoff)
        if not payload:
            return {'downloaded': 0, 'skipped': 0, 'failed': 1}
        datas = payload.get('contents')
        if not isinstance(datas, list):
            print('排行榜返回数据缺少 contents 列表。')
            return {'downloaded': 0, 'skipped': 0, 'failed': 1}

        futures = []
        pre_failed = 0
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for i, data in enumerate(datas):
                if not isinstance(data, dict) or data.get('illust_id') is None:
                    pre_failed += 1
                    continue
                p_id = data['illust_id']
                referer = f'{base}/artworks/{p_id}'
                image_url = f'{base}/ajax/illust/{p_id}/pages?lang=zh'
                page_payload = _fetch_json(session, image_url, req_headers=active_headers,
                                           timeout=timeout, max_retries=max_retries, backoff=backoff)
                image_data = page_payload.get('body') if isinstance(page_payload, dict) else None
                if not isinstance(image_data, list):
                    pre_failed += 1
                    continue
                index = page * 50 + i + 1
                for item in image_data:
                    orig_url = (item.get('urls') or {}).get('original') if isinstance(item, dict) else None
                    futures.append(executor.submit(
                        download_img, orig_url, referer, index, mode,
                        session=session, req_headers=active_headers,
                        timeout=timeout, max_retries=max_retries, backoff=backoff,
                    ))
                print(f'第{index}项已加入下载队列 ({len(image_data)} 张)')
                if request_interval > 0 and i + 1 < len(datas):
                    time.sleep(request_interval)
            return _collect_futures(futures, pre_failed=pre_failed)


def crawler_users(url, mode, *, max_workers=DEFAULT_MAX_WORKERS,
                  timeout=DEFAULT_TIMEOUT, max_retries=DEFAULT_MAX_RETRIES,
                  backoff=DEFAULT_RETRY_BACKOFF, request_interval=0.5,
                  api_base=None, req_headers=None):
    os.makedirs(mode, exist_ok=True)
    base = _resolve_api_base(url, api_base)
    active_headers = headers if req_headers is None else req_headers
    workers = max(1, int(max_workers))
    with _create_session(workers) as session:
        payload = _fetch_json(session, url, req_headers=active_headers,
                              timeout=timeout, max_retries=max_retries, backoff=backoff)
        if not payload:
            return {'downloaded': 0, 'skipped': 0, 'failed': 1}
        body = payload.get('body')
        if not isinstance(body, dict):
            print('画师作品列表返回数据异常。')
            return {'downloaded': 0, 'skipped': 0, 'failed': 1}
        illusts = body.get('illusts')
        if isinstance(illusts, dict):
            images_list = list(illusts.keys())
        elif isinstance(illusts, list) and not illusts:
            print('该画师暂无可下载作品。')
            return {'downloaded': 0, 'skipped': 0, 'failed': 0}
        else:
            print('画师作品列表格式异常。')
            return {'downloaded': 0, 'skipped': 0, 'failed': 1}

        futures = []
        pre_failed = 0
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for i, p_id in enumerate(images_list):
                referer = f'{base}/artworks/{p_id}'
                image_url = f'{base}/ajax/illust/{p_id}/pages?lang=zh'
                page_payload = _fetch_json(session, image_url, req_headers=active_headers,
                                           timeout=timeout, max_retries=max_retries, backoff=backoff)
                image_data = page_payload.get('body') if isinstance(page_payload, dict) else None
                if not isinstance(image_data, list):
                    pre_failed += 1
                    continue
                for item in image_data:
                    orig_url = (item.get('urls') or {}).get('original') if isinstance(item, dict) else None
                    futures.append(executor.submit(
                        download_img_1, orig_url, referer, mode,
                        session=session, req_headers=active_headers,
                        timeout=timeout, max_retries=max_retries, backoff=backoff,
                    ))
                print(f'第{i + 1}个作品已加入下载队列 ({len(image_data)} 张)')
                if request_interval > 0 and i + 1 < len(images_list):
                    time.sleep(request_interval)
            return _collect_futures(futures, pre_failed=pre_failed)


def crawler_latest(url, page, mode, *, max_workers=DEFAULT_MAX_WORKERS,
                   timeout=DEFAULT_TIMEOUT, max_retries=DEFAULT_MAX_RETRIES,
                   backoff=DEFAULT_RETRY_BACKOFF, request_interval=0.5,
                   api_base=None, req_headers=None):
    os.makedirs(mode, exist_ok=True)
    base = _resolve_api_base(url, api_base)
    active_headers = headers if req_headers is None else req_headers
    workers = max(1, int(max_workers))
    with _create_session(workers) as session:
        payload = _fetch_json(session, url, req_headers=active_headers,
                              timeout=timeout, max_retries=max_retries, backoff=backoff)
        if not payload:
            return {'downloaded': 0, 'skipped': 0, 'failed': 1}
        body = payload.get('body')
        page_info = body.get('page') if isinstance(body, dict) else None
        images_list = page_info.get('ids') if isinstance(page_info, dict) else None
        if not isinstance(images_list, list):
            print('关注动态返回数据缺少作品列表。')
            return {'downloaded': 0, 'skipped': 0, 'failed': 1}

        futures = []
        pre_failed = 0
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for i, p_id in enumerate(images_list):
                referer = f'{base}/artworks/{p_id}'
                image_url = f'{base}/ajax/illust/{p_id}/pages?lang=zh'
                page_payload = _fetch_json(session, image_url, req_headers=active_headers,
                                           timeout=timeout, max_retries=max_retries, backoff=backoff)
                image_data = page_payload.get('body') if isinstance(page_payload, dict) else None
                if not isinstance(image_data, list):
                    pre_failed += 1
                    continue
                for item in image_data:
                    orig_url = (item.get('urls') or {}).get('original') if isinstance(item, dict) else None
                    futures.append(executor.submit(
                        download_img_1, orig_url, referer, mode,
                        session=session, req_headers=active_headers,
                        timeout=timeout, max_retries=max_retries, backoff=backoff,
                    ))
                print(f'第{page * 60 + i + 1}个作品已加入下载队列 ({len(image_data)} 张)')
                if request_interval > 0 and i + 1 < len(images_list):
                    time.sleep(request_interval)
            return _collect_futures(futures, pre_failed=pre_failed)
