"""Encrypted owner-authored revisions, deletion isolation and expiry."""
import ast, asyncio, os, tempfile, types, unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch, AsyncMock
from cryptography.fernet import Fernet
import archive, core, test_mobile, test_v31
m=test_mobile.mobile

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{'OWNER_ID':'9','ANSWER_ARCHIVE_KEY':Fernet.generate_key().decode()});self.env.start();self.addCleanup(self.env.stop)
        f=test_v31.Windows();f.setUp();self.s=f.s;self.s['posts']['100'].update(category='favorites',adult=False);f.send(101);f.send(102,10)
    def test_original_and_edits_encrypted(self):
        self.assertTrue(archive.capture(self.s,101,'What'));self.assertTrue(archive.capture(self.s,101,'What yyyyy',initial=False));self.assertFalse(archive.capture(self.s,101,'What yyyyy',initial=False));self.assertEqual([t for _,t in archive.texts(self.s,101,9)],['What','What yyyyy']);self.assertNotIn('What yyyyy',str(self.s));self.assertEqual(archive.texts(self.s,101,10),[])
    def test_other_participant_not_archived_even_if_shared(self):
        self.s['share']['10']=True;self.assertFalse(archive.capture(self.s,102,'Other answer'));self.assertFalse(self.s['answer_archive'])
    def test_owner_archive_category_neutral(self):
        self.s['posts']['100']['category']='intimacy';self.assertTrue(archive.capture(self.s,101,'Text'));self.s['posts']['100'].update(category='favorites',adult=True);self.assertTrue(archive.capture(self.s,101,'New text',initial=False))
    def test_delete_keeps_owner_history_only(self):
        archive.capture(self.s,101,'What');core.remove_answer(self.s,101);self.assertEqual(core.personal_replies(self.s,9),[]);self.assertEqual(len(archive.deleted_rows(self.s,9,100)),1);self.assertEqual(archive.deleted_rows(self.s,10,100),[]);self.assertEqual(archive.texts(self.s,101,9)[0][1],'What');self.assertFalse(archive.capture(self.s,101,'Later'))
    def test_expiry_and_no_backfill(self):
        self.assertFalse(archive.capture(self.s,101,'New',initial=False));at=archive.clock();archive.capture(self.s,101,'Old',at);self.assertIsNone(archive.record(self.s,101,9,at+timedelta(days=31)));self.assertTrue(archive.prune(self.s,at+timedelta(days=31)));self.assertFalse(self.s['answer_archive'])
    def test_reset_and_clear_purge(self):
        archive.capture(self.s,101,'One');core.remove_answer(self.s,101);core.reset_questions(self.s,[self.s['posts']['100']['qid']]);self.assertFalse(self.s['answer_archive'])
        f=test_v31.Windows();f.setUp();f.s['posts']['100'].update(category='favorites',adult=False);f.send(101);archive.capture(f.s,101,'Two');core.revoke(f.s,9);self.assertFalse(f.s['answer_archive'])
    def test_key_absent_no_archive(self):
        with patch.dict(os.environ,{'ANSWER_ARCHIVE_KEY':''}):self.assertFalse(archive.capture(self.s,101,'No archive'))
    def test_version_limit(self):
        for n in range(25):archive.capture(self.s,101,str(n))
        text=[t for _,t in archive.texts(self.s,101,9)];self.assertEqual(len(text),20);self.assertEqual(text[0],'0');self.assertEqual(text[-1],'24');self.assertEqual(self.s['answer_archive']['101']['omitted'],5)
    def test_database_restart(self):
        archive.capture(self.s,101,'Secret own answer');core.remove_answer(self.s,101)
        with tempfile.TemporaryDirectory() as d:
            path=str(Path(d)/'test.sqlite3');store=core.Store(path);store.state=self.s;store.save();raw=store.db.execute('select payload from gtk_state').fetchone()[0];self.assertNotIn('Secret own answer',raw);store.close();store=core.Store(path);self.assertEqual(archive.texts(store.state,101,9)[0][1],'Secret own answer');store.close()

class ArchiveUI(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{'OWNER_ID':'9','ANSWER_ARCHIVE_KEY':Fernet.generate_key().decode()});self.env.start();self.addCleanup(self.env.stop)
        f=test_v31.LiveHistory();f.setUp();self.f=f;self.s=f.s;self.s['settings']['channel']=123
    async def test_owner_deleted_and_edit_history_ui(self):
        archive.capture(self.s,1235,'What');archive.capture(self.s,1235,'What yyyyy',initial=False);core.remove_answer(self.s,1235)
        await m.owner_answer_detail(self.f.i,'1234');screen=self.f.i.screen;self.assertIn('Edits:\nWhat',screen['content']);self.assertIn('Last message: What yyyyy',screen['content']);self.assertIn('Status: Edited & Deleted',screen['content']);self.assertNotIn('Open reply 1',[x.label for x in screen['view'].children]);await next(x for x in screen['view'].children if x.label=='History 1 (2)').callback(self.f.i);self.assertIn('Version 1/2',self.f.i.screen['content']);await next(x for x in self.f.i.screen['view'].children if x.label=='Next').callback(self.f.i);self.assertIn('What yyyyy',self.f.i.screen['content']);await m.personal_answer_detail(self.f.i,'1234',AsyncMock());self.assertNotIn('What yyyyy',self.f.i.screen['content'])
    async def test_raw_edit_and_delete_handlers(self):
        archive.capture(self.s,1235,'Original');node=next(x for x in test_mobile.source.body if getattr(x,'name',None)=='Client');names={'on_raw_message_edit','on_raw_message_delete'};env=dict(s=self.s,core=core,GUILD=1,lock=asyncio.Lock(),persist=AsyncMock());exec(compile(ast.Module(body=[x for x in node.body if getattr(x,'name',None) in names],type_ignores=[]),'bot.py','exec'),env)
        await env['on_raw_message_edit'](None,types.SimpleNamespace(guild_id=1,channel_id=123,message_id=1235,data={'content':'New'}));await env['on_raw_message_delete'](None,types.SimpleNamespace(guild_id=1,message_id=1235));self.assertEqual([t for _,t in archive.texts(self.s,1235,9)],['Original','New']);self.assertNotIn('1235',self.s['replies']);self.assertTrue(self.s['answer_archive']['1235']['deleted']);self.assertEqual(env['persist'].await_count,2)
