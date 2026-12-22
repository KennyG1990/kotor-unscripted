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

