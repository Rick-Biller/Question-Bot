"""Regression tests for interaction independence and the actual scheduler send path.
Discord transports are doubles, state and persistence are real SQLite where used.
"""
import ast, asyncio, logging, tempfile, types, unittest
from pathlib import Path
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock
import core, presentation, history_repair, test_mobile, test_v24

ROOT=Path(__file__).resolve().parents[1]
NOW=datetime(2026,12,8,5,12,tzinfo=timezone.utc)
class HTTPException(Exception):
    def __init__(self,status):self.status=status

def scheduler_env(state):
    src=ast.parse((ROOT/'bot.py').read_text())
    names={'scheduler_pass','scheduler_report','reconcile','post','deliver_pending','post_replacement','make_payload','ticker'}
    nodes=[x for x in src.body if getattr(x,'name',None) in names]
    for x in nodes:x.decorator_list=[]
    ch=types.SimpleNamespace(id=123,is_nsfw=lambda:True,guild=types.SimpleNamespace(me=object()),permissions_for=lambda _:types.SimpleNamespace(embed_links=True))
    async def history(**kw):
        for m in ch.messages:yield m
    ch.history=history;ch.messages=[]
    env={'s':state,'now':lambda:NOW,'core':core,'presentation':presentation,'history_repair':history_repair,'asyncio':asyncio,'logging':logging,'datetime':datetime,'timedelta':timedelta,'discord':types.SimpleNamespace(HTTPException=HTTPException),'persist':AsyncMock(),'channel':AsyncMock(return_value=ch),'send_payload':AsyncMock(return_value=types.SimpleNamespace(id=101)),'record':AsyncMock(),'refresh_question_view':AsyncMock(return_value=True),'view_refresh_queue':{},'client':types.SimpleNamespace(user=types.SimpleNamespace(id=99),is_ready=lambda:True),'scheduler_state':{'status':'Starting','detail':'','last_check':None},'lock':asyncio.Lock(),'notify':AsyncMock(return_value=False)}
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(ROOT/'bot.py'),'exec'),env)
    return env,ch

def pending(state,phase=None):
    q=core.choose(state,scheduled=True)
    p={**state['settings'],'qid':q['id'],'question':q['question'],'category':q['category'],'adult':q['adult'],'channel':'123','scheduled':True,'at':NOW.isoformat()}
    if phase:p['delivery_phase']=phase
    state['pending']=p
    return p

class ScheduleRegression(unittest.IsolatedAsyncioTestCase):
    def setup_state(self):
        s=core.fresh();s['settings']['channel']=123;core.start(s,30,NOW-timedelta(hours=1));return s
    async def test_overdue_scheduled_question_delivered_once_and_remaining_decrements(self):
        with tempfile.TemporaryDirectory() as d:
            db=core.Store(d+'/state');db.state=self.setup_state();env,ch=scheduler_env(db.state)
            async def save():await asyncio.to_thread(db.save)
            env['persist']=save
            await env['scheduler_pass']();await env['scheduler_pass']()
            env['send_payload'].assert_awaited_once();self.assertEqual(db.state['schedule']['remaining'],29);self.assertEqual(len(db.state['posts']),1)
            db.close();db=core.Store(d+'/state');self.assertIn('101',db.state['posts']);self.assertIsNone(db.state['pending']);db.close()
    async def test_prepared_pending_resumes_without_requiring_manual_repair(self):
        s=self.setup_state();p=pending(s,'prepared');e,ch=scheduler_env(s)
        await e['scheduler_pass']();e['send_payload'].assert_awaited_once_with(ch,p);self.assertIsNone(s['pending']);self.assertEqual(s['schedule']['remaining'],29)
    async def test_ambiguous_send_is_not_duplicated_and_blocker_is_visible(self):
        s=self.setup_state();pending(s,'dispatching');e,ch=scheduler_env(s)
        with self.assertLogs(level='ERROR'):await e['scheduler_pass']()
        self.assertEqual(e['scheduler_state']['status'],'Blocked');e['send_payload'].assert_not_awaited();self.assertEqual(s['schedule']['remaining'],30)
    async def test_known_delivered_message_reconciles_and_does_not_resend(self):
        s=self.setup_state();p=pending(s,'dispatching');e,ch=scheduler_env(s)
        data=presentation.render(p)['embed'];ch.messages=[types.SimpleNamespace(id=103,author=types.SimpleNamespace(id=99),embeds=[types.SimpleNamespace(title=data['title'],description=data['description'],footer=types.SimpleNamespace(text=data['footer']))],components=[])]
        await e['scheduler_pass']();e['send_payload'].assert_not_awaited();self.assertIn('103',s['posts']);self.assertEqual(s['schedule']['remaining'],29)
    async def test_rejected_send_retries_next_pass_without_consuming_question(self):
        s=self.setup_state();e,ch=scheduler_env(s);e['send_payload'].side_effect=[HTTPException(403),types.SimpleNamespace(id=101)]
        with self.assertLogs(level='ERROR'):await e['ticker']()
        self.assertEqual(e['scheduler_state']['status'],'Failed');self.assertIsNone(s['pending']);self.assertEqual(s['schedule']['remaining'],30);self.assertFalse(e['lock'].locked())
        await e['ticker']();self.assertEqual(s['schedule']['remaining'],29);self.assertEqual(e['scheduler_state']['status'],'Running')
    async def test_paused_schedule_does_not_post(self):
        s=self.setup_state();s['schedule']['status']='paused';e,ch=scheduler_env(s);await e['scheduler_pass']();e['send_payload'].assert_not_awaited();self.assertIn('paused',e['scheduler_state']['detail'])
    async def test_vote_replacement_drained_by_scheduler(self):
        s=self.setup_state();s['schedule']['status']='paused';q=core.choose(s,scheduled=False);core.commit_post(s,{'qid':q['id'],'category':q['category'],'question':q['question'],'scheduled':False,'channel':'123','skip_mode':'vote'},1)
        for uid in (9,10):core.toggle_question_vote(s,1,uid,123,{9,10},'skip',NOW)
        e,ch=scheduler_env(s);await e['scheduler_pass']();await e['scheduler_pass']();e['send_payload'].assert_awaited_once();self.assertEqual(s['posts']['1']['replaced_by'],'101');self.assertEqual(s['schedule']['remaining'],30)

