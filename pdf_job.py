"""Strict settings for recoverable PDF split tasks."""
from pathlib import Path


def validate_split_spec(spec):
    if not isinstance(spec, dict) or set(spec) != {'output_dir', 'split_every', 'page_range'}:
        raise ValueError('Некорректные параметры split в журнале')
    if type(spec['split_every']) is not int or not 1 <= spec['split_every'] <= 100000:
        raise ValueError('Некорректный размер части PDF')
    if spec['output_dir'] is not None and (not isinstance(spec['output_dir'], str) or
                                          not Path(spec['output_dir']).is_absolute()):
        raise ValueError('Папка частей PDF должна быть абсолютным путём')
    if spec['page_range'] is not None and (not isinstance(spec['page_range'], str) or len(spec['page_range']) > 4096):
        raise ValueError('Некорректный диапазон страниц')
    return dict(spec)


def validate_merge_spec(spec):
    if not isinstance(spec, dict) or set(spec) != {'inputs', 'output_path'}:
        raise ValueError('Некорректные параметры merge в журнале')
    if not isinstance(spec['inputs'], list) or not 1 <= len(spec['inputs']) <= 100000:
        raise ValueError('Некорректный список входов merge')
    for path in spec['inputs'] + [spec['output_path']]:
        if not isinstance(path, str) or not Path(path).is_absolute():
            raise ValueError('Пути merge должны быть абсолютными')
    return dict(spec)
