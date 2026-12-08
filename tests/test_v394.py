"""Regression tests for vote counters, simple answer pages and private toggles."""
import asyncio, os, tempfile, types, unittest
from datetime import timedelta
from unittest.mock import AsyncMock, patch
from cryptography.fernet import Fernet
import core, archive, test_mobile, test_v24, test_v31
from test_core import send, NOW
m=test_mobile.mobile
PEOPLE={9,10}

class VoteActions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s=core.fresh();send(self.s,False);self.p=self.s['posts']['1'];self.p['skip_mode']='vote';self.e=test_v24.env_for(self.s);self.e['now']=lambda:NOW
    def test_uncomfortable_also_skips_and_distinct_participants(self):
        self.assertEqual(core.request_replacement(self.s,1,9,123,PEOPLE,'uncomfortable'),'waiting')
        self.assertEqual(core.request_replacement(self.s,1,9,123,PEOPLE,'uncomfortable'),'waiting')
        self.assertEqual(core.action_vote_count(self.p,PEOPLE,'uncomfortable'),1)
        self.assertEqual(core.skip_vote_count(self.p,PEOPLE),1)
        self.assertEqual(core.request_replacement(self.s,1,10,123,PEOPLE,'skip'),'queued')
        v=self.e['question_view'](self.p)
        self.assertEqual(v.decline_button.label,'Uncomfortable to Answer (1/2)');self.assertEqual(v.vote_skip.label,'Vote Skip (2/2)')
        self.assertFalse(core.is_declined(self.s,1,10));self.assertTrue(v.decline_button.disabled)
    def test_both_uncomfortable_reaches_two(self):
        for u in (9,10):core.request_replacement(self.s,1,u,123,PEOPLE,'uncomfortable')
        v=self.e['question_view'](self.p);self.assertEqual(v.decline_button.label,'Uncomfortable to Answer (2/2)');self.assertEqual(v.vote_skip.label,'Vote Skip (2/2)')
    def test_postpone_distinct_votes_hold_seven_days(self):
        before=dict(self.s['schedule']);self.assertEqual(core.vote_postpone(self.s,1,9,123,PEOPLE,NOW),'waiting');self.assertEqual(core.vote_postpone(self.s,1,9,123,PEOPLE,NOW),'waiting')
        self.assertEqual(self.e['question_view'](self.p).postpone_button.label,'Postpone Question (1/2)');self.assertEqual(core.skip_vote_count(self.p,PEOPLE),0);self.assertFalse(self.s['postponed'])
        self.assertEqual(core.vote_postpone(self.s,1,10,123,PEOPLE,NOW),'queued');self.assertEqual(self.s['postponed'][str(self.p['qid'])]['until'],(NOW+timedelta(days=7)).isoformat());self.assertEqual(self.s['schedule'],before)
        self.assertEqual(self.e['question_view'](self.p).postpone_button.label,'Postpone Question (2/2)');self.assertEqual(core.vote_postpone(self.s,1,10,123,PEOPLE,NOW),'unavailable');self.assertEqual(len(self.s['skip_events']),2)
    def test_undo_and_revoke_clear_votes(self):
        core.request_replacement(self.s,1,9,123,PEOPLE,'uncomfortable');core.vote_postpone(self.s,1,9,123,PEOPLE,NOW)
        self.assertTrue(core.undo_skip(self.s,1,9));self.assertEqual(core.skip_vote_count(self.p,PEOPLE),0);self.assertEqual(core.action_vote_count(self.p,PEOPLE,'uncomfortable'),0);self.assertEqual(core.action_vote_count(self.p,PEOPLE,'postpone'),0)
        core.vote_postpone(self.s,1,9,123,PEOPLE,NOW);self.e['queue_vote_refreshes'](9);core.revoke(self.s,9);self.assertEqual(core.action_vote_count(self.p,PEOPLE,'postpone'),0);self.assertIn('1',self.e['view_refresh_queue'])
    def test_legacy_migration_and_restart(self):
        self.s['declines']['1']={'9':True};self.p.pop('uncomfortable_votes',None);core.vote_postpone(self.s,1,10,123,PEOPLE,NOW)
        with tempfile.TemporaryDirectory() as d:
            db=core.Store(d+'/state');db.state=self.s;db.save();db.close();db=core.Store(d+'/state');p=db.state['posts']['1'];self.assertEqual(core.action_vote_count(p,PEOPLE,'uncomfortable'),1);self.assertEqual(core.action_vote_count(p,PEOPLE,'postpone'),1);db.close()
    def test_invalid_and_one_person_postpone(self):
        self.assertEqual(core.vote_postpone(self.s,1,99,123,PEOPLE,NOW),'invalid');self.assertEqual(core.vote_postpone(self.s,1,9,456,PEOPLE,NOW),'invalid');self.assertFalse(self.p.get('postpone_votes'))
        self.p['skip_mode']='one';self.assertEqual(core.vote_postpone(self.s,1,9,123,PEOPLE,NOW),'queued');self.assertEqual(self.e['question_view'](self.p).postpone_button.label,'Postpone Question (1/1)')
    async def test_public_vote_keeps_open_panel(self):
        v=self.e['question_view'](self.p);msg=test_v24.message(v);entry=(object(),object());self.e['mobile'].active_panel=lambda i:entry
        i=types.SimpleNamespace(message=msg,user=types.SimpleNamespace(id=9),channel_id=123,followup=types.SimpleNamespace(send=AsyncMock()))
        await v.handle_locked(i,'uncomfortable',entry);self.e['mobile'].finish_external.assert_not_awaited();i.followup.send.assert_not_awaited();self.assertEqual(msg.edit.call_args.kwargs['view'].vote_skip.label,'Vote Skip (1/2)');self.assertEqual(msg.edit.call_args.kwargs['view'].decline_button.label,'Uncomfortable to Answer (1/2)')
    async def test_postpone_handler_short_feedback_and_queues_once(self):
        v=self.e['question_view'](self.p);msg=test_v24.message(v)
        for uid in (9,9,10):
            i=types.SimpleNamespace(message=msg,user=types.SimpleNamespace(id=uid),channel_id=123)
            await v.handle_locked(i,'postpone',None)
        self.e['post_replacement'].assert_awaited_once_with('1');self.assertEqual(msg.edit.call_args.kwargs['view'].postpone_button.label,'Postpone Question (2/2)')
        self.assertEqual([c.args[1] for c in self.e['mobile'].finish_external.await_args_list],['Waiting for the other vote.','Waiting for the other vote.','Replacement queued.'])

