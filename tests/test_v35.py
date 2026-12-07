"""Owner-handled participant requests and message status (simulated Discord)."""
import ast, asyncio, types, unittest
from unittest.mock import AsyncMock, Mock
import core, test_mobile, test_v31
m=test_mobile.mobile

class DataAdmin(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=test_mobile.MobileTests();self.f.setUp();self.s=self.f.s;self.i=self.f.i;self.b=self.f.b
        node=next(x for x in test_mobile.source.body if getattr(x,'name',None)=='administer_data')
        self.env=dict(GUILD=1,OWNER=9,PEOPLE={9,10},lock=asyncio.Lock(),s=self.s,core=core,persist=AsyncMock(),queue_vote_refreshes=Mock())
        exec(compile(ast.Module(body=[node],type_ignores=[]),'bot.py','exec'),self.env);self.b.administer_data=self.cmd=self.env['administer_data']
    async def test_owner_agreement_and_automatic_tracking(self):
        await self.cmd(self.i,10,'shared',True)
        self.assertTrue(all(self.s[k]['10'] for k in ('consent','share','channel_tracking','collection_share','skip_share')));self.env['persist'].assert_awaited_once()
    async def test_staff_and_cross_guild_denied_even_if_granted(self):
        self.b.can=lambda *a:True
        for i in [test_mobile.Interaction(10),test_mobile.Interaction(99)]:
            self.assertFalse(m.group_allowed(i,'Data Administration'))
            with self.assertRaises(ValueError):await self.cmd(i,10,'shared',True)
        self.i.guild_id=2
        with self.assertRaises(ValueError):await self.cmd(self.i,10,'shared',True)
        self.assertFalse(self.s['share']);self.env['persist'].assert_not_awaited()
    async def test_confirmation_and_target_required(self):
        for uid,confirmed in [(10,False),(99,True)]:
            with self.assertRaises(ValueError):await self.cmd(self.i,uid,'shared',confirmed)
        self.assertFalse(self.s['consent'])
    async def test_clear_stays_off_after_startup(self):
        core.initialize_owner_answers(self.s,9,{9,10});await self.cmd(self.i,9,'clear',True)
        self.assertFalse(core.initialize_owner_answers(self.s,9,{9,10}));self.assertEqual(self.s['answer_profile']['9'],'off');self.assertNotIn('9',self.s['consent']);self.env['queue_vote_refreshes'].assert_called_once_with(9)
    async def test_private_choice_does_not_share(self):
        await self.cmd(self.i,10,'shared',True);await self.cmd(self.i,10,'private',True)
        self.assertTrue(self.s['channel_tracking']['10']);self.assertFalse(any(self.s[k]['10'] for k in ('share','collection_share','skip_share')))
    async def test_owner_panel_confirmation(self):
        await m.data_admin(self.i);v=self.i.screen['view'];await next(x for x in v.children if x.label=='User 10 (10)').callback(self.i)
        await next(x for x in self.i.screen['view'].children if x.label=='Enable & Share').callback(self.i)
        self.assertFalse(self.s['consent']);self.assertIn('informed agreement',self.i.screen['content'])
        await next(x for x in self.i.screen['view'].children if x.label=='Confirm participant request').callback(self.i)
        self.assertTrue(self.s['share']['10']);self.assertIn('Participant request processed',self.i.screen['content'])
    async def test_personal_menu_no_data_admin_and_direct_contact_notice(self):
        self.assertNotIn('Data Administration',[x.label for x in m.home_view(self.i).children]);self.assertNotIn('contact the bot owner',m.home_text(self.i,'personal'));self.assertIn('Privacy',[x.label for x in m.home_view(self.i).children]);self.assertIn('contact the bot owner directly: **<@9>**',m.privacy_notice_text())
        self.assertNotIn('Data Administration',[x.label for x in m.home_view(test_mobile.Interaction(10),'owner').children])
    def test_no_privacy_command_registration(self):
        self.assertFalse(any(getattr(x,'name',None)=='privacy_command' for x in test_mobile.source.body))

class Status(unittest.IsolatedAsyncioTestCase):
    async def test_status_in_both_views(self):
        f=test_v31.LiveHistory();f.setUp()
        f.ch.fetch_message.side_effect=lambda mid:types.SimpleNamespace(author=types.SimpleNamespace(id=int(f.s['replies'][str(mid)]['user']),bot=False),content=f'Text {mid}',edited_at=object() if mid==1235 else None)
        await m.personal_answer_detail(f.i,'1234',AsyncMock());self.assertIn('Text 1235 · [Open original message](<https://discord.com/channels/1/123/1235>) · Status: Edited',f.i.screen['content']);self.assertIn('Status: Available',f.i.screen['content']);self.assertNotIn('Text 1236',f.i.screen['content'])
        await m.owner_answer_detail(f.i,'1234');self.assertIn('Text 1235 · [Open original message](<https://discord.com/channels/1/123/1235>) · Status: Edited',f.i.screen['content']);self.assertIn('Text 1236 · [Open original message](<https://discord.com/channels/1/123/1236>) · Status: Available',f.i.screen['content'])
    async def test_deleted_removed_not_archived(self):
        f=test_v31.LiveHistory();f.setUp();f.ch.fetch_message.side_effect=f.NotFound();await m.owner_answer_detail(f.i,'1234');self.assertFalse(f.s['replies']);self.assertIn('0 visible',f.i.screen['content'])
