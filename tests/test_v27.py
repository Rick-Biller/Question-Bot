"""Regression tests for compact personal menus and explicit question resets."""
import unittest, tempfile
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import AsyncMock
import core, test_mobile, test_v23
from test_mobile import mobile, Interaction
from test_v16 import send
NOW=datetime(2026,12,7,12,tzinfo=timezone.utc)

class ResetCore(unittest.TestCase):
    def setUp(self):self.s=core.fresh()
    def test_reset_selected_clears_only_selected_post_data(self):
        s=self.s;core.start(s,30,NOW);q1=send(s,1,True);q2=send(s,2,True);s['consent']['9']=True;core.add_reply(s,91,1,9,123);core.bookmark(s,9,1,'favorite');core.bookmark(s,9,1,'remember',91);core.decline(s,1,9,123);core.skip_event(s,1,9,'uncomfortable')
        before=deepcopy(s);chosen,skipped=core.reset_questions(s,[q1['id']]);self.assertEqual(chosen,[str(q1['id'])]);self.assertEqual(skipped,0);self.assertEqual(s['schedule'],before['schedule']);self.assertEqual(set(s['posts']),{'2'});self.assertEqual(set(s['reset_cleanup']),{'1'});self.assertFalse(s['replies']);self.assertFalse(s['declines']);self.assertFalse(s['skip_events']);self.assertFalse(s['collections']['9']);self.assertEqual(s['consent'],before['consent']);self.assertIn(q1,core.available(s));self.assertNotIn(q2,core.available(s))
    def test_reset_all_clears_history_without_reenabling_disabled_deleted(self):
        s=self.s;q1,q2,q3=[send(s,n) for n in range(1,4)];q2['enabled']=False;q3.update(enabled=False,deleted=True);new=deepcopy(next(q for q in s['questions'].values() if not q['used']))
        chosen,skipped=core.reset_questions(s);self.assertEqual(set(chosen),{str(q['id']) for q in (q1,q2,q3)});self.assertEqual(skipped,0);self.assertEqual(s['questions'][str(new['id'])],new);self.assertFalse(q2['enabled']);self.assertTrue(q3['deleted']);self.assertFalse(q2['used']);self.assertFalse(q3['used']);self.assertFalse(s['posts']);self.assertEqual(core.reset_questions(s),([],0))
    def test_pending_and_queued_replacements_block_reset(self):
        s=self.s;q=send(s);self.assertEqual(core.request_replacement(s,1,9,123,{9,10}),'queued');self.assertEqual(core.reset_questions(s,[q['id']]),([],1));q2=send(s,2,original='1');s['pending']={'qid':3};self.assertEqual(core.reset_questions(s),([],2));s['pending']=None;self.assertEqual(set(core.reset_questions(s)[0]),{str(q['id']),str(q2['id'])})
    def test_reset_postponed_releases_hold_and_clears_selected_history(self):
        s=self.s;q=send(s);self.assertEqual(core.postpone(s,1,9,123,{9,10},None,NOW),'queued');send(s,2,original='1');before=deepcopy(s['posts']);self.assertEqual(core.reset_questions(s,[q['id']])[0],[str(q['id'])]);self.assertNotIn(str(q['id']),s['postponed']);self.assertEqual(set(s['posts']),{'2'});self.assertNotIn('replacement_for',s['posts']['2']);self.assertIn('1',s['reset_cleanup']);self.assertIn(q,core.available(s))
    def test_reset_persists_and_question_can_be_posted_again(self):
        with tempfile.TemporaryDirectory() as d:
            store=core.Store(d+'/state.db');s=store.state;q=send(s);qid=str(q['id']);p=deepcopy(s['posts']['1']);core.reset_questions(s,[qid]);store.save();store.close();store=core.Store(d+'/state.db');s=store.state;self.assertFalse(s['questions'][qid]['used']);self.assertNotIn('1',s['posts']);self.assertIn('1',s['reset_cleanup']);core.commit_post(s,p,2);self.assertTrue(s['questions'][qid]['used']);self.assertEqual(set(s['posts']),{'2'});store.close()

