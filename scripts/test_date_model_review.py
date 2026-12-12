from copy import deepcopy
import json
from pathlib import Path
import unittest

import date_model_review as model
from test_date_pair_proof import fixture


def model_fixture(template):
    row,proof,origins,blobs=fixture(); raw=blobs[origins['example']['raw_path']].decode()
    better=blobs[row['better_raw_path']].decode(); worse=blobs[row['worse_raw_path']].decode()
    proof.update(context_start=0,context_end=len(raw))
    start,end=proof['raw_start'],proof['raw_end']
    axes={k:dict(status=v,reason='Synthetic comparison, not a real model call.',
        evidence=[dict(where='original',quote='Команда создала сервис')]) for k,v in model.PASS.items()}
    response=json.dumps(dict(axes=axes),ensure_ascii=False)
    payload=dict(original=better,proposal=worse,context_before=raw[:start],context_after=raw[end:])
    prompt=model.PREFIX+template.decode()+'\n\n'+json.dumps(payload,ensure_ascii=False)
    proof['semantic_review'].update(assessor='model',origin_context=[[0,start],[end,len(raw)]],axes=axes,
        model_judgment=dict(schema='date-semantic-v2',template_sha256=model.TEMPLATE_SHA,model_requested='synthetic-model',
            model_returned=None,cli_version='synthetic-cli',actual_prompt_sha256=model.sha(prompt),response=response,response_sha256=model.sha(response)))
    row['label']='model-semantic-reviewed';blobs[model.TEMPLATE]=template
    return row,proof,raw,better,worse,blobs


class ModelDateReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Same path when installed in corpus/scripts and when prototyped here.
        candidates=[Path(__file__).parent/'prompts/date-semantic-v2.txt',Path.cwd()/'scripts/generate/prompts/date-semantic-v2.txt']
        cls.template=next(p.read_bytes() for p in candidates if p.exists())

    def test_exact_input_output_and_all_five_axes(self):
        args=model_fixture(self.template); before=deepcopy(args)
        model.validate_model_review(*args)
        self.assertEqual(args,before)

    def test_model_review_is_never_an_agent_or_human_gold(self):
        for key,value in [('assessor','agent'),('independent_human_gold',True),('decision','hold'),('scope','whole-source-admission')]:
            args=model_fixture(self.template);args[1]['semantic_review'][key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):model.validate_model_review(*args)
        args=model_fixture(self.template);args[0]['label']='agent-semantic-reviewed'
        with self.assertRaises(ValueError):model.validate_model_review(*args)

    def test_actual_input_includes_both_separate_contexts(self):
        for key in ['context_start','context_end']:
            args=model_fixture(self.template);args[1][key]+=1 if key=='context_start' else -1
            with self.subTest(key=key),self.assertRaises(ValueError):model.validate_model_review(*args)
        args=model_fixture(self.template);args[1]['semantic_review']['origin_context']=[[0,len(args[2])]]
        with self.assertRaises(ValueError):model.validate_model_review(*args)
        args=model_fixture(self.template);args[1]['semantic_review']['origin_context'][0][0]=False
        with self.assertRaises(ValueError):model.validate_model_review(*args)

    def test_context_may_be_empty_but_may_not_overlap_the_fragment(self):
        args=model_fixture(self.template);proof=args[1];review=proof['semantic_review']
        proof.update(context_start=proof['raw_start'],context_end=proof['raw_end']);review['origin_context']=[]
        payload=dict(original=args[3],proposal=args[4],context_before='',context_after='')
        review['model_judgment']['actual_prompt_sha256']=model.sha(model.PREFIX+self.template.decode()+'\n\n'+json.dumps(payload,ensure_ascii=False))
        model.validate_model_review(*args)
        args=model_fixture(self.template);args[1]['context_start']=args[1]['raw_start']+1
        with self.assertRaises(ValueError):model.validate_model_review(*args)
        args=model_fixture(self.template);args[1]['context_end']=args[1]['raw_end']-1
        with self.assertRaises(ValueError):model.validate_model_review(*args)
        args=model_fixture(self.template);args[1]['context_start']=False
        with self.assertRaises(ValueError):model.validate_model_review(*args)

    def test_input_template_prefix_and_response_hash_are_checked(self):
        for key in ['template_sha256','actual_prompt_sha256','response_sha256']:
            args=model_fixture(self.template);args[1]['semantic_review']['model_judgment'][key]='0'*64
            with self.subTest(key=key),self.assertRaises(ValueError):model.validate_model_review(*args)
        args=model_fixture(self.template);args[5][model.TEMPLATE]+=b'changed'
        with self.assertRaises(ValueError):model.validate_model_review(*args)

    def test_no_missing_or_overridden_model_provenance(self):
        for key in ['model_requested','cli_version']:
            args=model_fixture(self.template);args[1]['semantic_review']['model_judgment'][key]=' '
            with self.subTest(key=key),self.assertRaises(ValueError):model.validate_model_review(*args)
        args=model_fixture(self.template);args[1]['semantic_review']['model_judgment']['model_returned']=' '
        with self.assertRaises(ValueError):model.validate_model_review(*args)

    def test_all_axes_must_pass_in_the_actual_response(self):
        for axis in model.PASS:
            args=model_fixture(self.template);review=args[1]['semantic_review'];review['axes'][axis]['status']='uncertain'
            judgment=review['model_judgment'];judgment['response']=json.dumps(dict(axes=review['axes']),ensure_ascii=False)
            judgment['response_sha256']=model.sha(judgment['response'])
            with self.subTest(axis=axis),self.assertRaises(ValueError):model.validate_model_review(*args)

    def test_response_axes_cannot_be_substituted_and_quotes_are_literal(self):
        args=model_fixture(self.template);args[1]['semantic_review']['axes']['precision']['reason']='Changed later'
        with self.assertRaises(ValueError):model.validate_model_review(*args)
        for where,quote in [('origin','Команда'),('original','Never in these texts'),('original',' '),('original','а'*181)]:
            args=model_fixture(self.template);review=args[1]['semantic_review'];review['axes']['context']['evidence']=[dict(where=where,quote=quote)]
            judgment=review['model_judgment'];judgment['response']=json.dumps(dict(axes=review['axes']),ensure_ascii=False);judgment['response_sha256']=model.sha(judgment['response'])
            with self.subTest(where=where,quote=quote),self.assertRaises(ValueError):model.validate_model_review(*args)

    def test_duplicate_response_keys_are_rejected(self):
        args=model_fixture(self.template);judgment=args[1]['semantic_review']['model_judgment']
        judgment['response']=judgment['response'][:-1]+',"axes":{}}';judgment['response_sha256']=model.sha(judgment['response'])
        with self.assertRaises(ValueError):model.validate_model_review(*args)


if __name__=='__main__': unittest.main()
