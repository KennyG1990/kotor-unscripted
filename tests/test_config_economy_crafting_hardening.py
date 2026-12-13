"""Regression & hardening tests for SandboxServerConfig NaN/spend-cap/bool parsing, add_material_lot & bank qty guards."""
from __future__ import annotations

import base64
from dataclasses import asdict
import json
import math
from pathlib import Path
import sys
import tempfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'tests') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import (  # noqa: E402
    diagnostics as diag_mod,
    launcher_app as lapp_mod,
    mmo_crafting as craft_mod,
    mmo_economy as econ_mod,
    sandbox_server as srv_mod,
)
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


class _BankHost(FakeDedicatedHost):
    def __init__(self, module='manm26aa'):
        super().__init__(module=module)
        self.inv_by_cid: dict[int, list[dict]] = {}
        self.credits_by_cid: dict[int, int] = {}

    def cmd(self, line: str):
        parts = line.split()
        if parts[:2] == ['coopsandbox', 'vault_export']:
            client = next(c for c in self.clients if c['guest']['name'] == parts[2])
            data = json.dumps([self.credits_by_cid[client['id']], self.inv_by_cid[client['id']]]).encode()
            record = dict(name=parts[2], token='123', b64=base64.b64encode(data).decode())
            return dict(ok=True, output=[json.dumps(dict(ok=True, players=[record]))])
        if len(parts) >= 3 and parts[0] == 'coopsandbox' and parts[1] == 'inventory':
            cid = int(parts[2])
            items = [dict(x) for x in self.inv_by_cid.get(cid, [])]
            cr = int(self.credits_by_cid.get(cid, 5000))
            name = next(c['guest']['name'] for c in self.clients if c['id'] == cid)
            result = dict(ok=True, guest=name, credits=cr, items=items)
            if parts[3:] == ['bank']:
                result.update(clientId=cid, bankItems=True)
            return dict(ok=True, output=[json.dumps(result)])
        if len(parts) >= 4 and parts[0] == 'coopsandbox' and parts[1] == 'take_item':
            cid = int(parts[2])
            resref = parts[3].lower()
            want = int(parts[4]) if len(parts) >= 5 else 1
            items = self.inv_by_cid.get(cid, [])
            for idx, it in enumerate(items):
                if it['resref'].lower() == resref:
                    have = int(it.get('stack', 1))
                    take = min(have, want)
                    if have > take:
                        it['stack'] = have - take
                    else:
                        items.pop(idx)
                    name = next(c['guest']['name'] for c in self.clients if c['id'] == cid)
                    result = dict(ok=True, guest=name, resref=resref, removed=take)
                    return dict(ok=True, output=[json.dumps(result)])
            return {'ok': True, 'output': [json.dumps({'ok': False, 'removed': 0})]}
        if len(parts) >= 5 and parts[0] == 'coopsandbox' and parts[1] == 'grant':
            cid = int(parts[2])
            cr_delta = int(parts[4])
            if cr_delta:
                self.credits_by_cid[cid] = int(self.credits_by_cid.get(cid, 5000)) + cr_delta
            raw_items = parts[5] if len(parts) >= 6 else '-'
            granted = []
            if raw_items and raw_items != '-':
                for tpl in raw_items.split(','):
                    granted.append(tpl)
                    self.inv_by_cid.setdefault(cid, []).append(
                        {'resref': tpl, 'tag': tpl, 'name': 'Advanced Medpac', 'stack': 1, 'equipped': False}
                    )
            name = next(c['guest']['name'] for c in self.clients if c['id'] == cid)
            receipt = dict(ok=True, guest=name, credits=self.credits_by_cid[cid], items=granted, skipped=[])
            return {'ok': True, 'output': [json.dumps(receipt)]}
        return super().cmd(line)


