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
