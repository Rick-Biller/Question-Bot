"""Regression coverage for auto answers and recovery of the current question."""
import ast, asyncio, types, unittest, tempfile, logging
from pathlib import Path
from unittest.mock import AsyncMock
import core, test_mobile, test_v24
m=test_mobile.mobile

class Recovery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=test_mobile.MobileTests();self.f.setUp();self.s=self.f.s;self.i=self.f.i;self.b=self.f.b;self.f.seed_post();self.s['settings']['channel']=123
        self.pid='1234';self.s['posts'][self.pid].update(adult=False,category='favorites')
        self.messages=[];self.calls=[]
        self.ch=types.SimpleNamespace(permissions_for=lambda u:types.SimpleNamespace(view_channel=True,read_message_history=True),history=self.history)
        class HTTPException(Exception):pass
        class Forbidden(HTTPException):pass
        self.fake=types.SimpleNamespace(HTTPException=HTTPException,Forbidden=Forbidden,Object=lambda id:types.SimpleNamespace(id=id),MessageType=types.SimpleNamespace(default=0,reply=19))
        self.env=dict(s=self.s,participant=self.b.participant,PEOPLE={9,10},OWNER=9,channel=AsyncMock(return_value=self.ch),discord=self.fake,logging=logging,lock=asyncio.Lock(),core=core,persist=AsyncMock())
        node=next(x for x in test_mobile.source.body if getattr(x,'name',None)=='recover_answers');exec(compile(ast.Module(body=[node],type_ignores=[]),'bot.py','exec'),self.env);self.recover=self.env['recover_answers'];self.b.recover_answers=self.recover
    async def history(self,**kwargs):
        self.calls.append(kwargs)
        lo=kwargs['after'].id;hi=kwargs.get('before',types.SimpleNamespace(id=10**30)).id
        for x in [x for x in sorted(self.messages,key=lambda x:x.id) if lo<x.id<hi][:kwargs['limit']]:yield x
    def msg(self,mid,uid=9,bot=False,webhook=None,kind=0):
        self.messages.append(types.SimpleNamespace(id=mid,author=types.SimpleNamespace(id=uid,bot=bot),webhook_id=webhook,type=kind,content='Never persist this text'))
    def next_post(self,pid=1300):
        q=next(q for q in self.s['questions'].values() if not q['used']);core.commit_post(self.s,dict(qid=q['id'],question=q['question'],category=q['category'],channel='123',scheduled=False,per_day=1),pid)
    async def test_no_opt_in_no_history_read(self):
        self.msg(1235);await self.recover(self.i);self.assertFalse(self.calls);self.assertFalse(self.s['replies'])
    async def test_legacy_channel_opt_in_not_retroactively_expanded(self):
        self.s['consent']['9']=True;self.s['channel_tracking']['9']=True;self.msg(1235);await self.recover(self.i);self.assertFalse(self.calls);self.assertTrue(core.track_message(self.s,1236,9,123,{9,10}))
    async def test_existing_test_message_recovers_in_answered_list(self):
        self.msg(1235);core.enable_channel_answers(self.s,9,True);await m.browse(self.i,'Our Answers','posts','answered',action='revisit');self.assertIn('1 results',self.i.screen['content']);self.assertIn('Recovered 1 message',self.i.screen['content']);self.assertEqual(self.s['replies']['1235']['post'],self.pid);self.assertNotIn('content',self.s['replies']['1235'])
    async def test_messages_grouped_until_next_real_question(self):
        core.enable_channel_answers(self.s,9);self.msg(1235);self.msg(1236,kind=19);self.msg(1237,bot=True);self.msg(1238,webhook=55);self.msg(1239,uid=99);self.msg(1240,kind=7);self.next_post();self.msg(1301)
        await self.recover(self.i,self.pid);await self.recover(self.i,'1300');self.assertEqual({k:r['post'] for k,r in self.s['replies'].items()},{'1235':self.pid,'1236':self.pid,'1301':'1300'});self.assertEqual(self.calls[0]['before'].id,1300)
    async def test_personal_and_owner_share_scopes(self):
        core.enable_channel_answers(self.s,9,True);core.enable_channel_answers(self.s,10,False);self.msg(1235);self.msg(1236,uid=10)
        await self.recover(self.i,owner_review=True);self.assertEqual(set(self.s['replies']),{'1235'});core.enable_channel_answers(self.s,10,True);await self.recover(self.i,owner_review=True);self.assertEqual(set(self.s['replies']),{'1235','1236'});self.assertEqual(len(core.personal_replies(self.s,9)),1)
    async def test_no_owner_access_for_other_participant(self):
        core.enable_channel_answers(self.s,9,True);core.enable_channel_answers(self.s,10,True);self.msg(1235);await self.recover(test_mobile.Interaction(10),owner_review=True);self.assertFalse(self.calls)
    async def test_recovery_cursor_paginates_and_live_event_no_duplicate(self):
        core.enable_channel_answers(self.s,9);self.messages=[]
        for x in range(1235,1340):self.msg(x)
        self.assertTrue(core.track_message(self.s,1235,9,123,{9,10}));result=await self.recover(self.i);self.assertIn('next 100',result);self.assertEqual(len(self.s['replies']),100);await self.recover(self.i);self.assertEqual(len(self.s['replies']),105);self.assertEqual(self.calls[1]['after'].id,1334)
    async def test_reset_boundary_and_revocation(self):
        core.enable_channel_answers(self.s,9);self.msg(1235);await self.recover(self.i);core.reset_questions(self.s,[self.s['posts'][self.pid]['qid']]);await self.recover(self.i,self.pid);self.assertFalse(self.s['replies']);self.assertEqual(len(self.calls),1);core.revoke(self.s,9);self.assertNotIn('9',self.s['answer_recovery'])
    async def test_prior_questions_not_backfilled_without_consent(self):
        self.next_post();core.enable_channel_answers(self.s,9);self.msg(1235);await self.recover(self.i,self.pid);self.assertFalse(self.calls)
    async def test_no_access_reports_problem(self):
        core.enable_channel_answers(self.s,9);self.ch.permissions_for=lambda u:types.SimpleNamespace(view_channel=True,read_message_history=False);self.assertIn('lack channel history',await self.recover(self.i));self.assertFalse(self.calls)
    async def test_setting_link_from_empty_screen(self):
        await m.personal_answer_detail(self.i,self.pid,AsyncMock());v=self.i.screen['view'];self.assertNotIn('Set Up Answers',[x.label for x in v.children]);self.assertIn('Contact the bot owner directly',self.i.screen['content']);await m.automatic_answers_setup(self.i);v=self.i.screen['view'];self.assertIn('existing messages in the current question',self.i.screen['content']);await next(x for x in v.children if x.label=='Continue & Share').callback(self.i);self.b.execute.assert_awaited_once_with(self.i,'privacy','participant',['yes','yes','profile'],nav='Our Answers')

    async def test_saved_and_favorite_remain_no_reply_button(self):
        e=test_v24.env_for(self.s);self.assertEqual([x.label for x in e['DeclineView']().children if x.row==2],['Save / Unsave','Favorite / Unfavorite']);text,v=m.quick_collection_panel(self.i,self.pid);self.assertNotIn('Save Reply',[x.label for x in v.children]);self.assertEqual([x.label for x in v.children],['Save','Favorite'])
    async def test_scope_persisted_sqlite(self):
        core.enable_channel_answers(self.s,9);self.msg(1235);await self.recover(self.i)
        with tempfile.TemporaryDirectory() as d:
            db=core.Store(d+'/state.sqlite');db.state=self.s;db.save();db.close();db=core.Store(d+'/state.sqlite');self.assertEqual(db.state['answer_recovery']['9']['cursors'][self.pid],'1235');self.assertIn('1235',db.state['replies']);db.close()

