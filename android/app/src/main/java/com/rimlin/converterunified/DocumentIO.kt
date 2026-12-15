package com.rimlin.converterunified

import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.DocumentsContract
import android.provider.MediaStore
import android.provider.OpenableColumns
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.util.Locale

object DocumentIO {
    fun displayName(context: Context, uri: Uri): String {
        context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor ->
            if (cursor.moveToFirst()) {
                val index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                if (index >= 0) cursor.getString(index)?.takeIf { it.isNotBlank() }?.let { return it }
            }
        }
        return uri.lastPathSegment?.substringAfterLast('/')?.takeIf { it.isNotBlank() } ?: "document"
    }

    fun sizeBytes(context: Context, uri: Uri): Long {
        context.contentResolver.query(uri, arrayOf(OpenableColumns.SIZE), null, null, null)?.use { cursor ->
            if (cursor.moveToFirst()) {
                val index = cursor.getColumnIndex(OpenableColumns.SIZE)
                if (index >= 0 && !cursor.isNull(index)) return cursor.getLong(index).coerceAtLeast(0L)
            }
        }
        return 0L
    }

    fun takePersistablePermission(context: Context, uri: Uri, flags: Int) {
        val persistable = flags and (android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION or
            android.content.Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        if (persistable == 0) return
        try {
            context.contentResolver.takePersistableUriPermission(uri, persistable)
        } catch (_: SecurityException) {
            // Some cloud providers grant only transient access; the app will still process this session.
        } catch (_: IllegalArgumentException) {
            // A few providers return non-persistable URIs despite the flag.
        }
    }

    fun copyToCache(
        context: Context,
        uri: Uri,
        name: String,
        workDirectory: File? = null,
        isCancelled: () -> Boolean = { false }
    ): File {
        val directory = (workDirectory ?: File(context.cacheDir, "converter-input")).apply { mkdirs() }
        val safeName = FileSupport.safeStem(name)
        val extension = name.substringAfterLast('.', "").lowercase(Locale.ROOT).take(12)
            .replace(Regex("[^a-z0-9]"), "")
        val tempPrefix = "${safeName.take(28)}_".padEnd(3, '_')
        val destination = File.createTempFile(tempPrefix, if (extension.isBlank()) ".bin" else ".$extension", directory)
        val temp = File(directory, ".${destination.name}.part")
        try {
            val input = context.contentResolver.openInputStream(uri)
                ?: throw IOException("Не удалось открыть выбранный файл")
            input.buffered().use { source ->
                FileOutputStream(temp).use { output ->
                    val buffer = ByteArray(128 * 1024)
                    var total = 0L
                    while (true) {
                        if (isCancelled()) throw InterruptedException("Обработка отменена")
                        val count = source.read(buffer)
                        if (count < 0) break
                        total += count
                        if (total > MAX_INPUT_BYTES) throw IOException("Файл превышает лимит 1 ГБ")
                        output.write(buffer, 0, count)
                    }
                    output.fd.sync()
                }
            }
            if (!temp.renameTo(destination)) throw IOException("Не удалось сохранить временную копию")
            return destination
        } catch (error: Throwable) {
            temp.delete()
            destination.delete()
            throw error
        }
    }

    /** Recursively enumerates a user-granted tree without broad storage permissions. */
    fun collectSupportedFiles(
        context: Context,
        treeUri: Uri,
        onProgress: (String) -> Unit = {},
        isCancelled: () -> Boolean = { false }
    ): List<SelectedFile> {
        val resolver = context.contentResolver
        val rootId = DocumentsContract.getTreeDocumentId(treeUri)
        val result = mutableListOf<SelectedFile>()
        val visited = mutableSetOf<String>()
        var visitedCount = 0

        fun walk(parentId: String, depth: Int) {
            if (depth > MAX_TREE_DEPTH) return
            if (isCancelled()) throw InterruptedException("Обход папки отменён")
            if (!visited.add(parentId)) return
            val childrenUri = DocumentsContract.buildChildDocumentsUriUsingTree(treeUri, parentId)
            val projection = arrayOf(
                DocumentsContract.Document.COLUMN_DOCUMENT_ID,
                DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                DocumentsContract.Document.COLUMN_MIME_TYPE,
                DocumentsContract.Document.COLUMN_SIZE
            )
            resolver.query(childrenUri, projection, null, null, null)?.use { cursor ->
                val idIndex = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_DOCUMENT_ID)
                val nameIndex = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_DISPLAY_NAME)
                val typeIndex = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_MIME_TYPE)
                val sizeIndex = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_SIZE)
                while (cursor.moveToNext()) {
                    if (isCancelled()) throw InterruptedException("Обход папки отменён")
                    visitedCount++
                    if (visitedCount > MAX_TREE_ENTRIES) throw IOException("В папке слишком много элементов (лимит $MAX_TREE_ENTRIES)")
                    if (idIndex < 0 || nameIndex < 0 || typeIndex < 0) continue
                    val documentId = cursor.getString(idIndex) ?: continue
                    val name = cursor.getString(nameIndex)?.trim().orEmpty()
                    val mimeType = cursor.getString(typeIndex).orEmpty()
                    if (name.isBlank() || name.startsWith("~$") || name.startsWith('.')) continue
                    if (mimeType == DocumentsContract.Document.MIME_TYPE_DIR) {
                        walk(documentId, depth + 1)
                        continue
                    }
                    if (!isSupportedAnywhere(name)) continue
                    if (isGeneratedOutput(name)) continue
                    val uri = DocumentsContract.buildDocumentUriUsingTree(treeUri, documentId)
                    val size = if (sizeIndex >= 0 && !cursor.isNull(sizeIndex)) cursor.getLong(sizeIndex).coerceAtLeast(0L) else 0L
                    result += SelectedFile(uri, name, size, treeUri.toString())
                }
            }
            if (visitedCount > 0 && visitedCount % 500 == 0) onProgress("Просмотрено файлов и папок: $visitedCount")
        }

        walk(rootId, 0)
        return result.distinctBy { it.id }.sortedWith(compareBy(String.CASE_INSENSITIVE_ORDER) { it.name })
    }

    private fun isSupportedAnywhere(name: String): Boolean = ConversionMode.entries.any { mode ->
        FileSupport.supports(name.substringAfterLast('.', ""), mode)
    }

    private fun isGeneratedOutput(name: String): Boolean =
        name.matches(Regex("(?i).*_скан_\\d+KB(?:_\\d+)?\\.pdf")) ||
            name.substringBeforeLast('.', "").lowercase(Locale.ROOT).endsWith("_сжатый") ||
            name.matches(Regex("(?i).+_(сжатый|jpg|png)(?:_\\d+)?\\.(jpg|jpeg|png)"))

    private const val MAX_INPUT_BYTES = 1024L * 1024L * 1024L
    private const val MAX_TREE_DEPTH = 16
    private const val MAX_TREE_ENTRIES = 10_000
}

