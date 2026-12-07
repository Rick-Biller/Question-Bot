"""Automatic history repair; production functions with Discord transport doubles."""
import ast, asyncio, logging, tempfile, types, unittest
from collections import deque
from datetime import datetime, timezone
from unittest.mock import AsyncMock
import core, history_repair as repair, presentation, test_mobile, test_v32, test_v31, test_v37

class Migration(unittest.TestCase):
    def setUp(self):
        f=test_v31.Windows();f.setUp();self.s=f.s;f.post(200,1);f.post(300,2)
        self.s['settings']['channel']=123
        self.s['answer_recovery']['9']={'channel':'123','floor':'100','cursors':{'100':'199','200':'299','300':'301'}}
        self.s['answer_recovery']['10']={'channel':'123','floor':'200','cursors':{'100':'199','200':'299'}}
        self.s['settings']['log_channel']=456
    def test_upgrade_once_no_consent_expansion(self):
        self.s['consent']['10']=False
        self.assertTrue(repair.prepare(self.s,{9,10}));self.assertEqual(self.s['answer_recovery']['9']['cursors'],{});self.assertEqual(self.s['answer_recovery']['10']['cursors'],{'100':'199','200':'299'})
        self.s['answer_recovery']['9']['cursors']['100']='199';self.assertFalse(repair.prepare(self.s,{9,10}));self.assertEqual(self.s['answer_recovery']['9']['cursors']['100'],'199')
    def test_window_selection_floor_and_reset(self):
        repair.prepare(self.s,{9,10});self.assertNotIn((10,'100'),repair.windows(self.s,{9,10}));self.assertIn((9,'100'),repair.windows(self.s,{9,10}));self.assertEqual(set(repair.windows(self.s,{9,10},False)),{(9,'300'),(10,'300')})
        core.reset_questions(self.s,[self.s['posts']['200']['qid']]);self.assertNotIn((9,'100'),repair.windows(self.s,{9,10}));self.assertNotIn((9,'200'),repair.windows(self.s,{9,10}))
    def test_logs_fix_only_proven_delivery(self):
        p=self.s['posts']['200'];core.log(self.s,9,'specific',{'label':'Manual question posted','detail':f"Question #{p['qid']} · Message 200"});core.log(self.s,9,'edit',{'detail':f"Question #{p['qid']} · Message 200"});core.log(self.s,9,'scheduled',{'detail':'Question #999 · Message 200'});core.log(self.s,9,'scheduled',{'detail':'Question #999 · Message 999'})
        self.assertEqual(repair.repair_logs(self.s),1);self.assertIn('Question #2 · Pool ID',self.s['logs'][0]['detail']);self.assertEqual(self.s['logs'][1]['detail'],f"Question #{p['qid']} · Message 200");self.assertEqual(len(self.s['history_log_repairs']),1);self.assertEqual(repair.repair_logs(self.s),0)
    def test_persistent_upgrade_marker(self):
        repair.prepare(self.s,{9,10})
        with tempfile.TemporaryDirectory() as d:
            db=core.Store(d+'/state.db');db.state=self.s;db.save();db.close();db=core.Store(d+'/state.db');self.assertFalse(repair.prepare(db.state,{9,10}));db.close()
    def test_match_requires_bot_and_exact_body(self):
        event={'action':'scheduled','label':'Daily question posted','actor':'system','at':'2026-12-07T00:00:00+00:00','detail':'Question #8 · Message 200'}
        text=presentation.format_event(event);msg=types.SimpleNamespace(author=types.SimpleNamespace(id=99),content=text,embeds=[])
        self.assertTrue(repair.log_matches(msg,event,99));self.assertFalse(repair.log_matches(msg,event,9));msg.content+='!';self.assertFalse(repair.log_matches(msg,event,99));msg.embeds=[types.SimpleNamespace(title=event['label'],description=text.split('\n',1)[1])];self.assertTrue(repair.log_matches(msg,event,99))

