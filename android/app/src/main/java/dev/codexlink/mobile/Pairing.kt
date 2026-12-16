package dev.codexlink.mobile

import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager
import kotlinx.serialization.Serializable
import okhttp3.OkHttpClient

@Serializable
internal class Session(val token: String)

internal class Invitation private constructor(
    val origin: String,
    private val fingerprint: String,
    val ticket: String
) {
    companion object {
        val secret = Regex("[A-Za-z0-9_-]{43}")

        fun parse(raw: String): Invitation {
            require(raw.length <= 160)
            val parts = raw.split(':')
            require(parts.size == 5 && parts[0] in setOf("CL1", "CLT1"))
            val (_, host, port, digest, ticket) = parts
            val ip = host.split('.').map {
                val n = it.toInt()
                require(n in 0..255 && n.toString() == it)
                n
            }
            require(ip.size == 4)
            require(if (parts[0] == "CL1") {
                ip[0] == 10 || ip[0] == 172 && ip[1] in 16..31 ||
                    ip[0] == 192 && ip[1] == 168
            } else {
                ip[0] == 100 && ip[1] in 64..127 &&
                    !(ip[1] == 100 && ip[2] in setOf(0, 100)) &&
                    !(ip[1] == 115 && ip[2] in 92..93) &&
                    ip != listOf(100, 101, 102, 103)
            })
            require(port.toInt() in 1024..65535 && port.toInt().toString() == port)
            require(digest.matches(Regex("[a-f0-9]{64}")) && ticket.matches(secret))
            return Invitation("https://$host:$port", digest, ticket)
        }
    }

    fun client(base: OkHttpClient): OkHttpClient {
        val trust = LeafTrust(fingerprint)
        val context = SSLContext.getInstance("TLS")
        context.init(null, arrayOf(trust), null)
        // Only this connection trusts the scanned leaf; keep OkHttp's IP/SAN check.
        return base.newBuilder().sslSocketFactory(context.socketFactory, trust).build()
    }
}

internal class LeafTrust(private val expected: String) : X509TrustManager {
    override fun getAcceptedIssuers() = emptyArray<X509Certificate>()

    override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) {
        throw CertificateException()
    }

    override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
        val leaf = chain.singleOrNull() ?: throw CertificateException()
        leaf.checkValidity()
        val actual = MessageDigest.getInstance("SHA-256").digest(leaf.encoded)
            .joinToString("") { "%02x".format(it) }
        if (actual != expected) throw CertificateException()
    }
}
