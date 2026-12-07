"""Explicit owner self-history only. No other participant's content is archived.
Encrypted snapshots, bounded lifetime, and no retroactive collection.
Question categories do not classify the content of an owner-authored message.
Do not use this archive to collect legally sensitive information.
"""
import os
from datetime import datetime, timezone, timedelta

DAYS=30
MAX_VERSIONS=20
MAX_CHARS=4000

def clock():return datetime.now(timezone.utc)

def cipher():
    key=os.getenv('ANSWER_ARCHIVE_KEY','')
    if not key:return None
    from cryptography.fernet import Fernet
    return Fernet(key.encode('ascii'))

def eligible(s,r):
    owner=os.getenv('OWNER_ID','')
    p=s.get('posts',{}).get(r['post'])
    return bool(owner and r['user']==owner and s.get('consent',{}).get(owner) and s.get('channel_tracking',{}).get(owner) and p and r['channel']==str(s['settings']['channel']))

def prune(s,at=None):
    at=at or clock();rows=s.setdefault('answer_archive',{});removed=False
    for mid,r in list(rows.items()):
        if datetime.fromisoformat(r['expires'])<=at or not eligible(s,r):
            rows.pop(mid);removed=True
    return removed

def capture(s,mid,text,at=None,initial=True):
    if not isinstance(text,str) or not text.strip():return False
    mid=str(mid);at=at or clock();r=s['replies'].get(mid)
    if not r or not eligible(s,r):return False
    c=cipher()
    if c is None:return False
    rows=s.setdefault('answer_archive',{});old=rows.get(mid)
    if old and (old.get('deleted') or datetime.fromisoformat(old['expires'])<=at):return False
    if old is None and not initial:return False
    if old is None:old={**r,'expires':(at+timedelta(days=DAYS)).isoformat(),'versions':[],'deleted':None,'omitted':0}
    versions=old['versions'];text=text[:MAX_CHARS]
    if versions:
        from cryptography.fernet import InvalidToken
        try:
            if c.decrypt(versions[-1]['text'].encode()).decode()==text:return False
        except InvalidToken:
            # Never discard old ciphertext or interrupt normal answer indexing on key mismatch.
            return False
    versions.append({'at':at.isoformat(),'text':c.encrypt(text.encode()).decode()})
    if len(versions)>MAX_VERSIONS:
        # Keep original and most recent revisions. Disclose omitted middle revisions.
        versions.pop(1);old['omitted']+=1
    rows[mid]=old
    return True

def deleted(s,mid,at=None):
    r=s.get('answer_archive',{}).get(str(mid));at=at or clock()
    if not r or r.get('deleted') or not eligible(s,r) or datetime.fromisoformat(r['expires'])<=at:return False
    r['deleted']=at.isoformat();return True

def record(s,mid,viewer,at=None):
    r=s.get('answer_archive',{}).get(str(mid));at=at or clock()
    if not r or str(viewer)!=r['user'] or not eligible(s,r) or datetime.fromisoformat(r['expires'])<=at or cipher() is None:return None
    return r

def texts(s,mid,viewer):
    r=record(s,mid,viewer)
    if not r:return []
    c=cipher();out=[]
    from cryptography.fernet import InvalidToken
    try:
        for v in r['versions']:out.append((v['at'],c.decrypt(v['text'].encode()).decode()))
    except InvalidToken:return []
    return out

def deleted_rows(s,viewer,post):
    return [{k:r[k] for k in ('post','user','channel','message')} for mid,r in s.get('answer_archive',{}).items() if r['post']==str(post) and r.get('deleted') and record(s,mid,viewer) and mid not in s['replies']]

def clear_user(s,uid):
    for mid,r in list(s.get('answer_archive',{}).items()):
        if r['user']==str(uid):s['answer_archive'].pop(mid)

def clear_posts(s,posts):
    for mid,r in list(s.get('answer_archive',{}).items()):
        if r['post'] in posts:s['answer_archive'].pop(mid)
