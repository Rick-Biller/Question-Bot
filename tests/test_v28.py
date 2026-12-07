"""Full post reset, cleanup retry, compact menu, and progress regressions."""
import ast, types, unittest, tempfile, logging
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import AsyncMock
import core, presentation, test_mobile
from test_v16 import send
NOW=datetime(2026,12,7,12,tzinfo=timezone.utc)

class ResetHistory(unittest.TestCase):
    def test_previously_recycled_history_can_be_reset(self):
        s=core.fresh();q=send(s);q['used']=False
        self.assertIn(str(q['id']),core.reset_candidates(s)[0]);core.reset_questions(s)
        self.assertFalse(s['posts']);self.assertEqual(set(s['reset_cleanup']),{'1'})
    def test_multiple_occurrences_reset_and_progress_zero(self):
        s=core.fresh();core.start(s,30,NOW);q=send(s,1,True);q['used']=False
        p=dict(s['posts']['1']);core.commit_post(s,p,2)
        core.reset_questions(s,[q['id']]);self.assertFalse(s['posts']);self.assertEqual(set(s['reset_cleanup']),{'1','2'});self.assertEqual(core.progress(s,9)['posted'],0);self.assertEqual(s['schedule']['counts'],{});self.assertEqual(s['schedule']['remaining'],28)
    def test_only_selected_collections_and_replies_removed(self):
        s=core.fresh();q1=send(s,1);send(s,2)
        for uid in (9,10):
            s['consent'][str(uid)]=True
            for pid in (1,2):
                core.add_reply(s,uid*100+pid,pid,uid,123);core.bookmark(s,uid,pid,'favorite');core.skip_event(s,pid,uid,'uncomfortable')
        core.reset_questions(s,[q1['id']]);self.assertEqual({r['post'] for r in s['replies'].values()},{'2'});self.assertEqual({e['post'] for e in s['skip_events']},{'2'});self.assertTrue(all({r['post'] for r in rows.values()}=={'2'} for rows in s['collections'].values()));self.assertEqual(set(s['consent']),{'9','10'})
    def test_reset_replacement_preserves_other_post_closed_state(self):
        s=core.fresh();send(s,1);core.request_replacement(s,1,9,123,{9,10});q2=send(s,2,original='1');core.reset_questions(s,[q2['id']]);self.assertTrue(s['posts']['1']['replaced_by']);self.assertTrue(s['posts']['1']['replacement_removed']);self.assertEqual(core.request_replacement(s,1,9,123,{9,10}),'replaced')
    def test_migration_adds_cleanup_without_resetting_existing_data(self):
        s=core.fresh();send(s);s.pop('reset_cleanup');core.migrate(s);self.assertIn('1',s['posts']);self.assertEqual(s['reset_cleanup'],{})
    def test_progress_report_is_formatted_and_honest(self):
        s=core.fresh();send(s);text=presentation.progress_text(core.progress(s,9),s);self.assertIn('📊 Your Progress',text);self.assertIn('1 of 365',text);self.assertIn('Not tracked: **1**',text);self.assertIn('▱',text);self.assertNotIn('Both answered',text);core.reset_questions(s);self.assertIn('0 of 365',presentation.progress_text(core.progress(s,9),s))

class Cleanup(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s=core.fresh();send(self.s);core.reset_questions(self.s);self.msg=types.SimpleNamespace(author=types.SimpleNamespace(id=99),delete=AsyncMock());self.ch=types.SimpleNamespace(fetch_message=AsyncMock(return_value=self.msg));self.persist=AsyncMock();self.clock=NOW
        class NotFound(Exception):pass
        self.NotFound=NotFound
        self.env={'s':self.s,'now':lambda:self.clock,'datetime':datetime,'timedelta':timedelta,'channel':AsyncMock(return_value=self.ch),'client':types.SimpleNamespace(user=types.SimpleNamespace(id=99)),'discord':types.SimpleNamespace(NotFound=NotFound),'persist':self.persist,'view_refresh_queue':{'1':None},'logging':types.SimpleNamespace(exception=lambda *a:None)}
        node=next(n for n in ast.parse((Path(__file__).resolve().parents[1]/'bot.py').read_text()).body if isinstance(n,ast.AsyncFunctionDef) and n.name=='cleanup_reset_post');exec(compile(ast.Module(body=[node],type_ignores=[]),'bot.py','exec'),self.env);self.clean=self.env['cleanup_reset_post']
    async def test_delete_bot_message_and_clear_queue(self):
        await self.clean();self.msg.delete.assert_awaited_once();self.ch.fetch_message.assert_awaited_once_with(1);self.assertFalse(self.s['reset_cleanup']);self.assertFalse(self.env['view_refresh_queue']);self.persist.assert_awaited_once()
    async def test_already_deleted_is_success(self):
        self.ch.fetch_message.side_effect=self.NotFound();await self.clean();self.assertFalse(self.s['reset_cleanup']);self.msg.delete.assert_not_awaited()
    async def test_never_delete_participant_message(self):
        self.msg.author.id=9;await self.clean();self.msg.delete.assert_not_awaited();self.assertEqual(self.s['reset_cleanup']['1']['attempts'],1)
    async def test_failure_backoff_and_retry(self):
        self.msg.delete.side_effect=RuntimeError('network');await self.clean();self.assertIn('1',self.s['reset_cleanup']);self.assertEqual(self.s['reset_cleanup']['1']['attempts'],1);await self.clean();self.assertEqual(self.msg.delete.await_count,1);self.clock+=timedelta(minutes=2);self.msg.delete.side_effect=None;await self.clean();self.assertFalse(self.s['reset_cleanup'])
    async def test_queue_persists_in_database(self):
        with tempfile.TemporaryDirectory() as d:
            store=core.Store(d+'/state.db');store.state=self.s;store.save();store.close();store=core.Store(d+'/state.db');self.assertIn('1',store.state['reset_cleanup']);self.assertFalse(store.state['posts']);store.close()

class MenuStyle(unittest.IsolatedAsyncioTestCase):
    async def test_compact_home_color_and_emoji(self):
        f=test_mobile.MobileTests();f.setUp();m=test_mobile.mobile;v=m.home_view(f.i);items={x.label:x for x in v.children};self.assertEqual(set(items),{'My Questions','My Saved Items','My Progress','Home','Close','Privacy'});self.assertEqual(items['My Questions'].emoji,'💬');self.assertEqual(items['My Saved Items'].emoji,'🔖');self.assertNotEqual(items['My Questions'].style,items['My Saved Items'].style);self.assertEqual(items['Close'].style,m.discord.ButtonStyle.danger)
    async def test_reset_confirmation_warns_about_deletion(self):
        f=test_mobile.MobileTests();f.setUp();q=send(f.s);await test_mobile.mobile.reset_confirm(f.i,{str(q['id'])});self.assertIn('permanently clears',f.i.screen['content']);self.assertIn('participant messages remain',f.i.screen['content']);f.b.execute.assert_not_called()
