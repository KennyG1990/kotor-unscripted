"""ALIGN-1 Phase 2 tests: !align guard, Kolto menu omission, RCON sync, and Tier V persistence."""
import base64
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from kotor_player2 import (
    cluster_store as store_mod,
    sandbox_cluster as cluster_mod,
    sandbox_server as sbx_srv,
)
from kotor_player2.mmo_server import alignment as alignment_mod

ROOT = Path(__file__).resolve().parents[1]


class _AlignFakeHost:
    def __init__(self, *, alignment=50, light_boon=0, dark_boon=0, mastery_spell=0):
        self.commands = []
        self.said = []
        self.menus = []
        self.clients = [
            dict(
                id=7,
                name='Tessa',
                generation=1,
                guest=dict(
                    id=101,
                    name='Tessa',
                    level=8,
                    credits=500,
                    alignment=alignment,
                    lightBoon=light_boon,
                    darkBoon=dark_boon,
                    masterySpell=mastery_spell,
                    class_id=4,
                    classes=[{'class': 4, 'level': 8}],
                ),
            )
        ]

    def state(self, what=None):
        if what == 'netstatus':
            return dict(clients=list(self.clients))
        if what == 'dumpstate 1000':
            return dict(module='tar_m02aa', leader=1, player=1, leaderPos=[0.0, 0.0, 0.0], objs=[])
        return {}

    def cmd(self, line):
        txt = str(line)
        self.commands.append(txt)
        if txt.startswith('coopsay '):
            self.said.append(txt[len('coopsay '):])
            return dict(ok=True)
        if txt.startswith('coopsandbox '):
            return dict(ok=True, output=[json.dumps(self._json(txt))])
        return dict(output=[])

    def _json(self, what):
        parts = str(what).split()
        if parts[:1] != ['coopsandbox'] or len(parts) < 2:
            return {}
        op = parts[1]
        if op == 'align_boons':
            if len(parts) >= 3 and parts[2] == 'set_boon':
                return dict(
                    ok=True,
                    player='Tessa',
                    lightBoon=int(parts[4]),
                    darkBoon=int(parts[5]),
                    masterySpell=int(parts[6]) if len(parts) >= 7 else 0,
                )
            return dict(ok=True, enabled=(parts[2] == '1') if len(parts) >= 3 else False)
        if op in ('set_alignment_id', 'set_alignment'):
            val = int(parts[-1])
            self.clients[0]['guest']['alignment'] = val
            return dict(
                ok=True,
                clientId=7,
                guestId=101,
                generation=1,
                player='Tessa',
                character='Tessa',
                good_evil=val,
            )
        if op == 'send_menu':
            raw = base64.b64decode(parts[3]).decode('utf-8')
            self.menus.append((int(parts[2]), json.loads(raw)))
            return dict(ok=True)
        return dict(ok=True)


def _make_daemon(tmp_dir, *, alignment_boons: bool, **host_kw):
    cfg = sbx_srv.SandboxServerConfig(
        galaxy_mode='combined',
        zone_id='tar_m02aa',
        bot_count=0,
        alignment_boons=alignment_boons,
    ).clean()
    host = _AlignFakeHost(**host_kw)
    daemon = sbx_srv.SandboxServerDaemon(
        ROOT,
        host,
        Path(tmp_dir),
        cfg,
        seed=17,
    )
    daemon._alignment_client_ids = True
    return daemon, host


