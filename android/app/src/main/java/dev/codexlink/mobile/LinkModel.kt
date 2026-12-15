package dev.codexlink.mobile

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import java.io.IOException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

data class Screen(
    val connected: Boolean = false,
    val busy: Boolean = false,
    val threads: List<ThreadInfo> = emptyList(),
    val chat: Window? = null,
    val notice: String? = null,
    val loadingHistory: Boolean = false,
    val historyError: Boolean = false
)

class LinkModel : ViewModel() {
    private val current = MutableStateFlow(Screen())
    val state = current.asStateFlow()
    private var bridge: Bridge? = null
    private var work: Job? = null
    private var older: Job? = null

    fun loadOlder() {
        val api = bridge ?: return
        val screen = current.value
        val chat = screen.chat ?: return
        val cursor = chat.before ?: return
        if (screen.loadingHistory || screen.notice != null) return
        current.value = screen.copy(chat = chat.copy(paging = true), loadingHistory = true, historyError = false)
        older = viewModelScope.launch {
            try {
                val page = api.history(chat.thread.id, cursor)
                val latest = current.value
                val merged = latest.chat?.prepend(cursor, page) ?: return@launch
                current.value = latest.copy(chat = merged, loadingHistory = false)
            } catch (_: AccessDenied) {
                disconnect("会话访问权限已变更")
            } catch (_: IOException) {
                current.value = current.value.copy(loadingHistory = false, historyError = true)
            } catch (_: IllegalArgumentException) {
                current.value = current.value.copy(loadingHistory = false, historyError = true)
            }
        }
    }

    fun connect(token: String) {
        val key = token.trim()
        if (key.length !in 32..512 || key.any { it.code !in 33..126 }) {
            current.value = Screen(notice = "请输入电脑端生成的完整设备令牌")
            return
        }
        bridge = Bridge(key)
        list()
    }

    fun disconnect(reason: String? = null) {
        older?.cancel()
        work?.cancel()
        bridge = null
        current.value = Screen(notice = reason)
    }

    fun list() {
        val api = bridge ?: return
        older?.cancel()
        work?.cancel()
        current.value = current.value.copy(busy = true, chat = null, notice = null, loadingHistory = false, historyError = false)
        work = viewModelScope.launch {
            try {
                val rows = api.threads()
                current.value = Screen(connected = true, threads = rows)
            } catch (_: AccessDenied) {
                disconnect("访问被拒绝，请检查令牌和电脑端授权")
            } catch (_: BadProtocol) {
                disconnect("无法识别 Bridge 返回的对话列表")
            } catch (_: IOException) {
                current.value = current.value.copy(busy = false, notice = "连接失败，请检查 Bridge 和 USB 转发")
            }
        }
    }

    fun open(thread: ThreadInfo) {
        val api = bridge ?: return
        older?.cancel()
        work?.cancel()
        current.value = current.value.copy(chat = Window(thread), notice = null, busy = true)
        work = viewModelScope.launch {
            var backoff = 1000L
            while (isActive) {
                var first = true
                try {
                    api.frames(thread.id).collect { frame ->
                        val reset = frame.type == "thread.snapshot"
                        require(!first || reset)
                        if (reset) older?.cancel()
                        val latest = current.value
                        val window = requireNotNull(latest.chat).apply(frame)
                        current.value = latest.copy(
                            chat = window, notice = null, busy = false,
                            loadingHistory = !reset && latest.loadingHistory,
                            historyError = !reset && latest.historyError
                        )
                        first = false
                        backoff = 1000L
                    }
                } catch (_: AccessDenied) {
                    disconnect("会话不可访问，请检查设备和对话授权")
                    return@launch
                } catch (_: BadProtocol) {
                    disconnect("无法识别 Bridge 的消息格式")
                    return@launch
                } catch (_: IllegalArgumentException) {
                    // Discard incompatible deltas and restart at a full snapshot.
                } catch (_: IOException) {
                    // Network interruptions are recoverable. Do not log messages or credentials.
                }
                current.value = current.value.copy(
                    busy = false, notice = "同步中断 · ${backoff / 1000} 秒后重新连接"
                )
                delay(backoff)
                backoff = (backoff * 2).coerceAtMost(15000L)
            }
        }
    }
}
