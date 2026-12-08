"""Owner-only posted question review; local Discord test doubles, not live API."""
import unittest, types
import core, test_mobile
m=test_mobile.mobile

class OwnerAnswers(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=test_mobile.MobileTests();self.f.setUp();self.i=self.f.i;self.b=self.f.b;self.s=self.f.s
        self.f.seed_post();self.s['consent'].update({'9':True,'10':True});self.s['share']['10']=True
        core.add_reply(self.s,1235,1234,9,123);core.add_reply(self.s,1236,1234,10,123)
    def test_owner_home_only(self):
        self.assertIn('Questions & Answers',[x.label for x in m.home_view(self.i,'owner').children])
        self.assertNotIn('Questions & Answers',[x.label for x in m.home_view(self.i,'personal').children])
    async def test_owner_home_opens_review_directly(self):
        v=m.home_view(self.i,'owner');await next(x for x in v.children if x.label=='Questions & Answers').callback(self.i)
        self.assertIn('2 visible reply(s)',self.i.screen['content']);self.assertEqual(self.i.screen['view'].scope,'owner')
        await next(x for x in self.i.screen['view'].children if x.label=='View answers 1').callback(self.i)
        self.assertIn('User 9',self.i.screen['content']);self.assertIn('User 10',self.i.screen['content']);self.assertEqual(len([x for x in self.i.screen['view'].children if hasattr(x,'url')]),0);self.assertEqual(self.i.screen['content'].count('[Open original message]'),3)
    async def test_staff_cannot_review_even_with_full_grants(self):
        staff=test_mobile.Interaction(10);self.b.can=lambda i,p:True
        self.assertEqual(m.owner_review_rows(staff),[])
        await m.owner_answer_detail(staff,'1234');self.assertIn('Permission denied',staff.screen['content'])
    def test_owner_must_be_participant(self):
        self.b.participant=lambda i:False;self.assertEqual(m.owner_review_rows(self.i),[])
    def test_author_sharing_revocation(self):
        self.s['share']['10']=False;self.assertEqual([r['user'] for r in m.owner_review_rows(self.i)[0][1]],['9'])
        self.s['consent']['9']=False;self.assertEqual(m.owner_review_rows(self.i,filter='shared'),[])
        self.assertEqual(len(m.owner_review_rows(self.i,filter='none')),1)
    def test_channel_permissions(self):
        for view,history in [(False,True),(True,False)]:
            self.b.client.get_channel=lambda id:types.SimpleNamespace(permissions_for=lambda u:types.SimpleNamespace(view_channel=view,read_message_history=history))
            self.assertEqual(m.owner_review_rows(self.i),[])
    def test_search_question_and_id(self):
        p=self.s['posts']['1234'];self.assertEqual(len(m.owner_review_rows(self.i,p['question'][:10].upper())),1)
        self.assertEqual(len(m.owner_review_rows(self.i,str(p['qid']))),1);self.assertEqual(len(m.owner_review_rows(self.i,'1234')),1)
        self.assertEqual(m.owner_review_rows(self.i,'no matching text zzz'),[])
    async def test_deleted_post_and_replies_not_shown(self):
        self.s['replies'].pop('1236');await m.owner_answer_detail(self.i,'1234');self.assertNotIn('User 10',self.i.screen['content'])
        self.s['posts'].clear();await m.owner_answer_detail(self.i,'1234');self.assertIn('No matching posted questions',self.i.screen['content'])
    async def test_reply_pagination(self):
        for mid in range(1237,1242):core.add_reply(self.s,mid,1234,10,123)
        await m.owner_answer_detail(self.i,'1234');self.assertIn('Page 1/3',self.i.screen['content'])
        await next(x for x in self.i.screen['view'].children if x.label=='Next').callback(self.i);self.assertIn('Page 2/3',self.i.screen['content'])