class Align1BoonTests(unittest.TestCase):
    def test_align_command_and_kolto_menu_respect_alignment_boons_toggle(self):
        with tempfile.TemporaryDirectory() as td_off, tempfile.TemporaryDirectory() as td_on:
            # 1. Option OFF: !align works and Kolto includes manual alignment rows.
            d_off, h_off = _make_daemon(Path(td_off), alignment_boons=False)
            g_off = h_off.clients[0]
            self.assertEqual(85, d_off._handle_align_command('Tessa', g_off, 'light'))
            self.assertEqual(85, d_off._ensure_player('Tessa')['alignment'])

            d_off._poll_interactions(
                h_off.clients,
                {},
                10.0,
                polled_events=[dict(clientId=7, player='Tessa', role='kolto_tank', actorId=101, targetId=900)],
            )
            self.assertEqual(4, len(h_off.menus[-1][1]['rows']))
            self.assertIn('2. Pledge Light Side', h_off.menus[-1][1]['rows'][1])

            # 2. Option ON: bare !align works read-only; mutating !align is refused; Kolto omits alignment rows.
            d_on, h_on = _make_daemon(Path(td_on), alignment_boons=True)
            g_on = h_on.clients[0]
            prec = d_on._ensure_player('Tessa')
            self.assertEqual(50, prec['alignment'])
            self.assertEqual(50, d_on._handle_align_command('Tessa', g_on, ''))

            h_on.said.clear()
            for arg in ('light', 'dark', 'neutral', '85', '0'):
                self.assertIsNone(d_on._handle_align_command('Tessa', g_on, arg))
            self.assertEqual(50, d_on._ensure_player('Tessa')['alignment'])
            self.assertTrue(any('disabled while Force Alignment Boons are enabled' in s for s in h_on.said))

            d_on._poll_interactions(
                h_on.clients,
                {},
                10.0,
                polled_events=[dict(clientId=7, player='Tessa', role='kolto_tank', actorId=101, targetId=900)],
            )
            self.assertEqual(['1. Requisition Medpac & Crystal (200 cr)'], h_on.menus[-1][1]['rows'])

    def test_sync_alignment_boons_config_and_rcon_toggle(self):
        with tempfile.TemporaryDirectory() as td_off, tempfile.TemporaryDirectory() as td_on:
            # Default OFF emits zero align_boons commands.
            d_off, h_off = _make_daemon(Path(td_off), alignment_boons=False)
            self.assertFalse(d_off._sync_alignment_boons_config())
            self.assertFalse(any('align_boons' in c for c in h_off.commands))

            # ON syncs 1, RCON toggle off syncs 0 cleanly.
            d_on, h_on = _make_daemon(Path(td_on), alignment_boons=True)
            self.assertTrue(d_on._sync_alignment_boons_config())
            self.assertIn('coopsandbox align_boons 1', h_on.commands)

            coord = cluster_mod.SandboxClusterCoordinator.__new__(cluster_mod.SandboxClusterCoordinator)
            coord.config = d_on.config
            coord.ai_router = None
            coord.rcon_history = []
            coord.shards = {'tar_m02aa': {'daemon': d_on}}
            res = coord.execute_rcon('set alignment_boons false')
            self.assertTrue(res['ok'])
            self.assertFalse(d_on.config.alignment_boons)
            self.assertIn('coopsandbox align_boons 0', h_on.commands)

    def test_tier5_boon_observe_persists_to_sqlite_and_restores_before_alignment_sync(self):
        with tempfile.TemporaryDirectory() as td:
            # 1. Start at alignment=100, sync initial alignment, then observe organically rolled Protection (2).
            d1, h1 = _make_daemon(Path(td), alignment_boons=True, alignment=100, light_boon=2)
            prec = d1._ensure_player('Tessa')
            prec['alignment'] = 100
            d1._save_players(names=['Tessa'])

            # Simulate binding established (as after first tick) and observe_poll capturing LightTier5Boon=2.
            row = h1.clients[0]
            d1._active_guest_names.add('Tessa')
            alignment_mod.sync(d1, 'Tessa', row, prec, force=True)
            self.assertEqual(0, prec['align_light_boon'])  # sync pushed before poll capture

            alignment_mod.observe_poll(d1, h1.clients)
            self.assertEqual(2, d1._ensure_player('Tessa')['align_light_boon'])
            # Zero from stale frame must never clobber lifetime Tier V boon.
            row['guest']['lightBoon'] = 0
            alignment_mod.observe_poll(d1, h1.clients)
            self.assertEqual(2, d1._ensure_player('Tessa')['align_light_boon'])

            # 2. Fresh daemon restart loading from SQLite pushes set_boon BEFORE set_alignment_id.
            d1.cluster_store.close()
            d2, h2 = _make_daemon(Path(td), alignment_boons=True, alignment=50, light_boon=0)
            try:
                prec2 = d2._ensure_player('Tessa', refresh_from_disk=True)
                self.assertEqual(2, prec2['align_light_boon'])
                alignment_mod.sync(d2, 'Tessa', h2.clients[0], prec2)

                boon_idx = next(
                    i for i, c in enumerate(h2.commands)
                    if c.startswith('coopsandbox align_boons set_boon ')
                )
                align_idx = next(
                    i for i, c in enumerate(h2.commands)
                    if c.startswith('coopsandbox set_alignment_id ')
                )
                self.assertLess(boon_idx, align_idx)
                self.assertIn('coopsandbox align_boons set_boon 7 2 0 0', h2.commands)
            finally:
                d2.cluster_store.close()

            st = store_mod.ClusterStore(Path(td))
            try:
                db_file = next(Path(td).glob('*.sqlite*'), None) or next(Path(td).glob('*.db*'), None)
                self.assertIsNotNone(db_file)
                conn = sqlite3.connect(str(db_file))
                try:
                    self.assertEqual([('ok',)], conn.execute('PRAGMA integrity_check').fetchall())
                finally:
                    conn.close()
            finally:
                st.close()

    def test_rcon_presyncs_boons_before_enable_monotonic_mastery_and_transit_guard(self):
        with tempfile.TemporaryDirectory() as td:
            d, h = _make_daemon(Path(td), alignment_boons=False, alignment=0, dark_boon=5, mastery_spell=21)
            try:
                prec = d._ensure_player('Tessa')
                prec['alignment'] = 0
                prec['align_dark_boon'] = 5
                prec['align_mastery_spell'] = 21
                d._save_players(names=['Tessa'])
                d._active_guest_names.add('Tessa')

                # RCON set alignment_boons true must push set_boon BEFORE coopsandbox align_boons 1.
                coord = cluster_mod.SandboxClusterCoordinator.__new__(cluster_mod.SandboxClusterCoordinator)
                coord.config = d.config
                coord.ai_router = None
                coord.rcon_history = []
                coord.shards = {'tar_m02aa': {'daemon': d}}
                h.commands.clear()
                res = coord.execute_rcon('set alignment_boons true')
                self.assertTrue(res['ok'])
                set_idx = next(i for i, c in enumerate(h.commands) if c.startswith('coopsandbox align_boons set_boon 7 0 5 21'))
                en_idx = h.commands.index('coopsandbox align_boons 1')
                self.assertLess(set_idx, en_idx)

                # Write-once monotonicity on align_mastery_spell: non-zero saved spell cannot be overwritten.
                row = h.clients[0]
                alignment_mod.sync(d, 'Tessa', row, prec, force=True)
                row['guest']['masterySpell'] = 23
                alignment_mod.observe_poll(d, h.clients)
                self.assertEqual(21, d._ensure_player('Tessa')['align_mastery_spell'])

                # Transient set_boon failure defers set_alignment_id rather than pushing alignment without saved boon.
                d._synced_align_boons.clear()
                d._alignment_bindings.pop('Tessa', None)
                d._synced_align.pop('Tessa', None)
                orig_cmd = h.cmd
                def _fail_set_boon(line):
                    if 'align_boons set_boon' in str(line):
                        return dict(ok=False, output=[])
                    return orig_cmd(line)
                h.cmd = _fail_set_boon
                h.commands.clear()
                alignment_mod.sync(d, 'Tessa', row, prec, force=True)
                self.assertFalse(any(c.startswith('coopsandbox set_alignment_id') for c in h.commands))
                h.cmd = orig_cmd

                # Gateway transit service block protects align_boons set_boon <target>, while align_boons status still works.
                d._stale_gateway_vault_blocked['tessa'] = dict(h.clients[0])
                with self.assertRaises(RuntimeError):
                    d._sandbox_op('align_boons', 'set_boon', 'Tessa', 0, 5, 21)
                self.assertIn('enabled', d._sandbox_op('align_boons', 'status'))
            finally:
                d.cluster_store.close()


if __name__ == '__main__':
    unittest.main()
