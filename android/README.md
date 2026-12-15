# Codex Link · Android 只读预览

Android 10 及以上，Kotlin + Jetpack Compose。使用 Android Studio 打开本目录（不是仓库根目录）。
命令行构建使用 JDK 21、Android SDK Platform 36、Build Tools 36.0.0，设置 ANDROID_HOME 或在不提交的 local.properties 里设置 sdk.dir。

```bash
# 在 android/ 下运行
./gradlew testDebugUnitTest lintDebug assembleDebug
adb devices
adb install -r app/build/outputs/apk/debug/app-debug.apk
adb reverse tcp:8765 tcp:8765
```

有多个设备时，每条 adb 命令加上 `-s 目标设备`。拔线、重启或更换设备后需要重新设置转发。
再按[仓库说明](../README.md)启动只读 Bridge。设备令牌由电脑端 init-token 生成，位于用户状态目录的 codexlink/device.token；不要使用模型密钥。只在可信设备上手动输入，切勿把真实令牌放进 adb 命令、仓库、截图、日志或问题反馈。

1. 进入「连接电脑」，输入令牌。应用仅通过 USB 转发访问 127.0.0.1:8765，不需要对局域网或公网监听。
2. 按项目浏览授权的对话，搜索标题或项目名。会话详情先显示最近 50 条可见消息及轮次、排队状态。滚到顶部点「加载更早消息」可继续向前翻页；状态不等同于单条消息的回执。
3. 连接中断会退避重连，成功后从快照重新建立最近窗口，早期历史按需重新加载。访问被撤销时退出。使用「断开连接」清空应用中的会话状态，再运行 `adb reverse --remove tcp:8765` 取消转发。

此版本没有发送、审批和公网连接功能。令牌仅保存在内存中；不要使用不可信键盘或不受信任的电脑。系统截图和最近任务预览受保护。
