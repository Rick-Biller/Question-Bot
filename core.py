from __future__ import annotations
import json, random, re, sqlite3, os, unicodedata, threading
import lifecycle
from pathlib import Path
from datetime import datetime, timedelta, date, time, timezone
from zoneinfo import ZoneInfo
from collections import Counter
from copy import deepcopy
import presentation
import archive
CATEGORIES=('favorites','habits','experience','emotion','trust','romance','intimacy','future')
PERMISSIONS=('dashboard','questions','add','edit','delete','recycle','post','schedule','appearance','mentions','channels','logs','import','export','permissions','skip_settings','skip_logs','balance')
SKIP_MODES=('one','both','vote')
DEFAULT_WEIGHTS={c:5 for c in CATEGORIES}
SEED=Path(__file__).with_name('questions.json')

def normalized(s):
    return ' '.join(re.findall(r'\w+',unicodedata.normalize('NFKC',s).casefold().replace('’',"'").replace("'",'')))
def fresh():
    return {'questions':{str(q['id']):dict(q,used=False,enabled=True,deleted=False) for q in json.loads(SEED.read_text())},'posts':{},'post_sequence':0,'reset_cleanup':{},'question_boundaries':{},'reset_boundaries':{},'channel_tracking':{},'answer_recovery':{},'answer_profile':{},'answer_archive':{},'replies':{},'declines':{},'skip_events':[],'skip_share':{},'collections':{},'collection_share':{},'postponed':{},'consent':{},'share':{},'grants':{},'logs':[], 'settings':{**presentation.DEFAULTS,'skip_mode':'one','weights':dict(DEFAULT_WEIGHTS),'days':30,'per_day':1,'time':'00:01','zone':'America/New_York','channel':0,'notify':0,'log_channel':0,'title':'🩷Question of the Day💙','color':'3478F6','mode':'embed','users':[],'roles':[]},'schedule':{'status':'stopped','remaining':0,'due':None,'sent':0,'counts':{},'last':None},'pending':None,'notice':None}

class Store:
    """Single worker; SQLite on durable volume or PostgreSQL with a session advisory lock."""
    def __init__(self, path='state.sqlite3', url=None, *, stop=None, lock_timeout=120, retry_interval=5):
        self.pg=bool(url)
        self._db_lock=threading.RLock()
        self._closed=False
        if self.pg:
            import psycopg
            self.db=psycopg.connect(url,autocommit=True,connect_timeout=10)
        else:
            Path(path).parent.mkdir(parents=True,exist_ok=True)
            self.db=sqlite3.connect(path,isolation_level=None,check_same_thread=False)
        try:
            if self.pg:
                lifecycle.acquire_worker_lock(self.db,stop=stop,timeout=lock_timeout,interval=retry_interval)
            else:
                self.db.execute('PRAGMA journal_mode=WAL')
            if stop is not None and stop.is_set():raise lifecycle.ShutdownRequested('Shutdown requested before database initialization')
            self.db.execute('CREATE TABLE IF NOT EXISTS gtk_state (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)')
            row=self.db.execute('SELECT payload FROM gtk_state WHERE id=1').fetchone()
            self.state=json.loads(row[0]) if row else fresh()
            changed=migrate(self.state)
            if not row or changed:self.save()
        except BaseException:
            self.close()
            raise
    def save(self):
        with self._db_lock:
            if self._closed:raise RuntimeError('Database store is closed')
            p='%s' if self.pg else '?'
            self.db.execute(f'INSERT INTO gtk_state (id,payload) VALUES (1,{p}) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload',(json.dumps(self.state,ensure_ascii=False),))
    def close(self):
        # Closing the session releases its advisory lock. Never unlock another worker.
        with self._db_lock:
            if not self._closed:
                self.db.close()
                self._closed=True