class ResetMenus(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture=test_mobile.MobileTests();self.fixture.setUp();self.i=self.fixture.i;self.b=self.fixture.b;self.s=self.fixture.s
    async def click(self,label):await next(x for x in self.i.screen['view'].children if x.label==label).callback(self.i)
    async def test_reset_selection_persists_across_pages_and_cancel(self):
        for n in range(1,7):send(self.s,n)
        await mobile.reset_picker(self.i);first=core.reset_candidates(self.s)[0][0];last=core.reset_candidates(self.s)[0][4];await self.click('Select 1');await self.click('Next');await self.click('Select 1');await self.click('Reset Selected (2)');self.assertIn('Reset 2 Question(s)?',self.i.screen['content']);self.b.execute.assert_not_called();await self.click('Cancel');self.assertIn('2 selected',self.i.screen['content']);await self.click('Reset Selected (2)');await self.click('Confirm');args=self.b.execute.await_args.args;self.assertEqual(args[1:3],('recycle','recycle'));self.assertEqual(set(args[3][0].split(',')),{first,last});self.assertEqual(args[3][1],'CONFIRM')
    async def test_all_reset_freezes_confirmed_ids_and_does_not_post(self):
        q=send(self.s);await mobile.section(self.i,'Questions');await self.click('Reset Questions');await self.click('Reset All Posted');self.b.execute.assert_not_called();send(self.s,2);await self.click('Confirm');self.b.execute.assert_awaited_once_with(self.i,'recycle','recycle',[str(q['id']),'CONFIRM'],nav='Questions')
    async def test_reset_search_matches_id_and_text(self):
        q=send(self.s);send(self.s,2);await mobile.reset_picker(self.i,query=str(q['id']));self.assertIn('1 results',self.i.screen['content']);self.assertIn(q['question'],self.i.screen['content']);await mobile.reset_picker(self.i,query='not a matching question');self.assertIn('0 results',self.i.screen['content']);self.assertTrue(next(x for x in self.i.screen['view'].children if x.label=='Reset Selected (0)').disabled)
    async def test_reset_denied_without_permission(self):
        other=Interaction(10);await mobile.reset_menu(other);self.assertIn('Permission denied',other.screen['content']);self.b.execute.assert_not_called()
    async def test_personal_privacy_and_history_are_reachable_without_management(self):
        root=mobile.home_view(self.i);self.assertEqual({x.label for x in root.children},{'My Questions','My Saved Items','My Progress','Home','Close'});await next(x for x in root.children if x.label=='My Questions').callback(self.i);self.assertEqual({x.label for x in self.i.screen['view'].children},{'All Questions','Answered','Unanswered','Uncomfortable','Postponed','Skipped / Replaced','Export Answers','Answer Settings','Enable Automatic Answers','Home','Back','Close'});await self.click('Answer Settings');self.assertTrue({'Reply Tracking','Skip History Sharing','Owner Collection Access','Delete My Saved Data'}<={x.label for x in self.i.screen['view'].children});await self.click('Reply Tracking');await self.click('Back');self.assertIn('Answer Settings',self.i.screen['content']);self.b.execute.assert_not_called()

class ResetExecute(unittest.IsolatedAsyncioTestCase):
    async def test_confirmed_reset_records_action_and_keeps_schedule(self):
        f=test_v23.SendTests();f.setUp();q=send(f.state);before=deepcopy(f.state['schedule']);f.env['ids']=lambda v:[int(x) for x in v.split(',')];await f.env['execute'](f.i,'recycle','recycle',[str(q['id']),'CONFIRM'],nav='Questions');self.assertFalse(q['used']);self.assertEqual(f.state['schedule'],before);self.assertEqual(f.env['record'].await_args.args[2]['label'],'Questions reset to pool');self.assertIn('Question IDs: '+str(q['id']),f.env['record'].await_args.args[2]['detail']);f.ch.send.assert_not_called();self.assertIn('Reset 1 question(s)',f.env['mobile'].result.await_args.args[1])
    async def test_unconfirmed_reset_does_not_mutate_or_log(self):
        f=test_v23.SendTests();f.setUp();q=send(f.state);before=deepcopy(f.state);await f.env['execute'](f.i,'recycle','recycle',['ALL',''],nav='Questions');self.assertEqual(f.state,before);f.env['record'].assert_not_called();self.assertIn('Type CONFIRM',f.env['mobile'].result.await_args.args[1])
