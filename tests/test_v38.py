"""Stable history numbering, navigation filters and authorized live previews."""
import unittest, types, tempfile
from pathlib import Path
from unittest.mock import AsyncMock
import core, test_mobile, test_v31
m=test_mobile.mobile

class Numbering(unittest.TestCase):
    def setUp(self):
        self.f=test_v31.Windows();self.f.setUp();self.s=self.f.s
        self.f.post(200,1);self.f.post(300,2)
    def test_legacy_migration_chronological(self):
        self.s.pop('post_sequence');self.s['posts']=dict(reversed(list(self.s['posts'].items())))
        for p in self.s['posts'].values():p.pop('post_number')
        self.assertTrue(core.migrate(self.s))
        self.assertEqual([p['post_number'] for p in core.revisit(self.s,9)],[3,2,1])
        self.assertFalse(core.ensure_post_numbers(self.s))
    def test_reset_does_not_reuse_number(self):
        core.reset_questions(self.s,[self.s['posts']['200']['qid']]);self.f.post(400,1)
        self.assertEqual([p['post_number'] for p in core.revisit(self.s,9)],[4,3,1])
    def test_exact_post_search(self):
        self.assertEqual([p['message'] for p in core.revisit(self.s,9,query='#2')],['200'])
        qid=self.s['posts']['300']['qid'];self.assertEqual([p['message'] for p in core.revisit(self.s,9,query=f'pool:{qid}')],['300'])
    def test_database_counter_persists(self):
        with tempfile.TemporaryDirectory() as d:
            path=str(Path(d)/'state.sqlite3');db=core.Store(path);db.state=self.s;db.save();db.close();db=core.Store(path)
            self.assertEqual(db.state['post_sequence'],3);self.assertEqual(db.state['posts']['300']['post_number'],3);db.close()

class Screens(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=test_v31.LiveHistory();self.f.setUp();self.s=self.f.s;self.i=self.f.i
    def add_posts(self):
        qs=list(self.s['questions'].values());
        for n in range(1,5):
            q=qs[n];core.commit_post(self.s,dict(qid=q['id'],category='habits',question=q['question'],channel='123',scheduled=False,per_day=1),2000+n)
    async def test_owner_numbers_across_pages(self):
        self.add_posts();await m.owner_answer_history(self.i)
        self.assertIn('Question #5',self.i.screen['content']);self.assertIn('View answers 5',[b.label for b in self.i.screen['view'].children]);await next(b for b in self.i.screen['view'].children if b.label=='Next').callback(self.i)
        self.assertIn('Question #2',self.i.screen['content']);self.assertIn('Question #1',self.i.screen['content']);self.assertNotIn('Question #5',self.i.screen['content'])
    async def test_category_filters_in_both_menus(self):
        self.add_posts();await m.owner_answer_history(self.i);await next(b for b in self.i.screen['view'].children if b.label=='Filter').callback(self.i);await next(b for b in self.i.screen['view'].children if b.label=='Category').callback(self.i);await next(b for b in self.i.screen['view'].children if b.label=='Personality & habits').callback(self.i)
        self.assertIn('4 results',self.i.screen['content']);self.assertNotIn('Question #1',self.i.screen['content']);await m.browse(self.i,'Our Answers','posts',action='revisit');await next(b for b in self.i.screen['view'].children if b.label=='Filter').callback(self.i);await next(b for b in self.i.screen['view'].children if b.label=='Category').callback(self.i);await next(b for b in self.i.screen['view'].children if b.label=='Favorites & basics').callback(self.i);self.assertIn('1 results',self.i.screen['content']);self.assertIn('Open question 1',[b.label for b in self.i.screen['view'].children])
    async def test_own_direct_reply_inline_and_other_permission(self):
        self.s['channel_tracking'].clear();await m.personal_answer_detail(self.i,'1234',AsyncMock());self.assertIn('Text 1235 · [Open original message]',self.i.screen['content']);self.assertNotIn('Text 1236',self.i.screen['content']);await m.owner_answer_detail(self.i,'1234');self.assertIn('Text 1235 · [Open original message]',self.i.screen['content']);self.assertNotIn('Text 1236',self.i.screen['content']);self.assertIn('Direct-reply link only',self.i.screen['content'])
    async def test_sensitive_link_and_privacy_cleanup(self):
        self.s['posts']['1234']['adult']=True;await m.owner_answer_detail(self.i,'1234');self.assertIn('Sensitive question · [Open original message]',self.i.screen['content']);self.assertNotIn('Text 1235',self.i.screen['content']);await m.privacy_notice(self.i);self.assertEqual(self.i.screen['content'],m.privacy_notice_text());await m.data_admin(self.i);self.assertIn('up to 30 days',self.i.screen['content'])
