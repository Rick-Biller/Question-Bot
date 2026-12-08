"""Owner-authored category-neutral capture and four-state rendering."""
import ast, asyncio, os, types, unittest
from unittest.mock import patch, AsyncMock
from cryptography.fernet import Fernet
import archive, core, test_mobile, test_v31
m=test_mobile.mobile

class AllCategories(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{'OWNER_ID':'9','ANSWER_ARCHIVE_KEY':Fernet.generate_key().decode()});self.env.start();self.addCleanup(self.env.stop)
    async def test_gateway_capture_edit_delete_every_category_and_flag(self):
        node=next(n for n in test_mobile.source.body if getattr(n,'name',None)=='Client')
        names={'on_message','on_raw_message_edit','on_raw_message_delete'}
        types_enum=types.SimpleNamespace(default=0,reply=1)
        for category in core.CATEGORIES:
            for adult in (False,True):
                with self.subTest(category=category,adult=adult):
                    f=test_v31.Windows();f.setUp();s=f.s;s['posts']['100'].update(category=category,adult=adult)
                    env=dict(s=s,core=core,GUILD=1,PEOPLE={9,10},lock=asyncio.Lock(),persist=AsyncMock(),discord=types.SimpleNamespace(MessageType=types_enum),logging=types.SimpleNamespace(info=lambda *x:None))
                    exec(compile(ast.Module(body=[n for n in node.body if getattr(n,'name',None) in names],type_ignores=[]),'bot.py','exec'),env)
                    msg=types.SimpleNamespace(id=101,guild=types.SimpleNamespace(id=1),author=types.SimpleNamespace(id=9,bot=False),channel=types.SimpleNamespace(id=123),content='Original',type=0)
                    await env['on_message'](None,msg)
                    for text in ('First edit','Final'):
                        await env['on_raw_message_edit'](None,types.SimpleNamespace(guild_id=1,channel_id=123,message_id=101,data={'content':text}))
                    await env['on_raw_message_delete'](None,types.SimpleNamespace(guild_id=1,message_id=101))
                    self.assertEqual([v for _,v in archive.texts(s,101,9)],['Original','First edit','Final'])
                    self.assertEqual(m.archive_status(s['answer_archive']['101']),'Edited & Deleted');self.assertFalse(core.personal_replies(s,9));self.assertEqual(len(archive.deleted_rows(s,9,100)),1)
                    msg.id=102;msg.author.id=10;await env['on_message'](None,msg);self.assertNotIn('102',s['answer_archive'])
    async def test_existing_capture_not_backfilled_by_category_change(self):
        f=test_v31.Windows();f.setUp();f.send(101)
        f.s['posts']['100'].update(category='intimacy',adult=True)
        self.assertFalse(archive.capture(f.s,101,'Already edited',initial=False));self.assertFalse(archive.deleted(f.s,101))
    async def test_owner_four_states_and_personal_isolation(self):
        f=test_v31.LiveHistory();f.setUp();s=f.s;i=f.i;s['settings']['channel']=123;s['posts']['1234'].update(category='intimacy',adult=True)
        # One available, one edited, one deleted, one edited and deleted, all owner authored.
        for mid,text in [(1235,'Text 1235'),(1237,'Original edit'),(1238,'Deleted plain'),(1239,'Original combined')]:
            core.add_reply(s,mid,1234,9,123);archive.capture(s,mid,text)
        archive.capture(s,1237,'Text 1237',initial=False)
        archive.capture(s,1239,'Intermediate',initial=False);archive.capture(s,1239,'Final combined',initial=False)
        core.remove_answer(s,1238);core.remove_answer(s,1239)
        await m.owner_answer_detail(i,'1234');text=i.screen['content'];self.assertIn('Text 1235 · [Open original message]',text);self.assertIn('Status: Available',text);self.assertIn('Live message: Text 1237\nEdits:\nOriginal edit',text);self.assertIn('Status: Edited',text)
        await m.owner_answer_detail(i,'1234',reply_page=1);text=i.screen['content'];self.assertIn('Deleted plain · Status: Deleted',text);self.assertIn('Last message: Final combined\nEdits:\nOriginal combined\nIntermediate',text);self.assertIn('Status: Edited & Deleted',text);self.assertEqual(text.count('[Open original message]'),1)
        await m.personal_answer_detail(i,'1234',AsyncMock());text=i.screen['content'];self.assertNotIn('Deleted plain',text);self.assertNotIn('Original edit',text);self.assertNotIn('Original combined',text)
    async def test_revision_history_page_all_versions(self):
        f=test_v31.LiveHistory();f.setUp();s=f.s;i=f.i;s['settings']['channel']=123
        for text in ('First','Second','Third','Final'):archive.capture(s,1235,text)
        core.remove_answer(s,1235)
        for idx,text in enumerate(('First','Second','Third','Final')):
            await m.owner_revision_detail(i,'1235',AsyncMock(),idx);self.assertIn(f'Version {idx+1}/4',i.screen['content']);self.assertIn(text,i.screen['content']);self.assertIn('Edited & Deleted',i.screen['content'])
    async def test_long_revision_preview_bounded(self):
        ar={'versions':[{}]*20,'omitted':5,'deleted':'now'};snapshots=[('',('*'*500)+str(i)) for i in range(20)]
        out=m.archive_preview(ar,snapshots,'https://discord.com/channels/1/2/3')
        self.assertLess(len(out),400);self.assertIn('more in History',out);self.assertIn('5 older revisions',out);self.assertIn('Status: Edited & Deleted',out);self.assertNotIn('https://',out)
    async def test_no_key_no_archive_all_categories(self):
        with patch.dict(os.environ,{'ANSWER_ARCHIVE_KEY':''}):
            f=test_v31.Windows();f.setUp();f.send(101)
            for category in core.CATEGORIES:
                f.s['posts']['100']['category']=category;self.assertFalse(archive.capture(f.s,101,'Text'))
