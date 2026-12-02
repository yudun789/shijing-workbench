import copy,json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_project_layout_rules import fixture
from production_service import ProductionService
from production_asset_imports import AssetImports,filename,CHUNK
from atomic_json import write

class AssetImportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'核验记录',prefix='asset-import-test-');self.root=Path(self.temp.name)
        self.service=ProductionService(SimpleNamespace(),SimpleNamespace(),SimpleNamespace(),self.root);d=fixture();d['lessons'][0]['assets']={};d['lessons'][0]['sync_confirmed']=True
        self.d=self.service.store.save(d,'fixture');self.manager=AssetImports(self.service)
    def tearDown(self):
        if self.service.worker:self.service.worker.join(3)
        self.temp.cleanup()
    def start(self,role='script',files=None):return self.manager.start({'project_id':'abc','lesson_id':'lesson','role':role,'files':files or [{'name':'文稿.txt','size':6}]})['upload_id']
    def test_single_file_is_not_associated_until_all_bytes_arrive(self):
        token=self.start();before=self.service.store.load('abc');self.manager.chunk(token,0,0,b'abc')
        self.assertEqual(self.service.store.load('abc'),before)
        with self.assertRaisesRegex(ValueError,'完整'):self.manager.finish(token)
        self.manager.chunk(token,0,3,b'def');self.assertTrue(self.manager.finish(token)['associated']);d=self.service.store.load('abc');a=d['lessons'][0]['assets']['script']
        self.assertEqual(Path(a['path']).read_bytes(),b'abcdef');self.assertTrue(a['imported_locally']);self.assertEqual(d['shared'],before['shared'])
        rev=d['revision'];self.manager.finish(token);self.assertEqual(self.service.store.load('abc')['revision'],rev)
    def test_duplicate_chunk_is_idempotent_but_wrong_offset_and_data_rejected(self):
        t=self.start();self.manager.chunk(t,0,0,b'abc');self.assertTrue(self.manager.chunk(t,0,0,b'abc')['reused'])
        with self.assertRaises(ValueError):self.manager.chunk(t,0,0,b'xyz')
        with self.assertRaises(ValueError):self.manager.chunk(t,0,4,b'e')
        self.assertEqual(self.manager.status(t)['offsets'],[3])
    def test_cancel_removes_only_own_partial_data_and_keeps_project(self):
        t=self.start();before=self.service.store.load('abc');self.manager.chunk(t,0,0,b'abc');self.assertTrue(self.manager.cancel(t)['cancelled']);self.assertEqual(self.service.store.load('abc'),before)
        directory,state=self.manager.session(t);self.assertFalse((directory/'0.part').exists())
        with self.assertRaisesRegex(ValueError,'取消'):self.manager.finish(t)
    def test_library_keeps_subfolders_and_associates_directory(self):
        t=self.start('library',[{'name':'课件/图片一.png','size':3},{'name':'课件/子目录/图片二.jpg','size':4}]);self.manager.chunk(t,0,0,b'png');self.manager.chunk(t,1,0,b'jpeg');self.manager.finish(t)
        a=self.service.store.load('abc')['lessons'][0]['assets']['library'];self.assertTrue(a['is_directory']);self.assertEqual((Path(a['path'])/'课件/子目录/图片二.jpg').read_bytes(),b'jpeg')
    def test_both_libraries_append_mixed_files_without_replacing_previous_batches(self):
        from production_asset_management import catalog
        from production_libraries import files

        for role in ('library','shared_library'):
            first=self.start(role,[{'name':'参考/题图.psd','size':3},{'name':'参考/实拍.MOV','size':3}])
            second=self.start(role,[{'name':'说明','size':3}])
            for token,index in ((first,0),(first,1),(second,0)):
                self.manager.chunk(token,index,0,b'abc')
            self.assertTrue(self.manager.finish(first)['associated'])
            self.assertTrue(self.manager.finish(second)['associated'])
            project=self.service.store.load('abc')
            scope='lesson' if role=='library' else None
            library=project['lessons'][0]['assets'][role] if scope else project['shared'][role]
            self.assertEqual({path.name for path in files(library)},{'题图.psd','实拍.MOV','说明'})
            self.assertEqual(library['file_count'],3)
            rows=catalog(project,scope)[role]
            self.assertEqual([row['status'] for row in rows],['active','active'])
            action={'action':'manage_asset','project_id':'abc','lesson_id':scope,'role':role,'asset_id':rows[0]['id']}
            self.service.action({**action,'operation':'remove','expected_revision':project['revision']})
            updated=self.service.store.load('abc')
            self.assertEqual({row['status'] for row in catalog(updated,scope)[role]},{'active','archived'})
            self.assertTrue(self.manager.finish(first)['associated'])
            self.service.action({**action,'operation':'use','expected_revision':updated['revision']})
            self.assertEqual([row['status'] for row in catalog(self.service.store.load('abc'),scope)[role]],['active','active'])
    def test_wrong_type_empty_or_many_files_never_mutate_project(self):
        before=self.service.store.load('abc')
        for files in ([{'name':'run.exe','size':2}],[{'name':'test.txt','size':0}],[{'name':'a.txt','size':1},{'name':'b.txt','size':1}]):
            with self.subTest(files=files),self.assertRaises(ValueError):self.start(files=files)
        self.assertEqual(self.service.store.load('abc'),before)
    def test_path_traversal_reserved_names_and_duplicate_names_are_rejected(self):
        for name in ('../a.txt','/a.txt','C:/a.txt','a\\b.txt','a/../b.txt','a//b.txt','CON.txt','a.txt '):
            with self.subTest(name=name),self.assertRaises(ValueError):filename(name)
        with self.assertRaisesRegex(ValueError,'重名'):self.start('library',[{'name':'a.png','size':1},{'name':'A.PNG','size':1}])
    def test_locked_target_and_concurrent_asset_changes_are_not_overwritten(self):
        t=self.start();self.manager.chunk(t,0,0,b'abcdef');self.service.store.mutate('abc','manual',lambda d:d['lessons'][0]['assets'].update(script={'path':'user-new-file'}))
        with self.assertRaisesRegex(ValueError,'其他位置修改'):self.manager.finish(t)
        self.service.store.mutate('abc','lock',lambda d:d['lessons'][0]['scenes'][0].update(locked=True))
        with self.assertRaisesRegex(ValueError,'锁定'):self.start()
        self.assertTrue(self.manager.cancel(t)['cancelled'])
    def test_restart_resumes_local_session_without_restarting_project(self):
        t=self.start();self.manager.chunk(t,0,0,b'abc');other=AssetImports(self.service);self.assertEqual(other.status(t)['offsets'],[3]);other.chunk(t,0,3,b'def');self.assertTrue(other.finish(t)['associated'])
    def test_browser_can_retry_start_and_finish_with_the_same_upload_id(self):
        payload={'project_id':'abc','lesson_id':'lesson','role':'main_video','upload_id':'a'*32,
                 'files':[{'name':'Camera.MP4','size':6}]}
        first=self.manager.start(payload)
        self.assertEqual((first['status'],first['offsets']),('receiving',[0]))
        self.manager.chunk(first['upload_id'],0,0,b'abc')
        new_service=AssetImports(self.service)
        resumed=new_service.start(payload)
        self.assertEqual((resumed['upload_id'],resumed['offsets']),(first['upload_id'],[3]))
        with self.assertRaisesRegex(ValueError,'不一致'):
            new_service.start({**payload,'files':[{'name':'Other.MP4','size':6}]})
        new_service.chunk(resumed['upload_id'],0,3,b'def')
        new_service.finish(resumed['upload_id'])
        self.assertEqual(new_service.start(payload)['status'],'done')
        self.assertTrue(new_service.finish(resumed['upload_id'])['associated'])
    def test_manifest_cannot_redirect_cancel_to_other_project_files(self):
        t=self.start();directory,state=self.manager.session(t);state['destination']=str(self.root/'abc');write(directory/'session.json',state)
        with self.assertRaisesRegex(ValueError,'目录校验'):self.manager.cancel(t)
    def test_disk_space_check_and_chunk_memory_limit(self):
        with patch('production_asset_imports.shutil.disk_usage',return_value=SimpleNamespace(free=1)),self.assertRaisesRegex(ValueError,'空间不足'):self.start()
        t=self.start()
        with self.assertRaisesRegex(ValueError,'过大'):self.manager.chunk(t,0,0,b'x'*(CHUNK+1))
