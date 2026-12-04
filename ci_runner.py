"""GitHub Actions 批处理入口：读取 download_info.json，多账号下载并输出 error_user。"""
import json
import os
import traceback

from core import AppConfig, TwitterAPI, download_user_media


CATEGORIES = ('unavailable', 'not_found', 'empty', 'other')


def _parse_users(raw) -> list:
    if isinstance(raw, list):
        raw = ','.join(str(x) for x in raw)
    return [u.strip().lstrip('@') for u in str(raw or '').split(',') if u.strip()]


def _seed_map(raw) -> dict:
    """user_media_url: {用户名: [md5(mediaUrl), ...]}，键做大小写/去 @ 归一。"""
    if not isinstance(raw, dict):
        return {}
    return {
        str(k).strip().lstrip('@').lower(): (v or [])
        for k, v in raw.items()
    }


def _print_result(res) -> None:
    status = '完成' if res.success else f'失败 ({res.error})'
    print(
        f'>>> 任务 [{res.task}] {status} | API {res.api_calls} 次 '
        f'| 已下 {res.downloaded} | 跳过 {res.skipped} | 失败 {res.failed}'
    )


async def run_ci_batch(config: AppConfig, info_file: str = 'download_info.json') -> dict:
    error_user = {category: [] for category in CATEGORIES}

    def add_error_user(user: str, category: str) -> None:
        if category not in error_user:
            category = 'other'
        if user not in error_user[category]:
            error_user[category].append(user)

    try:
        with open(info_file, 'r', encoding='utf-8') as f:
            entries = json.load(f)
        if isinstance(entries, dict):
            entries = [entries]

        for entry in entries:
            if not isinstance(entry, dict):
                continue
            users = _parse_users(entry.get('user_list'))
            seed_map = _seed_map(entry.get('user_media_url'))
            print(f"开始使用cookie {entry.get('id', '?')} 下载 {','.join(users)}")

            try:
                cookie_str, ct0 = config.resolve_auth(str(entry.get('cookie') or ''))
                api = TwitterAPI(
                    cookie_str,
                    ct0,
                    proxy=config.resolved_proxy(),
                    wait_on_rate_limit=config.wait_on_rate_limit,
                )
            except Exception as e:
                print(f"账号 {entry.get('id', '?')} 初始化失败: {e}")
                traceback.print_exc()
                for user in users:
                    add_error_user(user, 'other')
                continue

            try:
                for user in users:
                    print(f'\n--- 处理用户: @{user} ---')
                    try:
                        res = await download_user_media(
                            config,
                            user,
                            api=api,
                            cache_seed=seed_map.get(user.lower(), []),
                            on_log=print,
                        )
                        _print_result(res)
                        if not res.success:
                            add_error_user(user, res.error_category or 'other')
                        elif res.error_category:
                            add_error_user(user, res.error_category)
                    except Exception as e:
                        print(f'用户 {user} 处理过程中发生错误：{e}')
                        traceback.print_exc()
                        add_error_user(user, 'other')
            finally:
                await api.close()
    except Exception as e:
        print(f'CI 批处理发生严重错误：{e}')
        traceback.print_exc()
        raise
    finally:
        payload = json.dumps(error_user, ensure_ascii=False, separators=(',', ':'))
        print(f'错误用户分类:{payload}')
        output_path = os.environ.get('GITHUB_OUTPUT')
        if output_path:
            with open(output_path, 'a', encoding='utf-8') as f:
                f.write(f'error_user={payload}\n')

    return error_user
