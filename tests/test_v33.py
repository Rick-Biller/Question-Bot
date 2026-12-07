"""v3.3 regressions: real production code executed with mocked Discord transport."""
import ast, asyncio, logging, tempfile, types, unittest
from unittest.mock import AsyncMock
import core, test_mobile, test_v23, test_v32
m=test_mobile.mobile

class Defaults(unittest.TestCase):
    def test_owner_defaults_only_once(self):
        s=core.fresh();self.assertTrue(core.initialize_owner_answers(s,9,{9,10}))
        for key in ('consent','share','channel_tracking','skip_share','collection_share'):
            self.assertTrue(s[key]['9']);self.assertNotIn('10',s[key])
        self.assertFalse(core.initialize_owner_answers(s,9,{9,10}));core.revoke(s,9)
        self.assertFalse(core.initialize_owner_answers(s,9,{9,10}));self.assertNotIn('9',s['consent'])
    def test_owner_not_participant(self):
        s=core.fresh();self.assertFalse(core.initialize_owner_answers(s,99,{9,10}));self.assertFalse(s['consent'])
    def test_consolidated_choice_and_revoke(self):
        s=core.fresh();core.configure_answer_profile(s,10,True)
        for k in ('consent','channel_tracking','share','skip_share','collection_share'):self.assertTrue(s[k]['10'])
        core.configure_answer_profile(s,10,False)
        for k in ('share','skip_share','collection_share'):self.assertFalse(s[k]['10'])
        self.assertTrue(s['channel_tracking']['10']);core.revoke(s,10);self.assertEqual(s['answer_profile']['10'],'off')
    def test_scope_repair_when_question_channel_configured(self):
        s=core.fresh();core.initialize_owner_answers(s,9,{9,10});s['settings']['channel']=123
        self.assertTrue(core.refresh_answer_scopes(s,{9,10}));self.assertEqual(s['answer_recovery']['9']['channel'],'123');self.assertNotIn('10',s['answer_recovery']);self.assertFalse(core.refresh_answer_scopes(s,{9,10}))
    def test_owner_opt_out_persists_across_sqlite_restart(self):
        with tempfile.TemporaryDirectory() as d:
            store=core.Store(d+'/state.db');core.initialize_owner_answers(store.state,9,{9,10});core.revoke(store.state,9);store.save();store.close();store=core.Store(d+'/state.db');self.assertFalse(core.initialize_owner_answers(store.state,9,{9,10}));self.assertFalse(store.state['consent']);store.close()
    def test_intents_requested_by_actual_constructor(self):
        node=next(x for x in test_mobile.source.body if getattr(x,'name',None)=='Client')
        fn=next(x for x in node.body if getattr(x,'name',None)=='__init__')
        class Base:
            def __init__(self,**kw):self.kw=kw
        env={'Base':Base,'discord':types.SimpleNamespace(Intents=types.SimpleNamespace(none=lambda:types.SimpleNamespace(guilds=False,guild_messages=False,message_content=False))),'no_mentions':None,'app_commands':types.SimpleNamespace(CommandTree=lambda x:None)}
        cls=ast.ClassDef(name='Client',bases=[ast.Name(id='Base',ctx=ast.Load())],keywords=[],body=[fn],decorator_list=[],type_params=[]);exec(compile(ast.fix_missing_locations(ast.Module(body=[cls],type_ignores=[])),'bot.py','exec'),env)
        c=env['Client']();self.assertTrue(c.kw['intents'].guild_messages);self.assertTrue(c.kw['intents'].message_content);self.assertIsNone(c.kw['max_messages'])

