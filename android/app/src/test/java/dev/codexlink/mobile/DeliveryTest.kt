package dev.codexlink.mobile

import java.util.UUID
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.*
import org.junit.Test

class DeliveryTest {
    private val sending = Draft("你好").start(true, true)!!
    private val id = requireNotNull(sending.clientId)
    private val queue = UUID.randomUUID().toString()

    @Test fun onlyListGrantsWriteScope() {
        val row = wire.decodeFromString<ThreadInfo>(
            """{"id":"t","title":"Demo","project":"Test","write_scope":true}"""
        )
        val summary = ThreadInfo("t", "Demo", "Test")
        assertFalse(summary.writeScope)
        val snap = Frame("thread.snapshot", summary, "completed", 0, "1", emptyList())
        val delta = snap.copy(type = "thread.updated", revision = "2", base = "1")
        assertTrue(Window(row).apply(snap).apply(delta).thread.writeScope)
        assertFalse(Window(summary).apply(snap.copy(thread = row)).thread.writeScope)
    }

    @Test fun validateUnicodeAndPreserveOriginalText() {
        val text = "🚀".repeat(8192)
        assertTrue(Draft(text).valid)
        for (bad in listOf("", " \n", "x\u0000", text + "a")) {
            assertNull(Draft(bad).start(true, true))
        }
        val original = "  hello\n世界 "
        val json = wire.parseToJsonElement(wire.encodeToString(Submission(id, original))).jsonObject
        assertEquals(setOf("client_id", "text"), json.keys)
        assertEquals(id, json.getValue("client_id").jsonPrimitive.content)
        assertEquals(original, json.getValue("text").jsonPrimitive.content)
    }

    @Test fun guardReadOnlyOfflineAndDoubleTap() {
        val draft = Draft("test")
        assertNull(draft.start(false, true))
        assertNull(draft.start(true, false))
        assertNull(sending.start(true, true))
        assertNull(sending.check())
        assertNull(Draft("test", Phase.STORAGE).start(true, true))
    }

    @Test fun ambiguousResponsesKeepOriginalIdLocked() {
        for (receipt in listOf(null, Receipt(id, "unknown", null), Receipt("other", "queued", queue),
            Receipt(id, "queued", null), Receipt(id, "queued", "bad"), Receipt(id, "unexpected", queue))) {
            val unknown = sending.result(receipt)
            assertEquals(Phase.UNKNOWN, unknown.phase)
            assertEquals(id, unknown.clientId)
            assertEquals(sending.text, unknown.text)
            assertNull(unknown.start(true, true))
        }
    }

    @Test fun onlyDefinitePostRejectionsUnlock() {
        assertEquals(Draft(sending.text, Phase.BLOCKED), sending.result(null, 403))
        assertEquals(Draft(sending.text, Phase.INVALID), sending.result(null, 422))
        for (code in listOf(404, 409, 503)) assertFalse(sending.result(null, code).editable)
        val pending = sending.result(null)
        val query = pending.check()!!
        assertNull(query.check())
        for (code in listOf(403, 404, 422, 503)) assertEquals(pending, query.result(null, code))
    }

    @Test fun restartAndQueryConfirmQueueNotExecution() {
        val restored = Draft(phase = Phase.UNKNOWN, clientId = id)
        val receipt = wire.decodeFromString<Receipt>(
            """{"client_id":"$id","state":"queued","queue_id":"$queue"}"""
        )
        assertNull(restored.start(true, true))
        assertEquals(Draft(phase = Phase.QUEUED), restored.check()!!.result(receipt))
        assertEquals(Draft(phase = Phase.QUEUED), sending.result(receipt))
    }
}
