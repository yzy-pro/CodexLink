package dev.codexlink.mobile

import java.io.IOException
import java.util.UUID
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
internal class Submission(@SerialName("client_id") val clientId: String, val text: String)

@Serializable
internal class Receipt(
    @SerialName("client_id") val clientId: String,
    val state: String,
    @SerialName("queue_id") val queueId: String?
) {
    fun confirmed(expected: String): Boolean =
        clientId == expected && state == "queued" && queueId != null &&
            runCatching { UUID.fromString(queueId).toString() == queueId }.getOrDefault(false)
}

internal class DeliveryError(val status: Int) : IOException()

enum class Phase { READY, SENDING, CHECKING, UNKNOWN, QUEUED, BLOCKED, INVALID, STORAGE }

data class Draft(
    val text: String = "",
    val phase: Phase = Phase.READY,
    val clientId: String? = null
) {
    val editable get() = clientId == null && phase != Phase.STORAGE
    val length get() = text.codePointCount(0, text.length)
    val valid get() = text.isNotBlank() && '\u0000' !in text && length <= 8192

    fun start(writable: Boolean, online: Boolean): Draft? {
        if (!editable || !valid || !writable || !online) return null
        return copy(phase = Phase.SENDING, clientId = UUID.randomUUID().toString())
    }

    fun check(): Draft? = if (phase == Phase.UNKNOWN && clientId != null) {
        copy(phase = Phase.CHECKING)
    } else null

    internal fun result(receipt: Receipt?, status: Int? = null): Draft {
        val id = requireNotNull(clientId)
        return when {
            receipt?.confirmed(id) == true -> Draft(phase = Phase.QUEUED)
            // Only a definitive rejection of the original POST releases the draft.
            phase == Phase.SENDING && status == 403 -> Draft(text, Phase.BLOCKED)
            phase == Phase.SENDING && status in listOf(413, 422) -> Draft(text, Phase.INVALID)
            else -> copy(phase = Phase.UNKNOWN)
        }
    }
}
