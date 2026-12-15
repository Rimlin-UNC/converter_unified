package com.rimlin.converterunified

import java.io.IOException

/** Transaction after creation: delete only the caller's newly created probe, on every exit. */
internal object DestinationProbe {
    fun verify(name: String, isCancelled: () -> Boolean, write: () -> Unit, delete: () -> Boolean) {
        var failure: Throwable? = null
        try {
            if (isCancelled()) throw InterruptedException("Проверка отменена")
            write()
            if (isCancelled()) throw InterruptedException("Проверка отменена")
        } catch (error: Throwable) {
            failure = error
            throw error
        } finally {
            var cleanupError: Exception? = null
            val deleted = try { delete() } catch (error: Exception) { cleanupError = error; false }
            if (!deleted) {
                val error = IOException("Провайдер не удалил пробу $name. Удалите её в выбранной папке; запуск остановлен.", failure ?: cleanupError)
                if (failure != null && cleanupError != null) error.addSuppressed(cleanupError)
                throw error
            }
        }
    }
}