class InteractionRegression(unittest.IsolatedAsyncioTestCase):
    async def test_vote_full_entry_ignores_busy_private_menu_and_toggles(self):
        s=core.fresh();q=core.choose(s,scheduled=False);core.commit_post(s,{'qid':q['id'],'category':q['category'],'question':q['question'],'scheduled':False,'channel':'123','skip_mode':'vote'},1)
        e=test_v24.env_for(s);e['client'].user.id=99;v=e['question_view'](s['posts']['1']);msg=test_v24.message(v)
        # No mobile entry methods in the double: vote handling must be independent.
        for action in ('skip','skip','uncomfortable','uncomfortable','postpone','postpone'):
            i=types.SimpleNamespace(user=types.SimpleNamespace(id=9),message=msg,channel_id=123,response=types.SimpleNamespace(defer=AsyncMock()),followup=types.SimpleNamespace(send=AsyncMock()))
            await v.handle(i,action);i.response.defer.assert_awaited_once_with(thinking=False);i.followup.send.assert_not_awaited()
        self.assertEqual(core.skip_vote_count(s['posts']['1'],{9,10}),0);self.assertEqual(core.action_vote_count(s['posts']['1'],{9,10},'uncomfortable'),0);self.assertEqual(core.action_vote_count(s['posts']['1'],{9,10},'postpone'),0)
    async def test_private_bookmark_buttons_remain_same_objects_for_rapid_toggles(self):
        f=test_mobile.MobileTests();f.setUp();f.seed_post();m=test_mobile.mobile
        await m.quick_save_public(f.i,'1234','remember');v=m.active_panel(f.i)[1];button=next(x for x in v.children if x.label=='Unsave')
        await asyncio.gather(button.callback(test_mobile.Interaction()),button.callback(test_mobile.Interaction()))
        self.assertTrue(m.is_saved(f.i,'1234','remember'));self.assertIs(m.active_panel(f.i)[1],v);self.assertIn(button,v.children);self.assertEqual(button.label,'Unsave')
        await button.callback(test_mobile.Interaction());self.assertFalse(m.is_saved(f.i,'1234','remember'));self.assertEqual(button.label,'Save')

class QueuedVoteRegression(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s=core.fresh();q=core.choose(self.s,scheduled=False);core.commit_post(self.s,{'qid':q['id'],'category':q['category'],'question':q['question'],'scheduled':False,'channel':'123','skip_mode':'vote'},1)
        self.p=self.s['posts']['1']
    def press(self,action,user):return core.toggle_question_vote(self.s,1,user,123,{9,10},action,NOW)
    async def test_unvote_cancels_unsent_replacement_and_scheduler_does_not_post(self):
        self.assertEqual(self.press('skip',9),'waiting');self.assertEqual(self.press('skip',10),'queued');self.assertEqual(self.press('skip',9),'cleared')
        self.assertEqual(core.skip_vote_count(self.p,{9,10}),1);self.assertIsNone(core.next_replacement(self.s));e,ch=scheduler_env(self.s);await e['scheduler_pass']();e['send_payload'].assert_not_awaited()
    def test_unpostpone_clears_hold_and_prepared_delivery(self):
        self.press('postpone',9);self.assertEqual(self.press('postpone',10),'queued');self.s['pending']={'replacement_for':'1','delivery_phase':'prepared'}
        self.assertEqual(self.press('postpone',10),'cleared');self.assertIsNone(self.s['pending']);self.assertFalse(self.s['postponed']);self.assertFalse(self.p.get('postponed'));self.assertEqual(core.action_vote_count(self.p,{9,10},'postpone'),1)
    def test_unvote_cannot_cancel_ambiguous_inflight_or_posted_replacement(self):
        self.press('skip',9);self.press('skip',10);self.s['pending']={'replacement_for':'1','delivery_phase':'dispatching'}
        self.assertEqual(self.press('skip',9),'unavailable');self.assertEqual(core.skip_vote_count(self.p,{9,10}),2)
        self.s['pending']=None;self.p['replaced_by']='2';self.assertEqual(self.press('skip',9),'unavailable')
