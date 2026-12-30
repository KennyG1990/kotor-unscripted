"""Bot check: Player2 off hands the seat to a friend, and on again brings the companion back once it is free.

Runs the same code Play-KotOR-Player2 runs (GameBridge, the controller's verbs and tick) with the
selected engine set, hidden, on a free UDP port and in disposable copies. No Player2 call is made:
the companion is in Scripted mode, which is enough to show what it does by itself.

  1. the companion joins and holds the party seat; it levels and arms itself
  2. Player2 off: it leaves the game, its client closes, the seat is empty
  3. a friend joins (a second real client that nothing drives) and holds the seat
  4. with Player2 off, nothing of the companion's acts, and the friend is left alone
  5. Player2 on while the friend holds the seat: refused, with the reason (decided 2026-11-12);
     the companion stays out, the friend keeps the seat and is still left alone
  6. the friend leaves; Player2 on: the same companion comes back with the level and equipment it left
     with, and holds the seat again

  python tools/seat_handover_bot_check.py
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from smoke_reone import Peer, advance_dialogue, allocate_port, gameplay, wait_for  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, copy_runtime, engine_set, process_running  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

FRIEND = 'AFriend'
PISTOL = 'g_w_blstrpstl001'


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-seathandover'
    run.mkdir(parents=True)
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, peers, faults = [], [], []
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'])

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info)[:330]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge)
    transcript = (run / 'friend-transcript.jsonl').open('w', encoding='utf-8')
    try:
        name = profile.snapshot()['name']
        # With Player2 off, Connect starts the game for hosting and brings nobody in.
        controller._handle('connect', None)
        check('with Player2 off, the game starts for hosting and no companion joins', bridge.host is not None and bridge.guest is None,
              controller.snapshot()['last_action'])
        host = Soft(bridge.host)
        host.cmd('newgame 0 SeatHost')
        gameplay(host)

        def tick():
            try:  # as the companion's own loop does: a fault is reported, the loop goes on
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.15)
            return None

        def clients():
            return {c.get('name'): c for c in host.state().get('clients', [])}

        def seats():
            return host.state().get('partySeats', {})

        def guest_id(who):
            return (clients().get(who, {}).get('guest') or {}).get('id', 0)

        def own_sheet():
            return bridge.guest.state().get('sheet', {}) if bridge.guest else {}

        try:
            controller._handle('connect', None)
            refused = ''
        except ValueError as error:
            refused = str(error)
        check('with Player2 off, the companion cannot be connected', 'seat is left for a friend' in refused and bridge.guest is None, refused)

        # ---- 1. The companion in the seat.
        controller._handle('mode', 'scripted')
        controller._handle('connect', None)
        gameplay(host)
        run_until(lambda: controller.snapshot()['connected'], 20)
        now = wait_for(seats, lambda s: s.get('taken') == 1, timeout=20)
        check('the companion joins and holds the party seat', guest_id(name) in now.get('present', []),
              dict(seats=now, companion=guest_id(name)))
        host.cmd('givexp 1000')
        host.cmd('additem ' + PISTOL)
        run_until(lambda: len(controller.snapshot().get('host_items') or []) >= 1, 15)
        controller._handle('give', PISTOL)
        controller.last_gear_try = float('-inf')
        run_until(lambda: own_sheet().get('level') == 2 and own_sheet().get('equipment', {}).get('4', '').lower() == PISTOL, 60)
        left_with = dict(level=own_sheet().get('level'), xp=own_sheet().get('xp'), equipment=own_sheet().get('equipment'))
        check('by itself it took its level and armed itself', left_with['level'] == 2 and left_with['equipment'].get('4', '').lower() == PISTOL,
              left_with)
        companion_pid = bridge.guest_proc.pid

        # ---- 2. Player2 off.
        controller._handle('mode', 'off')
        state = controller.snapshot()
        check('Player2 off: the companion\'s own client is closed', bridge.guest is None and bridge.guest_proc is None
              and not process_running(companion_pid), dict(pid=companion_pid, running=process_running(companion_pid)))
        gone = wait_for(lambda: (name in clients(), seats().get('taken')), lambda v: v == (False, 0), timeout=20)
        check('it is gone from the host\'s game and the seat is empty', gone == (False, 0), dict(still_listed=gone[0], seats_taken=gone[1]))
        check('the panel says so', state['mode'] == 'off' and not state['connected'] and 'seat is free for a friend' in state['last_action'],
              state['last_action'])

        # ---- 3. A friend takes the seat. Nothing drives this client except what a person would do.
        copy_runtime(chosen['join'], run / 'friend')
        friend = Peer(FRIEND, run / 'friend', ROOT / 'test-install', allocate_port(socket.SOCK_STREAM), udp, transcript, 'free')
        peers.append(friend)
        friend.cmd(f'coopjoin 127.0.0.1:{udp}')

        def admit():
            waiting = clients().get(FRIEND)
            if waiting and waiting.get('approval') == 'pending':
                host.cmd(f"coopapprove {int(waiting['id'])} 1")   # the host player's click
            return friend.state()
        wait_for(admit, lambda s: s.get('state') == 'joined', timeout=40)
        friend.cmd('coopnewguest 0 ' + FRIEND)
        wait_for(admit, lambda s: s.get('state') == 'joined' and s.get('loaded'), timeout=90, pump=lambda: advance_dialogue(host))
        gameplay(host)
        wait_for(friend.state, lambda s: s.get('sheet', {}).get('valid'), timeout=30)
        now = wait_for(seats, lambda s: s.get('taken') == 1, timeout=20)
        check('a friend joins and holds the seat the companion left', now.get('present') == [guest_id(FRIEND)],
              dict(seats=now, friend=guest_id(FRIEND)))

        def friend_sheet():
            return friend.state().get('sheet', {})

        # ---- 4. Player2 off: nothing of the companion's acts; the friend is left alone.
        host.cmd('givexp 1000')
        wait_for(friend_sheet, lambda s: s.get('levelUp'), timeout=20)
        friend_before = friend_sheet()
        friend_sent = friend.state().get('lastResult')
        run_until(lambda: False, 25)
        friend_after = friend_sheet()
        check('with Player2 off the companion stays out', bridge.guest is None and name not in clients()
              and not controller.snapshot()['connected'], sorted(clients()))
        check('the friend\'s level waits for them and nothing was put on them', friend_after.get('level') == friend_before.get('level')
              and friend_after.get('levelUp') and friend_after.get('equipment') == friend_before.get('equipment')
              and friend.state().get('lastResult') == friend_sent,
              dict(level=friend_after.get('level'), waiting=friend_after.get('levelUp'), equipment=friend_after.get('equipment')))

        # ---- 5. Player2 on while the friend holds the seat: refused, and nothing changes.
        refusals = []
        for mode in ('scripted', 'player2'):
            try:
                controller._handle('mode', mode)
                refusals.append('')
            except ValueError as error:
                refusals.append(str(error))
        check('turning it on while the friend holds the seat is refused, and says who holds it',
              all(FRIEND + ' holds the party seat' in said for said in refusals), refusals)
        run_until(lambda: False, 25)
        state = controller.snapshot()
        check('the switch stays off and the companion stays out', state['mode'] == 'off' and not state['connected']
              and bridge.guest is None and bridge.guest_proc is None and name not in clients(),
              dict(mode=state['mode'], connected=state['connected'], in_the_game=sorted(clients())))
        now = seats()
        check('the friend still holds the seat', now.get('taken') == 1 and now.get('present') == [guest_id(FRIEND)],
              dict(seats=now, friend=guest_id(FRIEND)))
        friend_last = friend_sheet()
        check('and is still left alone', friend_last.get('level') == friend_before.get('level')
              and friend_last.get('levelUp') and friend_last.get('equipment') == friend_before.get('equipment')
              and friend.state().get('lastResult') == friend_sent,
              dict(level=friend_last.get('level'), waiting=friend_last.get('levelUp'), equipment=friend_last.get('equipment')))
        friend_net = friend.state()

        # ---- 6. The friend leaves, as a person closing their game does. Then Player2 on brings the companion back.
        for command in ('coopleave', 'quit'):
            try:
                friend.cmd(command)
            except (OSError, RuntimeError, ValueError):
                pass
        peers.remove(friend)
        try:
            friend.close()
        except Exception:
            pass
        empty = wait_for(seats, lambda s: s.get('taken') == 0, timeout=30)
        check('the friend left and the seat is empty', empty.get('taken') == 0 and FRIEND not in clients(),
              dict(seats_taken=empty.get('taken'), in_the_game=sorted(clients())))
        controller._handle('mode', 'scripted')
        took = run_until(lambda: controller.snapshot()['connected'] and own_sheet().get('valid'), 60)
        back = dict(level=own_sheet().get('level'), xp=own_sheet().get('xp'), equipment=own_sheet().get('equipment'))
        check('Player2 on with the seat free: the companion is back in the game', took is not None and name in clients(),
              dict(seconds=took, panel=controller.snapshot()['last_action']))
        check('with the level, experience and equipment it left with', back == left_with, dict(left_with=left_with, back=back))
        now = wait_for(seats, lambda s: s.get('present') == [guest_id(name)], timeout=20)
        check('and it holds the seat again', now.get('taken') == 1 and now.get('present') == [guest_id(name)],
              dict(seats=now, companion=guest_id(name)))
        notes = [e['text'] for e in controller.record.select(kinds=('noted',), newest_first=False)] if controller.record else []
        check('their record says they stepped away and came back', any('stepped away' in t for t in notes)
              and any('rejoined the journey' in t for t in notes), notes)
        nets = dict(companion=bridge.guest.state(), friend=friend_net)
        check('replication clean for both', all(n.get('unmatched') == 0 and n.get('violations') == 0 for n in nets.values()),
              {k: [n.get('unmatched'), n.get('violations')] for k, n in nets.items()})
        check('the companion program ran through all of it without a fault', not controller.snapshot()['error'] and not faults,
              dict(error=controller.snapshot()['error'], faults=faults[:3]))
    except Exception as error:  # report, never hide
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        for peer in reversed(peers):
            try:
                peer.close()
            except Exception:
                pass
        transcript.close()
        controller.executor.shutdown(wait=False, cancel_futures=True)
        controller.health_executor.shutdown(wait=False, cancel_futures=True)
        controller.memory_executor.shutdown(wait=True, cancel_futures=True)
        controller.close_memory()
        host_proc = bridge.host_proc
        if bridge.host:
            Soft(bridge.host).cmd('quit')  # play leaves the visible host running; a test host is ours to stop
        bridge.close()
        if host_proc:
            try:
                host_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                host_proc.terminate()
        passed = sum(1 for c in checks if c['passed'])
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks)
        (run / 'result.json').write_text(json.dumps(detail, indent=1))
        print(f'RESULT {passed} passed / {len(checks) - passed} failed -> {run}', flush=True)
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
