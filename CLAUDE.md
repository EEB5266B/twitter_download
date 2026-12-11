# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Twitter/X downloader (images, videos/GIFs, tweet text, replies, profile info) that scrapes X's private web GraphQL API (`https://twitter.com/i/api/graphql/...`) with cookie auth — not the official API. Comments, config values, and console output are in Chinese; match that when editing existing code.

This fork is based on `caolvchong-top/twitter_download` (`upstream`, remote `upstream`) and keeps deployment-specific customizations for a GitHub Actions → remote `twitter_next` server pipeline. `origin` is a private Gitea remote.

## Running

```
pip3 install -r requirements.txt   # Python >= 3.10 (CI uses 3.13); httpx pinned to 0.28.1
python3 main.py                    # 按 settings.json 批量运行
python3 main.py ci                 # GitHub Actions 批处理（读取 download_info.json）
python3 webui.py                   # 本地 WebUI（FastAPI，默认 127.0.0.1:7860）
```

CLI 子命令：`run`（默认）、`ci`、`user`、`tweet`、`search`、`reply`、`text`、`profile`。示例：

```
python3 main.py user matchach lilmonix3 --mode media --time-range 2025-01-01:2026-12-31
python3 main.py tweet https://x.com/matchach/status/1855589540905590962
python3 main.py search "#ヨルクラ" --type media --limit 100
python3 main.py reply https://x.com/matchach/status/1855589540905590962
python3 main.py text yorukura_anime --retweet
python3 main.py profile matchach lilmonix3
```

WebUI 选项：`--port`（默认 7860）、`--config-file`、`--max-parallel`（默认 1，避免限流）、`--no-browser`。`start_webui.bat` 是 Windows 启动器（检测 Python >= 3.10、缺依赖时自动安装、自动开浏览器）。`webui.py` 启动前会 `chdir` 到项目根目录，因此 WebUI 中的相对 Cookie/保存路径都以项目根为基准；CLI 则以当前工作目录为基准。

- No tests and no linter are configured; there is no frontend build step (vanilla JS in `webui/static/`).
- `exiftool`（外部程序）仅用于 mp4 日期回写，CI 会安装 `libimage-exiftool-perl`；jpg 用 `piexif`。都只是 best-effort。
- `core/transaction.py` 额外 import `bs4`，由 `XClientTransaction` 的依赖自动带入（未直接列在 requirements.txt）。
- API rate limits: each account has a daily API-call cap (`Rate limit exceeded`). Including retweets costs ~1 call per 19 tweets; media file downloads themselves don't count.

## Configuration & credentials

- `settings.json` 为分层结构：`cookie` / `users` / `mode` / `save_path` / `advanced`。`core.config.AppConfig.from_dict` 兼容旧版扁平字段：`user_lst`、`has_retweet` / `high_lights` / `likes`、`down_log` / `autoSync`、`max_concurrent_requests`、`cookie_file` 等。
- `advanced` 字段：`time_range`、`has_video`、`image_format`（`orig` / `jpg` / `png`）、`skip_downloaded`、`md_output`、`media_count_limit`（仅控制 Markdown 分卷）、`concurrency`（1–64）、`proxy`、`wait_on_rate_limit`、`log_output`。
- Cookie 解析优先级（`resolve_cookie`）：显式传入的 raw cookie（CLI/CI entry）→ `settings.json` 的 `cookie` → 当前目录的 `cookies.txt`。值可以是 Netscape 格式文件路径，或 `auth_token=...; ct0=...;` 字符串；空值或包含 `xxxxxxxxxxx` 的占位值会被忽略。WebUI 上传会把文件写到配置文件同级的 `cookies.txt`。
- `download_info.json`（**不在仓库内，含 cookie，已加入 .gitignore**）：CI 用的 JSON 数组（也接受单个对象），元素为 `{id, cookie, user_list, user_media_url}`。`user_list` 是逗号分隔用户名（也接受列表）；`user_media_url` 是 `{用户名: [md5(mediaUrl), ...]}`，表示服务器已导入的媒体，键会做去 `@` / 小写归一。
- `cookies.txt`、`*cookies*.txt`、`download_info.json`、`*.log` 均已 gitignore；不要提交真实凭据。

