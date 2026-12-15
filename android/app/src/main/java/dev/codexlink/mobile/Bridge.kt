package dev.codexlink.mobile

import java.io.IOException
import java.net.Proxy
import java.util.UUID
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.serialization.decodeFromString
import okhttp3.Call
import okhttp3.Callback
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener

internal class AccessDenied : IOException()
internal class BadProtocol : IOException()

internal class Bridge(private val token: String) {
    companion object {
        private val client = OkHttpClient.Builder()
            .proxy(Proxy.NO_PROXY)
            .followRedirects(false)
            .followSslRedirects(false)
            .connectTimeout(5, TimeUnit.SECONDS)
            .readTimeout(10, TimeUnit.SECONDS)
            .pingInterval(12, TimeUnit.SECONDS)
            .build()
    }

    private fun request(path: String) = Request.Builder()
        .url("http://127.0.0.1:8765/api/v1/$path")
        .header("Authorization", "Bearer $token")
        .build()

    private fun failure(status: Int?) = when (status) {
        401, 403, 404 -> AccessDenied()
        else -> IOException()
    }

    suspend fun threads(): List<ThreadInfo> = get("threads") { body ->
        wire.decodeFromString<List<ThreadInfo>>(body).also { data ->
            require(data.all { row -> UUID.fromString(row.id).toString() == row.id })
            require(data.distinctBy { row -> row.id }.size == data.size)
        }
    }

    suspend fun history(id: String, before: Long): HistoryPage =
        get("threads/$id/messages?before=$before&limit=50") { wire.decodeFromString(it) }

    private suspend fun <T> get(path: String, parse: (String) -> T): T = suspendCancellableCoroutine { result ->
        val call = client.newCall(request(path))
        result.invokeOnCancellation { call.cancel() }
        call.enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                result.resumeWithException(IOException())
            }

            override fun onResponse(call: Call, response: Response) {
                val rows = try {
                    response.use {
                        if (!it.isSuccessful) throw failure(it.code)
                        val body = it.body?.string() ?: throw BadProtocol()
                        parse(body)
                    }
                } catch (e: Exception) {
                    result.resumeWithException(if (e is IOException) e else BadProtocol())
                    return
                }
                result.resume(rows)
            }
        })
    }

    fun frames(id: String): Flow<Frame> = callbackFlow {
        val socket = client.newWebSocket(request("threads/$id/events"), object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) {
                try {
                    if (!trySend(wire.decodeFromString<Frame>(text)).isSuccess) close(IOException())
                } catch (_: IllegalArgumentException) {
                    close(BadProtocol())
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                close(failure(response?.code))
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                close(if (code == 1008) AccessDenied() else IOException())
            }
        })
        awaitClose { socket.cancel() }
    }
}