def test_sandbox_server_config_spending_cap_and_nan_inf_safety():
    # Negative baseline check: strict JSON forbids bare NaN.
    with pytest.raises(ValueError):
        json.dumps({'usd_hour_cap': float('nan')}, allow_nan=False)

    # Spending cap must never clamp NaN/Inf up to MAX ($50/hr); all bad values fall back to $1.00/hr.
    for bad in (float('nan'), float('inf'), -float('inf'), 'nan', 'inf', None, 'abc', True, False):
        cfg = srv_mod.SandboxServerConfig(
            usd_hour_cap=bad,
            initial_world_hour=bad,
            xp_multiplier=bad,
            credit_multiplier=bad,
            boss_hp_multiplier=bad,
            vendor_price_multiplier=bad,
            enemy_scaling_per_player=bad,
            enemy_hp_multiplier=bad,
            enemy_damage_multiplier=bad,
            boss_damage_multiplier=bad,
            loot_drop_multiplier=bad,
            day_night_cycle_sec=bad,
            update_check_interval_sec=bad,
            temperature=bad,
        ).clean()
        assert cfg.usd_hour_cap == 1.0, (bad, cfg.usd_hour_cap)
        assert cfg.initial_world_hour == 10.0 and math.isfinite(cfg.initial_world_hour), bad
        assert cfg.xp_multiplier == 1.0
        assert cfg.credit_multiplier == 1.0
        assert cfg.boss_hp_multiplier == 5.0
        assert cfg.vendor_price_multiplier == 1.0
        assert cfg.enemy_scaling_per_player == 0.0
        assert cfg.enemy_hp_multiplier == 1.0
        assert cfg.enemy_damage_multiplier == 1.0
        assert cfg.boss_damage_multiplier == 1.0
        assert cfg.loot_drop_multiplier == 1.0
        assert cfg.day_night_cycle_sec == 1200.0
        assert cfg.update_check_interval_sec == 120.0
        assert cfg.temperature == 0.7
        json.dumps(asdict(cfg), allow_nan=False)

    wrapped = srv_mod.SandboxServerConfig(initial_world_hour=-1.0).clean()
    assert wrapped.initial_world_hour == 23.0


def test_sandbox_server_config_string_boolean_parsing():
    for false_val in ('false', '0', 'no', 'off', 'False', '  OFF  '):
        cfg = srv_mod.SandboxServerConfig(
            pvp_enabled=false_val,
            species_traits=false_val,
            alignment_boons=false_val,
            gear_attunement_enabled=false_val,
            public_listing=false_val,
            council_enabled=false_val,
            boss_force_ward=false_val,
            enforce_raid_attunement=false_val,
        ).clean()
        assert cfg.pvp_enabled is False
        assert cfg.species_traits is False
        assert cfg.alignment_boons is False
        assert cfg.gear_attunement_enabled is False
        assert cfg.public_listing is False
        assert cfg.council_enabled is False
        assert cfg.boss_force_ward is False
        assert cfg.enforce_raid_attunement is False

    for true_val in ('true', '1', 'yes', 'on', 'TRUE'):
        cfg = srv_mod.SandboxServerConfig(
            pvp_enabled=true_val,
            species_traits=true_val,
            alignment_boons=true_val,
            gear_attunement_enabled=true_val,
            public_listing=true_val,
        ).clean()
        assert cfg.pvp_enabled is True
        assert cfg.species_traits is True
        assert cfg.alignment_boons is True
        assert cfg.gear_attunement_enabled is True
        assert cfg.public_listing is True

    unk = srv_mod.SandboxServerConfig(species_traits='maybe', council_enabled='maybe').clean()
    assert unk.species_traits is False
    assert unk.council_enabled is True


def test_load_server_config_and_launcher_cfg_preserve_valid_fields_on_partial_corruption():
    with tempfile.TemporaryDirectory() as td:
        mod_root = _make_fake_mod_root(Path(td) / 'mod')
        server_dir, _, _ = diag_mod.resolve_sandbox_server_dir(mod_root)
        server_dir.mkdir(parents=True, exist_ok=True)
        cfg_path = server_dir / 'server-config.json'
        cfg_path.write_text(
            '{\n'
            '  "server_name": "Edge Keepers",\n'
            '  "port": 27099,\n'
            '  "password": "Secret99",\n'
            '  "galaxy_mode": "combined",\n'
            '  "xp_multiplier": null,\n'
            '  "boss_respawn_sec": "bad",\n'
            '  "initial_world_hour": NaN,\n'
            '  "usd_hour_cap": NaN,\n'
            '  "species_traits": "false",\n'
            '  "pvp_enabled": "off"\n'
            '}\n',
            encoding='utf-8',
        )

        loaded_srv = srv_mod.load_server_config(mod_root)
        assert loaded_srv.server_name == 'Edge Keepers'
        assert loaded_srv.port == 27099
        assert loaded_srv.password == 'Secret99'
        assert loaded_srv.galaxy_mode == 'combined'
        assert loaded_srv.xp_multiplier == 1.0
        assert loaded_srv.boss_respawn_sec == 600
        assert loaded_srv.initial_world_hour == 10.0
        assert loaded_srv.usd_hour_cap == 1.0
        assert loaded_srv.species_traits is False
        assert loaded_srv.pvp_enabled is False

        state = lapp_mod.LauncherState(mod_root)
        loaded_lapp = state._load_sandbox_cfg()
        assert loaded_lapp.server_name == 'Edge Keepers'
        assert loaded_lapp.port == 27099
        assert loaded_lapp.usd_hour_cap == 1.0
        assert loaded_lapp.species_traits is False

        saved_cfg, saved_path = state._save_sandbox_cfg(loaded_lapp)
        assert saved_cfg.port == 27099
        parsed = json.loads(saved_path.read_text(encoding='utf-8'))
        assert parsed['initial_world_hour'] == 10.0
        assert parsed['usd_hour_cap'] == 1.0


