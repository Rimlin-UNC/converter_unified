package com.rimlin.converterunified

import java.io.IOException
import org.junit.Assert.*
import org.junit.Test

class DestinationProbeTest {
    private fun failure(block: () -> Unit): Throwable {
        try { block() } catch (error: Throwable) { return error }
        throw AssertionError("Expected failure")
    }

    @Test fun successWritesBeforeDeletingExactlyOnce() {
        val calls = mutableListOf<String>()
        DestinationProbe.verify("probe", { false }, { calls += "write" }, { calls += "delete"; true })
        assertEquals(listOf("write", "delete"), calls)
    }

    @Test fun writeFailureIsPreservedAndStillDeletes() {
        val original = IOException("disk full")
        var deletes = 0
        val error = failure { DestinationProbe.verify("probe", { false }, { throw original }, { deletes++; true }) }
        assertSame(original, error)
        assertEquals(1, deletes)
    }

    @Test fun cancellationAfterCreationSkipsWriteButDeletes() {
        var writes = 0
        var deletes = 0
        val error = failure { DestinationProbe.verify("probe", { true }, { writes++ }, { deletes++; true }) }
        assertTrue(error is InterruptedException)
        assertEquals(0, writes)
        assertEquals(1, deletes)
    }

    @Test fun cancellationDuringWriteDeletesAndStops() {
        var cancelled = false
        var deletes = 0
        val error = failure { DestinationProbe.verify("probe", { cancelled }, { cancelled = true }, { deletes++; true }) }
        assertTrue(error is InterruptedException)
        assertEquals(1, deletes)
    }

    @Test fun cleanupFailureCannotBeHiddenByCancellation() {
        val error = failure { DestinationProbe.verify("unique-probe", { true }, {}, { false }) }
        assertTrue(error is IOException)
        assertTrue(error.message!!.contains("unique-probe"))
        assertTrue(error.cause is InterruptedException)
    }

    @Test fun deleteExceptionAndWriteFailureAreBothRetained() {
        val original = IOException("write denied")
        val cleanup = SecurityException("delete denied")
        val error = failure { DestinationProbe.verify("probe", { false }, { throw original }, { throw cleanup }) }
        assertSame(original, error.cause)
        assertArrayEquals(arrayOf<Throwable>(cleanup), error.suppressed)
    }

    @Test fun deleteFailureAfterSuccessfulWriteStillBlocks() {
        val cleanup = SecurityException("delete denied")
        val error = failure { DestinationProbe.verify("probe", { false }, {}, { throw cleanup }) }
        assertTrue(error is IOException)
        assertSame(cleanup, error.cause)
    }
}
