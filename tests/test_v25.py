"""v2.5 regressions: immediate scheduling, explicit ping testing, mobile groups and labels."""
import asyncio, logging, tempfile, types, unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
from copy import deepcopy
import core, presentation
import test_mobile
from test_mobile import mobile
import test_v23

NOW=datetime(2026,12,7,15,30,tzinfo=timezone.utc)

def commit(s,mid):
    q=core.choose(s,scheduled=True)
    core.commit_post(s,{'qid':q['id'],'question':q['question'],'category':q['category'],'scheduled':True,'per_day':s['settings']['per_day'],'channel':'123'},mid)

class Scheduling(unittest.TestCase):
    def test_start_now_counts_first_day_then_waits(self):
        s=core.fresh();core.start(s,30,NOW,immediate=True)
        self.assertTrue(core.due_now(s,NOW));self.assertEqual(s['schedule']['due'],'2026-12-07')
        commit(s,1);self.assertEqual(s['schedule']['remaining'],29);self.assertEqual(s['schedule']['due'],'2026-12-08');self.assertNotIn('start_now',s['schedule']);self.assertFalse(core.due_now(s,NOW));self.assertTrue(core.due_now(s,NOW+timedelta(days=1)))
    def test_start_later_waits_until_configured_time(self):
        s=core.fresh();core.start(s,30,NOW);self.assertEqual(s['schedule']['due'],'2026-12-08');self.assertFalse(core.due_now(s,NOW));self.assertEqual(s['schedule']['remaining'],30)
    def test_now_before_daily_time_and_batch(self):
        s=core.fresh();s['settings'].update(time='20:00',per_day=2)
        core.start(s,1,NOW,immediate=True);self.assertTrue(core.due_now(s,NOW));commit(s,1);self.assertTrue(core.due_now(s,NOW));commit(s,2);self.assertEqual(s['schedule']['status'],'completed');self.assertNotIn('start_now',s['schedule']);self.assertFalse(core.due_now(s,NOW))
    def test_immediate_schedule_persists_and_pause_stops_delivery(self):
        with tempfile.TemporaryDirectory() as d:
            path=d+'/state.db';a=core.Store(path);core.start(a.state,15,NOW,immediate=True);a.save();a.close();b=core.Store(path);self.assertTrue(core.due_now(b.state,NOW));b.state['schedule']['status']='paused';self.assertFalse(core.due_now(b.state,NOW));b.close()
    def test_default_title_migration_preserves_custom_and_snapshots(self):
        s=core.fresh();s['settings']['title']='💙 Question of the Day';s['posts']['1']={'qid':1,'title':'💙 Question of the Day'};s['seed_revision']=13
        self.assertTrue(core.migrate(s));self.assertEqual(s['settings']['title'],'🩷Question of the Day💙');self.assertEqual(s['posts']['1']['title'],'💙 Question of the Day')
        s['settings']['title']='My own title';core.migrate(s);self.assertEqual(s['settings']['title'],'My own title')

class Mentions(unittest.TestCase):
    def test_role_permission_checks(self):
        roles={11:types.SimpleNamespace(name='Private role',mentionable=False),12:types.SimpleNamespace(name='Ping role',mentionable=True)}
        guild=types.SimpleNamespace(id=1,me=object(),get_role=roles.get);perm=types.SimpleNamespace(mention_everyone=False);ch=types.SimpleNamespace(guild=guild,permissions_for=lambda _:perm)
        warnings=presentation.role_ping_warnings(ch,[11,12,13,1]);self.assertEqual(len(warnings),3);self.assertIn('Private role',warnings[0]);self.assertTrue(any('13' in w for w in warnings));perm.mention_everyone=True;self.assertEqual(presentation.role_ping_warnings(ch,[11,12]),[])

