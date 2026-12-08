"""Regression checks for reversible votes and newest-position private menus."""
import tempfile, unittest, types
from unittest.mock import AsyncMock
import core, test_mobile, test_v24
from test_core import NOW, send

PEOPLE={9,10}
m=test_mobile.mobile

class ReversibleVotes(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s=core.fresh();send(self.s,False);self.p=self.s['posts']['1'];self.p['skip_mode']='vote'
    def press(self,action,user=9,channel=123):
        return core.toggle_question_vote(self.s,1,user,channel,PEOPLE,action,NOW)
    def counts(self):
        return (core.action_vote_count(self.p,PEOPLE,'uncomfortable'),core.skip_vote_count(self.p,PEOPLE),core.action_vote_count(self.p,PEOPLE,'postpone'))
    def test_uncomfortable_reverses_implied_skip(self):
        self.assertEqual(self.press('uncomfortable'),'waiting');self.assertEqual(self.counts(),(1,1,0));self.assertTrue(core.is_declined(self.s,1,9))
        self.assertEqual(self.press('uncomfortable'),'cleared');self.assertEqual(self.counts(),(0,0,0));self.assertFalse(core.is_declined(self.s,1,9))
        self.assertEqual([x['action'] for x in self.s['skip_events']],['uncomfortable','undo'])
    def test_skip_and_postpone_reverse_independently(self):
        self.press('skip');self.press('postpone');self.assertEqual(self.counts(),(0,1,1))
        self.assertEqual(self.press('skip'),'cleared');self.assertEqual(self.counts(),(0,0,1))
        self.assertEqual(self.press('postpone'),'cleared');self.assertEqual(self.counts(),(0,0,0));self.assertFalse(self.s['postponed'])
    def test_removing_uncomfortable_preserves_prior_independent_skip(self):
        self.press('skip');self.press('uncomfortable');self.assertEqual(self.counts(),(1,1,0))
        self.press('uncomfortable');self.assertEqual(self.counts(),(0,1,0));self.press('skip');self.assertEqual(self.counts(),(0,0,0))
    def test_removing_effective_skip_clears_implied_uncomfortable(self):
        self.press('uncomfortable');self.press('skip');self.assertEqual(self.counts(),(0,0,0));self.assertFalse(core.is_declined(self.s,1,9))
    def test_other_voter_and_finalized_replacement_unchanged(self):
        self.press('uncomfortable');self.press('postpone',10);self.press('uncomfortable');self.assertEqual(self.counts(),(0,0,1))
        self.assertEqual(self.press('postpone'),'queued');self.assertEqual(self.press('postpone'),'cleared');self.assertEqual(self.counts(),(0,0,1));self.assertFalse(self.p.get('replacement_requested'));self.assertFalse(self.s['postponed']);self.assertEqual(self.press('postpone'),'queued');self.p['replaced_by']='2';before=self.counts();self.assertEqual(self.press('postpone'),'unavailable');self.assertEqual(self.counts(),before);self.assertEqual(self.s['schedule']['remaining'],0)
    def test_reject_wrong_user_or_channel(self):
        self.press('uncomfortable');self.assertEqual(self.press('uncomfortable',99),'invalid');self.assertEqual(self.press('uncomfortable',9,456),'invalid');self.assertEqual(self.counts(),(1,1,0))
    def test_pending_vote_survives_restart_then_reverses(self):
        self.press('skip');self.press('uncomfortable')
        with tempfile.TemporaryDirectory() as d:
            db=core.Store(d+'/state');db.state=self.s;db.save();db.close();db=core.Store(d+'/state');self.s=db.state;self.p=self.s['posts']['1']
            self.press('uncomfortable');self.assertEqual(self.counts(),(0,1,0));self.press('skip');self.assertEqual(self.counts(),(0,0,0));db.close()
    async def test_actual_button_handler_reverses_and_keeps_open_panel(self):
        e=test_v24.env_for(self.s);v=e['question_view'](self.p);msg=test_v24.message(v);entry=(object(),object());e['mobile'].active_panel=lambda i:entry
        i=types.SimpleNamespace(message=msg,user=types.SimpleNamespace(id=9),channel_id=123,followup=types.SimpleNamespace(send=AsyncMock()))
        for a in ('uncomfortable','uncomfortable','postpone','postpone','skip','skip'):
            await v.handle_locked(i,a,entry)
        updated=msg.edit.call_args.kwargs['view'];self.assertEqual(updated.vote_skip.label,'Vote Skip (0/2)');self.assertEqual(updated.decline_button.label,'Uncomfortable to Answer (0/2)');self.assertEqual(updated.postpone_button.label,'Postpone Question (0/2)');e['mobile'].finish_external.assert_not_awaited();e['post_replacement'].assert_not_awaited();self.assertEqual(e['persist'].await_count,12) # vote state and confirmed layout checkpoint

class FreshPrivatePanels(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=test_mobile.MobileTests();self.f.setUp();self.f.seed_post();self.i=self.f.i
    async def test_public_menu_retires_owner_panel_and_has_no_duplicate_bookmarks(self):
        await m.open_home(self.i,'owner');old=m.active_panel(self.i)[1];j=test_mobile.Interaction();await m.personal_home(j,'1234',public=True)
        self.i.delete_original_response.assert_awaited_once();j.edit_original_response.assert_awaited_once();self.assertIs(m.active_panel(j)[0],j)
        self.assertFalse({'Save','Unsave','Favorite','Unfavorite'} & {x.label for x in m.active_panel(j)[1].children});self.assertFalse(await old.interaction_check(test_mobile.Interaction()))
    async def test_bookmark_taps_create_fresh_private_panel_and_never_edit_public_message(self):
        await m.open_home(self.i,'owner');other=test_mobile.Interaction(10);await m.open_home(other)
        first=test_mobile.Interaction();await m.quick_save_public(first,'1234','favorite');self.i.delete_original_response.assert_awaited_once();first.response.edit_message.assert_not_called()
        self.assertIn('Unfavorite',[x.label for x in m.active_panel(first)[1].children]);self.assertFalse(m.is_saved(other,'1234','favorite'))
        second=test_mobile.Interaction();await m.quick_save_public(second,'1234','favorite');first.delete_original_response.assert_awaited_once();second.response.edit_message.assert_not_called();self.assertIn('Favorite',[x.label for x in m.active_panel(second)[1].children]);other.delete_original_response.assert_not_called();self.assertFalse(m.is_saved(second,'1234','favorite'))
    async def test_old_panel_already_dismissed_does_not_prevent_new_menu(self):
        await m.open_home(self.i);self.i.delete_original_response.side_effect=test_mobile.NotFound();j=test_mobile.Interaction();await m.personal_home(j,'1234',public=True);j.edit_original_response.assert_awaited_once();self.assertIs(m.active_panel(j)[0],j)
