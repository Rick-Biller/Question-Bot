"""Shared Discord question presentation and management audit formatting."""
from __future__ import annotations
import re
from datetime import datetime, timezone

DEFAULTS={'question_template':'{question}','footer':'','text_title_bold':False,'text_spacing':'compact'}
SAMPLE="What's something you'd like us to learn about each other today?"
KEYS=('title','color','mode','question_template','footer','text_title_bold','text_spacing')

def settings(cfg):
    return {**DEFAULTS,**{k:cfg[k] for k in KEYS if k in cfg}}

def values(cfg):
    c=settings(cfg)
    return [c['title'],c['color'],c['mode'],c['question_template'],c['footer'],'yes' if c['text_title_bold'] else 'no',c['text_spacing']]

def parse(vals,previous):
    c=settings(previous)
    if len(vals) not in (3,7):raise ValueError('Invalid appearance settings')
    c.update(title=vals[0],color=vals[1].lstrip('#'),mode=vals[2])
    if len(vals)==7:
        if vals[5] not in ('yes','no'):raise ValueError('Invalid text title style')
        c.update(question_template=vals[3],footer=vals[4],text_title_bold=vals[5]=='yes',text_spacing=vals[6])
    if len(c['title'])>100 or not re.fullmatch('[0-9a-fA-F]{6}',c['color']) or c['mode'] not in ('embed','text'):raise ValueError('Use a title up to 100 characters and a six-digit hex color.')
    if c['question_template'].count('{question}')!=1 or len(c['question_template'])>900:raise ValueError('Question template must contain {question} exactly once and be at most 900 characters.')
    if len(c['footer'])>200 or c['text_spacing'] not in ('compact','spaced'):raise ValueError('Footer must be at most 200 characters; choose compact or spaced.')
    c['color']=c['color'].upper()
    return c

def render(p):
    c=settings(p);body=c['question_template'].replace('{question}',p['question']);title=c['title'];footer=c['footer']
    mentions=' '.join([f'<@{v}>' for v in p.get('users',[])]+[f'<@&{v}>' for v in p.get('roles',[])])
    if c['mode']=='embed':
        # Embed titles are already headings; Discord displays Markdown heading prefixes literally.
        title=re.sub(r'^\s*#{1,6}\s+', '', title).strip()
        if len(body)>4096 or len(mentions)>2000:raise ValueError('Question or mentions exceed Discord message limits.')
        return {'content':mentions or None,'embed':{'title':title or None,'description':body,'color':int(c['color'],16),'footer':footer}}
    if title and c['text_title_bold']:title=f'**{title}**'
    sep='\n\n' if c['text_spacing']=='spaced' else '\n'
    text=sep.join(x for x in (title,body,footer) if x)
    content=(mentions+'\n' if mentions else '')+text
    if len(content)>2000:raise ValueError('Plain text exceeds Discord message limit. Shorten the layout or mentions.')
    return {'content':content,'embed':None}

def matches(message,p):
    if any(str(getattr(c,'custom_id','')).startswith('gtk:preview:') for row in getattr(message,'components',[]) for c in getattr(row,'children',[])):return False
    result=render(p); e=result['embed']
    if e:
        # Accept a pre-v2.4 raw heading title for uncertain deliveries across an upgrade.
        titles={e['title'],p.get('title') or None}
        return any((x.title or None) in titles and x.description==e['description'] and (getattr(getattr(x,'footer',None),'text',None) or '')==e['footer'] for x in message.embeds)
    return not message.embeds and message.content==result['content']

LABELS={'appearance':'Appearance updated','channels':'Channels updated','mentions':'Mentions updated','balance':'Question balance updated','skip_mode':'Skip mode updated','timing':'Posting settings updated','start':'Schedule started','extend':'Schedule extended','pause':'Schedule paused','resume':'Schedule resumed','stop':'Schedule stopped','add':'Questions added','edit':'Question edited','toggle':'Question availability changed','recycle':'Questions reset to pool','qimport':'Questions imported','import question file':'Questions imported','grant':'Staff permissions updated','test':'Test post sent','test_mentions':'Mention test sent','random':'Manual question posted','specific':'Manual question posted','scheduled':'Daily question posted','replacement':'Replacement question posted','resolve':'Pending delivery resolved'}
FIELDS={'title':'Title','color':'Embed color','mode':'Message format','question_template':'Question template','footer':'Footer','text_title_bold':'Bold text title','text_spacing':'Text spacing','channel':'Question channel','notify':'Notification channel','log_channel':'Log channel','users':'Mention users','roles':'Mention roles','weights':'Category weights','skip_mode':'Skip mode','time':'Posting time','zone':'Time zone','days':'Default duration','per_day':'Questions per day','status':'Schedule status','remaining':'Remaining days','due':'Next posting date'}