## Architecture

### Entry points

- `main.py` — 参数解析；无子命令时按 `settings.json` 批量调用 `download_user_media`。`make_cli_progress` / `print_result` 也被兼容脚本复用。
- `ci_runner.py` — `main.py ci` 的实现：逐 entry 解析 cookie，为每个账号建一个 `TwitterAPI`，再对 `user_list` 中的每个用户调用 `download_user_media(cache_seed=...)`；单个用户失败不会中断批次，最终把 `error_user` 写入 `$GITHUB_OUTPUT`。即使发生严重异常也会先写 `error_user` 再抛出。
- `webui.py` / `webui/` — FastAPI 后端 + 静态前端。`webui/server.py` 定义 HTTP API，`webui/task_manager.py` 把 core 任务包装成可排队/取消/重试的 Job。
- `tag_down.py` / `text_down.py` / `reply_down.py` / `profile_down.py` — 配置区式兼容入口，内部调用 `core.tasks`。

### core/（CLI、WebUI、CI 共用引擎）

- `core/api.py` — GraphQL 端点表、`TwitterAPI`、tweet/media 解析、`TwitterAPIError`（含 `category`）。
- `core/config.py` — `AppConfig`、Cookie 解析、时间范围、URL/md5 文件名工具。
- `core/tasks.py` — 各下载任务（`download_user_media` 等），负责分页、进度回调、时间过滤、CSV/Markdown 编排。
- `core/downloader.py` — `AsyncMediaDownloader`（asyncio.Queue + worker 池、`.part` 原子写入、重试/取消）与 `DownloadCache`。
- `ci_runner.py` 内还包含 fork 专属的异常分类/文案（`TASK_ERROR_CATEGORIES`、`classify_error`、`category_label`、`result_status_text`），避免新增 `core/` 文件；分类顺序和中文文案与 `twitter_next` 保持一致。
- `core/postprocess.py` — 下载后处理：jpg/mp4 日期与备注回写（best-effort）；仅在 `image_format=jpg` 时把 PNG 转 JPEG。
- `core/exporters.py` — CSV / Markdown 导出器与各任务的列名常量。
- `core/models.py` — `MediaItem`、`TaskResult`、`DownloadProgress` 等数据类。
- `core/transaction.py` — `x-client-transaction-id` 生成（`TransactionProvider` 懒加载、协程锁、404 刷新）。

数据流：入口 → `load_config` → `_make_api` / 传入 `TwitterAPI` → task 分页取推文 → `extract_media_from_tweet` 生成 `MediaItem` → `AsyncMediaDownloader.submit` → worker 下载 → `postprocess_media` → `on_item_done` 计数/写 CSV。

### WebUI

- `create_app()` 中的接口：`/api/config`（读/存 settings，Cookie 用 `••••` 脱敏，PUT 时检测掩码保留原值）、`/api/cookie/upload|verify`、`/api/user/{name}`、`/api/tasks`（创建/列出/取消/重试/删除）、`/api/events`（SSE）、`/api/gallery`、`/media`、`/thumb`。
- 任务在内存中保存，重启即丢失。`TaskManager` 用 `asyncio.Semaphore(max_parallel)` 控制并行；SSE 进度最多每 300ms 推送一次，日志批量推送，单任务日志保留 3000 条。`batch` 任务会被转换成使用 `settings.json` 中 `users` 的 `user_media` 任务。
- 任务类型：`user_media` / `tweet` / `search` / `replies` / `user_text` / `profile`。
- 图库扫描 `save_path` 下的一级目录（忽略 `core`、`webui`、`docs`、`assets`、`__pycache__`、`node_modules`、`venv`）；缩略图缓存在 `webui/.thumbs`，可单独清理。所有文件访问经 `safe_join` 限制在保存根目录内。
- 服务固定绑定 `127.0.0.1`，仅本机访问。

### API request pattern

