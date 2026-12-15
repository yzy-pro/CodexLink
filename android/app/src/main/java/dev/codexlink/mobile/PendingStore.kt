package dev.codexlink.mobile

import android.content.Context
import java.security.MessageDigest
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

// One unresolved submission per thread. No token, raw thread ID or message body on disk.
internal class PendingStore(context: Context) {
    private val prefs by lazy { context.getSharedPreferences("pending", Context.MODE_PRIVATE) }

    private fun key(thread: String) = MessageDigest.getInstance("SHA-256")
        .digest(thread.encodeToByteArray()).joinToString("") { "%02x".format(it) }

    suspend fun load(thread: String) = withContext(Dispatchers.IO) {
        val id = prefs.getString(key(thread), null)
        when {
            id == null -> Draft()
            runCatching { UUID.fromString(id).toString() == id }.getOrDefault(false) ->
                Draft(phase = Phase.UNKNOWN, clientId = id)
            else -> Draft(phase = Phase.STORAGE)
        }
    }

    // Wait for durable storage before POST, not just an in-memory preferences update.
    suspend fun save(thread: String, id: String?) = withContext(Dispatchers.IO) {
        prefs.edit().putString(key(thread), id).commit()
    }
}
