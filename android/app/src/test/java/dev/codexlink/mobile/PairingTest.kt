package dev.codexlink.mobile

import java.security.cert.CertificateException
import org.junit.Assert.*
import org.junit.Test

class PairingTest {
    private val host = listOf(192, 168, 1, 2).joinToString(".")
    private val ticket = "Z".repeat(43)
    private val pin = "a".repeat(64)
    private val fixture = "CL1:$host:8765:$pin:$ticket"

    @Test fun validPrivateEndpointsOnly() {
        for (ip in listOf(host, "10.0", "172.16", "172.31").map {
            if (it == host) it else it + ".0.1"
        }) {
            val invite = Invitation.parse(fixture.replace(host, ip))
            assertEquals("https://$ip:8765", invite.origin)
            assertEquals(ticket, invite.ticket)
            assertFalse(invite.toString().contains(ticket))
        }
    }

    @Test fun rejectUntrustedLocationsAndBadFields() {
        for (bad in listOf("127.0.0.1", "0.0.0.0", "203.0.113.1", "172.32.0.1",
            "169.254.1.1", "010.0.0.1", "localhost", "::1", "$host/other", "$host@localhost")) {
            assertThrows(IllegalArgumentException::class.java) { Invitation.parse(fixture.replace(host, bad)) }
        }
        for (bad in listOf(fixture + ":more", fixture.replace("CL1", "CL2"), fixture.dropLast(1),
            fixture.replace(pin, "x".repeat(64)), fixture.replace(":8765:", ":443:"),
            fixture.replace(":8765:", ":65536:"), fixture + "\n")) {
            assertThrows(IllegalArgumentException::class.java) { Invitation.parse(bad) }
        }
    }

    @Test fun requireServerCertificate() {
        assertThrows(CertificateException::class.java) {
            LeafTrust(pin).checkServerTrusted(emptyArray(), "EC")
        }
    }
}
