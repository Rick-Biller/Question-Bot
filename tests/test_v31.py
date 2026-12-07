"""Channel-window tracking and live-answer privacy regression tests (simulated Discord)."""
import ast, asyncio, types, unittest, tempfile
from pathlib import Path
from unittest.mock import AsyncMock
import core, test_mobile
m=test_mobile.mobile

class Windows(unittest.TestCase):
    def setUp(self):
        self.s=core.fresh();self.s['settings']['channel']=123
        self.s['consent'].update({'9':True,'10':True});self.s['channel_tracking'].update({'9':True,'10':True})
        self.qs=list(self.s['questions'].values());self.post(100,0)
    def post(self,pid,n):
        q=self.qs[n];core.commit_post(self.s,dict(qid=q['id'],category=q['category'],question=q['question'],channel='123',scheduled=False,per_day=1),pid)
    def send(self,mid,uid=9,ch=123,ref=None):return core.track_message(self.s,mid,uid,ch,{9,10},ref)
    def test_window_and_order(self):
        self.assertTrue(self.send(101));self.assertTrue(self.send(102,10));self.post(200,1);self.assertTrue(self.send(201,10,ref=100));self.assertTrue(self.send(202));self.assertTrue(self.send(103))
        self.assertEqual([self.s['replies'][str(x)]['post'] for x in (101,102,201,202,103)],['100','100','200','200','100'])
    def test_channel_member_and_consent(self):
        self.assertFalse(self.send(90));self.assertFalse(self.send(101,11));self.assertFalse(self.send(102,ch=124));self.s['consent']['10']=False;self.assertFalse(self.send(103,10));self.assertFalse(self.s['replies'])
    def test_legacy_consent_no_silent_expansion(self):
        self.s['channel_tracking'].clear();self.assertFalse(self.send(101));self.assertTrue(self.send(102,ref=100))
    def test_duplicates_and_personal_scope(self):
        self.assertTrue(self.send(101));self.assertFalse(self.send(101));self.assertTrue(self.send(102,10));self.s['share']['10']=True
        self.assertEqual([x['message'] for x in core.personal_replies(self.s,9)],['101']);self.assertEqual(len(core.visible_replies(self.s,9)),2)
        self.assertEqual(core.progress(self.s,9)['answered'],1)
    def test_reset_stops_window(self):
        self.send(101);self.post(200,1);self.send(201);core.reset_questions(self.s,[self.qs[1]['id']]);self.assertNotIn('201',self.s['replies']);self.assertFalse(self.send(202));self.post(300,2);self.assertTrue(self.send(301));self.assertEqual(self.s['replies']['301']['post'],'300')
    def test_delete_and_revocation(self):
        self.send(101);core.bookmark(self.s,9,100,'remember','101');self.assertTrue(core.remove_answer(self.s,101));self.assertEqual(core.progress(self.s,9)['answered'],0);self.assertFalse(self.s['collections']['9']);self.send(102);core.revoke(self.s,9);self.assertFalse(self.send(103));self.assertNotIn('9',self.s['channel_tracking']);self.assertFalse(self.s['replies'])
    def test_migration_and_no_text(self):
        del self.s['question_boundaries'];del self.s['channel_tracking'];self.assertTrue(core.migrate(self.s));self.assertEqual(self.s['question_boundaries']['123'],'100');self.assertFalse(self.s['channel_tracking']);self.send(101,ref=100);self.assertEqual(set(self.s['replies']['101']),{'post','user','channel','message'})
    def test_persisted_tracking(self):
        with tempfile.TemporaryDirectory() as d:
            path=str(Path(d)/'state.sqlite');db=core.Store(path);db.state=self.s;self.send(101);db.save();db.close();db=core.Store(path);self.assertEqual(db.state['question_boundaries']['123'],'100');self.assertEqual(db.state['replies']['101']['post'],'100');self.assertTrue(db.state['channel_tracking']['9']);db.close()

