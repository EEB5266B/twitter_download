# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Twitter/X downloader (images, videos/GIFs, tweet text, replies, profile info) that scrapes X's private web GraphQL API (`https://twitter.com/i/api/graphql/...`) with cookie auth — not the official API. Comments, config values, and console output are in Chinese; match that when editing existing code.

This fork is based on `caolvchong-top/twitter_download` (`upstream`) and keeps deployment-specific customizations for a GitHub Actions → remote `twitter_next` server pipeline.

## Running

```
pip3 install -r requirements.txt   # Python >= 3.10; httpx pinned to 0.28.1
python3 main.py                    # CLI：按 settings.json 批量运行
python3 main.py ci                 # GitHub Actions 批处理（读取 download_info.json）
python3 webui.py                   # 本地 WebUI（FastAPI，start_webui.bat 为 Windows 启动脚本）
```

CLI 子命令：`run`（默认）、`ci`、`user`、`tweet`、`search`、`reply`、`text`、`profile`。

- `settings.json` 为分层结构：`cookie` / `users` / `mode` / `save_path` / `advanced`。`core.config.AppConfig.from_dict` 仍兼容旧版扁平字段（`user_lst`、`has_retweet`、`down_log`、`max_concurrent_requests` 等）。
- `download_info.json`（**不在仓库内，含 cookie，已加入 .gitignore**）：CI 用的 JSON 数组，元素为 `{id, cookie, user_list, user_media_url}`。`user_list` 是逗号分隔用户名；`user_media_url` 是 `{用户名: [md5(mediaUrl), ...]}`，表示服务器已导入的媒体。
- `exiftool`（外部程序）仅用于 mp4 日期回写，CI 会安装 `libimage-exiftool-perl`；jpg 用 `piexif`。
- No tests and no linter are configured.
- API rate limits: each account has a daily API-call cap (`Rate limit exceeded`). Including retweets costs ~1 call per 19 tweets; media downloads themselves don't count.

## Architecture

### core/（CLI、WebUI、CI 共用引擎）

- `core/api.py` — GraphQL 请求、`TwitterAPI`、tweet/media 解析、`TwitterAPIError`（含 `category`）。
- `core/config.py` — `AppConfig`、cookie 解析、时间范围、URL/md5 文件名工具。
- `core/tasks.py` — 各下载任务（`download_user_media` 等），进度/CSV/Markdown 编排。
- `core/downloader.py` — `AsyncMediaDownloader`（asyncio.Queue + worker 池、`.part` 原子写入、重试/取消）与 `DownloadCache`。
- `core/postprocess.py` — 下载后处理：jpg/mp4 日期与备注回写（best-effort）；仅在 `image_format=jpg` 时把 PNG 转 JPEG。
- `core/exporters.py` — CSV / Markdown 导出。
- `core/models.py` — `MediaItem`、`TaskResult`、`DownloadProgress` 等数据类。
- `core/transaction.py` — `x-client-transaction-id` 生成。
- `ci_runner.py` — CI 批处理：多账号 cookie、缓存种子、`error_user` 汇总。
- `webui.py` / `webui/` — FastAPI 后端与前端静态资源。
- `tag_down.py` / `text_down.py` / `reply_down.py` / `profile_down.py` — 配置区式的兼容入口，内部调用 `core.tasks`，并从 `main.py` 导入 `make_cli_progress` / `print_result`。

### Fork 定制（与上游的差异）

1. **md5 文件名**：所有媒体统一命名为 `md5(...).ext`（`core.config.build_md5_filename`）：
   - 视频：`md5(原始视频 URL).mp4`
   - 图片 `image_format=orig`：`md5(原始 URL + '?name=orig').<原扩展名>`
   - 图片 `jpg/png`：`md5(原始 URL).<jpg|png>`
   `extract_media_from_tweet` 的 `filename_style` 参数保留但不再影响命名。
2. **去重缓存种子**：`DownloadCache.contains()` 同时匹配 raw URL 与 `md5(raw URL)`；`download_user_media(cache_seed=...)` 由 CI 传入服务器下发的 md5 列表。
3. **下载后处理**：`AsyncMediaDownloader._process_item` 在 `os.replace` 后调用 `postprocess_media`；若发生 PNG 转 JPEG，会同步更新 `item.filename/saved_path`，确保 CSV 的 `Saved Filename` 指向真实文件。`image_format=orig/png` 时保持原格式。
4. **错误分类**：`TaskResult.error_category` 取值 `unavailable` / `not_found` / `empty` / `other`；`ci` 命令汇总为 `error_user` JSON 写入 `$GITHUB_OUTPUT`。仅在明确用户不存在时归 `not_found`；401/403/429/网络异常归 `other`。

### API request pattern

1. Headers: hardcoded public web Bearer token + user cookie (`auth_token=...; ct0=...;`); `x-csrf-token` 从 ct0 提取。
2. GraphQL 请求集中在 `core/api.py`；`core/transaction.py` 生成 `x-client-transaction-id`。
3. 分页通过 `cursor-bottom`，由 `core/tasks.py` 各任务驱动。
4. Tweet timestamp 由 `edit_control.editable_until_msecs - 3600000` 推导。
5. 时间线 API 与媒体下载均为异步 `httpx.AsyncClient`；下载器用 `asyncio.Queue` + worker（`advanced.concurrency`，默认 8）。

### Output files / CSV contract

- 每用户目录：`save_path/<调用方传入的用户名>/`（CI 为 `user_list` token，保留服务器已有目录大小写），媒体为 `md5(...).ext`。
- CSV 文件名 `{screen_name}-{YYYY-MM-DD_HH-MM-SS}.csv`，前 3 行为 preamble（用户名、时间范围、保存路径），列名固定：
  `Tweet Date, Display Name, User Name, Tweet URL, Media Type, Media URL, Saved Filename, Tweet Content, Favorite Count, Retweet Count, Reply Count`。
- 远端导入器按 `Saved Filename` stat 文件、按 `Media URL` 去重；改动列名或文件名时必须保持该契约。
- Markdown 在下载前写入；若 `image_format=jpg` 触发 PNG→JPG，可能引用旧扩展名；CI 默认 `md_output=false`。

## CI

`.github/workflows/run.yml` — manual trigger (workflow_dispatch)：
1. 掩码敏感输入；checkout；Python 3.13；安装 `libimage-exiftool-perl` 与 pip 依赖。
2. 从远端 `api/task/download/info` 拉取 `download_info.json`；把 `settings.json` 的 `save_path` 改为 `twitter`、`skip_downloaded` 改为 `true`；`mkdir -p twitter`。
3. 运行 `python3 main.py ci`（步骤 id `run_application`）。
4. rsync `twitter/` → 服务器 `/twitter-user`。
5. 以 `-G --data-urlencode` 调 `api/task/download/shutdown`，回传 `error_user`。
6. 清理旧 workflow run。
