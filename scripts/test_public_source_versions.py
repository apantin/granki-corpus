"""Published pairs must retain their exact historical source through migration."""
from copy import deepcopy
import json
import unittest

from check_commit import FIELDS, PAIR_FIELDS, VERSION_FIELDS, VERSION_MANIFEST, validate
from test_check_commit import csv_bytes
from test_date_pair_proof import fixture, sha


def migrated_fixture():
    row, proof, origins, blobs = fixture()
    old = origins['example']
    archived = old | dict(origin_id='example', path=f"texts/versions/{old['sha256']}.md",
                          raw_path=f"texts/versions/{old['raw_sha256']}.md")
    for p in ['path', 'raw_path']:
        blobs[archived[p]] = blobs[old[p]]
    # A new extraction changes offsets and text; the old pair remains literal.
    current_text = 'Новая очистка заголовка.\n\n' + blobs[old['raw_path']].decode()
    current = old | dict(sha256=sha(current_text), raw_sha256=sha(current_text), clean_version='new-cleaner')
    for p in ['path', 'raw_path']:
        blobs[current[p]] = current_text.encode()
    blobs['manifest.csv'] = csv_bytes(FIELDS, [current])
    blobs[VERSION_MANIFEST] = csv_bytes(VERSION_FIELDS, [archived])
    blobs['pairs/manifest.csv'] = csv_bytes(PAIR_FIELDS, [row | dict(provenance=json.dumps(proof))])
    return blobs, archived, current


class SourceVersionTest(unittest.TestCase):
    def test_exact_old_pair_survives_migration_without_rewriting(self):
        blobs, _, _ = migrated_fixture()
        before = deepcopy(blobs)
        self.assertEqual(validate(blobs), [])
        self.assertEqual(blobs, before)

    def test_replacement_without_declared_old_source_is_rejected(self):
        blobs, archived, _ = migrated_fixture()
        blobs.pop(VERSION_MANIFEST)
        for path in {archived['path'], archived['raw_path']}:
            blobs.pop(path)
        self.assertTrue(validate(blobs))

    def test_archive_cannot_change_identity_rights_or_split(self):
        for field in ['origin_id', 'source_id', 'source_url', 'license', 'attribution',
                      'author', 'genre', 'subgenre', 'period_ai', 'split']:
            blobs, archived, _ = migrated_fixture()
            archived[field] = 'other'
            blobs[VERSION_MANIFEST] = csv_bytes(VERSION_FIELDS, [archived])
            with self.subTest(field=field):
                self.assertTrue(validate(blobs))

    def test_missing_corrupt_or_unregistered_archive_is_rejected(self):
        for action in ['missing', 'corrupt', 'extra']:
            blobs, archived, _ = migrated_fixture()
            if action == 'missing':
                blobs.pop(archived['path'])
            elif action == 'corrupt':
                blobs[archived['path']] += b' altered'
            else:
                blobs['texts/versions/unregistered.md'] = b' extra'
            with self.subTest(action=action):
                self.assertTrue(validate(blobs))

    def test_duplicate_version_and_noncontent_addressed_path_are_rejected(self):
        blobs, archived, _ = migrated_fixture()
        blobs[VERSION_MANIFEST] = csv_bytes(VERSION_FIELDS, [archived, archived])
        self.assertTrue(validate(blobs))
        for field in ['path', 'raw_path']:
            blobs, archived, _ = migrated_fixture()
            archived[field] = 'texts/versions/arbitrary.md'
            blobs[VERSION_MANIFEST] = csv_bytes(VERSION_FIELDS, [archived])
            with self.subTest(field=field):
                self.assertTrue(validate(blobs))

    def test_new_hashes_cannot_be_substituted_in_old_proof(self):
        blobs, _, current = migrated_fixture()
        row, proof, _, _ = fixture()
        proof.update(origin_sha256=current['sha256'], origin_raw_sha256=current['raw_sha256'])
        blobs['pairs/manifest.csv'] = csv_bytes(PAIR_FIELDS, [row | dict(provenance=json.dumps(proof))])
        self.assertTrue(validate(blobs))

    def test_pair_inherits_current_split_even_when_history_exists(self):
        blobs, _, _ = migrated_fixture()
        row, proof, _, _ = fixture()
        row['split'] = 'confirmation'
        blobs['pairs/manifest.csv'] = csv_bytes(PAIR_FIELDS, [row | dict(provenance=json.dumps(proof))])
        self.assertTrue(validate(blobs))

    def test_history_can_be_registered_before_current_bytes_change(self):
        blobs, archived, current = migrated_fixture()
        old = {k: archived[k] for k in FIELDS}
        old.update(path=current['path'], raw_path=current['raw_path'])
        for p in ['path', 'raw_path']:
            blobs[old[p]] = blobs[archived[p]]
        blobs['manifest.csv'] = csv_bytes(FIELDS, [old])
        self.assertEqual(validate(blobs), [])

    def test_empty_or_wrong_schema_history_is_rejected(self):
        blobs, archived, _ = migrated_fixture()
        for table in [csv_bytes(FIELDS, [{k: archived[k] for k in FIELDS}]),
                      csv_bytes(VERSION_FIELDS, [archived | dict(license='')])]:
            with self.subTest(table=table):
                self.assertTrue(validate(blobs | {VERSION_MANIFEST: table}))

    def test_raw_and_norm_versions_are_checked_independently(self):
        blobs, archived, _ = migrated_fixture()
        normalized = 'Отдельная нормализованная версия исходника.'
        archived.update(sha256=sha(normalized), path=f'texts/versions/{sha(normalized)}.md')
        blobs[archived['path']] = normalized.encode()
        blobs[VERSION_MANIFEST] = csv_bytes(VERSION_FIELDS, [archived])
        row, proof, _, _ = fixture()
        proof['origin_sha256'] = archived['sha256']
        blobs['pairs/manifest.csv'] = csv_bytes(PAIR_FIELDS, [row | dict(provenance=json.dumps(proof))])
        self.assertEqual(validate(blobs), [])
        for p in ['path', 'raw_path']:
            changed = blobs | {archived[p]: blobs[archived[p]] + b' changed'}
            with self.subTest(version=p):
                self.assertTrue(validate(changed))


if __name__ == '__main__':
    unittest.main()
