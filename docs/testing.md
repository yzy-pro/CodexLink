# 测试规范
单测使用临时 SQLite 和替身；覆盖越权、版本不兼容、消息过滤、状态变化和幂等。集成测试使用临时 HOME + 回环模拟服务。
真实桌面只读核对限定专用会话，禁止自动发送。另行授权后，保持专用窗口空闲并记录发送、入队、执行、首个可见文本和完成时间；用户确认窗口有无手动刷新。反向由用户在桌面发送测试标记，观察客户端接收。重启后对比消息 ID、检查重发与丢失。

从 bridge/ 执行：
```bash
uv sync --frozen
uv run --frozen ruff check src tests
uv run --frozen pytest -q
uv run --frozen python ../tools/codex_link_probe.py
```

最后一项要求 Ubuntu 桌面内置运行时和较短的本地目录路径（Unix socket 长度限制），不需要真实 API Key。探针临时启动 loopback HTTP 模型、独立 App Server 和 Bridge，五次模拟请求后关闭，若环境不兼容应直接失败。pytest 禁用系统插件自动加载，避免 ROS 环境混入。

本机验证记录、回滚副本与补丁保留在未跟踪的 docs/verification/ 中。不要将会话标识、个人路径、访问令牌、ADB 日志或屏幕截图提交到远端。

Android 从 android/ 运行 `./gradlew testDebugUnitTest lintDebug assembleDebug`。连通性验证先使用合成数据、临时令牌与 adb reverse，不得用生产凭证驱动测试。先检查快照，触发同一条目更新和排队数量变更，再停止并重启测试服务，确认同一会话重新加载，不重复渲染。

公开提交前先明确暂存文件，检查 `git diff --cached`，再在根目录执行 `python3 tools/check_public.py`。此脚本检查暂存快照及 Gradle Wrapper 哈希，不能替代人工检查。不要提交 APK 或本机安装日志。

## Android 合成投递联调

使用专用测试设备或模拟器。先确认没有占用同一转发的真实连接。在 bridge/ 下运行 `uv run --frozen python ../tools/android_demo.py`，另开终端执行 `adb -s 目标设备 reverse tcp:8765 tcp:18765`。仅在此隔离服务输入 42 个大写 X，不使用真实凭证或正文。模拟服务只监听本机，使用真实 HTTP、WebSocket、临时投递账本和内存桌面替身，不执行桌面命令。

1. Reader 无输入框。Blocked 发送被拒后保留草稿，Mock calls 仍为 0。切换对话检查草稿互不影响。
2. Queue 连点发送，Mock calls 只增 1，回执为已入队，顶部仍为已完成。断网时不能发送，恢复后检查草稿。
3. Lost receipt 模拟已入队但 HTTP 返回 503。强停并重开应用，保持模拟服务不退出，重新连接后查询回执。应能确认入队，Mock calls 不再增加。不可据此声称模型已执行。
4. 联调结束执行 `adb -s 目标设备 reverse --remove tcp:8765`，Ctrl+C 停止模拟服务。模拟服务退出会删除临时账本。

## 反向同步与局域网合成联调

- 在 bridge/ 下启动 `uv run --frozen python ../tools/android_demo.py --desktop-update`。按前文 USB 方法连接，进入 Reader 后约 6 秒，电脑替身会追加一条用户输入和一条回复。保持服务开启，强停应用再连接，应恰好显示一份相同历史，不应有手机发送。
- 真机扫码测试：确认电脑和手机在同一个可信局域网，改用下列命令（不需要 adb 转发，不输入 USB 令牌）：

```bash
read -rp 'Private IPv4: ' LAN
uv run --frozen python ../tools/android_demo.py --lan "$LAN" --desktop-update
```

- 用应用扫描电脑显示的二维码。Reader 用于反向更新，Queue 用于手动连点防重，Blocked 用于拒发。模拟 503 的 Lost receipt 仅在 USB 模式开放。测试后在终端按 Ctrl+C 关闭服务。重新配对必须重新生成二维码。
- 负例：拒绝重复或过期票据、HTTP 换票、非私网地址和错误证书指纹。不得使用真实凭证制作图片，不得提交测试截图或可用的二维码。

## 断线重连不重发（Android 合成回归）

使用独占的测试设备或模拟器，不要在真实对话上测试。从 bridge/ 执行
`uv run --frozen python ../tools/android_demo.py --check-reconnect`，按前文 USB 方法转发并连接。
该模式只在回环地址监听，不能与 `--lan` 同用，也不需要真实会话或相机。

1. 按终端提示依次打开 Blocked、Queue、Lost receipt。每项在 120 秒内输入一段合成文本，**只点一次发送**，留在该会话，不要再点击、切换页面或查询回执。
2. 服务返回响应后主动停听 4 秒，保留原来的临时账本和计数。手机应提示同步中断，恢复后无需重新输入令牌。服务最多等待 45 秒，必须看到列表刷新和对应会话的新快照，之后继续观察 18 秒。
3. 每项显示 PASS 后再返回列表进入下一项。切换测试项时服务会再次重启，等待自动恢复即可。Blocked 应为 403、草稿保留、模拟调用 0 次；Queue 为 202、已入队、调用 1 次；Lost receipt 为 503、投递待确认、调用 1 次。界面状态需单独核对。
4. 每项必须只有一次消息 POST。在账本去重前统计请求，即使相同提交被账本合并也会判失败。错误项目、观察期中断、超时或额外提交均不能通过。三项完成后服务自动退出，按前文撤销转发。

此测试观察服务收到的请求，不测量断网时未到达服务的尝试，也不能证明更长时间、应用重启或实际 Wi-Fi / 移动网络切换的行为。

## Tailscale 移动数据验收（0.5.1 只读预览）

先让 Ubuntu 和 Android 加入同一个你控制的 Tailscale 网络，在该网络的访问策略中只允许要测试的手机访问电脑的 TCP 18765。不要启用 Funnel、路由器端口转发、子网通告、出口节点或 Tailscale SSH；不需要更改系统防火墙。电脑必须用 Linux 的默认 TUN 接口 `tailscale0`，且普通用户可以绑定该接口；失败时不要用公网地址或其他接口替代。

1. 用 0.5.1 或更新版 CodexLink。先断开 USB，关闭手机 Wi-Fi，启用移动数据，确认 Tailscale 仍已连接。
2. 在 bridge/ 的私密交互终端运行 `uv run --frozen python ../tools/android_demo.py --tailnet --desktop-update`。手机扫码，打开 Reader。核对只有只读会话、没有输入框；快照之后应自动出现两条合成消息。
3. 临时关闭手机 Tailscale，确认同步中断；打开后观察自动恢复。服务退出后确认手机不能继续读取，重新配对需要新码。不要记录或分享有效二维码。验证完成后在电脑按 Ctrl+C。
4. 单测与替身只验证参数、接口绑定、证书及配对规则，不能用它们替代移动数据真机结果。不需要真实 Codex 会话或模型调用。
