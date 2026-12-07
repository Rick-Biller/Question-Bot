"""v3.4 menu removal, privacy command and transcript formatting regressions."""
import ast, types, unittest
from unittest.mock import AsyncMock
import core, test_mobile, test_v31
m=test_mobile.mobile

class Review(unittest.IsolatedAsyncioTestCase):
    async def test_owner_format_and_direct_reply(self):
        f=test_v31.LiveHistory();f.setUp()
        f.ch.fetch_message.side_effect=lambda mid:types.SimpleNamespace(author=types.SimpleNamespace(id=int(f.s['replies'][str(mid)]['user']),bot=False),content=f'Text {mid}\nSecond line',reference=types.SimpleNamespace(message_id=1234) if mid==1236 else None)
        await m.owner_answer_detail(f.i,'1234');text=f.i.screen['content'];self.assertEqual(text.count('User 9 (9)'),2);self.assertIn('User 10 (10)',text);self.assertIn('↪ Reply to question\nText 1236\nSecond line',text);self.assertLess(text.index('Text 1235'),text.index('Text 1236'));self.assertLess(text.index('Text 1236'),text.index('Text 1237'))
    async def test_personal_author_and_no_other_content(self):
        f=test_v31.LiveHistory();f.setUp();await m.personal_answer_detail(f.i,'1234',AsyncMock());text=f.i.screen['content'];self.assertIn('User 9 (9)',text);self.assertNotIn('User 10 (10)',text);self.assertIn('<t:',text)
    async def test_deleted_reply_removed_in_owner_view(self):
        f=test_v31.LiveHistory();f.setUp();f.ch.fetch_message.side_effect=f.NotFound();await m.owner_answer_detail(f.i,'1234');self.assertFalse(f.s['replies']);self.assertIn('0 visible',f.i.screen['content']);self.assertNotIn('Text 1235',f.i.screen['content'])
    async def test_no_controls_on_personal_screens(self):
        f=test_v31.LiveHistory();f.setUp()
        for area in ('questions','saved','privacy'):
            await m.personal_area(f.i,area);labels=[x.label for x in f.i.screen['view'].children];self.assertFalse({'Data Controls','Change Sharing','Stop & Clear Records','Set Up Answers'}&set(labels))
    def test_display_name_escaped(self):
        self.assertEqual(m.display_author('**Name** (9)'),r'\*\*Name\*\* (9)')