def migrate(s):
    """Apply versioned seed changes without overwriting custom edits or post snapshots."""
    changed=False
    if ensure_post_numbers(s):changed=True
    if 'declines' not in s:s['declines']={};changed=True
    for pid,post in s['posts'].items():
        if 'uncomfortable_votes' not in post:
            post['uncomfortable_votes']=dict(s['declines'].get(pid,{}));changed=True
    for key,default in [('reset_cleanup',{}),('reset_boundaries',{}),('channel_tracking',{}),('answer_recovery',{}),('answer_profile',{}),('answer_archive',{}),('skip_events',[]),('skip_share',{}),('collections',{}),('collection_share',{}),('postponed',{})]:
        if key not in s:s[key]=default;changed=True
    if 'question_boundaries' not in s:
        s['question_boundaries']={}
        for pid,post in s['posts'].items():
            mark_boundary(s,post['channel'],pid)
        for pid,record in s.get('reset_cleanup',{}).items():
            mark_boundary(s,record['channel'],pid)
            mark_reset_boundary(s,record['channel'],pid)
        changed=True
    if close_superseded_requests(s):changed=True
    if 'skip_mode' not in s['settings']:s['settings']['skip_mode']='one';changed=True
    if s['settings'].get('title')=='💙 Question of the Day':s['settings']['title']='🩷Question of the Day💙';changed=True
    if 'weights' not in s['settings']:s['settings']['weights']=dict(DEFAULT_WEIGHTS);changed=True
    for key,value in presentation.DEFAULTS.items():
        if key not in s['settings']:s['settings'][key]=value;changed=True
    if not s.get('pending'):
        for revision in (11,12,13):
            if s.get('seed_revision',0)>=revision:continue
            for entry in json.loads(SEED.with_name(f'seed_v{revision}_updates.json').read_text()):
                before,after=entry['before'],entry['after'];q=s['questions'].get(str(before['id']))
                if not q or q['deleted'] or any(q.get(k)!=v for k,v in before.items()):continue
                historical=q['used'] or any(p['qid']==q['id'] for p in s['posts'].values())
                if historical:
                    # Retire known-information prompts even if previously recycled; leave snapshots untouched.
                    if revision==12 and q['id'] in (20,178,201):q['enabled']=False
                    if revision==13 and q['id'] in (29,110,178,326,365):q['enabled']=False
                    # v1.3 wording-only edits may update future posts, never historical snapshots.
                    if revision!=13 or q['id'] in (29,110,178,326,365):continue
                if any(x['id']!=q['id'] and normalized(x['question'])==normalized(after['question']) for x in s['questions'].values()):continue
                q.update(after)
            s['seed_revision']=revision;changed=True
    return changed

def active_question_id(s):
    """Newest committed Discord snowflake, including reset boundaries. Never reopen old posts."""
    ids=set(s['posts']) | {str(x) for x in s.get('question_boundaries',{}).values()} | {str(x) for x in s.get('reset_boundaries',{}).values()}
    newest=max(ids,key=int,default=None)
    return newest if newest in s['posts'] and not s['posts'][newest].get('replaced_by') else None

def question_closed(s,post):
    return str(post)!=active_question_id(s)

def close_superseded_requests(s):
    """A newer post ends old voting; never dispatch a stale queued replacement."""
    active=active_question_id(s);changed=False
    for pid,p in s['posts'].items():
        if pid!=active and p.pop('replacement_requested',None):changed=True
    return changed

def decline(s,post,user,channel):
    p,u=str(post),str(user)
    if p not in s['posts'] or s['posts'][p]['channel']!=str(channel):return False
    s['declines'].setdefault(p,{})[u]=True
    return True

def skip_event(s,post,user,action):
    s['skip_events'].append({'post':str(post),'user':str(user),'action':action,'at':datetime.now(timezone.utc).isoformat(),'shared':bool(s['skip_share'].get(str(user)))})

def request_replacement(s,post,user,channel,participants=None,action='uncomfortable'):
    """Record a reason-free action, enforce per-post policy, queue once."""
    pid,uid=str(post),str(user)
    people={str(x) for x in participants} if participants is not None else None
    p=s['posts'].get(pid)
    if not p or p['channel']!=str(channel) or (people is not None and uid not in people):return 'invalid'
    if question_closed(s,pid):return 'replaced' if p.get('replaced_by') else 'unavailable'
    mode=p.get('skip_mode','one')
    if action not in ('uncomfortable','skip','keep') or (action!='uncomfortable' and mode!='vote'):return 'invalid'
    if action=='uncomfortable':
        uncomfortable=p.setdefault('uncomfortable_votes',dict(s['declines'].get(pid,{})))
        if not uncomfortable.get(uid):skip_event(s,pid,uid,action)
        uncomfortable[uid]=True
        decline(s,pid,uid,channel)
    if p.get('replaced_by'):return 'replaced'
    if p.get('replacement_requested'):return 'queued'
    if mode=='vote':
        votes=p.setdefault('skip_votes',{})
        choice='keep' if action=='keep' else 'skip'
        if votes.get(uid)!=choice and action!='uncomfortable':skip_event(s,pid,uid,'vote_'+choice)
        votes[uid]=choice
        if not people or not all(votes.get(u)=='skip' for u in people):return 'waiting'
    elif mode=='both':
        if not people or not all(p.get('uncomfortable_votes',{}).get(u) for u in people):return 'waiting'
    if not choose_replacement(s,pid):return 'exhausted'
    p['replacement_requested']=True
    return 'queued'

