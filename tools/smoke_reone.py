"""Drive two real reone clients against isolated KotOR data over localhost."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def allocate_port(kind):
    with socket.socket(socket.AF_INET, kind) as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class Peer:
    def __init__(self, role, directory, game, control, udp, transcript, mode='story', *, executable=None, ask_to_join=0, headless=True, mute=True):
        self.role, self.directory, self.transcript = role, directory, transcript
        self.socket = None
        self.proc = None
        self.output = (directory / 'process-output.log').open('wb')
        args = [str(executable or directory / 'engine.exe'), '--game', str(game), '--hud', 'k1',
                '--headless', '1' if headless else '0', '--run-unfocused', '1', '--logsev', '3',
                '--control-port', str(control), '--coop-name', role, '--coop-mode', mode]
        if mute:
            args += ['--musicvol', '0', '--voicevol', '0', '--soundvol', '0', '--movievol', '0']
        if not headless:
            args += ['--fullscreen', '0', '--borderless', '0', '--width', '1024', '--height', '768']
        if role == 'HostPlayer':
            args += ['--host', str(udp), '--coop-ask-join', str(ask_to_join)]
        # A test host listens on 127.0.0.1 only (the engine's own switch for test runs): nothing reaches the
        # network, so Windows Firewall has nothing to ask about. Play never sets this.
        self.proc = subprocess.Popen(args, cwd=directory, stdout=self.output, env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
                                     stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        (directory / 'launch.json').write_text(json.dumps(dict(pid=self.proc.pid, args=args), indent=2))
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f'{role} exited during startup: {self.proc.returncode}; inspect {directory}')
            try:
                self.socket = socket.create_connection(('127.0.0.1', control), timeout=1)
                self.socket.settimeout(20)
                self.stream = self.socket.makefile('rwb', buffering=0)
                print(f'{role} ready on control port {control}, PID {self.proc.pid}', flush=True)
                return
            except OSError:
                time.sleep(0.3)
        self.proc.terminate()
        self.proc.wait(timeout=8)
        self.output.close()
        raise TimeoutError(f'{role}: no control port within 60 seconds')

    def cmd(self, command):
        self.stream.write((command + '\n').encode('utf-8'))
        line = self.stream.readline(8 * 1024 * 1024)
        if not line:
            raise RuntimeError(f'{self.role} closed its control socket for {command}')
        reply = json.loads(line)
        if not self.transcript.closed:
            self.transcript.write(json.dumps(dict(role=self.role, command=command, reply=reply)) + '\n')
            self.transcript.flush()
        return reply

    def state(self, command='netstatus'):
        reply = self.cmd(command)
        if not reply.get('ok'):
            raise RuntimeError(f'{self.role}: {command}: {reply}')
        return json.loads(''.join(reply.get('output', [])))

    def close(self):
        if self.proc is not None and self.proc.poll() is None:
            if self.socket is not None:
                try:
                    self.cmd('quit')
                except (OSError, ValueError, RuntimeError):
                    pass
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                self.proc.wait(timeout=8)
        if self.socket is not None:
            self.socket.close()
        self.output.close()


def wait_for(fn, predicate, timeout=40, pump=None):
    deadline, last = time.monotonic() + timeout, None
    while time.monotonic() < deadline:
        if pump:
            pump()
        last = fn()
        if predicate(last):
            return last
        time.sleep(0.4)
    raise TimeoutError(f'Condition not reached within {timeout}s; last={json.dumps(last)[:1500]}')


def gameplay(peer, timeout=40):
    stable, last_tick = 0, -1
    deadline = time.monotonic() + timeout
    peer.cmd('autoskipenable 1')
    peer.cmd('autoskipentries ' + ' '.join(['1'] * 16))
    # Auto-skip reply numbers are ONE-based; unlike pickreply's zero-based
    # row, zero means "do not auto-pick". The tagged source confirms val - 1.
    peer.cmd('autoskipreplies ' + ' '.join(['1'] * 64))
    while time.monotonic() < deadline:
        peer.cmd('skipmovie')
        state = peer.state('dumpstate')
        conversation = state.get('conversation')
        if conversation and conversation.get('entryEnded') and conversation.get('replies'):
            peer.cmd('pickreply 0')
        elif state.get('screen') == 'party_selection':
            peer.cmd('partyselect available')
        ok = state.get('screen') == 'in_game' and not state.get('movie') and not state.get('conversation')
        stable = stable + 1 if ok and state.get('tick', 0) > last_tick else 0
        last_tick = state.get('tick', 0)
        if stable >= 3:
            return state
        time.sleep(0.8)
    raise TimeoutError('Host did not reach stable gameplay')


def advance_dialogue(peer):
    state = peer.state('dumpstate')
    conversation = state.get('conversation')
    if state.get('movie'):
        peer.cmd('skipmovie')
    elif conversation and conversation.get('entryEnded') and conversation.get('replies'):
        peer.cmd('pickreply 0')
    elif state.get('screen') == 'party_selection':
        peer.cmd('partyselect available')


def object_by_id(peer, object_id):
    if peer.role == 'HostPlayer':
        dump = peer.state('dumpstate 200')
        return next((x for x in dump.get('party', []) + dump.get('nearby', []) if x.get('id') == object_id), None)
    dump = peer.state('coopdump')
    return next((x for x in dump.get('objects', []) if x.get('id') == object_id), None)


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _should_retry_tutorial_busy(mode, module, last_busy):
    """Retry at most once in Free Mode end_m01aa when k_pend_time01 -> k_pend_trask_d
    blocks input via NoClicksFor(0.5s) ('clicks') or end_trask01 entry 45 ('conversation')."""
    return (
        mode == 'free'
        and module == 'end_m01aa'
        and isinstance(last_busy, dict)
        and last_busy.get('source') in ('clicks', 'conversation')
    )


def stationary(peer, object_id):
    previous, stable = None, 0
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        current = object_by_id(peer, object_id)
        if current and previous and distance(current['pos'], previous['pos']) < 0.02:
            stable += 1
            if stable >= 3:
                return current
        else:
            stable = 0
        previous = current
        time.sleep(0.4)
    raise TimeoutError('Companion movement did not settle')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('story', 'free'), default='story')
    parser.add_argument('--run-file', default=str(ROOT / 'local/reone-current-run.json'),
                        help='JSON naming the Run, Host and Guest folders; defaults to the lab current run')
    args = parser.parse_args()
    run = json.loads(Path(args.run_file).read_text(encoding='utf-8-sig'))
    run_dir, game = Path(run['Run']), ROOT / 'test-install'
    results, peers = [], []
    def check(name, passed, detail=None):
        results.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail)}", flush=True)
        if not passed:
            raise AssertionError(name)
    host_port, guest_port, udp = allocate_port(socket.SOCK_STREAM), allocate_port(socket.SOCK_STREAM), allocate_port(socket.SOCK_DGRAM)
    while guest_port == host_port:
        guest_port = allocate_port(socket.SOCK_STREAM)
    try:
        with (run_dir / 'transcript.jsonl').open('w', encoding='utf-8') as transcript:
            host = Peer('HostPlayer', Path(run['Host']), game, host_port, udp, transcript, args.mode)
            peers.append(host)
            check('host control channel', True)
            guest = Peer('GuestPlayer', Path(run['Guest']), game, guest_port, udp, transcript, args.mode)
            peers.append(guest)
            check('guest control channel', True)
            check('host new game command', host.cmd('newgame 0').get('ok'))
            hs = gameplay(host)
            check('host simulates Endar Spire', hs.get('module') == 'end_m01aa' and hs.get('tick', 0) > 20,
                  dict(module=hs.get('module'), tick=hs.get('tick')))
            if args.mode == 'free':
                check('host clicks the tutorial footlocker', host.cmd('click end_locker01 now').get('ok'))
                wait_for(lambda: host.state('dumpstate'), lambda s: s.get('screen') == 'container',
                         timeout=30, pump=lambda: advance_dialogue(host))
                check('tutorial container really opens', True)
                check('host takes tutorial equipment', host.cmd('takeall').get('ok'))
                host.cmd('closescreen')
                host.cmd('equipauto @player')
                equipment_state = wait_for(lambda: host.state('dumpstate'),
                                           lambda s: any(p.get('tag') == 'player' and p.get('equipped') for p in s.get('party', [])),
                                           timeout=15, pump=lambda: advance_dialogue(host))
                check('host actually equips tutorial gear', True)
                gameplay(host)
            if args.mode == 'story':
                # Legacy Story Mode fixture, not a natural recruitment claim.
                host.cmd('spawncompanion end_trask 1')
            check('guest join command', guest.cmd(f'coopjoin 127.0.0.1:{udp}').get('ok'))
            if args.mode == 'free':
                wait_for(guest.state, lambda s: s.get('state') == 'joined')
                check('create independent guest character', guest.cmd('coopnewguest 0 GuestHero').get('ok'))
                gameplay(host)
            gn = wait_for(guest.state, lambda s: s.get('state') == 'joined' and s.get('loaded')
                          and s.get('replicas', 0) > 0 and (args.mode == 'free' or s.get('slot', {}).get('status') == 'assigned'))
            hn = wait_for(host.state, lambda s: s.get('players') == 2)
            check('host sees two players', hn.get('players') == 2)
            if args.mode == 'story':
                check('guest has an assigned companion', gn.get('slot', {}).get('status') == 'assigned', gn.get('slot'))
            else:
                bound = wait_for(lambda: guest.state('coopdump'), lambda s: s.get('controlled', 0) > 0)
                check('guest controls their Free Mode character', bound.get('controlled', 0) > 0, bound.get('controlled'))
            check('guest loads same module', gn.get('module') == hn.get('module') == 'end_m01aa')
            check('game works without KotOR II', hn.get('k2') == 'absent', hn.get('k2'))
            check('guest world has no unmatched replicas', gn.get('unmatched') == 0, gn.get('unmatched'))
            check('guest reports no replication violations', gn.get('violations') == 0, gn.get('violations'))
            gameplay(host)
            controlled = guest.state('coopdump')['controlled']
            before = object_by_id(guest, controlled)
            check('controlled companion has a replicated position', before is not None, controlled)
            if args.mode == 'free':
                host_guest = object_by_id(host, controlled)
                party_ids = [x['id'] for x in host.state('dumpstate')['party']]
                check('guest is their own character, outside the companion party',
                      host_guest is not None and host_guest.get('name') == 'GuestHero' and controlled not in party_ids,
                      dict(name=host_guest.get('name') if host_guest else None, controlled=controlled, party=party_ids))
            initial = before['pos']
            command = f'coopmove {initial[0] + 2:.3f} {initial[1]:.3f} 0'
            def host_busy_state():
                clients = host.state('netstatus').get('clients', [])
                if not clients:
                    return 0, None
                c = clients[0]
                return c.get('rejects', {}).get('busy', 0), c.get('lastBusyMove')
            pre_busy, _ = host_busy_state()
            retried_busy = False
            busy_retry = None
            def pump_move():
                nonlocal retried_busy, busy_retry
                if not retried_busy:
                    busy_count, last_busy = host_busy_state()
                    if busy_count > pre_busy:
                        retried_busy = True
                        module = host.state('dumpstate').get('module')
                        if _should_retry_tutorial_busy(args.mode, module, last_busy):
                            # KotOR's Endar Spire timer script k_pend_time01 triggers k_pend_trask_d
                            # 20.0s (600 ticks) after end_trask01 entry 73, issuing NoClicksFor(0.5f)
                            # (15 ticks) and scheduling end_trask01 entry 45 at +3 ticks. Refuse to
                            # mask any unexpected busy source or Story Mode busy rejection.
                            busy_retry = last_busy
                            gameplay(host)
                            guest.cmd(command)
            guest.cmd(command)
            after = wait_for(lambda: object_by_id(guest, controlled),
                             lambda x: x is not None and distance(x['pos'], initial) > 0.5,
                             timeout=25, pump=pump_move)
            move_detail = dict(before=initial, after=after['pos'])
            if busy_retry is not None:
                move_detail['busy_retry'] = busy_retry
            check('guest-driven companion actually moves', distance(after['pos'], initial) > 0.5,
                  move_detail)
            # A nearby target can be beyond the walkmesh edge. Test real movement
            # and convergence at the position the engine can reach, not an assumed
            # reachable destination.
            after = stationary(guest, controlled)
            host_object = object_by_id(host, controlled)
            check('host and guest agree on companion position', host_object is not None and distance(host_object['pos'], after['pos']) < 0.5,
                  dict(host=host_object.get('pos') if host_object else None, guest=after['pos']))
            check('guest replica follows authoritative position', distance(after['localPos'], after['pos']) < 0.5,
                  dict(local=after['localPos'], authoritative=after['pos']))
            check('give party credits command', host.cmd('givegold 1234').get('ok'))
            if args.mode == 'story':
                wallet = wait_for(guest.state, lambda s: s.get('inventory', {}).get('credits', 0) >= 1234)
                hn = host.state()
                check('shared party wallet agrees on both peers', wallet['inventory']['credits'] == hn.get('partyGold'),
                      dict(host=hn.get('partyGold'), guest=wallet['inventory']['credits']))
            else:
                hn = host.state()
                check('set guest-only test credits', host.cmd(f"coopcredits {hn['clients'][0]['id']} 432").get('ok'))
                wallet = wait_for(guest.state, lambda s: s.get('inventory', {}).get('credits') == 432)
                check('Free Mode keeps guest and host credits separate', host.state().get('partyGold') == 1234,
                      dict(host=host.state().get('partyGold'), guest=wallet['inventory']['credits']))
                check('guest character persists to its own runtime directory',
                      (Path(run['Guest']) / 'coop_guest_GuestPlayer.bin').is_file())
            gameplay(host)
            check('guest pause command', guest.cmd('cooppause 1').get('ok'))
            # MP-1 removed world pause for good; every later -mpN build tag keeps it removed.
            if re.search(r'-mp\d+', str(host.state().get('build') or '').lower()):
                time.sleep(0.5)
                check('MP-1 disables world pause on guest', not guest.state().get('paused'))
                check('MP-1 disables world pause on host', not host.state().get('paused'))
            else:
                paused = wait_for(guest.state, lambda s: s.get('paused') and s.get('pausedBy') == 'GuestPlayer')
                hn = host.state()
                check('guest pause reaches host', hn.get('paused') and hn.get('pausedBy') == 'GuestPlayer')
                guest.cmd('cooppause 0')
                wait_for(guest.state, lambda s: not s.get('paused'))
                check('both peers resume', not host.state().get('paused'))
            check('capture host rendered view', host.cmd('capture host-view.tga').get('ok'))
            check('capture guest rendered view', guest.cmd('capture guest-view.tga').get('ok'))
            (run_dir / 'host-state.json').write_text(json.dumps(host.state('dumpstate 200'), indent=2))
            (run_dir / 'guest-state.json').write_text(json.dumps(guest.state('dumpstate 200'), indent=2))
            (run_dir / 'host-net.json').write_text(json.dumps(host.state(), indent=2))
            (run_dir / 'guest-net.json').write_text(json.dumps(guest.state(), indent=2))
            (run_dir / 'console-help.json').write_text(json.dumps(host.cmd('help'), indent=2))
    except Exception as error:
        results.append(dict(name='exception', passed=False, detail=str(error)))
        print(f'RUN FAILED: {error}', flush=True)
        for peer in peers:
            for label, command in (('failure-state', 'dumpstate 200'), ('failure-net', 'netstatus'), ('failure-replicas', 'coopdump')):
                try:
                    snapshot = peer.state(command)
                    (peer.directory / f'{label}.json').write_text(json.dumps(snapshot, indent=2))
                except Exception:
                    pass
            try:
                peer.cmd('capture failure-view.tga')
            except Exception:
                pass
    finally:
        for peer in reversed(peers):
            try:
                peer.close()
                check(f'{peer.role} exits cleanly', peer.proc.returncode == 0, peer.proc.returncode)
            except Exception as error:
                results.append(dict(name='cleanup', passed=False, detail=str(error)))
        summary = dict(results=results, passed=sum(x['passed'] for x in results),
                       failed=sum(not x['passed'] for x in results), network='localhost UDP',
                       source='McChaffeeFAF/kotor-coop v0.5.2', mode=args.mode, game_path=str(game),
                       engine_sha256=hashlib.file_digest((Path(run['Host']) / 'engine.exe').open('rb'), 'sha256').hexdigest())
        (run_dir / 'result.json').write_text(json.dumps(summary, indent=2))
        print(f"RESULT: {summary['passed']} passed, {summary['failed']} failed", flush=True)
    return 0 if summary['failed'] == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
