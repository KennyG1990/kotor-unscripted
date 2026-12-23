"""Unit, OPSEC/lane boundary, persistence, and .NET 10 integration tests for SIM-2 (`#611`)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import random
import sys
from types import SimpleNamespace
import pytest

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
for _p in (ROOT, TESTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import (  # noqa: E402
    ailive_cards as cards_mod,
    ailive_compiler as compiler_mod,
    sandbox as sandbox_mod,
    sandbox_cluster as cluster_mod,
    sandbox_server as srv_mod,
    story_director as story_mod,
)
from kotor_player2.society_sim import (  # noqa: E402
    HUB_PILOT_ZONES,
    HubMemoryAdapter,
    build_hub_memory_manifest,
    resolve_cli_dll,
)
from kotor_player2.society_sim.hub_memory import (  # noqa: E402
    OPSEC_BLOCKED_ROLES,
    OPSEC_BLOCKED_TIERS,
    _sanitize_prose_for_prompt,
)
from kotor_player2.society_sim.client import (  # noqa: E402
    SocietySimClient,
    checkpoint_lock_held,
    quarantine_corrupt_checkpoint,
)
from kotor_player2.world_director.world_cues import WorldCuesMixin  # noqa: E402
from test_dynamic_quests_and_origins import ChatCapableHost  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402


FORBIDDEN_WIRE_TOKENS = (
    'kotor', 'tar_m02aa', 'danm13', 'tat_m17aa', 'jedi', 'sith',
    'credits', 'lightsaber', 'krayt', 'cluster.db',
    'p2legend_hq_jedi_leader', 'p2legend_hq_jedi_officer', 'p2legend_hq_jedi_secret',
    'revan_player_name', 'darth_secret',
)


def _require_or_skip_dll() -> Path:
    dll = resolve_cli_dll()
    if dll is None:
        if os.environ.get('KOTOR_REQUIRE_SOCIETY_SIM') == '1':
            pytest.fail('local/society_sim/SocietySim.Cli.dll not staged while KOTOR_REQUIRE_SOCIETY_SIM=1.')
        pytest.skip('local/society_sim/SocietySim.Cli.dll not staged; build snapshot first.')
    return dll


class _HubFakeHost:
    def __init__(self, module: str = 'danm13') -> None:
        self.module = module
        self.said: list[str] = []
        self.barks: list[tuple[int, str]] = []
        self.ops: list[str] = []
        self.clients: list[dict] = []

    def cmd(self, text: str) -> dict:
        self.ops.append(str(text))
        return {'ok': True}


class _MiniHubDaemon:
    """Isolated hub daemon stub compatible with WorldCuesMixin & StoryDirector."""

    def __init__(self, server_dir: Path, *, zone_id: str = 'danm13', enabled: bool = True, shard_key: str = '') -> None:
        self.server_dir = Path(server_dir)
        self.server_dir.mkdir(parents=True, exist_ok=True)
        self.zone = sandbox_mod.ZONE_BY_ID[zone_id]
        self.config = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            society_sim_enabled=enabled,
            ai_provider='player2',
            bot_count=0,
        ).clean()
        if shard_key:
            self.shard_key = shard_key
        self.host = _HubFakeHost(module=zone_id)
        self.events: list[str] = []
        self.districts = {'Central Courtyard': (0.0, 0.0, 0.0), 'Market Concourse': (28.0, 6.0, 0.0)}
        self.hub_legends = {
            'p2legend_hq_jedi_leader': {
                'id': 101, 'tag': 'p2legend_hq_jedi_leader', 'name': 'Master Vandar',
                'role': 'leader', 'faction_id': 'jedi_order', 'title': 'Council Master',
            },
            'p2legend_hq_jedi_officer': {
                'id': 102, 'tag': 'p2legend_hq_jedi_officer', 'name': 'Knight Belaya',
                'role': 'officer', 'faction_id': 'jedi_order', 'title': 'Enclave Warden',
            },
            'p2legend_hq_jedi_secret': {
                'id': 103, 'tag': 'p2legend_hq_jedi_secret', 'name': 'Keeper Zhar',
                'role': 'secret', 'faction_id': 'jedi_order', 'title': 'Vault Keeper',
            },
        }
        self.npc_cards = cards_mod.NpcCardStore(self.server_dir / 'npc_cards')
        self.players: dict[str, dict] = {}
        self._dirty_players: set[str] = set()
        self.world_news = None
        self.society_sim = None
        self.hub_memory_sim = None
        self.board_offers: list[dict] = []
        self.rng = random.Random(11)

    def _log_admin(self, msg: str) -> None:
        self.events.append(str(msg))

    def _ensure_player(self, pname: str, *, mark_dirty: bool = False) -> dict:
        key = str(pname or 'Guest')
        if mark_dirty:
            self._dirty_players.add(key)
        if key not in self.players:
            self.players[key] = {
                'name': key, 'class_key': 'guardian', 'last_level': 6,
                'alignment': 55, 'affiliations': ['jedi_order'], 'reputation': {'jedi_order': 80},
                'npc_opinions': {}, 'chronicle': {'act': 'Act I', 'act_title': 'Opening', 'deeds': []},
            }
        return self.players[key]

    def _effective_level(self, guest_entry: dict) -> int:
        return int((guest_entry or {}).get('level') or 6)

    def _sandbox_op(self, *args) -> None:
        self.host.ops.append(' '.join(str(a) for a in args))

    def _say(self, msg: str) -> None:
        self.host.said.append(str(msg))

    def _save_players(self) -> None:
        self._dirty_players.clear()

    def _check_quest_inventory_item(self, *_args, **_kwargs) -> bool:
        return False


def _make_minimal_dossier(npc_name: str = 'Master Vandar', player_name: str = 'Aria') -> dict:
    return {
        'zone_id': 'danm13',
        'zone_label': 'Dantooine Enclave',
        'planet': 'Dantooine',
        'speech': 'Any word from the courtyard?',
        'npc': {
            'id': 101, 'name': npc_name, 'role': 'leader', 'title': 'Council Master',
            'faction_id': 'jedi_order', 'opinion': 10, 'memory': [], 'message': '',
        },
        'player': {
            'name': player_name, 'level': 6, 'alignment': 60, 'alignment_label': 'Light',
            'act': 'Act I', 'act_title': 'Arrival', 'affiliations': ['jedi_order'],
            'faction_standing': {'jedi_order': 80}, 'recent_deeds': [], 'active_nemeses': [],
        },
        'active_quests': [], 'board_offers': [], 'frontier_offers': [], 'rival_conflicts': [],
        'held_secrets': [], 'recalled_memories': [], 'rejection_receipts': [],
    }


def test_hub_defaults_and_compiler_off_by_default_parity() -> None:
    cfg = srv_mod.SandboxServerConfig(zone_id='danm13').clean()
    assert cfg.society_sim_enabled is False
    assert {'tar_m02aa', 'danm13', 'tat_m17aa'}.issubset(HUB_PILOT_ZONES)
    assert {'operational', 'strategic', 'crown'}.issubset(OPSEC_BLOCKED_TIERS)

    dossier_a = _make_minimal_dossier()
    dossier_b = _make_minimal_dossier()
    comp_a = compiler_mod.compile_npc_prompt(dossier_a, max_chars=2200)
    comp_b = compiler_mod.compile_npc_prompt(dossier_b, max_chars=2200)
    assert comp_a['system_prompt'] == comp_b['system_prompt']
    assert comp_a['skipped_reasons'].get('sim_witness_context') == 'no_sim_witness'
    assert 'WITNESSED CHRONICLE:' not in comp_a['system_prompt']

    dossier_with_sim = _make_minimal_dossier()
    long_summary = 'mood=alert | [witnessed] ' + ('A ' * 180)
    dossier_with_sim['sim_witness_context'] = long_summary
    comp_sim = compiler_mod.compile_npc_prompt(dossier_with_sim, max_chars=2400)
    assert 'sim_witness_context' in comp_sim['included_blocks']
    assert 'WITNESSED CHRONICLE:' in comp_sim['system_prompt']
    witness_lines = [ln for ln in comp_sim['system_prompt'].splitlines() if ln.startswith('WITNESSED CHRONICLE:')]
    assert len(witness_lines) == 1
    assert len(witness_lines[0]) <= 220

    # Dense HQ leader dossier matching live danm13 workload MUST retain sim_witness_context at max_chars=2200
    dense_dossier = _make_minimal_dossier()
    dense_dossier.update({
        'area_text': 'AREA GUIDE: Courtyard, Jedi Council Chambers, Training Annex, Quartermaster Alcove, Docking Gate. ' * 3,
        'world_news': 'A major threat stirred near the ancient grove while pilgrims gathered in the main hall.',
        'available_offers': [
            {'title': 'Patrol the Outer Courtyard Perimeter', 'archetype': 'patrol'},
            {'title': 'Audit Enclave Supply Caravans', 'archetype': 'escort'},
        ],
        'can_adjust_tariff': True,
        'tariff_pct': 5.0,
        'zone_owner': 'jedi_order',
        'sim_witness_context': '[witnessed] An armed threat was spotted near the central plaza.',
    })
    dense_comp = compiler_mod.compile_npc_prompt(dense_dossier, max_chars=2200)
    assert 'sim_witness_context' in dense_comp['included_blocks']
    assert 'budget_trimmed' != dense_comp['skipped_reasons'].get('sim_witness_context')
    assert 'WITNESSED CHRONICLE:' in dense_comp['system_prompt']

    scrubbed = _sanitize_prose_for_prompt('local_0001 saw visitor_0002 near site_plaza and site_market (obs_12_3, aff_4_9)')
    assert 'local_0001' not in scrubbed and 'visitor_0002' not in scrubbed
    assert 'site_plaza' not in scrubbed and 'site_market' not in scrubbed
    assert 'obs_12_3' not in scrubbed and 'aff_4_9' not in scrubbed
    assert 'a local contact' in scrubbed and 'the central plaza' in scrubbed


def test_opsec_blocking_and_secret_role_isolation(tmp_path: Path) -> None:
    dll = _require_or_skip_dll()
    daemon = _MiniHubDaemon(tmp_path, zone_id='danm13', enabled=True)
    adapter = HubMemoryAdapter(daemon, cli_dll=dll)
    daemon.hub_memory_sim = adapter
    try:
        assert adapter.degraded is False
        # Routine witness picking must exclude role='secret'
        picked = adapter._pick_witness_keys(daemon, limit=5)
        assert 'p2legend_hq_jedi_leader' in picked
        assert 'p2legend_hq_jedi_officer' in picked
        assert 'p2legend_hq_jedi_secret' not in picked

        # Every OPSEC tier is blocked from touching Society Sim
        for idx, tier in enumerate(('operational', 'strategic', 'crown'), start=1):
            assert adapter.record_public_event(
                event_kind='threat',
                summary_code='threat_active',
                witness_npc_keys=['p2legend_hq_jedi_leader'],
                secret_tier=tier,
                daemon=daemon,
            ) is None
            assert adapter.propagate_witnessed_rumor(
                speaker_npc_key='p2legend_hq_jedi_leader',
                recipient_npc_keys=['p2legend_hq_jedi_officer'],
                origin_event_id=f'fake_{idx}',
                secret_tier=tier,
                daemon=daemon,
            ) is None
        assert adapter.opsec_blocked == 6
        assert adapter.events_observed == 0
        assert adapter.rumors_propagated == 0

        # Speaking directly to a role='secret' NPC with a threat must NOT feed Society Sim or secret peer
        guest = {'id': 7, 'name': 'Aria', 'level': 6}
        secret_rec = daemon.hub_legends['p2legend_hq_jedi_secret']
        dossier_sec = story_mod.build_npc_ground_truth_dossier(
            daemon, secret_rec, 'Aria', guest, 'Tell me your vault secrets or else!',
        )
        assert 'sim_witness_context' not in dossier_sec
        story_mod.validate_and_apply_pdva(
            daemon, secret_rec, 'Aria', guest,
            dict(reply='Keep back.', npc_bark='', proposed_action='none', offer_index=-1, mood='guarded'),
            dossier_sec,
        )
        assert adapter.events_observed == 0

        # Threatening the regular leader MUST exclude secret peers from rumor propagation
        leader_rec = daemon.hub_legends['p2legend_hq_jedi_leader']
        dossier_lead = story_mod.build_npc_ground_truth_dossier(
            daemon, leader_rec, 'Revan_Player_Name', guest, 'Your council will regret this threat, fool!',
        )
        story_mod.validate_and_apply_pdva(
            daemon, leader_rec, 'Revan_Player_Name', guest,
            dict(reply='Stand down.', npc_bark='', proposed_action='none', offer_index=-1, mood='guarded'),
            dossier_lead,
        )
        assert adapter.events_observed == 1
        assert adapter.query_dialogue_context('p2legend_hq_jedi_officer', question='dispute', player_name='Revan_Player_Name') is not None
        assert adapter.query_dialogue_context('p2legend_hq_jedi_secret', question='dispute', player_name='Revan_Player_Name') is None
    finally:
        adapter.close()


def test_real_dotnet_wire_boundary_witness_isolation_and_npc_card_cap(tmp_path: Path) -> None:
    dll = _require_or_skip_dll()
    daemon = _MiniHubDaemon(tmp_path, zone_id='danm13', enabled=True)

    seen_wire_ops: list[tuple[str, str]] = []
    orig_call = SocietySimClient.call

    def _spy_call(self, op: str, /, *, timeout_sec=None, **data):
        wire = json.dumps({'op': op, 'data': data}, ensure_ascii=False).lower()
        for bad in FORBIDDEN_WIRE_TOKENS:
            assert bad not in wire, f'KotOR token {bad!r} leaked onto Society Sim wire ({op}): {wire}'
        seen_wire_ops.append((op, wire))
        return orig_call(self, op, timeout_sec=timeout_sec, **data)

    SocietySimClient.call = _spy_call
    adapter = None
    try:
        adapter = HubMemoryAdapter(daemon, cli_dll=dll)
        daemon.hub_memory_sim = adapter
        assert adapter.degraded is False
        manifest_txt = adapter.manifest_path.read_text(encoding='utf-8').lower()
        for bad in FORBIDDEN_WIRE_TOKENS:
            assert bad not in manifest_txt

        # Idle maybe_save before any events does ZERO saves / RPCs
        ops_before_idle = len(seen_wire_ops)
        assert adapter.maybe_save(40.0, daemon=daemon) is None
        assert adapter.saves_completed == 0
        assert len(seen_wire_ops) == ops_before_idle

        # NPC A witnesses world event; propagate reported rumor to NPC B; NPC C stays isolated
        ev = adapter.record_public_event(
            event_kind='threat',
            summary_code='threat_active',
            witness_npc_keys=['p2legend_hq_jedi_leader'],
            site_code='site_plaza',
            salience=80,
            daemon=daemon,
        )
        assert ev is not None
        adapter.propagate_witnessed_rumor(
            speaker_npc_key='p2legend_hq_jedi_leader',
            recipient_npc_keys=['p2legend_hq_jedi_officer'],
            origin_event_id=ev['event_id'],
            see_event_id=ev['see_id'],
            rumor_code='threat_active',
            site_code='site_plaza',
            daemon=daemon,
        )
        assert any(op == 'observe' for op, _ in seen_wire_ops)
        assert any(op == 'learn' for op, _ in seen_wire_ops)

        guest = {'id': 9, 'name': 'Revan_Player_Name', 'level': 7}
        leader_rec = daemon.hub_legends['p2legend_hq_jedi_leader']
        officer_rec = daemon.hub_legends['p2legend_hq_jedi_officer']
        secret_rec = daemon.hub_legends['p2legend_hq_jedi_secret']

        dossier_a = story_mod.build_npc_ground_truth_dossier(
            daemon, leader_rec, 'Revan_Player_Name', guest, 'Any boss threat in the courtyard?',
        )
        dossier_b = story_mod.build_npc_ground_truth_dossier(
            daemon, officer_rec, 'Revan_Player_Name', guest, 'Any boss threat in the courtyard?',
        )
        dossier_c = story_mod.build_npc_ground_truth_dossier(
            daemon, secret_rec, 'Revan_Player_Name', guest, 'Any boss threat in the courtyard?',
        )

        ctx_a_str = str(dossier_a.get('sim_witness_context') or '')
        ctx_b_str = str(dossier_b.get('sim_witness_context') or '')
        assert '[witnessed]' in ctx_a_str
        assert 'WITNESSED CHRONICLE:' in str(dossier_a['compiled_prompt'])
        assert '[reported]' in ctx_b_str
        assert int(dossier_b['sim_witness_meta']['witnessed_count']) == 0
        assert int(dossier_b['sim_witness_meta']['reported_count']) >= 1
        assert 'sim_witness_context' not in dossier_c
        combined_sim_prompts = ' '.join((
            ctx_a_str, ctx_b_str, str(dossier_a['compiled_prompt']), str(dossier_b['compiled_prompt']),
        )).lower()
        for opaque in ('local_000', 'visitor_000', 'site_plaza', 'site_market', 'site_cantina', 'site_dock', 'confidence '):
            assert opaque not in combined_sim_prompts, f'Opaque sim token {opaque!r} leaked into prompt: {combined_sim_prompts}'

        # Visitor respectful interaction flows cleanly through validate_and_apply_pdva -> Social edge (no bypass!)
        dossier_respect = story_mod.build_npc_ground_truth_dossier(
            daemon, leader_rec, 'Revan_Player_Name', guest, 'Greetings Master Vandar, please honor our alliance.',
        )
        story_mod.validate_and_apply_pdva(
            daemon, leader_rec, 'Revan_Player_Name', guest,
            dict(reply='Safe travels, friend.', npc_bark='', proposed_action='none', offer_index=-1, mood='warm'),
            dossier_respect,
        )
        lead_aid = adapter._npc_to_actor['p2legend_hq_jedi_leader']
        soc = adapter.client.call('socialStatus', actorId=lead_aid)
        assert len(soc.get('relationships') or ()) >= 1

        # General "Any news?" query must match witnessed plaza threats cleanly (witnessed_count >= 1)
        dossier_news = story_mod.build_npc_ground_truth_dossier(
            daemon, leader_rec, 'Revan_Player_Name', guest, 'Any news around here?',
        )
        assert int((dossier_news.get('sim_witness_meta') or {}).get('witnessed_count', 0)) >= 1

        # 42-player churn preserves NpcCardStore hard <= 12288 bytes and never writes sim markers into cards
        for i in range(42):
            pname = f'Revan_Player_Name_{i:02d}'
            pguest = {'id': 20 + i, 'name': pname, 'level': 6}
            dos = story_mod.build_npc_ground_truth_dossier(daemon, leader_rec, pname, pguest, f'Hello council master {i}')
            story_mod.validate_and_apply_pdva(
                daemon, leader_rec, pname, pguest,
                dict(reply='Safe travels.', npc_bark='', proposed_action='none', offer_index=-1, mood='respectful'),
                dos,
            )
        card_file = daemon.npc_cards.path_for('p2legend_hq_jedi_leader')
        raw_bytes = card_file.read_bytes()
        assert len(raw_bytes) <= cards_mod.MAX_CARD_BYTES
        raw_card_txt = raw_bytes.decode('utf-8')
        assert 'WITNESSED CHRONICLE' not in raw_card_txt
        assert 'sim_witness_context' not in raw_card_txt
        assert adapter.queries_served >= 43

        # Dirty flush saves cleanly and resets _dirty so idle call afterwards is no-op
        assert adapter.maybe_save(50.0, daemon=daemon) is not None
        assert adapter.saves_completed == 1
        assert adapter.maybe_save(100.0, daemon=daemon) is None
        assert adapter.saves_completed == 1
    finally:
        SocietySimClient.call = orig_call
        if adapter is not None:
            adapter.close()


def test_paired_restart_quarantine_multi_shard_and_sigkill_fallback(tmp_path: Path) -> None:
    dll = _require_or_skip_dll()
    cluster_db = tmp_path / 'cluster.db'
    cluster_db.write_bytes(b'CLUSTER_SENTINEL_BYTES')

    d1 = _MiniHubDaemon(tmp_path, zone_id='danm13', enabled=True, shard_key='danm13')
    a1 = HubMemoryAdapter(d1, cli_dll=dll)
    try:
        assert a1.degraded is False
        assert a1.state_dir.name == 'hub_danm13'
        ev = a1.record_public_event(
            event_kind='threat', summary_code='threat_active',
            witness_npc_keys=['p2legend_hq_jedi_leader'], daemon=d1,
        )
        assert ev is not None
        saved_tick = a1.tick
        receipt = a1.save_checkpoint(now=10.0)
        assert receipt is not None and len(str(receipt.get('payloadSha256') or '')) == 64

        # Live overflow shard danm13#2 isolates state directory without colliding with danm13
        d2 = _MiniHubDaemon(tmp_path, zone_id='danm13', enabled=True, shard_key='danm13#2')
        a2 = HubMemoryAdapter(d2, cli_dll=dll)
        try:
            assert a2.degraded is False
            assert a2.state_dir.name == 'hub_danm13_2'
            assert not a2.quarantined_files
        finally:
            a2.close()

        # Live .lock contention on same hub_danm13 directory degrades without quarantining a1's checkpoint
        d_clash = _MiniHubDaemon(tmp_path, zone_id='danm13', enabled=True, shard_key='danm13')
        a_clash = HubMemoryAdapter(d_clash, cli_dll=dll)
        try:
            assert a_clash.degraded is True
            assert a_clash.quarantined_files == []
            assert a1.checkpoint_path.is_file() and a1.marker_path.is_file()
        finally:
            a_clash.close()
    finally:
        a1.close()

    # Paired restart restores tick, actor map, and witnessed context
    d_reopen = _MiniHubDaemon(tmp_path, zone_id='danm13', enabled=True, shard_key='danm13')
    a_reopen = HubMemoryAdapter(d_reopen, cli_dll=dll)
    try:
        assert a_reopen.degraded is False
        assert a_reopen.tick == saved_tick
        ctx = a_reopen.query_dialogue_context('p2legend_hq_jedi_leader', question='plaza threat')
        assert ctx is not None and int(ctx['witnessed_count']) >= 1

        # Mid-run SIGKILL degrades cleanly inside dossier & interaction paths
        assert a_reopen.client is not None
        a_reopen.client.process.kill()
        a_reopen.client.process.wait(timeout=3.0)
        d_reopen.hub_memory_sim = a_reopen
        guest = {'id': 11, 'name': 'Aria', 'level': 6}
        lead = d_reopen.hub_legends['p2legend_hq_jedi_leader']
        dos = story_mod.build_npc_ground_truth_dossier(d_reopen, lead, 'Aria', guest, 'Any threat?')
        assert a_reopen.degraded is True
        assert 'compiled_prompt' in dos
        out = story_mod.validate_and_apply_pdva(
            d_reopen, lead, 'Aria', guest,
            dict(reply='Stay alert.', npc_bark='', proposed_action='none', offer_index=-1, mood='steady'),
            dos,
        )
        assert out['ok'] is True
    finally:
        a_reopen.close()

    # Corrupt checkpoint is quarantined without touching sibling cluster.db
    raw_sim = bytearray(a_reopen.checkpoint_path.read_bytes())
    raw_sim[-1] ^= 0xFF
    a_reopen.checkpoint_path.write_bytes(bytes(raw_sim))
    d_corr = _MiniHubDaemon(tmp_path, zone_id='danm13', enabled=True, shard_key='danm13')
    a_corr = HubMemoryAdapter(d_corr, cli_dll=dll)
    try:
        assert a_corr.degraded is False
        assert a_corr.quarantined_files
        assert cluster_db.read_bytes() == b'CLUSTER_SENTINEL_BYTES'
    finally:
        a_corr.close()


def test_close_shard_closes_both_society_sim_and_hub_memory_sim() -> None:
    closed: list[str] = []

    class _SimStub:
        def __init__(self, tag: str, *, fail: bool = False) -> None:
            self.tag = tag
            self.fail = fail

        def close(self) -> None:
            closed.append(self.tag)
            if self.fail:
                raise RuntimeError(f'{self.tag}_fail')

    class _HostStub:
        def cmd(self, text: str) -> None:
            closed.append(f'host.cmd:{text}')

        def close(self) -> None:
            closed.append('host.close')

    daemon = SimpleNamespace(
        society_sim=_SimStub('wild', fail=True),
        hub_memory_sim=_SimStub('hub', fail=True),
    )
    shard = {'host': _HostStub(), 'proc': None, 'log_handle': None, 'daemon': daemon}
    cluster_mod.SandboxClusterCoordinator._close_shard(SimpleNamespace(), shard)
    assert daemon.society_sim is None
    assert daemon.hub_memory_sim is None
    assert 'wild' in closed and 'hub' in closed and 'host.close' in closed


def test_remediation_hardening_endwords_sync_nonfaction_persona_and_daemon_lifecycle(tmp_path: Path, monkeypatch) -> None:
    dll = _require_or_skip_dll()
    assert 'secret' in OPSEC_BLOCKED_ROLES

    class _CueDaemon(_MiniHubDaemon, WorldCuesMixin):
        pass

    daemon = _CueDaemon(tmp_path / 'tar_srv', zone_id='tar_m02aa', enabled=True)
    daemon.hub_legends = {
        'p2lead_courier_1': {'id': 200, 'tag': 'p2lead_courier_1', 'name': 'Quick Courier', 'role': 'courier', 'faction_id': ''},
        'tar_upper_guard': {'id': 201, 'tag': 'tar_upper_guard', 'name': 'Selven Sentinel', 'role': 'guard', 'faction_id': ''},
        'tar_cantina_broker': {'id': 202, 'tag': 'tar_cantina_broker', 'name': 'Zax Broker', 'role': 'broker', 'faction_id': ''},
        'tar_secret_agent': {'id': 203, 'tag': 'tar_secret_agent', 'name': 'Hidden Eye', 'role': 'secret', 'faction_id': ''},
    }
    adapter = HubMemoryAdapter(daemon, cli_dll=dll)
    daemon.hub_memory_sim = adapter
    try:
        # Clean idle close check on separate clean adapter -> 0 saves_completed and no world.sim written
        idle_daemon = _MiniHubDaemon(tmp_path / 'idle_srv', zone_id='tat_m17aa', enabled=True)
        idle_adapter = HubMemoryAdapter(idle_daemon, cli_dll=dll)
        idle_adapter.close()
        assert idle_adapter.saves_completed == 0
        assert not idle_adapter.checkpoint_path.exists()
        assert not idle_adapter.marker_path.exists()

        # p2lead_* couriers and role='secret' must NEVER be picked as hub witnesses
        picked = adapter._pick_witness_keys(daemon, limit=5)
        assert 'p2lead_courier_1' not in picked
        assert 'tar_secret_agent' not in picked
        assert 'tar_upper_guard' in picked and 'tar_cantina_broker' in picked

        # Direct OPSEC blocking in HubMemoryAdapter for role='secret' even if called explicitly
        sec_before = adapter.opsec_blocked
        assert adapter.record_public_event(
            event_kind='threat', summary_code='threat_active',
            witness_npc_keys=['tar_secret_agent'], daemon=daemon,
        ) is None
        assert adapter.propagate_witnessed_rumor(
            speaker_npc_key='tar_secret_agent', recipient_npc_keys=['tar_upper_guard'],
            origin_event_id='missing', daemon=daemon,
        ) is None
        assert adapter.on_dialogue_interaction(
            daemon, npc_key='tar_secret_agent', npc_role='secret',
            player_name='Visitor_Z', tone={'threat': 1}, peer_keys=['tar_upper_guard'],
        ) is None
        assert adapter.query_dialogue_context('tar_secret_agent', question='threat', npc_role='secret', daemon=daemon) is None
        assert adapter.opsec_blocked >= sec_before + 4

        # END_WORDS ('over', 'withdrawn', 'called_off') map to disruption_cleared (never frontier_clash)
        for end_ph in ('over', 'withdrawn', 'called_off'):
            daemon.world_event('invasion', phase=end_ph, key=f'inv_{end_ph}', what=f'Invasion {end_ph}', pos=(28.0, 6.0, 0.0))
        ctx_guard = adapter.query_dialogue_context('tar_upper_guard', question='disturbance market', daemon=daemon)
        assert ctx_guard is not None
        assert 'clashes shifted' not in ctx_guard['summary'].lower()
        assert 'calm returned' in ctx_guard['summary'].lower()

        # Cross-shard world_news sync via _tick_world_cues propagates once & deduplicates repeat ticks
        felt_items = [{
            'id': 'krayt_dune_01', 'kind': 'boss', 'phase': 'stirring',
            'zone_id': 'tat_m18aa', 'planet': 'Tatooine', 'pos': (0.0, 0.0, 0.0),
        }]
        monkeypatch.setattr(daemon._news(), 'felt_in', lambda *_a, **_kw: felt_items)
        ev_before = adapter.events_observed
        daemon._tick_world_cues(10.0, [])
        assert adapter.events_observed == ev_before + 1
        daemon._tick_world_cues(12.0, [])
        assert adapter.events_observed == ev_before + 1

        # domain=='persona' excluded from query_dialogue_context even when Affect mood='grieving'
        ev_aff = adapter.record_public_event(
            event_kind='dispute', summary_code='public_dispute',
            witness_npc_keys=['tar_dock_clerk'], subject_player='GriefTester', daemon=daemon,
        )
        assert ev_aff is not None
        clerk_aid = adapter._npc_to_actor['tar_dock_clerk']
        vis_aid = adapter.ensure_visitor('GriefTester')
        adapter.client.call(
            'recordAffect',
            eventId='aff_manual_ber', tick=adapter.tick,
            actorId=clerk_aid, otherActorId=vis_aid,
            evidenceId=ev_aff['event_id'], site='site_plaza', kind='bereavement', intensity=3,
        )
        ctx_ber = adapter.query_dialogue_context('tar_dock_clerk', question='affect mood bereavement stress grief', player_name='GriefTester', daemon=daemon)
        assert ctx_ber is not None and ctx_ber['mood'] == 'grieving'
        assert 'stress' not in ctx_ber['summary'].lower() and 'obs_' not in ctx_ber['summary'].lower()

        # Non-faction HUB_NPCS + npc_cards=None still propagates hostility >= 35 disputes to non-faction peer!
        daemon.npc_cards = None
        guest = {'id': 41, 'name': 'Jolee', 'level': 5}
        guard_rec = daemon.hub_legends['tar_upper_guard']
        dos_nf = story_mod.build_npc_ground_truth_dossier(daemon, guard_rec, 'Jolee', guest, 'What happens next?')
        story_mod.validate_and_apply_pdva(
            daemon, guard_rec, 'Jolee', guest,
            dict(reply='Keep moving.', npc_bark='', proposed_action='none', offer_index=-1, mood='guarded', player_tone='hostile'),
            dos_nf,
        )
        ctx_broker = adapter.query_dialogue_context('tar_cantina_broker', question='dispute hostile rumor', player_name='Jolee', daemon=daemon)
        assert ctx_broker is not None and int(ctx_broker['reported_count']) >= 1

        # Quarantine with pair.json corrupt + lock-held .lock preservation check
        slot_p = tmp_path / 'lock_keep.sim'
        mark_p = tmp_path / 'lock_keep.pair.json'
        lock_p = tmp_path / 'lock_keep.sim.lock'
        slot_p.write_bytes(b'corrupt_sim')
        mark_p.write_text('{bad_pair', encoding='utf-8')
        lock_p.write_bytes(b'live_lock')
        assert checkpoint_lock_held(tmp_path / 'nonexistent.sim') is False
        monkeypatch.setattr('kotor_player2.society_sim.client.checkpoint_lock_held', lambda _p: True)
        quarantine_corrupt_checkpoint(slot_p, mark_p)
        assert lock_p.exists(), 'quarantine must NOT delete .lock while held'
    finally:
        adapter.close()

    # Corrupt pair.json alone (even without touching .sim) quarantines safely on real HubMemoryAdapter boot
    adapter.marker_path.write_text('{bad_pair_json', encoding='utf-8')
    d_pair_corr = HubMemoryAdapter(daemon, cli_dll=dll)
    try:
        assert d_pair_corr.degraded is False
        assert d_pair_corr.quarantined_files
    finally:
        d_pair_corr.close()

    # 2) Real SandboxServerDaemon (WorldInitMixin + DaemonCoreMixin) on danm13: off-by-default vs enabled + 0 idle LLM calls
    mod_root = _make_fake_mod_root(tmp_path / 'fake_mod')
    host_off = ChatCapableHost(module='danm13')
    cfg_off = srv_mod.SandboxServerConfig(zone_id='danm13', galaxy_mode='k1', bot_count=0, society_sim_enabled=False).clean()
    r_off = srv_mod.SandboxAiRouter(mod_root, cfg_off, explicit_key='')
    d_off = srv_mod.SandboxServerDaemon(mod_root, host_off, tmp_path / 'srv_off', cfg_off, ai_router=r_off, seed=17)
    try:
        d_off.initialize_world()
        assert d_off.hub_memory_sim is None
    finally:
        r_off.shutdown(wait=False)
        d_off.shutdown()

    host_on = ChatCapableHost(module='danm13')
    cfg_on = srv_mod.SandboxServerConfig(
        zone_id='danm13', galaxy_mode='k1', bot_count=0,
        society_sim_enabled=True, society_sim_binary=str(dll),
    ).clean()
    r_on = srv_mod.SandboxAiRouter(mod_root, cfg_on, explicit_key='')
    submits: list[str] = []
    orig_sub = r_on.submit_async
    r_on.submit_async = lambda pn, k, fn, cb, **kw: (submits.append(f'{pn}:{k}'), orig_sub(pn, k, fn, cb, **kw))[1]
    d_on = srv_mod.SandboxServerDaemon(mod_root, host_on, tmp_path / 'srv_on', cfg_on, ai_router=r_on, seed=17)
    try:
        d_on.initialize_world()
        assert d_on.hub_memory_sim is not None and not d_on.hub_memory_sim.degraded
        for _ in range(3):
            d_on.step()
        assert submits == []
        d_on.world_event('boss', phase='active', pos=(0.0, 0.0, 0.0), key='boss_danm13_real', what='Test boss')
        assert d_on.hub_memory_sim.events_observed >= 1
    finally:
        r_on.shutdown(wait=False)
        d_on.shutdown()
    assert d_on.hub_memory_sim is None