def skip_vote_count(post,participants):
    """Count only distinct, configured participants with a current skip vote."""
    votes=post.get('skip_votes',{})
    return sum(votes.get(u)=='skip' for u in {str(x) for x in participants})

def action_vote_count(post,participants,kind):
    return sum(bool(post.get(kind+'_votes',{}).get(u)) for u in {str(x) for x in participants})

def vote_postpone(s,post,user,channel,participants,now):
    pid,uid=str(post),str(user);p=s['posts'].get(pid);people={str(x) for x in participants}
    if not p or p['channel']!=str(channel) or uid not in people:return 'invalid'
    if question_closed(s,pid):return 'unavailable'
    q=s['questions'].get(str(p['qid']))
    if not q or not q['used'] or not q['enabled'] or q['deleted'] or p.get('replacement_requested') or p.get('replaced_by') or p.get('postponed') or s.get('pending'):return 'unavailable'
    if next((k for k,x in reversed(list(s['posts'].items())) if x['qid']==p['qid']),None)!=pid:return 'unavailable'
    votes=p.setdefault('postpone_votes',{})
    if not votes.get(uid):
        votes[uid]=True;skip_event(s,pid,uid,'postpone')
    required=1 if p.get('skip_mode','one')=='one' else len(people)
    if action_vote_count(p,people,'postpone')<required:return 'waiting'
    return postpone(s,pid,uid,channel,people,7,now)

def vote_locked(s,post):
    """A replacement may be withdrawn until its Discord delivery is attempted."""
    if post.get('replaced_by'):return True
    pending=s.get('pending') or {}
    return str(pending.get('replacement_for',''))==str(post.get('message')) and pending.get('delivery_phase')!='prepared'

def cancel_queued_vote(s,pid,p,people):
    if not p.get('replacement_requested'):return
    mode=p.get('skip_mode','one');required=1 if mode=='one' else len(people)
    count=action_vote_count(p,people,'postpone') if p.get('postponed') else skip_vote_count(p,people) if mode=='vote' else action_vote_count(p,people,'uncomfortable')
    if count>=required:return
    p.pop('replacement_requested',None)
    if p.pop('postponed',False):
        hold=s['postponed'].get(str(p['qid']))
        if hold and hold['post']==pid:s['postponed'].pop(str(p['qid']),None)
    pending=s.get('pending') or {}
    if str(pending.get('replacement_for',''))==pid and pending.get('delivery_phase')=='prepared':s['pending']=None

def toggle_question_vote(s,post,user,channel,participants,action,now):
    """Toggle a vote, including a queued but not yet dispatched replacement."""
    pid,uid=str(post),str(user);p=s['posts'].get(pid);people={str(x) for x in participants}
    if not p or p['channel']!=str(channel) or uid not in people or action not in ('skip','uncomfortable','postpone'):return 'invalid'
    mode=p.get('skip_mode','one')
    if action=='skip' and mode!='vote':return 'invalid'
    if question_closed(s,pid) or vote_locked(s,p):return 'unavailable'
    skip=p.setdefault('skip_votes',{});uncomfortable=p.setdefault('uncomfortable_votes',dict(s['declines'].get(pid,{})))
    prior=p.setdefault('skip_before_uncomfortable',{})
    queued=bool(p.get('replacement_requested') or p.get('postponed'))
    def cleared():
        skip_event(s,pid,uid,'undo');cancel_queued_vote(s,pid,p,people);return 'cleared'
    if action=='postpone':
        votes=p.setdefault('postpone_votes',{})
        if votes.pop(uid,None):return cleared()
        if queued:return 'unavailable'
        return vote_postpone(s,pid,uid,channel,people,now)
    if action=='uncomfortable':
        if uncomfortable.pop(uid,None):
            clear_decline(s,pid,uid)
            if not prior.pop(uid,None) and skip.get(uid)=='skip':skip.pop(uid,None)
            return cleared()
        if queued:return 'unavailable'
        if skip.get(uid)=='skip':prior[uid]=True
        return request_replacement(s,pid,uid,channel,people,action)
    if skip.get(uid)=='skip':
        skip.pop(uid,None);uncomfortable.pop(uid,None);prior.pop(uid,None);clear_decline(s,pid,uid)
        return cleared()
    if queued:return 'unavailable'
    return request_replacement(s,pid,uid,channel,people,action)

