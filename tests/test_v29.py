"""One-tap collection shortcuts, privacy, idempotency and in-panel browsing."""
import types, unittest, asyncio
from unittest.mock import AsyncMock
import core, test_mobile, test_v24
m=test_mobile.mobile

class QuickCollections(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=test_mobile.MobileTests();self.f.setUp();self.i=self.f.i;self.b=self.f.b;self.s=self.f.s;self.f.seed_post();self.pid='1234'
    async def test_save_and_favorite_are_independent_and_idempotent(self):
        for kind in ('remember','favorite'):
            await self.b.save_collection_item(self.i,self.pid,kind)
            await self.b.save_collection_item(self.i,self.pid,kind)
        self.assertEqual(set(self.s['collections']['9']),{'remember:1234:','favorite:1234:'})
        await self.b.save_collection_item(self.i,self.pid,'remember',remove=True)
        self.assertEqual(set(self.s['collections']['9']),{'favorite:1234:'})
    async def test_collection_isolation_and_owner_opt_in(self):
        other=test_mobile.Interaction(10)
        await self.b.save_collection_item(other,self.pid,'favorite')
        self.assertFalse(m.is_saved(self.i,self.pid,'favorite'))
        with self.assertRaises(ValueError):core.collection_rows(self.s,9,10,9,{9,10})
        self.s['collection_share']['10']=True
        self.assertEqual(len(core.collection_rows(self.s,9,10,9,{9,10})),1)
        await self.b.save_collection_item(self.i,self.pid,'favorite',remove=True)
        self.assertTrue(m.is_saved(other,self.pid,'favorite'))
    async def test_nonparticipant_and_reset_post_rejected(self):
        with self.assertRaises(ValueError):await self.b.save_collection_item(test_mobile.Interaction(99),self.pid,'remember')
        self.s['posts'].clear()
        with self.assertRaises(ValueError):await self.b.save_collection_item(self.i,self.pid,'favorite')
    async def test_save_reply_requires_consent_and_author_sharing(self):
        self.s['consent']['10']=True;core.add_reply(self.s,1235,self.pid,10,123)
        with self.assertRaises(ValueError):await self.b.save_collection_item(self.i,self.pid,'remember','1235')
        self.s['consent']['9']=True
        with self.assertRaises(ValueError):await self.b.save_collection_item(self.i,self.pid,'remember','1235')
        self.s['share']['10']=True
        await self.b.save_collection_item(self.i,self.pid,'remember','1235')
        self.assertTrue(m.is_saved(self.i,self.pid,'remember','1235'))
        with self.assertRaises(ValueError):await self.b.save_collection_item(self.i,self.pid,'favorite','1235')
    async def test_public_save_ack_and_private_confirmation(self):
        await m.quick_save_public(self.i,self.pid,'remember')
        self.i.response.defer.assert_awaited_once_with(ephemeral=True,thinking=True)
        self.i.response.edit_message.assert_not_called()
        self.assertIn('Saved to your collection.',self.i.edit_original_response.call_args.kwargs['content'])
        self.assertIn('Unsave',[x.label for x in m.active_panel(self.i)[1].children])
    async def test_public_favorite_retires_existing_panel(self):
        await m.quick_save_public(self.i,self.pid,'remember')
        new=test_mobile.Interaction();await m.quick_save_public(new,self.pid,'favorite')
        new.response.defer.assert_awaited_once_with(ephemeral=True,thinking=True)
        new.edit_original_response.assert_awaited_once();self.i.delete_original_response.assert_awaited_once();new.followup.send.assert_not_called()
        self.assertIn('Added to your favorites.',new.edit_original_response.call_args.kwargs['content'])
    async def test_public_reply_saver_is_private_and_has_one_tap_save(self):
        self.s['consent']['9']=True;core.add_reply(self.s,1235,self.pid,9,123)
        await m.open_reply_saver(self.i,self.pid)
        self.i.response.edit_message.assert_not_called();v=m.active_panel(self.i)[1]
        self.assertIn('Save a Reply',self.i.edit_original_response.call_args.kwargs['content'])
        await next(x for x in v.children if x.label=='Save').callback(self.i)
        self.assertTrue(m.is_saved(self.i,self.pid,'remember','1235'))
        self.assertIn('Remove Save',[x.label for x in m.active_panel(self.i)[1].children])
    async def test_history_list_direct_actions(self):
        await m.browse(self.i,'Our Answers','posts',action='revisit')
        v=self.i.screen['view'];await next(x for x in v.children if x.label=='Favorite 1').callback(self.i)
        self.assertTrue(m.is_saved(self.i,self.pid,'favorite'))
        self.assertIn('Unfavorite 1',[x.label for x in m.active_panel(self.i)[1].children])
    async def test_collection_remove_returns_to_list(self):
        await self.b.save_collection_item(self.i,self.pid,'favorite')
        await m.browse(self.i,'Collections','collection','favorite',action='collection')
        await next(x for x in self.i.screen['view'].children if x.label=='Remove 1').callback(self.i)
        self.assertFalse(m.is_saved(self.i,self.pid,'favorite'))
        self.assertIn('0 results',self.i.screen['content'])
    async def test_public_layout_and_preview_buttons(self):
        e=test_v24.env_for(self.s)
        for mode in core.SKIP_MODES:
            v=e['DeclineView'](mode);p=e['DeclineView'](mode,preview=True)
            self.assertEqual([x.label for x in v.children if x.row==2],['Save / Unsave','Favorite / Unfavorite'])
            self.assertEqual([(x.label,x.style) for x in v.children],[(x.label,x.style) for x in p.children])
            i=types.SimpleNamespace(response=types.SimpleNamespace(defer=AsyncMock()))
            await next(x for x in p.children if x.label=='Save / Unsave').callback(i)
            i.response.defer.assert_awaited_once();self.assertFalse(self.s['collections'])
    async def test_public_button_dispatch_validates_post_channel(self):
        e=test_v24.env_for(self.s);e['mobile'].quick_save_public=AsyncMock();e['mobile'].open_reply_saver=AsyncMock();e['say']=AsyncMock()
        v=e['DeclineView']();i=types.SimpleNamespace(user=types.SimpleNamespace(id=9),message=types.SimpleNamespace(id=1234,author=types.SimpleNamespace(id=99)),channel_id=123)
        await v.save_button.callback(i,None);e['mobile'].quick_save_public.assert_awaited_once_with(i,'1234','remember')
        self.assertNotIn('Save Reply',[x.label for x in v.children])
        i.channel_id=456;await v.favorite_button.callback(i,None);self.assertEqual(e['mobile'].quick_save_public.await_count,1);e['say'].assert_awaited_once()