class Worker(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=test_v32.Recovery();self.f.setUp();self.s=self.f.s;self.env=self.f.env
        self.f.fake.NotFound=type('NotFound',(self.f.fake.HTTPException,),{})
        self.f.ch.guild=types.SimpleNamespace(get_member=lambda uid:types.SimpleNamespace(id=uid),fetch_member=AsyncMock())
        self.f.ch.fetch_message=AsyncMock()
        self.env.update(history_repair=repair,SimpleNamespace=types.SimpleNamespace,deque=deque,history_ref_queue=None,history_tick=0,history_last_job=None,client=types.SimpleNamespace(is_ready=lambda:True,user=types.SimpleNamespace(id=99)),GUILD=1,datetime=datetime,presentation=presentation,no_mentions=None)
        names={'history_member','check_history_reference','repair_log_message','history_refresh'}
        nodes=[n for n in test_mobile.source.body if getattr(n,'name',None) in names]
        for n in nodes:n.decorator_list=[]
        exec(compile(ast.Module(body=nodes,type_ignores=[]),'bot.py','exec'),self.env)
    async def test_background_recovers_old_question_without_menu(self):
        core.configure_answer_profile(self.s,9,True);core.configure_answer_profile(self.s,10,False);self.f.msg(1235);self.f.msg(1236,uid=10);self.f.next_post();repair.prepare(self.s,{9,10})
        for _ in range(4):await self.env['history_refresh']()
        self.assertEqual(set(self.s['replies']),{'1235','1236'});self.assertEqual([x['message'] for x in core.personal_replies(self.s,9)],['1235']);self.assertEqual(core.visible_replies(self.s,9),core.personal_replies(self.s,9));self.assertFalse(self.s['answer_archive']);self.assertNotIn('Never persist',str(self.s['replies']))
    async def test_offline_delete_removed_not_found_only(self):
        core.enable_channel_answers(self.s,9);core.add_reply(self.s,1235,1234,9,123);self.f.ch.fetch_message.side_effect=self.f.fake.Forbidden();
        with self.assertRaises(self.f.fake.Forbidden):await self.env['check_history_reference']('1235')
        self.assertIn('1235',self.s['replies']);self.f.ch.fetch_message.side_effect=self.f.fake.NotFound();await self.env['check_history_reference']('1235');self.assertNotIn('1235',self.s['replies'])
    async def test_no_channel_access_no_fetch(self):
        core.enable_channel_answers(self.s,9);core.add_reply(self.s,1235,1234,9,123);self.f.ch.permissions_for=lambda member:types.SimpleNamespace(view_channel=False,read_message_history=True);await self.env['check_history_reference']('1235');self.f.ch.fetch_message.assert_not_called()
    async def test_older_log_exact_edit(self):
        self.s['settings']['log_channel']=123;p=self.s['posts']['1234'];core.log(self.s,9,'specific',{'label':'Manual question posted','detail':f"Question #{p['qid']} · Message 1234"});repair.repair_logs(self.s);entry=self.s['history_log_repairs']['1234'];msg=types.SimpleNamespace(id=999,author=types.SimpleNamespace(id=99),content=presentation.format_event(entry['old']),embeds=[],edit=AsyncMock())
        async def history(**kw):yield msg
        self.f.ch.history=history;self.f.ch.fetch_message.return_value=msg;await self.env['repair_log_message']('1234');msg.edit.assert_awaited_once();self.assertIn('Pool ID',msg.edit.call_args.kwargs['content']);self.assertFalse(self.s['history_log_repairs'])
    async def test_ambiguous_log_does_not_edit(self):
        self.s['settings']['log_channel']=123;p=self.s['posts']['1234'];core.log(self.s,9,'specific',{'label':'Manual question posted','detail':f"Question #{p['qid']} · Message 1234"});repair.repair_logs(self.s);entry=self.s['history_log_repairs']['1234'];msg=types.SimpleNamespace(id=999,author=types.SimpleNamespace(id=99),content=presentation.format_event(entry['old']),embeds=[],edit=AsyncMock())
        async def history(**kw):yield msg;yield msg
        self.f.ch.history=history;await self.env['repair_log_message']('1234');msg.edit.assert_not_called();self.assertFalse(self.s['history_log_repairs'])
