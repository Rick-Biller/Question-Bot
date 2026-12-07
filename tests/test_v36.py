"""Read-only privacy notice in the personal menu, no consent changes."""
import copy, unittest
import test_mobile
m=test_mobile.mobile

class PrivacyNotice(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=test_mobile.MobileTests();self.f.setUp();self.i=self.f.i
    async def test_notice_is_read_only_and_returns_home(self):
        before=copy.deepcopy(self.f.s)
        root=m.home_view(self.i)
        await next(x for x in root.children if x.label=='Privacy').callback(self.i)
        screen=self.i.screen
        self.assertIn('**🔒 Privacy**',screen['content'])
        self.assertIn('contact the bot owner directly: **<@9>**',screen['content'])
        self.assertEqual({x.label for x in screen['view'].children},{'Home','Back','Close'})
        self.assertEqual(self.f.s,before)
        await next(x for x in screen['view'].children if x.label=='Back').callback(self.i)
        self.assertEqual(self.i.screen['content'],m.home_text(self.i,'personal'))
    async def test_other_participant_notice_no_state_change(self):
        i=test_mobile.Interaction(10);before=copy.deepcopy(self.f.s)
        await m.privacy_notice(i)
        self.assertIn('**<@9>**',i.screen['content'])
        self.assertEqual(self.f.s,before)
        self.assertNotIn('Data Administration',[x.label for x in i.screen['view'].children])
    def test_owner_notice_not_on_front_page(self):
        self.assertNotIn('data access',m.home_text(self.i,'personal'))
        self.assertNotIn('<@9>',m.home_text(self.i,'personal'))
        self.assertIn('Data Administration',[x.label for x in m.home_view(self.i,'owner').children])
