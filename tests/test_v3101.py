"""Saved-question review, compact feedback, reset numbering; simulated Discord + SQLite."""
import tempfile, unittest
from unittest.mock import AsyncMock
import core, test_mobile, test_v31
m=test_mobile.mobile

class Numbering(unittest.TestCase):
    def setUp(self):
        f=test_v31.Windows();f.setUp();self.f=f;self.s=f.s;f.post(200,1);f.post(300,2)
    def test_full_reset_restarts_numbering_and_preserves_boundaries(self):
        self.assertEqual(self.s['post_sequence'],3)
        chosen,skipped=core.reset_questions(self.s)
        self.assertEqual(len(chosen),3);self.assertEqual(skipped,0)
        self.assertEqual(self.s['post_sequence'],0);self.assertEqual(self.s['question_boundaries']['123'],'300')
        self.f.post(400,0);self.assertEqual(self.s['posts']['400']['post_number'],1)
        self.assertEqual(len(self.s['reset_cleanup']),3)
    def test_partial_reset_compacts_with_stable_message_identity(self):
        self.s['replies']['301']={'post':'300','user':'9','channel':'123','message':'301'}
        core.bookmark(self.s,9,300,'favorite')
        core.reset_questions(self.s,[self.s['posts']['200']['qid']])
        self.assertEqual(self.s['posts']['300']['post_number'],2)
        self.assertEqual(self.s['replies']['301']['post'],'300')
        self.assertEqual(core.collection_rows(self.s,9,9,9,{9,10},query='#2')[0]['post'],'300')
        self.assertEqual(core.collection_rows(self.s,9,9,9,{9,10},query='#3'),[])
        self.f.post(400,1);self.assertEqual(self.s['posts']['400']['post_number'],3)
    def test_upgrade_repairs_old_sequence_and_persists(self):
        self.s['posts']['100']['post_number']=9;self.s['posts']['200']['post_number']=10;self.s['posts']['300']['post_number']=11;self.s['post_sequence']=11
        with tempfile.TemporaryDirectory() as d:
            db=core.Store(d+'/state.db');db.state=self.s;db.save();db.close()
            db=core.Store(d+'/state.db');self.assertEqual(db.state['post_sequence'],3);self.assertEqual([p['post_number'] for p in core.revisit(db.state,9)],[3,2,1]);db.close()
    def test_upgrade_repairs_empty_previous_reset(self):
        self.s['posts'].clear();self.s['post_sequence']=11
        core.migrate(self.s);self.assertEqual(self.s['post_sequence'],0)
        self.f.post(400,3);self.assertEqual(self.s['posts']['400']['post_number'],1)

class Screens(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=test_v31.LiveHistory();self.f.setUp();self.s=self.f.s;self.i=self.f.i
    async def test_saved_and_favorite_open_same_personal_answers_and_back(self):
        for kind in ('remember','favorite'):
            core.bookmark(self.s,9,1234,kind)
            await m.browse(self.i,'Collections','collection',kind,action='collection')
            await next(x for x in self.i.screen['view'].children if x.label=='Open question 1').callback(self.i)
            text=self.i.screen['content'];self.assertIn('My Answers · Question #1',text);self.assertIn('Text 1235',text);self.assertIn('Text 1237',text);self.assertNotIn('Text 1236',text)
            self.assertIn('[Open original message](<https://discord.com/channels/1/123/1234>)',text)
            self.assertEqual({x.label for x in self.i.screen['view'].children},{'Previous','Next','Refresh','Home','Back','Close'})
            await next(x for x in self.i.screen['view'].children if x.label=='Back').callback(self.i)
            self.assertIn('My Saved Items',self.i.screen['content']);self.assertIn('1 results',self.i.screen['content'])
    async def test_deleted_reply_absent_in_saved_question_view(self):
        core.bookmark(self.s,9,1234,'remember');self.f.ch.fetch_message.side_effect=self.f.NotFound()
        await m.browse(self.i,'Collections','collection','remember',action='collection')
        await next(x for x in self.i.screen['view'].children if x.label=='Open question 1').callback(self.i)
        self.assertIn('0 of your messages',self.i.screen['content']);self.assertNotIn('Text 1235',self.i.screen['content']);self.assertTrue(m.is_saved(self.i,'1234','remember'))
    async def test_feedback_titles_status_and_only_two_buttons(self):
        question=self.s['posts']['1234']['question']
        await m.quick_save_public(self.i,'1234','remember')
        v=m.active_panel(self.i)[1]
        def check(title,status,labels):
            text=self.i.edit_original_response.call_args.kwargs['content']
            self.assertEqual(text,f'**{title}**\n\n{question}\n\n{status}')
            self.assertEqual([x.label for x in v.children],labels)
        check('Saved','🔖 Saved · ⭐ Not favorited',['Unsave','Favorite'])
        await next(x for x in v.children if x.label=='Favorite').callback(self.i)
        check('Favorited','🔖 Saved · ⭐ Favorited',['Unsave','Unfavorite'])
        await next(x for x in v.children if x.label=='Unsave').callback(self.i)
        check('Unsaved','🔖 Not saved · ⭐ Favorited',['Save','Unfavorite'])
        await next(x for x in v.children if x.label=='Unfavorite').callback(self.i)
        check('Unfavorited','🔖 Not saved · ⭐ Not favorited',['Save','Favorite'])
    async def test_owner_collection_exact_inline_link_and_duplicate_kinds(self):
        for kind in ('remember','favorite'):core.bookmark(self.s,9,1234,kind)
        await m.owner_collection_page(self.i,9)
        text=self.i.screen['content'];question=self.s['posts']['1234']['question'];url='https://discord.com/channels/1/123/1234'
        for label in ('🔖 Saved question','⭐ Favorited question'):
            self.assertIn(f'**#1 · {label}** ([Open original message](<{url}>))\n{question}',text)
        self.assertIn('2 results',text)
        await m.owner_collection_page(self.i,9,query='#1');self.assertIn('2 results',self.i.screen['content'])