def test_crafting_add_material_lot_qty_and_stats_guards():
    with tempfile.TemporaryDirectory() as td:
        cmgr = craft_mod.CraftingManager(Path(td) / 'crafting.json')
        for bad_qty in (-5, 0, True, False, None, 'abc', '2.5', float('nan'), float('inf'), 1.5):
            ok, msg, lot = cmgr.add_material_lot('Vex', 'ore', 'Dantooine', {'conductivity': 500}, qty=bad_qty)
            assert ok is False, (bad_qty, msg)
            assert lot is None
        assert cmgr._ensure_crafter_unlocked('Vex')['materials'] == []

        ok1, _, lot1 = cmgr.add_material_lot('Vex', 'ore', 'Dantooine', {'conductivity': 500}, qty=3)
        assert ok1 is True and lot1['qty'] == 3
        ok2, _, lot2 = cmgr.add_material_lot('Vex', 'ore', 'Dantooine', {'conductivity': 500}, qty='4')
        assert ok2 is True and lot2['qty'] == 7
        ok3, _, lot3 = cmgr.add_material_lot('Vex', 'ore', 'Dantooine', {'conductivity': 500}, qty=500)
        assert ok3 is True and lot3['qty'] == 7 + 99

        ok4, _, lot4 = cmgr.add_material_lot(
            'Vex',
            'crystal',
            'Korriban',
            {'conductivity': float('nan'), 'density': None, 'resonance': True, 'stability': 'bad'},
            qty=2,
        )
        assert ok4 is True
        assert lot4['bucket'] == 'q5'
        assert lot4['stats'] == {'conductivity': 500, 'density': 500, 'resonance': 500, 'stability': 500}


def test_bank_deposit_withdraw_quantity_validation_and_valid_roundtrip():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mod_root = _make_fake_mod_root(root / 'mod')
        host = _BankHost(module='manm26aa')
        cfg = srv_mod.SandboxServerConfig(galaxy_mode='k1', zone_id='manm26aa').clean()
        daemon = srv_mod.SandboxServerDaemon(mod_root, host, root / 'srv', cfg, seed=1)
        guest = {'id': 7, 'guest': {'name': 'Alice', 'credits': 5000, 'level': 10}}
        host.clients = [guest]
        host.credits_by_cid[7] = 5000
        host.inv_by_cid[7] = [
            {'resref': 'g_i_medeqpmnt02', 'tag': 'g_i_medeqpmnt02', 'name': 'Advanced Medpac', 'stack': 5, 'equipped': False},
        ]
        daemon._ensure_player('Alice')['bank_credits'] = 200

        # Negative & non-int quantities reject cleanly with (False, ...) and zero uncaught crashes.
        for bad_qty in ('abc', None, float('nan'), float('inf'), -float('inf'), True, False, 0, -3, 1.5, 999):
            ok_dep, msg_dep = econ_mod.bank_deposit(daemon, guest, 'Alice', 'g_i_medeqpmnt02', count=bad_qty)
            assert ok_dep is False and msg_dep, (bad_qty, msg_dep)
            ok_wd, msg_wd = econ_mod.bank_withdraw(daemon, guest, 'Alice', 'g_i_medeqpmnt02', count=bad_qty)
            assert ok_wd is False and msg_wd, (bad_qty, msg_wd)

        # Valid credit + item roundtrip (including string numeric count='2').
        ok_cd, _ = econ_mod.bank_deposit(daemon, guest, 'Alice', '100', 1)
        assert ok_cd is True and daemon._ensure_player('Alice')['bank_credits'] == 300
        ok_cw, _ = econ_mod.bank_withdraw(daemon, guest, 'Alice', '40', 1)
        assert ok_cw is True and daemon._ensure_player('Alice')['bank_credits'] == 260

        ok_id, msg_id = econ_mod.bank_deposit(daemon, guest, 'Alice', 'g_i_medeqpmnt02', count='2')
        assert ok_id is True and '2x Advanced Medpac' in msg_id
        ok_iw, msg_iw = econ_mod.bank_withdraw(daemon, guest, 'Alice', 'g_i_medeqpmnt02', count=1)
        assert ok_iw is True and '1x Advanced Medpac' in msg_iw
        assert daemon._ensure_player('Alice')['bank_items'][0]['count'] == 1
