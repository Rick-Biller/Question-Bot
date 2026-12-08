from __future__ import annotations
import asyncio, io, json, csv, logging, os, re, threading
import lifecycle
from datetime import datetime, timezone, timedelta, date
from zoneinfo import ZoneInfo
import discord
from discord.ext import tasks
from discord import app_commands
import core
import mobile
import presentation
import history_repair
from types import SimpleNamespace
from collections import deque
from copy import deepcopy

if __name__=='__main__':lifecycle.configure_logging()
GUILD=int(os.environ['GUILD_ID']); OWNER=int(os.environ['OWNER_ID'])
PEOPLE={int(x.strip()) for x in os.environ['PARTICIPANT_IDS'].split(',') if x.strip()}
if len(PEOPLE)!=2:raise RuntimeError('PARTICIPANT_IDS must contain exactly two distinct users')
store=None; s=None; lock=asyncio.Lock(); no_mentions=discord.AllowedMentions.none()
now=lambda:datetime.now(timezone.utc)
view_refresh_queue={}  # Ordered retry queue: None = ready; datetime = retry after.
BUTTON_MAINTENANCE_INTERVAL=15
BUTTON_RETRY_SECONDS=30
scheduler_state={'status':'Starting','last_check':None,'detail':'Waiting for Discord'}

# Bounded Discord requests avoid indefinitely holding the state lock. A timed-out send
# is ambiguous, so the durable pending record is NOT cleared.
DISCORD_IO_TIMEOUT=20
async def discord_io(awaitable):
    return await asyncio.wait_for(awaitable, timeout=DISCORD_IO_TIMEOUT)

def scheduler_report(status,detail=''):
    changed=(scheduler_state['status'],scheduler_state['detail'])!=(status,detail)
    scheduler_state.update(status=status,detail=detail,last_check=now().isoformat())
    stamp=now()
    last_report=scheduler_state.get('last_report')
    if changed or not last_report or (stamp-datetime.fromisoformat(last_report)).total_seconds()>=300:
        scheduler_state['last_report']=stamp.isoformat()
        if status in ('Blocked','Failed'):logging.error('Scheduler %s: %s',status,detail)
        else:logging.info('Scheduler %s: %s',status,detail)


async def persist():
    # All runtime writes are serialized by lock; do not block Discord acknowledgements.
    await lifecycle.durable_call(store.save)

def allowed(i,permission):
    if i.guild_id!=GUILD:return False
    if i.user.id==OWNER:return True
    keys=[f'u:{i.user.id}']+[f'r:{r.id}' for r in getattr(i.user,'roles',[])]; grants=s['grants']
    return any(permission in grants.get(k,[]) or 'all' in grants.get(k,[]) for k in keys)
def participant(i):return i.guild_id==GUILD and i.user.id in PEOPLE
async def say(i,text,view=None,file=None):
    kw={'ephemeral':True,'allowed_mentions':no_mentions}
    if view is not None:kw['view']=view
    if file is not None:kw['file']=file
    if i.response.is_done():await i.followup.send(text,**kw)
    else:await i.response.send_message(text,**kw)
async def channel(cid,private=True):
    ch=client.get_channel(int(cid)) or await discord_io(client.fetch_channel(int(cid)))
    if not isinstance(ch,discord.TextChannel) or ch.guild.id!=GUILD:raise ValueError('Choose a text channel in the configured server')
    if private and ch.permissions_for(ch.guild.default_role).view_channel:raise ValueError('Channel must deny View Channel to @everyone')
    me=ch.guild.me
    p=ch.permissions_for(me)
    if not(p.view_channel and p.send_messages and p.read_message_history):raise ValueError('Bot needs View Channel, Send Messages and Read Message History')
    return ch
async def notify(text,kind='notice'):
    cid=s['settings']['log_channel'] if kind=='log' else (s['settings']['notify'] or s['settings']['channel'])
    if not cid:return False
    try:
        ch=await channel(cid);await discord_io(ch.send(text[:1900],allowed_mentions=no_mentions));return True
    except Exception:logging.warning('Notification failed (%s)',kind);return False
async def record(actor,action,details=None):
    core.log(s,actor,action,details or {'label':presentation.LABELS.get(action,action.replace('_',' ').capitalize()),'changes':[],'detail':''});await persist()
    if s['settings']['log_channel']:
        event=s['logs'][-1]
        try:
            ch=await channel(s['settings']['log_channel'])
            text=presentation.format_event(event)
            if ch.permissions_for(ch.guild.me).embed_links:
                color=0x22C55E if action in ('start','resume','scheduled','replacement','test','random','specific') else 0xF59E0B if action in ('pause','stop','toggle','grant') else 0x3478F6
                embed=discord.Embed(title=event['label'],description=text.split('\n',1)[1],color=color,timestamp=datetime.fromisoformat(event['at']))
                await discord_io(ch.send(embed=embed,allowed_mentions=no_mentions))
            else:await discord_io(ch.send(text,allowed_mentions=no_mentions))
        except Exception:logging.exception('Management log delivery failed')

def make_payload(q,ch,scheduled):
    cfg=s['settings'];return {'qid':q['id'],'question':q['question'],'category':q['category'],'adult':q['adult'],'channel':str(ch.id),'at':now().isoformat(),'scheduled':scheduled,'per_day':cfg['per_day'],**presentation.settings(cfg),'users':cfg['users'][:],'roles':cfg['roles'][:],'skip_mode':cfg['skip_mode']}
def post_body(p):
    return presentation.render({**p,'mode':'text','users':[],'roles':[]})['content']
def skip_logs_allowed(i):
    return participant(i) and allowed(i,'skip_logs')

async def save_collection_item(i,pid,kind,reply=None,remove=False,active_only=False):
    """Private bookmark mutation shared by public shortcuts and private panels."""
    if not participant(i):raise ValueError('Only participants can save items.')
    pid=str(pid);uid=str(i.user.id);reply=str(reply) if reply is not None else None
    if kind not in ('remember','favorite') or (reply and kind!='remember'):raise ValueError('Invalid saved item type.')
    post=s['posts'].get(pid)
    if not post:raise ValueError('This question is no longer available.')
    ch=await channel(post['channel'])
    if not ch.permissions_for(i.user).view_channel:raise ValueError('Question channel unavailable.')
    async with lock:
        if s['posts'].get(pid) is not post:raise ValueError('This question is no longer available.')
        if active_only and core.question_closed(s,pid):raise ValueError('This question is closed.')
        key=f'{kind}:{pid}:{reply or ""}'
        items=s['collections'].get(uid,{})
        if remove is None:remove=key in items
        if remove:
            if key not in items:return 'Already removed.'
            items.pop(key);await persist();return 'Removed from your collection.'
        if reply:
            if not s['consent'].get(uid) or not any(r['message']==reply and r['channel']==post['channel'] for r in core.visible_replies(s,uid,pid)):
                raise ValueError('This reply is not available for saving.')
        if key in items:return 'Already saved.' if kind=='remember' else 'Already favorited.'
        core.bookmark(s,uid,pid,kind,reply);await persist()
        return 'Saved to your collection.' if kind=='remember' else 'Added to your favorites.'

