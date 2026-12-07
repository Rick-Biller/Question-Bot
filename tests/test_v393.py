"""Capture races, real SQLite persistence, and archive health diagnostics."""
import ast, asyncio, logging, os, tempfile, types, unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock
from cryptography.fernet import Fernet
import archive, core, test_mobile, test_v31
m=test_mobile.mobile

class ArchiveRecovery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.key=Fernet.generate_key().decode();self.env=patch.dict(os.environ,{'OWNER_ID':' 9 ','ANSWER_ARCHIVE_KEY':self.key});self.env.start();self.addCleanup(self.env.stop)
    def handlers(self,s,persist):
        node=next(n for n in test_mobile.source.body if getattr(n,'name',None)=='Client')
        names={'on_message','on_raw_message_edit','on_raw_message_delete','on_raw_bulk_message_delete'}
        env=dict(s=s,core=core,GUILD=1,PEOPLE={9,10},lock=asyncio.Lock(),persist=persist,discord=types.SimpleNamespace(MessageType=types.SimpleNamespace(default=0,reply=1)),logging=logging)
        exec(compile(ast.Module(body=[n for n in node.body if getattr(n,'name',None) in names],type_ignores=[]),'bot.py','exec'),env);return env
    def msg(self,mid=101,text='l,k',uid=9):
        return types.SimpleNamespace(id=mid,guild=types.SimpleNamespace(id=1),author=types.SimpleNamespace(id=uid,bot=False),channel=types.SimpleNamespace(id=123),content=text,type=0)
    async def test_recovery_first_then_gateway_edit_delete_restart(self):
        f=test_v31.Windows();f.setUp()
        with tempfile.TemporaryDirectory() as tmp:
            path=str(Path(tmp)/'state.sqlite3');db=core.Store(path);db.state=f.s
            self.assertTrue(f.send(101));db.save() # automatic repair wins the indexing race
            async def persist():await asyncio.to_thread(db.save)
            env=self.handlers(db.state,persist)
            await env['on_message'](None,self.msg());self.assertEqual(archive.texts(db.state,101,9)[0][1],'l,k')
            await env['on_raw_message_edit'](None,types.SimpleNamespace(guild_id=1,channel_id=123,message_id=101,data={'content':'l,k 8888888888'}))
            await env['on_message'](None,self.msg()) # duplicate create must not revert latest revision
            await env['on_raw_message_delete'](None,types.SimpleNamespace(guild_id=1,message_id=101));db.close();db=core.Store(path)
            self.assertEqual([v for _,v in archive.texts(db.state,101,9)],['l,k','l,k 8888888888'])
            self.assertEqual(m.archive_status(db.state['answer_archive']['101']),'Edited & Deleted');self.assertFalse(core.personal_replies(db.state,9));self.assertEqual(len(archive.deleted_rows(db.state,9,100)),1)
            self.assertNotIn('l,k 8888888888',db.db.execute('select payload from gtk_state').fetchone()[0]);db.close()
    async def test_missing_key_diagnosed_not_silently_archived(self):
        f=test_v31.Windows();f.setUp();env=self.handlers(f.s,AsyncMock())
        with patch.dict(os.environ,{'ANSWER_ARCHIVE_KEY':''}):
            with self.assertLogs(level='WARNING') as logs:await env['on_message'](None,self.msg())
            self.assertIn('ANSWER_ARCHIVE_KEY missing',' '.join(logs.output));self.assertIn('Disabled',archive.health(f.s));self.assertTrue(f.s['replies']);self.assertFalse(f.s['answer_archive'])
    async def test_key_mismatch_does_not_destroy_history(self):
        f=test_v31.Windows();f.setUp();f.send(101);archive.capture(f.s,101,'Original');old=f.s['answer_archive']['101']['versions'][0]['text']
        with patch.dict(os.environ,{'ANSWER_ARCHIVE_KEY':Fernet.generate_key().decode()}):
            self.assertIn('Key mismatch',archive.health(f.s));self.assertFalse(archive.capture(f.s,101,'new'));self.assertEqual(f.s['answer_archive']['101']['versions'][0]['text'],old)
        self.assertEqual(archive.texts(f.s,101,9)[0][1],'Original')
    async def test_unauthorized_duplicate_not_archived(self):
        f=test_v31.Windows();f.setUp();f.send(101,10);env=self.handlers(f.s,AsyncMock());await env['on_message'](None,self.msg());self.assertFalse(f.s['answer_archive'])
    async def test_owner_menu_missing_key_notice(self):
        f=test_v31.LiveHistory();f.setUp();f.s['settings']['channel']=123
        with patch.dict(os.environ,{'ANSWER_ARCHIVE_KEY':''}):
            await m.owner_answer_detail(f.i,'1234');self.assertIn('ANSWER_ARCHIVE_KEY missing',f.i.screen['content']);await m.personal_answer_detail(f.i,'1234',AsyncMock());self.assertNotIn('ANSWER_ARCHIVE_KEY',f.i.screen['content'])
    async def test_deleted_archive_mutation_without_live_reference(self):
        f=test_v31.Windows();f.setUp();f.send(101);archive.capture(f.s,101,'Original');f.s['replies'].pop('101');self.assertTrue(core.remove_answer(f.s,101));self.assertFalse(core.remove_answer(f.s,101))
