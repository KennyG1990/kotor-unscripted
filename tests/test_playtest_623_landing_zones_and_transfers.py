"""Regression & topology tests for #623: real docking-bay spawns, 10 door-connector sectors, and Med-Station clearance."""
from __future__ import annotations

import os
import struct
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import mmo_directory as dir_mod  # noqa: E402
from kotor_player2 import mmo_vendors as vendors_mod  # noqa: E402
from kotor_player2 import sandbox as sandbox_mod  # noqa: E402
from kotor_player2 import sandbox_server as server_mod  # noqa: E402
from kotor_player2.society_sim import caravans as caravans_mod  # noqa: E402
from kotor_player2.world_director.hubs import HubSetupMixin  # noqa: E402

sys.path.insert(0, str(ROOT / 'tests'))
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


def _read_rim_module_links(rim_path: Path) -> set[str]:
    data = rim_path.read_bytes()
    assert data[:8] == b'RIM V1.0', f'Unexpected RIM header in {rim_path.name}'
    count, key_off = struct.unpack_from('<II', data, 12)
    git_data = None
    for i in range(count):
        off = key_off + i * 32
        rtype, _, doff, dsz = struct.unpack_from('<IIII', data, off + 16)
        if rtype == 2023:  # GIT
            git_data = data[doff:doff + dsz]
            break
    assert git_data is not None and git_data[4:8] == b'V3.2', f'Missing V3.2 GIT in {rim_path.name}'
    struct_off, _, field_off, _, label_off, label_cnt, fdata_off, _, findex_off, _, lindex_off, _ = (
        struct.unpack_from('<12I', git_data, 8)
    )
    labels = [
        git_data[label_off + i * 16:label_off + (i + 1) * 16].split(b'\x00', 1)[0].decode('latin1')
        for i in range(label_cnt)
    ]

    def _read_struct(idx: int) -> dict:
        _, doff, fcnt = struct.unpack_from('<III', git_data, struct_off + idx * 12)
        if fcnt == 1:
            findices = (doff,)
        else:
            findices = struct.unpack_from(f'<{fcnt}I', git_data, findex_off + doff)
        out = {}
        for fi in findices:
            ft, li, d_or_off = struct.unpack_from('<III', git_data, field_off + fi * 12)
            lbl = labels[li]
            if ft == 10:
                slen = struct.unpack_from('<I', git_data, fdata_off + d_or_off)[0]
                out[lbl] = git_data[fdata_off + d_or_off + 4:fdata_off + d_or_off + 4 + slen].decode('latin1', 'replace')
            elif ft == 11:
                slen = git_data[fdata_off + d_or_off]
                out[lbl] = git_data[fdata_off + d_or_off + 1:fdata_off + d_or_off + 1 + slen].decode('latin1', 'replace')
            elif ft == 15:
                lcnt = struct.unpack_from('<I', git_data, lindex_off + d_or_off)[0]
                sids = struct.unpack_from(f'<{lcnt}I', git_data, lindex_off + d_or_off + 4)
                out[lbl] = [_read_struct(sid) for sid in sids]
        return out

    root = _read_struct(0)
    links: set[str] = set()
    for list_key in ('Door List', 'TriggerList'):
        for item in root.get(list_key, ()):
            lm = str(item.get('LinkedToModule') or '').strip().lower()
            if lm:
                links.add(lm)
    return links


