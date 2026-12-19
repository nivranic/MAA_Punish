package com.aliothmoon.maafw.device

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** 引用计数与「每个进程只推一次档位」都不依赖 Android API，直接用 fake 跑 */
class DebugKeepAwakeControllerTest {

    private class FakeLock : DebugKeepAwakeLock {
        override var isHeld: Boolean = false
            private set
        var acquireCount = 0
            private set
        var releaseCount = 0
            private set

        override fun acquire() {
            acquireCount++
            isHeld = true
        }

        override fun release() {
            releaseCount++
            isHeld = false
        }
    }

    private class FakeWakeLocks {
        val created = mutableListOf<FakeLock>()
        val latest: FakeLock get() = created.last()

        fun create(): FakeLock = FakeLock().also(created::add)
    }

    private fun controller(
        wakeLocks: FakeWakeLocks,
        applied: MutableList<Int> = mutableListOf(),
    ): DebugKeepAwakeController = DebugKeepAwakeController(
        newWakeLock = { wakeLocks.create() },
        profileApplier = { flags ->
            applied += flags
            flags
        },
        scope = CoroutineScope(Dispatchers.Unconfined),
    )

    @Test
    fun `first source acquires and the last release frees the wake lock`() {
        val wakeLocks = FakeWakeLocks()
        val controller = controller(wakeLocks)

        controller.arm(DebugKeepAwakeController.SOURCE_SCREEN_SAVER)
        assertTrue(controller.isHeld.value)
        assertEquals(1, wakeLocks.latest.acquireCount)

        controller.arm(DebugKeepAwakeController.SOURCE_USB_DEBUG)
        assertEquals(1, wakeLocks.created.size)

        controller.disarm(DebugKeepAwakeController.SOURCE_SCREEN_SAVER)
        assertTrue(controller.isHeld.value)
        assertEquals(0, wakeLocks.latest.releaseCount)

        controller.disarm(DebugKeepAwakeController.SOURCE_USB_DEBUG)
        assertFalse(controller.isHeld.value)
        assertFalse(wakeLocks.latest.isHeld)
        assertEquals(1, wakeLocks.latest.releaseCount)
    }

    @Test
    fun `repeated arm and disarm of the same source are idempotent`() {
        val wakeLocks = FakeWakeLocks()
        val controller = controller(wakeLocks)

        controller.arm(DebugKeepAwakeController.SOURCE_USB_DEBUG)
        controller.arm(DebugKeepAwakeController.SOURCE_USB_DEBUG)
        assertEquals(1, wakeLocks.created.size)
        assertEquals(1, wakeLocks.latest.acquireCount)

        controller.disarm(DebugKeepAwakeController.SOURCE_USB_DEBUG)
        controller.disarm(DebugKeepAwakeController.SOURCE_USB_DEBUG)
        assertEquals(1, wakeLocks.latest.releaseCount)
        assertFalse(wakeLocks.latest.isHeld)
    }

    @Test
    fun `rearming after release creates and acquires a fresh wake lock`() {
        val wakeLocks = FakeWakeLocks()
        val controller = controller(wakeLocks)

        controller.arm(DebugKeepAwakeController.SOURCE_SCREEN_SAVER)
        controller.disarm(DebugKeepAwakeController.SOURCE_SCREEN_SAVER)
        controller.arm(DebugKeepAwakeController.SOURCE_SCREEN_SAVER)

        assertEquals(2, wakeLocks.created.size)
        assertEquals(1, wakeLocks.latest.acquireCount)
        assertTrue(wakeLocks.latest.isHeld)
        assertTrue(controller.isHeld.value)
    }

    @Test
    fun `device profile is applied once per process`() {
        val wakeLocks = FakeWakeLocks()
        val applied = mutableListOf<Int>()
        val controller = controller(wakeLocks, applied)

        controller.arm(DebugKeepAwakeController.SOURCE_SCREEN_SAVER)
        controller.disarm(DebugKeepAwakeController.SOURCE_SCREEN_SAVER)
        controller.arm(DebugKeepAwakeController.SOURCE_USB_DEBUG)

        assertEquals(listOf(DebugDeviceProfile.ALL), applied)
    }
}