class DeclineView(discord.ui.View):
    def __init__(self,mode='vote',preview=False,vote_count=0,closed=False,uncomfortable_count=0,postpone_count=0,finished=False):
        super().__init__(timeout=None)
        if mode!='vote':
            self.remove_item(self.vote_skip)
        else:
            self.vote_skip.label=f'Vote Skip ({vote_count}/{len(PEOPLE)})'
            self.vote_skip.disabled=closed
        threshold=1 if mode=='one' else len(PEOPLE)
        self.decline_button.label=f'Uncomfortable to Answer ({uncomfortable_count}/{threshold})'
        self.postpone_button.label=f'Postpone Question ({postpone_count}/{threshold})'
        self.decline_button.disabled=closed
        self.postpone_button.disabled=closed
        if finished:
            for item in self.children:item.disabled=True
        if preview:
            async def noop(i):await i.response.defer(thinking=False)
            for item in self.children:
                item.custom_id='gtk:preview:'+item.custom_id
                item.callback=noop
    async def on_error(self,i,error,item):
        mobile.log_failure('Question button',error)
        if i.response.is_done():await i.followup.send('Question action failed. Check Railway logs.',ephemeral=True,allowed_mentions=no_mentions)
        else:await say(i,'Question action failed. Check Railway logs.')
    @discord.ui.button(label='🩷My Menu💙',style=discord.ButtonStyle.primary,custom_id='gtk:personal:v1',row=1)
    async def personal_button(self,i:discord.Interaction,button:discord.ui.Button):
        if not participant(i) or not i.message or i.message.author.id!=client.user.id:return await say(i,'Only participants can open question tools.')
        if core.question_closed(s,i.message.id):return await say(i,'This question is closed.')
        await mobile.personal_home(i,str(i.message.id),public=True)
    @discord.ui.button(label='Postpone Question',style=discord.ButtonStyle.secondary,custom_id='gtk:postpone:v1',row=1)
    async def postpone_button(self,i:discord.Interaction,button:discord.ui.Button):
        if not participant(i) or not i.message or i.message.author.id!=client.user.id:return await say(i,'Only participants can postpone bot questions.')
        await self.handle(i,'postpone')
    @discord.ui.button(label='Uncomfortable to Answer',style=discord.ButtonStyle.danger,custom_id='gtk:decline:v1',row=0)
    async def decline_button(self,i:discord.Interaction,button:discord.ui.Button):
        await self.handle(i,'uncomfortable')
    @discord.ui.button(label='Vote Skip',style=discord.ButtonStyle.success,custom_id='gtk:vote:skip:v1',row=0)
    async def vote_skip(self,i:discord.Interaction,button:discord.ui.Button):
        await self.handle(i,'skip')
    @discord.ui.button(label='Save / Unsave',emoji='🔖',style=discord.ButtonStyle.primary,custom_id='gtk:save:v1',row=2)
    async def save_button(self,i:discord.Interaction,button:discord.ui.Button):
        await self.quick_bookmark(i,'remember')
    @discord.ui.button(label='Favorite / Unfavorite',emoji='⭐',style=discord.ButtonStyle.success,custom_id='gtk:favorite:v1',row=2)
    async def favorite_button(self,i:discord.Interaction,button:discord.ui.Button):
        await self.quick_bookmark(i,'favorite')
    async def quick_bookmark(self,i,kind):
        if not participant(i) or not i.message or i.message.author.id!=client.user.id:
            return await say(i,'Only participants can save bot questions.')
        p=s['posts'].get(str(i.message.id))
        if not p or p['channel']!=str(i.channel_id):return await say(i,'This question is no longer available.')
        if core.question_closed(s,i.message.id):return await say(i,'This question is closed.')
        await mobile.quick_save_public(i,str(i.message.id),kind)
    async def handle(self,i,action):
        if not participant(i) or not i.message:return await say(i,'Only the two participants can use this button.')
        if i.message.author.id!=client.user.id:return await say(i,'This is not a bot question.')
        # Public vote interactions acknowledge immediately, independent of private-menu locks.
        await i.response.defer(thinking=False)
        await self.handle_locked(i,action,None)
    async def handle_locked(self,i,action,entry=None):
        async with lock:
            status=core.toggle_question_vote(s,i.message.id,i.user.id,i.channel_id,PEOPLE,action,now())
            if status not in ('invalid','unavailable'):
                await persist()
            if status!='invalid':
                refreshed=await refresh_question_view(str(i.message.id),i.message,force=True)
            else:refreshed=False
        # A queued replacement belongs to the scheduler. Do not hold the interaction
        # open waiting for a new question or a log-channel network request.
        if status in ('invalid','unavailable','exhausted'):
            await i.followup.send('Question action unavailable.' if status!='exhausted' else 'No replacement available.',ephemeral=True,allowed_mentions=no_mentions)
        elif not refreshed:
            await i.followup.send('Vote saved. Button update pending.',ephemeral=True,allowed_mentions=no_mentions)
        logging.info('Question vote %s: %s (post %s)',action,status,i.message.id)
        if status in ('waiting','cleared','queued','exhausted') and s['settings']['log_channel']:
            await notify('Question vote '+('cleared.' if status=='cleared' else 'updated.'),kind='log')

class UndoDecline(mobile.Panel):
    def __init__(self,i,post):
        super().__init__(i,'personal');self.user=i.user.id;self.post=post;self.nav(lambda j:mobile.personal_home(j,str(post)))
    @discord.ui.button(label='Undo',style=discord.ButtonStyle.secondary)
    async def undo(self,i:discord.Interaction,button:discord.ui.Button):
        if not participant(i) or i.user.id!=self.user:return await say(i,'This is not your choice.')
        await i.response.defer(thinking=False)
        async with lock:
            if core.question_closed(s,self.post):return await say(i,'This question is closed.')
            core.undo_skip(s,self.post,self.user);await persist()
            await refresh_question_view(str(self.post))
        await mobile.display(i,'Vote cleared. Posted replacements stay posted.',mobile.home_view(i,'personal'))

def question_view(p):
    return DeclineView(p.get('skip_mode','one'),vote_count=core.skip_vote_count(p,PEOPLE),closed=core.vote_locked(s,p),uncomfortable_count=core.action_vote_count(p,PEOPLE,'uncomfortable'),postpone_count=core.action_vote_count(p,PEOPLE,'postpone'),finished=core.question_closed(s,p['message']))

def component_signature(rows):
    return [[(c['custom_id'],c.get('label'),int(c['style']),bool(c.get('disabled',False)),
              (c.get('emoji') or {}).get('id'),(c.get('emoji') or {}).get('name'),bool((c.get('emoji') or {}).get('animated',False)))
             for c in row.get('components',[]) if c.get('custom_id')] for row in rows]

def desired_button_signature(p):
    return repr(component_signature(question_view(p).to_components()))

def queue_startup_refreshes():
    # Only a successfully verified/edited layout may be skipped on later restarts.
    for pid,p in reversed(list(s['posts'].items())):
        if p.get('button_sync_signature')!=desired_button_signature(p):
            view_refresh_queue[pid]=None

def next_button_refresh():
    stamp=now()
    return next((pid for pid,when in view_refresh_queue.items() if when is None or when<=stamp),None)

async def refresh_question_view(pid,message=None,force=False):
    """Call under the state lock. Rebuild from persisted votes, not cached UI state."""
    pid=str(pid);was_queued=pid in view_refresh_queue;view_refresh_queue.pop(pid,None)
    p=s['posts'].get(pid)
    if not p:return False
    try:
        if message is None:
            ch=await channel(p['channel']);message=await asyncio.wait_for(ch.fetch_message(int(pid)),timeout=8)
        if str(message.id)!=pid or str(message.channel.id)!=p['channel'] or message.author.id!=client.user.id:return False
        view=question_view(p)
        actual=[row.to_dict() for row in message.components]
        desired=component_signature(view.to_components())
        # A cached interaction can be stale; the durable stamp lets us avoid an
        # identical PATCH only when the current desired state was actually confirmed.
        signature=repr(desired)
        if (force and (was_queued or p.get('button_sync_signature')!=signature)) or (not force and component_signature(actual)!=desired):
            await asyncio.wait_for(message.edit(view=view,allowed_mentions=no_mentions),timeout=8)
        if p.get('button_sync_signature')!=signature:
            p['button_sync_signature']=signature
            try:await persist()
            except BaseException:
                # Do not falsely mark a layout durable if database persistence fails.
                p.pop('button_sync_signature',None)
                raise
        return True
    except (discord.NotFound,discord.Forbidden):
        logging.warning('Question button refresh unavailable for message %s',pid)
        return False
    except Exception:
        # Delivery / display failures must not undo a persisted vote or replacement.
        view_refresh_queue[pid]=now()+timedelta(seconds=BUTTON_RETRY_SECONDS)
        logging.exception('Question button refresh failed for message %s; delayed retry',pid)
        return False

def queue_vote_refreshes(user):
    uid=str(user)
    for pid,p in s['posts'].items():
        if any(uid in p.get(key,{}) for key in ('skip_votes','uncomfortable_votes','postpone_votes')):view_refresh_queue[pid]=None

class LegacyKeepView(discord.ui.View):
    """Handle a stale pre-upgrade Keep button until the old post is refreshed."""
    def __init__(self):super().__init__(timeout=None)
    @discord.ui.button(label='Keep Question',style=discord.ButtonStyle.secondary,custom_id='gtk:vote:keep:v1')
    async def old_keep(self,i:discord.Interaction,button:discord.ui.Button):
        if not participant(i) or not i.message or i.message.author.id!=client.user.id:return await say(i,'Only participants can use question tools.')
        await i.response.defer(thinking=False)
        async with lock:
            await refresh_question_view(str(i.message.id),i.message)

    @discord.ui.button(label='Save Reply',style=discord.ButtonStyle.secondary,custom_id='gtk:save:reply:v1',row=1)
    async def old_reply_save(self,i:discord.Interaction,button:discord.ui.Button):
        if not participant(i) or not i.message or i.message.author.id!=client.user.id:return await say(i,'Only participants can use question tools.')
        if core.question_closed(s,i.message.id):return await say(i,'This question is closed.')
        await mobile.personal_home(i,str(i.message.id),public=True)