def test_default_and_planet_landing_zones_are_real_safe_spaceports():
    assert sandbox_mod.DEFAULT_HUB_ZONE_ID == 'manm26ad'
    assert sandbox_mod.PLANET_SPACEPORT['Manaan'] == 'manm26ad'
    assert sandbox_mod.PLANET_SPACEPORT['Tatooine'] == 'tat_m17ab'
    assert sandbox_mod.PLANET_SPACEPORT['Onderon'] == '501ond'

    for sp_id in ('manm26ad', 'tat_m17ab', '501ond'):
        spec = sandbox_mod.ZONE_BY_ID[sp_id]
        assert spec.is_hub is True, sp_id
        assert spec.is_safe_zone is True, sp_id
        assert spec.kind == 'city', sp_id

    for sec_id in ('manm26aa', 'tat_m17aa'):
        sec = sandbox_mod.ZONE_BY_ID[sec_id]
        assert sec.is_hub is True
        assert sec.is_safe_zone is True

    k1_start = {w['planet']: w for w in sandbox_mod.STARTING_WORLDS}
    assert k1_start['Manaan']['zone_id'] == 'manm26ad'
    assert k1_start['Tatooine']['zone_id'] == 'tat_m17ab'
    k2_start = {w['planet']: w for w in sandbox_mod.K2_STARTING_WORLDS}
    assert k2_start['Onderon']['zone_id'] == '501ond'
    assert k2_start['Onderon']['hunting_zone'] == '502ond'

    assert len(sandbox_mod.CONTESTABLE_WARFRONT_ZONES) == 7
    assert '501ond' not in sandbox_mod.CONTESTABLE_WARFRONT_ZONES
    assert '502ond' in sandbox_mod.CONTESTABLE_WARFRONT_ZONES
    for wz in sandbox_mod.CONTESTABLE_WARFRONT_ZONES:
        assert sandbox_mod.ZONE_BY_ID[wz].is_safe_zone is False

    assert caravans_mod.PLANET_TO_HUB_ZONE['manaan'] == 'manm26ad'
    assert caravans_mod.PLANET_TO_HUB_ZONE['tatooine'] == 'tat_m17ab'
    reg = dir_mod.normalize_directory_entry({'public_host': 'example.net', 'port': 27016})
    assert reg['zone_id'] == 'manm26ad'

    html_text = (ROOT / 'kotor_player2' / 'launcher_ui.html').read_text(encoding='utf-8')
    assert '<option value="manm26ad">[K1] Manaan' in html_text
    assert '<option value="tat_m17ab">[K1] Tatooine' in html_text
    assert '<option value="501ond">[K2] Onderon' in html_text
    assert "'manm26aa'" not in html_text


def test_ten_missing_k1_k2_landing_and_connector_sectors_registered():
    new_ids = (
        'manm26ad', 'manm26ac', 'tat_m17ab', 'kas_m22ab', 'korr_m33ab',
        'tar_m02ac', 'tar_m02ab', '202tel', '502ond', '602dan',
    )
    for zid in new_ids:
        spec = sandbox_mod.ZONE_BY_ID.get(zid)
        assert spec is not None, f'Missing zone {zid}'
        assert sandbox_mod.resolve_zone(zid) == spec
        sp = sandbox_mod.PLANET_SPACEPORT[spec.planet]
        if zid == sp:
            assert sandbox_mod.validate_travel_route(zid, sandbox_mod.EBON_HAWK_ZONE_ID)[0], zid
            assert sandbox_mod.validate_travel_route(sandbox_mod.EBON_HAWK_ZONE_ID, zid)[0], zid
        else:
            assert sandbox_mod.validate_travel_route(sp, zid)[0], zid
            assert sandbox_mod.validate_travel_route(zid, sp)[0], zid

    assert sandbox_mod.resolve_zone('west central').zone_id == 'manm26ac'
    assert sandbox_mod.resolve_zone('manaan').zone_id == 'manm26ad'
    assert sandbox_mod.resolve_zone('tatooine').zone_id == 'tat_m17ab'
    assert sandbox_mod.resolve_zone('ahto west').zone_id == 'manm26aa'
    assert sandbox_mod.resolve_zone('anchorhead').zone_id == 'tat_m17aa'
    assert sandbox_mod.resolve_zone('merchant quarter').zone_id == '502ond'
    assert sandbox_mod.resolve_zone('manm26zz') is None


def test_legacy_manm26aa_tat_m17aa_ship_planet_migrates_to_docking_bay():
    with tempfile.TemporaryDirectory() as td:
        mod_root = _make_fake_mod_root(Path(td) / 'mod')
        host = FakeDedicatedHost(module='ebo_m12aa')
        host.clients = [dict(id=1, name='Aria', guest=dict(id=201, name='Aria', level=5, position=[10.0, 10.0, 0.0]))]
        cfg = server_mod.SandboxServerConfig(zone_id='ebo_m12aa', port=29300, bot_count=0).clean()
        d = server_mod.SandboxServerDaemon(mod_root, host, Path(td) / 'srv', cfg, seed=1)

        p = d._ensure_player('Aria')
        p['ship_planet'] = 'manm26aa'
        assert d._ship_instance_for('Aria')['ship_planet'] == 'manm26ad'

        p['ship_planet'] = 'tat_m17aa'
        assert d._ship_instance_for('Aria')['ship_planet'] == 'tat_m17ab'

        p['ship_planet'] = '501ond'
        assert d._ship_instance_for('Aria')['ship_planet'] == '501ond'

        # Negative check: unknown zone resets safely to DEFAULT_HUB_ZONE_ID
        p['ship_planet'] = 'nonexistent_sector'
        assert d._ship_instance_for('Aria')['ship_planet'] == sandbox_mod.DEFAULT_HUB_ZONE_ID


