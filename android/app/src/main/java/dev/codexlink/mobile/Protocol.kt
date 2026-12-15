package dev.codexlink.mobile

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

internal val wire = Json { ignoreUnknownKeys = true }

@Serializable
data class ThreadInfo(
    val id: String,
    val title: String,
    val project: String,
    val status: String = "unknown",
    val pending: Int = 0,
    @SerialName("write_scope") val writeScope: Boolean = false
)

@Serializable
data class Message(
    val id: String,
    val ordinal: Long,
    val role: String,
    val text: String,
    @SerialName("turn_id") val turnId: String
)

@Serializable
data class Frame(
    val type: String,
    val thread: ThreadInfo,
    val status: String,
    val pending: Int,
    val revision: String,
    val messages: List<Message>,
    val base: String? = null,
    val removed: List<String> = emptyList(),
    val before: Long? = null
)

@Serializable
data class HistoryPage(val thread: ThreadInfo, val messages: List<Message>, val before: Long? = null)

data class Window(
    val thread: ThreadInfo,
    val revision: String? = null,
    val messages: List<Message> = emptyList(),
    val before: Long? = null,
    val paging: Boolean = false
) {
    fun prepend(cursor: Long, page: HistoryPage): Window {
        require(page.thread.id == thread.id && cursor == before)
        require(page.before == null || (page.before >= 0 && page.before < cursor &&
            page.before == page.messages.minOfOrNull { it.ordinal }))
        require(page.messages.all { it.ordinal in 0 until cursor })
        // A delayed REST response must never overwrite the more recent WebSocket state.
        val rows = (page.messages + messages).associateBy { it.id }.values.sortedBy { it.ordinal }
        return copy(messages = rows, before = page.before, paging = true)
    }

    fun apply(frame: Frame): Window {
        require(frame.thread.id == thread.id && frame.revision.isNotBlank())
        val rows = when (frame.type) {
            "thread.snapshot" -> mutableMapOf()
            "thread.updated" -> {
                require(revision != null && frame.base == revision)
                messages.associateByTo(mutableMapOf()) { it.id }
            }
            else -> throw IllegalArgumentException("Unsupported event")
        }
        val pinned = paging && frame.type == "thread.updated" && frame.before != null
        if (pinned) {
            // Entries older than the live window have rolled into loaded history.
            val boundary = requireNotNull(frame.before)
            frame.removed.forEach { id ->
                if ((rows[id]?.ordinal ?: boundary) >= boundary) rows.remove(id)
            }
        } else {
            if (frame.type == "thread.updated" && paging) {
                // A shrinking window no longer covers a stable boundary. Resync instead.
                throw IllegalArgumentException("History window changed")
            }
            frame.removed.forEach { rows.remove(it) }
        }
        for (message in frame.messages) rows[message.id] = message
        return Window(
            frame.thread.copy(status = frame.status, pending = frame.pending, writeScope = thread.writeScope),
            frame.revision, rows.values.sortedBy { it.ordinal },
            if (pinned) before else frame.before, pinned
        )
    }
}

fun ThreadInfo.statusText(): String {
    val label = when (status) {
        "completed" -> "已完成"
        "inProgress" -> "执行中"
        "waitingForApproval" -> "等待审批"
        "waitingForInput" -> "等待输入"
        "interrupted" -> "已中断"
        "failed" -> "失败"
        else -> "状态未知"
    }
    return if (pending > 0) "$label · 排队 $pending" else label
}
