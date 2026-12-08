"""Actual question view class and refresh/interaction functions, with local Discord doubles."""
from __future__ import annotations
import ast, asyncio, logging, tempfile, types, unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock
from copy import deepcopy
import core, presentation
from test_core import send, NOW
ROOT=Path(__file__).resolve().parents[1]
PEOPLE={9,10}
class Button:
    def __init__(self,**kw):self.__dict__.update(kw);self.disabled=False
    def to_dict(self):return dict(custom_id=self.custom_id,label=self.label,style=self.style,disabled=self.disabled)
def button(**kw):
    def deco(fn):fn.button_kwargs=kw;return fn
    return deco
class View:
    def __init__(self,**kw):
        self.children=[]
        for name,fn in type(self).__dict__.items():
            if hasattr(fn,'button_kwargs'):
                item=Button(**fn.button_kwargs);item.callback=getattr(self,name);setattr(self,name,item);self.children.append(item)
    def remove_item(self,item):self.children.remove(item)
    def to_components(self):return [{'components':[x.to_dict() for x in self.children if getattr(x,'row',0)==r]} for r in sorted({getattr(x,'row',0) for x in self.children})]
class NotFound(Exception):pass
class Forbidden(Exception):pass
fake=types.SimpleNamespace(ui=types.SimpleNamespace(View=View,button=button,Button=Button),ButtonStyle=types.SimpleNamespace(primary=1,secondary=2,success=3,danger=4),NotFound=NotFound,Forbidden=Forbidden)
def env_for(s):
    src=ast.parse((ROOT/'bot.py').read_text());names={'DeclineView','LegacyKeepView','question_view','component_signature','refresh_question_view','queue_vote_refreshes','desired_button_signature','queue_startup_refreshes','next_button_refresh'}
    code=ast.Module(body=[ast.ImportFrom(module='__future__',names=[ast.alias(name='annotations')],level=0)]+[x for x in src.body if getattr(x,'name',None) in names],type_ignores=[]);ast.fix_missing_locations(code)
    e=dict(now=lambda:NOW,timedelta=timedelta,BUTTON_RETRY_SECONDS=30,discord=fake,PEOPLE=PEOPLE,core=core,s=s,asyncio=asyncio,logging=logging,client=types.SimpleNamespace(user=types.SimpleNamespace(id=99)),view_refresh_queue={},no_mentions=object(),lock=asyncio.Lock(),persist=AsyncMock(),participant=lambda i:i.user.id in PEOPLE,UndoDecline=lambda *args:None,mobile=types.SimpleNamespace(finish_external=AsyncMock(),home_view=lambda *args:None),post_replacement=AsyncMock(),notify=AsyncMock())
    exec(compile(code,str(ROOT/'bot.py'),'exec'),e);return e
