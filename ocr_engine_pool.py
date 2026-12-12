"""Thread-safe, language-keyed cache for expensive OCR model instances.

The pool serializes inference per backend. This avoids duplicate model loads and
avoids sharing model objects concurrently when the OCR backend is not thread-safe.
"""

import threading


class LanguageModelPool:
    def __init__(self):
        self._models = {}
        self._lock = threading.Lock()

    def run(self, key, factory, operation):
        """Get/create a model for ``key`` and run ``operation(model)`` under lock.

        A ``None`` returned by factory is not cached, allowing a later retry.
        """
        with self._lock:
            model = self._models.get(key)
            if model is None:
                model = factory()
                if model is None:
                    return None
                self._models[key] = model
            return operation(model)

    def clear(self):
        """Drop cached models (primarily useful for tests and explicit reset)."""
        with self._lock:
            self._models.clear()