def test_sanctuary_med_station_clears_hallway_doors_and_uses_compact_terminal():
    import math

    with tempfile.TemporaryDirectory() as td:
        mod_root = _make_fake_mod_root(Path(td) / 'mod')
        base = (10.0, 20.0, 0.0)
        # Put a doorway right on the old legacy offset (bx - 3.2, by + 2.2) = (6.8, 22.2)
        door_pt = (6.8, 22.2, 0.0)
        trig_pt = (12.8, 22.4, 0.0)
        nearby = [
            dict(id=9101, type='door', tag='man26ad_door01', pos=list(door_pt)),
            dict(id=9102, type='trigger', tag='man26ac', pos=list(trig_pt)),
        ]
        walkable_pts = [
            (7.2, 22.0, 0.0),   # too close to door_pt -> must be filtered out
            (15.0, 18.0, 0.0),
            (15.5, 24.5, 0.0),
            (5.5, 16.0, 0.0),
            (11.0, 13.5, 0.0),
            (4.0, 26.0, 0.0),
            (18.0, 21.0, 0.0),
        ]
        host = FakeDedicatedHost(module='manm26ad')
        cfg = server_mod.SandboxServerConfig(zone_id='manm26ad', port=29301, bot_count=0).clean()
        d = server_mod.SandboxServerDaemon(mod_root, host, Path(td) / 'srv', cfg, seed=1)

        occupied = d._spawn_hub_terminals(base, nearby, True, walkable_pts=walkable_pts)
        assert len(occupied) == 5
        med = d.terminals['kolto_tank']
        assert med['appearance'] == server_mod.SandboxServerDaemon.PLC_INFO_TERMINAL
        assert med['name'] == 'Sanctuary Med-Station'
        assert math.hypot(med['pos'][0] - door_pt[0], med['pos'][1] - door_pt[1]) >= 2.8
        assert math.hypot(med['pos'][0] - trig_pt[0], med['pos'][1] - trig_pt[1]) >= 2.8
        assert math.hypot(med['pos'][0] - base[0], med['pos'][1] - base[1]) >= 1.8

    # Negative wall-hug regression check: if spawn_placeable snaps candidate 0 back onto a doorway,
    # _spawn_placeable_terminal refuses early exit, removes the bad object, and places at a doorway-clear spot.
    class _WallHugHost:
        def __init__(self):
            self.next_id = 100
            self.removed = []
            self.spawned = {}

        def _op(self, op, *args):
            if op == 'spawn_placeable':
                self.next_id += 1
                oid = self.next_id
                cx, cy, cz = float(args[3]), float(args[4]), float(args[5])
                if math.hypot(cx - 13.5, cy - 20.0) < 0.5:
                    # Simulate wall-hug snapping candidate 0 onto the doorway at (10.5, 20.0)
                    rx, ry = 10.5, 20.0
                else:
                    rx, ry = cx, cy
                self.spawned[oid] = (rx, ry, cz)
                return dict(ok=True, id=oid, x=rx, y=ry, z=cz, wall_hugged=True)
            if op == 'remove_object':
                oid = int(args[0])
                self.removed.append(oid)
                self.spawned.pop(oid, None)
                return dict(ok=True)
            return dict(ok=True)

    wh = _WallHugHost()

    class _MinimalHub(HubSetupMixin):
        def __init__(self):
            self.terminals = {}
            self._sandbox_op = wh._op

    hub = _MinimalHub()
    rec = hub._spawn_placeable_terminal(
        server_mod.SandboxServerDaemon.PLC_INFO_TERMINAL, 'mmo_kolto_tank', 'kolto_tank',
        (13.5, 20.0, 0.0), 'Sanctuary Med-Station',
        avoid_pts=[(6.0, 20.0, 0.0)],
        door_pts=[(10.5, 20.0)],
    )
    assert rec is not None
    assert math.hypot(rec['pos'][0] - 10.5, rec['pos'][1] - 20.0) >= 2.8
    assert 101 in wh.removed
    assert list(wh.spawned.keys()) == [rec['id']]