async def send_payload(ch,p,preview=False,ping=False):
    rendered=presentation.render(p)
    am=no_mentions if preview and not ping else discord.AllowedMentions(everyone=False,users=[discord.Object(id=int(v)) for v in p['users']],roles=[discord.Object(id=int(v)) for v in p['roles']],replied_user=False)
    kw=dict(content=rendered['content'],allowed_mentions=am,silent=False,view=DeclineView(p.get('skip_mode','one'),preview=preview))
    if not preview or ping:
        for warning in presentation.role_ping_warnings(ch,p['roles']):logging.warning('Mention permission: %s',warning)
    data=rendered['embed']
    if data:
        em=discord.Embed(title=data['title'],description=data['description'],color=data['color'])
        if data['footer']:em.set_footer(text=data['footer'])
        kw['embed']=em
    else:kw['suppress_embeds']=True
    return await asyncio.wait_for(ch.send(**kw),timeout=20)
async def reconcile():
    p=s['pending']
    if not p:return True
    ch=await channel(p['channel']); start=datetime.fromisoformat(p['at'])-timedelta(seconds=5)
    # Reconcile a send with uncertain outcome. Fail closed if not provable; manual resolution in menu.
    matches=[]
    async for m in ch.history(limit=200,after=start,oldest_first=True):
        if m.author.id!=client.user.id or str(m.id) in s.get('reset_cleanup',{}) or str(m.id) in s['posts']:continue
        ok=presentation.matches(m,p)
        if ok:matches.append(m)
    if len(matches)==1:
        previous=core.commit_post(s,p,matches[0].id);await persist()
        if previous:await refresh_question_view(previous)
        view_refresh_queue[str(matches[0].id)]=None
        return True
    return False
async def post(scheduled=False,qid=None,replacement_for=None):
    if s['pending']:raise ValueError('Unresolved post. Use Schedule → Resolve pending after checking the channel.')
    cfg=s['settings'];ch=await channel(s['posts'][replacement_for]['channel'] if replacement_for else cfg['channel'])
    # The entire mixed pool is meant for a private adult channel; no intimacy progression lock.
    if not ch.is_nsfw():raise ValueError('Set the private posting channel as age-restricted (18+) before posting.')
    if cfg.get('mode')=='embed' and not ch.permissions_for(ch.guild.me).embed_links:raise ValueError('Bot needs Embed Links in the question channel, or change appearance to Plain Text.')
    if replacement_for:q=core.choose_replacement(s,replacement_for)
    elif qid is None:q=core.choose(s,True,scheduled)
    else:q=next((x for x in core.available(s) if x['id']==qid),None)
    if not q:
        if scheduled:s['schedule']['status']='exhausted';s['notice']='No available questions. Add or recycle questions, then resume.';await persist()
        raise ValueError('No eligible unused question found')
    p=make_payload(q,ch,scheduled)
    if replacement_for:p['replacement_for']=replacement_for
    presentation.render(p)  # validate length before creating pending delivery
    p['delivery_phase']='prepared'
    s['pending']=p;await persist()
    return await deliver_pending(ch,p)

async def deliver_pending(ch,p):
    # Only a durable PREPARED record proves that no send was attempted.
    # Keep legacy/attempted sends fail-closed until they can be reconciled.
    if s['pending'] is not p or p.get('delivery_phase')!='prepared':raise ValueError('Pending delivery is not safe to dispatch.')
    p['delivery_phase']='dispatching';await persist()
    try:m=await send_payload(ch,p)
    except discord.HTTPException as e:
        if e.status in (400,401,403,404):s['pending']=None;await persist()
        raise
    replacement_for=p.get('replacement_for');scheduled=p['scheduled']
    if getattr(m,'components',None):
        p['button_sync_signature']=repr(component_signature([row.to_dict() for row in m.components]))
    previous=core.commit_post(s,p,m.id);await persist()
    if previous:await refresh_question_view(previous)
    if scheduled or replacement_for:
        try:await record('system','scheduled' if scheduled else 'replacement',{'label':'Daily question posted' if scheduled else 'Replacement question posted','changes':[],'detail':history_repair.delivery_detail(s,m.id)})
        except Exception:logging.exception('Could not save delivery audit')
    return m

async def post_replacement(original):
    p=s['posts'][original]
    if core.question_closed(s,original) or not p.get('replacement_requested'):return
    if not core.choose_replacement(s,original):
        p.pop('replacement_requested',None)
        if p.pop('postponed',False):
            hold=s['postponed'].get(str(p['qid']))
            if hold and hold['post']==original:s['postponed'].pop(str(p['qid']),None)
        await persist();await refresh_question_view(original);return
    return await post(False,replacement_for=original)

class Client(discord.Client):
    def __init__(self):
        intents=discord.Intents.none();intents.guilds=True;intents.guild_messages=True;intents.message_content=True
        super().__init__(intents=intents,allowed_mentions=no_mentions,max_messages=None);self.tree=app_commands.CommandTree(self)
    async def setup_hook(self):
        async with lock:
            changed=core.initialize_owner_answers(s,OWNER,PEOPLE)
            repaired=core.refresh_answer_scopes(s,PEOPLE)
            pruned=core.archive.prune(s)
            history_changed=history_repair.prepare(s,PEOPLE)
            if changed or repaired or pruned or history_changed:await persist()
        self.add_view(DeclineView())
        self.add_view(DeclineView(preview=True))
        self.add_view(LegacyKeepView())
        queue_startup_refreshes()
        logging.info('Historical button synchronization: %s posts require verification',len(view_refresh_queue))
        await self.tree.sync(guild=discord.Object(id=GUILD));ticker.start();button_refresh.start();history_refresh.start()
    async def on_ready(self):
        logging.info('Bot v3.10.1 ready; guild=%s question_channel=%s message_content=%s active_question=%s tracking=%s/%s',GUILD,s['settings']['channel'],self.intents.message_content,s.get('question_boundaries',{}).get(str(s['settings']['channel'])) in s['posts'],sum(bool(s['consent'].get(str(u)) and s.get('channel_tracking',{}).get(str(u))) for u in PEOPLE),len(PEOPLE))
        logging.info('Owner archive status: %s',core.archive.health(s))
        logging.info('Schedule startup: status=%s due=%s remaining=%s time=%s zone=%s pending=%s',s['schedule']['status'],s['schedule']['due'],s['schedule']['remaining'],s['settings']['time'],s['settings']['zone'],bool(s['pending']))
        missing=sum(not bool(s['consent'].get(str(u)) and s.get('channel_tracking',{}).get(str(u))) for u in PEOPLE)
        if missing:logging.info('Automatic answer tracking: %s participant(s) not enabled; owner can record their agreed choice in Data Administration',missing)
    async def on_message(self,m):
        if not m.guild or m.guild.id!=GUILD or m.author.id not in PEOPLE or m.author.bot or getattr(m,'webhook_id',None):return
        if m.type not in (discord.MessageType.default,discord.MessageType.reply):return
        async with lock:
            indexed=core.track_message(s,m.id,m.author.id,m.channel.id,PEOPLE,getattr(getattr(m,'reference',None),'message_id',None))
            captured=core.archive.capture_new_event(s,m.id,m.author.id,m.channel.id,getattr(m,'content',''))
            if indexed or captured:
                await persist()
                if indexed:logging.info('Answer reference indexed successfully')
                if captured:logging.info('Owner archive: initial version persisted')
    async def on_raw_message_edit(self,p):
        if p.guild_id!=GUILD or 'content' not in p.data:return
        async with lock:
            r=s['replies'].get(str(p.message_id))
            if r and r['channel']==str(p.channel_id) and core.archive.capture(s,p.message_id,p.data['content'],initial=False):await persist()
    async def on_raw_message_delete(self,p):
        if p.guild_id!=GUILD:return
        async with lock:
            key=str(p.message_id)
            core.remove_bookmarks_for_message(s,key)
            removed=core.remove_answer(s,key)
            if s['declines'].pop(key,None) is not None:removed=True
            before=len(s['skip_events']);s['skip_events']=[e for e in s['skip_events'] if e['post']!=key];removed=removed or before!=len(s['skip_events'])
            if key in s['posts']:s['posts'][key].pop('skip_votes',None);removed=True
            await persist()
    async def on_raw_bulk_message_delete(self,p):
        if p.guild_id!=GUILD:return
        async with lock:
            for mid in p.message_ids:
                core.remove_bookmarks_for_message(s,mid)
                core.remove_answer(s,mid);s['declines'].pop(str(mid),None)
                s['skip_events']=[e for e in s['skip_events'] if e['post']!=str(mid)]
                if str(mid) in s['posts']:s['posts'][str(mid)].pop('skip_votes',None)
            await persist()
client=Client()