class LiveHistory(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=test_mobile.MobileTests();self.f.setUp();self.s=self.f.s;self.i=self.f.i;self.b=self.f.b;self.f.seed_post();self.s['consent'].update({'9':True,'10':True});self.s['channel_tracking'].update({'9':True,'10':True});self.s['share']['10']=True
        self.s['posts']['1234'].update(adult=False,category='favorites');core.add_reply(self.s,1235,1234,9,123);core.add_reply(self.s,1236,1234,10,123);core.add_reply(self.s,1237,1234,9,123)
        class NotFound(Exception):pass
        class HTTPException(Exception):pass
        class Forbidden(HTTPException):pass
        self.NotFound=NotFound
        self.ch=types.SimpleNamespace(permissions_for=lambda u:types.SimpleNamespace(view_channel=True,read_message_history=True),fetch_message=AsyncMock(side_effect=lambda mid:types.SimpleNamespace(author=types.SimpleNamespace(id=int(self.s['replies'][str(mid)]['user']),bot=False),content=f'Text {mid}')))
        fake=types.SimpleNamespace(NotFound=NotFound,HTTPException=HTTPException,Forbidden=Forbidden,utils=types.SimpleNamespace(escape_markdown=lambda x:x,escape_mentions=lambda x:x))
        env=dict(s=self.s,participant=self.b.participant,PEOPLE={9,10},OWNER=9,channel=AsyncMock(return_value=self.ch),discord=fake,lock=asyncio.Lock(),core=core,persist=AsyncMock())
        node=next(x for x in test_mobile.source.body if getattr(x,'name',None)=='live_answer');exec(compile(ast.Module(body=[node],type_ignores=[]),'bot.py','exec'),env);self.b.live_answer=env['live_answer'];self.env=env
    async def test_personal_only_and_inline(self):
        await m.personal_answer_detail(self.i,'1234',AsyncMock());text=self.i.screen['content'];self.assertIn('Text 1235',text);self.assertIn('Text 1237',text);self.assertNotIn('Text 1236',text)
    async def test_owner_chronological(self):
        await m.owner_answer_detail(self.i,'1234');text=self.i.screen['content'];self.assertLess(text.index('Text 1235'),text.index('Text 1236'));self.assertLess(text.index('Text 1236'),text.index('Text 1237'))
    async def test_no_sharing_no_fetch(self):
        self.s['share']['10']=False;self.assertIsNone(await self.b.live_answer(self.i,self.s['replies']['1236'],True));self.ch.fetch_message.assert_not_called()
    async def test_deleted_fetch_clears_record(self):
        self.ch.fetch_message.side_effect=self.NotFound();await m.personal_answer_detail(self.i,'1234',AsyncMock());self.assertNotIn('1235',self.s['replies']);self.assertNotIn('1237',self.s['replies']);self.assertIn('0 of your messages',self.i.screen['content']);self.env['persist'].assert_awaited()
    async def test_flagged_question_personal_live_preview(self):
        self.s['posts']['1234']['adult']=True;await m.personal_answer_detail(self.i,'1234',AsyncMock());self.assertIn('Text 1235',self.i.screen['content']);self.assertIn('Open original message',self.i.screen['content'])
    async def test_permission_recheck(self):
        self.ch.permissions_for=lambda u:types.SimpleNamespace(view_channel=False,read_message_history=True);self.assertIsNone(await self.b.live_answer(self.i,self.s['replies']['1235']));self.ch.fetch_message.assert_not_called()
    async def test_opt_in_routes(self):
        await m.route(self.i,'Our Answers','privacy');labels=[x.label for x in self.i.screen['view'].children];self.assertIn('Keep Personal',labels);self.assertIn('Continue & Share',labels);self.assertIn('future messages',self.i.screen['content']);await next(x for x in self.i.screen['view'].children if x.label=='Continue & Share').callback(self.i);self.b.execute.assert_awaited_once_with(self.i,'privacy','participant',['yes','yes','profile'],nav='Our Answers')


    async def test_answered_list_opens_own_messages(self):
        await m.browse(self.i,'Our Answers','posts','answered',action='revisit');v=self.i.screen['view'];await next(x for x in v.children if x.label=='My Answers 1').callback(self.i);self.assertIn('Text 1235',self.i.screen['content']);self.assertNotIn('Text 1236',self.i.screen['content'])
