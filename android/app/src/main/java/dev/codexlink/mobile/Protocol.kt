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
    val pending: Int = 0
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

data class Window(
    val thread: ThreadInfo,
    val revision: String? = null,
    val messages: List<Message> = emptyList(),
    val before: Long? = null
) {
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
        frame.removed.forEach { rows.remove(it) }
        for (message in frame.messages) rows[message.id] = message
        return Window(
            frame.thread.copy(status = frame.status, pending = frame.pending),
            frame.revision, rows.values.sortedBy { it.ordinal }, frame.before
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