def test_retail_rim_door_links_cover_landing_bay_to_hub_corridors():
    k1_dir = ROOT / 'test-install' / 'modules'
    k2_dir = ROOT / 'games' / 'k2' / 'Modules'
    if not (k1_dir.is_dir() and k2_dir.is_dir()):
        pytest.skip('Local K1/K2 module archives not present in this checkout')

    required_k1_edges = {
        'manm26ad': {'ebo_m12aa', 'manm26ac'},
        'manm26ac': {'manm26ad', 'manm26aa', 'manm26ae'},
        'manm26aa': {'manm26ac'},
        'tat_m17ab': {'ebo_m12aa', 'tat_m17aa'},
        'tat_m17aa': {'tat_m17ab', 'tat_m17ad', 'tat_m17ag'},
        'kas_m22aa': {'ebo_m12aa', 'kas_m22ab'},
        'kas_m22ab': {'kas_m22aa', 'kas_m23aa'},
        'korr_m33aa': {'ebo_m12aa', 'korr_m33ab'},
        'korr_m33ab': {'korr_m33aa', 'korr_m35aa'},
        'tar_m02aa': {'tar_m02ac'},
        'tar_m02ac': {'tar_m02aa', 'tar_m02ab', 'tar_m02ae'},
        'tar_m02ab': {'tar_m02ac', 'tar_m03aa'},
    }
    for mod, expected_targets in required_k1_edges.items():
        links = _read_rim_module_links(k1_dir / f'{mod}.rim')
        for tgt in expected_targets:
            assert tgt in links, f'{mod}.rim missing expected retail link {tgt}: {links}'
            assert tgt in sandbox_mod.ZONE_BY_ID, f'{tgt} missing from SANDBOX_ZONES'

    required_k2_edges = {
        '201tel': {'202tel'},
        '202tel': {'201tel'},
        '501ond': {'502ond'},
        '502ond': {'501ond'},
        '601dan': {'602dan'},
        '602dan': {'601dan'},
    }
    for mod, expected_targets in required_k2_edges.items():
        links = _read_rim_module_links(k2_dir / f'{mod}.rim')
        for tgt in expected_targets:
            assert tgt in links, f'{mod}.rim missing expected retail link {tgt}: {links}'
            assert tgt in sandbox_mod.ZONE_BY_ID, f'{tgt} missing from SANDBOX_ZONES'


def test_manm26ad_strips_cutscene_sith_and_stays_safe_zone():
    with tempfile.TemporaryDirectory() as td:
        mod_root = _make_fake_mod_root(Path(td) / 'mod')
        host = FakeDedicatedHost(module='manm26ad')
        host.containers.extend([
            dict(id=8901, tag='g_darkjedi01', type='creature', hostile=True, faction=1, dead=False, pos=[410.0, 155.0, 8.0]),
            dict(id=8902, tag='g_sithtroop02', type='creature', hostile=True, faction=1, dead=False, pos=[412.0, 156.0, 8.0]),
            dict(id=8903, tag='g_sithtroop02', type='creature', hostile=True, faction=1, dead=False, pos=[414.0, 157.0, 8.0]),
            dict(id=8904, tag='g_sithtroop02', type='creature', hostile=True, faction=1, dead=False, pos=[416.0, 158.0, 8.0]),
            dict(id=8905, tag='g_sithtroop06', type='creature', hostile=True, faction=1, dead=False, pos=[418.0, 159.0, 8.0]),
            dict(id=8906, tag='ithorak', type='creature', hostile=False, faction=5, dead=False, pos=[255.0, 192.0, 8.0]),
        ])
        cfg = server_mod.SandboxServerConfig(zone_id='manm26ad', port=29310, bot_count=0).clean()
        d = server_mod.SandboxServerDaemon(mod_root, host, Path(td) / 'srv_clean', cfg, seed=1)
        d.initialize_world()
        remaining = {c['id'] for c in host.containers}
        assert {8901, 8902, 8903, 8904, 8905}.isdisjoint(remaining)
        assert 8906 in remaining
        assert d._zone_has_default_hostiles is False
        assert d._zone_is_safe() is True
        assert d.boss is None
        assert d.camps == []

        # Live daemon tick protection: hired merc, quest suspect, and trial champion with tag g_darkjedi01 survive d.step()
        host.containers.extend([
            dict(id=8910, tag='g_darkjedi01', type='creature', hostile=False, faction=2, dead=False, pos=[14.0, 12.0, 0.0]),
            dict(id=8911, tag='g_darkjedi01', type='creature', hostile=False, faction=5, dead=False, pos=[15.0, 12.0, 0.0]),
            dict(id=8912, tag='g_darkjedi01', type='creature', hostile=True, faction=1, dead=False, pos=[20.0, 20.0, 0.0]),
        ])
        d.merc_mgr.active_mercs[8910] = dict(
            id=8910, owner='Kael', role='melee', name='Echani Duelist', template='g_darkjedi01',
            is_droid=False, signature=False, level=5, pos=[14.0, 12.0, 0.0], next_upkeep_at=9e9,
        )
        d.dq_spawns['q_murder'] = dict(owner='Kael', suspect_ids=[8911])
        d.trials['Kael'] = dict(side='light', champion_id=8912, champion_name='Dark Disciple', spawned_at=0.0, missing_since=None)
        d.step()
        after_tick = {c['id'] for c in host.containers}
        assert {8906, 8910, 8911, 8912}.issubset(after_tick)
        assert {8910, 8911, 8912}.isdisjoint(d._removed_story_ids)

        # In another safe zone (e.g. manm26ab), non-hostile g_darkjedi01 without daemon tracking is never stripped by mistake
        hq_host = FakeDedicatedHost(module='manm26ab')
        hq_host.containers.append(
            dict(id=8920, tag='g_darkjedi01', type='creature', hostile=False, faction=5, dead=False, pos=[15.0, 15.0, 0.0]),
        )
        hq_cfg = server_mod.SandboxServerConfig(zone_id='manm26ab', port=29312, bot_count=0).clean()
        hq_d = server_mod.SandboxServerDaemon(mod_root, hq_host, Path(td) / 'srv_hq', hq_cfg, seed=1)
        hq_d.initialize_world()
        assert 8920 in {c['id'] for c in hq_host.containers}

        # Negative check: an untagged living hostile still marks the zone unsafe
        bad_host = FakeDedicatedHost(module='manm26ad')
        bad_host.containers.append(
            dict(id=8999, tag='rogue_sith', type='creature', hostile=True, faction=1, dead=False, pos=[260.0, 195.0, 8.0]),
        )
        bad_d = server_mod.SandboxServerDaemon(mod_root, bad_host, Path(td) / 'srv_bad', cfg, seed=1)
        bad_d.initialize_world()
        assert bad_d._zone_has_default_hostiles is True
        assert bad_d._zone_is_safe() is False