class Flow(unittest.IsolatedAsyncioTestCase):
    async def test_owner_upgrade_recovery_both_menus(self):
        f=test_v32.Recovery();f.setUp();core.initialize_owner_answers(f.s,9,{9,10});f.msg(1235);f.msg(1236,uid=10)
        await m.browse(f.i,'Our Answers','posts','answered',action='revisit');self.assertIn('1 results',f.i.screen['content']);self.assertEqual(set(f.s['replies']),{'1235'})
        await m.owner_answer_history(f.i);self.assertIn('1 visible reply(s)',f.i.screen['content']);self.assertNotIn('1236',f.s['replies'])
        core.configure_answer_profile(f.s,10,True);await m.owner_answer_history(f.i);self.assertIn('2 visible reply(s)',f.i.screen['content']);self.assertEqual(len(core.personal_replies(f.s,9)),1)
    async def test_message_handler_after_upgrade_persisted(self):
        f=test_v32.Recovery();f.setUp();core.initialize_owner_answers(f.s,9,{9,10});core.configure_answer_profile(f.s,10,True)
        node=next(x for x in test_mobile.source.body if getattr(x,'name',None)=='Client');fn=next(x for x in node.body if getattr(x,'name',None)=='on_message');env=dict(s=f.s,core=core,GUILD=1,PEOPLE={9,10},logging=logging,discord=f.fake,lock=asyncio.Lock(),persist=AsyncMock());exec(compile(ast.Module(body=[fn],type_ignores=[]),'bot.py','exec'),env)
        def msg(mid,uid):return types.SimpleNamespace(id=mid,guild=types.SimpleNamespace(id=1),author=types.SimpleNamespace(id=uid,bot=False),channel=types.SimpleNamespace(id=123),type=0,content='Test')
        await env['on_message'](None,msg(1235,9));await env['on_message'](None,msg(1236,10));f.next_post();await env['on_message'](None,msg(1301,9));self.assertEqual({k:r['post'] for k,r in f.s['replies'].items()},{'1235':'1234','1236':'1234','1301':'1300'});self.assertEqual(env['persist'].await_count,3)
        await m.browse(f.i,'Our Answers','posts','answered',action='revisit');self.assertIn('2 results',f.i.screen['content']);await m.owner_answer_history(f.i);self.assertIn('2 results',f.i.screen['content']);self.assertIn('2 visible reply(s)',f.i.screen['content']);self.assertTrue(all('content' not in x for x in f.s['replies'].values()))
    async def test_recovered_normal_text_visible_in_both_menus(self):
        f=test_v32.Recovery();f.setUp();core.initialize_owner_answers(f.s,9,{9,10});core.configure_answer_profile(f.s,10,True);f.msg(1235);f.msg(1236,uid=10)
        f.fake.NotFound=type('NotFound',(Exception,),{});f.fake.utils=types.SimpleNamespace(escape_markdown=lambda x:x,escape_mentions=lambda x:x)
        f.ch.fetch_message=AsyncMock(side_effect=lambda mid:types.SimpleNamespace(author=types.SimpleNamespace(id=9 if mid==1235 else 10,bot=False),content='Testing' if mid==1235 else 'Other answer'))
        node=next(x for x in test_mobile.source.body if getattr(x,'name',None)=='live_answer');exec(compile(ast.Module(body=[node],type_ignores=[]),'bot.py','exec'),f.env);f.b.live_answer=f.env['live_answer']
        await m.browse(f.i,'Our Answers','posts','answered',action='revisit');self.assertIn('1 results',f.i.screen['content']);await next(x for x in f.i.screen['view'].children if x.label=='My Answers 1').callback(f.i);self.assertIn('Testing',f.i.screen['content']);self.assertNotIn('Other answer',f.i.screen['content'])
        await m.owner_answer_detail(f.i,'1234');self.assertIn('Testing',f.i.screen['content']);self.assertIn('Other answer',f.i.screen['content']);self.assertLess(f.i.screen['content'].index('Testing'),f.i.screen['content'].index('Other answer'));self.assertNotIn('Testing',str(f.s['replies']))
    async def test_setup_button_removed_for_initialized_owner(self):
        f=test_v32.Recovery();f.setUp();core.initialize_owner_answers(f.s,9,{9,10});await m.personal_area(f.i,'questions');labels={x.label for x in f.i.screen['view'].children};self.assertNotIn('Set Up Answers',labels);self.assertNotIn('Enable Automatic Answers',labels);self.assertNotIn('Data Controls',labels)
        await m.personal_area(f.i,'privacy');labels={x.label for x in f.i.screen['view'].children};self.assertFalse({'Change Sharing','Stop & Clear Records'}&labels);self.assertFalse({'Delete My Saved Data','Owner Collection Access','Reply Tracking','Skip History Sharing'}&labels)
    async def test_execute_combined_consent(self):
        f=test_v23.SendTests();f.setUp();f.env['yn']=lambda v:v=='yes';await f.env['execute'](f.i,'privacy','participant',['yes','yes','profile'],nav='Our Answers');self.assertTrue(f.state['channel_tracking']['9']);self.assertTrue(f.state['collection_share']['9']);self.assertTrue(f.state['skip_share']['9']);f.env['persist'].assert_awaited()