class OutputRepository(private val context: Context) {
    fun save(tempFile: File, proposedName: String, mimeType: String, outputTree: Uri?): Pair<Uri, String> {
        return if (outputTree != null) saveToTree(tempFile, proposedName, mimeType, outputTree)
        else if (Build.VERSION.SDK_INT >= 29) saveToDownloads(tempFile, proposedName, mimeType)
        else throw IOException("Выберите папку результата")
    }

    /** Creates only its own unique probe; cleanup failure blocks preflight explicitly. */
    fun probeDestination(outputTree: Uri?, isCancelled: () -> Boolean) {
        if (isCancelled()) throw InterruptedException("Проверка отменена")
        val resolver = context.contentResolver
        val name = ".cu_probe_${java.util.UUID.randomUUID()}.tmp"
        val uri = if (outputTree != null) {
            val parent = DocumentsContract.buildDocumentUriUsingTree(outputTree, DocumentsContract.getTreeDocumentId(outputTree))
            DocumentsContract.createDocument(resolver, parent, "application/octet-stream", name)
                ?: throw IOException("Провайдер не создал пробный документ")
        } else {
            if (Build.VERSION.SDK_INT < 29) throw IOException("Выберите папку результата")
            val values = ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, name)
                put(MediaStore.MediaColumns.MIME_TYPE, "application/octet-stream")
                put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/Converter Unified/")
                put(MediaStore.MediaColumns.IS_PENDING, 1)
            }
            resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IOException("Не удалось создать пробу Downloads")
        }
        var failure: Throwable? = null
        try {
            if (isCancelled()) throw InterruptedException("Проверка отменена")
            val output = resolver.openOutputStream(uri, "w") ?: throw IOException("Проба не открыта для записи")
            output.use { it.write(1); it.flush() }
        } catch (error: Throwable) {
            failure = error
            throw error
        } finally {
            val deleted = try {
                if (outputTree != null) DocumentsContract.deleteDocument(resolver, uri)
                else resolver.delete(uri, null, null) > 0
            } catch (_: Exception) { false }
            if (!deleted) throw IOException("Провайдер не удалил пробу $name. Удалите её в выбранной папке; запуск остановлен.", failure)
        }
    }

    private fun saveToTree(tempFile: File, proposedName: String, mimeType: String, treeUri: Uri): Pair<Uri, String> {
        val resolver = context.contentResolver
        val parentId = DocumentsContract.getTreeDocumentId(treeUri)
        val parent = DocumentsContract.buildDocumentUriUsingTree(treeUri, parentId)
        val children = DocumentsContract.buildChildDocumentsUriUsingTree(treeUri, parentId)
        val existing = mutableSetOf<String>()
        resolver.query(children, arrayOf(DocumentsContract.Document.COLUMN_DISPLAY_NAME), null, null, null)?.use { cursor ->
            val index = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_DISPLAY_NAME)
            if (index >= 0) while (cursor.moveToNext()) cursor.getString(index)?.let { existing += it }
        }
        val outputName = uniqueCaseInsensitive(proposedName, existing)
        val uri = DocumentsContract.createDocument(resolver, parent, mimeType, outputName)
            ?: throw IOException("Не удалось создать файл в выбранной папке")
        try {
            copyIntoUri(tempFile, uri)
            return uri to outputName
        } catch (error: Throwable) {
            try { DocumentsContract.deleteDocument(resolver, uri) } catch (_: Exception) { }
            throw error
        }
    }

    private fun saveToDownloads(tempFile: File, proposedName: String, mimeType: String): Pair<Uri, String> {
        val resolver = context.contentResolver
        val relativePath = Environment.DIRECTORY_DOWNLOADS + "/Converter Unified/"
        val existing = queryDownloadNames(relativePath)
        val outputName = uniqueCaseInsensitive(proposedName, existing)
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, outputName)
            put(MediaStore.MediaColumns.MIME_TYPE, mimeType)
            put(MediaStore.MediaColumns.RELATIVE_PATH, relativePath)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
            ?: throw IOException("Не удалось создать файл в Загрузках")
        try {
            copyIntoUri(tempFile, uri)
            val publish = ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }
            resolver.update(uri, publish, null, null)
            return uri to outputName
        } catch (error: Throwable) {
            resolver.delete(uri, null, null)
            throw error
        }
    }

    private fun queryDownloadNames(relativePath: String): Set<String> {
        if (Build.VERSION.SDK_INT < 29) return emptySet()
        val result = mutableSetOf<String>()
        val projection = arrayOf(MediaStore.MediaColumns.DISPLAY_NAME)
        val selection = "${MediaStore.MediaColumns.RELATIVE_PATH}=?"
        context.contentResolver.query(
            MediaStore.Downloads.EXTERNAL_CONTENT_URI,
            projection,
            selection,
            arrayOf(relativePath),
            null
        )?.use { cursor ->
            val index = cursor.getColumnIndex(MediaStore.MediaColumns.DISPLAY_NAME)
            if (index >= 0) while (cursor.moveToNext()) cursor.getString(index)?.let { result += it }
        }
        return result
    }

    private fun copyIntoUri(file: File, uri: Uri) {
        val resolver = context.contentResolver
        val output = resolver.openOutputStream(uri, "w") ?: throw IOException("Не удалось открыть выходной файл")
        output.buffered().use { destination ->
            file.inputStream().buffered().use { source -> source.copyTo(destination, 128 * 1024) }
            destination.flush()
        }
    }

    private fun uniqueCaseInsensitive(name: String, existing: Set<String>): String {
        val folded = existing.map { it.lowercase(Locale.ROOT) }.toHashSet()
        if (name.lowercase(Locale.ROOT) !in folded) return name
        val dot = name.lastIndexOf('.')
        val stem = if (dot > 0) name.substring(0, dot) else name
        val extension = if (dot > 0) name.substring(dot) else ""
        var index = 1
        while ("${stem}_$index$extension".lowercase(Locale.ROOT) in folded) index++
        return "${stem}_$index$extension"
    }
}