class LiveSendDoubles(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture=test_v23.SendTests();self.fixture.setUp();self.e=self.fixture.env;self.e['logging']=logging
    async def test_explicit_ping_test_uses_whitelist_and_no_schedule_changes(self):
        f=self.fixture;before=deepcopy(f.state);await self.e['execute'](f.i,'test_mentions','mentions',[],nav='Settings');kw=f.ch.send.call_args.kwargs
        self.assertEqual(kw['content'],'<@9> <@&11>');self.assertEqual(kw['allowed_mentions'],dict(everyone=False,users=[{'id':9}],roles=[{'id':11}],replied_user=False));self.assertFalse(kw['silent']);self.assertEqual(kw['view'],('one',True));self.assertEqual(f.state,before)
    async def test_no_target_ping_test_does_not_send(self):
        f=self.fixture;f.cfg.update(users=[],roles=[]);await self.e['execute'](f.i,'test_mentions','mentions',[],nav='Settings');f.ch.send.assert_not_called();self.assertIn('Save at least one',self.e['mobile'].result.call_args.args[1])
    async def test_start_now_executes_scheduled_post_only_once(self):
        f=self.fixture;self.e['now']=lambda:NOW
        async def post(scheduled):
            self.assertTrue(scheduled);self.assertTrue(core.due_now(f.state,NOW));commit(f.state,1);return f.msg
        self.e['post']=AsyncMock(side_effect=post)
        await self.e['execute'](f.i,'start','schedule',['30','now'],nav='Schedule');self.e['post'].assert_awaited_once_with(True);self.assertEqual(f.state['schedule']['remaining'],29);self.assertEqual(self.e['record'].call_count,1)
    async def test_start_later_does_not_send(self):
        f=self.fixture;self.e['now']=lambda:NOW;self.e['post']=AsyncMock();await self.e['execute'](f.i,'start','schedule',['30','later'],nav='Schedule');self.e['post'].assert_not_called();self.assertEqual(f.state['schedule']['remaining'],30)
    async def test_failed_first_post_retains_schedule_for_retry(self):
        f=self.fixture;self.e['now']=lambda:NOW;self.e['post']=AsyncMock(side_effect=RuntimeError('simulated network failure'))
        with self.assertLogs(level='ERROR'):await self.e['execute'](f.i,'start','schedule',['30','now'],nav='Schedule')
        self.assertTrue(core.due_now(f.state,NOW));self.assertEqual(f.state['schedule']['remaining'],30);self.assertIn('could not be confirmed',self.e['mobile'].result.call_args.args[1])

class MobileNew(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture=test_mobile.MobileTests();self.fixture.setUp();self.i=self.fixture.i;self.b=self.fixture.b
    async def test_collection_display_names_and_ids(self):
        await mobile.route(self.i,'Owner Collections','owner_collection');view=self.i.edit_original_response.call_args.kwargs['view'];self.assertEqual([x.label for x in view.children[:2]],['User 9 (9)','User 10 (10)']);self.assertEqual([x.row for x in view.children[:2]],[0,1]);self.i.response.defer.assert_awaited()
    async def test_member_fetch_fallback_and_long_name_preserves_id(self):
        self.i.guild.get_member=lambda _:None;self.i.guild.fetch_member=AsyncMock(return_value=types.SimpleNamespace(display_name='X'*100));label=await mobile.member_label(self.i,123456789012345678);self.assertLessEqual(len(label),80);self.assertTrue(label.endswith(' (123456789012345678)'));self.i.guild.fetch_member.assert_awaited_once_with(123456789012345678)
    async def test_group_filter_is_permission_based(self):
        self.b.can=lambda i,p:p in ('questions','participant');await mobile.section(self.i,'Questions');root=self.i.screen['view'];self.assertEqual([x.label for x in root.children if x.label not in ('Home','Back','Close')],['🩷Browse & edit💙']);await root.children[0].callback(self.i);self.assertEqual({x.label for x in self.i.screen['view'].children},{'Browse / search','Preview','Home','Back','Close'})
    async def test_start_buttons_dispatch_explicit_choice(self):
        await mobile.route(self.i,'Schedule','start');view=self.i.screen['view'];await next(x for x in view.children if x.label=='30 days').callback(self.i);choices=self.i.screen['view'];self.b.execute.assert_not_called();await next(x for x in choices.children if x.label=='Send Now').callback(self.i);self.b.execute.assert_awaited_once_with(self.i,'start','schedule',['30','now'],nav='Schedule');self.b.execute.reset_mock();await next(x for x in choices.children if x.label=='Start Later').callback(self.i);self.b.execute.assert_awaited_once_with(self.i,'start','schedule',['30','later'],nav='Schedule')
    def test_semantic_colors(self):
        self.assertEqual(mobile.button_color('Delete'),mobile.discord.ButtonStyle.danger);self.assertEqual(mobile.button_color('Save mentions'),mobile.discord.ButtonStyle.success);self.assertEqual(mobile.button_color('Back'),mobile.discord.ButtonStyle.secondary);self.assertEqual(mobile.button_color('Browse / search'),mobile.discord.ButtonStyle.primary)
