from copy import deepcopy
import hashlib
import json
import unittest

from check_commit import FIELDS, PAIR_FIELDS, validate
from date_pair_proof import PASS, validate_date_pair
from test_check_commit import csv_bytes


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def fixture():
    raw = 'Заголовок.\n\nКоманда создала сервис в 2018 году.\n\nПродолжение.'
    a = raw.index('Команда'); b = raw.index('\n\nПродолжение.')
    better = raw[a:b] + '\n'; worse = 'Команда создала сервис.\n'
    date_start = better.index('в 2018 году'); date_end = date_start + len('в 2018 году')
    origin = dict.fromkeys(FIELDS, 'value')
    origin.update(path='texts/example.md', raw_path='texts/example.raw.md', sha256=sha(raw),
                  raw_sha256=sha(raw), license='CC-BY-4.0', source_url='https://example.org/article',
                  attribution='Автор; https://example.org/article', split='scouting')
    row = dict.fromkeys(PAIR_FIELDS, 'value')
    row.update(pair_id='pair', origin_id='example', kind='deterministic-corruption',
               group='specificity', unit='fragment', primary='no', purpose='quality',
               label='agent-semantic-reviewed', split='scouting', license=origin['license'],
               attribution=origin['attribution'])
    blobs = {origin['path']: raw.encode(), origin['raw_path']: raw.encode()}
    for side, text in [('better', better), ('worse', worse)]:
        for suffix in ['', '_raw']:
            path = f'pairs/date-adjunct-v1/pair-{side}{suffix}.md'
            row[side + suffix + '_path'] = path
            row[side + suffix + '_sha256'] = sha(text)
            blobs[path] = text.encode()
    proof = dict(version='date-adjunct-v1', kind='specificity', dose='weak', changes=1,
                 origin_sha256=sha(raw), origin_raw_sha256=sha(raw), raw_start=a, raw_end=b,
                 fragment_suffix='\n', input_sha256=sha(better), date_span=[date_start, date_end],
                 remove_span=[date_start-1, date_end], semantic_review=dict(
                     assessor='agent', independent_human_gold=False, scope='paired-fragment-and-origin',
                     decision='suitable-construction', origin_context=[[a, b]], axes={
                         k: dict(status=v, reason='Синтетическое положительное основание.',
                                 evidence=[dict(where='better', quote='Команда создала сервис')])
                         for k, v in PASS.items()}))
    return row, proof, {'example': origin}, blobs


