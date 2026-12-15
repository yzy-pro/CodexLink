package dev.codexlink.mobile

import java.io.IOException
import java.net.Proxy
import java.util.UUID
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLException
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import okhttp3.Call
import okhttp3.Callback
import okhttp3.ConnectionPool
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.BufferedSink

internal class AccessDenied : IOException()
internal class BadProtocol : IOException()

internal class Bridge private constructor(
    private val token: String, private val origin: String, private val client: OkHttpClient
) {
    constructor(token: String) : this(token, "http://127.0.0.1:8765", base)

    val wireless get() = origin.startsWith("https://")

    companion object {
        private val base = OkHttpClient.Builder()
            .proxy(Proxy.NO_PROXY)
            // USB reverse can outlive the HTTP server's idle timeout. Never reuse stale sockets.
            .connectionPool(ConnectionPool(0, 1, TimeUnit.SECONDS))
            .retryOnConnectionFailure(false)
            .followRedirects(false)
            .followSslRedirects(false)
            .connectTimeout(5, TimeUnit.SECONDS)
            .readTimeout(10, TimeUnit.SECONDS)
            .pingInterval(12, TimeUnit.SECONDS)
            .build()

        suspend fun pair(invite: Invitation): Bridge {
            val client = invite.client(base)
            val temporary = Bridge(invite.ticket, invite.origin, client)
            val request = temporary.request("pair").newBuilder().post(ByteArray(0).toRequestBody()).build()
            val session = temporary.execute(request, 200) { wire.decodeFromString<Session>(it) }
            if (!session.token.matches(Invitation.secret) || session.token == invite.ticket) throw BadProtocol()
            return Bridge(session.token, invite.origin, client)
        }
    }

    private fun request(path: String) = Request.Builder()
        .url("$origin/api/v1/$path")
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

    suspend fun send(id: String, submission: Submission): Receipt {
        val bytes = wire.encodeToString(submission).encodeToByteArray()
        val body = object : RequestBody() {
            override fun contentType() = "application/json; charset=utf-8".toMediaType()
            override fun contentLength() = bytes.size.toLong()
            override fun isOneShot() = true
            override fun writeTo(sink: BufferedSink) { sink.write(bytes) }
        }
        val post = request("threads/$id/messages").newBuilder().post(body).build()
        return execute(post, 202) { wire.decodeFromString(it) }
    }

    suspend fun receipt(id: String, clientId: String): Receipt =
        execute(request("threads/$id/deliveries/$clientId"), 200) { wire.decodeFromString(it) }

    private suspend fun <T> get(path: String, parse: (String) -> T): T =
        execute(request(path), null, parse)

    private suspend fun <T> execute(
        request: Request, expected: Int?, parse: (String) -> T
    ): T = suspendCancellableCoroutine { result ->
        val call = client.newCall(request)
        result.invokeOnCancellation { call.cancel() }
        call.enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                result.resumeWithException(if (e is SSLException) SSLException("TLS") else IOException())
            }

            override fun onResponse(call: Call, response: Response) {
                val rows = try {
                    response.use {
                        if (expected != null && it.code != expected) throw DeliveryError(it.code)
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
                close(if (t is SSLException) SSLException("TLS") else failure(response?.code))
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                close(if (code == 1008) AccessDenied() else IOException())
            }
        })
        awaitClose { socket.cancel() }
    }
}