def undo_skip(s,post,user):
    pid,uid=str(post),str(user);p=s['posts'].get(pid,{})
    if question_closed(s,pid):return False
    changed=clear_decline(s,pid,uid)
    if not p.get('replacement_requested') and not p.get('replaced_by'):
        changed=(p.get('skip_votes',{}).pop(uid,None) is not None) or changed
        for key in ('uncomfortable_votes','postpone_votes','skip_before_uncomfortable'):
            changed=(p.get(key,{}).pop(uid,None) is not None) or changed
    if changed:skip_event(s,pid,uid,'undo')
    return changed

def skip_history(s,viewer,query='',user='',action='all'):
    """Never disclose another person's identity without explicit sharing at action time and now."""
    viewer=str(viewer);query=query.casefold();user=str(user)
    rows=[]
    for e in reversed(s['skip_events']):
        if e['user']!=viewer and not (e.get('shared') and s['skip_share'].get(e['user'])):continue
        p=s['posts'].get(e['post'])
        if not p or (user and e['user']!=user) or (action!='all' and e['action']!=action):continue
        if query and query not in p['question'].casefold() and query!=str(p['qid']) and query!=e['post']:continue
        rows.append({**e,'question':p['question'],'qid':p['qid'],'channel':p['channel'],'replacement':p.get('replaced_by'),'mode':p.get('skip_mode','one')})
    return rows

def choose_replacement(s,post,rng=random):
    p=s['posts'][str(post)]
    pool=[q for q in available(s) if q['id']!=p['qid']]
    if not pool:return None
    same=[q for q in pool if q['category']==p['category']]
    if same:pool=same
    else:
        counts=s['schedule']['counts'];weights=s['settings'].get('weights',DEFAULT_WEIGHTS);lowest=min(counts.get(q['category'],0)/weights[q['category']] for q in pool)
        pool=[q for q in pool if counts.get(q['category'],0)/weights[q['category']]==lowest]
    priority=max(q.get('priority',0) for q in pool)
    return rng.choice([q for q in pool if q.get('priority',0)==priority])

def next_replacement(s):
    pid=active_question_id(s)
    return pid if pid and s['posts'][pid].get('replacement_requested') else None

def is_declined(s,post,user):return bool(s.get('declines',{}).get(str(post),{}).get(str(user)))

def clear_decline(s,post,user):
    p,u=str(post),str(user);rows=s['declines'].get(p,{})
    existed=rows.pop(u,None) is not None
    if not rows:s['declines'].pop(p,None)
    return existed

def log(s,actor,action,details=None):
    event={'at':datetime.now(timezone.utc).isoformat(),'actor':str(actor),'action':action}
    if details:event.update(details)
    s['logs'].append(event)
    s['logs']=s['logs'][-1000:]
def available(s,adult=True,now=None):
    now=now or datetime.now(timezone.utc)
    weights=s.get('settings',{}).get('weights',DEFAULT_WEIGHTS)
    held=s.get('postponed',{})
    def ready(q):
        hold=held.get(str(q['id']))
        if hold is not None:
            until=hold.get('until')
            if not until or datetime.fromisoformat(until)>now:return False
            # Do not repost before the original's replacement is resolved.
            if s['posts'].get(hold['post'],{}).get('replacement_requested'):return False
            return True
        return not q['used']
    return [q for q in s['questions'].values() if q['enabled'] and not q['deleted'] and weights[q['category']]>0 and ready(q) and (adult or not q['adult'])]
def choose(s,adult=True,scheduled=True,rng=random):
    pool=available(s,adult)
    if not pool:return None
    if not scheduled:return rng.choice(pool)
    sc=s['schedule']; counts=sc['counts']; groups={c:[q for q in pool if q['category']==c] for c in CATEGORIES}
    # Least-served available category; ties random, avoid consecutive same where possible.
    cats=[c for c,qs in groups.items() if qs]; weights=s['settings'].get('weights',DEFAULT_WEIGHTS);low=min(counts.get(c,0)/weights[c] for c in cats)
    choices=[c for c in cats if counts.get(c,0)/weights[c]==low]
    if len(choices)>1 and sc['last'] in choices:choices.remove(sc['last'])
    selected=groups[rng.choice(choices)]
    priority=max(q.get('priority',0) for q in selected)
    return rng.choice([q for q in selected if q.get('priority',0)==priority])
def add(s,text,category,adult=False):
    text=text.strip()
    if not 5<=len(text)<=500 or category not in CATEGORIES:raise ValueError('Question must be 5–500 characters and use a valid category')
    if any(normalized(q['question'])==normalized(text) for q in s['questions'].values()):raise ValueError('Duplicate question (including deleted history)')
    i=max(map(int,s['questions']),default=0)+1
    s['questions'][str(i)]={'id':i,'question':text,'category':category,'adult':bool(adult or category=='intimacy'),'enabled':True,'used':False,'deleted':False};return i

