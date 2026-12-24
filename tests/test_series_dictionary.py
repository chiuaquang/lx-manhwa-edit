import importlib.util,sys,json,io,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from fastapi.testclient import TestClient

ROOT=Path(__file__).resolve().parents[1]
UTILS=ROOT/'engine/source/ballontranslator/utils'
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

dictionary=load('series_dictionary',UTILS/'lx_series_dictionary.py')
index=load('series_index',UTILS/'lx_index_translation.py')
sys.path.insert(0,str(ROOT/'backend'))
from main import app

class SeriesDictionaryTests(unittest.TestCase):
    def test_context_relevance_exact_and_isolation(self):
        a=dictionary.validate_dictionary(json.dumps({'terms':[
            {'source':'Ann','translation':'An','note':'older sister'},
            {'source':'林風','translation':'Lâm Phong','note':'main character'}
        ],'characters':'Lan calls Lin anh.'}))
        b=dictionary.validate_dictionary(json.dumps({'terms':[{'source':'Ann','translation':'Anna'}],'characters':'Other series.'}))
        prompt=dictionary.prompt_for(['Anna and 林風!'],a)
        self.assertIn('Lâm Phong',prompt);self.assertNotIn('older sister',prompt)
        self.assertIn('Lan calls Lin anh.',prompt)
        self.assertNotIn('Other series',prompt)
        self.assertIn('Other series',dictionary.prompt_for(['No names'],b))
        self.assertEqual(dictionary.exact_after_success('Ann!','A!',a),'An!')
        self.assertEqual(dictionary.exact_after_success('Ann!','A!',b),'Anna!')
        self.assertEqual(dictionary.exact_after_success('Ann!','',a),'')
        self.assertEqual(dictionary.exact_after_success('Ann came','An đã đến',a),'An đã đến')
        with patch.object(index,'request_index',return_value='{"0":"Xin chào","1":"Đi thôi"}') as run:
            self.assertEqual(index.translate_index(['Hello','Go'],index.MODEL_IDS[0],'en',prompt),['Xin chào','Đi thôi'])
            self.assertIn('Lâm Phong',run.call_args.args[0]);self.assertIn('Lan calls Lin anh.',run.call_args.args[0])
    def test_google_terms_in_dialogue_respect_boundaries_and_marker_integrity(self):
        d=dictionary.validate_dictionary(json.dumps({'terms':[
            {'source':'Ann','translation':'An'}, {'source':'Ann Lee','translation':'An Lê'},
            {'source':'林風','translation':'Lâm Phong'}]}))
        protected,markers=dictionary.protect_google_terms('Ann Lee, Anna and 林風 met Ann.',d)
        self.assertEqual(len(markers),3)
        self.assertIn('Anna',protected)
        self.assertNotIn('Ann Lee',protected)
        self.assertNotIn('林風',protected)
        tokens=list(markers)
        restored=dictionary.restore_google_terms(f'{tokens[2]} gặp {tokens[0]}, Anna và {tokens[1]}.',markers)
        self.assertEqual(restored,'An gặp An Lê, Anna và Lâm Phong.')
        self.assertIsNone(dictionary.restore_google_terms(f'{tokens[0]} {tokens[0]} {tokens[2]}',markers))
        self.assertIsNone(dictionary.restore_google_terms(tokens[0],markers))
        self.assertEqual(dictionary.protect_google_terms('Anna!',d),('Anna!',{}))

    def test_reject_malformed_duplicates_and_over_limit(self):
        for data in ({'terms':[{'source':'Ann','translation':'An'},{'source':'ann','translation':'Anna'}]},
            {'terms':[{'source':'','translation':'An'}]}, {'characters':'x'*3501}, {'terms':[],'evil':'x'}):
            with self.assertRaises(ValueError):dictionary.validate_dictionary(json.dumps(data))
    def test_whole_page_payload_is_per_job_and_removed_on_next_request(self):
        raw=io.BytesIO();Image.new('RGB',(30,30),'white').save(raw,'PNG')
        images={'image':('page.png',raw.getvalue(),'image/png')}
        data={'terms':[{'source':'Ann','translation':'An','note':'older sister'}],'characters':'Call her chị'}
        seen=[]
        with tempfile.TemporaryDirectory() as t:
            config=Path(t)/'config.json';config.write_text('{}')
            def engine(args,**kwargs):
                env=kwargs['env'];path=env.get('BT_LX_SERIES_DICTIONARY')
                seen.append(json.loads(Path(path).read_text()) if path else None)
                folder=Path(args[args.index('--exec_dirs')+1]);(folder/'result').mkdir()
                Image.new('RGB',(30,30),'white').save(folder/'result/page.png')
                (folder/'imgtrans_pages.json').write_text(json.dumps({'pages':{'page.png':[]}}))
            with patch.dict(os.environ,{'BT_MODE':'engine','BT_TOKEN':'secret','BT_CONFIG':str(config),
                'BT_ROOT':str(ROOT/'engine/source'),'BT_LX_SERIES_DICTIONARY':'/bad/inherited.json'}),patch('main.subprocess.run',side_effect=engine):
                c=TestClient(app);auth={'Authorization':'Bearer secret'}
                for payload in ({'provider':'index-2b','dictionary':json.dumps(data)},{'provider':'google'}):
                    response=c.post('/translate',headers=auth,files=images,data=payload)
                    self.assertEqual(response.status_code,200,response.text[:200])
                response=c.post('/translate',headers=auth,files=images,data={'provider':'ocr-only','editable':'true','dictionary':json.dumps(data)})
                self.assertEqual(response.status_code,400)
        self.assertEqual(seen,[data,None])

if __name__=='__main__':unittest.main()
