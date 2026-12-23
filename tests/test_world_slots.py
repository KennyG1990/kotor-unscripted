"""Secondary worlds live beside their own host binary, independently of launch order."""
from types import SimpleNamespace
import threading

import pytest

from kotor_player2.sandbox_cluster import SandboxClusterCoordinator


def planner(folder, slot=1000):
    # Exercise the real planning code without starting a host or opening ports.
    cluster = SimpleNamespace(state_dir=folder, _boot_lock=threading.RLock(),
                              gateway_zone='tar_m02aa', shards={}, _booting_shards={},
                              _next_slot_offset=1, _allocate_shard_port=lambda: 32222)
    from kotor_player2.sandbox_server import SandboxServerConfig
    cluster.config = SandboxServerConfig(zone_id=cluster.gateway_zone, save_slot=slot).clean()
    return lambda zone: SandboxClusterCoordinator._build_shard_plan(cluster, zone)


def save(folder, name):
    slot = folder / 'host' / 'saves' / name
    slot.mkdir(parents=True)
    for item in ('SAVEGAME.sav', 'savenfo.res'):
        (slot / item).write_bytes(b'fixture')
    return slot


def test_idle_reopen_cold_reordering_and_instances(tmp_path):
    plan = planner(tmp_path)
    areas = ['danm13', 'danm14aa', 'danm13#2']
    original = {key: plan(key) for key in areas}
    assert len({p['shard_dir'] for p in original.values()}) == 3
    for p in original.values():
        save(p['shard_dir'], f"{p['save_slot']:06d} - Dedicated")
    assert plan(areas[0])['save_slot'] == original[areas[0]]['save_slot']
    cold = planner(tmp_path)
    for key in reversed(areas):
        assert cold(key)['save_slot'] == original[key]['save_slot']


def test_single_legacy_slot_takes_precedence_over_boot_order(tmp_path):
    folder = tmp_path / 'shard_danm13'
    for number in [0, 1, 999999, 1037]:
        save(folder, f'{number:06d} - Prior')
    result = planner(tmp_path)('danm13')
    assert result['save_slot'] == result['shard_cfg'].save_slot == 1037


@pytest.mark.parametrize('hazard', ['duplicate', 'ambiguous', 'incomplete', 'empty'])
def test_no_guess_or_overwrite_on_ambiguous_or_incomplete_world(tmp_path, hazard):
    folder = tmp_path / 'shard_danm13'
    prior = save(folder, '001023 - Prior')
    if hazard == 'duplicate':
        save(folder, '001023 - Other')
    if hazard == 'ambiguous':
        save(folder, '001024 - Other')
    if hazard == 'incomplete':
        (prior / 'savenfo.res').unlink()
    if hazard == 'empty':
        (prior / 'savenfo.res').write_bytes(b'')
    with pytest.raises(ValueError):
        planner(tmp_path)('danm13')
    assert (prior / 'SAVEGAME.sav').read_bytes() == b'fixture'


def test_highest_manual_slot_does_not_overflow_or_collide_with_area_checkpoint(tmp_path):
    assert planner(tmp_path, 999998)('danm13')['save_slot'] == 999998
    with pytest.raises(ValueError):
        planner(tmp_path, 999999)('danm13')


def test_mismatched_gateway_settings_are_visible(tmp_path):
    save(tmp_path / 'shard_tar_m02aa', '001002 - Prior')
    with pytest.raises(ValueError, match='gateway'):
        planner(tmp_path)('tar_m02aa')


def test_failed_engine_resume_cannot_become_a_new_world():
    from kotor_player2.mmo_server.world_slots import check_resumed
    check_resumed(dict(resumed=True, saveSlot=1002), 1002)
    for status in ({}, dict(resumed=False, saveSlot=1002), dict(resumed=True, saveSlot=1001)):
        with pytest.raises(ValueError):
            check_resumed(status, 1002)