def edit(s,i,text,cat,adult):
    q=s['questions'][str(i)]; text=text.strip()
    if q['deleted'] or not 5<=len(text)<=500 or cat not in CATEGORIES:raise ValueError('Invalid question')
    if any(x['id']!=q['id'] and normalized(x['question'])==normalized(text) for x in s['questions'].values()):raise ValueError('Duplicate question')
    q.update(question=text,category=cat,adult=bool(adult or cat=='intimacy'),priority=0)
def next_due(settings,now):
    local=now.astimezone(ZoneInfo(settings['zone'])); at=time.fromisoformat(settings['time']); d=local.date()
    if local.time().replace(tzinfo=None)>=at:d+=timedelta(days=1)
    return d.isoformat()
def due_now(s,now):
    sc=s['schedule']; cfg=s['settings']; local=now.astimezone(ZoneInfo(cfg['zone']))
    return sc['status']=='active' and sc['remaining']>0 and bool(sc['due']) and (sc.get('start_now',False) or local.date()>date.fromisoformat(sc['due']) or (local.date()==date.fromisoformat(sc['due']) and local.time().replace(tzinfo=None)>=time.fromisoformat(cfg['time'])))
def start(s,days,now,immediate=False):
    if not 1<=days<=3650:raise ValueError('Days must be 1–3650')
    s['schedule']={'status':'active','remaining':days,'due':next_due(s['settings'],now),'sent':0,'counts':{},'last':None};s['notice']=None
    if immediate:
        s['schedule']['due']=now.astimezone(ZoneInfo(s['settings']['zone'])).date().isoformat()
        s['schedule']['start_now']=True

def ensure_post_numbers(s):
    """Backfill existing posts in chronological order; never reuse assigned numbers."""
    posts=s['posts'];original=s.get('post_sequence');counter=max([int(original or 0)]+[int(p.get('post_number',0)) for p in posts.values()]);changed=False
    for _,p in sorted(posts.items(),key=lambda pair:int(pair[0])):
        if not p.get('post_number'):
            counter+=1;p['post_number']=counter;changed=True
    if original!=counter:s['post_sequence']=counter;changed=True
    return changed

def post_matches(s,post,query):
    query=query.strip().casefold()
    if not query:return True
    if query.startswith('#'):return query[1:]==str(post_number(s,post))
    if query.startswith('pool:'):return query[5:].strip()==str(post['qid'])
    return query in post['question'].casefold() or query in (str(post['qid']),str(post_number(s,post)),str(post['message']))

def post_number(s,post):
    # Fallback supports pre-migration snapshots and test fixtures; production migrates on startup.
    if post.get('post_number'):return post['post_number']
    return 1+sum(int(pid)<int(post['message']) for pid in s['posts'])

def commit_post(s,pending,message_id):
    previous=active_question_id(s)
    q=s['questions'][str(pending['qid'])]; q['used']=True;s['postponed'].pop(str(q['id']),None)
    ensure_post_numbers(s)
    s['post_sequence']+=1
    s['posts'][str(message_id)]={**pending,'message':str(message_id),'post_number':s['post_sequence']}
    mark_boundary(s,pending['channel'],message_id)
    if pending.get('replacement_for'):
        original=s['posts'][str(pending['replacement_for'])]
        original['replaced_by']=str(message_id);original.pop('replacement_requested',None)
    if pending['scheduled']:
        sc=s['schedule']; c=pending['category']; sc['counts'][c]=sc['counts'].get(c,0)+1;sc['last']=c;sc['sent']+=1
        if sc['sent']>=pending['per_day']:
            sc.pop('start_now',None);sc['sent']=0;sc['remaining']-=1;sc['due']=(date.fromisoformat(sc['due'])+timedelta(days=1)).isoformat()
            if sc['remaining']<=0:sc['status']='completed';s['notice']='Schedule complete. Open /owner → Schedule → Extend to continue.'
    s['pending']=None
    close_superseded_requests(s)
    return previous if previous and question_closed(s,previous) else None

def mark_boundary(s,channel,mid):
    boundaries=s.setdefault('question_boundaries',{});ch=str(channel);mid=str(mid)
    if int(mid)>int(boundaries.get(ch,0)):boundaries[ch]=mid

def mark_reset_boundary(s,channel,mid):
    boundaries=s.setdefault('reset_boundaries',{});ch=str(channel);mid=str(mid)
    if int(mid)>int(boundaries.get(ch,0)):boundaries[ch]=mid

