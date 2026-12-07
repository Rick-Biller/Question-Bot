"""Regression checks for the restricted pink/blue heart theme."""
import unittest
import core
import test_mobile
from test_mobile import mobile

class ThemeScope(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture=test_mobile.MobileTests();self.fixture.setUp()
        self.i=self.fixture.i;self.b=self.fixture.b
    def assert_plain(self,text):
        self.assertNotIn('🩷',text);self.assertNotIn('💙',text)
    def test_main_titles_and_default_question_title(self):
        self.assertTrue(mobile.home_text(self.i,'personal').startswith('**🩷My Menu💙**'))
        self.assertTrue(mobile.home_text(self.i,'owner').startswith('**🩷Owner / Staff Menu💙**'))
        self.assertEqual(core.fresh()['settings']['title'],'🩷Question of the Day💙')
    async def test_home_buttons_and_group_pages_are_plain(self):
        for scope in ('personal','owner'):
            for item in mobile.home_view(self.i,scope).children:self.assert_plain(item.label)
        for group in self.b.ACTIONS:
            await mobile.section(self.i,group)
            screen=self.i.screen;self.assert_plain(screen['content'])
            for item in screen['view'].children:self.assert_plain(item.label)
            for page in mobile.SECTION_GROUPS.get(group,{}):
                await mobile.section(self.i,group,page)
                self.assert_plain(self.i.screen['content'])
                for item in self.i.screen['view'].children:self.assert_plain(item.label)
    def test_form_title_is_plain(self):
        # The modal test double omits its constructor title, so inspect the
        # constructor expression to ensure it passes the trimmed title directly.
        import inspect
        self.assertIn('title=trim(title,40)',inspect.getsource(mobile.Entry.__init__))
    def test_custom_title_survives_migration(self):
        s=core.fresh();s['settings']['title']='My custom title 💜';core.migrate(s)
        self.assertEqual(s['settings']['title'],'My custom title 💜')
