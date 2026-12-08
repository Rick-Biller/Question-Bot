import sys, pathlib, tempfile, unittest, random, json
from datetime import datetime, timezone, timedelta
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import core
NOW=datetime(2026,12,6,5,0,tzinfo=timezone.utc)
def send(s,scheduled=True,mid=None):
    q=core.choose(s,scheduled=scheduled,rng=random.Random(len(s['posts'])))
    if not q:return None
    p={'qid':q['id'],'category':q['category'],'scheduled':scheduled,'per_day':s['settings']['per_day'],'channel':'123','question':q['question']}
    core.commit_post(s,p,mid or len(s['posts'])+1);return q
class Tests(unittest.TestCase):
    def setUp(self):self.s=core.fresh()
    def test_seed(self):
        self.assertEqual(len(self.s['questions']),365);self.assertEqual(len({core.normalized(q['question']) for q in self.s['questions'].values()}),365)
    def test_rejections(self):
        for n,word in [(9,'attractive'),(14,'surprise'),(31,'together more often'),(44,'bad mood'),(57,'never experienced')]:self.assertIn(word,self.s['questions'][str(n)]['question'])
    def test_default(self):self.assertEqual(self.s['settings']['time'],'00:01');self.assertEqual(self.s['settings']['days'],30)
    def test_balance_15(self):self.balance(15)
    def test_balance_30(self):self.balance(30)
    def test_balance_60(self):self.balance(60)
    def test_balance_90(self):self.balance(90)
    def test_balance_180(self):self.balance(180)
    def balance(self,n):
        core.start(self.s,n,NOW);seen=set()
        for _ in range(n):
            q=send(self.s);self.assertNotIn(q['id'],seen);seen.add(q['id'])
        counts=self.s['schedule']['counts'];self.assertEqual(set(counts),set(core.CATEGORIES));self.assertLessEqual(max(counts.values())-min(counts.values()),1);self.assertEqual(self.s['schedule']['status'],'completed')
    def test_year(self):
        core.start(self.s,365,NOW);seen={send(self.s)['id'] for _ in range(365)};self.assertEqual(len(seen),365);self.assertFalse(core.available(self.s));self.assertIsNone(core.choose(self.s))
    def test_manual(self):
        core.start(self.s,30,NOW);send(self.s,False);self.assertEqual(self.s['schedule']['remaining'],30);self.assertEqual(self.s['schedule']['counts'],{})
    def test_recycle(self):
        q=send(self.s,False);self.assertTrue(q['used']);q['used']=False;self.assertEqual(len(core.available(self.s)),365)
    def test_restart(self):
        send(self.s,False);core.start(self.s,30,NOW);self.assertEqual(len(core.available(self.s)),364)
    def test_add(self):self.assertEqual(core.add(self.s,'A brand new question?', 'favorites'),366)
    def test_duplicate(self):
        q=self.s['questions']['1'];
        with self.assertRaises(ValueError):core.add(self.s,q['question'].upper(),'favorites')
    def test_edit_history(self):
        q=send(self.s,False);old=q['question'];core.edit(self.s,q['id'],'A changed question?',q['category'],False);self.assertEqual(self.s['posts']['1']['question'],old);self.assertTrue(q['used'])
    def test_due(self):
        core.start(self.s,30,NOW);self.assertFalse(core.due_now(self.s,NOW));self.assertTrue(core.due_now(self.s,NOW+timedelta(minutes=1)));self.assertTrue(core.due_now(self.s,NOW+timedelta(days=3)))
    def test_pause(self):
        core.start(self.s,30,NOW);self.s['schedule']['status']='paused';self.assertFalse(core.due_now(self.s,NOW+timedelta(days=3)));self.assertEqual(self.s['schedule']['remaining'],30)
    def test_dst(self):
        core.start(self.s,30,datetime(2026,3,8,4,59,tzinfo=timezone.utc));self.assertEqual(self.s['schedule']['due'],'2026-03-08');self.assertTrue(core.due_now(self.s,datetime(2026,3,8,5,1,tzinfo=timezone.utc)))
    def test_two_per_day(self):
        self.s['settings']['per_day']=2;core.start(self.s,1,NOW);send(self.s);self.assertEqual(self.s['schedule']['remaining'],1);send(self.s);self.assertEqual(self.s['schedule']['remaining'],0)
    def test_reply_consent(self):
        send(self.s,False);self.assertFalse(core.add_reply(self.s,12,1,9,123));self.s['consent']['9']=True;self.assertTrue(core.add_reply(self.s,12,1,9,123));self.assertFalse(core.add_reply(self.s,13,1,9,124))
    def test_reply_share(self):
        send(self.s,False);self.s['consent'].update({'9':True,'10':True});core.add_reply(self.s,12,1,9,123);self.assertFalse(core.visible_replies(self.s,10));self.s['share']['9']=True;self.assertEqual(len(core.visible_replies(self.s,10)),1);core.revoke(self.s,9);self.assertFalse(core.visible_replies(self.s,10))
    def test_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            p=d+'/state.db';a=core.Store(p);send(a.state,False);a.save();a.close();b=core.Store(p);self.assertEqual(len(core.available(b.state)),364);b.close()
    def test_basics_in_short_schedule(self):
        for seed in range(20):
            s=core.fresh();core.start(s,15,NOW);seen=set()
            for _ in range(15):
                q=core.choose(s,rng=random.Random(seed+len(seen)));seen.add(q['id']);core.commit_post(s,{'qid':q['id'],'category':q['category'],'scheduled':True,'per_day':1,'channel':'123','question':q['question']},len(seen))
            self.assertTrue({4,7,331}<=seen)
    def test_decline_private(self):
        send(self.s,False);self.assertTrue(core.decline(self.s,1,9,123));self.assertTrue(core.is_declined(self.s,1,9));self.assertFalse(core.is_declined(self.s,1,10));self.assertFalse(core.decline(self.s,2,9,123));self.assertFalse(core.decline(self.s,1,9,124));self.assertTrue(core.clear_decline(self.s,1,9));self.assertFalse(core.is_declined(self.s,1,9))
    def test_decline_schedule_unchanged(self):
        core.start(self.s,30,NOW);send(self.s);before=dict(self.s['schedule']);core.decline(self.s,1,9,123);core.decline(self.s,1,10,123);self.assertEqual(before,self.s['schedule']);self.assertEqual(len(core.available(self.s)),364)
    def test_decline_revoke_and_reply(self):
        send(self.s,False);core.decline(self.s,1,9,123);self.s['consent']['9']=True;core.add_reply(self.s,12,1,9,123);self.assertFalse(core.is_declined(self.s,1,9));core.decline(self.s,1,9,123);core.revoke(self.s,9);self.assertFalse(core.is_declined(self.s,1,9))
    def test_decline_restart(self):
        with tempfile.TemporaryDirectory() as d:
            p=d+'/state.db';a=core.Store(p);send(a.state,False);core.decline(a.state,1,9,123);a.save();a.close();b=core.Store(p);self.assertTrue(core.is_declined(b.state,1,9));b.close()
    def test_migration_preserves_used_and_custom(self):
        changes=json.loads(core.SEED.with_name('seed_v11_updates.json').read_text());old={x['before']['id']:x['before'] for x in changes}
        for k in (4,7,331):self.s['questions'][str(k)]={**old[k],'used':False,'deleted':False,'enabled':True}
        self.s['questions']['4']['used']=True;self.s['questions']['7']['question']='My custom wording?';self.s.pop('declines');self.assertTrue(core.migrate(self.s));self.assertIn('tradition',self.s['questions']['4']['question']);self.assertEqual(self.s['questions']['7']['question'],'My custom wording?');self.assertIn('favorite movie of all time',self.s['questions']['331']['question']);self.assertFalse(core.migrate(self.s))
    def test_v12_known_questions_replaced(self):
        for q in self.s['questions'].values():
            for phrase in ('What do you do for work or school','What languages do you speak','What time zone are you in'):
                self.assertNotIn(phrase.lower(),q['question'].lower())
        for i in (20,178,201):self.assertEqual(self.s['questions'][str(i)].get('priority'),0)
    def test_v12_upgrade(self):
        updates=json.loads(core.SEED.with_name('seed_v12_updates.json').read_text())
        old={x['before']['id']:x['before'] for x in updates}
        self.s['seed_revision']=11
        for i in (20,178,201,187):self.s['questions'][str(i)]={**old[i],'used':False,'deleted':False,'enabled':True}
        self.s['questions']['201']['question']='Custom wording?'
        self.s['posts']['99']={'qid':178,'question':old[178]['question']}
        self.assertTrue(core.migrate(self.s));self.assertEqual(self.s['seed_revision'],13)
        self.assertIn('call',self.s['questions']['20']['question']);self.assertFalse(self.s['questions']['178']['enabled'])
        self.assertEqual(self.s['posts']['99']['question'],old[178]['question']);self.assertEqual(self.s['questions']['201']['question'],'Custom wording?')
        self.assertIn('safe',self.s['questions']['187']['question']);self.assertFalse(core.migrate(self.s))
    def test_v12_pending_migration(self):
        self.s['seed_revision']=11;self.s['pending']={'qid':20};self.assertFalse(core.migrate(self.s))
        self.s['pending']=None;self.assertTrue(core.migrate(self.s))
    def test_v12_long_distance_early_coverage(self):
        for seed in range(30):
            s=core.fresh();core.start(s,15,NOW);seen=set()
            for i in range(15):
                q=core.choose(s,rng=random.Random(seed*30+i));seen.add(q['id']);core.commit_post(s,{'qid':q['id'],'category':q['category'],'scheduled':True,'per_day':1,'channel':'123','question':q['question']},i+1)
            self.assertTrue({4,7,331,167,187,365}<=seen)
    def test_v13_rejected_and_online_wording(self):
        changes=json.loads(core.SEED.with_name('seed_v13_updates.json').read_text())
        self.assertEqual({c['after']['id'] for c in changes},{29,53,110,178,205,315,318,326,345,365})
        for c in changes:
            self.assertEqual(self.s['questions'][str(c['after']['id'])]['question'],c['after']['question'])
            self.assertNotEqual(c['before']['question'],c['after']['question'])
        self.assertFalse(any('online' in q['question'].lower() or 'virtual' in q['question'].lower() for q in self.s['questions'].values()))
        self.assertEqual(self.s['questions']['315']['question'],"If we agreed to be exclusive, how would you want us to handle someone flirting with either of us?")
    def test_v13_upgrade(self):
        changes=json.loads(core.SEED.with_name('seed_v13_updates.json').read_text())
        self.s['seed_revision']=12
        old={c['before']['id']:c['before'] for c in changes}
        for i in old:self.s['questions'][str(i)]={**old[i],'used':False,'deleted':False,'enabled':True}
        self.s['questions']['110']['question']='My custom question?'
        self.s['posts']['99']={'qid':29,'question':old[29]['question']}
        self.s['posts']['100']={'qid':315,'question':old[315]['question']}
        self.s['questions']['315']['used']=True
        self.assertTrue(core.migrate(self.s));self.assertEqual(self.s['seed_revision'],13)
        self.assertFalse(self.s['questions']['29']['enabled'])
        self.assertEqual(self.s['questions']['110']['question'],'My custom question?')
        self.assertEqual(self.s['posts']['99']['question'],old[29]['question'])
        self.assertEqual(self.s['posts']['100']['question'],old[315]['question'])
        self.assertTrue(self.s['questions']['315']['used'])
        self.assertNotIn('online',self.s['questions']['315']['question'])
        self.assertIn('music',self.s['questions']['178']['question'])
        self.assertFalse(core.migrate(self.s))
    def test_v13_distribution(self):
        from collections import Counter
        self.assertEqual(Counter(q['category'] for q in self.s['questions'].values()),dict(zip(core.CATEGORIES,[45,45,40,45,50,50,50,40])))
    def replacement(self,s,original='1',mid=2):
        q=core.choose_replacement(s,original,rng=random.Random(3))
        p={'qid':q['id'],'category':q['category'],'scheduled':False,'per_day':1,'channel':'123','question':q['question'],'replacement_for':original}
        core.commit_post(s,p,mid);return q
    def test_replacement_same_category_no_day_consumed(self):
        core.start(self.s,30,NOW);original=send(self.s);before=json.dumps(self.s['schedule'])
        self.assertEqual(core.request_replacement(self.s,1,9,123),'queued')
        q=self.replacement(self.s);self.assertEqual(q['category'],original['category']);self.assertNotEqual(q['id'],original['id'])
        self.assertEqual(before,json.dumps(self.s['schedule']));self.assertEqual(len(core.available(self.s)),363)
        self.assertEqual(self.s['posts']['1']['replaced_by'],'2');self.assertEqual(self.s['posts']['2']['replacement_for'],'1')
    def test_replacement_deduplicates_and_chains(self):
        send(self.s,False);self.assertEqual(core.request_replacement(self.s,1,9,123),'queued')
        self.assertEqual(core.request_replacement(self.s,1,10,123),'queued');self.replacement(self.s)
        self.assertEqual(core.request_replacement(self.s,1,9,123),'replaced');self.assertIsNone(core.next_replacement(self.s))
        self.assertEqual(core.request_replacement(self.s,2,9,123),'queued');self.replacement(self.s,'2',3)
        self.assertEqual(len({p['qid'] for p in self.s['posts'].values()}),3)
    def test_replacement_exhaustion_and_wrong_channel(self):
        send(self.s,False)
        self.assertEqual(core.request_replacement(self.s,1,9,124),'invalid')
        for q in self.s['questions'].values():q['used']=True
        self.assertEqual(core.request_replacement(self.s,1,9,123),'exhausted');self.assertIsNone(core.next_replacement(self.s))
    def test_replacement_category_fallback(self):
        original=send(self.s,False)
        for q in self.s['questions'].values():
            if q['category']==original['category']:q['used']=True
        self.assertEqual(core.request_replacement(self.s,1,9,123),'queued');self.assertNotEqual(self.replacement(self.s)['category'],original['category'])
    def test_replacement_queue_and_commit_persist(self):
        with tempfile.TemporaryDirectory() as d:
            path=d+'/state.db';a=core.Store(path);send(a.state,False);core.request_replacement(a.state,1,9,123);a.save();a.close()
            b=core.Store(path);self.assertEqual(core.next_replacement(b.state),'1');self.replacement(b.state);b.save();b.close()
            c=core.Store(path);self.assertIsNone(core.next_replacement(c.state));self.assertEqual(c.state['posts']['1']['replaced_by'],'2');c.close()
    def test_replacement_does_not_repeat_recycled_original(self):
        original=send(self.s,False);original['used']=False
        self.assertNotEqual(core.choose_replacement(self.s,1).get('id'),original['id'])
    def test_replacement_after_completed_schedule(self):
        core.start(self.s,1,NOW);send(self.s);before=json.dumps(self.s['schedule'])
        core.request_replacement(self.s,1,9,123);self.replacement(self.s)
        self.assertEqual(before,json.dumps(self.s['schedule']));self.assertEqual(self.s['schedule']['status'],'completed')
    def setup_skip_mode(self,mode):
        send(self.s,False);self.s['posts']['1']['skip_mode']=mode
    def click(self,user=9,action='uncomfortable',post=1):
        return core.request_replacement(self.s,post,user,123,{9,10},action)
    def test_skip_both_requires_distinct_people(self):
        self.setup_skip_mode('both');self.assertEqual(self.click(),'waiting');self.assertEqual(self.click(),'waiting');self.assertEqual(len(self.s['skip_events']),1);self.assertEqual(self.click(10),'queued')
    def test_skip_one_immediate(self):
        self.setup_skip_mode('one');self.assertEqual(self.click(10),'queued');self.assertEqual(self.click(9),'queued');self.assertEqual(len(self.s['skip_events']),2)
    def test_vote_keep_tie_then_change(self):
        self.setup_skip_mode('vote');self.assertEqual(self.click(9,'skip'),'waiting');self.assertEqual(self.click(10,'keep'),'waiting');self.assertIsNone(core.next_replacement(self.s));self.assertEqual(self.click(10,'skip'),'queued')
    def test_vote_uncomfortable_counts_as_skip(self):
        self.setup_skip_mode('vote');self.assertEqual(self.click(),'waiting');self.assertEqual(self.click(10,'skip'),'queued');self.assertTrue(core.is_declined(self.s,1,9));self.assertFalse(core.is_declined(self.s,1,10))
    def test_vote_undo_before_threshold(self):
        self.setup_skip_mode('vote');self.click();self.assertTrue(core.undo_skip(self.s,1,9));self.assertEqual(self.click(10,'skip'),'waiting');self.assertIsNone(core.next_replacement(self.s));self.assertEqual(self.click(9,'skip'),'queued')
    def test_skip_reject_nonparticipant_and_wrong_mode(self):
        self.setup_skip_mode('both');self.assertEqual(self.click(11),'invalid');self.assertEqual(self.click(9,'skip'),'invalid');self.assertEqual(self.s['skip_events'],[])
    def test_skip_history_search_and_sharing(self):
        self.setup_skip_mode('both');self.click(9);self.s['skip_share']['10']=True;self.click(10);q=self.s['posts']['1']['question'];rows=core.skip_history(self.s,9,q,'10','uncomfortable');self.assertEqual(len(rows),1);self.assertEqual(rows[0]['user'],'10');self.assertEqual(len(core.skip_history(self.s,10)),1);self.assertEqual(core.skip_history(self.s,9,'no such phrase'),[]);self.s['skip_share']['10']=False;self.assertEqual(len(core.skip_history(self.s,9)),1)
    def test_skip_history_preserved_and_undo_blocked_after_replacement(self):
        self.setup_skip_mode('one');self.click();self.replacement(self.s);self.assertFalse(core.undo_skip(self.s,1,9));rows=core.skip_history(self.s,9);self.assertEqual([r['action'] for r in rows],['uncomfortable']);self.assertTrue(all(r['replacement']=='2' for r in rows));core.revoke(self.s,9);self.assertEqual(core.skip_history(self.s,9),[])
    def test_skip_migration_keeps_old_post_and_settings(self):
        send(self.s,False);self.s['settings'].pop('skip_mode');self.s.pop('skip_events');self.s.pop('skip_share');core.migrate(self.s);self.assertEqual(self.s['settings']['skip_mode'],'one');self.assertEqual(self.click(),'queued');self.assertEqual(len(self.s['skip_events']),1)
    def test_skip_vote_and_logs_persist(self):
        with tempfile.TemporaryDirectory() as d:
            path=d+'/state.db';a=core.Store(path);send(a.state,False);a.state['posts']['1']['skip_mode']='vote';a.state['skip_share']['9']=True;core.request_replacement(a.state,1,9,123,{9,10});a.save();a.close();b=core.Store(path);self.assertEqual(core.request_replacement(b.state,1,10,123,{9,10},'skip'),'queued');self.assertEqual(len(core.skip_history(b.state,10)),2);b.close()
if __name__=='__main__':unittest.main()