def enable_channel_answers(s,user,share=False):
    """Explicit opt-in: include existing messages in the active window and future windows."""
    uid=str(user);ch=str(s['settings']['channel']);pid=s.get('question_boundaries',{}).get(ch)
    s['consent'][uid]=True;s['share'][uid]=bool(share);s['channel_tracking'][uid]=True
    if not s.get('answer_recovery',{}).get(uid) or s['answer_recovery'][uid]['channel']!=ch:
        s.setdefault('answer_recovery',{})[uid]={'channel':ch,'floor':pid or '0','cursors':{}}



def configure_answer_profile(s,user,share=False):
    """A single explicit choice for automatic answers, owner review, collections and skip sharing."""
    uid=str(user)
    enable_channel_answers(s,uid,share)
    s['collection_share'][uid]=bool(share)
    s['skip_share'][uid]=bool(share)
    s.setdefault('answer_profile',{})[uid]='shared' if share else 'private'


def initialize_owner_answers(s,owner,participants):
    """The owner requested automatic tracking of their own data in this release.
    Never infer the other participant's consent or overwrite a later opt-out.
    """
    uid=str(owner)
    if int(owner) not in participants or uid in s.get('answer_profile',{}):return False
    configure_answer_profile(s,uid,True)
    return True


def refresh_answer_scopes(s,participants):
    """Repair missing/old-channel scopes for already authorized channel tracking only."""
    changed=False
    ch=str(s['settings']['channel'])
    for uid in map(str,participants):
        if not s['consent'].get(uid) or not s['channel_tracking'].get(uid):continue
        scope=s.get('answer_recovery',{}).get(uid)
        if not scope or scope['channel']!=ch:
            enable_channel_answers(s,uid,s['share'].get(uid,False));changed=True
    return changed


def recovery_window(s,pid):
    """Bounded known question interval. Do not reconstruct across a historic reset gap."""
    pid=str(pid);p=s['posts'].get(pid)
    if not p or p['channel']!=str(s['settings']['channel']) or s.get('pending'):return None
    ch=p['channel'];reset=int(s.get('reset_boundaries',{}).get(ch,0))
    if int(pid)<=reset:return None
    upper=min((int(k) for k,q in s['posts'].items() if q['channel']==ch and int(k)>int(pid)),default=None)
    return ch,upper


def recovery_users(s,pid,viewer,owner,participants,owner_review=False):
    window=recovery_window(s,pid);uid=str(viewer)
    if not window or int(viewer) not in participants:return []
    ch,_=window;out=[]
    for u in sorted(str(x) for x in participants):
        if u!=uid and not (owner_review and int(viewer)==owner and s['consent'].get(uid) and s['share'].get(u)):continue
        scope=s.get('answer_recovery',{}).get(u)
        if not scope or scope['channel']!=ch or int(pid)<int(scope['floor']) or not s['consent'].get(u) or not s['channel_tracking'].get(u):continue
        out.append(u)
    return out

def track_message(s,mid,user,channel,participants,reference=None):
    """Index opted-in participant message IDs only; never accept or store message bodies."""
    uid,ch,mid=str(user),str(channel),str(mid)
    if uid not in {str(p) for p in participants} or not s['consent'].get(uid):return False
    if mid in s['replies']:return False
    if s.get('channel_tracking',{}).get(uid):
        if ch!=str(s['settings']['channel']):return False
        # Use the latest boundary, including reset/deleted boundaries. Never fall back to an older question.
        pid=s.get('question_boundaries',{}).get(ch)
        if not pid:return False
        if int(mid)<=int(pid):
            # A queued event can arrive after a newer question commits. Use Discord ID ordering,
            # but never guess across a reset boundary.
            if int(mid)<=int(s.get('reset_boundaries',{}).get(ch,0)):return False
            pid=max((k for k,p in s['posts'].items() if p['channel']==ch and int(k)<int(mid)),key=int,default=None)
            if pid and int(pid)<=int(s.get('reset_boundaries',{}).get(ch,0)):return False
        if not pid or pid not in s['posts']:return False
        return add_reply(s,mid,pid,uid,ch)
    # Legacy consent covers direct replies only; do not silently broaden it.
    return bool(reference and add_reply(s,mid,reference,uid,ch))

def remove_answer(s,mid):
    mid=str(mid);archived=archive.deleted(s,mid);removed=s['replies'].pop(mid,None) is not None or archived
    remove_bookmarks_for_message(s,mid)
    return removed