class ProductionRoutes(unittest.IsolatedAsyncioTestCase):
    async def test_execute_enables_scope_and_persists(self):
        import test_v23
        f=test_v23.SendTests();f.setUp();f.env['yn']=lambda v:v=='yes';f.state['settings']['channel']=123
        q=next(iter(f.state['questions'].values()));core.commit_post(f.state,dict(qid=q['id'],question=q['question'],category=q['category'],channel='123',scheduled=False,per_day=1),1234)
        await f.env['execute'](f.i,'privacy','participant',['yes','yes','channel'],nav='Our Answers')
        self.assertTrue(f.state['consent']['9']);self.assertTrue(f.state['channel_tracking']['9']);self.assertTrue(f.state['share']['9']);self.assertEqual(f.state['answer_recovery']['9']['floor'],'1234');f.env['persist'].assert_awaited();self.assertIn('Automatic answers enabled',f.env['mobile'].result.await_args.args[1])
    async def test_real_message_handler_indexes_normal_chat_and_excludes_bots(self):
        s=core.fresh();s['settings']['channel']=123;q=next(iter(s['questions'].values()));core.commit_post(s,dict(qid=q['id'],question=q['question'],category=q['category'],channel='123',scheduled=False,per_day=1),1234);core.enable_channel_answers(s,9)
        node=next(x for x in test_mobile.source.body if getattr(x,'name',None)=='Client');fn=next(x for x in node.body if getattr(x,'name',None)=='on_message')
        env=dict(s=s,core=core,logging=logging,GUILD=1,PEOPLE={9,10},discord=types.SimpleNamespace(MessageType=types.SimpleNamespace(default=0,reply=19)),lock=asyncio.Lock(),persist=AsyncMock());exec(compile(ast.Module(body=[fn],type_ignores=[]),'bot.py','exec'),env)
        def message(mid,uid=9,bot=False,ch=123):return types.SimpleNamespace(id=mid,guild=types.SimpleNamespace(id=1),channel=types.SimpleNamespace(id=ch),author=types.SimpleNamespace(id=uid,bot=bot),type=0)
        await env['on_message'](None,message(1235));await env['on_message'](None,message(1236,bot=True));await env['on_message'](None,message(1237,ch=456));await env['on_message'](None,message(1238,uid=10));self.assertEqual(set(s['replies']),{'1235'});env['persist'].assert_awaited_once()