1. Headers: hardcoded public web Bearer token + user cookie (`auth_token=...; ct0=...;`); `x-csrf-token` 从 ct0 提取。
2. GraphQL 请求集中在 `core/api.py` 的 `_graphql_get`；端点及 features/fieldToggles 在 `ENDPOINTS` 集中定义。
3. 仅 `search`、`search_reply`、`tweet_detail` 标记 `require_tid`，需要 `x-client-transaction-id`；用户时间线/资料接口不需要。transaction provider 会用 cookie 请求 `https://x.com/home` 抓 `ondemand.s` 初始化。
4. mode → 端点：`media` → `UserMedia`；`retweet` → `UserTweets`；`highlights` → `UserHighlightsTweets`；`likes` → `Likes`（忽略时间范围）；`text` → 另一个 `UserTweets` 端点。
5. 分页通过 `cursor-bottom`，由 `core/tasks.py` 各任务驱动。注意 `media` 第一页读 `content.items`、后续页读 `moduleItems`；非 media 时间线读 `entries`，若首条是 `cursor-top` 则视为结束。搜索 `Media` 产品同样有 first-page/moduleItems 分支。
6. Tweet timestamp 优先解析 `legacy.created_at`；缺失时回退到 `edit_control.editable_until_msecs - 3600000`（编辑窗口为 1 小时）。
7. 429 处理：读 `x-rate-limit-reset`；`wait_on_rate_limit=true` 时等待重置（否则抛错），无 header 时默认等 900s。401/403 直接抛 Cookie/权限错误。请求 404 时最多刷新 2 次 transaction id 后重试。
8. 时间线 API 与媒体下载均为异步 `httpx.AsyncClient`；下载器用 `asyncio.Queue` + worker（`advanced.concurrency`，默认 8）。

### Fork 定制（与上游的差异）

1. **md5 文件名**：所有媒体统一命名为 `md5(...).ext`（`core.config.build_md5_filename`）：
   - 视频：`md5(原始视频 URL).mp4`
   - 图片 `image_format=orig`：`md5(原始 URL + '?name=orig').<原扩展名>`
   - 图片 `jpg/png`：`md5(原始 URL).<jpg|png>`
   `extract_media_from_tweet` 的 `filename_style` 参数保留但不再影响命名。
2. **去重缓存**：`DownloadCache` 把 raw URL 实时追加到 `save_dir/downloaded_urls.log`，并兼容读取旧版 pickle `cache_data.log`。`contains()` 同时匹配 raw URL 与 `md5(raw URL)`；`download_user_media(cache_seed=...)` 由 CI 传入服务器下发的 md5 列表。跳过条件还包括本地已存在同名非空文件（`.png` 会同时检查同名 `.jpg`）。
3. **下载后处理**：`AsyncMediaDownloader._process_item` 在 `os.replace` 后调用 `postprocess_media`；若发生 PNG 转 JPEG，会同步更新 `item.filename/saved_path`，确保 CSV 的 `Saved Filename` 指向真实文件。`image_format=orig/png` 时保持原格式。原图 URL（`name=orig`）返回 404 时会先回退 `name=4096x4096` 再重试一次。
4. **错误分类**：`TaskResult.error_category` 取值 `''` / `auth` / `rate_limit` / `unavailable` / `not_found` / `empty` / `other`。
   - `auth`：GraphQL 401/403（Cookie 无效/过期/无权限），或 CI 中 Cookie 解析失败。
   - `rate_limit`：GraphQL 429（`wait_on_rate_limit=false` 时直接失败；开启等待则不会报此分类）。
   - `empty`：media 模式首页无条目（`download_user_media` 专属）。
   - `not_found`：`get_user_profile` 明确找不到用户。
   - `unavailable`：`UserUnavailable` 或时间线不可见。
   - `other`：其余错误（网络、非 401/403/429 的 API 错误、初始化失败、未捕获异常）。
   本次改动只在 `core/api.py` 的 401/403、429 分支新增 `category`（2 处）；`not_found` / `unavailable` 仍由原有分支设置。`download_user_media` 原有的 `getattr(e, 'category', '') or 'other'` 直接透传，其它任务保持上游实现不改动。CI 的 Cookie 解析失败在 `ci_runner.py` 中显式归 `auth`；未知分类由服务端并入 `other`。CLI/CI 结果文案由 `ci_runner.py:result_status_text` 统一，WebUI 仍显示原始错误文本，以尽量减少对上游文件的改动。

