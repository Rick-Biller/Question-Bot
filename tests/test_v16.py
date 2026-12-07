import unittest,sys,pathlib,tempfile,random
from datetime import datetime,timezone,timedelta
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import core
NOW=datetime.now(timezone.utc)
PEOPLE={9,10}
def send(s,mid=1,scheduled=False,original=None):
    q=core.choose_replacement(s,original) if original else core.choose(s,scheduled=scheduled,rng=random.Random(mid))
    p={'qid':q['id'],'category':q['category'],'scheduled':scheduled,'per_day':1,'channel':'123','question':q['question']}
    if original:p['replacement_for']=str(original)
    core.commit_post(s,p,mid);return q
class V16(unittest.TestCase):
    def setUp(self):self.s=core.fresh()
    def test_default_weights(self):self.assertEqual(self.s['settings']['weights'],dict.fromkeys(core.CATEGORIES,5))
    def test_weighted_balance(self):
        weights=dict.fromkeys(core.CATEGORIES,0);weights.update(favorites=10,romance=5);core.set_weights(self.s,weights);core.start(self.s,30,NOW)
        for n in range(30):send(self.s,n+1,True)
        self.assertEqual(self.s['schedule']['counts'],{'favorites':20,'romance':10})
        self.assertTrue(all(q['category'] in ('favorites','romance') for q in core.available(self.s)))
    def test_invalid_weights(self):
        for vals in ({},dict.fromkeys(core.CATEGORIES,0),dict.fromkeys(core.CATEGORIES,11),dict.fromkeys(core.CATEGORIES,True)):
            with self.assertRaises(ValueError):core.set_weights(self.s,vals)
    def test_postpone_timed(self):
        core.start(self.s,30,NOW);q=send(self.s,1,True);remaining=self.s['schedule']['remaining']
        self.assertEqual(core.postpone(self.s,1,9,123,PEOPLE,7,NOW),'queued');self.assertEqual(core.postpone(self.s,1,10,123,PEOPLE,7,NOW),'unavailable')
        self.assertNotIn(q,core.available(self.s,now=NOW+timedelta(days=8)))
        send(self.s,2,original='1');self.assertEqual(remaining,self.s['schedule']['remaining']);self.assertNotIn(q,core.available(self.s,now=NOW));self.assertIn(q,core.available(self.s,now=NOW+timedelta(days=7)))
    def test_postpone_manual(self):
        q=send(self.s);self.assertEqual(core.postpone(self.s,1,9,123,PEOPLE,None,NOW),'queued');self.assertFalse(core.recycle_question(self.s,q));send(self.s,2,original='1');self.assertNotIn(q,core.available(self.s,now=NOW+timedelta(days=365)));self.assertTrue(core.recycle_question(self.s,q));self.assertIn(q,core.available(self.s))
    def test_postpone_invalid(self):
        send(self.s);self.assertEqual(core.postpone(self.s,1,11,123,PEOPLE,7,NOW),'invalid');self.assertEqual(core.postpone(self.s,1,9,124,PEOPLE,7,NOW),'invalid');self.assertEqual(core.postpone(self.s,1,9,123,PEOPLE,3,NOW),'invalid')
    def test_postpone_exhausted(self):
        send(self.s)
        for q in self.s['questions'].values():q['used']=True
        self.assertEqual(core.postpone(self.s,1,9,123,PEOPLE,7,NOW),'exhausted');self.assertFalse(self.s['postponed'])
    def test_collection_isolation(self):
        send(self.s);k=core.bookmark(self.s,10,1,'favorite');self.assertEqual(core.bookmark(self.s,10,1,'favorite'),k)
        with self.assertRaises(ValueError):core.collection_rows(self.s,9,10,9,PEOPLE)
        self.s['collection_share']['10']=True;self.assertEqual(len(core.collection_rows(self.s,9,10,9,PEOPLE)),1)
        with self.assertRaises(ValueError):core.collection_rows(self.s,11,10,9,PEOPLE)
        self.s['collection_share']['10']=False;self.assertEqual(len(core.collection_rows(self.s,10,10,9,PEOPLE)),1)
    def test_bookmark_reply_permissions(self):
        send(self.s);self.s['consent']['10']=True;core.add_reply(self.s,44,1,10,123)
        with self.assertRaises(ValueError):core.bookmark(self.s,9,1,'remember',44)
        self.s['share']['10']=True;core.bookmark(self.s,9,1,'remember',44);self.assertEqual(len(core.collection_rows(self.s,9,9,9,PEOPLE)),1)
        self.s['share']['10']=False;self.assertEqual(core.collection_rows(self.s,9,9,9,PEOPLE),[])
        core.revoke(self.s,10);self.assertEqual(self.s['collections']['9'],{})
    def test_revisit_and_progress(self):
        send(self.s);self.assertEqual(len(core.revisit(self.s,9,'unknown')),1);self.s['consent']['9']=True
        self.assertEqual(len(core.revisit(self.s,9,'unanswered')),1);core.decline(self.s,1,9,123);self.assertEqual(len(core.revisit(self.s,9,'uncomfortable')),1)
        core.add_reply(self.s,44,1,9,123);self.assertEqual(len(core.revisit(self.s,9,'uncomfortable')),0);self.assertEqual(core.progress(self.s,9)['answered'],1);self.assertEqual(core.progress(self.s,10)['unknown'],1)
    def test_migration_and_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            path=d+'/state.db';a=core.Store(path);send(a.state);core.bookmark(a.state,9,1,'favorite');core.postpone(a.state,1,9,123,PEOPLE,14,NOW);a.save();a.close();b=core.Store(path);self.assertEqual(len(core.collection_rows(b.state,9,9,9,PEOPLE)),1);self.assertEqual(core.next_replacement(b.state),'1');b.close()
    def test_old_state_migration(self):
        for k in ('collections','collection_share','postponed'):self.s.pop(k)
        self.s['settings'].pop('weights');self.assertTrue(core.migrate(self.s));self.assertEqual(self.s['settings']['weights'],core.DEFAULT_WEIGHTS);self.assertEqual(self.s['collections'],{})
if __name__=='__main__':unittest.main()