def test_slice2b2_kolto_medstation_full_hp_injured_and_combat_feedback():
    import base64
    import json

    with tempfile.TemporaryDirectory() as td:
        mod_root = _make_fake_mod_root(Path(td) / 'mod')
        host = FakeDedicatedHost(module='manm26ad')
        host.clients = [dict(
            id=7,
            name='Aria',
            guest=dict(id=200, name='Aria', level=5, xp=10000, credits=200, hp=100, maxHp=100, fp=40, maxFp=40, position=[10.0, 10.0, 0.0]),
        )]
        orig_cmd = host.cmd

        def _cmd_with_status(command):
            parts = str(command).split()
            if len(parts) >= 3 and parts[0] == 'coopsandbox' and parts[1].lower() == 'npc_status':
                host.commands.append(command)
                g = host.clients[0]['guest']
                return dict(ok=True, output=[json.dumps(dict(ok=True, id=int(g['id']), hp=int(g['hp']), maxhp=int(g['maxHp']), dead=False))])
            if len(parts) >= 2 and parts[0] == 'coopsandbox' and parts[1].lower() == 'vfx':
                host.commands.append(command)
                return dict(ok=True, output=[json.dumps(dict(ok=True))])
            return orig_cmd(command)

        host.cmd = _cmd_with_status
        cfg = server_mod.SandboxServerConfig(zone_id='manm26ad', port=29320, bot_count=0).clean()
        d = server_mod.SandboxServerDaemon(mod_root, host, Path(td) / 'srv_med', cfg, seed=1)
        d.initialize_world()

        # 1. Full HP click gives explicit scan confirmation, VFX, and private [MED-STATION] chat line.
        host.interactions.append(dict(clientId=7, player='Aria', actorId=200, targetId=501, tag='mmo_kolto_tank', role='kolto_tank'))
        d.step()
        full_spec = json.loads(base64.b64decode(host.menus_sent[-1][1]).decode('utf-8'))
        assert 'full health (100/100 HP)' in ' '.join(full_spec['text'].split())
        assert any('[MED-STATION] Aria: already at full health (100/100 HP)' in ln for ln in d.events)
        assert any(c == 'coopsandbox vfx 1011 200' for c in host.commands)

        # 2. Injured click reports exact +HP restored.
        host.clients[0]['guest']['hp'] = 45
        host.menus_sent.clear()
        d.events.clear()
        host.interactions.append(dict(clientId=7, player='Aria', actorId=200, targetId=501, tag='mmo_kolto_tank', role='kolto_tank'))
        d.step()
        heal_spec = json.loads(base64.b64decode(host.menus_sent[-1][1]).decode('utf-8'))
        assert '+55 HP to 100/100 HP' in ' '.join(heal_spec['text'].split())
        assert any('[MED-STATION] Aria: Kolto bath restored +55 HP (100/100 HP)' in ln for ln in d.events)

        # 3. Combat refusal omits VFX and surfaces combat guidance.
        def _combat_cmd(command):
            if str(command).startswith('coopsandbox rest '):
                host.commands.append(command)
                return dict(ok=True, output=[json.dumps(dict(ok=True, rested=False))])
            return _cmd_with_status(command)

        host.cmd = _combat_cmd
        host.commands.clear()
        host.menus_sent.clear()
        d.events.clear()
        host.interactions.append(dict(clientId=7, player='Aria', actorId=200, targetId=501, tag='mmo_kolto_tank', role='kolto_tank'))
        d.step()
        cbt_spec = json.loads(base64.b64decode(host.menus_sent[-1][1]).decode('utf-8'))
        assert 'active combat - full rest unavailable' in ' '.join(cbt_spec['text'].split())
        assert any('[MED-STATION] Aria: active combat detected' in ln for ln in d.events)
        assert not any(str(c).startswith('coopsandbox vfx ') for c in host.commands)


