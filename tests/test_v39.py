"""Live previews independent of question category, without expanding archives."""
import unittest
from unittest.mock import AsyncMock
import core, test_v31, test_mobile
m=test_mobile.mobile

class CategoryNeutralPreviews(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=test_v31.LiveHistory(); self.f.setUp(); self.s=self.f.s; self.i=self.f.i

    async def test_all_categories_and_flags_personal(self):
        for category in core.CATEGORIES:
            for adult in (False, True):
                with self.subTest(category=category,adult=adult):
                    self.s['posts']['1234'].update(category=category,adult=adult)
                    await m.personal_answer_detail(self.i,'1234',AsyncMock())
                    self.assertIn('Text 1235 · [Open original message]',self.i.screen['content'])
                    self.assertNotIn('Text 1236',self.i.screen['content'])

    async def test_all_categories_and_flags_owner(self):
        for category in core.CATEGORIES:
            for adult in (False, True):
                with self.subTest(category=category,adult=adult):
                    self.s['posts']['1234'].update(category=category,adult=adult)
                    await m.owner_answer_detail(self.i,'1234')
                    self.assertIn('Text 1235 · [Open original message]',self.i.screen['content'])
                    self.assertIn('Text 1236 · [Open original message]',self.i.screen['content'])
        self.assertFalse(self.s['answer_archive'])
        self.f.env['persist'].assert_not_awaited()

    async def test_no_sharing_still_blocks_fetch(self):
        self.s['posts']['1234'].update(category='intimacy',adult=True)
        self.s['share']['10']=False
        self.assertIsNone(await self.f.b.live_answer(self.i,self.s['replies']['1236'],True))
        self.f.ch.fetch_message.assert_not_called()

    async def test_legacy_direct_reply_scope_unchanged(self):
        self.s['posts']['1234'].update(category='intimacy',adult=True)
        self.s['channel_tracking'].clear()
        out=await self.f.b.live_answer(self.i,self.s['replies']['1236'],True)
        self.assertIn('Direct-reply link only',out)
        self.assertNotIn('Text 1236',out)

    async def test_channel_permission_still_required(self):
        import types
        self.s['posts']['1234'].update(category='intimacy',adult=True)
        self.f.ch.permissions_for=lambda u:types.SimpleNamespace(view_channel=True,read_message_history=False)
        self.assertIsNone(await self.f.b.live_answer(self.i,self.s['replies']['1235']))
        self.f.ch.fetch_message.assert_not_called()
