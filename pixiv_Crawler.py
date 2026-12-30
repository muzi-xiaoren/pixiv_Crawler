import os

from download import *


BASE_URL = 'https://www.pixiv.net/'


def build_ranking_url(base_url, mode, page_num):
    root = base_url.rstrip('/')
    return f'{root}/ranking.php?mode={mode}&p={page_num}&format=json'


def build_users_url(base_url, user_id):
    root = base_url.rstrip('/')
    return f'{root}/ajax/user/{user_id}/profile/all?lang=zh'


def build_latest_url(base_url, page_num, r18=False):
    root = base_url.rstrip('/')
    suffix = '&mode=r18' if r18 else ''
    return f'{root}/ajax/follow_latest/illust?lang=zh{suffix}&p={page_num}'


def _prompt_positive_int(prompt_text):
    while True:
        raw = input(prompt_text).strip()
        try:
            value = int(raw)
            if value > 0:
                return value
        except ValueError:
            pass
        print('输入无效，请输入大于 0 的整数。')


def _prompt_binary_flag(prompt_text):
    while True:
        raw = input(prompt_text).strip()
        if raw in ('0', '1'):
            return int(raw)
        print('输入无效，请输入 0 或 1。')


def _merge_totals(totals, result):
    if isinstance(result, dict):
        for key in ('downloaded', 'skipped', 'failed'):
            totals[key] += int(result.get(key, 0))


if __name__ == '__main__':
    print('''1.下载排行榜(日/周/月榜)
2.下载画师主页
3.下载个人主页最近更新''')

    if not (headers.get('Cookie') or '').strip():
        print('提示：download.py 中的 Cookie 当前为空，部分作品（如画师主页、R18、关注动态）可能无法获取原图地址。')

    totals = {'downloaded': 0, 'skipped': 0, 'failed': 0}

    while True:
        choice = input('请输入想要下载的模式：').strip()
        if choice == '1':
            print('输入下载的模式: daily / daily_r18 / weekly / weekly_r18 / monthly')
            mode = input('输入上面的选项之一:').strip()
            if not mode:
                print('模式不能为空。')
                continue
            os.makedirs(mode, exist_ok=True)
            page = _prompt_positive_int('输入想要下载的页数(50张为一页):')
            for i in range(page):
                page_url = build_ranking_url(BASE_URL, mode, i + 1)
                _merge_totals(totals, crawler_ranking(page_url, i, mode))

        elif choice == '2':
            num = input('输入作者主页号:').strip()
            if not num:
                print('作者主页号不能为空。')
                continue
            mode = 'user' + num
            os.makedirs(mode, exist_ok=True)
            user_url = build_users_url(BASE_URL, num)
            _merge_totals(totals, crawler_users(user_url, mode))

        elif choice == '3':
            num = _prompt_binary_flag('是否只下载r18(否输入0 是输入1):')
            page = _prompt_positive_int('输入想要下载的页数(60张为一页):')
            mode = 'latest_r18' if num else 'latest'
            os.makedirs(mode, exist_ok=True)
            for i in range(page):
                page_url = build_latest_url(BASE_URL, i + 1, r18=bool(num))
                _merge_totals(totals, crawler_latest(page_url, i, mode))

        else:
            print('输入错误，请输入 1, 2 or 3')
            continue
        break

    print(
        f"下载完成：成功 {totals['downloaded']} 张，"
        f"跳过 {totals['skipped']} 张，"
        f"失败 {totals['failed']} 张"
    )
    if totals['downloaded'] == 0 and totals['skipped'] == 0:
        print('提示：未保存任何新图片，请检查上方报错、download.py 中的 Cookie 是否有效或网络连接是否正常。')

# https://www.pixiv.net/artworks/92691155