def rows(view):return [types.SimpleNamespace(to_dict=lambda row=row:row) for row in view.to_components()]
def message(view):return types.SimpleNamespace(id=1,channel=types.SimpleNamespace(id=123),author=types.SimpleNamespace(id=99),components=rows(view),edit=AsyncMock())
class Views(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s=core.fresh();send(self.s,False);self.p=self.s['posts']['1'];self.p['skip_mode']='vote';self.e=env_for(self.s)
    def view(self):return self.e['question_view'](self.p)
    def test_colors_and_no_keep_in_any_mode(self):
        for mode in core.SKIP_MODES:
            v=self.e['DeclineView'](mode);b={x.label:x for x in v.children}
            self.assertEqual(b['🩷My Menu💙'].style,1);self.assertEqual(b['Uncomfortable to Answer (0/%s)'%(1 if mode=='one' else 2)].style,4);self.assertEqual(b['Postpone Question (0/%s)'%(1 if mode=='one' else 2)].style,2);self.assertNotIn('Keep Question',b)
            self.assertEqual(len(v.children),6 if mode=='vote' else 5)
            if mode=='vote':self.assertEqual(b['Vote Skip (0/2)'].style,3)
            self.assertLessEqual(max(len(r['components']) for r in v.to_components()),3)
    def test_counts_and_duplicate_votes(self):
        self.assertEqual(self.view().vote_skip.label,'Vote Skip (0/2)')
        self.assertEqual(core.request_replacement(self.s,1,9,123,PEOPLE,'skip'),'waiting')
        self.assertEqual(self.view().vote_skip.label,'Vote Skip (1/2)')
        core.request_replacement(self.s,1,9,123,PEOPLE,'skip');self.assertEqual(self.view().vote_skip.label,'Vote Skip (1/2)')
        self.assertEqual(core.request_replacement(self.s,1,10,123,PEOPLE,'skip'),'queued');v=self.view();self.assertEqual(v.vote_skip.label,'Vote Skip (2/2)');self.assertFalse(v.vote_skip.disabled);self.assertFalse(v.postpone_button.disabled);self.assertFalse(v.personal_button.disabled);self.p['replaced_by']='2';self.assertTrue(self.view().vote_skip.disabled)
    def test_undo_and_uncomfortable(self):
        core.request_replacement(self.s,1,9,123,PEOPLE,'uncomfortable');self.assertEqual(self.view().vote_skip.label,'Vote Skip (1/2)')
        core.undo_skip(self.s,1,9);self.assertEqual(self.view().vote_skip.label,'Vote Skip (0/2)')
    def test_legacy_keep_and_nonparticipant_excluded(self):
        self.p['skip_votes']={'9':'keep','10':'skip','77':'skip'};self.assertEqual(self.view().vote_skip.label,'Vote Skip (1/2)')
    def test_postpone_does_not_fabricate_votes(self):
        self.p['replaced_by']='2';v=self.view();self.assertEqual(v.vote_skip.label,'Vote Skip (0/2)');self.assertTrue(v.vote_skip.disabled)
    def test_preview_matches_and_noop(self):
        v=self.e['DeclineView']('vote',preview=True);real=self.view();self.assertEqual([(x.label,x.style) for x in v.children],[(x.label,x.style) for x in real.children]);self.assertTrue(all(x.custom_id.startswith('gtk:preview:') for x in v.children))
    async def test_refresh_edits_only_public_components(self):
        m=message(self.view());core.request_replacement(self.s,1,9,123,PEOPLE,'skip');self.assertTrue(await self.e['refresh_question_view']('1',m));kw=m.edit.call_args.kwargs
        self.assertEqual(set(kw),{'view','allowed_mentions'});self.assertEqual(kw['view'].vote_skip.label,'Vote Skip (1/2)')
        m.components=rows(kw['view']);m.edit.reset_mock();self.assertTrue(await self.e['refresh_question_view']('1',m));m.edit.assert_not_called()
    async def test_actual_vote_handler_updates_and_queues_once(self):
        m=message(self.view());v=self.view()
        for uid in (9,9,9,10):
            i=types.SimpleNamespace(message=m,user=types.SimpleNamespace(id=uid),channel_id=123)
            await v.handle_locked(i,'skip',None)
        self.assertEqual(m.edit.call_args.kwargs['view'].vote_skip.label,'Vote Skip (2/2)');self.e['post_replacement'].assert_not_awaited();self.assertEqual(core.next_replacement(self.s),'1')
        self.assertEqual(len(self.s['skip_events']),4)
    async def test_old_keep_button_only_refreshes(self):
        m=message(self.view());m.components=[];i=types.SimpleNamespace(message=m,user=types.SimpleNamespace(id=9),response=types.SimpleNamespace(defer=AsyncMock()));v=self.e['LegacyKeepView']();await v.old_keep.callback(i,None);self.assertEqual(core.skip_vote_count(self.p,PEOPLE),0);self.assertEqual(len(self.s['skip_events']),0);m.edit.assert_awaited_once()
    async def test_refresh_retries_transient_failure_and_checks_author(self):
        m=message(self.view());m.components=[];m.edit.side_effect=RuntimeError('network');
        with self.assertLogs(level='ERROR'):self.assertFalse(await self.e['refresh_question_view']('1',m))
        self.assertIn('1',self.e['view_refresh_queue']);m.edit.side_effect=None;self.assertTrue(await self.e['refresh_question_view']('1',m));self.assertNotIn('1',self.e['view_refresh_queue'])
        m.author.id=42;m.edit.reset_mock();self.assertFalse(await self.e['refresh_question_view']('1',m));m.edit.assert_not_called()
    def test_restart_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            a=core.Store(d+'/state');send(a.state,False);a.state['posts']['1']['skip_mode']='vote';core.request_replacement(a.state,1,9,123,PEOPLE,'skip');a.save();a.close();b=core.Store(d+'/state');e=env_for(b.state);self.assertEqual(e['question_view'](b.state['posts']['1']).vote_skip.label,'Vote Skip (1/2)');b.close()
    def test_revoke_queue(self):
        core.request_replacement(self.s,1,9,123,PEOPLE,'skip');self.e['queue_vote_refreshes'](9);core.revoke(self.s,9);self.assertIn('1',self.e['view_refresh_queue']);self.assertEqual(self.view().vote_skip.label,'Vote Skip (0/2)')
class Title(unittest.TestCase):
    def test_heading_embed_only_and_legacy_recovery(self):
        p={**core.fresh()['settings'],'question':'Hello?','title':'## ❤️ Question of the Day 💙'};self.assertEqual(presentation.render(p)['embed']['title'],'❤️ Question of the Day 💙');self.assertTrue(presentation.render({**p,'mode':'text'})['content'].startswith('## '));m=types.SimpleNamespace(components=[],embeds=[types.SimpleNamespace(title=p['title'],description='Hello?',footer=None)]);self.assertTrue(presentation.matches(m,p))
