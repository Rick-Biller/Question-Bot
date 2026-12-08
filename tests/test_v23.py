"""Renderer, real send function and audit regression tests; no network calls."""
import ast, asyncio, types, unittest
from pathlib import Path
from copy import deepcopy
from unittest.mock import AsyncMock
import core, presentation

ROOT=Path(__file__).resolve().parents[1]
class Embed:
    def __init__(self,**kwargs):self.__dict__.update(kwargs);self.footer=None
    def set_footer(self,text):self.footer=types.SimpleNamespace(text=text)
class SendTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        src=ast.parse((ROOT/'bot.py').read_text())
        funcs=[node for node in src.body if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name in ('send_payload','make_payload','execute')]
        self.state=core.fresh();self.cfg=self.state['settings'];self.cfg.update(channel=1,users=[9],roles=[11]);self.msg=types.SimpleNamespace(id=432,jump_url='https://discord.com/channels/1/1/432')
        self.ch=types.SimpleNamespace(id=1,send=AsyncMock(return_value=self.msg),is_nsfw=lambda:True)
        self.deny=object();self.fake=types.SimpleNamespace(AllowedMentions=lambda **kw:kw,Object=lambda **kw:kw,Embed=Embed)
        self.env={'asyncio':asyncio,'presentation':presentation,'discord':self.fake,'no_mentions':self.deny,'DeclineView':lambda mode,preview=False:(mode,preview),'s':self.state,'core':core,'now':lambda:__import__('datetime').datetime.now(__import__('datetime').timezone.utc),'deepcopy':deepcopy,'lock':asyncio.Lock(),'channel':AsyncMock(return_value=self.ch),'allowed':lambda i,p:True,'record':AsyncMock(),'persist':AsyncMock(),'mobile':types.SimpleNamespace(action_allowed=lambda *x:True,result=AsyncMock(),appearance=AsyncMock(),log_failure=lambda *x:None),'say':AsyncMock()}
        exec(compile(ast.Module(body=funcs,type_ignores=[]),str(ROOT/'bot.py'),'exec'),self.env)
        self.i=types.SimpleNamespace(user=types.SimpleNamespace(id=9),message=object(),response=types.SimpleNamespace(is_done=lambda:False,defer=AsyncMock()))
    async def test_plain_test_and_real_share_renderer(self):
        self.cfg.update(mode='text',footer='Good night',text_title_bold=True,text_spacing='spaced',question_template='Today:\n{question}',skip_mode='vote')
        p=self.env['make_payload']({'id':1,'question':presentation.SAMPLE,'category':'favorites','adult':False},self.ch,False)
        await self.env['send_payload'](self.ch,p);real=self.ch.send.call_args.kwargs
        await self.env['execute'](self.i,'test','post',[],nav='Settings');preview=self.ch.send.call_args.kwargs
        self.assertEqual(real['content'],preview['content']);self.assertTrue(preview['suppress_embeds']);self.assertNotIn('embed',preview);self.assertIs(preview['allowed_mentions'],self.deny);self.assertEqual(preview['view'],('vote',True));self.assertEqual(real['view'],('vote',False));self.assertIn('**🩷Question of the Day💙**\n\nToday:',preview['content'])
    async def test_embed_draft_preview_full_layout_no_mutation(self):
        snapshot=deepcopy(self.state);draft={**self.cfg,'title':'Our question','footer':'Goodnight','question_template':'**Question:** {question}','color':'00FFFF'}
        await self.env['execute'](self.i,'test','post',presentation.values(draft),nav='Settings');kw=self.ch.send.call_args.kwargs
        self.assertEqual(kw['content'],'<@9> <@&11>');self.assertEqual(kw['embed'].title,'Our question');self.assertEqual(kw['embed'].description,'**Question:** '+presentation.SAMPLE);self.assertEqual(kw['embed'].footer.text,'Goodnight');self.assertEqual(kw['embed'].color,0x00FFFF);self.assertEqual(self.state,snapshot);self.env['mobile'].appearance.assert_awaited_once();self.assertEqual(self.env['mobile'].appearance.call_args.args[1]['title'],'Our question')
    async def test_test_declines_without_channel_age_restriction(self):
        self.ch.is_nsfw=lambda:False
        await self.env['execute'](self.i,'test','post',[],nav='Settings');self.ch.send.assert_not_called();self.env['record'].assert_not_called()
    async def test_saved_plain_layout_and_audit(self):
        draft={**self.cfg,'mode':'text','footer':'Night','text_title_bold':True}
        await self.env['execute'](self.i,'appearance','appearance',presentation.values(draft),nav='Settings')
        self.assertEqual(self.cfg['mode'],'text');event=self.env['record'].call_args.args[2];self.assertEqual(event['label'],'Appearance updated');self.assertIn({'field':'Message format','before':'embed','after':'text'},event['changes'])
        self.env['record'].reset_mock();await self.env['execute'](self.i,'appearance','appearance',presentation.values(draft),nav='Settings');self.env['record'].assert_not_called()