def personal_replies(s,user,post=None):
    return sorted((r for r in visible_replies(s,user,post) if r['user']==str(user)),key=lambda r:int(r['message']))

def add_reply(s,mid,post,user,channel):
    if str(post) not in s['posts'] or not s['consent'].get(str(user)):return False
    if s['posts'][str(post)]['channel']!=str(channel):return False
    s['replies'][str(mid)]={'post':str(post),'user':str(user),'channel':str(channel),'message':str(mid)};clear_decline(s,post,user);return True

def revoke(s,user):
    archive.clear_user(s,user)
    u=str(user);s.setdefault('answer_profile',{})[u]='off';s['consent'].pop(u,None);s.get('channel_tracking',{}).pop(u,None);s.get('answer_recovery',{}).pop(u,None);s['share'].pop(u,None);s['skip_share'].pop(u,None)
    s['skip_events']=[e for e in s['skip_events'] if e['user']!=u]
    for p in s['posts'].values():
        for key in ('skip_votes','uncomfortable_votes','postpone_votes','skip_before_uncomfortable'):p.get(key,{}).pop(u,None)
    removed=[k for k,v in s['replies'].items() if v['user']==u]
    for mid in removed:remove_bookmarks_for_message(s,mid)
    s['replies']={k:v for k,v in s['replies'].items() if v['user']!=u}
    for p in list(s['declines']):clear_decline(s,p,u)
    s['collections'].pop(u,None);s['collection_share'].pop(u,None)

def visible_replies(s,user,post=None):
    u=str(user)
    if not s['consent'].get(u):return []
    return [r for r in s['replies'].values() if (post is None or r['post']==str(post)) and s['consent'].get(r['user']) and (r['user']==u or s['share'].get(r['user']))]


def set_weights(s,values):
    if set(values)!=set(CATEGORIES) or any(type(x)!=int or not 0<=x<=10 for x in values.values()) or not any(values.values()):raise ValueError('Use eight weights from 0 to 10; at least one must be positive')
    s['settings']['weights']=dict(values)
    # A new allocation period avoids a backlog of categories after a weight change.
    s['schedule']['counts']={};s['schedule']['last']=None

def postpone(s,post,user,channel,participants,days,now):
    pid,uid=str(post),str(user);p=s['posts'].get(pid)
    if days not in (1,7,14,30,None) or uid not in {str(x) for x in participants} or not p or p['channel']!=str(channel):return 'invalid'
    q=s['questions'].get(str(p['qid']))
    if not q or not q['used'] or not q['enabled'] or q['deleted'] or p.get('replaced_by') or p.get('replacement_requested') or p.get('postponed') or s.get('pending'):return 'unavailable'
    if question_closed(s,pid):return 'unavailable'
    # Stale posts must not postpone a later recycled occurrence.
    if next((k for k,x in reversed(list(s['posts'].items())) if x['qid']==p['qid']),None)!=pid:return 'unavailable'
    if not choose_replacement(s,pid):return 'exhausted'
    until=(now+timedelta(days=days)).isoformat() if days else None
    s['postponed'][str(p['qid'])]={'post':pid,'until':until}
    p['postponed']=True;p['replacement_requested']=True
    return 'queued'

def reset_candidates(s):
    """Reset all posted occurrences, including earlier rotation-only resets."""
    queued={str(p['qid']) for p in s['posts'].values() if p.get('replacement_requested')}
    historical={str(p['qid']) for p in s['posts'].values()}
    pending=s.get('pending');eligible=[];blocked=[]
    for key,q in s['questions'].items():
        if not q['used'] and key not in historical:continue
        (blocked if key in queued or pending else eligible).append(key)
    return eligible,blocked

def recycle_question(s,q):
    return bool(reset_questions(s,[q['id']])[0])