def test_slice2b2_doorway_entry_waypoint_arrival_and_edge_cases():
    import math

    with tempfile.TemporaryDirectory() as td:
        mod_root = _make_fake_mod_root(Path(td) / 'mod')
        srv_dir = Path(td) / 'cluster_srv'
        src_host = FakeDedicatedHost(module='manm26aa')
        src_host.clients = [dict(
            id=7,
            name='Aria',
            guest=dict(id=200, name='Aria', level=5, xp=10000, credits=200, hp=100, position=[1.0, 2.0, 0.0]),
        )]
        transferred = []
        cfg_src = server_mod.SandboxServerConfig(zone_id='manm26aa', port=29321, bot_count=0).clean()
        d_src = server_mod.SandboxServerDaemon(
            mod_root, src_host, srv_dir, cfg_src, seed=1,
            transfer_callback=lambda _d, ge, zid: (transferred.append((ge.get('name'), zid)), True)[1],
        )
        d_src.initialize_world()

        # Doorway transition carries LinkedTo action='from26a' into pending_entry_* before redirect.
        src_host.interactions.append(dict(
            clientId=7, player='Aria', actorId=200, targetId=910,
            tag='manm26ac', role='module_transition', action='from26a',
        ))
        d_src.step()
        assert transferred == [('Aria', 'manm26ac')]
        saved_aria = d_src._ensure_player('Aria', refresh_from_disk=True)
        assert saved_aria['pending_entry_zone'] == 'manm26ac'
        assert saved_aria['pending_entry_waypoint'] == 'from26a'

        # Destination manm26ac caches waypoints (waypoint beats door of same tag) and lands guest there.
        dst_host = FakeDedicatedHost(module='manm26ac')
        dst_host.clients = [dict(
            id=9,
            name='Aria',
            guest=dict(id=201, name='Aria', level=5, xp=10000, credits=200, hp=100, position=[0.0, 0.0, 0.0]),
        )]
        dst_host.containers.extend([
            dict(id=9201, type='door', tag='from26a', pos=[99.0, 99.0, 0.0]),
            dict(id=9202, type='waypoint', tag='from26a', pos=[42.5, 18.0, 1.5]),
        ])
        cfg_dst = server_mod.SandboxServerConfig(zone_id='manm26ac', port=29322, bot_count=0).clean()
        d_dst = server_mod.SandboxServerDaemon(mod_root, dst_host, srv_dir, cfg_dst, seed=1)
        d_dst.initialize_world()
        assert d_dst._entry_waypoints['from26a'] == (42.5, 18.0, 1.5)

        d_dst.step()
        moved_pos = dst_host.positions.get('9') or dst_host.clients[0]['guest']['position']
        assert math.hypot(moved_pos[0] - 42.5, moved_pos[1] - 18.0) <= 4.5
        cleared = d_dst._ensure_player('Aria', refresh_from_disk=True)
        assert cleared['pending_entry_zone'] == ''
        assert cleared['pending_entry_waypoint'] == ''

        # Negative 1: non-doorway travel (entry_waypoint='') clears stale pending_entry_*.
        d_src.players['Aria']['pending_entry_zone'] = 'manm26ac'
        d_src.players['Aria']['pending_entry_waypoint'] = 'from26a'
        assert d_src._travel_to_zone('Aria', 'manm26ad', guest_entry=src_host.clients[0]) is True
        assert d_src._ensure_player('Aria')['pending_entry_zone'] == ''
        assert d_src._ensure_player('Aria')['pending_entry_waypoint'] == ''

        # Negative 2: mismatching pending_entry_zone clears cleanly without moving guest.
        dst_host.positions.clear()
        dst_host.clients[0]['guest']['position'] = [5.0, 6.0, 0.0]
        d_dst.players['Aria']['pending_entry_zone'] = 'manm26ae'
        d_dst.players['Aria']['pending_entry_waypoint'] = 'from26c'
        gp = {'Aria': (5.0, 6.0, 0.0)}
        d_dst._place_arrived_guest(dst_host.clients[0], 'Aria', '9', idx=0, guest_positions=gp, prec=d_dst.players['Aria'])
        assert '9' not in dst_host.positions
        assert d_dst.players['Aria']['pending_entry_zone'] == ''
        assert d_dst.players['Aria']['pending_entry_waypoint'] == ''

        # Negative 3: unknown waypoint tag clears pending_entry_* safely without raising.
        d_dst.players['Aria']['pending_entry_zone'] = 'manm26ac'
        d_dst.players['Aria']['pending_entry_waypoint'] = 'missing_wp_tag'
        d_dst._place_arrived_guest(dst_host.clients[0], 'Aria', '9', idx=0, guest_positions=gp, prec=d_dst.players['Aria'])
        assert '9' not in dst_host.positions
        assert d_dst.players['Aria']['pending_entry_zone'] == ''
        assert d_dst.players['Aria']['pending_entry_waypoint'] == ''


