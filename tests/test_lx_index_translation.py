"""Index adapter translation regressions with synthetic/dictionary examples."""
import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('lx_index_test_helper',
    ROOT/'engine/source/ballontranslator/utils/lx_index_translation.py')
index=importlib.util.module_from_spec(spec);spec.loader.exec_module(index)


class IndexPromptTests(unittest.TestCase):
    def test_explicit_source_and_target_with_limited_literal_glossary(self):
        prompt=index._prompt(['DIREITA!', 'ESQUERDA!'],'pt',structured=True)
        self.assertIn('Portuguese, pt',prompt)
        self.assertIn('Vietnamese, vi',prompt)
        self.assertIn('DIREITA!→PHẢI!',prompt)
        self.assertIn('ESQUERDA!→TRÁI!',prompt)
        self.assertIn('{"0": "DIREITA!", "1": "ESQUERDA!"}',prompt)
        self.assertIn('JSON',prompt)
        self.assertIsNone(index.literal_direction('partido de direita','pt'))
        self.assertIsNone(index.literal_direction('direita','pt'))
        self.assertIsNone(index.literal_direction('DIREITA!','auto'))
        self.assertIsNone(index.literal_direction('DIREITA!','es'))
        self.assertEqual(index.literal_direction('Para a esquerda!','pt'),'Sang trái!')
        self.assertNotIn('术语',index._prompt(['partido de direita'],'pt',structured=False))

    def test_singleton_preserves_provider_and_uses_real_literal_response(self):
        for model in index.MODEL_IDS:
            with self.subTest(model=model), patch.object(index,'request_index',
                    return_value='PHẢI!') as call:
                self.assertEqual(index.translate_index(['DIREITA!'],model,'pt'),['PHẢI!'])
                self.assertEqual(call.call_args.args[1],model)
                self.assertEqual(call.call_count,1)
                self.assertIn('DIREITA!→PHẢI!', call.call_args.args[0])

    def test_successful_wrong_literal_is_local_terminology_correction_only(self):
        with patch.object(index,'request_index',return_value='ĐÁNH!') as call:
            # A generic selected model may infer a nonexistent action. Exact
            # scoped glossary normalization corrects it after HTTP success.
            self.assertEqual(index.translate_index(['DIREITA!'],index.MODEL_IDS[0],'pt'),
                             ['PHẢI!'])
            self.assertEqual(call.call_count,1)
            self.assertEqual(index.translate_index(['partido de direita'],index.MODEL_IDS[0],'pt'),
                             ['ĐÁNH!'])
        with patch.object(index,'request_index',side_effect=OSError('network unavailable')) as call:
            with self.assertRaises(OSError):
                index.translate_index(['DIREITA!'],index.MODEL_IDS[0],'pt')
            self.assertEqual(call.call_count,1)

    def test_auto_echo_retries_same_model_with_precise_source_evidence(self):
        model=index.MODEL_IDS[0]
        with patch.object(index,'request_index',side_effect=['DIREITA!','PHẢI!']) as call:
            self.assertEqual(index.translate_selected_index('DIREITA!',model,'auto'),'PHẢI!')
            self.assertEqual(call.call_count,2)
            self.assertIn('Portuguese, pt',call.call_args.args[0])
            self.assertTrue(all(c.args[1]==model for c in call.call_args_list))
        with patch.object(index,'request_index',side_effect=['HELLO!','XIN CHÀO!']) as call:
            self.assertEqual(index.translate_selected_index('HELLO!',model,'auto'),'XIN CHÀO!')
            self.assertNotIn('Portuguese, pt',call.call_args.args[0])
        with patch.object(index,'request_index',side_effect=['DIREITA!',OSError('network')]):
            with self.assertRaises(OSError):
                index.translate_selected_index('DIREITA!',model,'auto')

    def test_strict_json_key_identity_and_no_duplicate_or_empty_entries(self):
        self.assertEqual(index.parse_index_batch('{"1":"trái","0":"phải"}',2),['phải','trái'])
        for value in ['{"0":"phải","0":"trái"}',
                      '{"0":"phải","1":"trái","2":"thừa"}',
                      '{"0":"phải"}','{"0":null,"1":"trái"}',
                      '{"0":"","1":"trái"}','[{"id":0,"text":"phải"}]']:
            with self.subTest(value=value),self.assertRaises(ValueError):
                index.parse_index_batch(value,2)

    def test_batch_retries_same_model_only_after_invalid_structure(self):
        model=index.MODEL_IDS[1]
        with patch.object(index,'request_index',side_effect=['{"0":"phải"}','PHẢI!','TRÁI!']) as call:
            self.assertEqual(index.translate_index(['DIREITA!','ESQUERDA!'],model,'pt'),['PHẢI!','TRÁI!'])
            self.assertEqual(call.call_count,3)
            self.assertTrue(all(c.args[1]==model for c in call.call_args_list))
        with patch.object(index,'request_index',side_effect=OSError('network unavailable')) as call:
            with self.assertRaises(OSError):
                index.translate_index(['DIREITA!','ESQUERDA!'],model,'pt')
            self.assertEqual(call.call_count,1)

    def test_user_glossary_and_unknown_source_not_overridden(self):
        glossary='direita → Tên nhân vật'
        with patch.object(index,'request_index',return_value='TÊN NHÂN VẬT!') as call:
            answer=index.translate_selected_index('DIREITA!',index.MODEL_IDS[2],'pt',glossary)
            self.assertEqual(answer,'TÊN NHÂN VẬT!')
            self.assertIn(glossary,call.call_args.args[0])
            self.assertNotIn('DIREITA!→PHẢI!',call.call_args.args[0])
            self.assertEqual(index.translate_selected_index('DIREITA!',index.MODEL_IDS[2],'auto'),
                             'TÊN NHÂN VẬT!')

    def test_scalar_bracketed_dialogue_is_not_confused_with_json(self):
        with patch.object(index,'request_index',return_value='[NHIỆM VỤ MỚI]'):
            self.assertEqual(index.translate_selected_index('[NEW MISSION]',index.MODEL_IDS[0],'en'),
                             '[NHIỆM VỤ MỚI]')
        with patch.object(index,'request_index',return_value='{"translation":"test"}'):
            with self.assertRaises(ValueError):
                index.translate_selected_index('test',index.MODEL_IDS[0],'en')

    def test_incomplete_remote_response_is_not_a_success(self):
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):return False
            def read(self,limit):
                return json.dumps({'choices':[{'finish_reason':'length',
                    'message':{'content':'PHẢ'}}]}).encode()
        with patch.object(index.urllib.request,'urlopen',return_value=Response()):
            with self.assertRaises(ValueError):
                index.translate_selected_index('DIREITA!',index.MODEL_IDS[0],'pt')

    def test_request_exact_model_and_public_endpoint(self):
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):return False
            def read(self,limit):
                self.limit=limit
                return json.dumps({'choices':[{'message':{'content':'PHẢI!'}}]}).encode()
        with patch.object(index.urllib.request,'urlopen',return_value=Response()) as call:
            for model in index.MODEL_IDS:
                self.assertEqual(index.request_index('benign test',model),'PHẢI!')
                req=call.call_args.args[0]
                body=json.loads(req.data)
                self.assertEqual(req.full_url,index.API)
                self.assertEqual(body['model'],model)
                self.assertEqual(body['temperature'],0)
                self.assertEqual(body['chat_template_kwargs'],{'enable_thinking':False})
                self.assertNotIn('Authorization',req.headers)

    def test_registered_adapter_batches_and_passes_language_and_model(self):
        # Use the real adapter registration with a lightweight stub base;
        # importing the whole UI/Qt runtime is unnecessary for this unit test.
        name='lx_adapter_test'
        package=types.ModuleType(name);package.__path__=[]
        base=types.ModuleType(name+'.base')
        class BaseTranslator: pass
        base.BaseTranslator=BaseTranslator
        base.register_translator=lambda label: lambda cls: cls
        parent=types.ModuleType('ballontranslator')
        parent.__path__=[]
        utils=types.ModuleType('ballontranslator.utils')
        utils.__path__=[]
        module_name=name+'.trans_lx_index'
        adapter_spec=importlib.util.spec_from_file_location(module_name,
            ROOT/'engine/source/ballontranslator/modules/translators/trans_lx_index.py')
        adapter=importlib.util.module_from_spec(adapter_spec)
        glossary_spec=importlib.util.spec_from_file_location('series_glossary_fixture',
            ROOT/'engine/source/ballontranslator/utils/lx_series_dictionary.py')
        glossary=importlib.util.module_from_spec(glossary_spec);glossary_spec.loader.exec_module(glossary)
        with patch.dict(sys.modules,{name:package,name+'.base':base,
                'ballontranslator':parent,'ballontranslator.utils':utils,
                'ballontranslator.utils.lx_index_translation':index,
                'ballontranslator.utils.lx_series_dictionary':glossary}):
            adapter_spec.loader.exec_module(adapter)
            for model_cls,model in zip(
                    (adapter.LXIndex2B,adapter.LXIndex9B,adapter.LXIndex35B),index.MODEL_IDS):
                translator=model_cls();translator.lang_map={};translator.lang_source='Português'
                translator._setup_translator()
                with patch.object(adapter,'translate_index',side_effect=lambda texts,*args:list(texts)) as call:
                    self.assertEqual(translator._translate(['test']*9),['test']*9)
                    self.assertEqual([len(c.args[0]) for c in call.call_args_list],[8,1])
                    self.assertTrue(all(c.args[1:]==(model,'pt','') for c in call.call_args_list))

if __name__=='__main__':
    unittest.main()
