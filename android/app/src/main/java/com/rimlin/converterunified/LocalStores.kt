package com.rimlin.converterunified

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest
import java.util.Locale

class ConversionCache(context: Context) : SQLiteOpenHelper(context, "converter_cache_android.db", null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE cache (cache_key TEXT PRIMARY KEY NOT NULL, markdown TEXT NOT NULL, updated_at INTEGER NOT NULL)"
        )
        db.execSQL("CREATE INDEX cache_updated ON cache(updated_at)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    fun get(key: String): String? = readableDatabase.query(
        "cache", arrayOf("markdown"), "cache_key=?", arrayOf(key), null, null, null
    ).use { cursor -> if (cursor.moveToFirst()) cursor.getString(0) else null }

    fun put(key: String, markdown: String) {
        if (markdown.length > MAX_CACHED_TEXT_CHARS) return
        val values = ContentValues().apply {
            put("cache_key", key)
            put("markdown", markdown)
            put("updated_at", System.currentTimeMillis())
        }
        writableDatabase.insertWithOnConflict("cache", null, values, SQLiteDatabase.CONFLICT_REPLACE)
        writableDatabase.execSQL(
            "DELETE FROM cache WHERE cache_key IN (SELECT cache_key FROM cache ORDER BY updated_at DESC LIMIT -1 OFFSET ?)",
            arrayOf(MAX_CACHE_ENTRIES)
        )
    }

    fun clear() = writableDatabase.delete("cache", null, null).let { Unit }

    companion object {
        private const val MAX_CACHE_ENTRIES = 60
        private const val MAX_CACHED_TEXT_CHARS = 2_000_000
    }
}

data class OcrCorrection(
    val id: Long,
    val wrongText: String,
    val correctText: String,
    val engine: String,
    val frequency: Int
)

