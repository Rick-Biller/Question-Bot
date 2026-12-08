"""Local interaction layout and navigation tests using a deliberately minimal Discord test double.
Not a Discord API or device test. The real library must be tested after deployment.
"""
import unittest, asyncio, importlib.util, sys, pathlib, types, ast
from unittest.mock import AsyncMock
import core
import presentation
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
fake=types.SimpleNamespace(HTTPException=HTTPException,NotFound=NotFound,ui=types.SimpleNamespace(View=View,Button=Item,Select=Select,Modal=Modal,TextInput=TextInput,UserSelect=Select,RoleSelect=Select,ChannelSelect=Select),SelectOption=Item,ButtonStyle=types.SimpleNamespace(secondary=1,primary=2,danger=3,success=4),TextStyle=types.SimpleNamespace(short=1,paragraph=2),ChannelType=types.SimpleNamespace(text=1))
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
        self.s=core.fresh();self.b=types.SimpleNamespace(s=self.s,GUILD=1,OWNER=9,PEOPLE={9,10},ACTIONS=literal('ACTIONS'),FIELDS=literal('FIELDS'),can=lambda i,p:i.guild_id==1 and (i.user.id==9 or p=='participant'),participant=lambda i:i.guild_id==1 and i.user.id in (9,10),say=AsyncMock(),execute=AsyncMock(),dashboard=lambda i:'Home',link=lambda r:'https://discord.com/channels/1/'+str(r['channel'])+'/'+str(r['message']),no_mentions=None,client=types.SimpleNamespace(get_channel=lambda id:types.SimpleNamespace(permissions_for=lambda u:types.SimpleNamespace(view_channel=True,read_message_history=True))))
        env={'s':self.s,'core':core,'participant':self.b.participant,'lock':asyncio.Lock(),'channel':AsyncMock(return_value=self.b.client.get_channel(123)),'persist':AsyncMock()}
        node=next(x for x in source.body if getattr(x,'name',None)=='save_collection_item');exec(compile(ast.Module(body=[node],type_ignores=[]),'bot.py','exec'),env)
        self.b.save_collection_item=env['save_collection_item']
        mobile.bind(self.b);self.i=Interaction()
    def test_page_bounds(self):
        self.assertEqual(mobile.cut_page(list(range(9)),99),([8],2,3));self.assertEqual(mobile.cut_page([],3),([],0,1))
    async def test_all_sections_fit(self):
        for name in self.b.ACTIONS:
            await mobile.section(self.i,name)
            self.assertTrue(any(getattr(x,'label',None)=='Home' for x in self.i.screen['view'].children))
    async def test_owner_home_and_participant_restrictions(self):
        self.assertEqual(len(mobile.home_view(self.i).children),6)
        self.assertEqual(len(mobile.home_view(self.i,'owner').children),9)
        v=mobile.home_view(Interaction(10));labels=[getattr(x,'label',None) for x in v.children];self.assertIn('My Saved Items',labels);self.assertNotIn('Settings',labels)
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
        await mobile.settings_picker(self.i,'channels');v=self.i.screen['view'];button=next(x for x in v.children if x.label=='Question channel');await button.callback(self.i);self.assertIsInstance(self.i.screen['view'].children[0],Select)
        await mobile.settings_picker(self.i,'grant',{'key':'u:10','perms':[]});self.assertEqual(len(self.i.screen['view'].children[0].options),len(core.PERMISSIONS)-1);self.b.execute.assert_not_called()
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
        args=self.i.edit_original_response.call_args.kwargs;self.assertIn('My Menu',args['content']);v=args['view']
        labels=[getattr(x,'label',None) for x in v.children]
        for l in ('This question','My Questions','My Saved Items','My Progress','Close'):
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
        await mobile.personal_home(self.i,'1234',public=True);v=mobile.active_panel(self.i)[1]
        await next(x for x in v.children if x.label=='My Saved Items').callback(self.i)
        await next(x for x in self.i.screen['view'].children if x.label=='My Favorites').callback(self.i)
        self.assertIn('0 results',self.i.screen['content'])
        await next(x for x in self.i.screen['view'].children if getattr(x,'label',None)=='Back').callback(self.i)
        self.assertIn('My Saved Items',self.i.screen['content'])
        await next(x for x in self.i.screen['view'].children if x.label=='Back').callback(self.i)
        self.assertIn('My Menu',self.i.screen['content'])
        other=Interaction(10);await mobile.personal_home(other,'1234',public=True);v=mobile.active_panel(other)[1]
        await next(x for x in v.children if x.label=='My Saved Items').callback(other)
        await next(x for x in other.screen['view'].children if x.label=='My Favorites').callback(other)
        self.assertIn('1 results',other.screen['content'])
    async def test_personal_hub_no_duplicate_bookmark_buttons(self):
        self.seed_post();await mobile.personal_home(self.i,'1234',public=True);v=mobile.active_panel(self.i)[1]
        self.assertFalse({'Save','Unsave','Favorite','Unfavorite'} & {x.label for x in v.children})
        self.assertFalse(self.s['collections'])
    async def test_personal_current_question_navigation(self):
        self.seed_post();await mobile.personal_home(self.i,'1234',public=True);v=mobile.active_panel(self.i)[1]
        await next(x for x in v.children if getattr(x,'label',None)=='This question').callback(self.i)
        self.assertIn('Reply to the original',self.i.screen['content'])
        await next(x for x in self.i.screen['view'].children if getattr(x,'label',None)=='Back').callback(self.i)
        self.assertIn('My Menu',self.i.screen['content'])

    async def test_repeat_public_entry_retires_old_panel(self):
        self.seed_post();await mobile.personal_home(self.i,'1234',public=True)
        new=Interaction();await mobile.personal_home(new,'1234',public=True)
        self.b.say.assert_not_awaited();new.response.defer.assert_awaited_once_with(ephemeral=True,thinking=True)
        self.i.edit_original_response.assert_awaited_once();self.i.delete_original_response.assert_awaited_once();new.edit_original_response.assert_awaited_once();new.response.edit_message.assert_not_called();new.followup.send.assert_not_called();self.assertIs(mobile.active_panel(new)[0],new)

    async def test_second_participant_has_independent_panel(self):
        self.seed_post();await mobile.personal_home(self.i,'1234',public=True)
        other=Interaction(10);await mobile.personal_home(other,'1234',public=True)
        self.b.say.assert_not_awaited();self.i.edit_original_response.assert_awaited_once()
        self.assertIs(mobile.active_panel(other)[0],other)

    async def test_slash_retires_old_panel_and_displays_new(self):
        await mobile.open_home(self.i);other=Interaction();other.message=None
        await mobile.open_home(other)
        self.b.say.assert_not_awaited();other.response.defer.assert_awaited_once_with(ephemeral=True,thinking=True)
        self.i.edit_original_response.assert_awaited_once();self.i.delete_original_response.assert_awaited_once();other.edit_original_response.assert_awaited_once();other.delete_original_response.assert_not_awaited();other.followup.send.assert_not_called()

    async def test_external_skip_confirmation_reuses_panel(self):
        await mobile.open_home(self.i);public=Interaction();entry=await mobile.begin_external(public)
        await mobile.finish_external(public,'Replacement posted',mobile.home_view(public),entry)
        public.response.defer.assert_awaited_once_with(ephemeral=True,thinking=False)
        self.assertEqual(self.i.edit_original_response.await_count,2);self.assertEqual(self.i.edit_original_response.call_args.kwargs['content'],'Replacement posted')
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
        self.b.say.assert_not_awaited();self.i.edit_original_response.assert_awaited_once()

    async def test_closed_panel_does_not_reopen_on_stale_modal(self):
        await mobile.open_home(self.i);v=mobile.active_panel(self.i)[1];cb=AsyncMock()
        modal=mobile.Entry(self.i,'Test',[('Value','a',False,True)],cb)
        close=next(x for x in v.children if getattr(x,'label',None)=='Close');j=Interaction();await close.callback(j)
        j.delete_original_response.assert_awaited_once();self.assertIsNone(mobile.active_panel(j))
        k=Interaction();modal.fields[0].value='b';await modal.on_submit(k);cb.assert_not_called();k.response.defer.assert_awaited_once_with(thinking=False)

    async def test_detached_modal_result_reuses_panel(self):
        await mobile.open_home(self.i);j=Interaction();j.message=None
        await mobile.result(j,'Saved','Settings')
        self.assertEqual(self.i.edit_original_response.await_count,2);self.assertEqual(self.i.edit_original_response.call_args.kwargs['content'],'Saved');j.delete_original_response.assert_awaited_once();j.followup.send.assert_not_called()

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

    async def test_split_home_owner_also_personal(self):
        for scope,groups in [('personal',mobile.PERSONAL_GROUPS),('owner',mobile.OWNER_GROUPS)]:
            v=mobile.home_view(self.i,scope)
            self.assertEqual({x.label for x in v.children},{mobile.GROUPS[g] for g in groups}|{'Home','Close'}|({'My Progress','Privacy'} if scope=='personal' else set()))
        for name in mobile.PERSONAL_GROUPS:
            self.assertTrue(all(p=='participant' for _,_,p in self.b.ACTIONS[name]))
        for name in mobile.OWNER_GROUPS:
            self.assertTrue(all(p!='participant' for _,_,p in self.b.ACTIONS[name]))

    async def test_owner_entry_denied_to_plain_participant(self):
        other=Interaction(10);await mobile.open_home(other,'owner')
        self.assertIn('do not have access',self.b.say.call_args.args[1]);self.assertIsNone(mobile.active_panel(other))

    async def test_staff_has_only_granted_groups_and_actions(self):
        self.b.can=lambda i,p:i.guild_id==1 and (i.user.id==9 or i.user.id==10 and p in ('participant','schedule'))
        staff=Interaction(10);await mobile.open_home(staff,'owner');v=mobile.active_panel(staff)[1]
        self.assertEqual({x.label for x in v.children},{'Schedule','Home','Close'})
        await next(x for x in v.children if x.label=='Schedule').callback(staff)
        self.assertEqual({x.label for x in staff.screen['view'].children},{'Start / restart','Extend','Pause','Resume','Stop','Posting settings','Recover failed post','Home','Close'})
        await mobile.route(staff,'Settings','balance');self.assertIn('Permission denied',staff.screen['content'])
        self.b.execute.assert_not_called()

    async def test_switch_owner_and_personal_replaces_one_panel(self):
        await mobile.open_home(self.i,'owner');old=mobile.active_panel(self.i)[1]
        j=Interaction();j.message=None;await mobile.open_home(j)
        self.b.say.assert_not_awaited();self.i.delete_original_response.assert_awaited_once();j.edit_original_response.assert_awaited_once()
        self.assertEqual(mobile.active_panel(j)[1].scope,'personal');self.assertFalse(await old.interaction_check(Interaction()))
        self.assertEqual({x.label for x in mobile.active_panel(j)[1].children},{'My Questions','My Saved Items','Home','Close','My Progress','Privacy'})

    async def test_question_shortcut_switches_to_personal(self):
        self.seed_post();await mobile.open_home(self.i,'owner')
        j=Interaction();await mobile.personal_home(j,'1234',public=True)
        v=mobile.active_panel(j)[1];self.assertEqual(v.scope,'personal')
        await next(x for x in v.children if x.label=='Home').callback(j)
        self.assertEqual({x.label for x in j.screen['view'].children},{'My Questions','My Saved Items','Home','Close','My Progress','Privacy'})
        self.b.say.assert_not_awaited();j.followup.send.assert_not_called()

    async def test_owner_result_home_stays_owner(self):
        await mobile.open_home(self.i,'owner');await mobile.result(self.i,'Saved','Settings')
        v=mobile.active_panel(self.i)[1];self.assertEqual(v.scope,'owner')
        await next(x for x in v.children if x.label=='Home').callback(self.i)
        self.assertIn('Settings',[x.label for x in self.i.screen['view'].children]);self.assertNotIn('My Saved Items',[x.label for x in self.i.screen['view'].children])

    async def test_collection_owner_permission_and_personal_sharing(self):
        self.b.can=lambda i,p:i.guild_id==1 and (i.user.id==9 or i.user.id==10 and p in ('participant','permissions','dashboard'))
        self.assertFalse(mobile.permitted(Interaction(10),'grant'));self.assertFalse(mobile.permitted(Interaction(10),'owner_collection'))
        self.assertTrue(mobile.permitted(Interaction(10),'collection_share'));self.assertTrue(mobile.permitted(Interaction(10),'skip_share'))
        self.assertFalse(mobile.action_allowed(Interaction(10),'grant','participant'))
        await mobile.route(self.i,'Collections','owner_collection');self.assertIn('Permission denied',self.i.screen['content'])

    async def test_revoked_owner_panel_cannot_be_used(self):
        self.b.can=lambda i,p:i.guild_id==1 and p in ('participant','schedule')
        staff=Interaction(10);await mobile.open_home(staff,'owner');v=mobile.active_panel(staff)[1]
        self.b.can=lambda i,p:p=='participant'
        self.assertFalse(await v.interaction_check(Interaction(10)))

    async def test_personal_progress_back_stays_personal(self):
        await mobile.open_home(self.i);await mobile.result(self.i,'Progress','Our Answers')
        v=mobile.active_panel(self.i)[1];await next(x for x in v.children if x.label=='Home').callback(self.i)
        self.assertNotIn('Settings',[x.label for x in self.i.screen['view'].children])

    def test_slash_registration_and_attachment_split(self):
        commands={}
        for node in source.body:
            if isinstance(node,ast.AsyncFunctionDef):
                for deco in node.decorator_list:
                    if isinstance(deco,ast.Call) and isinstance(deco.func,ast.Attribute) and deco.func.attr=='command':
                        name=next(k.value.value for k in deco.keywords if k.arg=='name');commands[name]=[arg.arg for arg in node.args.args]
        self.assertEqual(commands,{'menu':['i'],'owner':['i','question_file']})

    async def test_button_only_sections_all_actions_reachable(self):
        original=mobile.route
        route=AsyncMock();mobile.route=route
        try:
            for name,opts in self.b.ACTIONS.items():
                if name in mobile.PERSONAL_GROUPS:continue  # Personal task groups covered by direct personal home and data-control tests.
                await mobile.section(self.i,name)
                views=[self.i.screen['view']];direct=[]
                if name in mobile.SECTION_GROUPS:
                    root=views[0];views=[]
                    for button in root.children:
                        if button.label not in ('Home','Back','Close'):
                            await button.callback(self.i)
                            if name=='Questions' and button.label=='Reset Questions':
                                route.assert_awaited_with(self.i,'Questions','recycle');direct.append('recycle')
                            else:views.append(self.i.screen['view'])
                more=next((x for x in views[0].children if getattr(x,'label','')=='More actions'),None)
                if more:
                    await more.callback(self.i);views.append(self.i.screen['view'])
                    self.assertIn('Actions 2/2',self.i.screen['content'])
                    prev=next(x for x in views[-1].children if x.label=='Previous actions')
                    await prev.callback(self.i);self.assertIn('Actions 1/2',self.i.screen['content'])
                route.reset_mock()
                for v in views:
                    self.assertFalse(any(isinstance(x,Select) for x in v.children))
                    for button in v.children:
                        if button.label not in ('Home','Back','Close','More actions','Previous actions'):
                            self.assertLessEqual(len(button.label),80)
                            await button.callback(self.i)
                self.assertCountEqual(direct+[c.args[2] for c in route.await_args_list],[a for _,a,_ in opts])
        finally:mobile.route=original

    async def test_direct_personal_home_buttons(self):
        self.seed_post();v=mobile.home_view(self.i)
        for section,label,expected in [('My Saved Items','My Favorites','favorite'),('My Saved Items','Saved Items','remember'),('My Questions','Unanswered','unanswered'),('My Questions','Uncomfortable','uncomfortable'),('My Questions','Postponed','postponed')]:
            await next(x for x in v.children if x.label==section).callback(self.i)
            await next(x for x in self.i.screen['view'].children if x.label==label).callback(self.i)
            self.assertIn(expected.title(),self.i.screen['content'])
            self.assertEqual(self.i.screen['view'].scope,'personal')
        await next(x for x in v.children if x.label=='My Progress').callback(self.i)
        self.b.execute.assert_awaited_with(self.i,'progress','participant',[],nav='Our Answers')

    async def test_question_browser_direct_open_and_filter(self):
        await mobile.browse(self.i,'Questions','pool')
        v=self.i.screen['view'];self.assertFalse(any(isinstance(x,Select) for x in v.children))
        await next(x for x in v.children if x.label=='Open question 1').callback(self.i)
        self.assertIn(next(iter(self.s['questions'].values()))['question'],self.i.screen['content'])
        await next(x for x in self.i.screen['view'].children if x.label=='Back').callback(self.i)
        await next(x for x in self.i.screen['view'].children if x.label=='Filter').callback(self.i)
        v=self.i.screen['view'];self.assertFalse(any(isinstance(x,Select) for x in v.children))
        await next(x for x in v.children if x.label=='Available').callback(self.i)
        self.assertIn('Available',self.i.screen['content']);self.assertIn('365 results',self.i.screen['content'])

    async def test_skip_mode_buttons_dispatch(self):
        for label,value in [('One person','one'),('Both people','both'),('Vote skip','vote')]:
            await mobile.route(self.i,'Settings','skip_mode');v=self.i.screen['view']
            self.assertFalse(any(isinstance(x,Select) for x in v.children))
            await next(x for x in v.children if x.label==label).callback(self.i)
            self.b.execute.assert_awaited_with(self.i,'skip_mode','skip_settings',[value],nav='Settings')

    async def test_schedule_buttons_keep_draft_until_save(self):
        await mobile.timing(self.i,dict(self.s['settings']))
        await next(x for x in self.i.screen['view'].children if x.label=='Default duration').callback(self.i)
        await next(x for x in self.i.screen['view'].children if x.label=='90 days').callback(self.i)
        await next(x for x in self.i.screen['view'].children if x.label=='Questions per day').callback(self.i)
        await next(x for x in self.i.screen['view'].children if x.label=='2').callback(self.i)
        await next(x for x in self.i.screen['view'].children if x.label=='Posting time').callback(self.i)
        await next(x for x in self.i.screen['view'].children if x.label=='8:00 PM').callback(self.i)
        self.b.execute.assert_not_called()
        await next(x for x in self.i.screen['view'].children if x.label=='Save schedule').callback(self.i)
        self.b.execute.assert_awaited_with(self.i,'timing','schedule',['20:00','America/New_York','90','2'],nav='Schedule')

    async def test_appearance_buttons_keep_draft(self):
        await mobile.appearance(self.i,dict(self.s['settings']))
        await next(x for x in self.i.screen['view'].children if x.label=='Preset colors').callback(self.i)
        await next(x for x in self.i.screen['view'].children if x.label=='Aqua').callback(self.i)
        await next(x for x in self.i.screen['view'].children if x.label=='Plain text').callback(self.i)
        self.b.execute.assert_not_called()
        await next(x for x in self.i.screen['view'].children if x.label=='Save').callback(self.i)
        self.b.execute.assert_awaited_with(self.i,'appearance','appearance',presentation.values({**self.s['settings'],'color':'00FFFF','mode':'text'}),nav='Settings')

    async def test_test_post_executes_immediately_without_confirmation(self):
        await mobile.route(self.i,'Settings','test')
        self.b.execute.assert_awaited_once_with(self.i,'test','post',[],nav='Settings')

    async def test_appearance_test_draft_and_restore_defaults(self):
        draft={**self.s['settings'],'mode':'text','footer':'Sample footer'}
        await mobile.appearance(self.i,draft)
        await next(x for x in self.i.screen['view'].children if x.label=='Test draft').callback(self.i)
        self.b.execute.assert_awaited_once_with(self.i,'test','post',presentation.values(draft),nav='Settings')
        await next(x for x in self.i.screen['view'].children if x.label=='Restore default').callback(self.i)
        self.assertIn('Format: **embed**',self.i.screen['content']);self.assertIn('Footer: None',self.i.screen['content'])

    async def test_balance_buttons_adjust_one_weight(self):
        await mobile.balance(self.i,dict(core.DEFAULT_WEIGHTS))
        await next(x for x in self.i.screen['view'].children if x.label=='Romance (5)').callback(self.i)
        await next(x for x in self.i.screen['view'].children if x.label=='9').callback(self.i)
        self.assertIn('Romance & attraction: **9**',self.i.screen['content']);self.b.execute.assert_not_called()
        await next(x for x in self.i.screen['view'].children if x.label=='Save').callback(self.i)
        weights={**core.DEFAULT_WEIGHTS,'romance':9}
        self.b.execute.assert_awaited_with(self.i,'balance','balance',[','.join(str(weights[c]) for c in core.CATEGORIES)],nav='Settings')

    async def test_question_editor_category_button_opens_form(self):
        await mobile.question_form(self.i,'Questions','add')
        v=self.i.screen['view'];self.assertFalse(any(isinstance(x,Select) for x in v.children))
        await next(x for x in v.children if x.label=='Intimacy').callback(self.i)
        self.i.response.send_modal.assert_awaited_once()
        modal=self.i.response.send_modal.call_args.args[0]
        self.assertEqual(modal.fields[1].default,'yes')

    def test_no_generic_selects_except_permission_multiselect(self):
        tree=ast.parse((ROOT/'mobile.py').read_text())
        calls=[n for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='select']
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0].args[0].value,'Select allowed features')
        self.assertTrue(any(k.arg=='multi' and k.value.value is True for k in calls[0].keywords))
        self.assertFalse(any(isinstance(n,ast.ClassDef) and n.name=='PostponeView' for n in source.body))
        cls=next(n for n in source.body if isinstance(n,ast.ClassDef) and n.name=='DeclineView')
        callback=next(n for n in cls.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='postpone_button')
        self.assertTrue(any(isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='handle' and any(isinstance(a,ast.Constant) and a.value=='postpone' for a in n.args) for n in ast.walk(callback)))

    async def test_owner_ack_before_waiting_for_menu_lock(self):
        i=Interaction();i.message=None
        gate=asyncio.Lock();await gate.acquire();mobile.ENTRY_LOCKS[mobile.panel_key(i)]=gate
        task=asyncio.create_task(mobile.open_home(i,'owner'))
        await asyncio.sleep(0)
        i.response.defer.assert_awaited_once_with(ephemeral=True,thinking=True)
        i.edit_original_response.assert_not_awaited()
        gate.release();await task
        self.assertIn('Owner / Staff Menu',i.edit_original_response.call_args.kwargs['content'])
        self.assertEqual(i.edit_original_response.call_args.kwargs['attachments'],[])

    async def test_public_entry_ack_before_waiting_for_menu_lock(self):
        i=Interaction();gate=asyncio.Lock();await gate.acquire();mobile.ENTRY_LOCKS[mobile.panel_key(i)]=gate
        task=asyncio.create_task(mobile.open_panel(i,'Question tools',mobile.home_view(i)))
        await asyncio.sleep(0)
        i.response.defer.assert_awaited_once_with(ephemeral=True,thinking=True)
        i.edit_original_response.assert_not_awaited();gate.release();await task
        self.assertEqual(i.edit_original_response.call_args.kwargs['content'],'Question tools')

    async def test_explicit_command_does_not_reuse_dismissed_message(self):
        await mobile.open_home(self.i,'owner')
        self.i.delete_original_response.side_effect=NotFound()
        j=Interaction();j.message=None
        await mobile.open_home(j,'owner')
        j.response.defer.assert_awaited_once();j.edit_original_response.assert_awaited_once()
        self.assertIs(mobile.active_panel(j)[0],j)
        j.followup.send.assert_not_called()

    async def test_export_file_is_separate_and_has_no_menu(self):
        self.i.message=types.SimpleNamespace(flags=types.SimpleNamespace(ephemeral=True))
        file=object()
        await mobile.result(self.i,'Export reply links','Our Answers',file)
        self.assertEqual(self.i.edit_original_response.call_args.kwargs['attachments'],[])
        self.i.followup.send.assert_awaited_once()
        self.assertIs(self.i.followup.send.call_args.kwargs['file'],file)
        self.assertTrue(self.i.followup.send.call_args.kwargs['ephemeral'])
        self.assertNotIn('view',self.i.followup.send.call_args.kwargs)
        self.i.followup.send.reset_mock()
        await mobile.home(self.i,'personal')
        self.assertEqual(self.i.edit_original_response.call_args.kwargs['attachments'],[])
        self.i.followup.send.assert_not_called()

    async def test_real_private_history_pages_clear_attachments_without_export(self):
        self.seed_post();self.s['posts']['1234']['postponed']=True
        self.s['consent']['9']=True;core.decline(self.s,1234,9,123)
        core.bookmark(self.s,9,'1234','favorite');core.bookmark(self.s,9,'1234','remember')
        self.i.message=types.SimpleNamespace(flags=types.SimpleNamespace(ephemeral=True),attachments=[object()])
        for label in ('Postponed','Unanswered','Uncomfortable','My Favorites','Saved Items'):
            self.i.response.defer.reset_mock()
            v=mobile.home_view(self.i)
            section='My Saved Items' if label in ('My Favorites','Saved Items') else 'My Questions'
            await next(x for x in v.children if x.label==section).callback(self.i)
            self.i.response.defer.reset_mock()
            v=self.i.edit_original_response.call_args.kwargs['view']
            await next(x for x in v.children if x.label==label).callback(self.i)
            kw=self.i.edit_original_response.call_args.kwargs
            self.assertIn('1 results',kw['content']);self.assertEqual(kw['attachments'],[])
            self.i.response.defer.assert_awaited_once_with(thinking=False)
            self.i.followup.send.assert_not_called();self.b.execute.assert_not_called()

    async def test_export_reply_links_requires_confirmation(self):
        await mobile.route(self.i,'Our Answers','aexport')
        self.assertIn('Export reply links as CSV?',self.i.screen['content'])
        self.b.execute.assert_not_called()
        await next(x for x in self.i.screen['view'].children if x.label=='Confirm').callback(self.i)
        self.b.execute.assert_awaited_once_with(self.i,'aexport','participant',[],nav='Our Answers')

    async def test_database_save_can_run_off_event_loop(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            store=core.Store(str(pathlib.Path(tmp)/'db.sqlite3'))
            try:
                store.state['settings']['days']=17
                await asyncio.to_thread(store.save)
                other=core.Store(str(pathlib.Path(tmp)/'db.sqlite3'))
                try:self.assertEqual(other.state['settings']['days'],17)
                finally:other.close()
            finally:store.close()