async def scheduler_pass():
    # Caller serializes state; all network operations are bounded. An ambiguous
    # pending delivery must be reconciled, never silently retried or discarded.
    if s['pending']:
        p=s['pending']
        if p.get('delivery_phase')=='prepared':
            ch=await channel(p['channel'])
            if not ch.is_nsfw():raise ValueError('Set the question channel as age-restricted before posting.')
            if p.get('mode')=='embed' and not ch.permissions_for(ch.guild.me).embed_links:raise ValueError('Bot needs Embed Links in the question channel.')
            await deliver_pending(ch,p)
        elif not await asyncio.wait_for(reconcile(),timeout=30):
            scheduler_report('Blocked','Unconfirmed question delivery. Open /owner > Schedule > Resolve pending send.')
            return
    if core.migrate(s) | core.archive.prune(s):await persist()
    replacement=core.next_replacement(s)
    replacement_error=False
    if replacement:
        try:await post_replacement(replacement)
        except Exception:
            replacement_error=True
            logging.exception('Replacement delivery failed; will reconcile or retry')
    if s['pending']:
        scheduler_report('Blocked','Replacement delivery unconfirmed; reconciling on next check.')
        return
    if core.due_now(s,now()):
        scheduler_report('Posting','Daily question is due')
        await post(True)
    if replacement_error:
        scheduler_report('Failed','Replacement delivery failed; check Railway logs. Will retry safely.')
        return
    sc=s['schedule'];cfg=s['settings']
    scheduler_report('Running',f"Schedule {sc['status']}; {sc['remaining']} days remaining; next {sc['due'] or 'not scheduled'} at {cfg['time']} ({cfg['zone']})")

@tasks.loop(seconds=5)
async def ticker():
    if not client.is_ready():return
    try:
        # A slow management action must not make the scheduler silently disappear.
        await asyncio.wait_for(lock.acquire(),timeout=30)
        try:
            await scheduler_pass()
            if s['notice'] and await notify(s['notice'].replace('/menu → Schedule','/owner → Schedule')):
                s['notice']=None;await persist()
        finally:lock.release()
    except discord.HTTPException as e:
        scheduler_report('Failed',f'Discord HTTP {e.status}; check question channel permissions')
        logging.exception('Scheduler Discord request failed')
    except Exception as e:
        scheduler_report('Failed',str(e)[:250] if isinstance(e,ValueError) else type(e).__name__)
        logging.exception('Scheduler check failed; next check will retry safely')

@ticker.before_loop
async def before():await client.wait_until_ready()

@ticker.error
async def ticker_error(error):
    scheduler_report('Failed',f'Scheduler loop terminated: {type(error).__name__}')
    logging.error('Scheduler stopped unexpectedly',exc_info=(type(error),error,error.__traceback__))

async def cleanup_reset_post():
    """Process one durable cleanup item. Never delete a participant's messages."""
    queue=s.get('reset_cleanup',{});stamp=now()
    pid=next((k for k,r in queue.items() if not r.get('retry_at') or datetime.fromisoformat(r['retry_at'])<=stamp),None)
    if pid is None:return
    item=queue[pid]
    try:
        ch=await channel(item['channel'],private=False)
        msg=await ch.fetch_message(int(pid))
        if msg.author.id!=client.user.id:raise ValueError('Reset cleanup refused to delete a non-bot message')
        await msg.delete()
    except discord.NotFound:pass
    except Exception:
        item['attempts']+=1
        item['retry_at']=(stamp+timedelta(seconds=min(3600,30*2**min(item['attempts'],7)))).isoformat()
        logging.exception('Reset cleanup failed for message %s; will retry',pid)
        await persist();return
    queue.pop(pid,None);view_refresh_queue.pop(pid,None)
    await persist()

@tasks.loop(seconds=BUTTON_MAINTENANCE_INTERVAL)
async def button_refresh():
    # Background maintenance yields to interactive/scheduler work and avoids bursts.
    if not client.is_ready() or lock.locked():return
    try:
        async with lock:
            await asyncio.wait_for(cleanup_reset_post(),timeout=30)
            pid=next_button_refresh()
            if pid is not None:await refresh_question_view(pid)
    except Exception:
        logging.exception('Question button maintenance failed; will retry')
@button_refresh.before_loop
async def before_buttons():await client.wait_until_ready()

ACTIONS={
 'Schedule':[('Start / restart','start','schedule'),('Extend','extend','schedule'),('Pause','pause','schedule'),('Resume','resume','schedule'),('Stop','stop','schedule'),('Posting schedule settings','timing','schedule'),('Resolve pending send','resolve','schedule')],
 'Questions':[('Browse / search questions','browse','questions'),('Add question(s)','add','add'),('Edit question','edit','edit'),('Delete / disable / enable','toggle','delete'),('Reset questions','recycle','recycle'),('Post random question','random','post'),('Post specific question','specific','post'),('Preview question','preview','questions'),('Export question pool','qexport','export'),('Import question pool','qimport','import')],
 'Skip History':[('Search skipped questions / votes','skip_history','skip_logs')],
 'Settings':[('Question balance','balance','balance'),('Skip mode','skip_mode','skip_settings'),('Channels','channels','channels'),('Appearance','appearance','appearance'),('Mentions','mentions','mentions'),('Test mentions','test_mentions','mentions'),('Feature permissions','grant','owner'),('Test posting','test','post'),('Activity logs','logs','logs')],
 'Collections':[('Save question or answer','bookmark','participant'),('Browse my saved items','collection','participant'),('Remove saved item','unbookmark','participant'),('Allow owner to see my collection','collection_share','participant')],
 'Owner Collections':[('View participant collection','owner_collection','owner')],
 'Owner Answers':[('Browse posted questions','owner_answers','owner')],
 'Data Administration':[],
 'Our Answers':[('Revisit my questions','revisit','participant'),('My progress','progress','participant'),('Consent / sharing','privacy','participant'),('Share my skip identity','skip_share','participant'),('Browse question history','history','participant'),('View answers by post','answers','participant'),('Export reply links','aexport','participant'),('Clear my uncomfortable choice','clear_decline','participant'),('Remove my saved data','forget','participant')]
}
FIELDS={
 'balance':[('Eight weights 0–10 in category order, or default','default')],
 'bookmark':[('remember / favorite','remember'),('Question post message ID',''),('Reply message ID (optional for remember)','')],
 'collection':[('all / remember / favorite','all'),('Search question or question ID',''),('Page','1')],
 'owner_collection':[('Participant user ID',''),('all / remember / favorite','all'),('Search question or question ID',''),('Page','1')],
 'unbookmark':[('Saved item key (from collection)','')],
 'collection_share':[('Let the owner view my saved items? yes/no','no')],
 'revisit':[('all / answered / unanswered / uncomfortable / replaced / postponed / unknown','all'),('Search question or ID',''),('Page','1')],
 'skip_mode':[('one / both / vote','one')], 'skip_share':[('Share my future skip identity? yes/no','no')],
 'skip_history':[('Question text, question ID or post ID',''),('Participant user ID (optional)',''),('all / uncomfortable / vote_skip / postpone / vote_keep / undo','all'),('Page (1+)','1')],
 'start':[('Days (1–3650)','30')], 'extend':[('Extra days (1–3650)','30')], 'timing':[('Daily time HH:MM','00:01'),('Time zone','America/New_York'),('Default days','30'),('Questions per day (1–10)','1')],
 'resolve':[('Type RETRY only if no question was sent, or message ID','')], 'browse':[('Search term or blank',''),('Page (1+)','1')], 'add':[('Category','favorites'),('One question per line',''),('Adult topic? yes/no','no')],
 'edit':[('Question ID',''),('New question text',''),('Category','favorites'),('Adult topic? yes/no','no')], 'toggle':[('Question ID',''),('delete / disable / enable',''),('Type CONFIRM','')],
 'recycle':[('Question IDs separated by commas, or ALL',''),('Type CONFIRM','')], 'specific':[('Question ID','')], 'preview':[('Question ID','')],
 'qimport':[('JSON array of question objects (up to 4000 characters)','')], 'channels':[('Posting channel ID',''),('Notification channel ID (blank = posting)',''),('Private log channel ID (blank = off)','')],
 'appearance':[('Title','🩷Question of the Day💙'),('Hex color','3478F6'),('embed / text','embed')], 'mentions':[('User IDs comma separated (blank = none)',''),('Role IDs comma separated (blank = none)','')],
 'grant':[('u:USER_ID or r:ROLE_ID',''),('Permissions comma-separated, all or none','')], 'privacy':[('Track my direct reply links: yes/no','no'),('Share my links with other participant: yes/no','no')],
 'history':[('Page (1+)','1'),('Search question (optional)','')], 'answers':[('Post message ID (from history)','')], 'clear_decline':[('Post message ID (from history)','')], 'forget':[('Type DELETE','')]
}
def can(i,p):return (i.guild_id==GUILD and i.user.id==OWNER) if p=='owner' else participant(i) if p=='participant' else skip_logs_allowed(i) if p=='skip_logs' else allowed(i,p)
def dashboard(i):
    if not allowed(i,'dashboard'):return '**Get to Know Each Other**\nChoose a permitted feature.'
    sc=s['schedule'];cfg=s['settings'];return f"**Get to Know Each Other**\nStatus: {sc['status']}\nAvailable: {len(core.available(s))} | Posts: {len(s['posts'])}\nDays remaining: {sc['remaining']}\nDaily time: {cfg['time']} ({cfg['zone']})\nSkip mode: {cfg['skip_mode']}\nNext due date: {sc['due'] or 'Not scheduled'}\nPending send: {'yes' if s['pending'] else 'no'}\nScheduler: {scheduler_state['status']} · {scheduler_state['detail']}\nLast check: {scheduler_state['last_check'] or 'Not checked yet'}"
