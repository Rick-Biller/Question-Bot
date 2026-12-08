"""Mobile-first Discord interaction layer. No persistence or privilege bypass."""
from __future__ import annotations
import math
import asyncio
import logging
import traceback
import discord
import core
import presentation

B=None
ACTIVE={}  # one live ephemeral panel per (guild, user), never a public message
ENTRY_LOCKS={}

PAGE_SIZE=4
CATS={'favorites':'Favorites & basics','habits':'Personality & habits','experience':'Experiences','emotion':'Emotional needs','trust':'Trust & communication','romance':'Romance & attraction','intimacy':'Intimacy','future':'Future & compatibility'}
GROUPS={'Schedule':'Schedule','Questions':'Questions','Our Answers':'My Questions','Collections':'My Saved Items','Skip History':'Skip History','Settings':'Settings','Owner Collections':'Participant Collections','Owner Answers':'Questions & Answers','Data Administration':'Data Administration'}
SECTION_GROUPS={
 'Questions':{'Browse & edit':('browse','edit','preview'),'Add & organize':('add','toggle'),'Reset questions':('recycle',),'Post questions':('random','specific'),'Import & export':('qimport','qexport')},
 'Settings':{'Question settings':('balance','skip_mode'),'Appearance & testing':('appearance','test'),'Channels & mentions':('channels','mentions','test_mentions'),'Staff & logs':('grant','logs')},
 'Our Answers':{'Question history':('revisit','history','answers','clear_decline'),'Progress & exports':('progress','aexport')},
}

BUTTON_ICONS={'Privacy':'🔒','Data Administration':'🔐','Questions & Answers':'💬','My Questions':'💬','My Saved Items':'🔖','My Progress':'📊','All Questions':'📚','Answered':'✅','Unanswered':'❔','Uncomfortable':'🚩','Postponed':'🕒','Skipped / Replaced':'🔄','Export Answers':'📤','Saved Items':'🔖','My Favorites':'⭐','Save a Question':'➕','Answer Settings':'⚙️','Reply Tracking':'💬','My Answers':'💬','View Answers':'💬','Skip History Sharing':'📋','Owner Collection Access':'🔐','Delete My Saved Data':'🗑️','Schedule':'📅','Questions':'❓','Settings':'⚙️','Skip History':'📋','Participant Collections':'👥','Home':'🏠','Back':'↩️','Close':'✖️','Reset Questions':'🔄','Reset All Posted':'🗑️','Choose Questions':'📋','Search':'🔍','Favorite':'⭐','Remember':'🔖','Save':'🔖','Save Reply':'💬','Unsave':'🔖','Unfavorite':'⭐','Remove Save':'🔖','Remove Favorite':'⭐','Save Reply Link':'🔖','Saved Items':'🔖','This question':'💬','Browse & edit':'🔎','Add & organize':'🗂️','Post questions':'📨','Import & export':'📁','Question settings':'⚙️','Appearance & testing':'🎨','Channels & mentions':'🔔','Staff & logs':'🛡️','Start / restart':'▶️','Extend':'➕','Pause':'⏸️','Resume':'▶️','Stop':'⏹️','Test post':'🧪','Appearance':'🎨','Mentions':'🔔','Channels':'#️⃣','Reset Question':'🔄','Next':'➡️','Previous':'⬅️'}
TITLE_ICONS={'Data Administration':'🔐','Questions & Answers':'💬','My Questions':'💬','My Saved Items':'🔖','Answer Settings':'⚙️','My Progress':'📊','Schedule':'📅','Questions':'❓','Settings':'⚙️','Skip History':'📋','Participant Collections':'👥'}
def heading(title):return (TITLE_ICONS.get(title,'')+' '+title).strip()

def button_color(label):
    label=label.casefold()
    if label in ('my saved items','my favorites','saved items','answered','my progress','add & organize','post questions'):return discord.ButtonStyle.success
    if label in ('postponed','answer settings','unanswered','skipped / replaced'):return discord.ButtonStyle.secondary
    if label.startswith(('delete','stop','disable','remove','unsave','unfavorite','clear my','uncomfortable','forget','reset')):return discord.ButtonStyle.danger
    if label.startswith(('save','start','send','resume','extend','add','enable','restore','favorite','remember','post now','post random','post specific','test','allow','confirm','recycle')):return getattr(discord.ButtonStyle,'success',discord.ButtonStyle.primary)
    if label in ('home','back','close','cancel','previous','next','no pings','keep private') or label.startswith(('pause','postpone','previous actions')):return discord.ButtonStyle.secondary
    return discord.ButtonStyle.primary

async def member_label(i,uid):
    member=i.guild.get_member(int(uid))
    if member is None and hasattr(i.guild,'fetch_member'):
        try:member=await i.guild.fetch_member(int(uid))
        except discord.HTTPException:pass
    name=getattr(member,'display_name',None) or getattr(member,'name',None) or 'Unavailable member'
    suffix=f' ({uid})'
    return trim(name,80-len(suffix))+suffix

PERSONAL_GROUPS=('Our Answers','Collections')
OWNER_GROUPS=('Schedule','Questions','Skip History','Settings','Owner Collections','Owner Answers','Data Administration')

def bind(bot):
    global B
    B=bot
    ACTIVE.clear();ENTRY_LOCKS.clear()

def permission(a):return next(p for group in B.ACTIONS.values() for _,action,p in group if action==a)
def action_group(a):return next(k for k,opts in B.ACTIONS.items() if any(x[1]==a for x in opts))
def action_allowed(i,a,p=None):
    if a=='owner_collection' and (i.guild_id!=B.GUILD or i.user.id!=B.OWNER):return False
    try:expected=permission(a)
    except StopIteration:return False
    return (p is None or p==expected) and B.can(i,expected)
def permitted(i,a):return action_allowed(i,a)
def trim(text,n=100):return str(text)[:n]
def display_author(name):
    # Prevent custom display names from breaking the message header or creating mentions.
    return ''.join('\\'+c if c in r'\*_~`|[]' else c for c in name.replace('@','@\u200b').replace('\n',' ').replace('\r',' '))
def message_time(r):return f'<t:{((int(r["message"]) >> 22)+1420070400000)//1000}:f>'
def cut_page(rows,index,size=PAGE_SIZE):
    pages=max(1,math.ceil(len(rows)/size));index=max(0,min(index,pages-1));return rows[index*size:(index+1)*size],index,pages

def group_allowed(i,name):
    if name=='Data Administration':return i.guild_id==B.GUILD and i.user.id==B.OWNER
    if name=='Owner Answers' and not owner_review_allowed(i):return False
    return any(permitted(i,a) for _,a,_ in B.ACTIONS[name])
def owner_access(i):return i.guild_id==B.GUILD and (B.can(i,'dashboard') or any(group_allowed(i,k) for k in OWNER_GROUPS))
def group_scope(name):return 'personal' if name in PERSONAL_GROUPS else 'owner'
def panel_scope(i):
    entry=active_panel(i)
    return entry[1].scope if entry else 'personal'
def scope_access(i,scope):return owner_access(i) if scope=='owner' else B.participant(i)

