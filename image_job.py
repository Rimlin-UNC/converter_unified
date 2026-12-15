"""Strict, self-contained settings for image tasks stored in .cujob."""
from pathlib import Path
from image_ops import _validate_resize, _validate_watermark

FIELDS = {'mode', 'output_format', 'quality', 'output_dir', 'resize', 'watermark',
          'name_template', 'start_number', 'sequence_index', 'dpi'}


def validate_spec(spec):
    if not isinstance(spec, dict) or set(spec) != FIELDS:
        raise ValueError('Некорректные параметры изображения в журнале')
    if spec['mode'] not in ('compress', 'convert') or spec['output_format'] not in ('jpeg', 'png'):
        raise ValueError('Некорректный режим/формат изображения')
    for key, low, high in [('quality', 1, 100), ('start_number', 0, 1000000000),
                           ('sequence_index', 0, 1000000000)]:
        if type(spec[key]) is not int or not low <= spec[key] <= high:
            raise ValueError('Некорректный параметр: ' + key)
    if spec['dpi'] is not None and (type(spec['dpi']) is not int or not 24 <= spec['dpi'] <= 1200):
        raise ValueError('Некорректный DPI изображения')
    if spec['output_dir'] is not None and (not isinstance(spec['output_dir'], str) or
                                          not Path(spec['output_dir']).is_absolute()):
        raise ValueError('Папка изображения должна быть абсолютным путём')
    if spec['name_template'] is not None and (not isinstance(spec['name_template'], str) or len(spec['name_template']) > 4096):
        raise ValueError('Некорректный шаблон имени')
    resize = spec['resize']
    if resize is not None:
        if not isinstance(resize, dict) or set(resize) - {'max_side', 'percent', 'width', 'height', 'no_upscale'}:
            raise ValueError('Неизвестные параметры размера')
        for key, value in resize.items():
            if key == 'no_upscale':
                if type(value) is not bool: raise ValueError('Некорректный no_upscale')
            elif type(value) not in (int, float) or not 1 <= value <= 50000:
                raise ValueError('Некорректный размер изображения')
        _validate_resize(resize)
    watermark = spec['watermark']
    if watermark is not None:
        if not isinstance(watermark, dict) or set(watermark) - {'text', 'image', 'position', 'opacity', 'scale_pct', 'margin_pct', 'color', 'shadow'}:
            raise ValueError('Неизвестные параметры водяного знака')
        if watermark.get('image'):
            raise ValueError('Журнал изображений пока поддерживает только текстовый водяной знак, без файла логотипа')
        if not isinstance(watermark.get('text'), str) or len(watermark['text']) > 4096:
            raise ValueError('Некорректный текст водяного знака')
        for key in ('opacity', 'scale_pct', 'margin_pct'):
            if key in watermark and (type(watermark[key]) not in (int, float) or not 0 <= watermark[key] <= 100):
                raise ValueError('Некорректный параметр водяного знака: ' + key)
        if 'shadow' in watermark and type(watermark['shadow']) is not bool:
            raise ValueError('Некорректный shadow')
        _validate_watermark(watermark)
    return dict(spec)


def make_spec(*, output_dir=None, **settings):
    return validate_spec(dict(settings, output_dir=str(Path(output_dir).resolve()) if output_dir else None))
