"""Conservative text heuristics, not OCR confidence or semantic validation."""
import re


def text_warnings(text):
    text = text.strip()
    if not text:
        return ["Текст пуст: возможно, страница пуста или OCR не извлёк содержимое."]
    warnings = []
    if '\ufffd' in text or sum(ord(c) < 32 and c not in '\n\r\t' for c in text):
        warnings.append("Обнаружены символы замены/управления; сверьте текст с оригиналом.")
    visible = [c for c in text if not c.isspace()]
    if len(visible) >= 20 and sum(c.isalnum() for c in visible) / len(visible) < .25:
        warnings.append("Мало букв и цифр относительно знаков; проверьте распознавание.")
    return warnings


def markdown_page_warnings(text, limit=100):
    parts = re.split(r'^## Страница (\d+)\s*\n', text, flags=re.MULTILINE)
    warnings = []
    for i in range(1, len(parts), 2):
        for warning in text_warnings(parts[i + 1]):
            warnings.append(f"Страница {parts[i]}: {warning}")
        if len(warnings) >= limit:
            return warnings[:limit] + ["Список предупреждений ограничен; проверьте остальные страницы."]
    return warnings