@client.tree.command(name='menu',description='Open your personal question menu',guild=discord.Object(id=GUILD))
async def menu(i:discord.Interaction):
    await mobile.open_home(i)

@client.tree.command(name='owner',description='Open authorized staff and owner management',guild=discord.Object(id=GUILD))
async def owner_menu(i:discord.Interaction, question_file:discord.Attachment | None = None):
    if not mobile.owner_access(i):return await mobile.deny_entry(i)
    if question_file is not None:
        if not allowed(i,'import'):return await mobile.deny_entry(i)
        if question_file.size>250000:return await mobile.open_panel(i,'Question file must be under 250 KB.',mobile.home_view(i,'owner'),public=False)
        await i.response.defer(ephemeral=True,thinking=True)
        async with lock:
            try:
                if not allowed(i,'import'):raise ValueError('Permission denied')
                if s['pending']:raise ValueError('Resolve pending post first')
                rows=json.loads((await question_file.read()).decode('utf-8-sig')); temp={'questions':{k:dict(q) for k,q in s['questions'].items()}}; n=0; duplicates=0
                if not isinstance(rows,list):raise ValueError('Expected JSON array')
                for q in rows:
                    if not isinstance(q,dict) or not isinstance(q.get('adult',False),bool):raise ValueError('Invalid question object')
                    try:core.add(temp,q['question'],q['category'],q.get('adult',False));n+=1
                    except ValueError as e:
                        if 'Duplicate' not in str(e):raise
                        duplicates+=1
                s['questions']=temp['questions'];await record(i.user.id,'import question file',{'label':'Questions imported','changes':[],'detail':f'Added {n}; {duplicates} duplicate(s) skipped.'});return await mobile.finish_command(i,f'Imported {n}; skipped {duplicates} duplicates.',mobile.home_view(i,'owner'))
            except Exception:return await mobile.finish_command(i,'Invalid question file or import failed. No partial import is applied before validation.',mobile.home_view(i,'owner'))
    await mobile.open_home(i,'owner')

async def administer_data(i,uid,mode,confirmed=False):
    """Owner records a direct participant request; no automatic override of preferences."""
    if i.guild_id!=GUILD or i.user.id!=OWNER or int(uid) not in PEOPLE or not confirmed:
        raise ValueError('Owner access and confirmed participant request required.')
    if mode not in ('shared','private','clear'):raise ValueError('Invalid data action.')
    async with lock:
        if i.guild_id!=GUILD or i.user.id!=OWNER or int(uid) not in PEOPLE:raise ValueError('Permission denied.')
        if mode=='clear':
            queue_vote_refreshes(uid);core.revoke(s,uid)
        else:core.configure_answer_profile(s,uid,mode=='shared')
        await persist()
    return 'Participant request processed. Original Discord messages remain unchanged.'

@client.tree.error
async def command_error(i:discord.Interaction,error:app_commands.AppCommandError):
    mobile.log_failure('Slash command',getattr(error,'original',error))
    await mobile.recover_error(i,'Could not open that menu. Please try the command again.')

def ids(v):return [int(x.strip()) for x in v.split(',') if x.strip()]
def yn(v):
    if v.lower() not in ('yes','no'):raise ValueError('Use yes or no')
    return v.lower()=='yes'
def attachment(name,txt):return discord.File(io.BytesIO(txt.encode('utf-8')),filename=name)
def page(items,n,limit=8):
    n=max(1,int(n or 1));return '\n'.join(items[(n-1)*limit:n*limit])[:1800] or 'No results on this page.'
def link(r):return f"https://discord.com/channels/{GUILD}/{r['channel']}/{r['message']}"
async def recover_answers(i,pid=None,owner_review=False):
    """Recover only consented authors' message IDs inside one known question window.
    Bounded REST page, with a durable per-author cursor; no message bodies persisted.
    """
    if not participant(i) or (owner_review and i.user.id!=OWNER):return ''
    if pid is None:pid=s.get('question_boundaries',{}).get(str(s['settings']['channel']))
    if not pid:return ''
    pid=str(pid);window=core.recovery_window(s,pid)
    users=core.recovery_users(s,pid,i.user.id,OWNER,PEOPLE,owner_review)
    if not window:return 'No recoverable question window. Check that this is a real posted question in the configured question channel.'
    if not users:return ''
    ch_id,upper=window
    # Snapshot scope objects; revocation or configuration changes during IO invalidate the scan.
    scopes={u:s['answer_recovery'][u] for u in users}
    cursors={u:int(scopes[u].get('cursors',{}).get(pid,pid)) for u in users}
    start=min(cursors.values())
    if upper is not None and start>=upper-1:return ''
    try:
        ch=await channel(ch_id)
        permissions=ch.permissions_for(i.user)
        if not (permissions.view_channel and permissions.read_message_history):return 'Cannot recover answers: you lack channel history access.'
        opts={'limit':100,'after':discord.Object(id=start),'oldest_first':True}
        if upper is not None:opts['before']=discord.Object(id=upper)
        records=[];last=start;count=0
        async for msg in ch.history(**opts):
            mid=int(msg.id)
            if mid<=start or (upper is not None and mid>=upper):continue
            last=max(last,mid);count+=1
            uid=str(msg.author.id)
            if uid in cursors and mid>cursors[uid] and not msg.author.bot and not getattr(msg,'webhook_id',None) and msg.type in (discord.MessageType.default,discord.MessageType.reply):records.append((mid,uid))
        async with lock:
            current=core.recovery_window(s,pid)
            if current!=window:return 'Question changed during recovery. Refresh to retry.'
            allowed_users=core.recovery_users(s,pid,i.user.id,OWNER,PEOPLE,owner_review)
            valid={u for u in users if u in allowed_users and s['answer_recovery'].get(u) is scopes[u]}
            added=0;changed=False
            for mid,uid in records:
                if uid in valid and str(mid) not in s['replies']:
                    added+=bool(core.track_message(s,mid,uid,ch_id,PEOPLE))
            for u in valid:
                cs=scopes[u].setdefault('cursors',{});next_cursor=upper-1 if upper is not None and count<100 else last
                if next_cursor>int(cs.get(pid,pid)):cs[pid]=str(next_cursor);changed=True
            if added or changed:await persist()
        if count>=100:return f'Recovered {added} message(s). Refresh to check the next 100 messages.'
        return f'Recovered {added} message(s).' if added else ''
    except (discord.Forbidden,discord.HTTPException,ValueError) as exc:
        logging.warning('Answer recovery failed: %s',type(exc).__name__)
        return 'Could not check channel history. Verify View Channel and Read Message History, then refresh.'


# Automatic repair runs independently of menu interactions; one bounded request per pass.
history_ref_queue=None
history_tick=0
history_last_job=None

async def history_member(ch,uid):
    member=ch.guild.get_member(uid) or await ch.guild.fetch_member(uid)
    perms=ch.permissions_for(member)
    if not (perms.view_channel and perms.read_message_history):return None
    return member

async def check_history_reference(mid):
    r=s['replies'].get(mid)
    if not r or int(r['user']) not in PEOPLE or not s['consent'].get(r['user']):return
    p=s['posts'].get(r['post'])
    if not p or p['channel']!=r['channel']:return
    ch=await channel(r['channel'])
    if not await history_member(ch,int(r['user'])):return
    existing_archive=s.get('answer_archive',{}).get(mid)
    version_count=len(existing_archive['versions']) if existing_archive else 0
    try:
        msg=await ch.fetch_message(int(mid))
    except discord.NotFound:
        async with lock:
            if s['replies'].get(mid) is r and s['consent'].get(r['user']):
                core.remove_answer(s,mid);await persist()
        return
    # No newly archived text: only reconcile a revision of an existing eligible archive.
    if str(msg.author.id)!=r['user'] or msg.author.bot:return
    async with lock:
        if (s['replies'].get(mid) is r and existing_archive is not None and
                s.get('answer_archive',{}).get(mid) is existing_archive and
                len(existing_archive['versions'])==version_count and core.archive.record(s,mid,r['user'])):
            if core.archive.capture(s,mid,msg.content,initial=False):await persist()