def test_slice2b2_defaults_curated_vendors_and_safe_city_hud_subtitle():
    with tempfile.TemporaryDirectory() as td:
        mod_root = _make_fake_mod_root(Path(td) / 'mod')
        host = FakeDedicatedHost(module='manm26ac')
        host.clients = [dict(
            id=7,
            name='Aria',
            guest=dict(id=200, name='Aria', level=5, xp=10000, credits=200, hp=100, position=[10.0, 10.0, 0.0]),
        )]
        cfg = server_mod.SandboxServerConfig(zone_id='manm26ac', port=29323, bot_count=0).clean()
        d = server_mod.SandboxServerDaemon(mod_root, host, Path(td) / 'srv_hud', cfg, seed=1)

        rec = d._ensure_player('NewGuest')
        assert rec['ship_planet'] == sandbox_mod.DEFAULT_HUB_ZONE_ID == 'manm26ad'
        assert rec['pending_entry_zone'] == ''
        assert rec['pending_entry_waypoint'] == ''
        legacy = {'name': 'Legacy'}
        server_mod.SandboxServerDaemon._apply_defaults(legacy)
        assert legacy['ship_planet'] == 'manm26ad'
        assert legacy['pending_entry_zone'] == ''
        assert legacy['pending_entry_waypoint'] == ''

        for sp_id in ('manm26ad', 'tat_m17ab', '501ond', 'manm26aa', 'tat_m17aa'):
            assert sp_id in vendors_mod.CURATED_HUB_VENDORS, sp_id
            assert vendors_mod.CURATED_HUB_VENDORS[sp_id].vendor_id == f'hub_{sp_id}'

        import base64
        import json

        # Safe non-hub city connector (manm26ac) displays safe city subtitle instead of HOSTILE ZONE.
        d.zone = sandbox_mod.ZONE_BY_ID['manm26ac']
        d.initialize_world()
        d._publish_mmo_hud(host.clients, {}, 1.0)
        hud_ac = json.loads(base64.b64decode(host.hud_updates[-1]).decode('utf-8'))
        assert hud_ac['sn'] is True
        assert hud_ac['od'] == 'Safe city sector - PvP disabled'
        assert 'HOSTILE' not in hud_ac['od']

        # Safe hub (manm26ad) keeps terminal prompt.
        d.zone = sandbox_mod.ZONE_BY_ID['manm26ad']
        d._publish_mmo_hud(host.clients, {}, 10.0)
        hud_ad = json.loads(base64.b64decode(host.hud_updates[-1]).decode('utf-8'))
        assert hud_ad['sn'] is True
        assert hud_ad['od'] == 'Safe hub: use the terminals'

        # Hostile wilds (tat_m18aa) keeps HOSTILE ZONE subtitle.
        d.zone = sandbox_mod.ZONE_BY_ID['tat_m18aa']
        d._publish_mmo_hud(host.clients, {}, 20.0)
        hud_wild = json.loads(base64.b64decode(host.hud_updates[-1]).decode('utf-8'))
        assert hud_wild['sn'] is False
        assert hud_wild['od'] == 'HOSTILE ZONE - PvP & Bosses active!'


