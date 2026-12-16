# Architecture and staged extraction plan

## Current shape

- `converter_unified.py` is the CLI and Python conversion engine. It currently contains scanning, PDF transformations, OCR orchestration, caching, Markdown conversion, reports, and batch execution.
- `image_ops.py` is the Python JPEG/PNG image operation backend. Windows native and Android keep platform-native backends (`native/ImageProcessor.cs`, `android/.../ImageProcessor.kt`) to avoid a new shared native runtime dependency.
- `converter_gui.py` is the Tk UI over that Python engine.
- `native/` is a separate C# / WinForms implementation. It shares product behavior, not Python internals.
- Android is a third client/implementation and should be treated as a separate compatibility target.

The Python engine and native implementation are not being rewritten in one pass. Their intended compatibility boundary is the CLI behavior and a growing set of semantic fixture tests.

## Extraction already started

- `file_safety.py` owns reusable output reservation and atomic text-write primitives. `converter_unified.py` re-exports the imported functions for compatibility with existing callers.
- `ocr_engine_pool.py` owns keyed, serialized model reuse. Backend adapters supply model factories and inference operations; keys include the normalized language configuration.
- `cache_store.py` owns cache schema initialization, key/hash helpers, lookup/save, and invalidation. The engine preserves its established public function names as thin wrappers and supplies the current database-path policy and schema revision.

- `result_validation.py` owns structural result checks; `preflight.py` owns non-destructive input/destination probes and recorded-task resume summaries.
- `word_supervisor.py` owns isolated Word subprocess lifetime and converter-owned Windows Job Objects.
- `batch_journal.py` owns locked, atomic, fingerprinted JSON checkpoints for the common executor.
- `correction_controls.py` owns per-rule enable/disable history; `setting_profiles.py` validates portable Tk settings without document paths.
- `trial_conversion.py` runs the existing converters against disposable sample copies, without cache writes or automatic learning.

- `operation_results.py` collects ordered per-file results for sequential GUI image/Office/compression operations, keeping unprocessed/cancelled files visible without implying journal support.

## Next low-risk boundaries

Extract behind compatibility imports, one module at a time:

1. `ocr_engines.py`: Tesseract/EasyOCR/RapidOCR adapters, dependency discovery and language normalization.
2. `pdf_ops.py`: PDF detection, merge/split/compress and atomic output transactions.
3. `markdown_converters.py`: input format dispatch and pure format converters.
4. `batch_runner.py`: task orchestration, cancellation, progress and reports.

Keep the existing CLI/UI imports stable while moving implementation. Each move should include tests for output equivalence, failure cleanup, and source preservation; avoid a large-bang rewrite.

## Required invariants

- Never write a generated result over an input document by accident.
- Reserve output names atomically when the contract is “do not overwrite”.
- Write to a same-volume temporary file, validate it, then replace/move it into place; remove temporary artifacts on every failure path.
- Include application and algorithm revisions in cache keys; a cache hit must point to a non-empty output.
- Treat language/model configuration as part of OCR model identity.
- Native/Python compatibility tests should compare normalized structure and content, not only check for one marker string.
- Python Word PDF export uses `word_supervisor.py` (spawn + parent-owned Windows Job Object); native now uses `WordProcessSupervisor.cs`, and COM text extraction is supervised in both clients. Do not claim Windows acceptance from Linux worker tests. Activation before HWND/PID registration remains a documented ownership gap.

## Validation boundary

Linux unit tests can exercise Python transformations and static C# contracts. They cannot validate WinForms painting, Word COM, Windows DPI behavior, or the packaged native executable. Those require the Windows workflow and the manual UI checklist.

## Recovery boundary

`batch_journal.py` owns versioned `.cujob` JSON, OS single-writer locking,
source/output fingerprints and atomic checkpoints. `run_batch_tasks` preserves
its prior signature and adds optional `journal_path`/`resume`; `_run_batch_tasks`
is the existing executor. Task results remain four-tuples; an optional callback
collects output metadata for reports and recovery. Recovery is at-least-once:
a crash after publication but before checkpointing can create a uniquely named
extra copy. No journal file contains executable serialized Python objects.

Frozen Python entry points must call `multiprocessing.freeze_support()` before
normal GUI/CLI dispatch. Word workers wait for parent job assignment before COM
activation. Only the parent owns the kill-on-close job handle.

`image_job.py` validates self-contained image journal task specifications; external watermark files are rejected until resource snapshotting is available. Common batch execution owns image checkpoints; normal image processing still delegates to image_ops.py.

`pdf_job.py` validates self-contained split/merge task settings. BatchJournal stores all merge source hashes and all split output hashes; normal engine entry points preserve source/output safety independently of journal use.
