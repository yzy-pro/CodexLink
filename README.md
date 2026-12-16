# Codex Link · Codex 互联

Android 访问电脑上原有 Codex 对话的个人项目。当前可运行 **Ubuntu Bridge、命令行观察器和 Android 双向聊天预览客户端（默认只读）**。默认通过 USB 端口转发访问本机，也可显式开启私网扫码连接，不提供公网入口。

[Android 构建与连接](android/README.md) · [协议说明](protocol/v1.md)

## 在 Ubuntu 上试用

需要 Python 3.12、uv、当前用户的桌面 Codex。无需输入模型密钥。退出用 Ctrl+C。
从仓库根目录开始。请从桌面复制你要授权的对话链接，取最后的 UUID，勿将其提交到仓库。

```bash
cd bridge
uv sync --frozen
read -rp 'Thread UUID: ' TID
uv run --frozen codexlink doctor --thread "$TID"
uv run --frozen codexlink init-token  # 仅首次执行
uv run --frozen codexlink serve --thread "$TID"
```

### 改用局域网扫码（0.5 预览）

同一可信局域网、电脑有 OpenSSL、手机安装 0.5 版。以下命令代替 USB 模式的 `serve`，不需要 `init-token` 和端口转发。仅选你要共享的会话和电脑实际拥有的私网 IPv4。先试用[合成服务](docs/testing.md)，不需要真实会话。

```bash
# 在 bridge/ 下运行
read -rp 'Private IPv4: ' LAN
read -rp 'Thread UUID: ' TID
uv run --frozen codexlink pair --lan "$LAN" --thread "$TID"
```

在手机点「扫码连接电脑」，只扫本机私密终端里的二维码。**不要分享、截屏或录制配对码。** 票据两分钟内一次有效。默认只读，发送限制与 USB 一致。电脑端 Ctrl+C 退出并撤销访问，下次重新运行扫码。不要做路由端口转发或关闭防火墙。详情见[配对边界](protocol/v1.md)。

### 改用 Tailscale 跨网扫码（0.5.1 只读预览）

两端先加入自己控制的同一 Tailscale 网络，手机使用 0.5.1 或更新版。Bridge 只会绑定 Ubuntu 上 `tailscale0` 的本机 Tailscale IPv4；不能手填地址，不会回退到其他接口。先按[合成验收步骤](docs/testing.md)用移动数据测试，不需要真实对话。

```bash
cd bridge
read -rp 'Thread UUID: ' TID
uv run --frozen codexlink pair --tailnet --port 18765 --thread "$TID"
```

该模式只读，不接受 `--send-to`。只在私密终端配对，电脑按 Ctrl+C 撤销本次访问。通过 Tailscale 访问策略限制到指定设备和端口，不要用 Funnel 或公网转发。

### USB 命令行观察器

另开终端查看同步状态，需显示本机对话正文时加 `--show-text`；只看当前快照加 `--once`。

```bash
cd bridge
read -rp 'Thread UUID: ' TID
uv run --frozen codexlink-view --thread "$TID"
```

- 默认 USB 服务只绑定 127.0.0.1:8765，禁止直接转发到公网。标记为 `desktop_running` 仅表示观察到同用户的内置 App Server 进程，不保证目标会话已加载。
- 多个会话可重复传入 `--thread`。默认拒绝发送。确需写入时，另加 `--send-to 同一UUID`，仅接受执行中会话。只有你确认目标窗口已加载时才可额外指定 `--allow-loaded-idle`，此时也接受上一轮已完成的会话。不会自动恢复历史会话。真实发送可能产生模型费用，且沿用桌面权限。
- USB 模式使用单设备随机令牌，保存在 `~/.local/state/codexlink/device.token` (0600)。不要分享文件、令牌或含正文的终端截图。停止服务后移走旧令牌并重新初始化可撤销旧凭证。消息经官方 queue 参数传入，同机能查看进程参数的程序可能短暂看到文字，勿发送密钥。
- `deliveries.sqlite` 只保存客户端 ID、会话 ID、消息摘要与回执。请勿在有待核对消息时清理。丢失投递记录后不能再保证去重。

[进度与测试边界](docs/progress.md) · [协议](protocol/v1.md) · [测试](docs/testing.md) · [设计原案](docs/design-v1.md) · [需求](docs/requirements.md) · [架构](docs/architecture.md)
