"""Question closure across real state transitions and simulated Discord handlers."""
import unittest, tempfile, types
from copy import deepcopy
from unittest.mock import AsyncMock
import core, test_v24, test_v397, test_mobile
from test_core import NOW, send

class QuestionClosure(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s=core.fresh();send(self.s,False,1);self.p=self.s['posts']['1'];self.p['skip_mode']='vote'
    def test_old_buttons_all_disabled_and_new_buttons_enabled(self):
        e=test_v24.env_for(self.s);self.assertTrue(all(not x.disabled for x in e['question_view'](self.p).children))
        send(self.s,False,2)
        self.assertTrue(all(x.disabled for x in e['question_view'](self.p).children))
        self.assertTrue(all(not x.disabled for x in e['question_view'](self.s['posts']['2']).children))
    def test_old_vote_and_undo_do_not_change_any_state(self):
        core.toggle_question_vote(self.s,1,9,123,{9,10},'uncomfortable',NOW)
        send(self.s,False,2);before=deepcopy(self.s)
        for action in ('skip','postpone','uncomfortable'):
            for user in (9,10):self.assertEqual(core.toggle_question_vote(self.s,1,user,123,{9,10},action,NOW),'unavailable')
        self.assertFalse(core.undo_skip(self.s,1,9));self.assertEqual(self.s,before)
        self.assertEqual(core.request_replacement(self.s,1,9,123,{9,10}),'unavailable');self.assertEqual(self.s,before)
    def test_stale_pending_vote_never_posts_another_replacement(self):
        for u in (9,10):core.toggle_question_vote(self.s,1,u,123,{9,10},'skip',NOW)
        self.assertEqual(core.next_replacement(self.s),'1');send(self.s,False,2)
        self.assertIsNone(core.next_replacement(self.s));self.assertFalse(self.p.get('replacement_requested'))
    def test_reset_latest_does_not_reopen_previous_and_survives_restart(self):
        q=send(self.s,False,2);core.reset_questions(self.s,[q['id']]);self.assertIsNone(core.active_question_id(self.s));self.assertTrue(core.question_closed(self.s,1))
        with tempfile.TemporaryDirectory() as d:
            db=core.Store(d+'/state');db.state=self.s;db.save();db.close();db=core.Store(d+'/state');self.assertTrue(core.question_closed(db.state,1));self.assertIsNone(core.active_question_id(db.state));db.close()
    def test_historical_layout_is_queued_on_upgrade(self):
        e=test_v24.env_for(self.s);self.p['button_sync_signature']=e['desired_button_signature'](self.p)
        send(self.s,False,2);e['queue_startup_refreshes']();self.assertIn('1',e['view_refresh_queue'])
    async def test_stale_public_bookmark_and_menu_callbacks_rejected(self):
        e=test_v24.env_for(self.s);v=e['question_view'](self.p);msg=test_v24.message(v);e['say']=AsyncMock();e['mobile'].quick_save_public=AsyncMock();e['mobile'].personal_home=AsyncMock()
        send(self.s,False,2);i=types.SimpleNamespace(user=types.SimpleNamespace(id=9),message=msg,channel_id=123)
        for button in (v.save_button,v.favorite_button,v.personal_button):await button.callback(i,button)
        e['mobile'].quick_save_public.assert_not_awaited();e['mobile'].personal_home.assert_not_awaited();self.assertEqual(e['say'].await_count,3)
    async def test_successful_scheduled_or_manual_post_refreshes_previous(self):
        for scheduled in (False,True):
            s=core.fresh();send(s,False,1);s['settings']['channel']=123;core.start(s,30,NOW)
            e,ch=test_v397.scheduler_env(s);await e['post'](scheduled);e['refresh_question_view'].assert_awaited_once_with('1');self.assertTrue(core.question_closed(s,1));self.assertFalse(core.question_closed(s,101))
    async def test_failed_send_does_not_close_existing_question(self):
        self.s['settings']['channel']=123;e,ch=test_v397.scheduler_env(self.s);e['send_payload'].side_effect=test_v397.HTTPException(403)
        with self.assertRaises(test_v397.HTTPException):await e['post'](False)
        self.assertFalse(core.question_closed(self.s,1));e['refresh_question_view'].assert_not_awaited()
    async def test_stale_private_bookmark_toggle_rejected_but_history_management_retained(self):
        f=test_mobile.MobileTests();f.setUp();f.seed_post();m=test_mobile.mobile
        await m.quick_save_public(f.i,'1234','remember');panel=m.active_panel(f.i)[1];button=next(x for x in panel.children if x.label=='Unsave')
        send(f.s,False,1235);await button.callback(test_mobile.Interaction());self.assertTrue(m.is_saved(f.i,'1234','remember'));self.assertTrue(button.disabled)
        await f.b.save_collection_item(f.i,'1234','remember',remove=True);self.assertFalse(m.is_saved(f.i,'1234','remember'))
