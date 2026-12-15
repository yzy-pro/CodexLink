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

    @Test fun delayedHistoryDoesNotRewindLiveState() {
        val initial = Window(thread).apply(first.copy(before = 1)).copy(paging = true)
        val live = initial.apply(update.copy(before = 2))
        val page = HistoryPage(thread, listOf(old.copy(id = "start", ordinal = 0)))
        val full = live.prepend(1, page)
        assertEquals(listOf("start", "a", "b"), full.messages.map { it.id })
        assertEquals("Complete", full.messages.last().text)
        assertEquals("已完成 · 排队 1", full.thread.statusText())
        assertEquals("s2", full.revision)
        assertEquals(null, full.before)
        assertEquals(listOf(old, reply), full.apply(first).messages)
    }

    @Test fun rejectStalePageAndWrongThread() {
        val initial = Window(thread).apply(first.copy(before = 1))
        val page = HistoryPage(thread, emptyList())
        assertThrows(IllegalArgumentException::class.java) { initial.prepend(2, page) }
        assertThrows(IllegalArgumentException::class.java) {
            initial.prepend(1, page.copy(thread = thread.copy(id = "different")))
        }
        assertThrows(IllegalArgumentException::class.java) {
            initial.prepend(1, page.copy(messages = listOf(old)))
        }
        assertThrows(IllegalArgumentException::class.java) {
            initial.prepend(1, page.copy(before = 1))
        }
    }
}
