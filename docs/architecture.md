# 运行边界
Android → USB 转发或显式开启的局域网或 Tailscale 私网 TLS → 本机 Bridge → 独立桌面适配器 → 只读历史 / 官方 queue。
Bridge 自有数据库仅跟踪投递去重；不复制聊天内容。客户端视图按会话和消息 ID 合并。
Ubuntu 首先使用桌面内置运行时，不隐式切换到 PATH 版本。Windows 后续实现同一适配接口。
真实桌面和隔离 App Server 必须分别验收；不把模拟事件当作桌面流式证据。

## 已落地模块
- bridge/src/codexlink/desktop.py：Desktop.thread / snapshot / preflight / enqueue，唯一依赖 Ubuntu 的数据访问与投递实现。当前限定 state_5、thread_history_1、queue_1；版本冲突或缺列停止，不迁移。每次短连接 mode=ro、query_only，按 thread_id 过滤。只读 config.toml 中的服务商标识进行本地比对。
- delivery.py：Bridge 自有 SQLite 通过唯一主键先提交投递占位，再执行 CLI。并发副本不会重复调用；无法确定的结果保持 unknown。不是跨进程原子事务，不承诺一定送达。
- api.py：FastAPI 认证、受限 REST、WebSocket 快照及增量。线程池隔离同步读取与子进程。viewer.py 为只读参考客户端。
- 工具和系统记录不输出。只有结构化的 userMessage 文本与 agentMessage 的已知阶段可见。数据库中未记录的首条提问不会凭标题或上下文推断。
- 默认不启动后台进程。当前没有公网入口、远程命令执行接口、远程审批、项目通配授权或持久化设备绑定。
- pairing.py：仅 pair 模式监听私网：局域网使用显式地址，Tailscale 模式仅绑定本机 Tailscale IPv4 与 Linux `tailscale0`，且仅允许只读，使用一次性票据换取独立的内存会话令牌，复用原有的授权和投递账本。USB 模式不挂载换票接口。扫码不读取电脑的长期设备令牌。
