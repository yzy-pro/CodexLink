package dev.codexlink.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class ProtocolTest {
    private val thread = ThreadInfo("session", "Demo", "Sandbox")
    private val old = Message("a", 1, "user", "Hello", "turn")
    private val reply = Message("b", 2, "assistant", "Part", "turn")
    private val first = Frame("thread.snapshot", thread, "inProgress", 0, "s1", listOf(old, reply))
    private val update = Frame("thread.updated", thread, "completed", 1, "s2",
        listOf(reply.copy(text = "Complete")), "s1", listOf("a"))

    @Test fun updatesReplaceAndRemove() {
        val window = Window(thread).apply(first).apply(update)
        assertEquals(listOf("Complete"), window.messages.map { it.text })
        assertEquals("s2", window.revision)
        assertEquals("已完成 · 排队 1", window.thread.statusText())
    }

    @Test fun reconnectRebuildsWindow() {
        val window = Window(thread).apply(first).apply(update)
        assertEquals(listOf(old, reply), window.apply(first.copy(messages = listOf(reply, old))).messages)
    }

    @Test fun rejectCrossThreadFrame() {
        assertThrows(IllegalArgumentException::class.java) {
            Window(thread).apply(first.copy(thread = thread.copy(id = "elsewhere")))
        }
    }

    @Test fun requireSnapshotAndMatchingBase() {
        assertThrows(IllegalArgumentException::class.java) { Window(thread).apply(update) }
        assertThrows(IllegalArgumentException::class.java) {
            Window(thread).apply(first).apply(update.copy(base = "wrong"))
        }
    }

    @Test fun parseBridgeShape() {
        val event = wire.decodeFromString<Frame>("""{
          "thread":{"id":"session","project":"Sandbox","title":"Demo","provider_match":true},
          "status":"completed","pending":0,"turn_id":"t","before":null,
          "messages":[{"ordinal":9,"id":"i","role":"user","text":"你好","turn_id":"t"}],
          "type":"thread.snapshot","revision":"abc"
        }""")
        assertEquals("你好", Window(thread).apply(event).messages.single().text)
    }
}