class DateProofTest(unittest.TestCase):
    def test_model_review_passes_the_complete_hook_with_actual_input_and_output(self):
        from pathlib import Path
        from test_date_model_review import model_fixture
        from date_model_review import TEMPLATE
        template=(Path(__file__).parent/'prompts/date-semantic-v2.txt').read_bytes()
        row,proof,raw,better,worse,blobs=model_fixture(template)
        origins=fixture()[2]
        for split in ['scouting','confirmation']:
            row['split']=origins['example']['split']=split
            row['provenance']=json.dumps(proof,ensure_ascii=False)
            blobs['manifest.csv']=csv_bytes(FIELDS,origins.values())
            blobs['pairs/manifest.csv']=csv_bytes(PAIR_FIELDS,[row])
            with self.subTest(split=split):
                self.assertEqual(validate_date_pair(row,proof,origins,blobs),[])
                self.assertEqual(validate(blobs),[])
                self.assertTrue(validate({k:v for k,v in blobs.items() if k!=TEMPLATE}))

    def test_model_provenance_never_skips_the_source_and_mutation_checks(self):
        from pathlib import Path
        from test_date_model_review import model_fixture
        args=model_fixture((Path(__file__).parent/'prompts/date-semantic-v2.txt').read_bytes())
        row,proof,raw,better,worse,blobs=args;origins=fixture()[2]
        for field in ['origin_sha256','input_sha256']:
            changed=deepcopy(proof);changed[field]='0'*64
            with self.subTest(field=field): self.assertTrue(validate_date_pair(row,changed,origins,blobs))
        changed=dict(blobs);changed[row['worse_raw_path']]+=' Ещё одно изменение.'.encode()
        self.assertTrue(validate_date_pair(row,proof,origins,changed))

    def test_exact_origin_and_single_removal(self):
        args = fixture(); before = deepcopy(args)
        self.assertEqual(validate_date_pair(*args), [])
        self.assertEqual(args, before)

    def test_hook_checks_new_version_and_ignores_legacy_provenance(self):
        row, proof, origins, blobs = fixture()
        blobs['manifest.csv'] = csv_bytes(FIELDS, origins.values())
        def check(value):
            item = row | {'provenance': value}
            return validate(blobs | {'pairs/manifest.csv': csv_bytes(PAIR_FIELDS, [item])})
        self.assertEqual(check(json.dumps(proof)), [])
        for bad in ['bad-json', '[]', '{}', json.dumps(proof | {'version': 'old'})]:
            with self.subTest(bad=bad):
                self.assertTrue(check(bad))
        # Прежние данные не получают новое требование задним числом.
        row['better_raw_path'] = row['better_raw_path'].replace('date-adjunct-v1', 'legacy')
        row['worse_raw_path'] = row['worse_raw_path'].replace('date-adjunct-v1', 'legacy')
        for side in ['better', 'worse']:
            new = row[side + '_raw_path']; blobs[new] = blobs.pop(new.replace('legacy', 'date-adjunct-v1'))
        self.assertEqual(check('legacy-value'), [])

    def test_missing_or_changed_origin_and_attribution(self):
        for target, key, value in [('row', 'origin_id', 'absent'), ('row', 'license', 'MIT'),
                                   ('row', 'attribution', 'Другой автор'),
                                   ('proof', 'origin_sha256', '0'*64),
                                   ('proof', 'origin_raw_sha256', '0'*64)]:
            args = fixture(); obj = args[0] if target == 'row' else args[1]; obj[key] = value
            with self.subTest(key=key): self.assertTrue(validate_date_pair(*args))

    def test_changed_source_fragment_and_removal_refused_even_with_new_file_hash(self):
        for key in ['source', 'better', 'worse']:
            row, proof, origins, blobs = fixture()
            path = origins['example']['raw_path'] if key == 'source' else row[key + '_raw_path']
            blobs[path] += ' Лишнее изменение.'.encode()
            self.assertTrue(validate_date_pair(row, proof, origins, blobs))

    def test_forged_hash_bounds_or_constructor_refused(self):
        for key, value in [('input_sha256', '0'*64), ('raw_start', 0), ('fragment_suffix', ''),
                           ('date_span', [0, 3]), ('date_span', [False, 99]),
                           ('remove_span', [0, 99]), ('remove_span', [True, 43]),
                           ('kind', 'typo'), ('changes', 2)]:
            args = fixture(); args[1][key] = value
            with self.subTest(key=key, value=value): self.assertTrue(validate_date_pair(*args))

    def test_all_five_passes_required_hold_or_defect_cannot_be_quality(self):
        for axis in PASS:
            args = fixture(); args[1]['semantic_review']['axes'][axis]['status'] = 'uncertain'
            with self.subTest(axis=axis): self.assertTrue(validate_date_pair(*args))
        for decision in ['hold', 'unsuitable', None]:
            args = fixture(); args[1]['semantic_review']['decision'] = decision
            self.assertTrue(validate_date_pair(*args))

    def test_every_axis_requires_reason_and_literal_evidence(self):
        for bad in [dict(reason=' '), dict(evidence=[]), dict(evidence=[dict(where='better', quote='нет в тексте')]),
                    dict(evidence=[dict(where='unknown', quote='Команда')]),
                    dict(evidence=[dict(where='better', quote=' ')]),
                    dict(evidence=[dict(where='better', quote='а'*181)])]:
            args = fixture(); args[1]['semantic_review']['axes']['context'].update(bad)
            self.assertTrue(validate_date_pair(*args))

    def test_actual_agent_scope_and_review_context_are_explicit(self):
        for key, value in [('assessor', 'human'), ('independent_human_gold', True),
                           ('scope', 'whole-source-admission'), ('origin_context', []),
                           ('origin_context', [[0, 99999]])]:
            args = fixture(); args[1]['semantic_review'][key] = value
            self.assertTrue(validate_date_pair(*args))

    def test_origin_witness_must_be_inside_reviewed_context(self):
        args = fixture(); axis = args[1]['semantic_review']['axes']['context']
        axis['evidence'] = [dict(where='origin', quote='Заголовок.')]
        self.assertTrue(validate_date_pair(*args))
        args[1]['semantic_review']['origin_context'] = [[0, 10]]
        self.assertEqual(validate_date_pair(*args), [])

    def test_diagnostic_can_omit_review_but_cannot_be_promoted_without_it(self):
        args = fixture(); del args[1]['semantic_review']; args[0]['purpose'] = 'diagnostic-only'
        self.assertEqual(validate_date_pair(*args), [])
        args[0]['purpose'] = 'quality'
        self.assertTrue(validate_date_pair(*args))


if __name__ == '__main__':
    unittest.main()