def reset_questions(s,targets=None):
    """Remove bot post history and associated metadata; queue only bot-message deletions."""
    eligible,blocked=reset_candidates(s);requested=None if targets is None else {str(q) for q in targets}
    chosen=[q for q in eligible if requested is None or q in requested]
    removed={pid:p for pid,p in s['posts'].items() if str(p['qid']) in chosen}
    cleanup=s.setdefault('reset_cleanup',{})
    for pid,p in removed.items():
        mark_boundary(s,p['channel'],pid);mark_reset_boundary(s,p['channel'],pid)
        cleanup[pid]={'channel':p['channel'],'attempts':0,'retry_at':None}
        s['posts'].pop(pid);s['declines'].pop(pid,None)
    for scope in s.get('answer_recovery',{}).values():
        for pid in removed:scope.get('cursors',{}).pop(pid,None)
    archive.clear_posts(s,removed)
    removed_replies={mid for mid,r in s['replies'].items() if r['post'] in removed}
    for mid in removed_replies:s['replies'].pop(mid,None)
    for uid,rows in s['collections'].items():
        s['collections'][uid]={k:r for k,r in rows.items() if r['post'] not in removed and r.get('reply') not in removed_replies}
    s['skip_events']=[e for e in s['skip_events'] if e['post'] not in removed]
    for p in s['posts'].values():
        if p.get('replacement_for') in removed:p.pop('replacement_for',None)
        # Retain the fact that a surviving original was replaced, but not a link to the deleted post.
        if p.get('replaced_by') in removed:p['replaced_by']='reset';p['replacement_removed']=True
    for key in chosen:
        s['postponed'].pop(key,None);s['questions'][key]['used']=False
    if chosen and not s['posts']:
        s['schedule']['counts']={};s['schedule']['last']=None
    skipped=len(blocked) if requested is None else len(requested-set(chosen))
    return chosen,skipped


def collection_access(s,viewer,target,owner,participants):
    viewer,target,owner=str(viewer),str(target),str(owner);people={str(x) for x in participants}
    return target in people and (viewer==target or (viewer==owner and bool(s['collection_share'].get(target))))

def bookmark(s,user,post,kind,reply=None):
    u,p=str(user),str(post)
    if p not in s['posts'] or kind not in ('remember','favorite'):raise ValueError('Unknown question or collection')
    if reply is not None:
        r=s['replies'].get(str(reply))
        if not r or r['post']!=p or not s['consent'].get(r['user']) or (r['user']!=u and not s['share'].get(r['user'])):raise ValueError('Choose an available shared reply from answer history')
    key=kind+':'+p+':'+str(reply or '')
    s['collections'].setdefault(u,{})[key]={'kind':kind,'post':p,'reply':str(reply) if reply is not None else None}
    return key

def collection_rows(s,viewer,target,owner,participants,kind='all',query=''):
    if not collection_access(s,viewer,target,owner,participants):raise ValueError('Private collection; owner access requires the saver to opt in')
    out=[]
    for key,r in reversed(list(s['collections'].get(str(target),{}).items())):
        p=s['posts'].get(r['post'])
        if not p or (kind!='all' and kind!=r['kind']) or (query.casefold() not in p['question'].casefold() and query!=str(p['qid'])):continue
        reply=s['replies'].get(r['reply']) if r['reply'] else None
        if r['reply'] and (not reply or not s['consent'].get(reply['user']) or (reply['user']!=str(viewer) and not s['share'].get(reply['user']))):continue
        out.append({**r,'key':key,'question':p['question'],'qid':p['qid'],'channel':p['channel'],'message':r['post'],'reply_record':reply})
    return out

def revisit(s,user,kind='all',query=''):
    u=str(user);answered={r['post'] for r in s['replies'].values() if r['user']==u};out=[]
    for pid,p in sorted(s['posts'].items(),key=lambda pair:int(pair[0]),reverse=True):
        flags=[]
        if pid in answered:flags.append('answered')
        else:flags.append('unanswered' if s['consent'].get(u) else 'unknown')
        if is_declined(s,pid,u):flags.append('uncomfortable')
        if p.get('replaced_by'):flags.append('replaced')
        if p.get('postponed'):flags.append('postponed')
        if kind!='all' and kind not in flags and kind!=p.get('category'):continue
        if not post_matches(s,p,query):continue
        out.append({**p,'flags':flags})
    return out

def progress(s,user):
    rows=revisit(s,user);unique={p['qid'] for p in rows}
    return {'posted':len(rows),'unique':len(unique),'available':len(available(s)),'remaining_days':s['schedule']['remaining'],'answered':sum('answered' in p['flags'] for p in rows),'unanswered':sum('unanswered' in p['flags'] for p in rows),'unknown':sum('unknown' in p['flags'] for p in rows),'replaced':sum('replaced' in p['flags'] for p in rows),'postponed':sum('postponed' in p['flags'] for p in rows),'favorites':sum(r['kind']=='favorite' for r in s['collections'].get(str(user),{}).values()),'saved':sum(r['kind']=='remember' for r in s['collections'].get(str(user),{}).values()),'uncomfortable':sum('uncomfortable' in p['flags'] for p in rows)}

def remove_bookmarks_for_message(s,mid):
    mid=str(mid)
    for u,rows in s['collections'].items():
        s['collections'][u]={k:r for k,r in rows.items() if mid not in (r['post'],r['reply'])}
