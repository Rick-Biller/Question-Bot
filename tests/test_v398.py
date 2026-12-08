"""Durable historical component synchronization; real SQLite, simulated Discord REST."""
import ast, logging, tempfile, unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock
import core, test_v24

class ButtonMaintenance(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s=core.fresh();test_v24.send(self.s,False)
        self.p=self.s['posts']['1'];self.p['skip_mode']='vote';self.e=test_v24.env_for(self.s)
    def view(self):return self.e['question_view'](self.p)
    async def test_matching_layout_checkpoints_without_patch_and_survives_restart(self):
        with tempfile.TemporaryDirectory() as d:
            db=core.Store(d+'/state');db.state=self.s
            async def persist():db.save()
            self.e['persist']=persist
            self.e['queue_startup_refreshes']();self.assertIn('1',self.e['view_refresh_queue'])
            m=test_v24.message(self.view());self.assertTrue(await self.e['refresh_question_view']('1',m));m.edit.assert_not_called()
            db.close();db=core.Store(d+'/state');e=test_v24.env_for(db.state);e['queue_startup_refreshes']();self.assertFalse(e['view_refresh_queue']);db.close()
    async def test_changed_votes_or_layout_requeues_after_restart(self):
        m=test_v24.message(self.view());await self.e['refresh_question_view']('1',m)
        core.toggle_question_vote(self.s,1,9,123,{9,10},'skip',test_v24.NOW)
        e=test_v24.env_for(self.s);e['queue_startup_refreshes']();self.assertIn('1',e['view_refresh_queue'])
        await e['refresh_question_view']('1',m);m.edit.assert_awaited_once();self.assertEqual(m.edit.call_args.kwargs['view'].vote_skip.label,'Vote Skip (1/2)')
        self.p['button_sync_signature']='older-layout';e['queue_startup_refreshes']();self.assertIn('1',e['view_refresh_queue'])
    async def test_failed_patch_is_delayed_and_not_checkpointed(self):
        m=test_v24.message(self.view());m.components=[];m.edit.side_effect=RuntimeError('simulated failed edit')
        with self.assertLogs(level='ERROR'):self.assertFalse(await self.e['refresh_question_view']('1',m))
        self.assertNotIn('button_sync_signature',self.p);self.assertIsNone(self.e['next_button_refresh']())
        self.e['view_refresh_queue']['2']=None;self.assertEqual(self.e['next_button_refresh'](),'2');self.e['view_refresh_queue'].pop('2')
        self.e['now']=lambda:test_v24.NOW+timedelta(seconds=31);self.assertEqual(self.e['next_button_refresh'](),'1')
        m.edit.side_effect=None;await self.e['refresh_question_view']('1',m);self.assertIn('button_sync_signature',self.p);self.assertFalse(self.e['view_refresh_queue'])
    async def test_rapid_vote_undo_updates_stale_interaction_snapshot(self):
        m=test_v24.message(self.view());await self.e['refresh_question_view']('1',m)
        for expected in (1,0):
            core.toggle_question_vote(self.s,1,9,123,{9,10},'skip',test_v24.NOW)
            await self.e['refresh_question_view']('1',m,force=True)
            self.assertEqual(m.edit.call_args.kwargs['view'].vote_skip.label,f'Vote Skip ({expected}/2)')
        m.edit.reset_mock();await self.e['refresh_question_view']('1',m,force=True);m.edit.assert_not_called()
    async def test_failed_checkpoint_is_not_treated_as_saved(self):
        m=test_v24.message(self.view());self.e['persist'].side_effect=RuntimeError('database error')
        with self.assertLogs(level='ERROR'):self.assertFalse(await self.e['refresh_question_view']('1',m))
        self.assertNotIn('button_sync_signature',self.p);self.assertIn('1',self.e['view_refresh_queue'])
    def test_maintenance_pacing(self):
        src=ast.parse((Path(__file__).resolve().parents[1]/'bot.py').read_text())
        constants={x.targets[0].id:x.value.value for x in src.body if isinstance(x,ast.Assign) and len(x.targets)==1 and isinstance(x.targets[0],ast.Name) and isinstance(x.value,ast.Constant)}
        self.assertGreaterEqual(constants['BUTTON_MAINTENANCE_INTERVAL'],15);self.assertGreaterEqual(constants['BUTTON_RETRY_SECONDS'],30)
