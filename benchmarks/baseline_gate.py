"""Fail-closed comparison of measured OCR reports; no accepted baseline is invented."""
import hashlib
import math
from pathlib import Path


def corpus_manifest(documents):
    def digest(path):
        value = hashlib.sha256()
        with Path(path).open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                value.update(chunk)
        return value.hexdigest()
    result = []
    for document in documents:
        if not Path(document['txt']).read_text(encoding='utf-8').strip():
            raise ValueError('Эталонный текст пуст: ' + document['id'])
        result.append({'id': document['id'], 'pages': document['pages'],
                       'pdf_sha256': digest(document['pdf']), 'text_sha256': digest(document['txt'])})
    if not result or len({item['id'] for item in result}) != len(result):
        raise ValueError('Корпус пуст или содержит повторяющиеся идентификаторы')
    return result


def validate_report(report):
    if not isinstance(report, dict) or report.get('report_schema') != 2:
        raise ValueError('Нужен baseline схемы 2; старый отчёт пересоздайте на фиксированном корпусе')
    manifest = report.get('corpus_manifest')
    if not isinstance(manifest, list) or not manifest:
        raise ValueError('Нет отпечатков корпуса')
    try:
        for item in manifest:
            if (not isinstance(item['id'], str) or not item['id']
                    or type(item['pages']) is not int or item['pages'] < 1):
                raise ValueError('Некорректный документ корпуса')
            for key in ('pdf_sha256', 'text_sha256'):
                digest = item[key]
                if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
                    raise ValueError('Некорректный отпечаток корпуса')
        expected = [(item['id'], item['pages']) for item in manifest]
        if len({item[0] for item in expected}) != len(expected) or report['doc_count'] != len(expected):
            raise ValueError('Некорректное число документов корпуса')
        if not isinstance(report['profiles'], dict) or not report['profiles']:
            raise ValueError('Нет профилей')
        for name, profile in report['profiles'].items():
            if not isinstance(profile['settings'], dict):
                raise ValueError('Нет снимка параметров профиля: ' + name)
            if [(item['id'], item['pages']) for item in profile['documents']] != expected:
                raise ValueError('Состав документов профиля не совпадает с корпусом: ' + name)
            summary = profile['summary']
            if (summary['docs_ok'] != len(expected) or summary['docs_total'] != len(expected)
                    or not all(item['ok'] is True for item in profile['documents'])):
                raise ValueError('Есть неуспешные конвертации: ' + name)
            for metric in ('micro_cer_pct', 'micro_wer_pct', 'ms_per_page'):
                value = summary[metric]
                if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                    raise ValueError('Некорректная метрика: ' + name + '/' + metric)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError('Неполный или повреждённый OCR-отчёт') from exc


def compare_reports(current, baseline, *, cer_limit=None, wer_limit=None, slowdown_limit=None):
    for threshold in (cer_limit, wer_limit, slowdown_limit):
        if threshold is not None and (type(threshold) not in (int, float) or not math.isfinite(threshold) or threshold < 0):
            raise ValueError('Некорректный порог регрессии')
    validate_report(current)
    validate_report(baseline)
    for field in ('engine', 'lang', 'dpi', 'ignore_case', 'corpus_manifest'):
        if field not in current or field not in baseline or current[field] != baseline[field]:
            raise ValueError('Несовместимые отчёты: ' + field)
    failures = []
    for name, profile in current['profiles'].items():
        old = baseline['profiles'].get(name)
        if old is None or old['settings'] != profile['settings']:
            raise ValueError('Отсутствует профиль baseline или отличаются параметры: ' + name)
        for metric, limit in [('micro_cer_pct', cer_limit), ('micro_wer_pct', wer_limit)]:
            delta = profile['summary'][metric] - old['summary'][metric]
            if limit is not None and delta > limit:
                failures.append(f'{name}: {metric} +{delta:.2f} п.п. > {limit:.2f}')
        if slowdown_limit is not None:
            previous = old['summary']['ms_per_page']
            now = profile['summary']['ms_per_page']
            if previous <= 0:
                raise ValueError('Нулевое время baseline нельзя использовать для порога замедления')
            delta = (now / previous - 1) * 100
            if delta > slowdown_limit:
                failures.append(f'{name}: время/страницу +{delta:.1f}% > {slowdown_limit:.1f}%')
    return failures