async def repair_log_message(mid):
    item=s.get('history_log_repairs',{}).get(mid)
    if not item:return
    if item['channel']!=str(s['settings']['log_channel']):
        # The operator changed channels; do not scan a former destination.
        async with lock:
            s['history_log_repairs'].pop(mid,None);await persist()
        return
    ch=await channel(item['channel'])
    old=item['old'];new=item['new'];matches=[]
    stamp=datetime.fromisoformat(old['at'])
    async for msg in ch.history(limit=50,around=stamp):
        if history_repair.log_matches(msg,old,client.user.id):matches.append(msg)
    if len(matches)==1:
        msg=matches[0]
        # Do not edit a message if another action has already modified it.
        msg=await ch.fetch_message(msg.id)
        if history_repair.log_matches(msg,old,client.user.id):
            text=presentation.format_event(new)
            if msg.embeds:
                embed=msg.embeds[0].copy();embed.description=text.split('\n',1)[1]
                await msg.edit(embed=embed,allowed_mentions=no_mentions)
            else:await msg.edit(content=text,allowed_mentions=no_mentions)
    else:logging.info('Historical log repair skipped: exact unique bot message not found')
    async with lock:
        if s.get('history_log_repairs',{}).get(mid) is item:
            s['history_log_repairs'].pop(mid,None);await persist()

@tasks.loop(seconds=5)
async def history_refresh():
    global history_ref_queue,history_tick,history_last_job
    if not client.is_ready():return
    history_tick+=1
    if history_ref_queue is None:history_ref_queue=deque(s['replies'])
    try:
        log_jobs=s.get('history_log_repairs',{})
        if log_jobs and history_tick%5==0:
            mid=next(iter(log_jobs))
            try:await repair_log_message(mid)
            except discord.NotFound:
                async with lock:
                    log_jobs.pop(mid,None);await persist()
            except (discord.HTTPException,ValueError):
                # Rotate on failure rather than blocking other historical logs.
                async with lock:
                    if mid in log_jobs:log_jobs[mid]=log_jobs.pop(mid);await persist()
                logging.warning('Historical log repair unavailable; will retry')
            return
        if history_ref_queue and history_tick%2==0:
            mid=history_ref_queue.popleft()
            try:await check_history_reference(mid)
            except (discord.HTTPException,ValueError):
                # Retry transient failures after other entries, never interpret them as deletion.
                history_ref_queue.append(mid)
                logging.warning('History reference check unavailable; will retry')
            return
        jobs=history_repair.windows(s,PEOPLE)
        if not jobs:
            if history_tick%6!=1:return
            jobs=history_repair.windows(s,PEOPLE,closed=False)
        if not jobs:return
        # Rotate across users/windows so one unavailable channel cannot starve all jobs.
        index=(jobs.index(history_last_job)+1)%len(jobs) if history_last_job in jobs else 0
        uid,pid=jobs[index];history_last_job=(uid,pid)
        ch=await channel(s['posts'][pid]['channel'])
        member=await history_member(ch,uid)
        if member is None:return
        result=await recover_answers(SimpleNamespace(guild_id=GUILD,user=member),pid)
        if result.startswith('Recovered'):logging.info('Automatic history reconciliation: %s',result.split('.')[0])
        elif result.startswith('Could not'):logging.warning('Automatic history reconciliation could not read channel history')
    except (discord.HTTPException,ValueError,KeyError):logging.warning('Automatic history reconciliation unavailable; will retry')
    except Exception:logging.exception('Automatic history reconciliation failed')

@history_refresh.before_loop
async def before_history_refresh():await client.wait_until_ready()

async def live_answer(i,r,owner_review=False):
    """Fetch one authorized message on demand; never persist its text or log it."""
    uid=str(i.user.id);mid=str(r['message'])
    def authorized():
        current=s['replies'].get(mid);p=s['posts'].get(r['post'])
        return (participant(i) and current==r and p and p['channel']==r['channel'] and
                s['consent'].get(uid) and s['consent'].get(r['user']) and
                int(r['user']) in PEOPLE and (r['user']==uid or
                (owner_review and i.user.id==OWNER and s['share'].get(r['user']))))
    if not authorized():return None
    try:
        ch=await channel(r['channel'])
        perms=ch.permissions_for(i.user)
        if not (perms.view_channel and perms.read_message_history):return None
        m=await ch.fetch_message(int(mid))
        if str(m.author.id)!=r['user'] or m.author.bot or not authorized():return None
        # Question labels do not determine whether an authorized live preview is displayed.
        # Do not expand the encrypted archive or copy attachments into storage.
        if r['user']!=uid and not s.get('channel_tracking',{}).get(r['user']):return 'Direct-reply link only · Open original message to read. · Status: '+('Edited' if getattr(m,'edited_at',None) else 'Available')
        text=m.content
        if owner_review and core.archive.record(s,mid,uid):
            async with lock:
                if authorized() and core.archive.capture(s,mid,text,initial=False):await persist()
        if not text.strip():return 'Text unavailable or attachment-only. Open original message. If ordinary text is missing, check Message Content Intent. · Status: '+('Edited' if getattr(m,'edited_at',None) else 'Available')
        text=discord.utils.escape_markdown(discord.utils.escape_mentions(text))
        ref=getattr(getattr(m,'reference',None),'message_id',None)
        prefix=('↪ Reply to question\n' if str(ref)==r['post'] else '↪ Reply to a message\n') if ref else ''
        room=330-len(prefix)
        return prefix+text[:room]+('… (open full message)' if len(text)>room else '')+'\n'+('Status: Edited' if getattr(m,'edited_at',None) else 'Status: Available')
    except discord.NotFound:
        async with lock:
            if s['replies'].get(mid)==r:
                core.remove_answer(s,mid);await persist()
        return None
    except (discord.Forbidden,discord.HTTPException,ValueError):return None

