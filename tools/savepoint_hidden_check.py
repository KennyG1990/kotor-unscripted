"""Exercise two same-second saves in one private, hidden host without starting a model."""
import argparse
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests'), str(ROOT / 'tools')]

from companion_launch_bot_check import Soft  # noqa: E402
from smoke_reone import gameplay  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


def require(ok, label, detail=None):
    print(f"[{'PASS' if ok else 'FAIL'}] {label} {detail if detail is not None else ''}", flush=True)
    if not ok:
        raise RuntimeError(label)


def slot_index(host, slot):
    for line in host.cmd('listgames')['output']:
        for part in line.splitlines():
            if part.startswith('[') and '] ' in part:
                index, name = part[1:].split('] ', 1)
                if name.startswith(f'{slot:06d}'):
                    return int(index)
    return None


def exercise(controller):
    bridge, profile = controller.bridge, controller.profile
    host = bridge.host
    host.cmd('newgame 0 SaveHost')
    gameplay(Soft(host))
    host.cmd('tickgate 1')
    first = bridge.where_in_journey()
    require(first and type(first.get('loadSerial')) is int, 'Host reports session identity')
    # Align to the start of a second so four one-tick writes fit reliably.
    for _ in range(45):
        host.cmd('step 1')
        if bridge.where_in_journey()['playedSeconds'] != first['playedSeconds']:
            break
    second = bridge.where_in_journey()['playedSeconds']

    def sync():
        place = bridge.where_in_journey()
        require(place['playedSeconds'] == second, 'Same played second', place['playedSeconds'])
        controller._journey(time.monotonic())
        if controller.savepoint_blocked:
            raise RuntimeError(controller.state.get('memory'))
        return bridge.where_in_journey()['tag']

    def save(slot, name):
        result = host.cmd(f'savegame {slot} {name}')
        print('Save reply', result['output'])
        # The host writes at a stable simulation boundary, even with the gate closed.
        host.cmd('step 1')
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and slot_index(host, slot) is None:
            time.sleep(.1)
        require(slot_index(host, slot) is not None, 'Slot present', slot)

    def reopen(slot, mark, trust, later):
        prior = bridge.where_in_journey()['loadSerial']
        host.cmd(f'loadgame {slot_index(host, slot)}')
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            place = bridge.where_in_journey()
            if place and place.get('module') and place['loadSerial'] != prior:
                break
            time.sleep(.1)
        require(place and place['loadSerial'] != prior and place['tag'] == mark, 'Loaded exact mark', slot)
        require(not bridge.mark_checkpoint('unexpected', mark, prior), 'Reject prior host session')
        require(bridge.where_in_journey()['tag'] == mark, 'Rejected update preserved the loaded save')
        sync()
        observed = (profile.snapshot()['bond']['trust'], controller._memory().entries_with_word('later'))
        require(observed == (trust, later), 'Restored trust and journal', observed)

    before = sync()
    save(4, 'before')
    future = Future()
    future.set_result(sheet())
    controller._finish_creation(future, controller.epoch, dict(gender='female', class_name='soldier'), '')
    name = profile.snapshot()['name']
    profile.move_bond('trust', 6, 'Helped.')
    a = sync()
    save(2, 'alpha')
    profile.move_bond('trust', 10, 'Returned.')
    controller._memory().append('noted', 'later memory', how='saw', played=second)
    b = sync()
    require(a and b and a != b, 'Two distinct marks')
    require(not bridge.mark_checkpoint('unexpected', a, first['loadSerial']), 'Reject stale previous mark')
    save(3, 'beta')
    controller.close_memory()
    reopen(2, a, 31, 0)
    reopen(3, b, 41, 1)
    reopen(2, a, 31, 0)
    profile.move_bond('trust', 2, 'Again.')
    replacement = sync()
    save(2, 'alpha')
    reopen(3, b, 41, 1)
    reopen(2, replacement, 33, 0)
    reopen(4, before, 25, 0)
    restored = profile.snapshot()
    require(restored['sheet'] and restored['name'] == name, 'First meeting restores the same person')
    reopen(3, b, 41, 1)
    return dict(played=second, loads=7, slots=3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab', type=Path, default=ROOT)
    root = parser.parse_args().lab.resolve()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = root / 'local/player2-engine-runs' / f'{stamp}-savepoints'
    run.mkdir(parents=True)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port')
    profile = ProfileStore(run / 'profile.json')
    bridge = GameBridge(root, profile, visible=False, host_port=udp,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(root, profile, bridge=bridge)
    report = dict(engine=engine_set(root)['sha256'], passed=False)
    try:
        bridge.launch_host(for_companion=True)
        report.update(exercise(controller), passed=True)
    finally:
        if bridge.host:
            try:
                bridge.host.cmd('quit')
            except (OSError, RuntimeError):
                pass
        bridge.close()
        if bridge.host_proc:
            try:
                bridge.host_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                bridge.host_proc.terminate()
                bridge.host_proc.wait(timeout=10)
        for pool in vars(controller).values():
            if isinstance(pool, ThreadPoolExecutor):
                pool.shutdown(wait=True, cancel_futures=True)
        controller.close_memory()
        (run / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf8')
        print('Report', report)


if __name__ == '__main__':
    main()
