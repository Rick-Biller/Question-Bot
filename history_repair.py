"""Automatic upgrade reconciliation of authorized message references and stored audit labels.
No new consent, archive eligibility, retention or historical message-content storage.
"""
import re
import core
import presentation
from copy import deepcopy

REVISION = 1
DELIVERY_ACTIONS = {'scheduled','replacement','random','specific'}

def delivery_detail(state, message_id):
    p=state['posts'][str(message_id)]
    return f"Question #{core.post_number(state,p)} · Pool ID {p['qid']} · Channel <#{p['channel']}> · Message {message_id}"

def repair_logs(state):
    changed=0
    for event in state['logs']:
        if event.get('action') not in DELIVERY_ACTIONS:continue
        detail=event.get('detail','')
        match=re.fullmatch(r'Question #(\d+) · (?:Channel <#(\d+)> · )?Message (\d+)',detail)
        if not match:continue
        qid,ch,mid=match.groups();p=state['posts'].get(mid)
        if not p or str(p['qid'])!=qid or (ch and p['channel']!=ch):continue
        old=deepcopy(event)
        event['detail']=delivery_detail(state,mid);changed+=1
        # Only attempt an exact match against the currently configured private log channel.
        if state['settings'].get('log_channel'):
            state.setdefault('history_log_repairs',{})[mid]={'channel':str(state['settings']['log_channel']),'old':old,'new':deepcopy(event)}
    return changed

def prepare(state,participants):
    """Recheck previously scanned windows once on upgrade, never before consent or across resets."""
    changed=repair_logs(state)>0
    if state.get('history_repair_revision',0)>=REVISION:return changed
    for uid in map(str,participants):
        scope=state.get('answer_recovery',{}).get(uid)
        if not scope or not state['consent'].get(uid) or not state['channel_tracking'].get(uid):continue
        for pid in list(scope.get('cursors',{})):
            if core.recovery_users(state,pid,int(uid),int(uid),participants):scope['cursors'].pop(pid,None)
    state['history_repair_revision']=REVISION
    return True

def windows(state,participants,closed=True):
    """Return pending authorized scan jobs. Active windows are revisited periodically."""
    jobs=[]
    for pid in sorted(state['posts'],key=int,reverse=True):
        window=core.recovery_window(state,pid)
        if not window:continue
        _,upper=window
        if (upper is not None)!=closed:continue
        for uid in sorted(participants):
            if str(uid) not in core.recovery_users(state,pid,uid,uid,participants):continue
            scope=state['answer_recovery'][str(uid)]
            cursor=int(scope.get('cursors',{}).get(pid,pid))
            if upper is None or cursor<upper-1:jobs.append((uid,pid))
    return jobs


def log_matches(message, event, bot_id):
    """Require the exact old audit body and bot author; never edit participant messages."""
    if message.author.id!=bot_id:return False
    text=presentation.format_event(event)
    if getattr(message,'embeds',[]):
        if len(message.embeds)!=1:return False
        e=message.embeds[0]
        return e.title==event.get('label') and e.description==text.split('\n',1)[1]
    return message.content==text
