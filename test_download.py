from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from tempfile import TemporaryDirectory
from threading import Lock, Thread
import time
import unittest

import requests

import download
import download_1
import pixiv_Crawler


class _MockPixivServer:
    def __init__(self, routes):
        self.routes = routes
        self.lock = Lock()
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, format, *args):
                return

            def handle_one_request(self):
                try:
                    super().handle_one_request()
                except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                    self.close_connection = True

            def do_GET(self):
                with outer.lock:
                    outer.requests.append((self.path, dict(self.headers)))
                handler = outer.routes.get(self.path)
                if handler is None:
                    self.send_response(404)
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                status, content_type, body = handler(self)
                if isinstance(body, (dict, list)):
                    raw = json.dumps(body).encode('utf-8')
                elif isinstance(body, str):
                    raw = body.encode('utf-8')
                else:
                    raw = body
                self.send_response(status)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                if raw:
                    self.wfile.write(raw)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self):
        host, port = self.server.server_address
        return f'http://{host}:{port}'

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class PixivCrawlerTests(unittest.TestCase):
    def setUp(self):
        self._orig_cookie = download.headers.get('Cookie', '')
        self._orig_cookie_1 = download_1.headers.get('Cookie', '')
        download.headers['Cookie'] = 'PHPSESSID=test-session'
        download_1.headers['Cookie'] = 'PHPSESSID=test-session-1'

    def tearDown(self):
        download.headers['Cookie'] = self._orig_cookie
        download_1.headers['Cookie'] = self._orig_cookie_1

    def test_crawler_users_completes_all_downloads_before_returning(self):
        img1 = b'\x89PNG\r\n\x1a\nFAKE_PNG_1'
        img2 = b'\xff\xd8\xff\xe0FAKE_JPG_2'

        def slow_img(_req):
            time.sleep(0.05)
            return 200, 'image/png', img1

        with _MockPixivServer({}) as mock:
            base = mock.base_url
            mock.routes.update({
                '/ajax/user/5323203/profile/all?lang=zh': lambda _r: (
                    200, 'application/json',
                    {'error': False, 'body': {'illusts': {'101': None, '102': None}}},
                ),
                '/ajax/illust/101/pages?lang=zh': lambda _r: (
                    200, 'application/json',
                    {'error': False, 'body': [{'urls': {'original': f'{base}/img/101_p0.png'}}]},
                ),
                '/ajax/illust/102/pages?lang=zh': lambda _r: (
                    200, 'application/json',
                    {'error': False, 'body': [{'urls': {'original': f'{base}/img/102_p0.jpg'}}]},
                ),
                '/img/101_p0.png': slow_img,
                '/img/102_p0.jpg': lambda _r: (200, 'image/jpeg', img2),
            })

            with TemporaryDirectory() as tmp:
                out_dir = os.path.join(tmp, 'user5323203')
                summary = download.crawler_users(
                    f'{base}/ajax/user/5323203/profile/all?lang=zh',
                    out_dir,
                    max_workers=2,
                    request_interval=0,
                    backoff=0.01,
                )
                # Files must already be completely written to disk when crawler_users returns.
                self.assertEqual(summary, {'downloaded': 2, 'skipped': 0, 'failed': 0})
                with open(os.path.join(out_dir, '101_p0.png'), 'rb') as f:
                    self.assertEqual(f.read(), img1)
                with open(os.path.join(out_dir, '102_p0.jpg'), 'rb') as f:
                    self.assertEqual(f.read(), img2)
                self.assertFalse(any(name.endswith('.part') for name in os.listdir(out_dir)))

            img_headers = {
                path: hdrs for path, hdrs in mock.requests if path.startswith('/img/')
            }
            self.assertEqual(img_headers['/img/101_p0.png'].get('Referer'), f'{base}/artworks/101')
            self.assertNotIn('Cookie', img_headers['/img/101_p0.png'])
            api_headers = dict(mock.requests)['/ajax/illust/101/pages?lang=zh']
            self.assertEqual(api_headers.get('Cookie'), 'PHPSESSID=test-session')

    def test_missing_original_url_does_not_crash_and_remaining_images_succeed(self):
        img_ok = b'VALID_IMAGE_BYTES'
        with _MockPixivServer({}) as mock:
            base = mock.base_url
            mock.routes.update({
                '/ajax/user/1/profile/all?lang=zh': lambda _r: (
                    200, 'application/json',
                    {'error': False, 'body': {'illusts': {'201': None, '202': None}}},
                ),
                '/ajax/illust/201/pages?lang=zh': lambda _r: (
                    200, 'application/json',
                    {'error': False, 'body': [{'urls': {'original': None}}]},
                ),
                '/ajax/illust/202/pages?lang=zh': lambda _r: (
                    200, 'application/json',
                    {'error': False, 'body': [{'urls': {'original': f'{base}/img/202_p0.png'}}]},
                ),
                '/img/202_p0.png': lambda _r: (200, 'image/png', img_ok),
            })
            with TemporaryDirectory() as tmp:
                out_dir = os.path.join(tmp, 'user1')
                summary = download.crawler_users(
                    f'{base}/ajax/user/1/profile/all?lang=zh',
                    out_dir,
                    request_interval=0,
                    backoff=0.01,
                )
                self.assertEqual(summary, {'downloaded': 1, 'skipped': 0, 'failed': 1})
                with open(os.path.join(out_dir, '202_p0.png'), 'rb') as f:
                    self.assertEqual(f.read(), img_ok)

    def test_http_403_and_404_fail_fast_without_infinite_loop_or_empty_files(self):
        with _MockPixivServer({
            '/forbidden.png': lambda _r: (403, 'text/plain', b'Forbidden'),
        }) as mock:
            with TemporaryDirectory() as tmp:
                out_dir = os.path.join(tmp, 'out')
                os.makedirs(out_dir, exist_ok=True)
                status_403 = download.download_img(
                    f'{mock.base_url}/forbidden.png',
                    'https://www.pixiv.net/artworks/1',
                    1,
                    out_dir,
                    max_retries=3,
                    backoff=0.01,
                )
                status_404 = download.download_img_1(
                    f'{mock.base_url}/missing.png',
                    'https://www.pixiv.net/artworks/2',
                    out_dir,
                    max_retries=3,
                    backoff=0.01,
                )
                self.assertEqual(status_403, 'failed')
                self.assertEqual(status_404, 'failed')
                self.assertEqual(os.listdir(out_dir), [])
            # Non-retryable 403 and 404 each sent exactly 1 request (no retry loop).
            self.assertEqual(len(mock.requests), 2)

    def test_transient_503_retries_and_succeeds(self):
        attempts = {'count': 0}
        payload = b'RETRY_SUCCESS_PNG'

        def flaky(_req):
            attempts['count'] += 1
            if attempts['count'] < 2:
                return 503, 'text/plain', b'Busy'
            return 200, 'image/png', payload

        with _MockPixivServer({'/flaky.png': flaky}) as mock:
            with TemporaryDirectory() as tmp:
                out_dir = os.path.join(tmp, 'out')
                status = download.download_img_1(
                    f'{mock.base_url}/flaky.png',
                    'https://www.pixiv.net/artworks/3',
                    out_dir,
                    max_retries=3,
                    backoff=0.01,
                )
                self.assertEqual(status, 'downloaded')
                self.assertEqual(attempts['count'], 2)
                with open(os.path.join(out_dir, 'flaky.png'), 'rb') as f:
                    self.assertEqual(f.read(), payload)

    def test_empty_body_is_retried_and_succeeds(self):
        payload = b'COMPLETE_IMAGE'
        bodies = [b'', payload]
        with _MockPixivServer({'/cut.png': lambda _r: (200, 'image/png', bodies.pop(0))}) as mock:
            with TemporaryDirectory() as tmp:
                status = download.download_img_1(
                    f'{mock.base_url}/cut.png', 'https://www.pixiv.net/artworks/4', tmp, backoff=0.01)
                self.assertEqual(status, 'downloaded')
                self.assertEqual(len(mock.requests), 2)
                self.assertEqual(os.listdir(tmp), ['cut.png'])
                with open(os.path.join(tmp, 'cut.png'), 'rb') as f:
                    self.assertEqual(f.read(), payload)

    def test_interrupted_transfer_retries_then_gives_up(self):
        class BrokenResponse:
            status_code = 200

            def iter_content(self, chunk_size):
                yield b'PARTIAL'
                raise requests.exceptions.ChunkedEncodingError('connection broken')

            def close(self):
                pass

        class BrokenSession:
            calls = 0

            def get(self, *args, **kwargs):
                self.calls += 1
                return BrokenResponse()

        session = BrokenSession()
        with TemporaryDirectory() as tmp:
            status = download.download_img_1(
                'https://example.test/cut.png', 'https://www.pixiv.net/artworks/5', tmp,
                session=session, max_retries=3, backoff=0)
            self.assertEqual(status, 'failed')
            self.assertEqual(session.calls, 3)
            self.assertEqual(os.listdir(tmp), [])

    def test_existing_nonempty_skipped_and_zero_byte_redownloaded(self):
        good_bytes = b'ALREADY_VALID'
        fresh_bytes = b'FRESHLY_RECOVERED'
        with _MockPixivServer({
            '/good.png': lambda _r: (200, 'image/png', b'SHOULD_NOT_FETCH'),
            '/zero.png?token=xyz': lambda _r: (200, 'image/png', fresh_bytes),
        }) as mock:
            with TemporaryDirectory() as tmp:
                out_dir = os.path.join(tmp, 'out')
                os.makedirs(out_dir, exist_ok=True)
                good_path = os.path.join(out_dir, 'good.png')
                zero_path = os.path.join(out_dir, 'zero.png')
                with open(good_path, 'wb') as f:
                    f.write(good_bytes)
                with open(zero_path, 'wb') as f:
                    pass  # 0-byte leftover

                s1 = download.download_img_1(
                    f'{mock.base_url}/good.png', 'https://www.pixiv.net/artworks/10', out_dir, backoff=0.01)
                s2 = download.download_img_1(
                    f'{mock.base_url}/zero.png?token=xyz', 'https://www.pixiv.net/artworks/11', out_dir, backoff=0.01)
                self.assertEqual(s1, 'skipped')
                self.assertEqual(s2, 'downloaded')
                with open(good_path, 'rb') as f:
                    self.assertEqual(f.read(), good_bytes)
                with open(zero_path, 'rb') as f:
                    self.assertEqual(f.read(), fresh_bytes)
                self.assertEqual([path for path, _ in mock.requests], ['/zero.png?token=xyz'])

    def test_empty_illusts_list_and_api_error_handled_cleanly(self):
        with _MockPixivServer({
            '/empty': lambda _r: (200, 'application/json', {'error': False, 'body': {'illusts': []}}),
            '/err': lambda _r: (200, 'application/json', {'error': True, 'message': 'not logged in'}),
        }) as mock:
            with TemporaryDirectory() as tmp:
                s_empty = download.crawler_users(f'{mock.base_url}/empty', os.path.join(tmp, 'empty'))
                s_err = download.crawler_users(f'{mock.base_url}/err', os.path.join(tmp, 'err'))
                self.assertEqual(s_empty, {'downloaded': 0, 'skipped': 0, 'failed': 0})
                self.assertEqual(s_err, {'downloaded': 0, 'skipped': 0, 'failed': 1})

    def test_multipage_url_builders_do_not_corrupt_url(self):
        base = 'https://www.pixiv.net/'
        self.assertEqual(
            [pixiv_Crawler.build_ranking_url(base, 'daily', p) for p in (1, 2, 3)],
            [
                'https://www.pixiv.net/ranking.php?mode=daily&p=1&format=json',
                'https://www.pixiv.net/ranking.php?mode=daily&p=2&format=json',
                'https://www.pixiv.net/ranking.php?mode=daily&p=3&format=json',
            ],
        )
        self.assertEqual(
            [pixiv_Crawler.build_latest_url(base, p, r18=True) for p in (1, 2, 3)],
            [
                'https://www.pixiv.net/ajax/follow_latest/illust?lang=zh&mode=r18&p=1',
                'https://www.pixiv.net/ajax/follow_latest/illust?lang=zh&mode=r18&p=2',
                'https://www.pixiv.net/ajax/follow_latest/illust?lang=zh&mode=r18&p=3',
            ],
        )
        self.assertEqual(
            pixiv_Crawler.build_latest_url(base, 1, r18=False),
            'https://www.pixiv.net/ajax/follow_latest/illust?lang=zh&p=1',
        )

    def test_download_1_multipage_sequential_runs_do_not_fail_thread_reuse(self):
        img_a = b'RANK_A'
        img_b = b'RANK_B'
        with _MockPixivServer({}) as mock:
            base = mock.base_url
            mock.routes.update({
                '/ranking.php?mode=daily&p=1&format=json': lambda _r: (
                    200, 'application/json',
                    {'contents': [{'title': 'A', 'user_name': 'u', 'illust_id': 301}]},
                ),
                '/ranking.php?mode=daily&p=2&format=json': lambda _r: (
                    200, 'application/json',
                    {'contents': [{'title': 'B', 'user_name': 'u', 'illust_id': 302}]},
                ),
                '/ajax/illust/301/pages?lang=zh': lambda _r: (
                    200, 'application/json',
                    {'error': False, 'body': [{'urls': {'original': f'{base}/img/301.png'}}]},
                ),
                '/ajax/illust/302/pages?lang=zh': lambda _r: (
                    200, 'application/json',
                    {'error': False, 'body': [{'urls': {'original': f'{base}/img/302.png'}}]},
                ),
                '/img/301.png': lambda _r: (200, 'image/png', img_a),
                '/img/302.png': lambda _r: (200, 'image/png', img_b),
                '/ajax/follow_latest/illust?lang=zh&p=1': lambda _r: (
                    200, 'application/json',
                    {'error': False, 'body': {'page': {'ids': ['301']}}},
                ),
            })
            with TemporaryDirectory() as tmp:
                rank_dir = os.path.join(tmp, 'daily')
                s1 = download_1.crawler_ranking(
                    pixiv_Crawler.build_ranking_url(base, 'daily', 1), 0, rank_dir,
                    request_interval=0, backoff=0.01,
                )
                s2 = download_1.crawler_ranking(
                    pixiv_Crawler.build_ranking_url(base, 'daily', 2), 1, rank_dir,
                    request_interval=0, backoff=0.01,
                )
                self.assertEqual(s1, {'downloaded': 1, 'skipped': 0, 'failed': 0})
                self.assertEqual(s2, {'downloaded': 1, 'skipped': 0, 'failed': 0})
                self.assertTrue(os.path.exists(os.path.join(rank_dir, '1_301.png')))
                self.assertTrue(os.path.exists(os.path.join(rank_dir, '51_302.png')))

                latest_dir = os.path.join(tmp, 'latest')
                s3 = download_1.crawler_latest(
                    pixiv_Crawler.build_latest_url(base, 1), 0, latest_dir,
                    request_interval=0, backoff=0.01,
                )
                self.assertEqual(s3, {'downloaded': 1, 'skipped': 0, 'failed': 0})
                self.assertTrue(os.path.exists(os.path.join(latest_dir, '301.png')))


if __name__ == '__main__':
    unittest.main()