class Panel(discord.ui.View):
    def __init__(self,i,scope=None):
        super().__init__(timeout=840);self.uid=i.user.id;self.scope=scope or panel_scope(i)
    async def interaction_check(self,i):
        if i.user.id!=self.uid or i.guild_id!=B.GUILD:
            await B.say(i,'This menu belongs to another user. Open /menu.');return False
        current=active_panel(i)
        if current and current[1] is not self:
            await i.response.defer(thinking=False);return False
        if not current or not scope_access(i,self.scope):
            await i.response.defer(thinking=False);return False
        return True
    async def on_timeout(self):
        key=(B.GUILD,self.uid);entry=ACTIVE.get(key)
        if entry and entry[1] is self:
            ACTIVE.pop(key,None)
            try:await anchor_delete(entry[0])
            except discord.HTTPException:pass
    async def on_error(self,i,error,item):
        log_failure('Panel action',error)
        await recover_error(i,'This action could not be completed. Reopen your menu if needed.')
    def button(self,label,fn,row=0,style=None,disabled=False):
        item=discord.ui.Button(label=label,emoji=BUTTON_ICONS.get(label),style=button_color(label) if style is None else style,row=row,disabled=disabled);item.callback=fn;self.add_item(item)
    def choices(self,options,fn,row=0,columns=2):
        for n,(label,value,selected) in enumerate(options):
            async def cb(i,value=value):await fn(i,value)
            self.button(trim(label,80),cb,row+n//columns,getattr(discord.ButtonStyle,'success',discord.ButtonStyle.primary) if selected else button_color(label))
    def select(self,placeholder,options,fn,row=0,multi=False):
        item=discord.ui.Select(placeholder=placeholder,options=[discord.SelectOption(label=trim(label),value=str(val),description=trim(desc) if desc else None,default=default) for label,val,desc,default in options],row=row,min_values=0 if multi else 1,max_values=len(options) if multi else 1)
        async def cb(i):await fn(i,list(item.values) if multi else item.values[0])
        item.callback=cb;self.add_item(item)
    def nav(self,back=None,row=4):
        async def go_home(i):await home(i,self.scope)
        self.button('Home',go_home,row)
        if back:self.button('Back',back,row)
        async def close(i):
            await i.response.defer(thinking=False)
            try:await i.delete_original_response()
            except discord.HTTPException:
                await i.edit_original_response(content='Menu closed. Open /owner or /menu anytime.',view=None,attachments=[])
            ACTIVE.pop(panel_key(i),None)
            self.stop() if hasattr(self,'stop') else None
        self.button('Close',close,row,discord.ButtonStyle.danger)

def panel_key(i):return (i.guild_id,i.user.id)

def active_panel(i):
    key=panel_key(i);entry=ACTIVE.get(key)
    if entry and getattr(entry[0],'is_expired',lambda:False)():
        ACTIVE.pop(key,None);return None
    return entry

def remember_panel(i,anchor,view):
    key=panel_key(i);old=ACTIVE.get(key)
    if old and old[1] is not view:
        stop=getattr(old[1],'stop',None)
        if stop:stop()
    ACTIVE[key]=(anchor,view)

async def anchor_edit(anchor,**kw):
    if hasattr(anchor,'edit_original_response'):return await anchor.edit_original_response(**kw)
    return await anchor.edit(**kw)

async def anchor_delete(anchor):
    if hasattr(anchor,'delete_original_response'):return await anchor.delete_original_response()
    return await anchor.delete()

async def begin_external(i,public=True):
    # Public button acknowledgements must NEVER edit the shared question.
    entry=active_panel(i)
    await i.response.defer(ephemeral=True,thinking=not(public and entry))
    return entry if public and entry else None

async def finish_external(i,text,view,entry=None):
    kw=dict(content=trim(text,1950),view=view,attachments=[],allowed_mentions=B.no_mentions)
    if entry:
        try:
            await anchor_edit(entry[0],**kw)
        except discord.HTTPException as exc:
            if not expired_anchor(exc):raise
            # Expired/dismissed panel: the interaction was a silent public update.
            # Create a fresh private response only if the former panel cannot be edited.
            msg=await i.followup.send(kw['content'],view=view,ephemeral=True,allowed_mentions=B.no_mentions,wait=True)
            remember_panel(i,msg,view)
        else:remember_panel(i,entry[0],view)
    else:
        await finish_command(i,text,view)

async def finish_command(i,text,view):
    # Slash commands and detached modal submissions require a private ACK.
    # Keep the existing panel and delete the temporary acknowledgement.
    kw=dict(content=trim(text,1950),view=view,attachments=[],allowed_mentions=B.no_mentions)
    entry=active_panel(i)
    if entry:
        try:await anchor_edit(entry[0],**kw)
        except discord.HTTPException as exc:
            if not expired_anchor(exc):raise
        else:
            remember_panel(i,entry[0],view)
            try:await i.delete_original_response()
            except discord.HTTPException:logging.warning('Could not remove temporary acknowledgement')
            return
    await i.edit_original_response(**kw);remember_panel(i,i,view)

async def finish_fresh_panel(i,text,view):
    """Explicit entry: retire the old panel, put the new private response at the bottom.
    Caller must hold the per-user entry lock and have deferred a private response.
    """
    entry=ACTIVE.pop(panel_key(i),None)
    if entry:
        stop=getattr(entry[1],'stop',None)
        if stop:stop()
        if entry[0] is not i:
            try:await anchor_delete(entry[0])
            except discord.HTTPException as exc:
                if not expired_anchor(exc):log_failure('Retire old panel',exc)
    await i.edit_original_response(content=trim(text,1950),view=view,attachments=[],allowed_mentions=B.no_mentions)
    remember_panel(i,i,view)

async def open_fresh_panel(i,text,view):
    if not i.response.is_done():await i.response.defer(ephemeral=True,thinking=True)
    async with ENTRY_LOCKS.setdefault(panel_key(i),asyncio.Lock()):
        await finish_fresh_panel(i,text,view)

async def open_panel(i,text,view,public=True):
    # Acknowledge before waiting for another action from the same person.
    entry=active_panel(i) if public else None
    if not i.response.is_done():
        if entry:await i.response.defer(thinking=False)
        else:await i.response.defer(ephemeral=True,thinking=True)
    async with ENTRY_LOCKS.setdefault(panel_key(i),asyncio.Lock()):
        if entry:return await finish_external(i,text,view,active_panel(i) or entry)
        return await finish_command(i,text,view)

async def display(i,text,view,deferred=False):
    kw=dict(content=trim(text,1950),view=view,attachments=[],allowed_mentions=B.no_mentions)
    if i.message is None:
        if not (deferred or i.response.is_done()):await i.response.defer(ephemeral=True,thinking=True)
        return await finish_command(i,text,view)
    # A panel update must never change a public question or expose private text.
    flags=getattr(i.message,'flags',None)
    if flags is not None and not flags.ephemeral:raise RuntimeError('Refusing to edit a public message as a private panel')
    # For real Discord panels use the webhook edit path: explicit empty attachments clear old exports.
    # Acknowledge before the HTTP edit, keeping the private message in place.
    if flags is not None and not (deferred or i.response.is_done()):
        await i.response.defer(thinking=False)
        deferred=True
    if deferred or i.response.is_done():await i.edit_original_response(**kw)
    else:await i.response.edit_message(**kw)
    remember_panel(i,i,view)

def expired_anchor(exc):
    return isinstance(exc,discord.NotFound) or getattr(exc,'status',None) in (401,404) or getattr(exc,'code',None) in (10008,10015,10062,50027)

def log_failure(context,error):
    trace=' > '.join(f'{frame.name}:{frame.lineno}' for frame in traceback.extract_tb(error.__traceback__))
    logging.error('%s failed: %s code=%s status=%s %s',context,type(error).__name__,getattr(error,'code',None),getattr(error,'status',None),trace)

async def recover_error(i,text):
    try:
        entry=active_panel(i)
        if entry and scope_access(i,entry[1].scope):
            v=home_view(i,entry[1].scope)
            if not i.response.is_done():
                if i.message is not None:await i.response.defer(thinking=False)
                else:await i.response.defer(ephemeral=True,thinking=True)
            await anchor_edit(entry[0],content=text,view=v,attachments=[],allowed_mentions=B.no_mentions)
            remember_panel(i,entry[0],v)
            if i.message is None:
                try:await i.delete_original_response()
                except discord.HTTPException:pass
            return
        if not i.response.is_done():await B.say(i,text)
        elif i.message is None:await i.edit_original_response(content=text,view=None,attachments=[])
        else:await i.followup.send(text,ephemeral=True,allowed_mentions=B.no_mentions)
    except Exception as exc:log_failure('Error recovery',exc)

async def panel_error(i,text):
    v=Panel(i);v.nav(row=0)
    await display(i,'⚠ '+text,v)

def personal_buttons(i,v,row=0,back=None):
    for n,(label,area) in enumerate((('My Questions','questions'),('My Saved Items','saved'),('My Progress','progress'),('Privacy','notice'))):
        async def cb(j,area=area):
            if area=='progress':await run(j,'Our Answers','progress',[])
            elif area=='notice':await privacy_notice(j,back)
            else:await personal_area(j,area,back)
        v.button(label,cb,row+n//2)

def privacy_notice_text():
    return ("**🔒 Privacy**\nBy using the bot, you agree to the owner's agreement for data access and use. "
            "For data access, changes or deletion, contact the bot owner directly: **<@"+str(B.OWNER)+">**.")

async def privacy_notice(i,back=None):
    if not B.participant(i):return await panel_error(i,'Only participants can open this menu.')
    v=Panel(i,'personal')
    v.nav(back or (lambda j:home(j,'personal')))
    await display(i,privacy_notice_text(),v)

async def data_admin(i,uid=None,notice=''):
    if not group_allowed(i,'Data Administration'):return await panel_error(i,'Owner only.')
    v=Panel(i,'owner')
    await ack_history(i)
    if uid is None:
        for n,user in enumerate(sorted(B.PEOPLE)):
            async def pick(j,user=user):await data_admin(j,user)
            v.button(await member_label(i,user),pick,n,discord.ButtonStyle.primary)
        v.nav(lambda j:home(j,'owner'))
        return await display(i,'**🔐 Data Administration**\nSelect a participant. Participants contact the owner directly for data requests. Record their actual agreement or request here; do not enable sharing without it.\n\nArchive: eligible owner-authored text and revisions are encrypted for up to 30 days, including after message deletion. Other participants’ deleted or edited versions are not archived. See the deployment privacy policy.',v)
    uid=int(uid)
    if uid not in B.PEOPLE:return await panel_error(i,'Unknown participant.')
    key=str(uid);profile=B.s.get('answer_profile',{}).get(key,'Not configured')
    for n,(label,mode) in enumerate((('Enable & Share','shared'),('Enable Personal','private'),('Stop & Clear Records','clear'))):
        async def pick(j,mode=mode):await data_admin_confirm(j,uid,mode)
        v.button(label,pick,n,discord.ButtonStyle.danger if mode=='clear' else discord.ButtonStyle.success)
    v.nav(lambda j:data_admin(j))
    await display(i,f'**🔐 Data Administration**\n{display_author(await member_label(i,uid))}\nProfile: {profile}\nAutomatic answers: {"On" if B.s.get("channel_tracking",{}).get(key) else "Off"}\nOwner answers: {"Shared" if B.s.get("share",{}).get(key) else "Private"}\nCollections: {"Shared" if B.s.get("collection_share",{}).get(key) else "Private"}\nSkip history: {"Shared" if B.s.get("skip_share",{}).get(key) else "Private"}'+('\n'+notice if notice else ''),v)

async def data_admin_confirm(i,uid,mode):
    if not group_allowed(i,'Data Administration') or uid not in B.PEOPLE:return await panel_error(i,'Owner only.')
    v=Panel(i,'owner')
    async def apply(j):
        if not group_allowed(j,'Data Administration'):return await panel_error(j,'Owner only.')
        if not j.response.is_done():await j.response.defer(thinking=False)
        result=await B.administer_data(j,uid,mode,confirmed=True)
        await data_admin(j,uid,result)
    async def cancel(j):await data_admin(j,uid)
    v.button('Confirm participant request',apply,0,discord.ButtonStyle.danger if mode=='clear' else discord.ButtonStyle.success)
    v.button('Cancel',cancel,0)
    v.nav(cancel)
    detail={'shared':'Enable automatic answers and share answers, collections and named skip history with the owner.','private':'Enable automatic answers for personal review only.','clear':'Stop tracking and remove stored answer references, collections, votes and named skip history. Original Discord messages remain.'}[mode]
    await display(i,'**Confirm participant request**\n'+display_author(await member_label(i,uid))+'\n'+detail+'\nConfirm only after receiving this participant’s informed agreement or direct request.',v)

async def personal_area(i,area,back=None):
    if not B.participant(i):return await panel_error(i,'Permission denied.')
    v=Panel(i,'personal')
    async def again(j):await personal_area(j,area,back)
    async def root(j):
        if back:await back(j)
        else:await home(j,'personal')
    def listing(label,name,kind,flt,row,action):
        if not permitted(i,action):return
        async def cb(j):await browse(j,name,kind,flt,action=action,parent=again)
        v.button(label,cb,row)
    def command(label,name,a,row):
        if not permitted(i,a):return
        async def cb(j):await route(j,name,a)
        v.button(label,cb,row)
    if area=='questions':
        title='My Questions';desc='Find past questions and answer them whenever you want.'
        for n,(label,flt) in enumerate((('All Questions','all'),('Answered','answered'),('Unanswered','unanswered'),('Uncomfortable','uncomfortable'),('Postponed','postponed'),('Skipped / Replaced','replaced'))):
            listing(label,'Our Answers','posts',flt,n//2,'revisit')
        command('Export Answers','Our Answers','aexport',3)
        if not B.s.get('channel_tracking',{}).get(str(i.user.id)) or not B.s.get('answer_recovery',{}).get(str(i.user.id)):
            desc+='\nAutomatic answers are not active. Contact the bot owner directly to arrange setup.'
    elif area=='saved':
        title='My Saved Items';desc='Your own saved questions, reply links and favorites.'
        listing('Saved Items','Collections','collection','remember',0,'collection')
        listing('My Favorites','Collections','collection','favorite',0,'collection')
        listing('Save a Question','Collections','posts','all',1,'bookmark')
        desc+='\nTap Save or Favorite on any question to add it here.'
    elif area=='progress':
        title='My Progress';desc='View your question history and progress.'
        command('View Progress','Our Answers','progress',0)
    else:return await home(i,'personal')
    v.nav(root)
    await display(i,f'**{heading(title)}**\n{desc}',v)

def home_view(i,scope='personal'):
    v=Panel(i,scope)
    if scope=='personal':
        personal_buttons(i,v)
    else:
        for k in OWNER_GROUPS:
            if group_allowed(i,k):
                async def cb(j,k=k):
                    if k=='Owner Answers':await owner_answer_history(j)
                    elif k=='Data Administration':await data_admin(j)
                    else:await section(j,k)
                v.button(GROUPS[k],cb,row=len(v.children)//2,style=discord.ButtonStyle.primary)
    v.nav(row=4);return v

def home_text(i,scope):
    if scope=='owner':return '**🩷Owner / Staff Menu💙**\n'+B.dashboard(i)
    return '**🩷My Menu💙**\nChoose a section below.'

async def deny_entry(i):
    # Never replace an unrelated active panel or create a second durable menu.
    if active_panel(i):
        await i.response.defer(ephemeral=True,thinking=True)
        try:await i.delete_original_response()
        except discord.HTTPException:pass
    else:await B.say(i,'You do not have access to this menu.')

async def open_home(i,scope='personal'):
    # Slash commands must acknowledge before waiting for a busy menu or building views.
    if not scope_access(i,scope):return await deny_entry(i)
    await i.response.defer(ephemeral=True,thinking=True)
    async with ENTRY_LOCKS.setdefault(panel_key(i),asyncio.Lock()):
        if not scope_access(i,scope):
            return await i.edit_original_response(content='You do not have access to this menu.',view=None,attachments=[])
        await finish_fresh_panel(i,home_text(i,scope),home_view(i,scope))

async def home(i,scope=None):
    scope=scope or panel_scope(i)
    if not scope_access(i,scope):return await display(i,'You do not have access to this menu.',Panel(i,scope))
    await display(i,home_text(i,scope),home_view(i,scope))
async def section(i,name,page=0):
    scope=group_scope(name)
    if not group_allowed(i,name):return await home(i,scope)
    if name=='Data Administration':return await data_admin(i)
    if name in PERSONAL_GROUPS:return await personal_area(i,'saved' if name=='Collections' else 'questions')
    v=Panel(i,scope)
    labels={'start':'Start / restart','extend':'Extend','pause':'Pause','resume':'Resume','stop':'Stop','timing':'Posting settings','resolve':'Recover failed post','browse':'Browse / search','add':'Add questions','edit':'Edit questions','toggle':'Delete / enable','recycle':'Reset Questions','random':'Post random','specific':'Post specific','preview':'Preview','qexport':'Export questions','qimport':'Import questions','skip_history':'Search skip logs','balance':'Question balance','skip_mode':'Skip mode','channels':'Channels','appearance':'Appearance','mentions':'Mentions','grant':'Staff permissions','test':'Test post','test_mentions':'Test mentions','logs':'Activity logs','bookmark':'Save question / reply','collection':'My saved items','unbookmark':'Remove saved item','collection_share':'Owner sharing','owner_collection':'View collections','revisit':'My questions','progress':'My progress','privacy':'Reply privacy','skip_share':'Skip identity sharing','history':'Question history','answers':'View answers','aexport':'Export reply links','clear_decline':'Clear uncomfortable','forget':'Delete my saved data'}
    opts=[(labels.get(a,l),a,False) for l,a,p in B.ACTIONS[name] if permitted(i,a)]
    groups=SECTION_GROUPS.get(name)
    if groups:
        visible_groups={g:tuple(a for a in actions if permitted(i,a)) for g,actions in groups.items()}
        visible_groups={g:actions for g,actions in visible_groups.items() if actions}
        if not isinstance(page,str) or page not in visible_groups:
            for n,g in enumerate(visible_groups):
                async def choose(j,g=g):
                    if name=='Questions' and g=='Reset questions':await route(j,name,'recycle')
                    else:await section(j,name,g)
                v.button('Reset Questions' if g=='Reset questions' else g,choose,n//2,discord.ButtonStyle.danger if g=='Reset questions' else button_color(g))
            v.nav(lambda j:home(j,scope));return await display(i,f'**{heading(GROUPS[name])}**\nPick a task group. Only permitted features are shown.',v)
        opts=[o for o in opts if o[1] in visible_groups[page]]
        async def action(j,a):await route(j,name,a)
        v.choices(opts,action,columns=2)
        v.nav(lambda j:section(j,name));return await display(i,f'**{page}**\n{GROUPS[name]}',v)
    async def action(j,a):await route(j,name,a)
    pages=max(1,math.ceil(len(opts)/7)) if len(opts)>8 else 1
    page=max(0,min(page,pages-1))
    chunk=opts[page*7:(page+1)*7] if pages>1 else opts
    v.choices(chunk,action,columns=2)
    if pages>1:
        async def more(j):await section(j,name,page+1)
        async def previous(j):await section(j,name,page-1)
        v.button('More actions' if page+1<pages else 'Previous actions',more if page+1<pages else previous,3,discord.ButtonStyle.primary)
    v.nav(row=4)
    descriptions={'Schedule':'Start, pause or change your posting schedule.','Questions':'Browse, edit or post questions.','Our Answers':'Revisit questions and manage your answer privacy.','Collections':'Save, revisit or remove your own items.','Skip History':'Review permitted skip and vote records.','Settings':'Configure the bot and staff access.','Owner Collections':'View participant collections with permission.','Owner Answers':'Review posted questions and shared reply links.'}
    await display(i,f'**{heading(GROUPS[name])}**\n{descriptions[name]}' +(f'\nActions {page+1}/{pages}' if pages>1 else ''),v)

async def result(i,text,nav,file=None,action=None):
    name=nav if isinstance(nav,str) else nav[0];v=Panel(i,group_scope(name))
    async def back(j):
        if isinstance(nav,tuple):await browse(j,*nav)
        elif name in PERSONAL_GROUPS:
            if action=='progress':return await home(j,'personal')
            area='progress' if action=='progress' else 'saved' if name=='Collections' else 'questions'
            await personal_area(j,area)
        elif action=='recycle':await reset_menu(j)
        else:await section(j,name)
    v.nav(back,row=0)
    if action=='privacy' and B.s.get('channel_tracking',{}).get(str(i.user.id)):
        async def answered(j):await browse(j,'Our Answers','posts','answered',action='revisit')
        v.button('Open Answered',answered,1,discord.ButtonStyle.success)
    # execute has already acknowledged this private panel interaction.
    if file is not None:
        await display(i,text+'\nYour requested export is attached separately below.',v,deferred=True)
        await i.followup.send('Requested export',file=file,ephemeral=True,allowed_mentions=B.no_mentions,wait=True)
    else:await display(i,text,v,deferred=True)

async def run(i,name,a,values):
    if not permitted(i,a) or group_scope(name)!=group_scope(action_group(a)):return await panel_error(i,'Permission denied.')
    await B.execute(i,a,permission(a),values,nav=name)

class Entry(discord.ui.Modal):
    def __init__(self,i,title,fields,callback):
        super().__init__(title=trim(title,40),timeout=300);self.uid=i.user.id;self.callback_fn=callback;self.fields=[];self.origin=active_panel(i)
        for label,value,long,required in fields:
            field=discord.ui.TextInput(label=trim(label,45),default=str(value) or None,required=required,style=discord.TextStyle.paragraph if long else discord.TextStyle.short,max_length=4000 if long else 500)
            self.fields.append(field);self.add_item(field)
    async def on_submit(self,i):
        if i.user.id!=self.uid or i.guild_id!=B.GUILD:return await B.say(i,'Not your menu.')
        current=active_panel(i)
        if self.origin and (not current or current[1] is not self.origin[1] or not scope_access(i,self.origin[1].scope)):
            # Stale modal: acknowledge without opening another private message.
            if i.message is not None:await i.response.defer(thinking=False)
            else:
                await i.response.defer(ephemeral=True,thinking=True)
                await i.delete_original_response()
            return
        await self.callback_fn(i,[str(f.value).strip() for f in self.fields])
    async def on_error(self,i,error):
        log_failure('Modal submit',error)
        await recover_error(i,'Could not save that form. Reopen the menu and try again.')

async def prompt(i,name,a,defaults=None):
    fields=B.FIELDS[a]; defaults=defaults if defaults is not None else [d for _,d in fields]
    async def cb(j,vals):await run(j,name,a,vals)
    await i.response.send_modal(Entry(i,a.replace('_',' ').title(),[(l,d,'line' in l or 'JSON' in l or 'text' in l,False) for (l,_),d in zip(fields,defaults)],cb))

async def confirm(i,name,a,values,label,back=None):
    v=Panel(i,group_scope(name))
    async def yes(j):await run(j,name,a,values)
    v.button('Confirm',yes,0,discord.ButtonStyle.danger if a in ('stop','toggle','forget','recycle') else getattr(discord.ButtonStyle,'success',discord.ButtonStyle.primary))
    async def cancel(j):
        if back is not None:await back(j)
        elif name in PERSONAL_GROUPS:await personal_area(j,'saved' if name=='Collections' else 'questions')
        else:await section(j,name)
    v.button('Cancel',cancel,0);v.nav(cancel);await display(i,label,v)

async def start_choice(i,days):
    if not permitted(i,'start'):return await panel_error(i,'Permission denied.')
    if not 1<=days<=3650:return await panel_error(i,'Days must be 1–3650.')
    cfg=B.s['settings'];v=Panel(i,'owner')
    async def send_now(j):await run(j,'Schedule','start',[str(days),'now'])
    async def start_later(j):await run(j,'Schedule','start',[str(days),'later'])
    v.button('Send Now',send_now,0,getattr(discord.ButtonStyle,'success',discord.ButtonStyle.primary))
    v.button('Start Later',start_later,1,discord.ButtonStyle.primary)
    v.nav(lambda j:route(j,'Schedule','start'))
    await display(i,f"**Start Schedule**\nDuration: {days} days · {cfg['per_day']} question(s) per day\nSend Now: starts day one immediately (counts toward the schedule).\nStart Later: waits until the next {cfg['time']} ({cfg['zone']}).\nBoth choices preserve used-question history.",v)

async def route(i,name,a):
    if not any(x[1]==a for x in B.ACTIONS[name]) or not permitted(i,a):return await panel_error(i,'Permission denied.')
    cfg=B.s['settings'];u=str(i.user.id)
    if a=='recycle':return await reset_menu(i)
    if a=='owner_answers':return await owner_answer_history(i)
    if a in ('browse','specific','preview','edit','toggle','recycle','revisit','history','collection','unbookmark','bookmark','answers','clear_decline','skip_history'):
        kind='pool' if a in ('browse','specific','preview','edit','toggle','recycle') else 'collection' if a in ('collection','unbookmark') else 'skip' if a=='skip_history' else 'posts'
        return await browse(i,name,kind,'all','',0,a)
    if a=='owner_collection':return await owner_collection_picker(i)
    if a in ('start','extend'):
        v=Panel(i)
        for k,n in enumerate((15,30,60,90,180,365)):
            async def cb(j,n=n):
                if a=='start':await start_choice(j,n)
                else:await confirm(j,name,a,[str(n)],f'**Extend schedule: {n} days?**')
            v.button(f'{n} days',cb,k//3)
        async def custom(j):
            async def submit(k,vals):
                if a=='start':
                    try:n=int(vals[0])
                    except ValueError:return await panel_error(k,'Use a whole number of days.')
                    await start_choice(k,n)
                else:await confirm(k,name,a,vals,f'Apply {trim(vals[0],12)} days?')
            await j.response.send_modal(Entry(j,'Custom days',[('Days (1–3650)',str(cfg['days']),False,True)],submit))
        v.button('Custom days',custom,2);v.nav(lambda j:section(j,name));return await display(i,f'**{a.title()+" schedule"}**\nChoose the number of days.',v)
    if a=='skip_mode':
        v=Panel(i)
        async def selected(j,value):await run(j,name,a,[value])
        v.choices([(l,k,cfg['skip_mode']==k) for l,k in [('One person','one'),('Both people','both'),('Vote skip','vote')]],selected);v.nav(lambda j:section(j,name));return await display(i,'**Skip mode**\nCurrent: '+cfg['skip_mode']+'\nOne person: either can skip. Both people: both must skip. Vote: both vote to skip; doing nothing keeps the question active. Undo is available before replacement. No reason required.',v)
    if a=='balance':return await balance(i,dict(cfg['weights']))
    if a in ('channels','mentions','grant'):return await settings_picker(i,a)
    if a=='appearance':return await appearance(i,dict(cfg))
    if a=='timing':return await timing(i,dict(cfg))
    if a=='logs':return await activity(i)
    if a=='add':return await question_form(i,name,a)
    if a in ('skip_share','collection_share'):
        key='skip_share' if a=='skip_share' else 'collection_share';v=Panel(i)
        for label,value in [('Allow sharing','yes'),('Keep private','no')]:
            async def cb(j,value=value):await run(j,name,a,[value])
            v.button(label,cb,0)
        v.nav(lambda j:personal_area(j,'questions'));return await display(i,f"**Sharing**\nCurrently {'enabled' if B.s[key].get(u) else 'private'}. Choose your preference.",v)
    if a=='privacy':return await automatic_answers_setup(i)
    if a=='aexport':return await confirm(i,name,a,[],'**Export reply links as CSV?**\nThis downloads a file. For normal browsing, use My questions.')
    if a=='forget':return await confirm(i,name,a,['DELETE'],'**Stop and clear records?**\nThis removes saved links, collections and skip choices.')
    if a in ('test','test_mentions'):return await run(i,name,a,[])
    if a in ('random','stop','pause','resume'):return await confirm(i,name,a,[],f'**{a.replace("random","Post random question").title()}?**')
    if a in B.FIELDS:
        defaults={'timing':[cfg['time'],cfg['zone'],str(cfg['days']),str(cfg['per_day'])],'appearance':[cfg['title'],cfg['color'],cfg['mode']]}
        return await prompt(i,name,a,defaults.get(a))
    await run(i,name,a,[])

async def question_form(i,name,a,q=None):
    if not permitted(i,a):return await panel_error(i,'Permission denied.')
    v=Panel(i);chosen=q['category'] if q else 'favorites';adult=q['adult'] if q else False
    async def select(j,c):
        async def submit(k,vals):
            values=[c,vals[0],vals[1]] if a=='add' else [str(q['id']),vals[0],c,vals[1]]
            await run(k,name,a,values)
        await j.response.send_modal(Entry(j,'Add questions' if a=='add' else 'Edit question', [('Question text (one per line)' if a=='add' else 'Question text',q['question'] if q else '',True,True),('Adult topic? yes/no','yes' if adult or c=='intimacy' else 'no',False,True)],submit))
    v.choices([(label,c,c==chosen) for c,label in CATS.items()],select);v.nav(lambda j:section(j,name));await display(i,'**Question editor**\nChoose a category, then enter the question text.',v)

def visible(i,r):
    ch=B.client.get_channel(int(r['channel']));return bool(ch and ch.permissions_for(i.user).view_channel)

def rows_for(i,kind,filter,query,target=None):
    s=B.s;query=query.strip();match=lambda q,id:query.casefold() in q.casefold() or query==str(id)
    if kind=='pool':
        rows=[];available={q['id'] for q in core.available(s)}
        for q in s['questions'].values():
            if q['deleted'] or not match(q['question'],q['id']):continue
            status='Available' if q['id'] in available else 'Used' if q['used'] else 'Disabled' if not q['enabled'] else 'Excluded by balance'
            if filter not in ('all',status.lower(),q['category']):continue
            rows.append((str(q['id']),q['question'],status,q))
        return rows
    if kind=='posts':return [(r['message'],r['question'],', '.join(r['flags']),r) for r in core.revisit(s,i.user.id,filter,query) if visible(i,r)]
    if kind=='collection':
        return [(r['key'],r['question'],r['kind'],r) for r in core.collection_rows(s,i.user.id,target or i.user.id,B.OWNER,B.PEOPLE,filter,query) if visible(i,r)]
    if kind=='skip':
        return [(str(n),r['question'],f"{r['action']} • {getattr(i.guild.get_member(int(r['user'])), 'display_name', r['user'])}",r) for n,r in enumerate(core.skip_history(s,i.user.id,query,target or '',filter)) if visible(i,r)]
    return []

async def owner_collection_picker(i):
    if not permitted(i,'owner_collection'):return await panel_error(i,'Owner only.')
    if not i.response.is_done():await i.response.defer(thinking=False)
    v=Panel(i,'owner');opts=[(await member_label(i,x),str(x),False) for x in sorted(B.PEOPLE)]
    async def selected(j,target):await owner_collection_page(j,target)
    v.choices(opts,selected,columns=1)
    v.nav(lambda j:home(j,'owner'))
    await display(i,'**👥 Participant Collections**\nChoose a participant to view their saved questions and favorites.',v,deferred=True)

async def collection_channels(i,rows):
    """Resolve cache misses without bypassing channel visibility or history permissions."""
    async def lookup(cid):
        ch=B.client.get_channel(cid)
        if ch is None:
            getter=getattr(i.guild,'get_channel',None)
            if getter:ch=getter(cid)
        if ch is None and hasattr(B.client,'fetch_channel'):
            try:ch=await asyncio.wait_for(B.client.fetch_channel(cid),timeout=10)
            except (discord.HTTPException,asyncio.TimeoutError):return cid,False
        if not ch or getattr(getattr(ch,'guild',None),'id',B.GUILD)!=B.GUILD:return cid,False
        permissions=ch.permissions_for(i.user)
        return cid,bool(permissions.view_channel and getattr(permissions,'read_message_history',False))
    ids={int(r['channel']) for r in rows}
    # Bound concurrent lookups; most calls hit the local Discord cache.
    result={}
    ids=list(ids)
    for n in range(0,len(ids),4):result.update(await asyncio.gather(*(lookup(cid) for cid in ids[n:n+4])))
    return result

async def owner_collection_page(i,target,filter='all',query='',index=0):
    if not permitted(i,'owner_collection'):return await panel_error(i,'Owner only.')
    target=str(target)
    if target not in {str(x) for x in B.PEOPLE}:return await owner_collection_picker(i)
    await ack_history(i)
    label=display_author(await member_label(i,target));v=Panel(i,'owner')
    async def back(j):await owner_collection_picker(j)
    async def reload(j,f=filter,q=query,n=index):await owner_collection_page(j,target,f,q,n)
    async def private_screen():
        async def settings(j):await data_admin(j,int(target))
        v.button('Data Administration',settings,0)
        v.button('Refresh',lambda j:reload(j),0)
        v.nav(back)
        await display(i,f'**👥 Participant Collections**\n**{label}**\n🔒 Collection is private.\nRecord the participant’s agreed sharing choice in Data Administration to view it.',v)
    if not core.collection_access(B.s,i.user.id,target,B.OWNER,B.PEOPLE):return await private_screen()
    all_rows=core.collection_rows(B.s,i.user.id,target,B.OWNER,B.PEOPLE)
    channels=await collection_channels(i,all_rows)
    # Permissions and records can change while the Discord request is in flight.
    if not permitted(i,'owner_collection'):return await panel_error(i,'Owner only.')
    if not core.collection_access(B.s,i.user.id,target,B.OWNER,B.PEOPLE):return await private_screen()
    all_rows=core.collection_rows(B.s,i.user.id,target,B.OWNER,B.PEOPLE)
    visible_rows=[r for r in all_rows if channels.get(int(r['channel']),False)]
    matching={r['key'] for r in core.collection_rows(B.s,i.user.id,target,B.OWNER,B.PEOPLE,filter,query)}
    rows=[r for r in visible_rows if r['key'] in matching]
    chunk,index,pages=cut_page(rows,index,4)
    saved=sum(r['kind']=='remember' for r in visible_rows);favorites=sum(r['kind']=='favorite' for r in visible_rows)
    for title,kind in [('All','all'),('Saved Items','remember'),('Favorites','favorite')]:
        async def tab(j,kind=kind):await reload(j,kind,query,0)
        v.button(title,tab,0,discord.ButtonStyle.success if filter==kind else discord.ButtonStyle.primary)
    async def search(j):
        async def submit(k,vals):await reload(k,filter,vals[0],0)
        await j.response.send_modal(Entry(j,'Search collections',[('Question words or pool ID',query,False,False)],submit))
    async def prev(j):await reload(j,filter,query,index-1)
    async def nxt(j):await reload(j,filter,query,index+1)
    v.button('Previous',prev,2,disabled=index==0);v.button('Next',nxt,2,disabled=index+1>=pages)
    v.button('Search',search,2);v.button('Refresh',lambda j:reload(j),2)
    v.nav(back)
    lines=[]
    for r in chunk:
        kind='⭐ Favorite' if r['kind']=='favorite' else '🔖 Saved reply' if r['reply'] else '🔖 Saved question'
        num=core.post_number(B.s,B.s['posts'][r['post']])
        lines.append(f'**#{num} · {kind}**\n{display_author(trim(r["question"],220))}\n[Open original message](<{B.link(r["reply_record"] or r)}>)')
    hidden=len(B.s['collections'].get(target,{}))-len(visible_rows)
    status=f'🔖 Saved: {saved} · ⭐ Favorites: {favorites}\n{len(rows)} results · Page {index+1}/{pages}'
    if query:status+='\nSearch: '+display_author(trim(query,80))
    if not lines:
        lines=['No matching items.' if visible_rows else 'No accessible saved items or favorites.' if hidden else 'Nothing saved or favorited yet.']
    if hidden:lines.append(f'{hidden} stored item(s) unavailable because their question, reply or channel is no longer accessible.')
    await display(i,f'**👥 Participant Collections**\n**{label}**\n{status}\n\n'+'\n\n'.join(lines),v)

def owner_review_allowed(i):
    # Management roles, even full-access staff, cannot use this review screen.
    return i.guild_id==B.GUILD and i.user.id==B.OWNER and B.participant(i)

def review_channel_visible(i,r):
    ch=B.client.get_channel(int(r['channel']))
    if not ch:return False
    p=ch.permissions_for(i.user)
    return bool(p.view_channel and getattr(p,'read_message_history',False))

def review_replies(i,post):
    if not owner_review_allowed(i) or not review_channel_visible(i,post):return []
    # Only opted-in participant replies that were shared with the viewer.
    return sorted((r for r in core.visible_replies(B.s,i.user.id,post['message'])+core.archive.deleted_rows(B.s,i.user.id,post['message'])
        if r['user'] in {str(x) for x in B.PEOPLE} and B.s['consent'].get(r['user'])
        and r['channel']==post['channel'] and review_channel_visible(i,r)),
        key=lambda r:int(r['message']))

def owner_review_rows(i,query='',filter='all'):
    if not owner_review_allowed(i):return []
    q=query.strip().casefold();rows=[]
    for p in B.s['posts'].values():
        if not review_channel_visible(i,p):continue
        if not core.post_matches(B.s,p,q):continue
        replies=review_replies(i,p)
        if filter=='shared' and not replies:continue
        if filter=='none' and replies:continue
        if filter in CATS and p.get('category')!=filter:continue
        if filter=='archived' and not any(core.archive.record(B.s,r['message'],i.user.id) for r in replies):continue
        rows.append((p,replies))
    return sorted(rows,key=lambda row:int(row[0]['message']),reverse=True)

async def owner_answer_history(i,query='',filter='all',index=0):
    if not owner_review_allowed(i):return await panel_error(i,'Question & answer review is available only to the owner who is a participant.')
    recovery=await recover_history(i,owner=True)
    rows=owner_review_rows(i,query,filter);chunk,index,pages=cut_page(rows,index,3);v=Panel(i,'owner')
    for n,(p,replies) in enumerate(chunk):
        async def open_post(j,pid=p['message']):await owner_answer_detail(j,pid,query,filter,index)
        v.button(f'View answers {core.post_number(B.s,p)}',open_post,n)
    async def prev(j):await owner_answer_history(j,query,filter,index-1)
    async def nxt(j):await owner_answer_history(j,query,filter,index+1)
    async def search(j):
        async def submit(k,vals):await owner_answer_history(k,vals[0],filter)
        await j.response.send_modal(Entry(j,'Search questions',[('Words, #post number or pool:ID',query,False,False)],submit))
    async def choose_filter(j):
        if not owner_review_allowed(j):return await panel_error(j,'Permission denied.')
        fv=Panel(j,'owner')
        async def picked(k,value):await owner_answer_history(k,query,value)
        fv.choices([('All questions','all',filter=='all'),('With visible replies','shared',filter=='shared'),('No visible replies','none',filter=='none'),('With archived history','archived',filter=='archived')],picked)
        async def categories(k):
            cv=Panel(k,'owner');cv.choices([(label,cat,filter==cat) for cat,label in CATS.items()],picked,columns=2);cv.nav(choose_filter);await display(k,'**Filter by category**',cv)
        fv.button('Category',categories,2)
        fv.nav(lambda k:owner_answer_history(k,query,filter,index));await display(j,'**Filter questions**',fv)
    v.button('Previous',prev,3,disabled=index==0);v.button('Next',nxt,3,disabled=index+1>=pages);v.button('Search',search,3);v.button('Filter',choose_filter,3)
    v.nav(lambda j:home(j,'owner'))
    body='\n\n'.join(f'**Question #{core.post_number(B.s,p)}** · {trim(p["question"],220)}\n{len(replies)} visible reply(s) · Pool ID {p["qid"]}' for n,(p,replies) in enumerate(chunk)) or 'No matching posted questions.'
    await display(i,f'**💬 Questions & Answers**\n{len(rows)} results · Page {index+1}/{pages} · Newest first\nFilter: {CATS.get(filter,filter.title())}\n'+(f'Search: {trim(query,80)}\n' if query else '')+'\n'+body+'\n\nOnly opted-in, permitted messages are shown. No visible replies does not mean nobody answered.'+('\n'+recovery if recovery else ''),v)

async def automatic_answers_setup(i):
    if not B.participant(i):return await panel_error(i,'Permission denied.')
    v=Panel(i,'personal')
    for label,share in [('Keep Personal','no'),('Continue & Share','yes')]:
        async def choose(j,share=share):
            await run(j,'Our Answers','privacy',['yes',share,'profile'])
        v.button(label,choose,0,discord.ButtonStyle.success if share=='yes' else discord.ButtonStyle.primary)
    v.nav(lambda j:personal_area(j,'questions'))
    await display(i,'**💬 One-time answer setup**\nNormal messages in the private question channel are grouped under each real question. This includes existing messages in the current question and future messages. Only message references are stored, with permitted live previews. Deleted messages are not archived. Continue & Share also allows the owner participant to review your saved items, favorites and named skip history. Keep Personal enables answers without owner sharing. Contact the bot owner directly to change or clear your records.',v)

async def recover_history(i,pid=None,owner=False):
    adapter=getattr(B,'recover_answers',None)
    if not adapter:return ''
    await ack_history(i)
    return await adapter(i,pid,owner)

async def answer_preview(i,r,owner=False):
    # Production fetches live; test doubles may omit the fetch adapter.
    fetch=getattr(B,'live_answer',None)
    preview=await fetch(i,r,owner) if fetch else 'Open original message to read.'
    if preview is not None:
        # A direct inline link accompanies the existing button, including link-only entries.
        url=B.link(r);link=f'[Open original message](<{url}>)'
        if 'Open original message to read.' in preview:
            preview=preview.replace('Open original message to read.',link,1)
        elif '\nStatus: ' in preview:
            text,status=preview.rsplit('\nStatus: ',1);preview=text+' · '+link+' · Status: '+status
        elif ' · Status: ' in preview:
            text,status=preview.rsplit(' · Status: ',1);preview=text+' · '+link+' · Status: '+status
        else:preview+=' · '+link
    return preview

async def ack_history(i):
    # Real panels must acknowledge before Discord message retrieval.
    if getattr(getattr(i,'message',None),'flags',None) is not None and not i.response.is_done():
        await i.response.defer(thinking=False)

def archive_inline_parts(ar,snapshots,url):
    """Render short edits together, long versions in paginated segments, without extra buttons."""
    status=archive_status(ar);deleted=bool(ar.get('deleted'));edited=len(snapshots)>1
    suffix=('' if deleted else f'[Open original message](<{url}>) · ')+'Status: '+status
    if edited:
        body=('Last message: ' if deleted else 'Live message: ')+archive_escape(snapshots[-1][1])+'\nEdits:\n'+'\n'.join(archive_escape(text) for _,text in snapshots[:-1])
    else:body=archive_escape(snapshots[-1][1])
    if ar.get('omitted'):body+=f'\n{ar["omitted"]} older revisions expired from version limit'
    full=body+('\n' if edited else ' · ')+suffix
    if len(full)<=400:return [full]
    # Split raw text, not escaped Markdown, so escapes and Unicode remain intact.
    parts=[]
    ordered=[(len(snapshots)-1,snapshots[-1])]+list(enumerate(snapshots[:-1]))
    for n,(_,text) in ordered:
        chunks=[text[k:k+130] for k in range(0,len(text),130)] or ['']
        label=('Last message' if deleted else 'Live message') if n==len(snapshots)-1 else f'Edit history · Version {n+1}/{len(snapshots)}'
        for k,piece in enumerate(chunks):
            label_part=label+(f' · Part {k+1}/{len(chunks)}' if len(chunks)>1 else '')
            parts.append(label_part+':\n'+archive_escape(piece)+'\n'+suffix)
    if ar.get('omitted'):parts.append(f'{ar["omitted"]} older revisions expired from version limit.\n'+suffix)
    return parts

async def owner_answer_detail(i,pid,query='',filter='all',index=0,reply_page=0):
    if not owner_review_allowed(i):return await panel_error(i,'Permission denied.')
    post=B.s['posts'].get(str(pid))
    if not post or not review_channel_visible(i,post):return await owner_answer_history(i,query,filter,index)
    await ack_history(i)
    recovery=await recover_history(i,pid,True)
    replies=review_replies(i,post);names={};previews={}
    for uid in {r['user'] for r in replies}:
        names[uid]=display_author(await member_label(i,uid))
    title=f'**💬 Question #{core.post_number(B.s,post)}** · [Open original message](<{B.link(post)}>)\n{trim(post["question"],350)}'
    health=core.archive.health(B.s)
    diagnosis='' if health.startswith('Enabled') else '\n\nArchive: '+health
    def layout():
        groups=[[]];size=0
        budget=1950-len(title)-100-len(recovery)-len(diagnosis)
        for r in review_replies(i,post):
            ar=core.archive.record(B.s,r['message'],i.user.id)
            snapshots=core.archive.texts(B.s,r['message'],i.user.id) if ar and (ar.get('deleted') or len(ar['versions'])>1) else []
            parts=archive_inline_parts(ar,snapshots,B.link(r)) if snapshots else [None]
            for part in parts:
                # Live previews are bounded by live_answer; reserve room for the inline link.
                weight=len(names.get(r['user'],r['user']))+len(message_time(r))+12+(len(part) if part is not None else len(B.link(r))+390)
                if groups[-1] and (len(groups[-1])>=3 or size+weight>budget):groups.append([]);size=0
                groups[-1].append((r,part));size+=weight
        return groups
    # Reconcile edits/deletions missed while offline, without fetching every page.
    # A live fetch can modify archive state; recalculate the page before rendering.
    for attempt in range(2):
        groups=layout();reply_page=max(0,min(reply_page,len(groups)-1));chunk=groups[reply_page]
        for r,_ in chunk:
            ar=core.archive.record(B.s,r['message'],i.user.id)
            if r['message'] not in previews and not (ar and ar.get('deleted')):
                previews[r['message']]=await answer_preview(i,r,True)
    groups=layout();pages=len(groups);reply_page=max(0,min(reply_page,pages-1));chunk=groups[reply_page];v=Panel(i,'owner');lines=[]
    for r,stored in chunk:
        ar=core.archive.record(B.s,r['message'],i.user.id)
        if stored is not None:preview=stored
        elif ar and ar.get('deleted'):preview='Encrypted history unavailable · Status: '+archive_status(ar)
        elif r['message'] in previews:preview=previews[r['message']]
        else:preview=await answer_preview(i,r,True)
        if preview is None:continue
        if r not in review_replies(i,post):continue
        uid=r['user']
        if uid not in names:names[uid]=display_author(await member_label(i,uid))
        lines.append(f'**{names[uid]}** · {message_time(r)}\n{preview}')
    async def prev(j):await owner_answer_detail(j,pid,query,filter,index,reply_page-1)
    async def nxt(j):await owner_answer_detail(j,pid,query,filter,index,reply_page+1)
    async def refresh(j):await owner_answer_detail(j,pid,query,filter,index,reply_page)
    v.button('Previous',prev,3,disabled=reply_page==0);v.button('Next',nxt,3,disabled=reply_page+1>=pages);v.button('Refresh',refresh,3)
    v.nav(lambda j:owner_answer_history(j,query,filter,index))
    body='\n\n'.join(lines) or 'No messages found.'
    if recovery:body+='\n'+recovery
    if diagnosis and (any(r['user']==str(i.user.id) for r,_ in chunk) or not replies):body+=diagnosis
    total=len(review_replies(i,post))
    await display(i,f'{title}\n\n**Answers** · {total} visible · Page {reply_page+1}/{pages}\n{body}',v)

def archive_escape(text):
    # Escape Markdown syntax and mentions; archive text is not a trusted UI template.
    return ''.join('\\'+c if c in r'\`*_~|>[]()#' else c for c in text.replace('@','@\u200b'))

def archive_status(ar):
    edited=len(ar['versions'])>1 or ar.get('omitted',0)>0
    return ('Edited & Deleted' if edited else 'Deleted') if ar.get('deleted') else ('Edited' if edited else 'Available')

def archive_preview(ar,snapshots,url):
    """Keep newest text and as many prior versions as fit; History has full retained versions."""
    status=archive_status(ar);deleted=bool(ar.get('deleted'));edited=len(snapshots)>1
    def short(text,limit):
        escaped=archive_escape(text)
        return escaped if len(escaped)<=limit else escaped[:max(0,limit-1)]+'…'
    latest=short(snapshots[-1][1],110 if edited else 240)
    if edited:
        lines=[('Last message: ' if deleted else 'Live message: ')+latest,'Edits:']
        # Allocate a bounded inline budget without silently dropping whole edits.
        prior=snapshots[:-1];remaining=240-sum(len(line)+1 for line in lines)
        for n,(_,text) in enumerate(prior):
            piece=short(text,60)
            if len(piece)+1>remaining:
                lines.append(f'{len(prior)-n} more in History');break
            lines.append(piece);remaining-=len(piece)+1
        if ar.get('omitted'):lines.append(f'{ar["omitted"]} older revisions expired from version limit')
        body='\n'.join(lines)+'\n'
    else:body=latest+' · '
    if not deleted:body+=f'[Open original message](<{url}>) · '
    return body+'Status: '+status

async def owner_revision_detail(i,mid,back,index=0):
    if not owner_review_allowed(i):return await panel_error(i,'Permission denied.')
    ar=core.archive.record(B.s,mid,i.user.id)
    if not ar or not review_channel_visible(i,ar):return await panel_error(i,'Revision history is unavailable or expired.')
    versions=core.archive.texts(B.s,mid,i.user.id)
    if not versions:return await panel_error(i,'Revision text unavailable. Check the archive encryption key.')
    # Split before escaping, leaving space for headers and navigation.
    parts=[]
    for n,(stamp,text) in enumerate(versions):
        for start in range(0,len(text),500):parts.append((n,stamp,text[start:start+500]))
    index=max(0,min(index,len(parts)-1));n,stamp,text=parts[index]
    v=Panel(i,'owner')
    async def prev(j):await owner_revision_detail(j,mid,back,index-1)
    async def nxt(j):await owner_revision_detail(j,mid,back,index+1)
    v.button('Previous',prev,2,disabled=index==0);v.button('Next',nxt,2,disabled=index+1>=len(parts));v.nav(back)
    name=display_author(await member_label(i,ar['user']))
    text=archive_escape(text)
    status=archive_status(ar)
    await display(i,f'**🕒 Message History**\n**{name}** · {status}\nVersion {n+1}/{len(versions)} · {stamp}\nPage {index+1}/{len(parts)}\n\n{text}\n\n{ar["omitted"]} older middle revision(s) omitted. Expires {ar["expires"][:10]}.',v)

async def personal_answer_detail(i,pid,back,index=0):
    if not B.participant(i):return await panel_error(i,'Permission denied.')
    post=B.s['posts'].get(str(pid))
    if not post or not review_channel_visible(i,post):return await panel_error(i,'Question unavailable.')
    await ack_history(i)
    recovery=await recover_history(i,pid)
    rows=core.personal_replies(B.s,i.user.id,pid);chunk,index,pages=cut_page(rows,index,3);v=Panel(i,'personal')
    lines=[];name=await member_label(i,i.user.id)
    for n,r in enumerate(chunk):
        preview=await answer_preview(i,r)
        if preview is None:continue
        num=index*3+n+1
        lines.append(f'**{display_author(name)}** · {message_time(r)}\n{preview}')
    async def prev(j):await personal_answer_detail(j,pid,back,index-1)
    async def nxt(j):await personal_answer_detail(j,pid,back,index+1)
    async def refresh(j):await personal_answer_detail(j,pid,back,index)
    v.button('Previous',prev,3,disabled=index==0);v.button('Next',nxt,3,disabled=index+1>=pages);v.button('Refresh',refresh,3);v.nav(back)
    total=len(core.personal_replies(B.s,i.user.id,pid))
    body='\n\n'.join(lines) or 'No messages found in this question window. If you already sent messages, confirm the question is the current real post and check the bot’s channel/history permissions.'
    if not B.s.get('answer_recovery',{}).get(str(i.user.id)):
        body+='\nAutomatic answers are not active. Contact the bot owner directly.'
    if recovery:body+='\n'+recovery
    await display(i,f'**💬 My Answers · Question #{core.post_number(B.s,post)}** · [Open original message](<{B.link(post)}>)\n{trim(post["question"],350)}\n\n{total} of your messages · Page {index+1}/{pages}\n{body}',v)

async def reset_menu(i):
    if not permitted(i,'recycle'):return await panel_error(i,'Permission denied.')
    v=Panel(i,'owner');eligible,blocked=core.reset_candidates(B.s)
    async def selected(j):await reset_picker(j)
    async def all_used(j):await reset_confirm(j,None)
    v.button('Choose Questions',selected,0,disabled=not eligible)
    v.button('Reset All Posted',all_used,1,discord.ButtonStyle.danger,disabled=not eligible)
    v.nav(lambda j:section(j,'Questions'))
    await display(i,f'**🔄 Reset Questions**\n{len(eligible)} previously posted question(s) can be reset.\n{len(blocked)} blocked by a pending send or queued replacement.\n{len(B.s.get('reset_cleanup',{}))} bot message(s) awaiting deletion.\nReset deletes bot posts and clears linked answers, saved items, skip/vote history and progress for those questions. Participant messages and schedule dates are kept. Disabled/deleted questions remain unavailable.',v)

async def reset_picker(i,selected=frozenset(),query='',index=0):
    if not permitted(i,'recycle'):return await panel_error(i,'Permission denied.')
    eligible,_=core.reset_candidates(B.s);selected=frozenset(selected)&set(eligible)
    matches=[q for q in eligible if query.casefold() in B.s['questions'][q]['question'].casefold() or query==q]
    chunk,index,pages=cut_page(matches,index);v=Panel(i,'owner')
    async def reload(j,sel=selected,q=query,n=index):await reset_picker(j,sel,q,n)
    for n,qid in enumerate(chunk):
        async def toggle(j,qid=qid):await reload(j,selected^{qid})
        v.button(('✓ ' if qid in selected else 'Select ')+str(n+1),toggle,n//2,discord.ButtonStyle.success if qid in selected else discord.ButtonStyle.primary)
    async def prev(j):await reload(j,n=index-1)
    async def nxt(j):await reload(j,n=index+1)
    async def search(j):
        async def submit(k,vals):await reload(k,q=vals[0],n=0)
        await j.response.send_modal(Entry(j,'Find posted questions',[('Words, #post number or pool:ID',query,False,False)],submit))
    v.button('Previous',prev,2,disabled=index==0);v.button('Next',nxt,2,disabled=index+1>=pages);v.button('Search',search,2)
    async def clear(j):await reload(j,frozenset())
    async def finish(j):await reset_confirm(j,selected,lambda k:reload(k))
    v.button('Clear Selection',clear,3,disabled=not selected);v.button(f'Reset Selected ({len(selected)})',finish,3,discord.ButtonStyle.danger,disabled=not selected)
    v.nav(reset_menu)
    body='\n'.join(f'**{n+1}.** {"✓ " if q in selected else ""}{trim(B.s["questions"][q]["question"],250)}' for n,q in enumerate(chunk)) or 'No matching posted questions.'
    await display(i,f'**Choose Questions to Reset**\n{len(selected)} selected · {len(matches)} results · Page {index+1}/{pages}\nSelections are kept when you search or change pages.\n\n'+body,v)

async def reset_confirm(i,selected,back=None):
    if not permitted(i,'recycle'):return await panel_error(i,'Permission denied.')
    eligible,_=core.reset_candidates(B.s)
    targets=tuple(q for q in eligible if selected is None or q in selected)
    if not targets:return await reset_menu(i)
    # Freeze the selection at confirmation; a new daily post is never reset accidentally.
    label=f'**Reset {len(targets)} Question(s)?**\nThis permanently clears their bot posts, saved references, tracked answers, skip/vote history and progress. Bot messages are queued for deletion; participant messages remain. Enabled questions return to the pool. Schedule dates and remaining days stay unchanged.'
    await confirm(i,'Questions','recycle',[','.join(targets),'CONFIRM'],label,back or reset_menu)

async def browse(i,name,kind,filter='all',query='',index=0,action='browse',target=None,parent=None,notice=''):
    if not permitted(i,action):return await panel_error(i,'Permission denied.')
    if kind=='collection' and action=='owner_collection':return await owner_collection_page(i,target or i.user.id,filter,query,index)
    if kind=='pool' and action in ('specific','recycle') and filter=='all':filter='available' if action=='specific' else 'used'
    recovery=await recover_history(i) if kind=='posts' and action=='revisit' else ''
    try:rows=rows_for(i,kind,filter,query,target)
    except ValueError as e:return await display(i,str(e),home_view(i,group_scope(name)))
    shortcuts=kind=='posts' and permitted(i,'bookmark')
    own_collection=kind=='collection' and action!='owner_collection' and (not target or str(target)==str(i.user.id))
    chunk,index,pages=cut_page(rows,index,2 if shortcuts or own_collection else PAGE_SIZE);v=Panel(i,group_scope(name))
    async def reload(j,f=filter,q=query,n=index):await browse(j,name,kind,f,q,n,action,target,parent)
    async def choose(j,key):
        fresh=rows_for(j,kind,filter,query,target)
        r=next((r for r in fresh if r[0]==key),None)
        # Skip history index may change as new events arrive; show frozen visible snapshot only via rechecking event identity.
        if kind=='skip':
            original=next((r for r in chunk if r[0]==key),None)
            r=next((r for r in fresh if original and r[3]==original[3]),None)
        if r is None:return await reload(j)
        await detail(j,name,kind,r,filter,query,index,action,target,parent=parent)
    if shortcuts or own_collection:
        async def refresh(j,msg):await browse(j,name,kind,filter,query,index,action,target,parent,notice=msg)
        for n,(key,_,_,record) in enumerate(chunk):
            async def open_item(j,key=key):await choose(j,key)
            num=core.post_number(B.s,record) if kind=='posts' else n+1
            if shortcuts and filter=='answered':
                async def open_answers(j,key=key):await personal_answer_detail(j,key,reload)
                v.button(f'My Answers {num}',open_answers,n)
            else:v.button(f'Open question {num}',open_item,n)
            if shortcuts:
                for item_kind,label in [('remember','Save'),('favorite','Favorite')]:
                    saved=is_saved(i,key,item_kind)
                    async def change(j,key=key,item_kind=item_kind):
                        await collection_change(j,key,item_kind,refresh,remove=None)
                    v.button(f'{("Unsave" if item_kind=="remember" else "Unfavorite") if saved else label} {num}',change,n,discord.ButtonStyle.danger if saved else discord.ButtonStyle.success)
            else:
                async def remove(j,record=record):
                    await collection_change(j,record['post'],record['kind'],refresh,reply=record['reply'],remove=True)
                v.button(f'Remove {n+1}',remove,n,discord.ButtonStyle.danger)
    else:v.choices([(f'Open question {core.post_number(B.s,r[3]) if kind=="posts" else n+1}',r[0],False) for n,r in enumerate(chunk)],choose,columns=2)
    filters={'pool':[('All','all'),('Available','available'),('Used','used'),('Disabled','disabled')]+[(l,k) for k,l in CATS.items()], 'posts':[(x.title(),x) for x in ('all','answered','unanswered','uncomfortable','replaced','postponed','unknown')], 'collection':[(x.title(),x) for x in ('all','remember','favorite')], 'skip':[('All actions','all'),('Uncomfortable','uncomfortable'),('Vote skip','vote_skip'),('Postpone','postpone'),('Vote keep','vote_keep'),('Undo','undo')] }[kind]
    async def pick_filter(j,f):await reload(j,f,query,0)
    async def filter_menu(j):
        fv=Panel(j,group_scope(name))
        fv.choices([(l,k,k==filter) for l,k in filters],pick_filter,columns=3 if len(filters)>8 else 2)
        if kind=='posts':
            async def categories(k):
                cv=Panel(k,group_scope(name));cv.choices([(l,c,c==filter) for c,l in CATS.items()],pick_filter,columns=2);cv.nav(filter_menu);await display(k,'**Filter by category**',cv)
            fv.button('Category',categories,3)
        fv.nav(lambda k:reload(k));await display(j,'**Filter results**\nCurrent: '+CATS.get(filter,filter.title()),fv)
    v.button('Filter',filter_menu,2)
    async def search(j):
        async def submit(k,vals):await reload(k,filter,vals[0],0)
        await j.response.send_modal(Entry(j,'Search',[(('Words, #post number or pool:ID' if kind=='posts' else 'Question words or ID'),query,False,False)],submit))
    async def prev(j):await reload(j,filter,query,index-1)
    async def nxt(j):await reload(j,filter,query,index+1)
    v.button('Previous',prev,2,disabled=index==0);v.button('Next',nxt,2,disabled=index+1>=pages);v.button('Search',search,2,discord.ButtonStyle.primary)
    if kind=='skip':
        # Participant search uses original validated query dialog; no broadening of sharing.
        async def by_person(j):
            pv=Panel(j)
            opts=[('Everyone','all', '',False)]+[(str(j.guild.get_member(x) or x),str(x),'',False) for x in B.PEOPLE]
            async def picked(k,val):await browse(k,name,kind,filter,query,0,action,None if val=='all' else val)
            pv.choices([(l,k,False) for l,k,_,_ in opts],picked);pv.nav(lambda k:reload(k));await display(j,'**Filter skip logs by person**',pv)
        v.button('By person',by_person,3)
    if action=='recycle':
        async def bulk(j):await prompt(j,name,'recycle')
        v.button('Bulk recycle',bulk,3)
        async def all_recycle(j):await confirm(j,name,'recycle',['ALL','CONFIRM'],'Permanently clear all posted question records, associated saved references and tracked history? Bot messages will be queued for deletion.')
        v.button('Recycle all',all_recycle,3)
    v.nav(parent or (lambda j:personal_area(j,'saved' if name=='Collections' else 'questions')) if name in PERSONAL_GROUPS else parent or (lambda j:section(j,name)));body='\n'.join(f'**{core.post_number(B.s,r[3]) if kind=="posts" else n+1}.** {trim(r[1],250)}\n  {r[2]}' for n,r in enumerate(chunk)) or 'No matching questions.'
    hint='\nUse the matching numbered Save or Favorite button.' if shortcuts and rows else '\nTap Remove to remove a saved item.' if own_collection else ''
    if kind=='posts' and action=='revisit' and not B.s.get('answer_recovery',{}).get(str(i.user.id)):
        hint+='\nAutomatic answers are not active. Contact the bot owner directly.'
    if recovery:hint+='\n'+recovery
    if kind=='collection' and target:
        if not i.response.is_done():await i.response.defer(thinking=False)
        hint+='\nCollection: '+await member_label(i,target)
    await display(i,f'**{heading(GROUPS[name])}** · {CATS.get(filter,filter.title())}\n{len(rows)} results · Page {index+1}/{pages}'+(' · Newest first' if kind=='posts' else '')+'\n'+(f'Search: {trim(query,80)}\n' if query else '')+(f'Participant: <@{target}>\n' if kind=='skip' and target else '')+'\n'+body+hint+('\n\n'+notice if notice else ''),v)

def is_saved(i,pid,kind,reply=None):
    return f'{kind}:{pid}:{reply or ""}' in B.s['collections'].get(str(i.user.id),{})

async def collection_change(i,pid,kind,refresh,reply=None,remove=False):
    # Acknowledge before any database or Discord permission checks.
    if not i.response.is_done():await i.response.defer(thinking=False)
    try:notice=await B.save_collection_item(i,pid,kind,reply,remove)
    except ValueError as e:notice='⚠ '+str(e)
    await refresh(i,notice)

async def quick_save_public(i,pid,kind):
    # Public labels cannot differ by viewer; toggle storage and show a fresh private control.
    await i.response.defer(ephemeral=True,thinking=True)
    async with ENTRY_LOCKS.setdefault(panel_key(i),asyncio.Lock()):
        try:notice=await B.save_collection_item(i,pid,kind,remove=None,active_only=True)
        except ValueError as e:notice='⚠ '+str(e)
        text,v=quick_collection_panel(i,pid,notice,active_only=True)
        await finish_fresh_panel(i,text,v)

def quick_collection_panel(i,pid,notice='',active_only=False):
    p=B.s['posts'].get(pid);v=Panel(i,'personal')
    if not p or not B.participant(i) or not visible(i,p):
        v.nav(row=0);return 'Question unavailable.',v
    if active_only and core.question_closed(B.s,pid):
        v.nav(row=0);return 'This question is closed.',v
    # Keep the same two controls (and custom IDs) while toggling; replacing a view
    # on every press drops fast repeat clicks that still reference the old view.
    toggles={}
    def collection_text(j,msg=''):
        return '**Save & Favorite**\n'+trim(p['question'],500)+'\n'+('🔖 Saved' if is_saved(j,pid,'remember') else 'Not saved')+' · '+('⭐ Favorited' if is_saved(j,pid,'favorite') else 'Not favorited')+('\n\n'+msg if msg else '')
    def update_controls(j):
        for kind,label,remove_label in [('remember','Save','Unsave'),('favorite','Favorite','Unfavorite')]:
            saved=is_saved(j,pid,kind);item=toggles[kind]
            item.label=remove_label if saved else label
            item.style=discord.ButtonStyle.danger if saved else (discord.ButtonStyle.primary if kind=='remember' else discord.ButtonStyle.success)
            item.disabled=active_only and core.question_closed(B.s,pid)
    async def reload(j,msg=''):
        current=active_panel(j)
        if current and current[1] is v:
            update_controls(j);await display(j,collection_text(j,msg),v,deferred=j.response.is_done())
        else:
            text,view=quick_collection_panel(j,pid,msg,active_only=active_only);await display(j,text,view,deferred=j.response.is_done())
    for kind,label,remove_label in [('remember','Save','Unsave'),('favorite','Favorite','Unfavorite')]:
        async def change(j,kind=kind):
            if not j.response.is_done():await j.response.defer(thinking=False)
            async with ENTRY_LOCKS.setdefault(panel_key(j),asyncio.Lock()):
                current=active_panel(j)
                # Never replace a newer, unrelated panel with a delayed toggle.
                if current and current[1] is not v:return
                try:msg=await B.save_collection_item(j,pid,kind,remove=None,active_only=active_only)
                except ValueError as e:msg='⚠ '+str(e)
                update_controls(j);await display(j,collection_text(j,msg),v,deferred=True)
        v.button(label,change,0);toggles[kind]=v.children[-1]
    update_controls(i)
    async def saved_list(j):await browse(j,'Collections','collection','remember',action='collection',parent=reload)
    async def favorites(j):await browse(j,'Collections','collection','favorite',action='collection',parent=reload)
    async def my_answers(j):await personal_answer_detail(j,pid,reload)
    v.button('My Answers',my_answers,1);v.button('Saved Items',saved_list,2);v.button('My Favorites',favorites,2)
    v.nav(row=3)
    return collection_text(i,notice),v

async def detail(i,name,kind,row,filter='all',query='',index=0,action='browse',target=None,public=False,parent=None,back_override=None):
    if not permitted(i,action):return await panel_error(i,'Permission denied.')
    key,text,status,r=row;v=Panel(i,group_scope(name))
    async def back(j):
        if back_override:await back_override(j)
        else:await browse(j,name,kind,filter,query,index,action,target,parent)
    def act(label,a,vals,rr,confirmation=None):
        if not permitted(i,a):return
        async def cb(j):
            if confirmation:await confirm(j,name,a,vals,confirmation,back)
            else:await run(j,name,a,vals)
        v.button(label,cb,rr)
    body=f'**{text}**\n{status}'
    if kind=='pool':
        body+=f" · #{r['id']} · {CATS[r['category']]}"
        if any(q['id']==r['id'] for q in core.available(B.s)):act('Post now','specific',[key],0,'Post this question now?')
        if permitted(i,'edit'):
            async def edit(j):await question_form(j,name,'edit',r)
            v.button('Edit',edit,0)
        if permitted(i,'recycle') and key in core.reset_candidates(B.s)[0]:
            async def reset(j):await reset_confirm(j,{key},back)
            v.button('Reset Question',reset,1)
        act('Disable' if r['enabled'] else 'Enable','toggle',[key,'disable' if r['enabled'] else 'enable','CONFIRM'],1,'Change question availability?')
        act('Delete','toggle',[key,'delete','CONFIRM'],1,'Permanently delete this question from the pool?')
    elif kind=='posts':
        body+='\n'+B.link(r)+'\nUse the question channel to answer the latest question. Reply to the original message in direct-reply mode.'
        v.add_item(discord.ui.Button(label='Open question / reply',url=B.link(r),row=0))
        async def toggle_item(j,kind,remove):
            async def refresh(k,notice):
                text,view=quick_collection_panel(k,key,notice);await display(k,text,view,deferred=True)
            await collection_change(j,key,kind,refresh,remove=remove)
        if permitted(i,'bookmark'):
            favorited=is_saved(i,key,'favorite');saved=is_saved(i,key,'remember')
            async def favorite(j):await toggle_item(j,'favorite',None)
            async def save(j):await toggle_item(j,'remember',None)
            v.button('Unfavorite' if favorited else 'Favorite',favorite,1)
            v.button('Unsave' if saved else 'Save',save,1)
        async def view_answers(j):await personal_answer_detail(j,key,back)
        v.button('My Answers',view_answers,2)
        if not core.question_closed(B.s,key):act('Undo vote','clear_decline',[key],2)
    elif kind=='collection':
        v.add_item(discord.ui.Button(label='Open saved message',url=B.link(r['reply_record'] or r),row=0))
        if action!='owner_collection' and (not target or str(target)==str(i.user.id)):
            async def remove(j):
                async def refresh(k,notice):await browse(k,name,kind,filter,query,index,action,target,parent,notice=notice)
                await collection_change(j,r['post'],r['kind'],refresh,reply=r['reply'],remove=True)
            v.button('Remove',remove,1)
    elif kind=='skip':
        body+=f"\nPressed by <@{r['user']}>\n{r['at'][:19]} UTC · {'Replaced' if r['replacement'] else 'Not replaced'}"
        v.add_item(discord.ui.Button(label='Open original question',url=B.link({'channel':r['channel'],'message':r['post']}),row=0))
    v.nav(back);await open_panel(i,body,v) if public else await display(i,body,v)

async def open_reply_saver(i,pid):
    post=B.s['posts'].get(pid)
    if not B.participant(i) or not post or not visible(i,post):return await B.say(i,'Question unavailable.')
    async def back(j):
        text,v=quick_collection_panel(j,pid);await display(j,text,v)
    await answer_picker(i,'Collections',post,back,public=True)

async def answer_picker(i,name,post,back,index=0,notice='',public=False):
    post=B.s['posts'].get(str(post['message']))
    if not B.participant(i) or not post or not visible(i,post):return await panel_error(i,'Unavailable.')
    rows=[r for r in core.visible_replies(B.s,i.user.id,post['message']) if visible(i,r)];chunk,index,pages=cut_page(rows,index,3);v=Panel(i,'personal')
    for n,r in enumerate(chunk):
        v.add_item(discord.ui.Button(label=f'Open reply {index*3+n+1}',url=B.link(r),row=n))
        saved=is_saved(i,post['message'],'remember',r['message'])
        async def save(j,r=r,saved=saved):
            async def refresh(k,msg):await answer_picker(k,name,post,back,index,msg)
            await collection_change(j,post['message'],'remember',refresh,reply=r['message'],remove=saved)
        v.button('Remove Save' if saved else 'Save',save,n,discord.ButtonStyle.danger if saved else discord.ButtonStyle.success)
    async def prev(j):await answer_picker(j,name,post,back,index-1)
    async def nxt(j):await answer_picker(j,name,post,back,index+1)
    v.button('Previous',prev,3,disabled=index==0);v.button('Next',nxt,3,disabled=index+1>=pages);v.nav(back)
    lines='\n'.join(f'{index*3+n+1}. <@{r["user"]}> '+('· 🔖 Saved' if is_saved(i,post['message'],'remember',r['message']) else '') for n,r in enumerate(chunk))
    hint='No permitted replies yet. Reply tracking and sharing must be enabled.' if not rows else 'Tap Save beside the reply you want.'
    text=f'**Save a Reply**\n{trim(post["question"],500)}\nPage {index+1}/{pages} · {len(rows)} reply links\n'+lines+'\n'+hint+('\n\n'+notice if notice else '')
    if public:await open_panel(i,text,v)
    else:await display(i,text,v,deferred=i.response.is_done())

async def personal_home(i,pid,public=False):
    # Public question interaction must create an ephemeral response, never edit the question.
    if not B.participant(i):return await B.say(i,'Only the two participants can open My Menu.') if public else await panel_error(i,'Only the two participants can open My Menu.')
    if public and pid in B.s['posts'] and core.question_closed(B.s,pid):return await B.say(i,'This question is closed.')
    r=next((r for r in core.revisit(B.s,i.user.id) if r['message']==pid),None)
    if not r or not visible(i,r):return await B.say(i,'Question history is unavailable.') if public else await panel_error(i,'Question history is unavailable.')
    v=Panel(i,'personal')
    async def back(j):await personal_home(j,pid)
    async def current(j):await daily(j,pid,public=False)
    v.button('This question',current,0,discord.ButtonStyle.primary)
    personal_buttons(i,v,row=1,back=back)
    v.nav(row=4)
    body='**🩷My Menu💙**\nOpen this question or choose a personal section.\n**Current question:** '+trim(r['question'],500)
    if not B.s['consent'].get(str(i.user.id)):
        body+='\nAutomatic answers are not active. Contact the bot owner directly.'
    if public:await open_fresh_panel(i,body,v)
    else:await display(i,body,v)

async def daily(i,pid,public=True):
    if not B.participant(i):return await B.say(i,'Only the two participants can open question tools.') if public else await panel_error(i,'Only the two participants can open question tools.')
    r=next((r for r in core.revisit(B.s,i.user.id) if r['message']==pid),None)
    if not r or not visible(i,r):return await B.say(i,'Question history is unavailable.') if public else await panel_error(i,'Question history is unavailable.')
    async def back(j):await personal_home(j,pid)
    await detail(i,'Our Answers','posts',(pid,r['question'],', '.join(r['flags']),r),action='revisit',public=public,back_override=back)

async def balance(i,draft):
    if not permitted(i,'balance'):return await panel_error(i,'Permission denied.')
    v=Panel(i)
    async def cat(j,c):
        vv=Panel(j)
        async def picked(k,w):await balance(k,{**draft,c:int(w)})
        vv.choices([(str(n)+(' Off' if n==0 else ' Default' if n==5 else ''),str(n),draft[c]==n) for n in range(11)],picked,columns=3)
        vv.nav(lambda k:balance(k,draft));await display(j,f'**{CATS[c]}**\nSelect a weight from 0 to 10.',vv)
    v.choices([(f'{l} ({draft[k]})',k,False) for k,l in zip(CATS,('Basics','Habits','Experiences','Emotions','Trust','Romance','Intimacy','Future'))],cat,columns=3)
    async def reset(j):await balance(j,dict(core.DEFAULT_WEIGHTS))
    async def save(j):await run(j,'Settings','balance',[','.join(str(draft[c]) for c in core.CATEGORIES)])
    v.button('Save',save,3,disabled=not any(draft.values()));v.button('Restore defaults',reset,3);v.nav(lambda j:section(j,'Settings'))
    await display(i,'**Question balance**\n0 = off · 5 = default · 10 = more often\n'+'\n'.join(f'{CATS[k]}: **{draft[k]}**' for k in CATS),v)

async def settings_picker(i,a,draft=None):
    if not permitted(i,a):return await panel_error(i,'Permission denied.')
    cfg=B.s['settings'];v=Panel(i);name='Settings'
    if a=='channels':
        draft=dict(draft or {k:cfg[k] for k in ('channel','notify','log_channel')})
        async def choose(j,k):
            vv=Panel(j);sel=discord.ui.ChannelSelect(channel_types=[discord.ChannelType.text],placeholder='Choose text channel',min_values=1,max_values=1,row=0)
            async def cb(x):await settings_picker(x,a,{**draft,k:sel.values[0].id})
            sel.callback=cb;vv.add_item(sel)
            if k!='channel':
                async def clear(x):await settings_picker(x,a,{**draft,k:0})
                vv.button('Clear',clear,1)
            vv.nav(lambda x:settings_picker(x,a,draft));await display(j,'**Choose channel**',vv)
        v.choices([(l,k,False) for l,k in [('Question channel','channel'),('Notification channel','notify'),('Log channel','log_channel')]],choose,columns=2)
        async def save(j):await run(j,name,a,[str(draft[k]) for k in ('channel','notify','log_channel')])
        v.button('Save channels',save,2,disabled=not draft['channel']);body='\n'.join(f'{k}: <#{val}>' if val else f'{k}: Not set' for k,val in draft.items())
    elif a=='mentions':
        draft=dict(draft or {'users':list(cfg['users']),'roles':list(cfg['roles'])})
        user=discord.ui.UserSelect(placeholder='Select participant(s) to ping',min_values=0,max_values=2,row=0)
        async def users(j):
            values=[x.id for x in user.values]
            if not set(values)<=B.PEOPLE:return await panel_error(j,'Only the two participants may be selected.')
            await settings_picker(j,a,{**draft,'users':values})
        user.callback=users;v.add_item(user)
        role=discord.ui.RoleSelect(placeholder='Select roles to ping',min_values=0,max_values=10,row=1)
        async def roles(j):await settings_picker(j,a,{**draft,'roles':[x.id for x in role.values]})
        role.callback=roles;v.add_item(role)
        async def save(j):await run(j,name,a,[','.join(map(str,draft[k])) for k in ('users','roles')])
        async def clear(j):await settings_picker(j,a,{'users':[],'roles':[]})
        v.button('Save mentions',save,2);v.button('No pings',clear,2);body='Users: '+(' '.join(f'<@{x}>' for x in draft['users']) or 'None')+'\nRoles: '+(' '.join(f'<@&{x}>' for x in draft['roles']) or 'None')
        async def test_pings(j):await run(j,name,'test_mentions',[])
        if permitted(i,'test_mentions'):v.button('Test Saved Pings',test_pings,3,getattr(discord.ButtonStyle,'success',discord.ButtonStyle.primary))
        body+='\nTest Saved Pings sends real notifications using saved targets. Normal Test Post is silent.'
        ch=B.client.get_channel(int(cfg['channel'])) if cfg['channel'] else None
        if ch:
            warnings=presentation.role_ping_warnings(ch,draft['roles'])
            if warnings:body+='\n'+'\n'.join(warnings)
    else:
        if i.user.id!=B.OWNER:return await panel_error(i,'Only the owner can manage permissions.')
        draft=draft or {}
        if not draft.get('key'):
            for n,(cls,prefix,label) in enumerate([(discord.ui.UserSelect,'u','Select user'),(discord.ui.RoleSelect,'r','Select role')]):
                item=cls(placeholder=label,min_values=1,max_values=1,row=n)
                async def pick(j,item=item,prefix=prefix):
                    key=f'{prefix}:{item.values[0].id}';await settings_picker(j,a,{'key':key,'perms':list(B.s['grants'].get(key,[]))})
                item.callback=pick;v.add_item(item)
            body='Choose a user or role to manage.'
        else:
            perms=[p for p in core.PERMISSIONS if p!='permissions'];cur=draft['perms'];all_on='all' in cur
            async def pick(j,vals):await settings_picker(j,a,{**draft,'perms':vals})
            v.select('Select allowed features',[(p.replace('_',' ').title(),p,'',all_on or p in cur) for p in perms],pick,multi=True)
            async def save(j):await run(j,name,a,[draft['key'],','.join(cur) if cur else 'none'])
            async def all_(j):await settings_picker(j,a,{**draft,'perms':['all']})
            async def none(j):await settings_picker(j,a,{**draft,'perms':[]})
            v.button('Save',save,1);v.button('All',all_,1);v.button('None',none,1);body=f"Target: {draft['key']}\nAllowed: {', '.join(cur) or 'None'}"
    v.nav(lambda j:section(j,name));await display(i,f'**{a.title()}**\n{body}\nChanges apply only after Save.',v)

async def appearance(i,draft,notice="",deferred=False):
    if not permitted(i,'appearance'):return await panel_error(i,'Permission denied.')
    draft={**draft,**presentation.settings(draft)};v=Panel(i)
    colors=[('Blue','3478F6'),('Dark blue','174A91'),('Aqua','00FFFF'),('Purple','8055A5'),('Pink','EC4899'),('Red','EF4444'),('Green','22C55E'),('Orange','F59E0B'),('White','FFFFFF'),('Black','000000')]
    async def color_menu(j):
        vv=Panel(j)
        async def color(k,value):await appearance(k,{**draft,'color':value})
        vv.choices([(l,k,draft['color'].lower()==k.lower()) for l,k in colors],color,columns=3)
        vv.nav(lambda k:appearance(k,draft));await display(j,'**Preset embed colors**',vv)
    v.button('Preset colors',color_menu,0)
    async def custom(j):
        async def submit(k,vals):await appearance(k,{**draft,'title':vals[0],'color':vals[1].lstrip('#')})
        await j.response.send_modal(Entry(j,'Title and color',[('Title (blank hides it)',draft['title'],False,False),('Hex embed color',draft['color'],False,True)],submit))
    v.button('Edit title / color',custom,0)
    async def style(j,value):await appearance(j,{**draft,'mode':value})
    v.choices([('Embed','embed',draft['mode']=='embed'),('Plain text','text',draft['mode']=='text')],style,1)
    async def layout(j):
        async def submit(k,vals):await appearance(k,{**draft,'question_template':vals[0],'footer':vals[1]})
        await j.response.send_modal(Entry(j,'Question layout',[('Body (include {question} once)',draft['question_template'],True,True),('Footer (optional)',draft['footer'],False,False)],submit))
    async def text_options(j):
        vv=Panel(j)
        async def bold(k,value):await appearance(k,{**draft,'text_title_bold':value})
        async def spacing(k,value):await appearance(k,{**draft,'text_spacing':value})
        vv.choices([('Normal title',False,not draft['text_title_bold']),('Bold title',True,draft['text_title_bold'])],bold,0)
        vv.choices([('Compact lines','compact',draft['text_spacing']=='compact'),('Blank lines','spaced',draft['text_spacing']=='spaced')],spacing,1)
        vv.nav(lambda k:appearance(k,draft));await display(j,'**Plain-text formatting**\nApplies only to plain-text posts.',vv)
    v.button('Edit body / footer',layout,2);v.button('Text formatting',text_options,2)
    async def save(j):await run(j,'Settings','appearance',presentation.values(draft))
    async def test(j):await run(j,'Settings','test',presentation.values(draft))
    async def reset(j):await appearance(j,{**draft,**presentation.DEFAULTS,'title':'🩷Question of the Day💙','color':'3478F6','mode':'embed'})
    v.button('Save',save,3)
    if permitted(i,'test'):v.button('Test draft',test,3)
    v.button('Restore default',reset,3)
    v.nav(lambda j:section(j,'Settings'))
    await display(i,f"**Appearance**\nFormat: **{draft['mode']}** · Color: #{trim(draft['color'],16)} (embed only)\nTitle: {trim(draft['title'],100) or 'Hidden'}\nBody: {trim(draft['question_template'],300)}\nFooter: {trim(draft['footer'],100) or 'None'}\nText title: {'Bold' if draft['text_title_bold'] else 'Normal'} · Spacing: {draft['text_spacing']}\n\nSave applies changes to future posts. Test draft sends a full sample to the question channel without saving or pinging anyone."+("\n\n"+notice if notice else ""),v,deferred=deferred)

async def timing(i,draft):
    if not permitted(i,'timing'):return await panel_error(i,'Permission denied.')
    v=Panel(i)
    async def options(j,key):
        vv=Panel(j)
        choices={'days':[(f'{n} days',n) for n in (15,30,60,90,120,180,365)],'per_day':[(str(n),n) for n in range(1,11)],'time':[('12:01 AM (default)','00:01'),('8:00 AM','08:00'),('12:00 PM','12:00'),('6:00 PM','18:00'),('8:00 PM','20:00'),('10:00 PM','22:00')]}[key]
        async def pick(k,value):await timing(k,{**draft,key:value})
        vv.choices([(l,k,draft[key]==k) for l,k in choices],pick,columns=3 if len(choices)>8 else 2)
        vv.nav(lambda k:timing(k,draft));await display(j,'**'+{'days':'Default duration','per_day':'Questions per day','time':'Posting time'}[key]+'**',vv)
    for label,key in [('Default duration','days'),('Questions per day','per_day'),('Posting time','time')]:
        async def cb(j,key=key):await options(j,key)
        v.button(label,cb,0 if key!='time' else 1)
    async def custom(j):
        async def submit(k,vals):await timing(k,{**draft,'time':vals[0],'zone':vals[1],'days':int(vals[2]) if vals[2].isdigit() else vals[2]})
        await j.response.send_modal(Entry(j,'Custom schedule',[('Posting time (HH:MM)',draft['time'],False,True),('Time zone',draft['zone'],False,True),('Default duration (days)',draft['days'],False,True)],submit))
    async def save(j):await run(j,'Schedule','timing',[str(draft[k]) for k in ('time','zone','days','per_day')])
    v.button('Custom',custom,2);v.button('Save schedule',save,2);v.nav(lambda j:section(j,'Schedule'))
    await display(i,f"**Posting schedule**\nTime: {draft['time']} ({draft['zone']})\nDefault days: {draft['days']}\nQuestions per day: {draft['per_day']}\nChanges apply after Save.",v)

async def activity(i,query='',index=0):
    if not permitted(i,'logs'):return await panel_error(i,'Permission denied.')
    rows=[r for r in reversed(B.s['logs']) if query.casefold() in (str(r)+' '+presentation.format_event(r)).casefold()];chunk,index,pages=cut_page(rows,index,3);v=Panel(i)
    async def prev(j):await activity(j,query,index-1)
    async def nxt(j):await activity(j,query,index+1)
    async def search(j):
        async def submit(k,vals):await activity(k,vals[0],0)
        await j.response.send_modal(Entry(j,'Search activity',[('Action or user',query,False,False)],submit))
    async def export(j):await run(j,'Settings','logs',[])
    v.button('Previous',prev,0,disabled=index==0);v.button('Next',nxt,0,disabled=index+1>=pages);v.button('Search',search,0);v.button('Export',export,1);v.nav(lambda j:section(j,'Settings'))
    lines=[]
    for n,r in enumerate(chunk,1):
        lines.append(f'{n}. '+presentation.format_event(r,limit=480))
        async def open_(j,r=r):
            if not permitted(j,'logs'):return await panel_error(j,'Permission denied.')
            vv=Panel(j,'owner');vv.nav(lambda k:activity(k,query,index));await display(j,presentation.format_event(r,limit=1800),vv)
        v.button(f'Open {n}',open_,2)
    await display(i,f'**Management activity**\n{len(rows)} results · Page {index+1}/{pages}\n'+'\n\n'.join(lines or ['No activity found.']),v)
