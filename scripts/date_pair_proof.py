"""Механическая проверка date-adjunct-v1 и записанного смыслового основания.

Проверяем буквальные привязки и структуру оценки, не истинность её выводов.
Не зависит от установленного bench и не меняет правила прежних версий.
"""
import hashlib
from pathlib import PurePosixPath
import re
from date_model_review import validate_model_review

VERSION = 'date-adjunct-v1'
DATE = re.compile(r'(?<!\w)в[ \t]+(?:1[89]|20)[0-9]{2}[ \t]+году(?![\w-])')
MONTH_VERSION = 'date-month-adjunct-v1'
MONTH_DATE = re.compile(
    r'(?<!\w)в[ \t]+(?:январе|феврале|марте|апреле|мае|июне|июле|'
    r'августе|сентябре|октябре|ноябре|декабре)[ \t]+'
    r'(?:1[89]|20)[0-9]{2}[ \t]+года(?![\w-])')
PATTERNS = {VERSION: DATE, MONTH_VERSION: MONTH_DATE}
DATE_PREFIXES = ('date-adjunct-', 'date-month-adjunct-')
PASS = {'precision': 'lowered', 'language': 'preserved',
        'relations': 'preserved', 'other_content': 'unchanged', 'context': 'sufficient'}


def _span(value, length):
    if (not isinstance(value, list) or len(value) != 2
            or any(type(n) is not int for n in value)
            or not 0 <= value[0] < value[1] <= length):
        raise ValueError('неверные символьные границы')
    return value


def validate_date_pair(row, proof, origins, blobs, *, versions=None):
    """Вернуть ошибки одной пары; чтение происходит только из staged-снимка."""
    version = VERSION
    try:
        version = proof.get('version')
        if (not isinstance(version,str) or version not in PATTERNS or proof.get('kind') != 'specificity'
                or proof.get('dose') != 'weak' or proof.get('changes') != 1
                or row['kind'] != 'deterministic-corruption' or row['group'] != 'specificity'
                or row['unit'] != 'fragment' or row['primary'] != 'no'
                or row['purpose'] not in {'quality', 'diagnostic-only'}):
            raise ValueError('неверные тип, версия или назначение')
        if any(PurePosixPath(row[side+suffix+'_path']).parent.name != version
               for side in ['better','worse'] for suffix in ['','_raw']):
            raise ValueError('каталог сторон пары не совпадает с версией конструктора')
        current = origins[row['origin_id']]
        expected = (proof['origin_sha256'], proof['origin_raw_sha256'])
        origin = (current if expected == (current['sha256'], current['raw_sha256'])
                  else (versions or {}).get((row['origin_id'], *expected)))
        if origin is None:
            raise ValueError('нет объявленной версии исходника')
        if (proof['origin_sha256'] != origin['sha256']
                or proof['origin_raw_sha256'] != origin['raw_sha256']
                or any(origin[f] != current[f] for f in
                       ('source_url', 'source_id', 'license', 'attribution', 'author', 'split'))
                or row['license'] != origin['license'] or row['attribution'] != origin['attribution']
                or row['split'] != current['split']):
            raise ValueError('версия исходника, лицензия или атрибуция не совпадает')
        raw_bytes = blobs[origin['raw_path']]
        if hashlib.sha256(raw_bytes).hexdigest() != proof['origin_raw_sha256']:
            raise ValueError('байты исходника не совпадают')
        raw = raw_bytes.decode('utf-8')
        start, end = _span([proof['raw_start'], proof['raw_end']], len(raw))
        better_bytes = blobs[row['better_raw_path']]
        better = better_bytes.decode('utf-8')
        worse = blobs[row['worse_raw_path']].decode('utf-8')
        if (proof.get('fragment_suffix') != '\n' or better != raw[start:end] + '\n'
                or proof['input_sha256'] != hashlib.sha256(better_bytes).hexdigest()):
            raise ValueError('исходный фрагмент не воспроизводится')
        a, b = _span(proof['date_span'], len(better))
        if not any(m.span() == (a, b) for m in PATTERNS[version].finditer(better)):
            raise ValueError('дата не соответствует поддержанной форме')
        left, right = a, b
        if right < len(better) and better[right] in ' \t':
            while right < len(better) and better[right] in ' \t':
                right += 1
        else:
            while left and better[left - 1] in ' \t':
                left -= 1
        if (_span(proof['remove_span'], len(better)) != [left, right]
                or worse != better[:left] + better[right:]):
            raise ValueError('удаление не воспроизводится буквально')
        if row['purpose'] == 'quality':
            review = proof['semantic_review']
            if review.get('assessor') == 'model':
                validate_model_review(row, proof, raw, better, worse, blobs)
                return []
            if (review['assessor'] != 'agent' or review['independent_human_gold'] is not False
                    or review['scope'] != 'paired-fragment-and-origin'
                    or review['decision'] != 'suitable-construction'
                    or row['label'] != 'agent-semantic-reviewed'
                    or set(review['axes']) != set(PASS)):
                raise ValueError('нет подходящего смыслового основания')
            context = review['origin_context']
            if not isinstance(context, list) or not context:
                raise ValueError('нет границ просмотренного контекста')
            ranges = [_span(v, len(raw)) for v in context]
            witnesses = {'better': better, 'worse': worse,
                         'origin': '\n'.join(raw[a:b] for a, b in ranges)}
            for name, status in PASS.items():
                axis = review['axes'][name]
                if (axis['status'] != status or not isinstance(axis['reason'], str)
                        or not axis['reason'].strip() or not isinstance(axis['evidence'], list)
                        or not axis['evidence']):
                    raise ValueError('нет положительного решения по всем пяти осям')
                for evidence in axis['evidence']:
                    quote = evidence['quote']
                    if (not isinstance(quote, str) or not 1 <= len(quote) <= 180
                            or not quote.strip() or quote not in witnesses[evidence['where']]):
                        raise ValueError('свидетельство не буквально в указанном тексте')
    except (ValueError, KeyError, TypeError, AttributeError, UnicodeError) as exc:
        label = version if isinstance(version,str) and version in PATTERNS else 'date-proof'
        return [f"{row.get('pair_id', '?')}: {label}: {exc}"]
    return []
