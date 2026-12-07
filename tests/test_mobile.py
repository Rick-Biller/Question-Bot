"""Local interaction layout and navigation tests using a deliberately minimal Discord test double.
Not a Discord API or device test. The real library must be tested after deployment.
"""
import unittest, asyncio, importlib.util, sys, pathlib, types, ast
from unittest.mock import AsyncMock
import core
ROOT=pathlib.Path(__file__).resolve().parents[1]
class Item:
    def __init__(self,**kw):self.__dict__.update(kw);self.values=[]
class View:
    def __init__(self,**kw):self.children=[]
    def add_item(self,x):
        row=getattr(x,'row',0);assert 0<=row<=4
        width=lambda a:5 if isinstance(a,Select) else 1
        assert sum(width(a) for a in self.children if getattr(a,'row',0)==row)+width(x)<=5
        self.children.append(x)
class Select(Item):
    def __init__(self,**kw):
        super().__init__(**kw)
        if 'options' in kw:
            assert 1<=len(kw['options'])<=25
            assert all(1<=len(x.value)<=100 and 1<=len(x.label)<=100 for x in kw['options'])
class Modal(View):
    def add_item(self,x):self.children.append(x);assert len(self.children)<=5
class TextInput(Item):pass
class HTTPException(Exception):pass
class NotFound(HTTPException):pass
fake=types.SimpleNamespace(HTTPException=HTTPException,NotFound=NotFound,ui=types.SimpleNamespace(View=View,Button=Item,Select=Select,Modal=Modal,TextInput=TextInput,UserSelect=Select,RoleSelect=Select,ChannelSelect=Select),SelectOption=Item,ButtonStyle=types.SimpleNamespace(secondary=1,primary=2,danger=3),TextStyle=types.SimpleNamespace(short=1,paragraph=2),ChannelType=types.SimpleNamespace(text=1))
original=sys.modules.get('discord');sys.modules['discord']=fake
try:
    spec=importlib.util.spec_from_file_location('mobile_test_double',ROOT/'mobile.py');mobile=importlib.util.module_from_spec(spec);spec.loader.exec_module(mobile)
finally:
    if original is None:sys.modules.pop('discord',None)
    else:sys.modules['discord']=original
source=ast.parse((ROOT/'bot.py').read_text())
def literal(name):return ast.literal_eval(next(x.value for x in source.body if isinstance(x,ast.Assign) and any(isinstance(t,ast.Name) and t.id==name for t in x.targets)))
class Interaction:
    def __init__(self,uid=9):
        self.user=types.SimpleNamespace(id=uid);self.guild_id=1;self.message=object();self.guild=types.SimpleNamespace(get_member=lambda id:types.SimpleNamespace(display_name=f'User {id}'));self.response=types.SimpleNamespace(is_done=lambda:False,edit_message=AsyncMock(),send_modal=AsyncMock(),defer=AsyncMock());self.edit_original_response=AsyncMock();self.delete_original_response=AsyncMock();self.followup=types.SimpleNamespace(send=AsyncMock());self.is_expired=lambda:False
    @property
    def screen(self):return self.response.edit_message.call_args.kwargs
class MobileTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s=core.fresh();self.b=types.SimpleNamespace(s=self.s,GUILD=1,OWNER=9,PEOPLE={9,10},ACTIONS=literal('ACTIONS'),FIELDS=literal('FIELDS'),can=lambda i,p:i.guild_id==1 and (i.user.id==9 or p=='participant'),participant=lambda i:i.guild_id==1 and i.user.id in (9,10),say=AsyncMock(),execute=AsyncMock(),dashboard=lambda i:'Home',link=lambda r:'https://discord.com/channels/1/'+str(r['channel'])+'/'+str(r['message']),no_mentions=None,client=types.SimpleNamespace(get_channel=lambda id:types.SimpleNamespace(permissions_for=lambda u:types.SimpleNamespace(view_channel=True))))
        mobile.bind(self.b);self.i=Interaction()
    def test_page_bounds(self):
        self.assertEqual(mobile.cut_page(list(range(9)),99),([8],2,3));self.assertEqual(mobile.cut_page([],3),([],0,1))
    async def test_all_sections_fit(self):
        for name in self.b.ACTIONS:
            await mobile.section(self.i,name)
            self.assertTrue(any(getattr(x,'label',None)=='Home' for x in self.i.screen['view'].children))
    async def test_owner_home_and_participant_restrictions(self):
        self.assertEqual(len(mobile.home_view(self.i).children),8)
        v=mobile.home_view(Interaction(10));labels=[getattr(x,'label',None) for x in v.children];self.assertIn('⭐ My saved items',labels);self.assertNotIn('⚙ Settings',labels)
    async def test_all_action_routes(self):
        for name,opts in self.b.ACTIONS.items():
            for _,a,_ in opts:
                await mobile.route(self.i,name,a)
    async def test_next_previous_and_search(self):
        await mobile.browse(self.i,'Questions','pool')
        self.assertIn('Page 1/92',self.i.screen['content']);v=self.i.screen['view'];self.assertTrue(next(x for x in v.children if getattr(x,'label',None)=='Previous').disabled)
        await next(x for x in v.children if getattr(x,'label',None)=='Next').callback(self.i);self.assertIn('Page 2/92',self.i.screen['content'])
        await next(x for x in self.i.screen['view'].children if getattr(x,'label',None)=='Search').callback(self.i);self.assertTrue(self.i.response.send_modal.called)
    async def test_question_detail_actions(self):
        q=mobile.rows_for(self.i,'pool','all','')[0];await mobile.detail(self.i,'Questions','pool',q)
        labels=[getattr(x,'label',None) for x in self.i.screen['view'].children];self.assertIn('Post now',labels);self.assertIn('Edit',labels);self.assertIn('Delete',labels)
        await next(x for x in self.i.screen['view'].children if getattr(x,'label',None)=='Delete').callback(self.i);self.assertIn('Permanently delete',self.i.screen['content']);self.b.execute.assert_not_called()
    async def test_balance_draft_and_default(self):
        await mobile.balance(self.i,dict.fromkeys(core.CATEGORIES,8));await next(x for x in self.i.screen['view'].children if getattr(x,'label',None)=='Restore defaults').callback(self.i)
        self.assertIn('Favorites & basics: **5**',self.i.screen['content']);self.b.execute.assert_not_called()
    async def test_channel_and_permissions_native_select(self):
        await mobile.settings_picker(self.i,'channels');v=self.i.screen['view'];select=v.children[0];select.values=['channel'];await select.callback(self.i);self.assertIsInstance(self.i.screen['view'].children[0],Select)
        await mobile.settings_picker(self.i,'grant',{'key':'u:10','perms':[]});self.assertEqual(len(self.i.screen['view'].children[0].options),len(core.PERMISSIONS));self.b.execute.assert_not_called()
    async def test_menu_owner_guard(self):
        self.assertFalse(await mobile.Panel(self.i).interaction_check(Interaction(10)))
    async def test_private_collection_consent(self):
        with self.assertRaises(ValueError):mobile.rows_for(self.i,'collection','all','','10')
    async def test_skip_filter_identity(self):
        q=next(iter(self.s['questions'].values()));core.commit_post(self.s,{'qid':q['id'],'category':q['category'],'scheduled':False,'per_day':1,'channel':'123','question':q['question']},1234)
        self.s['skip_share']['10']=True;core.skip_event(self.s,1234,10,'uncomfortable');self.assertEqual(len(mobile.rows_for(self.i,'skip','all','','10')),1)
        self.s['skip_share']['10']=False;self.assertEqual(mobile.rows_for(self.i,'skip','all','','10'),[])
    async def test_result_keeps_navigation(self):
        await mobile.result(self.i,'Saved','Settings');self.assertEqual(self.i.edit_original_response.call_args.kwargs['content'],'Saved');self.assertEqual(len(self.i.edit_original_response.call_args.kwargs['view'].children),3)

    def seed_post(self):
        q=next(iter(self.s['questions'].values()))
        core.commit_post(self.s,{'qid':q['id'],'category':q['category'],'scheduled':False,'per_day':1,'channel':'123','question':q['question']},1234)
        return q
    async def test_personal_button_opens_private_hub(self):
        self.seed_post();await mobile.personal_home(self.i,'1234',public=True)
        self.i.response.edit_message.assert_not_called()
        args=self.b.say.call_args.args;self.assertIn('My Menu',args[1]);v=args[2]
        labels=[getattr(x,'label',None) for x in v.children]
        for l in ('This question','Favorite','Remember','My saved items','My favorites','Unanswered','Uncomfortable','Postponed','All my questions','My progress','Close'):
            self.assertIn(l,labels)
        self.assertNotIn('Settings',labels);self.assertNotIn('View participant collection',labels)
    async def test_personal_hub_rejects_nonparticipant(self):
        self.seed_post();other=Interaction(99);await mobile.personal_home(other,'1234',public=True)
        self.assertEqual(len(self.b.say.call_args.args),2);self.assertIn('Only the two participants',self.b.say.call_args.args[1]);other.response.edit_message.assert_not_called()
    async def test_personal_hub_rejects_unknown_or_inaccessible_post(self):
        await mobile.personal_home(self.i,'unknown',public=True)
        self.assertIn('unavailable',self.b.say.call_args.args[1]);self.seed_post()
        self.b.client.get_channel=lambda _:None
        await mobile.personal_home(self.i,'1234',public=True)
        self.assertIn('unavailable',self.b.say.call_args.args[1])
    async def test_personal_hub_favorites_isolated_and_back(self):
        self.seed_post();core.bookmark(self.s,10,'1234','favorite');core.bookmark(self.s,9,'1234','remember')
        await mobile.personal_home(self.i,'1234',public=True);v=self.b.say.call_args.args[2]
        await next(x for x in v.children if getattr(x,'label',None)=='My favorites').callback(self.i)
        self.assertIn('0 results',self.i.screen['content'])
        await next(x for x in self.i.screen['view'].children if getattr(x,'label',None)=='Back').callback(self.i)
        self.assertIn('My Menu',self.i.screen['content'])
        other=Interaction(10);await mobile.personal_home(other,'1234',public=True);v=self.b.say.call_args.args[2]
        await next(x for x in v.children if getattr(x,'label',None)=='My favorites').callback(other)
        self.assertIn('1 results',other.screen['content'])
    async def test_personal_hub_save_current_question(self):
        self.seed_post();await mobile.personal_home(self.i,'1234',public=True);v=self.b.say.call_args.args[2]
        await next(x for x in v.children if getattr(x,'label',None)=='Favorite').callback(self.i)
        self.b.execute.assert_awaited_with(self.i,'bookmark','participant',['favorite','1234',''],nav='Collections')
    async def test_personal_current_question_navigation(self):
        self.seed_post();await mobile.personal_home(self.i,'1234',public=True);v=self.b.say.call_args.args[2]
        await next(x for x in v.children if getattr(x,'label',None)=='This question').callback(self.i)
        self.assertIn('Reply to the original',self.i.screen['content'])
        await next(x for x in self.i.screen['view'].children if getattr(x,'label',None)=='Back').callback(self.i)
        self.assertIn('My Menu',self.i.screen['content'])

    async def test_repeat_public_entry_reuses_existing_private_panel(self):
        self.seed_post();await mobile.personal_home(self.i,'1234',public=True)
        new=Interaction();await mobile.personal_home(new,'1234',public=True)
        self.b.say.assert_awaited_once();new.response.defer.assert_awaited_once_with(thinking=False)
        self.i.edit_original_response.assert_awaited_once();new.response.edit_message.assert_not_called();new.followup.send.assert_not_called()

    async def test_second_participant_has_independent_panel(self):
        self.seed_post();await mobile.personal_home(self.i,'1234',public=True)
        other=Interaction(10);await mobile.personal_home(other,'1234',public=True)
        self.assertEqual(self.b.say.await_count,2);self.i.edit_original_response.assert_not_called()
        self.assertIs(mobile.active_panel(other)[0],other)

    async def test_slash_reuses_panel_and_deletes_ack(self):
        await mobile.open_home(self.i);other=Interaction();other.message=None
        await mobile.open_home(other)
        self.b.say.assert_awaited_once();other.response.defer.assert_awaited_once_with(ephemeral=True,thinking=True)
        self.i.edit_original_response.assert_awaited_once();other.delete_original_response.assert_awaited_once();other.followup.send.assert_not_called()

    async def test_external_skip_confirmation_reuses_panel(self):
        await mobile.open_home(self.i);public=Interaction();entry=await mobile.begin_external(public)
        await mobile.finish_external(public,'Replacement posted',mobile.home_view(public),entry)
        public.response.defer.assert_awaited_once_with(ephemeral=True,thinking=False)
        self.i.edit_original_response.assert_awaited_once();self.assertEqual(self.i.edit_original_response.call_args.kwargs['content'],'Replacement posted')
        public.edit_original_response.assert_not_called();public.followup.send.assert_not_called()

    async def test_external_skip_without_panel_edits_initial_ack(self):
        public=Interaction();entry=await mobile.begin_external(public)
        await mobile.finish_external(public,'Replacement posted',mobile.home_view(public),entry)
        self.assertIsNone(entry);public.response.defer.assert_awaited_once_with(ephemeral=True,thinking=True)
        public.edit_original_response.assert_awaited_once();public.followup.send.assert_not_called()

    async def test_permission_error_stays_in_same_panel(self):
        other=Interaction(10);await mobile.route(other,'Settings','balance')
        self.assertIn('Permission denied',other.screen['content']);self.b.say.assert_not_called();other.followup.send.assert_not_called()

    async def test_expired_panel_allows_fresh_private_entry(self):
        await mobile.open_home(self.i);self.i.is_expired=lambda:True
        new=Interaction();await mobile.open_home(new)
        self.assertEqual(self.b.say.await_count,2);self.i.edit_original_response.assert_not_called()

    async def test_closed_panel_does_not_reopen_on_stale_modal(self):
        await mobile.open_home(self.i);v=mobile.active_panel(self.i)[1];cb=AsyncMock()
        modal=mobile.Entry(self.i,'Test',[('Value','a',False,True)],cb)
        close=next(x for x in v.children if getattr(x,'label',None)=='Close');j=Interaction();await close.callback(j)
        j.delete_original_response.assert_awaited_once();self.assertIsNone(mobile.active_panel(j))
        k=Interaction();modal.fields[0].value='b';await modal.on_submit(k);cb.assert_not_called();k.response.defer.assert_awaited_once_with(thinking=False)

    async def test_detached_modal_result_reuses_panel(self):
        await mobile.open_home(self.i);j=Interaction();j.message=None
        await mobile.result(j,'Saved','Settings')
        self.i.edit_original_response.assert_awaited_once();self.assertEqual(self.i.edit_original_response.call_args.kwargs['content'],'Saved');j.delete_original_response.assert_awaited_once();j.followup.send.assert_not_called()

    async def test_public_message_cannot_receive_private_panel_edit(self):
        i=Interaction();i.message=types.SimpleNamespace(flags=types.SimpleNamespace(ephemeral=False))
        with self.assertRaises(RuntimeError):await mobile.display(i,'private text',mobile.home_view(i))
        i.response.edit_message.assert_not_called();i.edit_original_response.assert_not_called()

    async def test_dismissed_panel_falls_back_to_private_followup(self):
        await mobile.open_home(self.i);self.i.edit_original_response.side_effect=NotFound()
        j=Interaction();await mobile.open_panel(j,'New',mobile.home_view(j))
        self.assertTrue(j.followup.send.call_args.kwargs['ephemeral']);j.edit_original_response.assert_not_called();j.response.edit_message.assert_not_called()

    async def test_old_panel_button_is_silently_rejected(self):
        await mobile.open_home(self.i);old=mobile.active_panel(self.i)[1]
        j=Interaction();await mobile.open_home(j)
        k=Interaction();self.assertFalse(await old.interaction_check(k));k.response.defer.assert_awaited_once_with(thinking=False)
