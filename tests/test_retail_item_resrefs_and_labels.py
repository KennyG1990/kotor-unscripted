"""Permanent regression & binary K1/K2 chitin.key + dialog.tlk verification for retail item resrefs and labels."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import ailive_negotiate as neg_mod  # noqa: E402
from kotor_player2 import dynamic_quests as dq_mod  # noqa: E402
from kotor_player2 import mmo_crafting as craft_mod  # noqa: E402
from kotor_player2 import mmo_economy as econ_mod  # noqa: E402
from kotor_player2 import mmo_ship_fleet as fleet_mod  # noqa: E402
from kotor_player2 import mmo_vendors as vendors_mod  # noqa: E402
from kotor_player2 import sandbox as sandbox_mod  # noqa: E402
from kotor_player2 import sandbox_server as server_mod  # noqa: E402
from kotor_player2 import trade as trade_mod  # noqa: E402

sys.path.insert(0, str(ROOT / 'tests'))
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


def test_retail_item_resrefs_and_labels_invariants_without_game_files():
    # 1. Economy catalogs use true Advanced Medpac (02) and true K2 Padawan Robe (a_robe_02).
    for cat in (econ_mod.K1_CATALOG, econ_mod.K2_CATALOG):
        adv = next(it for it in cat if it.code == 'advmed')
        assert adv.resref == 'g_i_medeqpmnt02' and adv.name == 'Advanced Medpac'
    k2_robe = next(it for it in econ_mod.K2_CATALOG if it.code == 'jedirobe')
    assert k2_robe.resref == 'a_robe_02'

    # 2. Consumable recipes map to true K1/K2 resrefs (zero Antidote Kit / swapped stim / Echani Shield).
    rcp = craft_mod.CONSUMABLE_RECIPES
    assert rcp['alacrity_stim']['k1_resref'] == 'g_i_adrnaline002' and rcp['alacrity_stim']['k2_resref'] == 'g_i_adrnaline002'
    assert rcp['life_support_pack']['k1_resref'] == 'g_i_medeqpmnt03' and rcp['life_support_pack']['k2_resref'] == 'g_i_medeqpmnt03'
    assert rcp['hyper_alacrity']['k1_resref'] == 'g_i_adrnaline005' and rcp['hyper_alacrity']['k2_resref'] == 'g_i_adrnaline005'
    assert rcp['hyper_strength']['k1_resref'] == 'g_i_adrnaline004' and rcp['hyper_strength']['k2_resref'] == 'g_i_adrnaline004'
    assert rcp['verpine_shield']['k1_resref'] == 'g_i_frarmbnds09' and rcp['verpine_shield']['k2_resref'] == 'a_shield_07'

    # 3. trade.KNOWN_K1_ITEMS & _DISCIPLINE_HINT fixes.
    known = trade_mod.KNOWN_K1_ITEMS
    for ghost in ('g_w_plsmgren01', 'g_w_vibrosword01', 'g_w_vbldblswd01', 'g_i_pazcard001', 'g_i_pazcard018'):
        assert ghost not in known
    assert known['g_w_firegren001'] == 'Plasma Grenade'
    assert known['g_w_adhsvgren001'] == 'Adhesive Grenade'
    assert known['g_a_class8005'] == "Calo Nord's Battle Armor"
    assert known['g_w_vbroswrd01'] == 'Vibrosword'
    assert known['g_w_vbrdblswd01'] == 'Vibro Double-Blade'
    assert known['g_i_pazcard_001'] == 'Pazaak Card +1'
    assert known['g_i_pazcard_018'] == 'Pazaak Card +/-6'
    assert any(h in 'g_w_vbrdblswd01' for h in trade_mod._DISCIPLINE_HINT['two_blades'])

    # 4. Dynamic quests, starter Jedi classes, and AI negotiation values never pair Antidote Kit with Advanced Medpac.
    for reward_tbl in (dq_mod.QUEST_REWARD_ITEMS, dq_mod.K2_QUEST_REWARD_ITEMS):
        assert ('g_i_medeqpmnt04', 'Advanced Medpac') not in reward_tbl
        assert ('g_i_medeqpmnt02', 'Advanced Medpac') in reward_tbl
    for cls in sandbox_mod.SANDBOX_CLASSES:
        assert 'a_robe_01' not in cls.armor_candidates
        assert 'g_i_medeqpmnt04' not in cls.kit
    for adv in sandbox_mod.ADVANCED_CLASS_SPECS.values():
        assert 'g_i_medeqpmnt04' not in adv['items']
    assert neg_mod.DEFAULT_ITEM_VALUES['g_i_medeqpmnt02'] > neg_mod.DEFAULT_ITEM_VALUES['g_i_medeqpmnt04']

    # 5. Anti-arbitrage Kolto Crate & medpac bid caps hold across 0.25x..5.0x for all three medpac/antidote resrefs.
    for mult in (0.25, 0.5, 0.75, 1.0, 1.25, 2.0, 5.0):
        crys_bid = max(vendors_mod.max_npc_bid(c, price_multiplier=mult) for c in econ_mod.KOLTO_STARTER_CRYSTALS)
        for med_tpl in ('g_i_medeqpmnt02', 'g_i_medeqpmnt03', 'g_i_medeqpmnt04'):
            bid = vendors_mod.max_npc_bid(med_tpl, price_multiplier=mult)
            assert bid <= 96
            assert crys_bid + bid < 200, (med_tpl, mult, crys_bid, bid)

    with tempfile.TemporaryDirectory() as td:
        mod_root = _make_fake_mod_root(Path(td) / 'mod')
        for mult in (0.25, 1.0, 5.0):
            host = FakeDedicatedHost(module='ebn_m46ab')
            cfg = server_mod.SandboxServerConfig(
                zone_id='ship_leviathan_cmd', port=29110, bot_count=0, vendor_price_multiplier=mult,
            ).clean()
            d = server_mod.SandboxServerDaemon(mod_root, host, Path(td) / f'srv_{mult}', cfg, seed=1)
            d.initialize_world()
            g_capt = dict(id=7, name='Capt', guest=dict(id=200, name='Capt', level=10, credits=5000))
            for _ in range(3):
                fleet_mod.hire_or_promote_crew(d, g_capt, 'Capt', 'medic')
                fleet_mod.upgrade_deck_bay(d, g_capt, 'Capt', 'ship_leviathan_cmd', 'medbay')
            cost, _ = fleet_mod.medpac_requisition_cost(d, 'Capt', 200)
            for med_tpl in ('g_i_medeqpmnt02', 'g_i_medeqpmnt04'):
                sell_sum = econ_mod.sell_value_for(med_tpl, price_multiplier=mult) + econ_mod.sell_value_for('g_w_sbrcrstl01', price_multiplier=mult)
                assert cost > sell_sum, (med_tpl, mult, cost, sell_sum)


def test_retail_binary_chitin_key_and_dialog_tlk_exact_match():
    k1_dir = ROOT / 'test-install'
    k2_dir = ROOT / 'games' / 'k2'
    if not (k1_dir / 'chitin.key').is_file() or not (k2_dir / 'chitin.key').is_file():
        pytest.skip('Retail K1/K2 chitin.key directories unavailable in test environment')

    from pykotor.extract.installation import Installation
    from pykotor.resource.formats.tlk import read_tlk
    from pykotor.resource.generics.uti import read_uti
    from pykotor.resource.type import ResourceType

    k1 = Installation(k1_dir)
    k2 = Installation(k2_dir)
    tlk1 = read_tlk(k1_dir / 'dialog.tlk')
    tlk2 = read_tlk(k2_dir / 'dialog.tlk')
    k1_uti = {r.resname().lower(): r for r in k1.chitin_resources() if r.restype() == ResourceType.UTI}
    k2_uti = {r.resname().lower(): r for r in k2.chitin_resources() if r.restype() == ResourceType.UTI}

    def _tlk_name(pool, tlk, resref: str):
        r = pool.get(resref.lower())
        assert r is not None, f'Missing binary UTI {resref!r}'
        u = read_uti(r.data())
        nm = tlk.get(u.name.stringref).text if u.name.stringref >= 0 else str(u.name)
        return nm.strip(), u

    # 1. Every single entry in trade.KNOWN_K1_ITEMS exists in K1 chitin.key AND matches K1 dialog.tlk verbatim.
    for ref, label in trade_mod.KNOWN_K1_ITEMS.items():
        real_name, _ = _tlk_name(k1_uti, tlk1, ref)
        assert real_name.lower() == label.strip().lower(), f'{ref}: {label!r} != {real_name!r}'

    # 2. K1_CATALOG & K2_CATALOG resrefs exist in their native game AND advmed/jedirobe point to real equippable UTIs.
    for item in econ_mod.K1_CATALOG:
        assert item.resref.lower() in k1_uti
    for item in econ_mod.K2_CATALOG:
        assert item.resref.lower() in k2_uti
    assert 'advanced medpac' in _tlk_name(k1_uti, tlk1, 'g_i_medeqpmnt02')[0].lower()
    assert 'advanced medpac' in _tlk_name(k2_uti, tlk2, 'g_i_medeqpmnt02')[0].lower()
    robe_name, robe_uti = _tlk_name(k2_uti, tlk2, 'a_robe_02')
    assert robe_uti.base_item == 35 and 'padawan robe' in robe_name.lower()

    # 3. Corrected CONSUMABLE_RECIPES match retail K1 & K2 dialog.tlk item names.
    expected_tlk = {
        'alacrity_stim': 'adrenal alacrity',
        'life_support_pack': 'life support pack',
        'hyper_alacrity': 'hyper-adrenal alacrity',
        'hyper_strength': 'hyper-adrenal strength',
        'verpine_shield': 'verpine prototype shield',
    }
    for key, substr in expected_tlk.items():
        spec = craft_mod.CONSUMABLE_RECIPES[key]
        k1_nm, _ = _tlk_name(k1_uti, tlk1, spec['k1_resref'])
        k2_nm, _ = _tlk_name(k2_uti, tlk2, spec['k2_resref'])
        assert substr in k1_nm.lower(), (key, spec['k1_resref'], k1_nm)
        assert substr in k2_nm.lower(), (key, spec['k2_resref'], k2_nm)


def test_guardian_force_jump_feat_and_k2_advanced_class_gear():
    import inspect
    from kotor_player2 import flashpoint as flashpoint_mod

    # 1. Guardian uses FEAT_FORCE_JUMP = 101 instead of cut stub SPELL_FORCE_JUMP = 21.
    assert sandbox_mod.FEAT_FORCE_JUMP == 101
    assert not hasattr(sandbox_mod, 'SPELL_FORCE_JUMP')
    guardian = sandbox_mod.CLASS_BY_KEY['guardian']
    assert sandbox_mod.FEAT_FORCE_JUMP in guardian.feats
    assert 21 not in guardian.spells

    # 2. All 6 ADVANCED_CLASS_SPECS carry binary-verified K2 equivalents via class_items_for_epoch.
    assert sandbox_mod.class_items_for_epoch(None, 'k2') == ()
    for key, spec in sandbox_mod.ADVANCED_CLASS_SPECS.items():
        k1_items = sandbox_mod.class_items_for_epoch(spec, 'k1')
        k2_items = sandbox_mod.class_items_for_epoch(spec, 'k2')
        assert k1_items == tuple(spec['items'])
        assert k2_items == tuple(spec['k2_items'])
        assert len(k2_items) == len(k1_items), key

    # 3. _apply_build_to_actor falls back from g_i_frarmbnds01 -> a_shield_01 and never raises when both fail.
    class _BuildHost:
        def __init__(self, fail_templates):
            self.fail_templates = set(fail_templates)
            self.cmds = []

        def cmd(self, line: str) -> str:
            self.cmds.append(line)
            if line.startswith('giveloot '):
                tpl = line.split()[-1]
                if tpl in self.fail_templates:
                    raise RuntimeError(f'missing template: {tpl}')
            return ''

    fb_host = _BuildHost({'g_i_frarmbnds01'})
    res_fb = sandbox_mod._apply_build_to_actor(fb_host, 12, guardian)
    assert 'a_shield_01' in res_fb['kit']
    assert 'g_i_frarmbnds01' not in res_fb['kit']

    miss_host = _BuildHost({'g_i_frarmbnds01', 'a_shield_01'})
    res_miss = sandbox_mod._apply_build_to_actor(miss_host, 12, guardian)
    assert 'g_i_frarmbnds01' not in res_miss['kit']
    assert 'a_shield_01' not in res_miss['kit']

    # 4. _promote_player_class selects K1 items on K1 zones and K2 items on K2 zones.
    with tempfile.TemporaryDirectory() as td:
        mod_root = _make_fake_mod_root(Path(td) / 'mod')
        host_k1 = FakeDedicatedHost(module='manm26aa')
        host_k1.clients = [dict(id=7, name='Bastila', guest=dict(id=200, name='Bastila', level=10, classes=[{'clazz': 0, 'level': 10}]))]
        cfg_k1 = server_mod.SandboxServerConfig(galaxy_mode='combined', zone_id='manm26aa').clean()
        d_k1 = server_mod.SandboxServerDaemon(mod_root, host_k1, Path(td) / 'srv_k1', cfg_k1, seed=1)
        guest_k1 = host_k1.clients[0]
        promo_k1 = d_k1._promote_player_class('Bastila', guest_k1, 'guardian')
        assert promo_k1['promoted'] is True
        expected_k1 = ','.join(sandbox_mod.ADVANCED_CLASS_SPECS['guardian']['items'])
        assert f'coopsandbox grant 7 0 0 {expected_k1}' in host_k1.commands

        host_k2 = FakeDedicatedHost(module='401dxn')
        host_k2.clients = [dict(id=8, name='Atton', guest=dict(id=201, name='Atton', level=10, classes=[{'clazz': 2, 'level': 10}]))]
        cfg_k2 = server_mod.SandboxServerConfig(galaxy_mode='combined', zone_id='401dxn').clean()
        d_k2 = server_mod.SandboxServerDaemon(mod_root, host_k2, Path(td) / 'srv_k2', cfg_k2, seed=1)
        guest_k2 = host_k2.clients[0]
        promo_k2 = d_k2._promote_player_class('Atton', guest_k2, 'bounty_hunter')
        assert promo_k2['promoted'] is True
        expected_k2 = ','.join(sandbox_mod.ADVANCED_CLASS_SPECS['bounty_hunter']['k2_items'])
        assert f'coopsandbox grant 8 0 0 {expected_k2}' in host_k2.commands

        neg = d_k2._promote_player_class('Atton', guest_k2, 'nonexistent_class')
        assert neg['promoted'] is False

    # 5. Raid UTC structural check: RevanApex BEACONS + Leviathan/StarForge/TrayusCore fixes.
    beacons = {b[0]: b[4] for b in flashpoint_mod.RevanApexRaidEncounterManager.BEACONS}
    assert beacons['star_forge'][0] == 'npc_v_malak'
    assert beacons['ravager'][0] == 'g_dark_jed01m'
    assert beacons['malachor'][0] == 'g_sithass01'
    assert beacons['rift'][0] == 'hssiss'

    for cls_obj in (
        flashpoint_mod.LeviathanRaidEncounterManager,
        flashpoint_mod.StarForgeRaidEncounterManager,
        flashpoint_mod.TrayusCoreRaidEncounterManager,
    ):
        src = inspect.getsource(cls_obj)
        assert 'k_sta_assault4' not in src
        assert 'n_sithappren001' not in src
    lev_src = inspect.getsource(flashpoint_mod.LeviathanRaidEncounterManager)
    assert "'n_admrlsaulkar'" in lev_src
    sf_src = inspect.getsource(flashpoint_mod.StarForgeRaidEncounterManager)
    assert "'g_assaultdroid03'" in sf_src
    assert "'n_sithappren'" in sf_src
    tr_src = inspect.getsource(flashpoint_mod.TrayusCoreRaidEncounterManager)
    assert "'n_darthsion'" in tr_src
    assert "'n_darthtraya'" in tr_src


def test_binary_raid_boss_utcs_and_k2_class_gear_and_force_jump():
    k1_dir = ROOT / 'test-install'
    k2_dir = ROOT / 'games' / 'k2'
    if not (k1_dir / 'chitin.key').is_file() or not (k2_dir / 'chitin.key').is_file():
        pytest.skip('Retail K1/K2 chitin.key directories unavailable in test environment')

    from pykotor.extract.installation import Installation
    from pykotor.resource.formats.rim import read_rim
    from pykotor.resource.formats.twoda import read_2da
    from pykotor.resource.type import ResourceType

    from kotor_player2 import flashpoint as flashpoint_mod

    k1 = Installation(k1_dir)
    k2 = Installation(k2_dir)
    k1_uti = {r.resname().lower() for r in k1.chitin_resources() if r.restype() == ResourceType.UTI}
    k2_uti = {r.resname().lower() for r in k2.chitin_resources() if r.restype() == ResourceType.UTI}
    k1_utc = {r.resname().lower() for r in k1.chitin_resources() if r.restype() == ResourceType.UTC}
    k2_utc = {r.resname().lower() for r in k2.chitin_resources() if r.restype() == ResourceType.UTC}

    # 1. feat.2da row 101 == FORCE_JUMP and spells.2da row 21 == cut XXX stub in both K1 & K2.
    for inst, tag in ((k1, 'k1'), (k2, 'k2')):
        feat_tbl = read_2da(inst.resource('feat', ResourceType.TwoDA).data)
        spells_tbl = read_2da(inst.resource('spells', ResourceType.TwoDA).data)
        assert feat_tbl.get_row(sandbox_mod.FEAT_FORCE_JUMP).get_string('label') == 'FORCE_JUMP', tag
        assert spells_tbl.get_row(21).get_string('label') == 'FORCE_POWER_FORCE_JUMP_XXX', tag
        assert spells_tbl.get_row(21).get_string('usertype') == '-2', tag

    # 2. All ADVANCED_CLASS_SPECS items exist in K1 chitin.key and k2_items + kit fallback exist in K2 chitin.key.
    for key, spec in sandbox_mod.ADVANCED_CLASS_SPECS.items():
        for tpl in sandbox_mod.class_items_for_epoch(spec, 'k1'):
            assert tpl.lower() in k1_uti, (key, 'k1', tpl)
        for tpl in sandbox_mod.class_items_for_epoch(spec, 'k2'):
            assert tpl.lower() in k2_uti, (key, 'k2', tpl)
    for fb_tpl in sandbox_mod.KIT_ITEM_FALLBACKS.values():
        assert fb_tpl.lower() in k2_uti, fb_tpl

    # 3. Raid boss / guardian UTC templates resolve cleanly in target zone RIM or global chitin.key.
    def _rim_utcs(base_dir: Path, mod_name: str) -> set[str]:
        out = set()
        for suffix in (f'{mod_name}.rim', f'{mod_name}_s.rim'):
            rp = base_dir / 'modules' / suffix
            if rp.is_file():
                for res in read_rim(rp):
                    if res.restype == ResourceType.UTC:
                        out.add(str(res.resref).lower())
        return out

    lev_utcs = k1_utc | _rim_utcs(k1_dir, 'lev_m40ac')
    sta_utcs = k1_utc | _rim_utcs(k1_dir, 'sta_m45ad')
    nih_utcs = k2_utc | _rim_utcs(k2_dir, '852nih')
    mal_utcs = k2_utc | _rim_utcs(k2_dir, '907mal')
    kor_utcs = k2_utc | _rim_utcs(k2_dir, '711kor')

    assert 'n_admrlsaulkar' in lev_utcs
    assert 'g_assaultdroid03' in sta_utcs
    assert 'n_sithappren' in sta_utcs
    assert 'g_dark_jed01m001' in nih_utcs
    assert 'n_darthsion' in mal_utcs
    assert 'n_darthtraya' in mal_utcs
    assert 'p_kreia_evil001' in mal_utcs
    for _, _, _, _, tpls in flashpoint_mod.RevanApexRaidEncounterManager.BEACONS:
        assert any(t.lower() in kor_utcs for t in tpls), tpls


def test_placeable_models_and_droid_templates_without_game_files():
    import inspect
    import re
    from kotor_player2 import conquest as conquest_mod, flashpoint as flashpoint_mod, mmo_mercenaries as mercs_mod

    # 1. Crafting & quest placeables use real 3D KotOR props (no GlowPuddle=44, plc_noready=9, or wall button=14).
    assert craft_mod.PLC_WORKBENCH == 168
    assert craft_mod.PLC_HARVESTER == 165
    assert dq_mod.PLC_CRYSTAL == 133
    assert set(craft_mod.MATERIAL_FAMILIES.keys()).issubset(set(craft_mod.PLC_RESOURCE_VEIN_BY_FAMILY.keys()))

    forbidden = {9, 14, 44, 58, 91}
    assert craft_mod.PLC_WORKBENCH not in forbidden
    assert craft_mod.PLC_HARVESTER not in forbidden
    assert dq_mod.PLC_CRYSTAL not in forbidden
    for app in tuple(craft_mod.PLC_RESOURCE_VEINS) + tuple(craft_mod.PLC_RESOURCE_VEIN_BY_FAMILY.values()):
        assert app not in forbidden
    assert conquest_mod.PLC_CONQUEST_BEACON not in forbidden

    # 2. Flashpoint/Raid managers no longer pass 58 (JnkSwoop2) or 91 (Rubble) or nonexistent lev40_wardroid.
    fp_src = Path(flashpoint_mod.__file__).read_text(encoding='utf-8')
    term_ids = {int(m) for m in re.findall(r'_spawn_term\(\s*(\d+)', fp_src)}
    assert not (term_ids & forbidden), sorted(term_ids & forbidden)
    lev_src = inspect.getsource(flashpoint_mod.LeviathanRaidEncounterManager)
    assert "'g_wardroid02'" in lev_src
    assert 'lev40_wardroid' not in lev_src

    # 3. Droid merc templates use real K1+K2 UTCs; negative path rejects organic soldiers.
    assert 'c_drdastro01' not in mercs_mod.DROID_TEMPLATES
    assert 'g_drdmkone01' not in mercs_mod.DROID_TEMPLATES
    assert 'c_drdastro' in mercs_mod.DROID_TEMPLATES
    assert 'c_drdmkone' in mercs_mod.DROID_TEMPLATES
    assert mercs_mod.is_droid_merc(tpl='c_drdastro') is True
    assert mercs_mod.is_droid_merc(tpl='g_sithtroop01') is False


def test_binary_placeables_2da_mdls_and_droid_utcs_k1_k2():
    k1_dir = ROOT / 'test-install'
    k2_dir = ROOT / 'games' / 'k2'
    if not (k1_dir / 'chitin.key').is_file() or not (k2_dir / 'chitin.key').is_file():
        pytest.skip('Retail K1/K2 chitin.key directories unavailable in test environment')

    from pykotor.extract.installation import Installation
    from pykotor.resource.formats.mdl import read_mdl
    from pykotor.resource.formats.twoda import read_2da
    from pykotor.resource.type import ResourceType

    from kotor_player2 import conquest as conquest_mod, mmo_mercenaries as mercs_mod

    k1 = Installation(k1_dir)
    k2 = Installation(k2_dir)
    k1_plc = read_2da(k1.resource('placeables', ResourceType.TwoDA).data)
    k2_plc = read_2da(k2.resource('placeables', ResourceType.TwoDA).data)
    k1_mdl = {r.resname().lower() for r in k1.chitin_resources() if r.restype() == ResourceType.MDL}
    k2_mdl = {r.resname().lower() for r in k2.chitin_resources() if r.restype() == ResourceType.MDL}
    k1_utc = {r.resname().lower() for r in k1.chitin_resources() if r.restype() == ResourceType.UTC}
    k2_utc = {r.resname().lower() for r in k2.chitin_resources() if r.restype() == ResourceType.UTC}

    def _mesh_dz(inst: Installation, mdl_name: str) -> float:
        r_mdl = inst.resource(mdl_name, ResourceType.MDL)
        r_mdx = inst.resource(mdl_name, ResourceType.MDX)
        assert r_mdl is not None, mdl_name
        m = read_mdl(r_mdl.data, source_ext=r_mdx.data if r_mdx else None)
        zs: list[float] = []

        def _walk(node, oz: float):
            pz = oz + node.position.z
            if node.mesh and node.mesh.vertex_positions:
                for v in node.mesh.vertex_positions:
                    zs.append(pz + v.z)
            for ch in node.children:
                _walk(ch, pz)

        _walk(m.root, 0.0)
        return (max(zs) - min(zs)) if zs else 0.0

    bad_mdls = {'plc_noready', 'plc_glowpudl', 'plc_jnkswpb2', 'plc_rubble'}
    plc_ids = sorted(
        {
            craft_mod.PLC_WORKBENCH,
            craft_mod.PLC_HARVESTER,
            *craft_mod.PLC_RESOURCE_VEINS,
            *craft_mod.PLC_RESOURCE_VEIN_BY_FAMILY.values(),
            dq_mod.PLC_CORPSE,
            dq_mod.PLC_METAL_CASE,
            dq_mod.PLC_COMP_PANEL,
            dq_mod.PLC_FOOTLOCKER,
            dq_mod.PLC_CRYSTAL,
            conquest_mod.PLC_CONQUEST_BEACON,
            23, 53, 67, 92, 93, 103, 107, 122, 133, 147, 151, 154,
        }
    )
    for pid in plc_ids:
        r1 = k1_plc.get_row(pid)
        r2 = k2_plc.get_row(pid)
        l1 = r1.get_string('label').strip()
        l2 = r2.get_string('label').strip()
        m1 = r1.get_string('modelname').strip().lower()
        m2 = r2.get_string('modelname').strip().lower()
        assert l1 and l1 == l2, (pid, l1, l2)
        assert m1 and m1 == m2 and m1 not in bad_mdls, (pid, m1, m2)
        assert m1 in k1_mdl and m2 in k2_mdl, (pid, m1)
        dz = _mesh_dz(k1, m1)
        min_dz = (
            0.08
            if pid == dq_mod.PLC_METAL_CASE
            else (0.20 if pid == dq_mod.PLC_CORPSE else 0.35)
        )
        assert dz >= min_dz, (pid, m1, dz)

    assert 'g_wardroid02' in k1_utc and 'g_wardroid02' in k2_utc
    for dtpl in sorted(mercs_mod.DROID_TEMPLATES):
        assert dtpl in k1_utc, dtpl
        if dtpl != 'p_t3m4':
            assert dtpl in k2_utc, dtpl