### Output files / CSV contract

保存根为 `config.resolved_save_root()`（`save_path`，留空为 cwd）。各任务目录：

| 任务 | 目录 | CSV 文件名 |
| :--- | :--- | :--- |
| `download_user_media` | `<save_root>/<调用方传入用户名>/` | `{screen_name}-{run_tag}.csv`（likes 模式不生成 CSV） |
| `download_user_text` | `<save_root>/<profile.screen_name>/` | `{screen_name}-{run_tag}-text.csv` |
| `download_search` | `<save_root>/<sanitize(tag 或 filter)>/` | `{run_tag}-{search_mode}.csv` |
| `download_replies` | `<save_root>/<tweet_id / 用户名 / 搜索词>/` | `{run_tag}-Reply.csv` |
| `download_tweet` | `<save_root>/tweets/` | 无 |
| `download_user_profile` | `<save_root>/profile/` | 无（`{screen_name}_avatar.jpg` / `_banner.jpg` / `_description.txt`） |

- 媒体 CSV 列名固定（`MEDIA_CSV_HEADERS`）：
  `Tweet Date, Display Name, User Name, Tweet URL, Media Type, Media URL, Saved Filename, Tweet Content, Favorite Count, Retweet Count, Reply Count`。
- `Saved Filename` 语义按任务不同：`download_user_media` 写**文件名**；`download_search` 用 `full_saved_path=True` 写**绝对路径**。`Media URL` 始终是未加 `?name=orig` 的原始 URL。远端导入器依赖这些字段，改动列名/文件名/语义时必须同步。
- 只有本轮真正 `downloaded` 的媒体才写入 CSV；`skipped` / `failed` 不写。
- Preamble：user media / user text 各 3 行（用户名、时间范围、保存路径）；search / reply 各 1 行（`Run Time : ...`）。其它任务用各自的列名常量（`TEXT_CSV_HEADERS`、`SEARCH_TEXT_CSV_HEADERS`、`REPLY_CSV_HEADERS`）。
- 目录名特例：`download_user_media` 沿用调用方传入的 token（CI 即 `user_list` 中的原始大小写），避免与服务器已有目录不一致；`download_user_text` 使用 API 返回的 `profile.screen_name`。
- Markdown 仅由 `download_user_media` 在 `md_output=true` 时生成，在下载前写入；若 PNG→JPG，可能引用旧扩展名。CI 默认 `md_output=false`。

## CI

`.github/workflows/run.yml` — manual trigger (workflow_dispatch)，输入 `host` / `ssh_user_name` / `ssh_port` / `shutdown_key` / `twitter_next_url`：

1. 掩码敏感输入；checkout；Python 3.13；安装 `libimage-exiftool-perl` 与 pip 依赖；时区 `Asia/Shanghai`。
2. 从远端 `api/task/download/info?key=...` 拉取 `download_info.json`；把 `settings.json` 的 `save_path` 改为 `twitter`、`skip_downloaded` 改为 `true`；`mkdir -p twitter`。
3. 运行 `python3 main.py ci`（步骤 id `run_application`），通过 `$GITHUB_OUTPUT` 输出 `error_user=`。
4. rsync `twitter/` → 服务器 `/twitter-user`，`--exclude=downloaded_urls.log`。
5. `if: always()` 以 `-G --data-urlencode` 调 `api/task/download/shutdown`，回传 `error_user`。
6. `if: always()` 删除旧 workflow run（保留 1 天 / 最少 5 次）。

注意：`main.py ci` 对单个用户失败仍正常退出（不抛异常），失败信息通过 `error_user` JSON 传给服务器；不要用退出码判断是否有用户失败。