class MenuActions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=test_mobile.MobileTests();self.f.setUp();self.f.seed_post();self.s=self.f.s;self.i=self.f.i
    async def test_public_toggle_twice_and_private_labels(self):
        await m.quick_save_public(self.i,'1234','remember');self.assertTrue(m.is_saved(self.i,'1234','remember'));self.assertIn('Unsave',[x.label for x in m.active_panel(self.i)[1].children])
        second=test_mobile.Interaction();await m.quick_save_public(second,'1234','remember');self.assertFalse(m.is_saved(self.i,'1234','remember'));self.assertIn('Save',[x.label for x in m.active_panel(self.i)[1].children])
        await m.quick_save_public(second,'1234','favorite');self.assertTrue(m.is_saved(self.i,'1234','favorite'));self.assertIn('Unfavorite',[x.label for x in m.active_panel(self.i)[1].children])
        other=test_mobile.Interaction(10);await m.quick_save_public(other,'1234','favorite');await m.quick_save_public(second,'1234','favorite');self.assertFalse(m.is_saved(self.i,'1234','favorite'));self.assertTrue(m.is_saved(other,'1234','favorite'))
    async def test_private_toggle_button_updates_both_ways(self):
        text,v=m.quick_collection_panel(self.i,'1234');await next(x for x in v.children if x.label=='Save').callback(self.i)
        v=m.active_panel(self.i)[1];await next(x for x in v.children if x.label=='Unsave').callback(self.i);self.assertFalse(m.is_saved(self.i,'1234','remember'));self.assertIn('Save',[x.label for x in m.active_panel(self.i)[1].children])
    async def test_answer_pages_no_duplicate_links_or_history_buttons(self):
        f=test_v31.LiveHistory();f.setUp();f.s['settings']['channel']=123
        for owner in (True,False):
            if owner:await m.owner_answer_detail(f.i,'1234')
            else:await m.personal_answer_detail(f.i,'1234',AsyncMock())
            screen=f.i.screen;self.assertIn('Question #1** · [Open original message]',screen['content']);self.assertNotIn('Owner message history',screen['content']);self.assertNotIn('Only your own messages are shown',screen['content'])
            self.assertEqual({x.label for x in screen['view'].children},{'Previous','Next','Refresh','Home','Back','Close'})
    async def test_long_archived_revisions_available_inline_after_deletion(self):
        f=test_v31.LiveHistory();f.setUp();f.s['settings']['channel']=123
        with patch.dict(os.environ,{'OWNER_ID':'9','ANSWER_ARCHIVE_KEY':Fernet.generate_key().decode()}):
            old='FIRST-'+('a'*520)+'-END-FIRST';new='LATEST-'+('b'*520)+'-END-LATEST';archive.capture(f.s,1235,old);archive.capture(f.s,1235,new);core.remove_answer(f.s,1235)
            # Navigate every page through the real owner view's Next callback.
            await m.owner_answer_detail(f.i,'1234');seen=[]
            for _ in range(20):
                screen=f.i.screen;seen.append(screen['content']);self.assertLess(len(screen['content']),1950);self.assertFalse(any(x.label.startswith('History ') for x in screen['view'].children));nxt=next(x for x in screen['view'].children if x.label=='Next')
                if nxt.disabled:break
                await nxt.callback(f.i)
            full='\n'.join(seen);self.assertIn('FIRST-',full);self.assertIn('-END-FIRST',full);self.assertIn('LATEST-',full);self.assertIn('-END-LATEST',full);self.assertIn('Status: Edited & Deleted',full);self.assertGreater(len(seen),1)
            await m.personal_answer_detail(f.i,'1234',AsyncMock());self.assertNotIn('FIRST-',f.i.screen['content']);self.assertNotIn('LATEST-',f.i.screen['content'])