async def execute(i,a,p,v,nav=None):
    if not mobile.action_allowed(i,a,p):return await mobile.panel_error(i,'Permission denied.') if nav else await say(i,'Permission denied.')
    if not i.response.is_done():await i.response.defer(ephemeral=True,thinking=not (nav and i.message is not None))
    async with lock:
        cfg=s['settings'];sc=s['schedule'];out='Saved.';change=True;file=None
        before_cfg=deepcopy(cfg);before_sc=deepcopy(sc);detail=''
        try:
            if not mobile.action_allowed(i,a,p):raise ValueError('Permission denied')
            if s['pending'] and a in ('start','extend','pause','resume','stop','timing','channels','edit','toggle','recycle','qimport'):raise ValueError('Resolve the pending post first')
            if a=='balance':
                if s['pending']:raise ValueError('Resolve the pending post first')
                vals=dict(core.DEFAULT_WEIGHTS) if v[0].lower()=='default' else dict(zip(core.CATEGORIES,[int(x.strip()) for x in v[0].split(',')],strict=True))
                core.set_weights(s,vals);out='Balance saved: '+', '.join(f'{c}: {w}' for c,w in vals.items())
            elif a=='bookmark':
                if v[0] not in ('remember','favorite'):raise ValueError('Choose remember or favorite')
                post_record=s['posts'].get(v[1]);
                if not post_record:raise ValueError('Unknown question post')
                ch=await channel(post_record['channel']);
                if not ch.permissions_for(i.user).view_channel:raise ValueError('Question channel unavailable')
                if v[2] and v[0]!='remember':raise ValueError('Only Remember can bookmark a reply')
                key=core.bookmark(s,i.user.id,v[1],v[0],v[2] or None);await persist();change=False;out='Saved to your personal collection. Owner access is optional. Key: '+key
            elif a in ('collection','owner_collection'):
                change=False;target=v[0] if a=='owner_collection' else str(i.user.id);kind,query,pagenum=v[1:] if a=='owner_collection' else v
                if kind not in ('all','remember','favorite'):raise ValueError('Invalid collection filter')
                rows=core.collection_rows(s,i.user.id,target,OWNER,PEOPLE,kind,query);items=[]
                for r in rows:
                    ch=client.get_channel(int(r['channel']))
                    if not ch or not ch.permissions_for(i.user).view_channel:continue
                    rr=r['reply_record'];items.append(f"{r['kind']} • #{r['qid']} {r['question']}\nKey: {r['key']}\n{link(rr or r)}")
                out=page(items,pagenum,4)
            elif a=='collection_share':
                s['collection_share'][str(i.user.id)]=yn(v[0]);await persist();change=False;out='Owner access '+('enabled.' if yn(v[0]) else 'disabled.')
            elif a=='unbookmark':
                s['collections'].get(str(i.user.id),{}).pop(v[0],None);await persist();change=False;out='Removed from your collection if present.'
            elif a=='revisit':
                change=False
                if v[0] not in ('all','answered','unanswered','uncomfortable','replaced','postponed','unknown'):raise ValueError('Invalid filter')
                items=[]
                for r in core.revisit(s,i.user.id,v[0],v[1]):
                    ch=client.get_channel(int(r['channel']))
                    if not ch or not ch.permissions_for(i.user).view_channel:continue
                    items.append(f"#{r['qid']} {r['question']} • {', '.join(r['flags'])}\nPost ID: {r['message']}\n{link(r)}")
                out=page(items,v[2],4)+'\nReply directly to the original question whenever you want. No schedule change.'
            elif a=='progress':
                change=False;stats=core.progress(s,i.user.id);other=next(iter(PEOPLE-{i.user.id}));
                if s['consent'].get(str(i.user.id)) and s['consent'].get(str(other)) and s['share'].get(str(other)):
                    mine={r['post'] for r in s['replies'].values() if r['user']==str(i.user.id)};theirs={r['post'] for r in s['replies'].values() if r['user']==str(other)};stats['both_answered']=len(mine & theirs)
                out=presentation.progress_text(stats,s)
            elif a=='skip_mode':
                if v[0] not in core.SKIP_MODES:raise ValueError('Choose one, both or vote')
                cfg['skip_mode']=v[0];out='Saved. Applies to future question posts.'
            elif a=='skip_share':
                s['skip_share'][str(i.user.id)]=yn(v[0]);await persist();change=False;out='Sharing updated. Only actions recorded while sharing was enabled can be visible to the other authorized participant. Turning sharing off hides your past actions.'
            elif a=='skip_history':
                change=False
                if v[2] not in ('all','uncomfortable','vote_skip','postpone','vote_keep','undo'):raise ValueError('Invalid action filter')
                rows=core.skip_history(s,i.user.id,v[0],v[1],v[2]);items=[]
                for r in rows:
                    ch=client.get_channel(int(r['channel']))
                    if not ch or not ch.permissions_for(i.user).view_channel:continue
                    items.append(f"#{r['qid']} {r['question']}\n<@{r['user']}> • {r['action']} • {r['at'][:19]} UTC • {'Replaced' if r['replacement'] else 'Not replaced'}\n{link({'channel':r['channel'],'message':r['post']})}")
                out=page(items,v[3],3)
            elif a=='start':
                when=v[1] if len(v)>1 else 'later'
                if when not in ('now','later'):raise ValueError('Choose Send now or Start later')
                if when=='now':
                    ch=await channel(cfg['channel'])
                    if not ch.is_nsfw():raise ValueError('Set the posting channel as age-restricted before starting.')
                    if not core.available(s):raise ValueError('No available questions.')
                core.start(s,int(v[0] or cfg['days']),now(),immediate=when=='now')
                sc=s['schedule']
                out=f"Schedule started: {sc['remaining']} days. Next posting date: {sc['due']}."
                detail='First scheduled day now' if when=='now' else 'Start at next configured posting time'
                if when=='now':
                    event=presentation.describe(a,before_cfg,cfg,before_sc,sc,detail)
                    if event:await record(i.user.id,a,event)
                    else:await persist()
                    change=False
                    try:
                        m=await post(True);out=f'First scheduled question posted: {m.jump_url}\nDays remaining: {sc["remaining"]}.'
                    except Exception as error:
                        logging.exception('Immediate scheduled send failed')
                        out='Schedule saved, but first post could not be confirmed. Check Railway logs; the scheduler will reconcile pending delivery before retrying.' 
            elif a=='extend':
                n=int(v[0]);
                if not 1<=n<=3650:raise ValueError('Invalid days')
                sc['remaining']+=n
                if sc['status']!='active':sc['status']='active';sc.pop('start_now',None);sc['due']=core.next_due(cfg,now())
                s['notice']=None
            elif a=='pause':
                if sc['status']!='active':raise ValueError('Not active')
                sc['status']='paused'
            elif a=='resume':
                if sc['remaining']<=0:raise ValueError('Start or extend the schedule first')
                sc['status']='active';sc.pop('start_now',None);sc['due']=core.next_due(cfg,now());s['notice']=None
            elif a=='stop':sc['status']='stopped'
            elif a=='timing':
                from datetime import time
                if not re.fullmatch(r'\d\d:\d\d',v[0]):raise ValueError('Use HH:MM')
                time.fromisoformat(v[0]);ZoneInfo(v[1]);days=int(v[2]);freq=int(v[3]);
                if not 1<=days<=3650 or not 1<=freq<=10:raise ValueError('Invalid days or frequency')
                if sc['sent']:raise ValueError('Wait for current posting day to finish')
                cfg.update(time=v[0],zone=v[1],days=days,per_day=freq)
                if sc['status']=='active':sc.pop('start_now',None);sc['due']=core.next_due(cfg,now())
            elif a=='resolve':
                pending=s['pending']
                if not pending:raise ValueError('No pending post')
                if await reconcile():out='Recovered the sent question.'
                elif v[0]=='RETRY':s['pending']=None;out='Pending cleared. Only use if you confirmed nothing was sent.'
                else:
                    ch=await channel(pending['channel']);m=await ch.fetch_message(int(v[0]));
                    if m.author.id!=client.user.id or not presentation.matches(m,pending):raise ValueError('Message does not match pending post')
                    previous=core.commit_post(s,pending,m.id);view_refresh_queue[str(m.id)]=None
                    if previous:view_refresh_queue[previous]=None
                    out='Recovered.'
            elif a=='browse':
                change=False;out=page([f"#{q['id']} [{q['category']}] {'USED' if q['used'] else 'AVAILABLE' if q['enabled'] else 'DISABLED'}: {q['question']}" for q in s['questions'].values() if not q['deleted'] and (v[0].lower() in q['question'].lower() or v[0]==str(q['id']))],v[1])
            elif a=='add':
                temp={'questions':{k:dict(q) for k,q in s['questions'].items()}};added=[core.add(temp,t,v[0],yn(v[2])) for t in v[1].splitlines() if t.strip()]
                if not added:raise ValueError('No questions')
                s['questions']=temp['questions'];out=f'Added {len(added)} questions.';detail=out
            elif a=='edit':
                q_before=deepcopy(s['questions'][str(int(v[0]))]);core.edit(s,int(v[0]),v[1],v[2],yn(v[3]));change=q_before!=s['questions'][str(int(v[0]))];detail=f"Question #{v[0]} · Category: {q_before['category']} → {v[2]}"
            elif a=='toggle':
                q=s['questions'][str(int(v[0]))]
                if v[2]!='CONFIRM' or v[1] not in ('delete','disable','enable') or q['deleted']:raise ValueError('Invalid action or confirmation')
                old=(q['deleted'],q['enabled'])
                if v[1]=='delete':q.update(deleted=True,enabled=False)
                else:q['enabled']=v[1]=='enable'
                change=old!=(q['deleted'],q['enabled']);detail=f"Question #{q['id']} · {v[1].title()}"
            elif a=='recycle':
                if v[1]!='CONFIRM':raise ValueError('Type CONFIRM')
                reset,skipped=core.reset_questions(s,None if v[0]=='ALL' else ids(v[0]))
                out=f'Reset {len(reset)} question(s). {skipped} unavailable or already reset. Posted records, associated answer links, votes, skip history and saved references cleared. {len(s["reset_cleanup"])} bot message(s) awaiting deletion. Schedule dates and remaining days unchanged.'
                if sc['status']=='exhausted' and reset:out+=' The schedule remains stopped for exhaustion; use Resume when ready.'
                detail=out;change=bool(reset)
                if reset:detail+=' Question IDs: '+', '.join(reset)
            elif a in ('random','specific'):
                m=await post(False,int(v[0]) if a=='specific' else None);out=f'Posted: {m.jump_url}';detail=history_repair.delivery_detail(s,m.id)
            elif a=='preview':change=False;out=s['questions'][str(int(v[0]))]['question']
            elif a=='qexport':
                change=False;file=attachment('questions.json',json.dumps([{'question':q['question'],'category':q['category'],'adult':q['adult']} for q in s['questions'].values() if not q['deleted']],ensure_ascii=False,indent=2));out='Question pool only; no private replies.'
            elif a=='qimport':
                rows=json.loads(v[0]);temp={'questions':{k:dict(q) for k,q in s['questions'].items()}};n=0;duplicates=0
                if not isinstance(rows,list):raise ValueError('Expected JSON array')
                for q in rows:
                    if not isinstance(q,dict) or not isinstance(q.get('adult',False),bool):raise ValueError('Invalid object')
                    try:core.add(temp,q['question'],q['category'],q.get('adult',False));n+=1
                    except ValueError as e:
                        if 'Duplicate' not in str(e):raise
                        duplicates+=1
                s['questions']=temp['questions'];out=f'Imported {n}; skipped {duplicates} duplicates.';detail=out;change=bool(n)
            elif a=='channels':
                channels=[int(x or 0) for x in v];ch=await channel(channels[0]);
                if not ch.is_nsfw():raise ValueError('Posting channel must be age-restricted')
                if not ch.permissions_for(ch.guild.me).embed_links:raise ValueError('Bot needs Embed Links')
                for cid in channels[1:]:
                    if cid:await channel(cid)
                cfg.update(channel=channels[0],notify=channels[1],log_channel=channels[2]);core.refresh_answer_scopes(s,PEOPLE)
            elif a=='appearance':
                draft=presentation.parse(v,cfg);presentation.render({**cfg,**draft,'question':'W'*500});cfg.update(draft)
            elif a=='mentions':
                users=ids(v[0]);roles=ids(v[1]);
                if not set(users)<=PEOPLE or any(x==GUILD or not i.guild.get_role(x) for x in roles):raise ValueError('Only participant users and existing non-everyone roles allowed')
                if cfg['channel']:
                    ch=await channel(cfg['channel']);warnings=presentation.role_ping_warnings(ch,roles)
                    if warnings:out='Mentions saved.\n'+'\n'.join(warnings)
                cfg.update(users=list(dict.fromkeys(users)),roles=list(dict.fromkeys(roles)))
            elif a=='grant':
                if i.user.id!=OWNER:raise ValueError('Only the owner may change grants (prevents escalation)')
                if not re.fullmatch(r'[ur]:\d+',v[0]):raise ValueError('Use u:ID or r:ID')
                if v[0]==f'r:{GUILD}':raise ValueError('Cannot grant @everyone')
                perms=[] if v[1]=='none' else [x.strip() for x in v[1].split(',')]
                if not set(perms)<=set(core.PERMISSIONS)|{'all'}:raise ValueError('Unknown permission')
                previous=s['grants'].get(v[0],[]);s['grants'][v[0]]=perms;change=set(previous)!=set(perms);detail=f"Target {v[0]} · {', '.join(previous) or 'None'} → {', '.join(perms) or 'None'}"
            elif a=='test_mentions':
                ch=await channel(cfg['channel'])
                if not ch.is_nsfw():raise ValueError('Set the private posting channel as age-restricted (18+) before posting.')
                if not cfg['users'] and not cfg['roles']:raise ValueError('Save at least one participant or role first.')
                p=make_payload({'id':0,'question':presentation.SAMPLE,'category':'favorites','adult':False},ch,False)
                warnings=presentation.role_ping_warnings(ch,p['roles'])
                m=await send_payload(ch,p,preview=True,ping=True)
                detail=f'Mention test · Channel <#{ch.id}> · Message {m.id}'
                out=f'Mention test sent: {m.jump_url}\nConfigured pings enabled; no question consumed.'
                if warnings:out+='\n'+'\n'.join(warnings)
            elif a=='test':
                if v and not allowed(i,'appearance'):raise ValueError('Appearance permission required for draft tests')
                ch=await channel(cfg['channel'])
                if not ch.is_nsfw():raise ValueError('Set the private posting channel as age-restricted (18+) before posting.')
                draft=presentation.parse(v,cfg) if v else presentation.settings(cfg)
                p={**make_payload({'id':0,'question':presentation.SAMPLE,'category':'favorites','adult':False},ch,False),**draft}
                m=await send_payload(ch,p,preview=True)
                detail=f"{'Unsaved draft' if v else 'Saved settings'} · {p['mode'].title()} · Channel <#{ch.id}> · Message {m.id}"
                out=f'Test sent: {m.jump_url}\nFull question layout and buttons. No pings, no question consumed, no schedule changes. Test buttons are inactive.'
            elif a=='logs':
                change=False;file=attachment('activity.json',json.dumps(s['logs'],indent=2));out='Management activity only.'
            elif a=='privacy':
                if not yn(v[0]):queue_vote_refreshes(i.user.id);core.revoke(s,i.user.id);out='Tracking disabled; your saved links and collections removed.'
                else:
                    uid=str(i.user.id)
                    if len(v)>2 and v[2]=='profile':core.configure_answer_profile(s,uid,yn(v[1]))
                    elif len(v)>2 and v[2]=='channel':core.enable_channel_answers(s,uid,yn(v[1]))
                    else:
                        s['consent'][uid]=True;s['share'][uid]=yn(v[1]);s['channel_tracking'][uid]=False;s.get('answer_recovery',{}).pop(uid,None)
                    out=('Automatic answers enabled. Existing messages in the current question can be recovered when you open Answered or My Answers; new messages are tracked automatically.' if s['channel_tracking'][uid] else 'Direct reply tracking enabled for future replies.')+' Only message references are stored. Owner review requires sharing.'
                await persist();change=False  # Personal consent is not a management log event.
            elif a=='history':
                change=False;items=[]
                for p in reversed(list(s['posts'].values())):
                    if v[1].lower() not in p['question'].lower():continue
                    ch=client.get_channel(int(p['channel']))
                    if ch and ch.permissions_for(i.user).view_channel:
                        status=' • You chose not to answer' if core.is_declined(s,p['message'],i.user.id) else ''
                        if p.get('replaced_by'):status+=' • Replaced'
                        if p.get('replacement_for'):status+=' • Replacement question'
                        items.append(f"{p['message']}: {p['question']}{status}\n{link(p)}")
                out=page(items,v[0],5)
            elif a in ('answers','aexport'):
                change=False;rows=core.visible_replies(s,i.user.id,v[0] if a=='answers' else None);valid=[]
                # Verify original still exists and viewer has channel access. Do not read or store reply text.
                for r in rows:
                    try:
                        ch=await channel(r['channel']);
                        if not ch.permissions_for(i.user).view_channel:continue
                        await ch.fetch_message(int(r['message']));valid.append(r)
                    except discord.NotFound:s['replies'].pop(r['message'],None);core.remove_bookmarks_for_message(s,r['message'])
                    except (discord.Forbidden,ValueError):continue
                await persist()
                if a=='answers':out=page([f"Participant <@{r['user']}>: {link(r)}" for r in valid],1,20)
                else:
                    stream=io.StringIO();w=csv.writer(stream);w.writerow(['question','question_message_id','participant_id','reply_link'])
                    for r in valid:
                        t=s['posts'][r['post']]['question'];t="'"+t if t.startswith(('=','+','-','@')) else t;w.writerow([t,r['post'],r['user'],link(r)])
                    file=attachment('reply-links.csv',stream.getvalue());out='Export contains question and reply links, not intimate or private message text.'
            elif a=='clear_decline':
                if core.question_closed(s,v[0]):raise ValueError('This question is closed.')
                core.undo_skip(s,v[0],i.user.id);await persist();await refresh_question_view(v[0]);change=False;out='Vote cleared.'
            elif a=='forget':
                if v[0]!='DELETE':raise ValueError('Type DELETE')
                queue_vote_refreshes(i.user.id);core.revoke(s,i.user.id);await persist();change=False;out='Your saved reply links, collections, skip actions, votes and consent removed.'
            if change:
                event=presentation.describe(a,before_cfg,cfg,before_sc,sc,detail or (out if a=='resolve' else ''))
                if event:await record(i.user.id,a,event)
                else:await persist()
            if nav and a=='test' and v:await mobile.appearance(i,{**cfg,**draft},notice=out,deferred=True)
            elif nav:
                if a in ('recycle','privacy','skip_share','collection_share','forget','progress'):await mobile.result(i,out,nav,file,action=a)
                else:await mobile.result(i,out,nav,file)
            else:await say(i,out,file=file)
        except Exception as e:
            mobile.log_failure('Action '+a,e)
            error=str(e)[:500] if isinstance(e,(ValueError,KeyError)) else 'Action failed. Check bot permissions and logs. Pending sends are not retried blindly.'
            if nav and a in ('test','appearance') and v and len(v)==7 and allowed(i,'appearance'):
                raw={**cfg,'title':v[0],'color':v[1],'mode':v[2],'question_template':v[3],'footer':v[4],'text_title_bold':v[5]=='yes','text_spacing':v[6]}
                await mobile.appearance(i,raw,notice='⚠ '+error,deferred=True)
            elif nav:await mobile.result(i,'⚠ '+error,nav)
            else:await say(i,error)

import sys
mobile.bind(sys.modules[__name__])
def main():
    global store,s
    stop=threading.Event()
    lifecycle.install_shutdown_signals(stop)
    try:
        # Validate encryption configuration before acquiring the worker lock.
        core.archive.cipher()
        store=core.Store(os.getenv('STATE_PATH','state.sqlite3'),os.getenv('DATABASE_URL') or None,stop=stop)
        s=store.state
        asyncio.run(lifecycle.run_client(client,os.environ['DISCORD_TOKEN'],stop,(ticker,button_refresh,history_refresh)))
    except lifecycle.ShutdownRequested:
        logging.info('Startup cancelled by shutdown request')
    except lifecycle.WorkerLockTimeout as e:
        logging.error('%s',e)
        return 1
    except discord.PrivilegedIntentsRequired:
        logging.exception('Message Content Intent is required: Developer Portal > Bot > Privileged Gateway Intents > Message Content Intent. Enable, save, and redeploy.')
        return 1
    except Exception:
        logging.exception('Question Bot startup or runtime failed')
        return 1
    finally:
        if store is not None:
            store.close()
            logging.info('Database connection closed; worker lock released' if store.pg else 'Database connection closed')
    return 0

if __name__=='__main__':
    raise SystemExit(main())