class CorrectionStore(context: Context) : SQLiteOpenHelper(context, "converter_corrections_android.db", null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE corrections (id INTEGER PRIMARY KEY AUTOINCREMENT, wrong TEXT NOT NULL, correct TEXT NOT NULL, engine TEXT NOT NULL, frequency INTEGER NOT NULL DEFAULT 1, UNIQUE(wrong, correct, engine))"
        )
        db.execSQL("CREATE INDEX corrections_frequency ON corrections(frequency DESC)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    @Synchronized
    fun add(wrongText: String, correctText: String, engine: String = "tesseract") {
        val wrong = wrongText.trim().take(MAX_TOKEN_LENGTH)
        val correct = correctText.trim().take(MAX_TOKEN_LENGTH)
        if (wrong.isEmpty() || correct.isEmpty() || wrong == correct || wrong.length < 2) return
        val db = writableDatabase
        val existingId = db.query(
            "corrections", arrayOf("id", "frequency"),
            "wrong=? AND correct=? AND engine=?", arrayOf(wrong, correct, engine), null, null, null
        ).use { cursor -> if (cursor.moveToFirst()) cursor.getLong(0) else null }
        if (existingId != null) {
            db.execSQL("UPDATE corrections SET frequency=frequency+1 WHERE id=?", arrayOf(existingId))
        } else {
            val values = ContentValues().apply {
                put("wrong", wrong)
                put("correct", correct)
                put("engine", engine)
                put("frequency", 1)
            }
            db.insert("corrections", null, values)
        }
    }

    @Synchronized
    fun list(limit: Int = 250): List<OcrCorrection> = readableDatabase.query(
        "corrections", arrayOf("id", "wrong", "correct", "engine", "frequency"),
        null, null, null, null, "frequency DESC, wrong COLLATE NOCASE ASC", limit.coerceIn(1, 1000).toString()
    ).use { cursor ->
        buildList {
            while (cursor.moveToNext()) add(
                OcrCorrection(
                    id = cursor.getLong(0),
                    wrongText = cursor.getString(1),
                    correctText = cursor.getString(2),
                    engine = cursor.getString(3),
                    frequency = cursor.getInt(4)
                )
            )
        }
    }

    @Synchronized
    fun apply(text: String): String {
        var result = text
        for (correction in list(500).sortedByDescending { it.wrongText.length }) {
            val pattern = Regex(
                "(?<![\\p{L}\\p{N}_])${Regex.escape(correction.wrongText)}(?![\\p{L}\\p{N}_])",
                RegexOption.IGNORE_CASE
            )
            result = pattern.replace(result) { match -> preserveInitialCase(match.value, correction.correctText) }
        }
        return result
    }

    @Synchronized
    fun clear() = writableDatabase.delete("corrections", null, null).let { Unit }

    fun exportJson(file: File) {
        val root = JSONArray()
        list(1000).forEach { correction ->
            root.put(JSONObject().apply {
                put("wrong", correction.wrongText)
                put("correct", correction.correctText)
                put("engine", correction.engine)
                put("frequency", correction.frequency)
            })
        }
        file.writeText(root.toString(2), Charsets.UTF_8)
    }

    /** Learns only short, unambiguous word substitutions from a paired OCR/source text. */
    fun learnFromPair(ocrText: String, sourceText: String, engine: String = "tesseract"): Int {
        val pattern = Regex("[\\p{L}\\p{N}]+(?:['’.-][\\p{L}\\p{N}]+)*")
        val left = pattern.findAll(ocrText).map { it.value }.take(MAX_ALIGNMENT_WORDS + 1).toList()
        val right = pattern.findAll(sourceText).map { it.value }.take(MAX_ALIGNMENT_WORDS + 1).toList()
        if (left.isEmpty() || right.isEmpty() || left.size > MAX_ALIGNMENT_WORDS || right.size > MAX_ALIGNMENT_WORDS) return 0
        val matrix = Array(left.size + 1) { IntArray(right.size + 1) }
        for (i in left.indices.reversed()) for (j in right.indices.reversed()) {
            matrix[i][j] = if (left[i].equals(right[j], ignoreCase = true)) {
                matrix[i + 1][j + 1] + 1
            } else maxOf(matrix[i + 1][j], matrix[i][j + 1])
        }
        val anchors = mutableListOf<Pair<Int, Int>>()
        var i = 0
        var j = 0
        while (i < left.size && j < right.size) {
            if (left[i].equals(right[j], ignoreCase = true)) {
                anchors += i to j
                i++
                j++
            } else if (matrix[i + 1][j] >= matrix[i][j + 1]) i++ else j++
        }
        val matchedWords = anchors.size
        if (matchedWords < maxOf(1, minOf(left.size, right.size) / 3)) return 0
        anchors.add(left.size to right.size)

        var previousLeft = -1
        var previousRight = -1
        var learned = 0
        for ((anchorLeft, anchorRight) in anchors) {
            val oldSegment = left.subList(previousLeft + 1, anchorLeft)
            val newSegment = right.subList(previousRight + 1, anchorRight)
            if (oldSegment.size == newSegment.size && oldSegment.size in 1..3) {
                oldSegment.indices.forEach { index ->
                    val wrong = oldSegment[index]
                    val correct = newSegment[index]
                    if (!wrong.equals(correct, ignoreCase = true) && wrong.length >= 3 && correct.length >= 3) {
                        add(wrong, correct, engine)
                        learned++
                    }
                }
            }
            previousLeft = anchorLeft
            previousRight = anchorRight
        }
        return learned
    }

    private fun preserveInitialCase(actual: String, replacement: String): String = when {
        actual.isEmpty() || replacement.isEmpty() -> replacement
        actual.first().isUpperCase() -> replacement.replaceFirstChar { it.uppercaseChar() }
        else -> replacement
    }

    companion object {
        private const val MAX_TOKEN_LENGTH = 160
        private const val MAX_ALIGNMENT_WORDS = 1000
    }
}

object FileDigest {
    fun sha256(file: File, isCancelled: () -> Boolean = { false }): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().buffered().use { input ->
            val buffer = ByteArray(128 * 1024)
            while (true) {
                if (isCancelled()) throw InterruptedException("Обработка отменена")
                val count = input.read(buffer)
                if (count < 0) break
                digest.update(buffer, 0, count)
            }
        }
        return digest.digest().joinToString("") { byte -> "%02x".format(Locale.ROOT, byte.toInt() and 0xff) }
    }
}
