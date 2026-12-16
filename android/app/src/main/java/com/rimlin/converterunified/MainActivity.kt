package com.rimlin.converterunified

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.Editable
import android.text.InputType
import android.text.TextWatcher
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.Spinner
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.util.Locale
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.roundToInt

class MainActivity : Activity() {
    private val mainHandler = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private val inspector = Executors.newSingleThreadExecutor()
    private val cancelled = AtomicBoolean(false)
    private val preferences by lazy { getSharedPreferences("converter_unified_android", MODE_PRIVATE) }
    private val corrections by lazy { CorrectionStore(applicationContext) }
    private val ocr by lazy { OcrEngine(applicationContext) }
    private val outputRepository by lazy { OutputRepository(applicationContext) }

    private val selectedFiles = mutableListOf<SelectedFile>()
    private var selectedMode = ConversionMode.WORD
    private var outputTreeUri: Uri? = null
    private var lastOutputUri: Uri? = null
    private var lastOutputMime: String? = null
    private var busy = false

    private lateinit var pageRoot: LinearLayout
    private lateinit var fileAdapter: FileListAdapter
    private lateinit var filesRecycler: RecyclerView
    private lateinit var filesSummary: TextView
    private lateinit var emptyFiles: TextView
    private lateinit var searchInput: EditText
    private lateinit var compatibleOnly: Switch
    private lateinit var outputFolderLabel: TextView
    private lateinit var optionsCard: LinearLayout
    private lateinit var modelStatus: TextView
    private lateinit var downloadModelsButton: Button
    private lateinit var runButton: Button
    private lateinit var cancelButton: Button
    private lateinit var progressBar: ProgressBar
    private lateinit var progressLabel: TextView
    private lateinit var logText: TextView
    private lateinit var logScroll: ScrollView

    private val modeCards = mutableMapOf<ConversionMode, LinearLayout>()