class FormatTests(unittest.TestCase):
    def setUp(self):self.cfg=core.fresh()['settings']
    def test_legacy_settings_migrate(self):
        s=core.fresh();s['settings']['mode']='text'
        for k in presentation.DEFAULTS:s['settings'].pop(k)
        self.assertTrue(core.migrate(s));self.assertEqual(s['settings']['mode'],'text');self.assertEqual(s['settings']['footer'],'')
    def test_legacy_pending_matches(self):
        p={'title':'Old','question':'Question?','color':'3478F6','mode':'text','users':[],'roles':[]}
        m=types.SimpleNamespace(content='Old\nQuestion?',embeds=[],components=[]);self.assertTrue(presentation.matches(m,p))
    def test_preview_excluded_from_reconciliation(self):
        p={**self.cfg,'question':presentation.SAMPLE,'mode':'text'};m=types.SimpleNamespace(content=presentation.render(p)['content'],embeds=[],components=[types.SimpleNamespace(children=[types.SimpleNamespace(custom_id='gtk:preview:abc')])]);self.assertFalse(presentation.matches(m,p))
    def test_embed_reconcile_template_footer(self):
        p={**self.cfg,'question':'Question?','footer':'Footer','question_template':'**{question}**'};e=Embed(title=p['title'],description='**Question?**');e.set_footer('Footer');m=types.SimpleNamespace(embeds=[e],components=[]);self.assertTrue(presentation.matches(m,p));e.set_footer('Other');self.assertFalse(presentation.matches(m,p))
    def test_bad_template_or_color(self):
        for updates in ({'question_template':'No question'},{'question_template':'{question}{question}'},{'color':'BAD'},{'footer':'x'*201}):
            with self.assertRaises(ValueError):presentation.parse(presentation.values({**self.cfg,**updates}),self.cfg)
    def test_text_limits_and_hidden_title(self):
        p={**self.cfg,'title':'','question':'A question','mode':'text'};self.assertEqual(presentation.render(p)['content'],'A question')
        with self.assertRaises(ValueError):presentation.render({**p,'question':'x'*2001})
    def test_audit_legacy_and_current(self):
        s=core.fresh();core.log(s,9,'appearance');self.assertIn('Legacy event',presentation.format_event(s['logs'][-1]));before=deepcopy(self.cfg);self.cfg['mode']='text';event=presentation.describe('appearance',before,self.cfg,{},{});core.log(s,9,'appearance',event);text=presentation.format_event(s['logs'][-1]);self.assertIn('<@9>',text);self.assertIn('embed → text',text);self.assertIn('<t:',text)
    def test_noop_and_channel_mentions(self):
        self.assertIsNone(presentation.describe('appearance',self.cfg,self.cfg,{},{}));new={**self.cfg,'channel':123};self.assertEqual(presentation.diff(self.cfg,new),[{'field':'Question channel','before':'Not set','after':'<#123>'}])
