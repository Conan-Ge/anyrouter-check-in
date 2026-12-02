# Any Router 多账号自动签到

[![GitHub Actions](https://github.com/millylee/anyrouter-check-in/workflows/PR%20Quality%20Checks/badge.svg)](https://github.com/millylee/anyrouter-check-in/actions)
[![codecov](https://codecov.io/gh/millylee/anyrouter-check-in/branch/main/graph/badge.svg)](https://codecov.io/gh/millylee/anyrouter-check-in)
[![pre-commit.ci status](https://results.pre-commit.ci/badge/github/millylee/anyrouter-check-in/main.svg)](https://results.pre-commit.ci/latest/github/millylee/anyrouter-check-in)
[![Python Version](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/downloads/)
[![Code style: ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)
[![License](https://img.shields.io/github/license/millylee/anyrouter-check-in)](LICENSE)

支持 AnyRouter、AgentRouter 和星驰 API 多账号签到，可在 Linux 服务器、GitHub Actions 或本地运行，也可配置钉钉等通知。

## 签到方式

| 平台 | 签到流程 | 如何确认结果 |
| --- | --- | --- |
| `anyrouter` | 普通 Chromium 登录后打开 `/profile` 的 Daily Check-in 区块 | 未签到时提交一次；已签到时读取今日状态，不重复领取 |
| `agentrouter` | 普通 Chromium 通过邮箱表单登录，由平台完成登录签到 | 页面显示奖励已到账或今日已签到时才记为成功 |
| `xingchi` | 使用网页登录令牌查询星驰签到接口，仅在今日未领取时提交 | 接口明确返回已领取才记为成功，不根据余额猜测奖励 |

AnyRouter 和 AgentRouter 不使用旧的签到 API 路径。遇到验证码、访问限制或无法确认签到结果时，不会把登录成功当成签到成功。通知只报告页面或接口确认的奖励金额。

## 账号和平台配置

`ANYROUTER_ACCOUNTS` 是 JSON 数组。写入 `.env` 时请将 JSON 放在同一行：

```dotenv
ANYROUTER_ACCOUNTS='[{"name":"AnyRouter 主账号","provider":"anyrouter","email":"primary@example.com","password":"your_password"},{"name":"AgentRouter 备用","provider":"agentrouter","email":"backup@example.com","password":"your_password"}]'
```

- `provider` 可省略，默认 `anyrouter`；`name` 可省略，用于区分通知里的账号。
- 邮箱密码登录不需要 `api_user`。AgentRouter 需要邮箱密码才能验证登录签到；AnyRouter 也支持有效的 `cookies.session`，采用此配置时仍须提供 `api_user` 以通过账号配置校验。
- `PROVIDERS` 可省略。内置平台默认直连；可用它按平台覆盖 `use_proxy`，也可为 AgentRouter 指定你实际使用的 HTTPS 登录域名。登录路径默认 `/login`。
- 其他平台只有在确认服务方提供并允许使用相应接口后，才配置 `domain`、`sign_in_path`、`user_info_path` 和 `api_user_key`。这类配置不影响内置平台的签到。

不要提交 `.env`、账号密码、会话 Cookie、令牌文件、Webhook 或代理订阅链接。

### 添加星驰账号

在浏览器正常登录[星驰控制台](https://api.xingchiapi.com/dashboard)。上游插件使用[星驰网页登录入口](https://xingchiapi.com/login)。登录后在开发者工具的 **Application / 应用 → Local Storage / 本地存储** 中，选择登录后仪表盘实际所在的站点，读取 `auth_token`。该值是网页登录令牌，不是以 `sk-` 开头的 API 密钥。程序不会代填星驰登录表单或处理验证码。

- **本地和服务器定时运行**：在项目目录外、仅任务用户可访问的目录新建 JSON 文件。把 `auth_token` 填入 `access_token`，把同一浏览器会话的 `refresh_token` 填入 `refresh_token`。Linux 下将文件权限设为 `600`，并让任务用户拥有该目录的写权限。签到状态查询收到 HTTP 401 时，程序会尝试续期一次，并保存服务端返回的新令牌。续期失败时需重新网页登录。

  ```json
  {"access_token":"your_dashboard_auth_token","refresh_token":"your_dashboard_refresh_token"}
  ```

  将下面的对象加入现有 `ANYROUTER_ACCOUNTS` 数组。给每个星驰账号使用独立的令牌文件。

  ```json
  {"provider":"xingchi","name":"星驰主账号","token_file":"/path/to/private/xingchi-tokens.json"}
  ```

- **GitHub Actions 或临时运行**：改用下面的对象，不能同时填写 `token_file`。在 Actions 中将账号数组存为 `production` 环境的 Secret。令牌过期后需要手动更新，工作流不会缓存令牌或修改 Secret。

  ```json
  {"provider":"xingchi","name":"星驰主账号","access_token":"your_dashboard_auth_token"}
  ```

星驰不需要 `api_user`、Cookie 或 Chromium。签到请求固定发往 `https://api.xingchiapi.com`，默认直连。需要代理时，在 `PROVIDERS` 中设置 `"xingchi":{"use_proxy":true}`，并提供 `CHECKIN_PROXY_URL`。接口行为参考 [magpie-plugin-xingchi 的签到实现](https://github.com/2228293026/magpie-plugin-xingchi/blob/6dd7876cdf395e15ec81f0bd929db412d50159a6/index.mjs#L1314-L1407)。

## Linux 服务器部署

将项目放到 `/opt/anyrouter-check-in`。在服务器安装 Python 3.11+ 和 `uv`，然后执行：

```bash
cd /opt/anyrouter-check-in
uv sync --frozen
install -d -m 755 /opt/anyrouter-check-in-standard-browser
PLAYWRIGHT_BROWSERS_PATH=/opt/anyrouter-check-in-standard-browser \
  uv run --frozen playwright install --with-deps --only-shell chromium
(umask 077; cp -n .env.example .env)
chmod 600 .env
```

编辑 `.env`，填入实际账号配置和可选的 `DINGDING_WEBHOOK`，并保持浏览器路径与安装位置一致：

```dotenv
PLAYWRIGHT_BROWSERS_PATH=/opt/anyrouter-check-in-standard-browser
```

Linux 下由 root 启动时，程序通过 `systemd-run` 以临时非 root 身份运行 Chromium。Chromium 安装目录和项目代码需允许该身份读取，`.env` 则保持仅任务用户可读，不要为解决浏览器权限而放宽它。

### 仅让 AnyRouter 走服务器代理

如果 AnyRouter 无法直连，先在服务器上配置由网络服务商支持的代理。已验证的部署使用 systemd 管理 `anyrouter-vpn.service`，仅在 `127.0.0.1:17891` 监听，并设为开机启动。**该代理服务不是项目安装时自动创建的**；已有其他本机代理时可以复用它的监听地址。不要开放公网端口、替换系统默认路由或设置全局代理。

确认代理可以独立运行后，将下面的设置合并到 `.env`，保留原来 `PROVIDERS` 中的域名等配置：

```dotenv
CHECKIN_PROXY_URL=http://127.0.0.1:17891
PROVIDERS='{"anyrouter":{"use_proxy":true},"agentrouter":{"use_proxy":false}}'
```

AgentRouter 和钉钉继续直连。选中代理的内置平台如果没有 `CHECKIN_PROXY_URL`，会报告配置错误，不会悄悄改走直连。

```bash
systemctl is-active anyrouter-vpn.service
systemctl is-enabled anyrouter-vpn.service
ss -ltn 'sport = :17891'
cd /opt/anyrouter-check-in
.venv/bin/python -u checkin.py
```

只有真实签到报告显示预期的成功数，并且钉钉已配置时日志出现 `[DingTalk]: Message push successful!`，才算通过验收。脚本在任意账号成功时就可能以状态码 `0` 退出，不能只看退出码。用自己的电脑临时转发代理的测试不能替代服务器独立运行的验证。

### 每日定时与手动补跑

在运行签到的用户的 `crontab -e` 中配置任务。示例在服务器本地时间每天 06:15 和 12:00 执行。服务器使用 `Asia/Shanghai` 时即北京时间。只需要每天执行一次时，保留早上的任务即可。已有相同任务不要重复添加：

```cron
15 6 * * * cd /opt/anyrouter-check-in && umask 077 && /usr/bin/flock -n /run/lock/anyrouter-check-in.lock /usr/bin/timeout 15m .venv/bin/python -u checkin.py >> /var/log/anyrouter-check-in.log 2>&1
0 12 * * * cd /opt/anyrouter-check-in && umask 077 && /usr/bin/flock -n /run/lock/anyrouter-check-in.lock /usr/bin/timeout 15m .venv/bin/python -u checkin.py >> /var/log/anyrouter-check-in.log 2>&1
```

示例使用 root 可写的锁和日志路径。由其他用户运行时，换成该用户可写且不会公开日志的路径。`flock` 避免签到重叠，`timeout` 限制运行时长。

仅在没有中午定时任务且已启动 `atd` 时，可以额外安排在下一个服务器本地时间 12:00 执行一次。一次性任务也使用同一把锁和日志：

```bash
printf '%s\n' 'cd /opt/anyrouter-check-in && umask 077 && /usr/bin/flock -n /run/lock/anyrouter-check-in.lock /usr/bin/timeout 15m .venv/bin/python -u checkin.py >> /var/log/anyrouter-check-in.log 2>&1' | at -M 12:00
atq
```

## GitHub Actions

Fork 仓库后，在 **Settings → Environments** 创建 `production`，在该环境下填写 `ANYROUTER_ACCOUNTS` 和可选的 `PROVIDERS`、`DINGDING_WEBHOOK` 等 Secrets。然后在 **Actions → AnyRouter 自动签到** 使用 **Run workflow** 测试。仓库工作流每六小时触发一次，与 Linux 服务器的定时任务相互独立。工作流不缓存浏览器用户资料，也不上传调试截图。

如需在 GitHub Actions 使用代理，可配置 `PROXY_SUBSCRIPTION_URL` Secret；工作流用它准备本地代理并设置 `CHECKIN_PROXY_URL`。仍需在 `PROVIDERS` 中给需要代理的平台设置 `use_proxy: true`。Linux 主机上的 systemd 代理和 GitHub Actions 不共用配置。

## 开启通知

在 `.env` 或 GitHub `production` Secrets 中配置所需渠道。钉钉读取 `DINGDING_WEBHOOK`；若机器人启用了关键词校验，可配置 `AnyRouter`，与正式报告标题 `AnyRouter Check-in Alert` 一致。

正式报告按账号列出签到结果和已确认的奖励，并汇总成功、失败数量。没有采集到的余额或奖励金额不会补填；渠道发送状态以各渠道的日志为准。

| 渠道 | 环境变量 |
| --- | --- |
| 钉钉 | `DINGDING_WEBHOOK` |
| 邮箱（SMTP） | `EMAIL_USER`、`EMAIL_PASS`、`EMAIL_TO`；可选 `EMAIL_SENDER`、`CUSTOM_SMTP_SERVER` |
| 飞书 | `FEISHU_WEBHOOK` |
| 企业微信 | `WEIXIN_WEBHOOK` |
| PushPlus | `PUSHPLUS_TOKEN` |
| Server 酱 | `SERVERPUSHKEY` |
| Telegram | `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` |
| Gotify | `GOTIFY_URL`、`GOTIFY_TOKEN`；可选 `GOTIFY_PRIORITY` |
| Bark | `BARK_KEY`；可选 `BARK_SERVER` |

## 故障排除

- **Chromium 无法启动**：核对 `PLAYWRIGHT_BROWSERS_PATH`、浏览器安装和系统库；root 任务还需确认 systemd 可用及浏览器目录可读。
- **代理连接失败**：确认服务正在监听 `.env` 中的本机端口，并通过该代理测试公开登录页。订阅返回 `403` 时，联系服务商确认订阅权限；已有客户端缓存节点可用，不代表服务器能重新拉取订阅。
- **登录成功但签到结果未知**：在普通浏览器里查看 AnyRouter 的 `/profile` 或 AgentRouter 登录后的平台提示，不要以 HTTP 200 或当前余额推断签到成功。
- **没有钉钉消息**：检查 `/var/log/anyrouter-check-in.log` 或 Actions 日志中的签到统计和 `[DingTalk]` 发送结果，再核对群机器人和关键词配置。

## 本地开发与测试

```bash
uv sync --dev --frozen
uv run playwright install --only-shell chromium
uv run pytest tests/
uv run pytest tests/ --cov=. --cov-report=html
```

真实运行前请参考 [`.env.example`](.env.example) 创建配置文件。Pytest 通过不等同于真实签到或通知送达，后者需按服务器验收步骤单独确认。

## 贡献指南

欢迎贡献代码！在提交 Pull Request 之前，请阅读[贡献指南](CONTRIBUTING.md)。项目使用 Ruff、MyPy、Bandit、Pytest 和 pre-commit：

```bash
uv sync --dev --frozen
uv run pre-commit install
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run bandit -r . -c pyproject.toml
uv run pytest tests/ --cov=.
```

## 免责声明

请只在你有权使用的账号和服务上运行，遵守平台使用条款。