    private var wordMode = WordMode.SCAN
    private var dpi = 200
    private var jpegQuality = 75
    private var grayscale = false
    private var rotation = 0f
    private var artifacts = 0.15f
    private var forceOcr = false
    private var smartOcr = true
    private var preprocessOcr = false
    private var cleanMarkdown = true
    private var useCache = true
    private var ocrLanguage = "rus+eng"
    private var splitEvery = 1
    private var pageRange = ""
    private var mergeName = "PDF_объединённый"
    private var scanRules = ""
    private var stampText = ""
    private var imageFormat = "jpeg"
    private var imageQuality = 85
    private var imageResizeMode = "none"
    private var imageResizeValue = 0
    private var imageNameTemplate = ""
    private var imageStartNumber = 1
    private var imageWatermarkText = ""
    private var imageWatermarkPosition = "br"
    private var imageWatermarkOpacity = 60
    private var filterCompatible = true

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = Color.parseColor("#F6F2EC")
        window.navigationBarColor = Color.parseColor("#F6F2EC")
        if (Build.VERSION.SDK_INT >= 26) {
            window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
        } else if (Build.VERSION.SDK_INT >= 23) {
            window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
        }
        buildUi()
        restoreState()
        updateModeCards()
        renderFiles()
        renderModeOptions()
        updateModelStatus()
        applyResponsiveLayout(resources.configuration)
        applyWindowInsets()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        applyResponsiveLayout(newConfig)
    }

    override fun onDestroy() {
        cancelled.set(true)
        worker.shutdownNow()
        inspector.shutdownNow()
        super.onDestroy()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        persistState()
        super.onSaveInstanceState(outState)
    }

    @Suppress("DEPRECATION")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (resultCode != RESULT_OK || data == null) return
        when (requestCode) {
            REQUEST_FILES -> {
                val uris = linkedSetOf<Uri>()
                data.clipData?.let { clip -> for (i in 0 until clip.itemCount) clip.getItemAt(i).uri?.let(uris::add) }
                data.data?.let(uris::add)
                for (uri in uris) {
                    DocumentIO.takePersistablePermission(this, uri, data.flags)
                    addFile(uri)
                }
                persistState()
                renderFiles()
                assessPdfs(selectedFiles.filter { it.uri in uris })
            }
            REQUEST_INPUT_FOLDER -> {
                val tree = data.data ?: return
                DocumentIO.takePersistablePermission(this, tree, data.flags)
                scanInputFolder(tree)
            }
            REQUEST_OUTPUT_FOLDER -> {
                val tree = data.data ?: return
                DocumentIO.takePersistablePermission(this, tree, data.flags)
                outputTreeUri = tree
                outputFolderLabel.text = "Сохранять в выбранную папку"
                persistState()
                toast("Папка результата сохранена")
            }
            REQUEST_CORRECTION_EXPORT -> {
                val uri = data.data ?: return
                exportCorrections(uri)
            }
        }
    }

    private fun buildUi() {
        val scroll = ScrollView(this).apply {
            isFillViewport = true
            clipToPadding = false
            setBackgroundColor(colorCanvas)
        }
        pageRoot = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(18), dp(18), dp(28))
        }
        scroll.addView(pageRoot, FrameLayout.LayoutParams(-1, -2))
        setContentView(scroll)

        buildHeader()
        buildModeSelector()
        buildFilesSection()
        optionsCard = createCard("Параметры", "Настройки выбранного режима").also { pageRoot.addView(it) }
        buildOutputSection()
        buildOcrSection()
        buildActionSection()
        buildLogSection()
        buildFooter()
    }

    private fun buildHeader() {
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(2), dp(2), dp(2), dp(12))
        }
        val badge = TextView(this).apply {
            text = "ДОКУМЕНТЫ · PDF · OCR"
            setTextColor(colorAccent)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 11f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            letterSpacing = 0.08f
        }
        header.addView(badge)
        val title = TextView(this).apply {
            text = "Converter Unified"
            setTextColor(colorInk)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 28f)
            typeface = Typeface.create("sans-serif", Typeface.BOLD)
            setPadding(0, dp(4), 0, dp(2))
        }
        header.addView(title)
        val subtitle = TextView(this).apply {
            text = "Конвертер документов для Android · версия $ANDROID_APP_VERSION"
            setTextColor(colorMuted)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
        }
        header.addView(subtitle)
        pageRoot.addView(header)
        val help = actionButton("Инструкция и отличия", filled = false).apply {
            setOnClickListener { showInstructions() }
        }
        header.addView(help, LinearLayout.LayoutParams(-2, dp(44)).apply { topMargin = dp(10) })
    }

    private fun buildModeSelector() {
        val card = createCard("Режим обработки", "Выберите, что нужно сделать с документами")
        ConversionMode.entries.filter { it != ConversionMode.IMAGE_COMPRESS }.chunked(2).forEach { rowModes ->
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            rowModes.forEach { mode ->
                val modeCard = modeCard(mode)
                modeCards[mode] = modeCard
                row.addView(modeCard, LinearLayout.LayoutParams(0, dp(100), 1f).apply {
                    if (row.childCount > 0) leftMargin = dp(8)
                    bottomMargin = dp(8)
                })
            }
            if (rowModes.size == 1) row.addView(View(this), LinearLayout.LayoutParams(0, dp(100), 1f))
            card.addView(row)
        }
        pageRoot.addView(card)
    }

    private fun modeCard(mode: ConversionMode): LinearLayout {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(12), dp(10), dp(12), dp(10))
            isClickable = true
            isFocusable = true
            setOnClickListener { selectMode(mode) }
        }
        val title = TextView(this).apply {
            text = mode.title
            setTextColor(colorInk)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            maxLines = 2
            ellipsize = android.text.TextUtils.TruncateAt.END
        }
        val description = TextView(this).apply {
            text = mode.description
            setTextColor(colorMuted)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 11f)
            maxLines = 2
            ellipsize = android.text.TextUtils.TruncateAt.END
            setPadding(0, dp(4), 0, 0)
        }
        card.addView(title)
        card.addView(description)
        return card
    }

    private fun buildFilesSection() {
        val card = createCard("Файлы", "Выберите документы или целую папку. Исходники не изменяются.")
        filesSummary = bodyText("Пока ничего не выбрано")
        card.addView(filesSummary)

        val controls = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        controls.addView(actionButton("Добавить файлы", filled = true).apply {
            setOnClickListener { launchFilePicker() }
        }, LinearLayout.LayoutParams(0, dp(48), 1f))
        controls.addView(actionButton("Папка", filled = false).apply {
            setOnClickListener { launchInputFolderPicker() }
        }, LinearLayout.LayoutParams(0, dp(48), 1f).apply { leftMargin = dp(8) })
        card.addView(controls, verticalGapParams(dp(10)))

        searchInput = editField("Поиск по списку")
        searchInput.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) { renderFiles() }
            override fun afterTextChanged(s: Editable?) = Unit
        })
        card.addView(searchInput, verticalGapParams(dp(8)))
        compatibleOnly = Switch(this).apply {
            text = "Только совместимые с режимом"
            textSize = 13f
            setTextColor(colorMuted)
            isChecked = filterCompatible
            setOnCheckedChangeListener { _, checked -> filterCompatible = checked; saveOptions(); renderFiles() }
        }
        card.addView(compatibleOnly)

        filesRecycler = RecyclerView(this).apply {
            layoutManager = LinearLayoutManager(this@MainActivity)
            isNestedScrollingEnabled = true
            overScrollMode = View.OVER_SCROLL_IF_CONTENT_SCROLLS
        }
        card.addView(filesRecycler, LinearLayout.LayoutParams(-1, dp(210)).apply { topMargin = dp(6) })
        emptyFiles = TextView(this).apply {
            text = "Выбранные файлы появятся здесь"
            setTextColor(colorMuted)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            gravity = Gravity.CENTER
            setPadding(dp(8), dp(12), dp(8), dp(12))
        }
        card.addView(emptyFiles, LinearLayout.LayoutParams(-1, dp(70)))

        val selectionButtons = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        selectionButtons.addView(actionButton("Выбрать видимые", false).apply {
            setOnClickListener { fileAdapter.selectVisible(true); persistState(); renderFiles() }
        }, LinearLayout.LayoutParams(0, dp(42), 1f))
        selectionButtons.addView(actionButton("Снять все", false).apply {
            setOnClickListener { selectedFiles.forEach { it.selected = false }; persistState(); renderFiles() }
        }, LinearLayout.LayoutParams(0, dp(42), 1f).apply { leftMargin = dp(8) })
        card.addView(selectionButtons, verticalGapParams(dp(8)))
        card.addView(actionButton("Очистить список", false).apply {
            setOnClickListener { selectedFiles.clear(); persistState(); renderFiles() }
        }, verticalGapParams(dp(6)))
        pageRoot.addView(card)

        fileAdapter = FileListAdapter { persistState(); updateFileSummary() }
        filesRecycler.adapter = fileAdapter
    }

    private fun buildOutputSection() {
        val card = createCard("Куда сохранять", "По умолчанию — папка «Загрузки / Converter Unified».")
        outputFolderLabel = bodyText("Используется папка Загрузки")
        card.addView(outputFolderLabel)
        card.addView(actionButton("Выбрать папку", false).apply {
            setOnClickListener { launchOutputFolderPicker() }
        }, verticalGapParams(dp(10)))
        pageRoot.addView(card)
    }

    private fun buildOcrSection() {
        val card = createCard("OCR-модели", "Русский и английский языки работают локально после загрузки моделей.")
        modelStatus = bodyText("Проверка языковых моделей…")
        card.addView(modelStatus)
        downloadModelsButton = actionButton("Загрузить модели rus + eng", false).apply {
            setOnClickListener { downloadOcrModels() }
        }
        card.addView(downloadModelsButton, verticalGapParams(dp(8)))
        val note = smallText("Загрузка выполняется только по нажатию; файлы хранятся в приватной папке приложения.")
        card.addView(note)
        pageRoot.addView(card)
    }

    private fun buildActionSection() {
        val card = createCard("Обработка", "Ошибки одного файла не останавливают пакет.")
        runButton = actionButton("Начать обработку", true).apply {
            textSize = 16f
            setOnClickListener { startProcessing() }
        }
        card.addView(runButton, LinearLayout.LayoutParams(-1, dp(54)))
        cancelButton = actionButton("Отменить", false).apply {
            isEnabled = false
            setOnClickListener { cancelled.set(true); updateProgressLabel("Отмена — завершаю текущую страницу…") }
        }
        card.addView(cancelButton, verticalGapParams(dp(8)))
        progressLabel = smallText("Ожидание")
        card.addView(progressLabel, verticalGapParams(dp(8)))
        progressBar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            progressTintList = ColorStateList.valueOf(colorAccent)
            progressBackgroundTintList = ColorStateList.valueOf(colorLine)
            progress = 0
        }
        card.addView(progressBar, LinearLayout.LayoutParams(-1, dp(8)).apply { topMargin = dp(6) })
        card.addView(actionButton("Открыть последний результат", false).apply {
            setOnClickListener { openLastResult() }
        }, verticalGapParams(dp(10)))
        pageRoot.addView(card)
    }

    private fun buildLogSection() {
        val card = createCard("Журнал", "Здесь появятся результаты и сообщения об ошибках.")
        logScroll = ScrollView(this).apply { isFillViewport = true }
        logText = TextView(this).apply {
            text = "Готово к работе."
            setTextColor(colorInk)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            typeface = Typeface.MONOSPACE
            setPadding(dp(12), dp(10), dp(12), dp(10))
            setBackground(roundRect(Color.parseColor("#F8F6F2"), dp(12), colorLine, dp(1)))
        }
        logScroll.addView(logText, FrameLayout.LayoutParams(-1, -2))
        card.addView(logScroll, LinearLayout.LayoutParams(-1, dp(150)))
        val controls = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        controls.addView(actionButton("OCR-исправления", false).apply {
            setOnClickListener { showCorrectionsDialog() }
        }, LinearLayout.LayoutParams(0, dp(44), 1f))
        controls.addView(actionButton("Очистить кэш", false).apply {
            setOnClickListener { clearCache() }
        }, LinearLayout.LayoutParams(0, dp(44), 1f).apply { leftMargin = dp(8) })
        card.addView(controls, verticalGapParams(dp(8)))
        pageRoot.addView(card)
    }

    private fun buildFooter() {
        val footer = smallText("Android-версия переносит основные режимы Converter Unified. Настольные функции Windows доступны в исходной программе.")
        footer.gravity = Gravity.CENTER
        footer.setPadding(dp(14), dp(12), dp(14), dp(10))
        pageRoot.addView(footer)
    }

    private fun renderModeOptions() {
        optionsCard.removeAllViews()
        val heading = TextView(this).apply {
            text = selectedMode.title
            setTextColor(colorInk)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 17f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
        }
        optionsCard.addView(heading)
        optionsCard.addView(smallText(selectedMode.description), verticalGapParams(dp(3)))
        when (selectedMode) {
            ConversionMode.WORD -> {
                optionsCard.addView(smallText("DOCX и RTF поддерживаются. Бинарный .doc и полный макет Microsoft Word доступны только в настольной версии."), verticalGapParams(dp(8)))
                optionsCard.addView(labelText("Вариант PDF"), verticalGapParams(dp(10)))
                optionsCard.addView(spinner(WordMode.entries.map { it.label }, WordMode.entries.indexOf(wordMode)) { index ->
                    wordMode = WordMode.entries[index]
                    saveOptions()
                    renderModeOptions()
                })
                if (wordMode == WordMode.SCAN || wordMode == WordMode.SAFE_FLATTEN) addScanOptions(optionsCard, includeRules = wordMode == WordMode.SCAN)
            }
            ConversionMode.PDF_WORD, ConversionMode.PDF_EXCEL -> {
                optionsCard.addView(bodyText("Текстовый слой читается напрямую, страницы-сканы распознаются локально. Заранее загрузите модели OCR. Excel определяет столбцы приблизительно; сложная вёрстка и изображения не сохраняются."), verticalGapParams(dp(8)))
                optionsCard.addView(labelText("Языки OCR"), verticalGapParams(dp(8)))
                val languages = listOf("rus+eng", "rus", "eng")
                optionsCard.addView(spinner(languages, languages.indexOf(ocrLanguage).coerceAtLeast(0)) {
                    ocrLanguage = languages[it]; saveOptions()
                })
            }
            ConversionMode.PDF_SCAN -> addScanOptions(optionsCard, includeRules = true)
            ConversionMode.COMPRESS -> optionsCard.addView(bodyText("Структурное пересохранение не растрирует страницы и не ухудшает изображение. Исходник сохраняется; копия создаётся только если она меньше."), verticalGapParams(dp(8)))
            ConversionMode.IMAGE_COMPRESS, ConversionMode.IMAGE_CONVERT -> {
                if (selectedMode == ConversionMode.IMAGE_CONVERT) {
                    optionsCard.addView(labelText("Формат результата"), verticalGapParams(dp(10)))
                    optionsCard.addView(spinner(listOf("JPEG", "PNG"), if (imageFormat == "png") 1 else 0) {
                        imageFormat = if (it == 1) "png" else "jpeg"
                        saveOptions()
                        renderModeOptions()
                    }, verticalGapParams(dp(5)))
                }
                val jpegOutput = selectedMode == ConversionMode.IMAGE_COMPRESS || imageFormat == "jpeg"
                if (jpegOutput) {
                    addSeekBar(optionsCard, "Качество JPEG", 1, 100, imageQuality) {
                        imageQuality = it; saveOptions()
                    }
                }
                val resizeModes = listOf("none", "max_side", "percent", "width", "height")
                val resizeLabels = listOf("Не менять", "Длинная сторона (px)", "Проценты (%)", "Ширина (px)", "Высота (px)")
                optionsCard.addView(labelText("Уменьшить размер"), verticalGapParams(dp(10)))
                optionsCard.addView(spinner(resizeLabels, resizeModes.indexOf(imageResizeMode).coerceAtLeast(0)) { index ->
                    imageResizeMode = resizeModes[index]
                    saveOptions()
                    renderModeOptions()
                }, verticalGapParams(dp(5)))
                if (imageResizeMode != "none") {
                    val maxResize = if (imageResizeMode == "percent") 100 else 100000
                    addSeekBar(optionsCard, "Размер", 1, maxResize, imageResizeValue.coerceIn(1, maxResize)) {
                        imageResizeValue = it; saveOptions()
                    }
                }
                optionsCard.addView(labelText("Шаблон имени (без расширения)"), verticalGapParams(dp(10)))
                val templateField = editField("* имя, \$Y \$M \$D \$H \$N \$S дата, # номер (\$P на Android пусто)", imageNameTemplate).apply {
                    addTextChangedListener(simpleWatcher { imageNameTemplate = it })
                }
                optionsCard.addView(templateField, verticalGapParams(dp(5)))
                if (imageNameTemplate.isNotBlank()) {
                    optionsCard.addView(labelText("Начальный номер для #"), verticalGapParams(dp(8)))
                    addSeekBar(optionsCard, "Номер", 0, 999, imageStartNumber.coerceIn(0, 999)) {
                        imageStartNumber = it; saveOptions()
                    }
                }
                optionsCard.addView(labelText("Водяной знак (текст, необязательно)"), verticalGapParams(dp(10)))
                val watermarkField = editField("Например: © 2026", imageWatermarkText).apply {
                    addTextChangedListener(simpleWatcher { imageWatermarkText = it })
                }
                optionsCard.addView(watermarkField, verticalGapParams(dp(5)))
                if (imageWatermarkText.isNotBlank()) {
                    val positions = listOf("tl", "tc", "tr", "ml", "mc", "mr", "bl", "bc", "br")
                    optionsCard.addView(labelText("Позиция водяного знака"), verticalGapParams(dp(8)))
                    optionsCard.addView(spinner(positions, positions.indexOf(imageWatermarkPosition).coerceAtLeast(0)) {
                        imageWatermarkPosition = positions[it]; saveOptions()
                    }, verticalGapParams(dp(5)))
                    addSeekBar(optionsCard, "Прозрачность водяного знака", 0, 100, imageWatermarkOpacity) {
                        imageWatermarkOpacity = it; saveOptions()
                    }
                }
                optionsCard.addView(bodyText("Поддерживаются JPEG и PNG. Для JPEG качество влияет на размер и детализацию; PNG сохраняется без потерь, уменьшение размера не гарантируется. Прозрачность при JPEG заменяется белым фоном. EXIF/GPS-метаданные не копируются, ориентация исправляется. Оригинал не изменяется."), verticalGapParams(dp(8)))
            }
            ConversionMode.MARKDOWN -> {
                optionsCard.addView(checkRow("Распознавать все страницы PDF (принудительно)", forceOcr) { forceOcr = it })
                optionsCard.addView(checkRow("Умный OCR и повтор слабых результатов", smartOcr) { smartOcr = it })
                optionsCard.addView(checkRow("Предобработка сканов перед OCR", preprocessOcr) { preprocessOcr = it })
                optionsCard.addView(checkRow("Очистка Markdown", cleanMarkdown) { cleanMarkdown = it })
                optionsCard.addView(checkRow("Кэшировать Markdown-результаты", useCache) { useCache = it })
                optionsCard.addView(labelText("Языки OCR"), verticalGapParams(dp(8)))
                optionsCard.addView(spinner(listOf("rus+eng", "rus", "eng"), listOf("rus+eng", "rus", "eng").indexOf(ocrLanguage)) {
                    ocrLanguage = listOf("rus+eng", "rus", "eng")[it]
                    saveOptions()
                })
                optionsCard.addView(smallText("Текстовые страницы читаются напрямую. OCR включается только для страниц без полезного текстового слоя, если не выбран принудительный режим."), verticalGapParams(dp(8)))
            }
            ConversionMode.MERGE -> {
                optionsCard.addView(labelText("Имя выходного PDF"), verticalGapParams(dp(10)))
                val name = editField("PDF_объединённый", mergeName).apply {
                    addTextChangedListener(simpleWatcher { mergeName = it })
                }
                optionsCard.addView(name, verticalGapParams(dp(5)))
                optionsCard.addView(bodyText("Порядок файлов берётся из списка выбора. Для подписи или шифрования PDF объединение будет остановлено без изменения оригиналов."), verticalGapParams(dp(6)))
            }
            ConversionMode.SPLIT -> {
                optionsCard.addView(labelText("Страниц в одной части"), verticalGapParams(dp(10)))
                addSeekBar(optionsCard, "Число страниц", 1, 50, splitEvery) { splitEvery = it }
                optionsCard.addView(labelText("Диапазон страниц (необязательно)"), verticalGapParams(dp(8)))
                val range = editField("Например: 1-5,8,12-", pageRange).apply {
                    addTextChangedListener(simpleWatcher { pageRange = it })
                }
                optionsCard.addView(range, verticalGapParams(dp(5)))
                optionsCard.addView(smallText("Пустой диапазон означает все страницы. Нумерация начинается с 1."), verticalGapParams(dp(4)))
            }
        }
        updateModeCards()
        renderFiles()
    }

    private fun addScanOptions(target: LinearLayout, includeRules: Boolean) {
        addSeekBar(target, "Разрешение (DPI)", 72, 400, dpi) { dpi = it }
        addSeekBar(target, "Качество JPEG", 10, 100, jpegQuality) { jpegQuality = it }
        target.addView(checkRow("Чёрно-белый / серый режим", grayscale) { grayscale = it })
        addSeekBar(target, "Поворот страницы (°)", -10, 10, rotation.roundToInt()) { rotation = it.toFloat() }
        addSeekBar(target, "Артефакты сканера", 0, 100, (artifacts * 100).roundToInt()) { artifacts = it / 100f }
        if (includeRules) {
            target.addView(labelText("Правила для страниц (необязательно)"), verticalGapParams(dp(8)))
            val rules = editField("even:rot=1;odd:rot=-1,art=0.2", scanRules).apply {
                addTextChangedListener(simpleWatcher { scanRules = it })
            }
            target.addView(rules, verticalGapParams(dp(5)))
            target.addView(smallText("Условия: all, odd, even, range:1-5, single:3; параметры rot и art. Например: range:1-5:rot=1,art=0.2"), verticalGapParams(dp(4)))
            target.addView(labelText("Штамп (необязательно)"), verticalGapParams(dp(8)))
            val stamp = editField("Например: КОПИЯ", stampText).apply {
                addTextChangedListener(simpleWatcher { stampText = it })
            }
            target.addView(stamp, verticalGapParams(dp(5)))
        }
    }

    private fun addSeekBar(
        parent: LinearLayout,
        label: String,
        minimum: Int,
        maximum: Int,
        current: Int,
        onChanged: (Int) -> Unit
    ) {
        val currentValue = current.coerceIn(minimum, maximum)
        val line = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        val labelView = labelText(label)
        line.addView(labelView, LinearLayout.LayoutParams(0, -2, 1f))
        val valueView = TextView(this).apply {
            text = if (label.contains("DPI")) "$currentValue DPI" else if (label.contains("°")) "$currentValue°" else "$currentValue"
            setTextColor(colorAccent)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.RIGHT
        }
        line.addView(valueView, LinearLayout.LayoutParams(dp(64), -2))
        parent.addView(line, verticalGapParams(dp(8)))
        val seek = SeekBar(this).apply {
            max = maximum - minimum
            progress = currentValue - minimum
            progressTintList = ColorStateList.valueOf(colorAccent)
            thumbTintList = ColorStateList.valueOf(colorAccent)
        }
        seek.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(seekBar: SeekBar?, progress: Int, fromUser: Boolean) {
                val value = minimum + progress
                valueView.text = if (label.contains("DPI")) "$value DPI" else if (label.contains("°")) "$value°" else "$value"
                if (fromUser) { onChanged(value); saveOptions() }
            }
            override fun onStartTrackingTouch(seekBar: SeekBar?) = Unit
            override fun onStopTrackingTouch(seekBar: SeekBar?) = Unit
        })
        parent.addView(seek, LinearLayout.LayoutParams(-1, dp(32)))
    }

    private fun selectMode(mode: ConversionMode) {
        if (busy || selectedMode == mode) return
        selectedMode = mode
        saveOptions()
        renderModeOptions()
        updateFileSummary()
    }

    private fun updateModeCards() {
        modeCards.forEach { (mode, card) ->
            val selected = mode == selectedMode
            card.background = roundRect(
                if (selected) colorAccentSoft else colorSurface,
                dp(14),
                if (selected) colorAccent else colorLine,
                dp(if (selected) 2 else 1)
            )
        }
    }

    private fun renderFiles() {
        if (!::fileAdapter.isInitialized) return
        val search = if (::searchInput.isInitialized) searchInput.text?.toString().orEmpty() else ""
        fileAdapter.update(selectedFiles, selectedMode, search, filterCompatible)
        val empty = selectedFiles.isEmpty()
        emptyFiles.visibility = if (empty) View.VISIBLE else View.GONE
        filesRecycler.visibility = if (empty) View.GONE else View.VISIBLE
        updateFileSummary()
    }

    private fun updateFileSummary() {
        if (!::filesSummary.isInitialized) return
        val selectedCount = selectedFiles.count { it.selected }
        val compatibleCount = selectedFiles.count { it.selected && FileSupport.supports(it.extension, selectedMode) }
        filesSummary.text = if (selectedFiles.isEmpty()) "Пока ничего не выбрано" else
            "Файлов: ${selectedFiles.size} · отмечено: $selectedCount · подходит: $compatibleCount"
    }

    private fun assessPdfs(files: List<SelectedFile>) {
        val pdfs = files.filter { it.extension == "pdf" }
        if (pdfs.size > 20) appendLog("Предварительно анализируются только первые 20 PDF в пакете.")
        pdfs.take(20).forEach { item ->
            inspector.execute {
                val assessment = if (item.sizeBytes <= 0 || item.sizeBytes > 30L * 1024 * 1024) {
                    "Предварительный анализ пропущен: неизвестен размер или более 30 МБ"
                } else try {
                    val file = DocumentIO.copyToCache(this, item.uri, item.name, null) { Thread.currentThread().isInterrupted }
                    try {
                        PdfBoxRuntime.initialize(applicationContext)
                        com.tom_roush.pdfbox.pdmodel.PDDocument.load(file).use { pdf ->
                            if (pdf.isEncrypted || !pdf.currentAccessPermission.canExtractContent()) {
                                "Защищённый PDF: анализ недоступен"
                            } else if (pdf.numberOfPages == 0) {
                                "Пустой PDF"
                            } else {
                                val count = pdf.numberOfPages
                                val indices = setOf(1, (count + 1) / 2, count)
                                val textPages = indices.count { PdfOperations.textForPage(pdf, it).isNotBlank() }
                                val kind = when {
                                    textPages == indices.size -> "Найден текстовый слой"
                                    textPages == 0 -> "Текстовый слой не найден; возможно скан, нужен OCR"
                                    else -> "Смешанный PDF: есть страницы без текста, нужен OCR"
                                }
                                "$kind; проверено ${indices.size} из $count стр. Качество и вероятность OCR неизвестны."
                            }
                        }
                    } finally { file.delete() }
                } catch (error: Exception) { "Анализ недоступен: ${error.message ?: error.javaClass.simpleName}" }
                mainHandler.post {
                    val current = selectedFiles.firstOrNull { it.id == item.id }
                    if (current != null && !isFinishing) {
                        current.pdfAssessment = assessment
                        renderFiles()
                        appendLog("Анализ ${current.name}: $assessment")
                    }
                }
            }
        }
    }

    private fun addFile(uri: Uri) {
        val key = uri.toString()
        if (selectedFiles.any { it.id == key }) return
        try {
            selectedFiles += SelectedFile(
                uri = uri,
                name = DocumentIO.displayName(this, uri),
                sizeBytes = DocumentIO.sizeBytes(this, uri)
            )
        } catch (error: Exception) {
            appendLog("Не удалось добавить файл: ${error.message}")
        }
    }

    private fun launchFilePicker() {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "*/*"
            putExtra(Intent.EXTRA_MIME_TYPES, arrayOf(
                "application/pdf",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "application/rtf", "text/rtf", "text/plain", "text/html", "text/csv",
                "application/json", "application/xml", "application/epub+zip", "application/octet-stream",
                "image/jpeg", "image/png"
            ))
            putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
        }
        @Suppress("DEPRECATION")
        startActivityForResult(intent, REQUEST_FILES)
    }

    private fun launchInputFolderPicker() {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).apply {
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
        }
        @Suppress("DEPRECATION")
        startActivityForResult(intent, REQUEST_INPUT_FOLDER)
    }

    private fun launchOutputFolderPicker() {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).apply {
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
        }
        @Suppress("DEPRECATION")
        startActivityForResult(intent, REQUEST_OUTPUT_FOLDER)
    }

    private fun scanInputFolder(tree: Uri) {
        if (busy) return
        setBusy(true, "Сканирование папки…")
        cancelled.set(false)
        worker.execute {
            try {
                val found = DocumentIO.collectSupportedFiles(this, tree, { message -> postLog(message) }) { cancelled.get() }
                mainHandler.post {
                    val existing = selectedFiles.map { it.id }.toHashSet()
                    selectedFiles.addAll(found.filterNot { it.id in existing })
                    persistState()
                    renderFiles()
                    appendLog("Добавлено файлов из папки: ${found.size}")
                    assessPdfs(found)
                }
            } catch (error: Exception) {
                postLog("Ошибка чтения папки: ${error.message ?: error.javaClass.simpleName}")
            } finally {
                mainHandler.post { setBusy(false, "Готово") }
            }
        }
    }

    private fun startProcessing() {
        if (busy) return
        val selected = selectedFiles.filter { it.selected }
        if (selected.isEmpty()) {
            toast("Сначала выберите файлы")
            return
        }
        val compatible = selected.filter { FileSupport.supports(it.extension, selectedMode) }
        val incompatible = selected - compatible.toSet()
        if (incompatible.isNotEmpty()) appendLog("Пропущено неподходящих файлов: ${incompatible.size}")
        if (compatible.isEmpty()) {
            toast("В выбранном режиме нет подходящих файлов")
            return
        }
        if (selectedMode == ConversionMode.MERGE && compatible.size < 2) {
            toast("Для объединения нужно выбрать не менее двух PDF")
            return
        }
        if (outputTreeUri == null && Build.VERSION.SDK_INT < 29) {
            toast("На этом Android выберите папку для результата")
            return
        }
        val settings = currentSettings()
        val outputTree = outputTreeUri
        val inputs = compatible.map { it.copy() }
        cancelled.set(false)
        setBusy(true, "Проверка входов и назначения…")
        worker.execute {
            val plan = try {
                AndroidPreflight.inspect(applicationContext, inputs, settings, outputTree) { cancelled.get() }
            } catch (_: InterruptedException) {
                mainHandler.post { if (!isFinishing && !isDestroyed) setBusy(false, "Проверка отменена") }
                return@execute
            } catch (error: Exception) {
                AndroidPreflightResult(inputs.size, listOf(error.message ?: error.javaClass.simpleName), emptyList())
            }
            plan.errors.forEach { postLog("Preflight: $it") }
            mainHandler.post {
                if (isFinishing || isDestroyed) return@post
                if (cancelled.get()) { setBusy(false, "Проверка отменена; проверьте журнал"); return@post }
                if (plan.errors.isNotEmpty()) {
                    setBusy(false, "Запуск заблокирован")
                    AlertDialog.Builder(this).setTitle("Невозможно запустить пакет")
                        .setMessage(plan.errors.take(12).joinToString("\n\n"))
                        .setPositiveButton("Закрыть", null).show()
                } else {
                    AlertDialog.Builder(this).setTitle("Проверить перед запуском")
                        .setMessage(plan.summary() + "\n\nНачать обработку?")
                        .setNegativeButton("Отмена") { _, _ -> setBusy(false, "Запуск отменён") }
                        .setOnCancelListener { setBusy(false, "Запуск отменён") }
                        .setPositiveButton("Начать") { _, _ ->
                            if (!isFinishing && !isDestroyed && !cancelled.get()) beginProcessing(inputs, settings, outputTree)
                            else if (!isFinishing && !isDestroyed) setBusy(false, "Запуск отменён")
                        }.show()
                }
            }
        }
    }

    private fun beginProcessing(compatible: List<SelectedFile>, settings: ConversionSettings, outputTree: Uri?) {
        setBusy(true, "Запуск…")
        progressBar.progress = 0
        worker.execute {
            val workRoot = File(cacheDir, "converter-work-${UUID.randomUUID()}").apply { mkdirs() }
            var success = 0
            var failures = 0
            var skipped = 0
            try {
                if (settings.mode == ConversionMode.MERGE) {
                    val copied = mutableListOf<Pair<File, String>>()
                    compatible.forEachIndexed { index, item ->
                        if (cancelled.get()) throw InterruptedException("Обработка отменена")
                        updateProgress(index, compatible.size, "Чтение ${item.name}")
                        val input = DocumentIO.copyToCache(this, item.uri, item.name, workRoot) { cancelled.get() }
                        copied += input to item.name
                    }
                    val engine = ConversionEngine(applicationContext)
                    val generated = engine.mergePdfs(
                        copied, settings, workRoot,
                        { cancelled.get() },
                        { message -> postLog(message) }
                    )
                    saveGenerated(generated, outputTree)
                    success++
                } else {
                    val engine = ConversionEngine(applicationContext)
                    val imageOrder = if (settings.mode == ConversionMode.IMAGE_COMPRESS || settings.mode == ConversionMode.IMAGE_CONVERT) {
                        compatible.sortedBy { it.name.lowercase(Locale.ROOT) }.map { it.id }.withIndex().associate { it.value to it.index }
                    } else emptyMap()
                    compatible.forEachIndexed { index, item ->
                        if (cancelled.get()) throw InterruptedException("Обработка отменена")
                        updateProgress(index, compatible.size, "Обработка ${item.name}")
                        val itemDir = File(workRoot, "item_$index").apply { mkdirs() }
                        try {
                            val input = DocumentIO.copyToCache(this, item.uri, item.name, itemDir) { cancelled.get() }
                            val sourceText = if (settings.mode == ConversionMode.MARKDOWN && item.extension == "pdf") {
                                findPairedSource(item, compatible, itemDir, engine, cancelled)
                            } else null
                            val generated = engine.processSingle(
                                input, item.name, settings, itemDir, sourceText,
                                { cancelled.get() }, { message -> postLog(message) },
                                imageOrder[item.id] ?: 0
                            )
                            if (generated.isEmpty()) skipped++ else {
                                generated.forEach { saveGenerated(it, outputTree) }
                                success++
                            }
                        } catch (error: NoCompressionBenefitException) {
                            skipped++
                            postLog("Без экономии: ${item.name} — ${error.message}")
                        } catch (error: InterruptedException) {
                            throw error
                        } catch (error: Exception) {
                            failures++
                            postLog("Ошибка: ${item.name} — ${error.message ?: error.javaClass.simpleName}")
                        }
                    }
                }
            } catch (error: InterruptedException) {
                postLog("Обработка отменена пользователем")
            } catch (error: Exception) {
                failures++
                postLog("Ошибка пакета: ${error.message ?: error.javaClass.simpleName}")
            } finally {
                workRoot.deleteRecursively()
                val finalSuccess = success
                val finalFailures = failures
                val finalSkipped = skipped
                mainHandler.post {
                    progressBar.progress = 100
                    setBusy(false, if (cancelled.get()) "Отменено" else "Завершено")
                    appendLog("Итог: готово $finalSuccess · без изменений $finalSkipped · ошибок $finalFailures")
                    toast(if (finalFailures == 0) "Обработка завершена" else "Есть ошибки — см. журнал")
                    renderFiles()
                }
            }
        }
    }

    private fun findPairedSource(
        pdfItem: SelectedFile,
        batch: List<SelectedFile>,
        itemDir: File,
        engine: ConversionEngine,
        cancel: AtomicBoolean
    ): String? {
        val stem = FileSupport.safeStem(pdfItem.name).lowercase(Locale.ROOT)
        val source = batch.firstOrNull {
            it.extension in setOf("docx", "rtf") && FileSupport.safeStem(it.name).equals(stem, ignoreCase = true)
        } ?: return null
        return try {
            val sourceFile = DocumentIO.copyToCache(this, source.uri, source.name, itemDir) { cancel.get() }
            engine.markdownSourceText(sourceFile)
        } catch (error: Exception) {
            postLog("Не удалось прочитать парный исходник OCR: ${error.message}")
            null
        }
    }

    private fun saveGenerated(generated: GeneratedDocument, outputTree: Uri?) {
        try {
            val (uri, savedName) = outputRepository.save(
                generated.file,
                generated.displayName,
                generated.mimeType,
                outputTree
            )
            lastOutputUri = uri
            lastOutputMime = generated.mimeType
            postLog("Сохранено: $savedName")
        } catch (error: Exception) {
            throw IOException("Не удалось сохранить ${generated.displayName}: ${error.message}", error)
        }
    }

    private fun currentSettings(): ConversionSettings = ConversionSettings(
        mode = selectedMode,
        wordMode = wordMode,
        dpi = dpi,
        jpegQuality = jpegQuality,
        grayscale = grayscale,
        rotationDegrees = rotation,
        artifactStrength = artifacts,
        scanRules = scanRules,
        ocrLanguage = ocrLanguage,
        forceOcr = forceOcr,
        smartOcr = smartOcr,
        preprocessOcr = preprocessOcr,
        cleanMarkdown = cleanMarkdown,
        useCache = useCache,
        splitEveryPages = splitEvery,
        pageRange = pageRange,
        mergeName = mergeName,
        stampText = stampText,
        imageFormat = imageFormat,
        imageQuality = imageQuality,
        imageResizeMode = imageResizeMode,
        imageResizeValue = imageResizeValue,
        imageNameTemplate = imageNameTemplate,
        imageStartNumber = imageStartNumber,
        imageWatermarkText = imageWatermarkText,
        imageWatermarkPosition = imageWatermarkPosition,
        imageWatermarkOpacity = imageWatermarkOpacity
    )

    private fun downloadOcrModels() {
        if (busy) return
        val missing = ocr.missingLanguages("rus+eng")
        if (missing.isEmpty()) {
            updateModelStatus()
            toast("Модели OCR уже установлены")
            return
        }
        AlertDialog.Builder(this)
            .setTitle("Загрузить OCR-модели?")
            .setMessage("Будут загружены ${missing.joinToString(" + ")} (в сумме около 8 МБ) из официального репозитория tessdata_fast. Загрузка нужна только один раз.")
            .setNegativeButton("Отмена", null)
            .setPositiveButton("Загрузить") { _, _ -> beginModelDownload(missing) }
            .show()
    }

    private fun beginModelDownload(missing: Set<String>) {
        cancelled.set(false)
        setBusy(true, "Подготовка OCR-моделей…")
        worker.execute {
            try {
                ocr.downloadModels(missing, { language, received, expected ->
                    val text = if (expected > 0) {
                        val percent = (received * 100 / expected).toInt().coerceIn(0, 100)
                        "Загрузка $language.traineddata — $percent%"
                    } else "Загрузка $language.traineddata — ${received / (1024 * 1024)} МБ"
                    mainHandler.post {
                        progressLabel.text = text
                        if (expected > 0) progressBar.progress = (received * 100 / expected).toInt().coerceIn(0, 100)
                    }
                }) { cancelled.get() }
                postLog("OCR-модели установлены: ${missing.joinToString(" + ")}")
            } catch (error: Exception) {
                postLog("Не удалось загрузить OCR-модели: ${error.message ?: error.javaClass.simpleName}")
            } finally {
                mainHandler.post {
                    setBusy(false, "Готово")
                    updateModelStatus()
                }
            }
        }
    }

    private fun updateModelStatus() {
        if (!::modelStatus.isInitialized) return
        val installed = ocr.installedLanguages()
        val needed = setOf("rus", "eng")
        val missing = needed - installed
        modelStatus.text = if (missing.isEmpty()) {
            "Установлены: rus + eng. OCR работает офлайн."
        } else {
            "Не хватает: ${missing.joinToString(" + ")}. До загрузки этих моделей текст со сканов распознать нельзя."
        }
        downloadModelsButton.text = if (missing.isEmpty()) "Модели установлены" else "Загрузить ${missing.joinToString(" + ")}"
        downloadModelsButton.isEnabled = missing.isNotEmpty() && !busy
    }

    private fun showCorrectionsDialog() {
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(8), dp(18), dp(8))
        }
        container.addView(smallText("Исправления применяются к следующим результатам OCR. Автообучение использует выбранные парные PDF и DOCX/RTF с одинаковым именем."))
        val wrong = editField("Ошибочный вариант")
        val correct = editField("Правильный вариант")
        container.addView(wrong, verticalGapParams(dp(10)))
        container.addView(correct, verticalGapParams(dp(8)))
        val entries = corrections.list(100)
        val summary = TextView(this).apply {
            text = if (entries.isEmpty()) "Исправлений пока нет" else
                entries.take(16).joinToString("\n") { "${it.wrongText} → ${it.correctText}  ·  ${it.frequency}" } +
                    if (entries.size > 16) "\n… ещё ${entries.size - 16}" else ""
            setTextColor(colorInk)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            setPadding(dp(10), dp(10), dp(10), dp(10))
        }
        container.addView(summary, verticalGapParams(dp(8)))
        val scroll = ScrollView(this).apply { addView(container) }
        val dialog = AlertDialog.Builder(this)
            .setTitle("OCR-исправления (${entries.size})")
            .setView(scroll)
            .setNeutralButton("Экспорт JSON", null)
            .setNegativeButton("Сбросить", null)
            .setPositiveButton("Добавить", null)
            .create()
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener { beginCorrectionExport() }
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                addCorrectionFromFields(wrong, correct, dialog)
            }
            dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setOnClickListener {
                AlertDialog.Builder(this)
                    .setTitle("Удалить все исправления?")
                    .setMessage("Действие нельзя отменить.")
                    .setNegativeButton("Назад", null)
                    .setPositiveButton("Удалить") { _, _ -> corrections.clear(); dialog.dismiss(); toast("Исправления удалены") }
                    .show()
            }
        }
        dialog.show()
    }

    private fun addCorrectionFromFields(wrong: EditText, correct: EditText, dialog: AlertDialog) {
        val from = wrong.text.toString().trim()
        val to = correct.text.toString().trim()
        if (from.isBlank() || to.isBlank() || from.equals(to, true)) {
            toast("Введите разные варианты исправления")
            return
        }
        corrections.add(from, to)
        dialog.dismiss()
        toast("Исправление сохранено")
    }

    private fun beginCorrectionExport() {
        val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "application/json"
            putExtra(Intent.EXTRA_TITLE, "converter-corrections.json")
            addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
        }
        @Suppress("DEPRECATION")
        startActivityForResult(intent, REQUEST_CORRECTION_EXPORT)
    }

    private fun exportCorrections(uri: Uri) {
        worker.execute {
            val temp = File(cacheDir, "corrections-export-${UUID.randomUUID()}.json")
            try {
                corrections.exportJson(temp)
                contentResolver.openOutputStream(uri, "w")?.use { output -> temp.inputStream().use { it.copyTo(output) } }
                    ?: throw IOException("Не удалось открыть файл экспорта")
                postLog("Экспортированы OCR-исправления")
            } catch (error: Exception) {
                postLog("Ошибка экспорта исправлений: ${error.message}")
            } finally {
                temp.delete()
            }
        }
    }

    private fun clearCache() {
        AlertDialog.Builder(this)
            .setTitle("Очистить кэш Markdown?")
            .setMessage("Будут удалены сохранённые текстовые результаты. Исходники и готовые файлы останутся нетронутыми.")
            .setNegativeButton("Отмена", null)
            .setPositiveButton("Очистить") { _, _ ->
                worker.execute {
                    ConversionCache(applicationContext).clear()
                    postLog("Кэш Markdown очищен")
                }
            }
            .show()
    }

    private fun openLastResult() {
        val uri = lastOutputUri
        if (uri == null) {
            toast("Сначала обработайте файл")
            return
        }
        val mime = lastOutputMime ?: "application/pdf"
        try {
            startActivity(Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, mime)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            })
        } catch (_: Exception) {
            toast("Не найдено приложение для открытия результата")
        }
    }

    private fun showInstructions() {
        val message = """
            Что умеет Android-версия

            • Word / RTF → PDF: DOCX и RTF; текст, заголовки, простые таблицы и форматирование. Режим «скан» растрирует готовый PDF.
            • PDF → Word / Excel: текстовый слой или локальный OCR сканов в DOCX или XLSX. Сложная вёрстка и таблицы восстанавливаются приблизительно.
            • PDF → скан-PDF: DPI, JPEG-качество, серый режим, поворот, искусственные артефакты, правила страниц и штамп.
            • Сжатие: безопасное структурное пересохранение PDF. Копия сохраняется только при уменьшении размера.
            • Markdown: DOCX, RTF, PDF, HTML, TXT, CSV, JSON, XML, EPUB. Текстовые PDF читаются напрямую; сканы распознаются Tesseract.
            • Объединение и разделение PDF, пакетная обработка и выбор папки через системный файловый интерфейс.

            Важные отличия от Windows

            Android не запускает Microsoft Word COM, Tkinter, меню Windows «Отправить» и CLI. Старый бинарный .doc не поддержан. Экспорт DOCX/RTF строит текстовый PDF и не обещает полного совпадения сложной вёрстки Word. EasyOCR/RapidOCR заменены локальным Tesseract; rus/eng-модели нужно явно загрузить один раз.

            Безопасность и хранение

            Исходники не перезаписываются. Выбор документов и папок выполняется через SAF, без широкого доступа к хранилищу. Временные рабочие файлы удаляются после задания; OCR-модели и исправления остаются в приватной папке приложения. Зашифрованные и подписанные PDF пропускаются там, где изменение нарушило бы защиту/подпись.
        """.trimIndent()
        val text = TextView(this).apply {
            this.text = message
            setTextColor(colorInk)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
            setPadding(dp(20), dp(14), dp(20), dp(14))
        }
        val scroll = ScrollView(this).apply { addView(text) }
        AlertDialog.Builder(this).setTitle("Инструкция")
            .setView(scroll)
            .setPositiveButton("Понятно", null)
            .show()
    }

    private fun setBusy(value: Boolean, label: String) {
        busy = value
        if (::pageRoot.isInitialized) setDescendantsEnabled(pageRoot, !value)
        if (::fileAdapter.isInitialized) fileAdapter.setInteractionsEnabled(!value)
        if (::filesRecycler.isInitialized) filesRecycler.isEnabled = !value
        runButton.isEnabled = !value
        cancelButton.isEnabled = value
        downloadModelsButton.isEnabled = !value && ocr.missingLanguages("rus+eng").isNotEmpty()
        compatibleOnly.isEnabled = !value
        progressLabel.text = label
        if (value) progressBar.progress = 0
    }

    private fun setDescendantsEnabled(view: View, enabled: Boolean) {
        if (::cancelButton.isInitialized && view === cancelButton) return
        if (view is ViewGroup) {
            for (index in 0 until view.childCount) setDescendantsEnabled(view.getChildAt(index), enabled)
        }
        if (view is Button || view is EditText || view is Spinner || view is CheckBox ||
            view is Switch || view is SeekBar || view.isClickable) {
            view.isEnabled = enabled
        }
    }

    private fun updateProgress(done: Int, total: Int, label: String) {
        mainHandler.post {
            progressBar.progress = if (total <= 0) 0 else (done * 100 / total).coerceIn(0, 100)
            progressLabel.text = label
        }
    }

    private fun updateProgressLabel(label: String) {
        mainHandler.post { progressLabel.text = label }
    }

    private fun appendLog(message: String) {
        if (!::logText.isInitialized) return
        val existing = logText.text.toString()
        val lines = (existing.lines() + "• $message").takeLast(120)
        logText.text = lines.joinToString("\n")
        logScroll.post { logScroll.fullScroll(View.FOCUS_DOWN) }
    }

    private fun postLog(message: String) = mainHandler.post { appendLog(message) }

    private fun persistState() {
        try {
            val filesJson = JSONArray()
            selectedFiles.forEach { file ->
                filesJson.put(JSONObject().apply {
                    put("uri", file.uri.toString())
                    put("name", file.name)
                    put("size", file.sizeBytes)
                    put("tree", file.sourceTree ?: "")
                    put("selected", file.selected)
                })
            }
            preferences.edit()
                .putString("files", filesJson.toString())
                .putString("output_tree", outputTreeUri?.toString().orEmpty())
                .putString("mode", selectedMode.name)
                .putString("word_mode", wordMode.name)
                .putInt("dpi", dpi)
                .putInt("jpeg_quality", jpegQuality)
                .putBoolean("grayscale", grayscale)
                .putFloat("rotation", rotation)
                .putFloat("artifacts", artifacts)
                .putBoolean("force_ocr", forceOcr)
                .putBoolean("smart_ocr", smartOcr)
                .putBoolean("preprocess_ocr", preprocessOcr)
                .putBoolean("clean_markdown", cleanMarkdown)
                .putBoolean("use_cache", useCache)
                .putString("ocr_language", ocrLanguage)
                .putInt("split_every", splitEvery)
                .putString("page_range", pageRange)
                .putString("merge_name", mergeName)
                .putString("scan_rules", scanRules)
                .putString("stamp_text", stampText)
                .putString("image_format", imageFormat)
                .putInt("image_quality", imageQuality)
                .putString("image_resize_mode", imageResizeMode)
                .putInt("image_resize_value", imageResizeValue)
                .putString("image_name_template", imageNameTemplate)
                .putInt("image_start_number", imageStartNumber)
                .putString("image_watermark_text", imageWatermarkText)
                .putString("image_watermark_position", imageWatermarkPosition)
                .putInt("image_watermark_opacity", imageWatermarkOpacity)
                .putBoolean("filter_compatible", filterCompatible)
                .apply()
        } catch (_: Exception) { }
    }

    private fun saveOptions() {
        try {
            preferences.edit()
                .putString("mode", selectedMode.name)
                .putString("word_mode", wordMode.name)
                .putInt("dpi", dpi)
                .putInt("jpeg_quality", jpegQuality)
                .putBoolean("grayscale", grayscale)
                .putFloat("rotation", rotation)
                .putFloat("artifacts", artifacts)
                .putBoolean("force_ocr", forceOcr)
                .putBoolean("smart_ocr", smartOcr)
                .putBoolean("preprocess_ocr", preprocessOcr)
                .putBoolean("clean_markdown", cleanMarkdown)
                .putBoolean("use_cache", useCache)
                .putString("ocr_language", ocrLanguage)
                .putInt("split_every", splitEvery)
                .putString("page_range", pageRange)
                .putString("merge_name", mergeName)
                .putString("scan_rules", scanRules)
                .putString("stamp_text", stampText)
                .putString("image_format", imageFormat)
                .putInt("image_quality", imageQuality)
                .putString("image_resize_mode", imageResizeMode)
                .putInt("image_resize_value", imageResizeValue)
                .putString("image_name_template", imageNameTemplate)
                .putInt("image_start_number", imageStartNumber)
                .putString("image_watermark_text", imageWatermarkText)
                .putString("image_watermark_position", imageWatermarkPosition)
                .putInt("image_watermark_opacity", imageWatermarkOpacity)
                .putBoolean("filter_compatible", filterCompatible)
                .apply()
        } catch (_: Exception) { }
    }

    private fun restoreState() {
        try {
            val stored = preferences.getString("files", "[]") ?: "[]"
            val array = JSONArray(stored)
            for (index in 0 until array.length()) {
                val obj = array.optJSONObject(index) ?: continue
                val uri = Uri.parse(obj.optString("uri"))
                if (uri == Uri.EMPTY) continue
                selectedFiles += SelectedFile(
                    uri,
                    obj.optString("name", "document"),
                    obj.optLong("size", 0L),
                    obj.optString("tree").ifBlank { null },
                    obj.optBoolean("selected", true)
                )
            }
            outputTreeUri = preferences.getString("output_tree", "")?.takeIf { it.isNotBlank() }?.let { Uri.parse(it) }
            selectedMode = runCatching { ConversionMode.valueOf(preferences.getString("mode", "WORD") ?: "WORD") }
                .getOrDefault(ConversionMode.WORD)
            if (selectedMode == ConversionMode.IMAGE_COMPRESS) selectedMode = ConversionMode.IMAGE_CONVERT
            wordMode = runCatching { WordMode.valueOf(preferences.getString("word_mode", "SCAN") ?: "SCAN") }.getOrDefault(WordMode.SCAN)
            dpi = preferences.getInt("dpi", 200).coerceIn(72, 400)
            jpegQuality = preferences.getInt("jpeg_quality", 75).coerceIn(10, 100)
            grayscale = preferences.getBoolean("grayscale", false)
            rotation = preferences.getFloat("rotation", 0f).coerceIn(-10f, 10f)
            artifacts = preferences.getFloat("artifacts", 0.15f).coerceIn(0f, 1f)
            forceOcr = preferences.getBoolean("force_ocr", false)
            smartOcr = preferences.getBoolean("smart_ocr", true)
            preprocessOcr = preferences.getBoolean("preprocess_ocr", false)
            cleanMarkdown = preferences.getBoolean("clean_markdown", true)
            useCache = preferences.getBoolean("use_cache", true)
            ocrLanguage = preferences.getString("ocr_language", "rus+eng") ?: "rus+eng"
            splitEvery = preferences.getInt("split_every", 1).coerceIn(1, 50)
            pageRange = preferences.getString("page_range", "") ?: ""
            mergeName = preferences.getString("merge_name", "PDF_объединённый") ?: "PDF_объединённый"
            scanRules = preferences.getString("scan_rules", "") ?: ""
            stampText = preferences.getString("stamp_text", "") ?: ""
            imageFormat = preferences.getString("image_format", "jpeg")?.lowercase()?.takeIf { it in setOf("jpeg", "png") } ?: "jpeg"
            imageQuality = preferences.getInt("image_quality", 85).coerceIn(1, 100)
            imageResizeMode = preferences.getString("image_resize_mode", "none")
                ?.takeIf { it in setOf("none", "max_side", "percent", "width", "height") } ?: "none"
            imageResizeValue = preferences.getInt("image_resize_value", 0).coerceIn(0, 100000)
            imageNameTemplate = preferences.getString("image_name_template", "") ?: ""
            imageStartNumber = preferences.getInt("image_start_number", 1).coerceIn(0, 999999)
            imageWatermarkText = preferences.getString("image_watermark_text", "") ?: ""
            imageWatermarkPosition = preferences.getString("image_watermark_position", "br")
                ?.takeIf { it in setOf("tl", "tc", "tr", "ml", "mc", "mr", "bl", "bc", "br") } ?: "br"
            imageWatermarkOpacity = preferences.getInt("image_watermark_opacity", 60).coerceIn(0, 100)
            filterCompatible = preferences.getBoolean("filter_compatible", true)
            compatibleOnly.isChecked = filterCompatible
            if (outputTreeUri != null) outputFolderLabel.text = "Сохранять в выбранную папку"
        } catch (_: Exception) {
            selectedFiles.clear()
        }
    }

    private fun applyResponsiveLayout(configuration: Configuration) {
        if (!::pageRoot.isInitialized) return
        val landscape = configuration.orientation == Configuration.ORIENTATION_LANDSCAPE
        val horizontalPadding = dp(if (landscape) 14 else 18)
        pageRoot.setPadding(
            horizontalPadding,
            dp(if (landscape) 12 else 18),
            horizontalPadding,
            dp(if (landscape) 18 else 28)
        )
        if (::filesRecycler.isInitialized) {
            filesRecycler.layoutParams = filesRecycler.layoutParams.apply {
                height = dp(if (landscape) 144 else 210)
            }
        }
        if (::logScroll.isInitialized) {
            logScroll.layoutParams = logScroll.layoutParams.apply {
                height = dp(if (landscape) 104 else 150)
            }
        }
    }

    private fun applyWindowInsets() {
        val root = findViewById<View>(android.R.id.content)
        if (Build.VERSION.SDK_INT >= 30) {
            root.setOnApplyWindowInsetsListener { view, insets ->
                val bars = insets.getInsets(WindowInsets.Type.systemBars())
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
                insets
            }
        }
    }

    private fun createCard(title: String, subtitle: String): LinearLayout {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(15), dp(16), dp(16))
            background = roundRect(colorSurface, dp(18), colorLine, dp(1))
        }
        val heading = TextView(this).apply {
            text = title
            setTextColor(colorInk)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 17f)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
        }
        card.addView(heading)
        card.addView(smallText(subtitle), verticalGapParams(dp(3)))
        card.layoutParams = LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) }
        return card
    }

    private fun actionButton(textValue: String, filled: Boolean): Button = Button(this).apply {
        text = textValue
        isAllCaps = false
        textSize = 13f
        typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
        setTextColor(if (filled) Color.WHITE else colorInk)
        background = roundRect(if (filled) colorAccent else colorSurface, dp(12), if (filled) colorAccent else colorLine, dp(1))
        minHeight = dp(44)
        minimumHeight = dp(44)
        stateListAnimator = null
    }

    private fun editField(hintText: String, value: String = ""): EditText = EditText(this).apply {
        hint = hintText
        setText(value)
        setTextColor(colorInk)
        setHintTextColor(colorMuted)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
        setPadding(dp(12), dp(8), dp(12), dp(8))
        minHeight = dp(48)
        background = roundRect(colorSurface, dp(12), colorLine, dp(1))
        inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
        maxLines = 2
    }

    private fun bodyText(value: String): TextView = TextView(this).apply {
        text = value
        setTextColor(colorInk)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
        setPadding(0, dp(4), 0, dp(4))
    }

    private fun smallText(value: String): TextView = TextView(this).apply {
        text = value
        setTextColor(colorMuted)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
    }

    private fun labelText(value: String): TextView = TextView(this).apply {
        text = value
        setTextColor(colorInk)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
        typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
    }

    private fun checkRow(label: String, initial: Boolean, onChange: (Boolean) -> Unit): CheckBox = CheckBox(this).apply {
        text = label
        textSize = 13f
        setTextColor(colorInk)
        buttonTintList = ColorStateList.valueOf(colorAccent)
        isChecked = initial
        setOnCheckedChangeListener { _, checked -> onChange(checked); saveOptions() }
    }

    private fun spinner(labels: List<String>, initial: Int, onSelected: (Int) -> Unit): Spinner = Spinner(this).apply {
        val adapter = android.widget.ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_item, labels).apply {
            setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        }
        this.adapter = adapter
        val initialPosition = initial.coerceIn(0, (labels.size - 1).coerceAtLeast(0))
        var previousPosition = initialPosition
        setSelection(initialPosition)
        onItemSelectedListener = object : android.widget.AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: android.widget.AdapterView<*>?, view: View?, position: Int, id: Long) {
                if (position != previousPosition) {
                    previousPosition = position
                    onSelected(position)
                }
            }
            override fun onNothingSelected(parent: android.widget.AdapterView<*>?) = Unit
        }
        background = roundRect(colorSurface, dp(12), colorLine, dp(1))
        setPadding(dp(8), 0, dp(8), 0)
        minimumHeight = dp(48)
    }

    private fun verticalGapParams(top: Int) = LinearLayout.LayoutParams(-1, -2).apply { topMargin = top }

    private fun simpleWatcher(onText: (String) -> Unit) = object : TextWatcher {
        override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
        override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) { onText(s?.toString().orEmpty()); saveOptions() }
        override fun afterTextChanged(s: Editable?) = Unit
    }

    private fun roundRect(fill: Int, radius: Int, stroke: Int, strokeWidth: Int): GradientDrawable =
        GradientDrawable().apply {
            setColor(fill)
            cornerRadius = radius.toFloat()
            setStroke(strokeWidth, stroke)
        }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).roundToInt()
    private fun toast(message: String) = Toast.makeText(this, message, Toast.LENGTH_SHORT).show()

    private val colorCanvas get() = Color.parseColor("#F6F2EC")
    private val colorSurface get() = Color.WHITE
    private val colorInk get() = Color.parseColor("#202831")
    private val colorMuted get() = Color.parseColor("#66727C")
    private val colorAccent get() = Color.parseColor("#C95E34")
    private val colorAccentSoft get() = Color.parseColor("#FCE9E0")
    private val colorLine get() = Color.parseColor("#E5DDD5")

    private inner class FileListAdapter(private val onChange: () -> Unit) : RecyclerView.Adapter<FileListAdapter.Holder>() {
        private var visibleFiles = emptyList<SelectedFile>()
        private var mode = selectedMode
        private var interactionsEnabled = true

        inner class Holder(root: LinearLayout, val check: CheckBox, val title: TextView, val detail: TextView) : RecyclerView.ViewHolder(root)

        override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): Holder {
            val row = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(dp(2), dp(5), dp(2), dp(5))
            }
            val check = CheckBox(this@MainActivity).apply {
                buttonTintList = ColorStateList.valueOf(colorAccent)
                minWidth = dp(42)
                minHeight = dp(44)
            }
            val texts = LinearLayout(this@MainActivity).apply { orientation = LinearLayout.VERTICAL }
            val title = TextView(this@MainActivity).apply {
                setTextColor(colorInk)
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.MIDDLE
            }
            val detail = TextView(this@MainActivity).apply {
                setTextColor(colorMuted)
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 11f)
                maxLines = 2
            }
            texts.addView(title)
            texts.addView(detail)
            row.addView(check, LinearLayout.LayoutParams(dp(44), -2))
            row.addView(texts, LinearLayout.LayoutParams(0, -2, 1f))
            return Holder(row, check, title, detail)
        }

        override fun onBindViewHolder(holder: Holder, position: Int) {
            val item = visibleFiles[position]
            holder.check.setOnCheckedChangeListener(null)
            holder.check.isEnabled = interactionsEnabled
            holder.check.isChecked = item.selected
            holder.title.text = item.name
            val compatible = FileSupport.supports(item.extension, mode)
            val size = if (item.sizeBytes > 0) " · ${formatSize(item.sizeBytes)}" else ""
            val assessment = if (mode in setOf(ConversionMode.PDF_WORD, ConversionMode.PDF_EXCEL) && item.pdfAssessment.isNotEmpty()) " · ${item.pdfAssessment.substringBefore(';')}" else ""
            holder.detail.text = if (compatible) "Подходит$size$assessment" else "${FileSupport.compatibleSummary(item.extension, mode)}$size"
            holder.detail.setTextColor(if (compatible) Color.parseColor("#2F745D") else colorMuted)
            holder.check.setOnCheckedChangeListener { _, checked ->
                item.selected = checked
                onChange()
            }
            holder.itemView.isEnabled = interactionsEnabled
            holder.itemView.setOnClickListener {
                if (interactionsEnabled) holder.check.isChecked = !holder.check.isChecked
            }
        }

        override fun getItemCount(): Int = visibleFiles.size

        fun update(files: List<SelectedFile>, newMode: ConversionMode, query: String, compatibleOnly: Boolean) {
            mode = newMode
            val term = query.trim().lowercase(Locale.ROOT)
            visibleFiles = files.filter { item ->
                (term.isEmpty() || item.name.lowercase(Locale.ROOT).contains(term)) &&
                    (!compatibleOnly || FileSupport.supports(item.extension, newMode))
            }
            notifyDataSetChanged()
        }

        fun selectVisible(checked: Boolean) {
            if (!interactionsEnabled) return
            visibleFiles.forEach { it.selected = checked }
            notifyDataSetChanged()
        }

        fun setInteractionsEnabled(enabled: Boolean) {
            interactionsEnabled = enabled
            notifyDataSetChanged()
        }

        private fun formatSize(bytes: Long): String = when {
            bytes < 1024 -> "$bytes Б"
            bytes < 1024 * 1024 -> "${bytes / 1024} КБ"
            else -> String.format(Locale.ROOT, "%.1f МБ", bytes / (1024.0 * 1024.0))
        }
    }

    companion object {
        private const val REQUEST_FILES = 1001
        private const val REQUEST_INPUT_FOLDER = 1002
        private const val REQUEST_OUTPUT_FOLDER = 1003
        private const val REQUEST_CORRECTION_EXPORT = 1004
    }
}
