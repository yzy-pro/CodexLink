package dev.codexlink.mobile

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import java.io.IOException
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

data class Screen(
    val connected: Boolean = false,
    val wireless: Boolean = false,
    val busy: Boolean = false,
    val threads: List<ThreadInfo> = emptyList(),
    val chat: Window? = null,
    val notice: String? = null,
    val loadingHistory: Boolean = false,
    val historyError: Boolean = false,
    val drafts: Map<String, Draft> = emptyMap()
) {
    val online get() = chat?.revision != null && notice == null && !busy
}

class LinkModel(application: Application) : AndroidViewModel(application) {
    private val current = MutableStateFlow(Screen())
    val state = current.asStateFlow()
    private var bridge: Bridge? = null
    private var work: Job? = null
    private var older: Job? = null

    private val pending = PendingStore(application)
    private var deliveries = SupervisorJob(viewModelScope.coroutineContext[Job])

    private fun put(id: String, draft: Draft) {
        val state = current.value
        current.value = state.copy(drafts = state.drafts + (id to draft))
    }

    fun edit(id: String, text: String) {
        val state = current.value
        val thread = state.chat?.thread ?: return
        if (thread.id == id && thread.writeScope && state.drafts[id]?.editable == true) {
            put(id, Draft(text))
        }
    }

    fun send(id: String) = deliver(id, query = false)
    fun checkReceipt(id: String) = deliver(id, query = true)

    private fun deliver(id: String, query: Boolean) {
        val api = bridge ?: return
        val state = current.value
        val thread = state.chat?.thread ?: return
        if (thread.id != id || !state.online) return
        val draft = state.drafts[id] ?: return
        val next = (if (query) draft.check() else draft.start(thread.writeScope, state.online)) ?: return
        val clientId = requireNotNull(next.clientId)
        put(id, next)
        // Navigation cancels the live window, not a submission already in flight.
        viewModelScope.launch(deliveries) {
            if (!query && !pending.save(id, clientId)) {
                put(id, Draft(next.text, Phase.STORAGE))
                return@launch
            }
            val result = try {
                val receipt = if (query) api.receipt(id, clientId)
                    else api.send(id, Submission(clientId, next.text))
                next.result(receipt)
            } catch (e: DeliveryError) {
                if (e.status == 401 || (!query && e.status == 404)) {
                    disconnect("访问被拒绝，请检查令牌和电脑端授权")
                    return@launch
                }
                next.result(null, e.status)
            } catch (_: IOException) {
                next.result(null)
            }
            if (result.clientId == null && !pending.save(id, null)) {
                put(id, next.copy(phase = Phase.UNKNOWN))
            } else {
                put(id, result)
            }
        }
    }

    fun acknowledge(id: String, clientId: String) {
        val state = current.value
        val draft = state.drafts[id] ?: return
        if (state.chat?.thread?.id != id || draft.clientId != clientId) return
        put(id, draft.check() ?: return)
        viewModelScope.launch(deliveries) {
            put(id, if (pending.save(id, null)) Draft() else draft)
        }
    }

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

    fun pair(raw: String) {
        if (current.value.busy || current.value.connected) return
        val invite = try {
            Invitation.parse(raw)
        } catch (_: IllegalArgumentException) {
            current.value = Screen(notice = "不是有效的 Codex Link 私网配对码")
            return
        }
        current.value = Screen(busy = true, wireless = true)
        work = viewModelScope.launch {
            try {
                val api = Bridge.pair(invite)
                bridge = api
                current.value = Screen(connected = true, wireless = true, threads = api.threads())
            } catch (_: DeliveryError) {
                disconnect("配对码已失效或已被使用，请在电脑上重新生成")
            } catch (_: javax.net.ssl.SSLException) {
                disconnect("无法验证电脑证书，请确认电脑和配对码")
            } catch (_: IOException) {
                disconnect("配对失败，请检查局域网或 Tailscale，以及电脑服务，然后重新生成配对码")
            } catch (_: java.security.GeneralSecurityException) {
                disconnect("无法建立安全连接")
            }
        }
    }

    fun disconnect(reason: String? = null) {
        older?.cancel()
        work?.cancel()
        deliveries.cancel()
        deliveries = SupervisorJob(viewModelScope.coroutineContext[Job])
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
                current.value = Screen(connected = true, wireless = api.wireless, threads = rows, drafts = current.value.drafts)
            } catch (_: AccessDenied) {
                disconnect("访问被拒绝，请检查令牌和电脑端授权")
            } catch (_: BadProtocol) {
                disconnect("无法识别 Bridge 返回的对话列表")
            } catch (_: IOException) {
                current.value = current.value.copy(busy = false, notice = if (api.wireless) "请检查局域网或 Tailscale，以及电脑服务" else "连接失败，请检查 Bridge 和 USB 转发")
            }
        }
    }

    fun open(thread: ThreadInfo) {
        val api = bridge ?: return
        older?.cancel()
        work?.cancel()
        if (thread.id !in current.value.drafts) {
            viewModelScope.launch(deliveries) {
                val restored = pending.load(thread.id)
                if (thread.id !in current.value.drafts) put(thread.id, restored)
            }
        }
        current.value = current.value.copy(chat = Window(thread), notice = null, busy = true)
        work = viewModelScope.launch {
            var backoff = 1000L
            while (isActive) {
                var first = true
                try {
                    // The WebSocket summary omits write_scope. Refresh it on reconnect.
                    if (current.value.notice != null) {
                        val refreshed = api.threads().firstOrNull { it.id == thread.id } ?: throw AccessDenied()
                        val latest = current.value
                        current.value = latest.copy(chat = latest.chat?.copy(thread = refreshed))
                    }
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
                } catch (_: javax.net.ssl.SSLException) {
                    disconnect("安全连接已失效，请在电脑上重新生成配对码")
                    return@launch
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
