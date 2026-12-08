"""Owner collection browsing through actual save handler, simulated Discord, durable SQLite."""
import tempfile, types, unittest
from unittest.mock import AsyncMock
import core, test_mobile
m=test_mobile.mobile

class ParticipantCollections(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=test_mobile.MobileTests();self.f.setUp();self.s=self.f.s;self.b=self.f.b;self.i=self.f.i;self.f.seed_post()
    def screen(self,i=None):
        i=i or self.i
        return i.response.edit_message.call_args.kwargs
    async def press(self,label,i=None):
        i=i or self.i
        await next(x for x in self.screen(i)['view'].children if x.label==label).callback(i)
    async def test_owner_own_save_and_favorite_without_sharing(self):
        await self.b.save_collection_item(self.i,'1234','remember',remove=None)
        await self.b.save_collection_item(self.i,'1234','favorite',remove=None)
        self.s['collection_share']['9']=False
        await m.route(self.i,'Owner Collections','owner_collection')
        picker=self.i.edit_original_response.call_args.kwargs['view']
        await next(x for x in picker.children if x.label=='User 9 (9)').callback(self.i)
        self.assertIn('Saved: 1 · ⭐ Favorites: 1',self.screen()['content'])
        self.assertIn(self.s['posts']['1234']['question'],self.screen()['content'])
        self.assertIn('https://discord.com/channels/1/123/1234',self.screen()['content'])
        await self.press('Favorites');self.assertIn('1 results',self.screen()['content']);self.assertNotIn('Saved question**',self.screen()['content'])
        await self.press('Saved Items');self.assertIn('Saved question**',self.screen()['content']);self.assertNotIn('Favorited question**',self.screen()['content'])
    async def test_own_collection_survives_database_restart(self):
        await self.b.save_collection_item(self.i,'1234','remember',remove=None)
        with tempfile.TemporaryDirectory() as d:
            db=core.Store(d+'/state');db.state=self.s;db.save();db.close()
            db=core.Store(d+'/state');self.b.s=db.state
            await m.owner_collection_page(self.i,9)
            self.assertIn('Saved: 1 · ⭐ Favorites: 0',self.screen()['content']);db.close()
    async def test_private_other_stays_in_collection_with_no_leak_and_back(self):
        core.bookmark(self.s,10,'1234','favorite')
        await m.owner_collection_page(self.i,10)
        text=self.screen()['content'];self.assertIn('Collection is private',text);self.assertIn('User 10 (10)',text);self.assertNotIn(self.s['posts']['1234']['question'],text);self.assertNotIn('Favorites: 1',text)
        await self.press('Data Administration');self.assertIn('Collections: Private',self.screen()['content'])
        await m.owner_collection_page(self.i,10);await self.press('Back')
        self.assertEqual([x.label for x in self.i.edit_original_response.call_args.kwargs['view'].children[:2]],['User 9 (9)','User 10 (10)'])
        self.assertFalse(self.s['collection_share'])
    async def test_shared_other_is_readonly_and_separate(self):
        core.bookmark(self.s,9,'1234','remember');core.bookmark(self.s,10,'1234','favorite');core.configure_answer_profile(self.s,10,True)
        await m.owner_collection_page(self.i,10);text=self.screen()['content'];self.assertIn('Saved: 0 · ⭐ Favorites: 1',text)
        self.assertNotIn('Remove',[x.label for x in self.screen()['view'].children]);self.assertEqual(len(self.s['collections']['9']),1)
        self.s['collection_share']['10']=False;await self.press('Refresh');self.assertIn('Collection is private',self.screen()['content'])
    async def test_uncached_channel_is_fetched_and_verified(self):
        core.bookmark(self.s,9,'1234','favorite');self.b.client.get_channel=lambda _:None
        ch=types.SimpleNamespace(guild=types.SimpleNamespace(id=1),permissions_for=lambda _:types.SimpleNamespace(view_channel=True,read_message_history=True))
        self.b.client.fetch_channel=AsyncMock(return_value=ch)
        await m.owner_collection_page(self.i,9);self.assertIn('Favorites: 1',self.screen()['content']);self.b.client.fetch_channel.assert_awaited_once_with(123)
        ch.permissions_for=lambda _:types.SimpleNamespace(view_channel=False,read_message_history=True)
        await m.owner_collection_page(self.i,9);self.assertIn('1 stored item(s) unavailable',self.screen()['content']);self.assertNotIn(self.s['posts']['1234']['question'],self.screen()['content'])
    async def test_empty_and_no_matching_are_distinct(self):
        await m.owner_collection_page(self.i,9);self.assertIn('Nothing saved or favorited yet',self.screen()['content'])
        core.bookmark(self.s,9,'1234','favorite');await m.owner_collection_page(self.i,9,query='impossible match');self.assertIn('No matching items',self.screen()['content']);self.assertIn('Favorites: 1',self.screen()['content'])
    async def test_sharing_revoked_during_fetch_is_not_displayed(self):
        core.bookmark(self.s,10,'1234','favorite');core.configure_answer_profile(self.s,10,True);self.b.client.get_channel=lambda _:None
        async def fetch(cid):
            self.s['collection_share']['10']=False
            return types.SimpleNamespace(permissions_for=lambda _:types.SimpleNamespace(view_channel=True,read_message_history=True))
        self.b.client.fetch_channel=fetch
        await m.owner_collection_page(self.i,10);self.assertIn('Collection is private',self.screen()['content']);self.assertNotIn(self.s['posts']['1234']['question'],self.screen()['content'])
    async def test_staff_with_all_permissions_cannot_view_owner_collections(self):
        self.b.can=lambda *args:True;staff=test_mobile.Interaction(10)
        self.assertFalse(m.group_allowed(staff,'Owner Collections'))
        await m.owner_collection_page(staff,9);self.assertIn('Owner only',self.screen(staff)['content'])
