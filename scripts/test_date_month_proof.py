from copy import deepcopy
import json
from pathlib import Path
import unittest

from check_commit import FIELDS,PAIR_FIELDS,validate
from date_pair_proof import MONTH_VERSION,validate_date_pair
from date_model_review import TEMPLATE,PREFIX,sha
from test_date_pair_proof import fixture
from test_date_model_review import model_fixture
from test_check_commit import csv_bytes


def month_fixture(*,model=False,month_name='мае'):
    row,proof,origins,blobs=fixture();template=(Path(__file__).parent/'prompts/date-semantic-v2.txt').read_bytes()
    if model:row,proof,_,_,_,blobs=model_fixture(template)
    phrase=f'в {month_name} 2018 года'
    origin=origins['example'];raw=blobs[origin['raw_path']].decode().replace('в 2018 году',phrase)
    for key in ['path','raw_path']:blobs[origin[key]]=raw.encode()
    origin.update(sha256=sha(raw),raw_sha256=sha(raw))
    start,end=raw.index('Команда'),raw.index('\n\nПродолжение.');better=raw[start:end]+'\n';worse='Команда создала сервис.\n'
    for side,text in [('better',better),('worse',worse)]:
        for suffix in ['','_raw']:
            old=row[side+suffix+'_path'];new=old.replace('date-adjunct-v1',MONTH_VERSION)
            blobs.pop(old);blobs[new]=text.encode();row[side+suffix+'_path']=new;row[side+suffix+'_sha256']=sha(text)
    date_start=better.index(phrase);date_end=date_start+len(phrase)
    proof.update(version=MONTH_VERSION,origin_sha256=sha(raw),origin_raw_sha256=sha(raw),raw_start=start,raw_end=end,
        input_sha256=sha(better),date_span=[date_start,date_end],remove_span=[date_start-1,date_end])
    review=proof['semantic_review']
    if model:
        proof.update(context_start=0,context_end=len(raw));review['origin_context']=[[0,start],[end,len(raw)]]
        payload=dict(original=better,proposal=worse,context_before=raw[:start],context_after=raw[end:])
        review['model_judgment']['actual_prompt_sha256']=sha(PREFIX+template.decode()+'\n\n'+json.dumps(payload,ensure_ascii=False))
    else:review['origin_context']=[[0,len(raw)]]
    return row,proof,origins,blobs


class MonthDateProofTest(unittest.TestCase):
    def test_every_supported_month_passes_the_mechanical_gate(self):
        for name in ['январе','феврале','марте','апреле','мае','июне','июле','августе','сентябре','октябре','ноябре','декабре']:
            for model in [False,True]:
                with self.subTest(month=name,model=model):self.assertEqual(validate_date_pair(*month_fixture(month_name=name,model=model)),[])

    def test_exact_agent_and_model_proof_pass_full_hook(self):
        for model in [False,True]:
            args=month_fixture(model=model);row,proof,origins,blobs=args;before=deepcopy(args)
            self.assertEqual(validate_date_pair(*args),[]);self.assertEqual(args,before)
            row['provenance']=json.dumps(proof,ensure_ascii=False)
            blobs['manifest.csv']=csv_bytes(FIELDS,origins.values());blobs['pairs/manifest.csv']=csv_bytes(PAIR_FIELDS,[row])
            with self.subTest(model=model):self.assertEqual(validate(blobs),[])

    def test_month_and_year_versions_are_not_interchangeable(self):
        for changed in ['version','span','folder']:
            args=month_fixture();row,proof,origins,blobs=args
            if changed=='version':proof['version']='date-adjunct-v1'
            elif changed=='span':proof['date_span'][1]-=1
            else:row['better_path']=row['better_path'].replace(MONTH_VERSION,'date-adjunct-v1')
            with self.subTest(changed=changed):self.assertTrue(validate_date_pair(*args))

    def test_unknown_version_and_nonstring_version_are_rejected_by_hook(self):
        for version in ['date-month-adjunct-v99',None,[]]:
            row,proof,origins,blobs=month_fixture();proof['version']=version
            row['provenance']=json.dumps(proof);blobs['manifest.csv']=csv_bytes(FIELDS,origins.values());blobs['pairs/manifest.csv']=csv_bytes(PAIR_FIELDS,[row])
            with self.subTest(version=version):self.assertTrue(validate(blobs))

    def test_unknown_date_directory_cannot_escape_date_checks(self):
        row,proof,origins,blobs=month_fixture();unknown='date-month-adjunct-v99';proof['version']=unknown
        for side in ['better','worse']:
            for suffix in ['','_raw']:
                old=row[side+suffix+'_path'];new=old.replace(MONTH_VERSION,unknown);blobs[new]=blobs.pop(old);row[side+suffix+'_path']=new
        row['provenance']=json.dumps(proof);blobs['manifest.csv']=csv_bytes(FIELDS,origins.values());blobs['pairs/manifest.csv']=csv_bytes(PAIR_FIELDS,[row])
        self.assertTrue(validate(blobs))

    def test_partial_or_extra_removal_and_model_hold_are_rejected(self):
        for changed in ['partial','extra','hold','response']:
            row,proof,origins,blobs=month_fixture(model=True)
            if changed in {'partial','extra'}:
                text='Команда создала сервис в мае.\n' if changed=='partial' else 'Команда создала.\n'
                blobs[row['worse_raw_path']]=text.encode();row['worse_raw_sha256']=sha(text)
            elif changed=='hold':proof['semantic_review']['decision']='hold'
            else:proof['semantic_review']['model_judgment']['actual_prompt_sha256']='0'*64
            with self.subTest(changed=changed):self.assertTrue(validate_date_pair(row,proof,origins,blobs))


if __name__=='__main__':unittest.main()
