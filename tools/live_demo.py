"""Visible KotOR host plus a persistent hidden simulated network guest."""
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import socket
import sys
import time
import uuid

from smoke_reone import Peer, allocate_port, advance_dialogue, distance, gameplay, object_by_id, stationary, wait_for

ROOT = Path(__file__).resolve().parents[1]
NAME = 'SimulatedFriend'
CURRENT = ROOT / 'local/live-demo-current.json'


def write_status(status):
    temporary = CURRENT.with_suffix('.tmp')
    temporary.write_text(json.dumps(status, indent=2), encoding='utf-8')
    temporary.replace(CURRENT)


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:6]
    run = ROOT / 'local/live-demos' / stamp
    run.mkdir(parents=True)
    sys.stdout = (run / 'worker.log').open('a', encoding='utf-8', buffering=1)
    sys.stderr = sys.stdout
    status = dict(phase='Starting', worker_pid=os.getpid(), run=str(run), ready=False,
                  host_visible=True, guest_name=NAME, port=27015, internet_test=False)
    write_status(status)
    host = guest = None
    handed_off = False
    transcript = (run / 'transcript.jsonl').open('w', encoding='utf-8')
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as port:
            port.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            port.bind(('0.0.0.0', 27015))
        saves = ROOT / 'play/host/saves'
        if saves.exists() and any(saves.iterdir()):
            raise RuntimeError('Existing play saves found; refusing to replace them with a demo')
        review = json.loads((ROOT / 'local/package-review.json').read_text(encoding='utf-8'))
        package = next(p for p in review if p['project'] == 'McChaffeeFAF/kotor-coop')
        expected = next(m['sha256'] for m in package['members'] if m['path'].endswith('/engine.exe'))
        executables, directories = {}, {}
        for role in ('host', 'join'):
            exe = ROOT / 'play' / role / 'engine.exe'
            with exe.open('rb') as source:
                if hashlib.file_digest(source, 'sha256').hexdigest() != expected:
                    raise RuntimeError('Prepared executable differs from the verified release')
            executables[role] = exe
            directories[role] = run / role
            directories[role].mkdir()
            for support in exe.parent.iterdir():
                if support.is_file() and support.suffix.lower() in ('.dll', '.erf'):
                    if support.is_symlink():
                        raise RuntimeError('Linked support file refused')
                    shutil.copy2(support, directories[role] / support.name)
        hp, gp = allocate_port(socket.SOCK_STREAM), allocate_port(socket.SOCK_STREAM)
        while gp == hp:
            gp = allocate_port(socket.SOCK_STREAM)
        host = Peer('HostPlayer', directories['host'], ROOT / 'test-install', hp, 27015, transcript, 'free',
                    executable=executables['host'], ask_to_join=1, headless=False, mute=False)
        status.update(phase='Preparing visible host', host_pid=host.proc.pid, host_control=hp)
        write_status(status)
        if not host.cmd('newgame 0 DemoHost').get('ok'):
            raise RuntimeError('Could not start the demo game')
        gameplay(host)
        host.cmd('click end_locker01 now')
        wait_for(lambda: host.state('dumpstate'), lambda s: s.get('screen') == 'container',
                 timeout=40, pump=lambda: advance_dialogue(host))
        host.cmd('takeall')
        host.cmd('closescreen')
        host.cmd('equipauto @player')
        wait_for(lambda: host.state('dumpstate'),
                 lambda s: any(p.get('tag') == 'player' and p.get('equipped') for p in s.get('party', [])),
                 timeout=20, pump=lambda: advance_dialogue(host))
        gameplay(host)
        guest = Peer(NAME, directories['join'], ROOT / 'test-install', gp, 27015, transcript, 'free',
                     executable=executables['join'])
        status.update(phase='Connecting simulated player', guest_pid=guest.proc.pid, guest_control=gp)
        write_status(status)
        guest.cmd('coopjoin 127.0.0.1:27015')
        wait_for(guest.state, lambda s: s.get('state') == 'joined')
        guest.cmd('coopnewguest 0 ' + NAME)
        def matching():
            return next((c for c in host.state().get('clients', []) if c.get('name') == NAME), None)
        pending = wait_for(matching, lambda c: c is not None and c.get('approval') == 'pending')
        host.cmd(f"coopapprove {pending['id']} 1")
        gameplay(host)
        def avatar():
            data = guest.state('coopdump')
            return next((o for o in data.get('objects', []) if o.get('id') == data.get('controlled')), None)
        body = wait_for(avatar, lambda o: o is not None, pump=lambda: advance_dialogue(host))
        start = body['pos']
        guest.cmd(f'coopmove {start[0] + 1.5:.3f} {start[1]:.3f} 0')
        moved = wait_for(avatar, lambda o: o is not None and distance(o['pos'], start) > 0.3,
                         timeout=25, pump=lambda: advance_dialogue(host))
        gameplay(host)
        # Handoff: do not auto-answer any of the host player's later conversations.
        host.cmd('autoskipenable 0')
        guest.cmd('coopsay SimulatedFriend connected. I will stay nearby.')
        host.cmd('capture live-host.tga')
        (run / 'host-ready-state.json').write_text(json.dumps(host.state('dumpstate 200'), indent=2))
        (run / 'guest-ready-net.json').write_text(json.dumps(guest.state(), indent=2))
        (run / 'host-ready-gui.json').write_text(json.dumps(host.cmd('guidump BTN_OK BTN_CANCEL'), indent=2))
        handed_off = True
        status.update(phase='Ready', ready=True, host_controlled_by_user=True, dialogue_auto_answer=False,
                      bot_moves=1, bot_distance_moved=distance(moved['pos'], start), guest_id=moved['id'],
                      stop_instruction='Close the host game window to stop the guest/helper',
                      saves='Isolated demo saves retained under play/host/saves')
        write_status(status)
        last_move, side, anchor, last_id = 0.0, 1, moved['pos'], moved['id']
        while host.proc.poll() is None:
            if guest.proc.poll() is not None:
                raise RuntimeError('The simulated guest exited')
            if (run / 'stop-guest').exists():
                status.update(phase='Guest stopped', ready=False, host_left_running=True)
                break
            hs = host.state('dumpstate 200')
            if hs.get('screen') != 'in_game' or hs.get('paused') or hs.get('conversation') or hs.get('movie'):
                time.sleep(1)
                continue
            body = avatar()
            leader = next((p for p in hs.get('party', []) if p.get('id') == hs.get('leader')), None)
            if body is not None and leader is not None:
                if body['id'] != last_id:
                    anchor, last_id = body['pos'], body['id']
                now = time.monotonic()
                separation = distance(body['pos'], leader['pos'])
                target = None
                if separation > 4.5 and now - last_move > 2:
                    dx = (body['pos'][0] - leader['pos'][0]) / separation
                    dy = (body['pos'][1] - leader['pos'][1]) / separation
                    target = [leader['pos'][0] + dx * 2.5, leader['pos'][1] + dy * 2.5]
                    anchor = target
                elif now - last_move > 7:
                    target = [anchor[0] + side * 0.9, anchor[1]]
                    side *= -1
                if target is not None:
                    response = guest.cmd(f'coopmove {target[0]:.3f} {target[1]:.3f} 0')
                    if response.get('ok'):
                        status['bot_moves'] += 1
                    last_move = now
                status.update(last_seen_utc=datetime.now(timezone.utc).isoformat(), guest_id=body['id'],
                              guest_position=body['pos'], leader_position=leader['pos'], separation=separation)
                write_status(status)
            time.sleep(1)
        if host.proc.poll() is not None:
            status.update(phase='Host closed', ready=False)
    except Exception as error:
        status.update(phase='Failed', ready=False, error=str(error), host_left_running=bool(handed_off))
        print('LIVE DEMO ERROR: ' + str(error), flush=True)
        for peer in (host, guest):
            if peer is not None and peer.proc.poll() is None:
                try:
                    (run / ('failure-' + peer.role + '.json')).write_text(json.dumps(peer.state('dumpstate 200'), indent=2))
                except Exception:
                    pass
    finally:
        if guest is not None:
            try:
                guest.close()
            except Exception as error:
                status['guest_cleanup_error'] = str(error)
        if host is not None and (not handed_off or host.proc.poll() is not None):
            try:
                host.close()
            except Exception as error:
                status['host_cleanup_error'] = str(error)
        transcript.close()
        write_status(status)
        (run / 'final-status.json').write_text(json.dumps(status, indent=2))
    return 1 if status.get('phase') == 'Failed' else 0


if __name__ == '__main__':
    sys.exit(main())