def shown(key,val):
    if val is None or val=='':return 'None'
    if key in ('channel','notify','log_channel'):return f'<#{val}>' if val else 'Not set'
    if key in ('users','roles'):return ', '.join(f'<@{"&" if key=="roles" else ""}{x}>' for x in val) or 'None'
    if key=='color':return '#'+str(val)
    if isinstance(val,bool):return 'On' if val else 'Off'
    if isinstance(val,dict):return ', '.join(f'{k}: {v}' for k,v in val.items())
    return str(val).replace('\n',' ↵ ')

def diff(before,after):
    return [{'field':FIELDS.get(k,k),'before':shown(k,before.get(k)),'after':shown(k,after.get(k))} for k in after if k in FIELDS and before.get(k)!=after.get(k)]

def describe(action,before_cfg,cfg,before_schedule,schedule,extra=''):
    changes=diff(before_cfg,cfg)+diff(before_schedule,schedule)
    if action in ('appearance','channels','mentions','balance','skip_mode','timing','start','extend','pause','resume','stop') and not changes:return None
    return {'label':LABELS.get(action,action.replace('_',' ').capitalize()),'changes':changes,'detail':extra}

def format_event(event,limit=1800):
    title=event.get('label',LABELS.get(event.get('action'),str(event.get('action','Activity'))))
    actor=event.get('actor','system');actor=f'<@{actor}>' if str(actor).isdigit() else 'Bot / scheduler'
    try:stamp=f"<t:{int(datetime.fromisoformat(event['at']).timestamp())}:f>"
    except (KeyError,ValueError,TypeError):stamp=str(event.get('at','Unknown time'))
    lines=[f'**{title}**',f'By: {actor} · {stamp}']
    for c in event.get('changes',[]):lines.append(f"• {c['field']}: {c['before'][:180]} → {c['after'][:180]}")
    if event.get('detail'):lines.append(str(event['detail'])[:350])
    if len(lines)==2 and 'label' not in event:lines.append('Legacy event; change details were not recorded.')
    return '\n'.join(lines)[:limit]


def role_ping_warnings(ch,roles):
    """Check actual channel role permissions without changing them."""
    guild=getattr(ch,'guild',None)
    if guild is None:return []
    permissions=ch.permissions_for(guild.me)
    warnings=[]
    for rid in roles:
        role=guild.get_role(int(rid))
        if not role or int(rid)==guild.id:
            warnings.append(f'Role {rid} is unavailable or @everyone.')
        elif not role.mentionable and not permissions.mention_everyone:
            warnings.append(f'{role.name} cannot ping: enable role mentions or give the bot Mention All Roles in this channel.')
    return warnings


def progress_text(stats,state):
    total=sum(not q['deleted'] and q['enabled'] for q in state['questions'].values())
    explored=len({p['qid'] for p in state['posts'].values() if state['questions'].get(str(p['qid']),{}).get('enabled') and not state['questions'].get(str(p['qid']),{}).get('deleted')})
    pct=100*explored/max(total,1);filled=min(10,int(pct/10))
    bar='▰'*filled+'▱'*(10-filled)
    sc=state['schedule'];status=sc['status'].replace('_',' ').title()
    lines=['**📊 Your Progress**',f'**{bar}  {pct:.1f}%**',f'{explored} of {total} enabled questions explored', '',
           '**📅 Schedule**',f'{status} • {stats["remaining_days"]} days remaining','',
           '**💬 Your questions**',f'Posted: **{stats["posted"]}**  |  Available: **{stats["available"]}**',
           f'✅ Answered: **{stats["answered"]}**  |  ⏳ Unanswered: **{stats["unanswered"]}**']
    if stats['unknown']:lines.append(f'❔ Not tracked: **{stats["unknown"]}**')
    if 'both_answered' in stats:lines.append(f'🤝 Both answered: **{stats["both_answered"]}**')
    lines.extend(['', '**📌 Other activity**', f'🔄 Replaced: **{stats["replaced"]}**  |  🕒 Postponed: **{stats["postponed"]}**', f'🚩 Uncomfortable: **{stats["uncomfortable"]}**', f'⭐ Favorites: **{stats["favorites"]}**  |  🔖 Saved: **{stats["saved"]}**','', '-# Answer counts reflect opt-in reply tracking, not ordinary conversations.'])
    return '\n'.join(lines)