def test_entry_waypoint_elevated_walkmesh_recovery_and_void_guard():
    import json

    with tempfile.TemporaryDirectory() as td:
        mod_root = _make_fake_mod_root(Path(td) / 'mod')
        host = FakeDedicatedHost(module='manm26ac')
        host.clients = [dict(
            id=9,
            name='Aria',
            guest=dict(id=201, name='Aria', level=5, xp=10000, credits=200, hp=100, position=[-105.88, 25.30, 57.50]),
        )]
        orig_cmd = host.cmd
        z_probes = []
        mode = {'kind': 'elevated_floor'}

        def _probe_cmd(command):
            parts = str(command).split()
            if len(parts) >= 5 and parts[0] == 'coopsandbox' and parts[1].lower() == 'safe_point':
                px, py, pz = float(parts[2]), float(parts[3]), float(parts[4])
                z_probes.append(pz)
                if mode['kind'] == 'elevated_floor':
                    on_mesh = pz >= 50.0
                    rz = 57.50 if on_mesh else pz
                    return dict(ok=True, output=[json.dumps(dict(ok=True, x=px, y=py, z=rz, clearance=1.2, on_walkmesh=on_mesh))])
                if mode['kind'] == 'always_off':
                    return dict(ok=True, output=[json.dumps(dict(ok=True, x=px, y=py, z=pz, clearance=0.0, on_walkmesh=False))])
                if mode['kind'] == 'drift_far':
                    return dict(ok=True, output=[json.dumps(dict(ok=True, x=px + 13.0, y=py, z=57.50, clearance=1.2, on_walkmesh=True))])
            return orig_cmd(command)

        host.cmd = _probe_cmd
        cfg = server_mod.SandboxServerConfig(zone_id='manm26ac', port=29324, bot_count=0).clean()
        d = server_mod.SandboxServerDaemon(mod_root, host, Path(td) / 'srv_z', cfg, seed=1)
        d.initialize_world()
        d._vanilla_entry_pos = (-100.0, 20.0, 57.50)
        d._entry_waypoints = {'from26a': (-103.58, 23.90, 7.50)}

        # 1. Retail manm26ac from26a stored at z=7.50 probes elevated floor (z=57.50) and recovers cleanly.
        d._ensure_player('Aria')
        d.players['Aria']['pending_entry_zone'] = 'manm26ac'
        d.players['Aria']['pending_entry_waypoint'] = 'from26a'
        gp = {'Aria': (-105.88, 25.30, 57.50)}
        d._place_arrived_guest(host.clients[0], 'Aria', '9', idx=0, guest_positions=gp, prec=d.players['Aria'])
        assert host.positions['9'][2] == 57.50
        assert any(z < 50.0 for z in z_probes) and any(z >= 50.0 for z in z_probes)
        assert d.players['Aria']['pending_entry_zone'] == ''
        assert d.players['Aria']['pending_entry_waypoint'] == ''

        # 2. If every candidate Z is off walkmesh, never drop the player into black void.
        host.positions.clear()
        mode['kind'] = 'always_off'
        d.players['Aria']['pending_entry_zone'] = 'manm26ac'
        d.players['Aria']['pending_entry_waypoint'] = 'from26a'
        d._place_arrived_guest(host.clients[0], 'Aria', '9', idx=0, guest_positions=gp, prec=d.players['Aria'])
        assert '9' not in host.positions
        assert d.players['Aria']['pending_entry_zone'] == ''
        assert d.players['Aria']['pending_entry_waypoint'] == ''

        # 3. Excessive XY drift (> 10.0m) rejects teleport into another room.
        mode['kind'] = 'drift_far'
        assert d._resolve_walkmesh_entry_point((-103.58, 23.90, 7.50)) is None
        d.players['Aria']['pending_entry_zone'] = 'manm26ac'
        d.players['Aria']['pending_entry_waypoint'] = 'from26a'
        d._place_arrived_guest(host.clients[0], 'Aria', '9', idx=0, guest_positions=gp, prec=d.players['Aria'])
        assert '9' not in host.positions

