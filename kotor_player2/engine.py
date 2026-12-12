"""Bounded adapter for a separately installed, pinned co-op engine.

This module contains original protocol orchestration, not engine code.
"""
import atexit
import base64
import ctypes
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import threading
import time

from . import games, install_repair
from .build import legal_level_choice, level_line
from .profile import SKILLS, side, validate_build

ENGINE_SHA256 = '0b56b95879d5403404ebc9ddc57d9eded7f295cd44a540fe54f2d0d807cce4ba'
CLASS_SLOTS = {('scoundrel','male'):0, ('scout','male'):1, ('soldier','male'):2,
               ('soldier','female'):3, ('scout','female'):4, ('scoundrel','female'):5}
# Follow distances in metres: start walking beyond START, stop inside STOP, run beyond RUN.
FOLLOW_START, FOLLOW_STOP, FOLLOW_RUN = 3.5, 2.5, 7.0
# Following and not getting anywhere: moved less than STUCK_MOVED in STUCK_SECONDS. A shut door this near is opened first.
STUCK_SECONDS, STUCK_MOVED, STUCK_DOOR_REACH = 5.0, 0.4, 4.0
SKILL_CONTROLS = dict(zip(SKILLS, ('COM','DEM','STE','AWA','PER','REP','SEC','TRE')))
SKILL_POINTS = dict(zip(SKILLS, ('COMPUTER_USE','DEMOLITIONS','STEALTH','AWARENESS',
                               'PERSUADE','REPAIR','SECURITY','TREAT_INJURY')))

_REJECT_LOG_RE = re.compile(r'Co-op:\s*rejected by host\s*\[([a-z0-9_]+)\]:\s*(.+)$', re.IGNORECASE)
_REJECT_LEGACY_RE = re.compile(r'Co-op:\s*the host rejected the join:\s*([a-z0-9_]+)\s*(.*)$', re.IGNORECASE)
_CLIENT_REJECT_BANNER_RE = re.compile(r'\[CLIENT REJECT\]\s*reason=([a-z0-9_]+)\s+message=(.+)$', re.IGNORECASE)
_PATH_USER_WIN_RE = re.compile(r'([A-Za-z]:[\\/]+Users[\\/]+)([^\\/\s"\':;]+)', re.IGNORECASE)
_PATH_USER_UNIX_RE = re.compile(r'(/(?:Users|home)/)([^/\s"\':;]+)')


def _scrub_client_log_text(text: str) -> str:
    clean = str(text or '').strip()
    clean = _PATH_USER_WIN_RE.sub(r'\1<USER>', clean)
    clean = _PATH_USER_UNIX_RE.sub(r'\1<USER>', clean)
    return clean[:240]


def parse_client_reject_from_log(log_paths) -> dict:
    """Return latest structured handshake rejection / connection failure from engine or wrapper logs."""
    if isinstance(log_paths, (str, Path)):
        paths = [Path(log_paths)]
    else:
        paths = [Path(p) for p in (log_paths or ()) if p]
    found = {'reason': '', 'message': ''}
    for p in paths:
        if not p.is_file():
            continue
        try:
            lines = p.read_text(encoding='utf-8', errors='replace').splitlines()[-120:]
        except OSError:
            continue
        for ln in reversed(lines):
            m = _REJECT_LOG_RE.search(ln)
            if m:
                return {
                    'reason': m.group(1).strip().lower(),
                    'message': _scrub_client_log_text(m.group(2)),
                }
            m_b = _CLIENT_REJECT_BANNER_RE.search(ln)
            if m_b:
                return {
                    'reason': m_b.group(1).strip().lower(),
                    'message': _scrub_client_log_text(m_b.group(2)),
                }
            m_old = _REJECT_LEGACY_RE.search(ln)
            if m_old:
                reason = m_old.group(1).strip().lower()
                detail = _scrub_client_log_text(m_old.group(2))
                return {'reason': reason, 'message': detail or f'Host rejected join ({reason}).'}
            if not found['message'] and ('Lost the connection to the host.' in ln or 'Could not connect to the host' in ln):
                found = {'reason': 'disconnected', 'message': _scrub_client_log_text(ln)}
    return found


def available_port(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET,kind) as sock:
        sock.bind(('127.0.0.1',0))
        return sock.getsockname()[1]


def engine_binary_name(os_name: str | None = None) -> str:
    """Return the engine executable filename for `os_name` (defaults to current OS)."""
    target = os.name if os_name is None else str(os_name).strip().lower()
    return 'engine.exe' if target in ('nt', 'win32', 'windows') else 'engine'


def process_running(pid):
    # os.kill(pid, 0) is not a safe Windows liveness probe; POSIX uses signal 0 directly.
    if not isinstance(pid,int) or pid <= 0:
        return False
    if os.name != 'nt':
        try:
            os.kill(pid, 0)
            return True
        except PermissionError:
            return True
        except OSError:
            return False
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.restype=ctypes.c_void_p
    kernel.OpenProcess.argtypes=[ctypes.c_ulong,ctypes.c_int,ctypes.c_ulong]
    kernel.GetExitCodeProcess.argtypes=[ctypes.c_void_p,ctypes.POINTER(ctypes.c_ulong)]
    kernel.CloseHandle.argtypes=[ctypes.c_void_p]
    handle=kernel.OpenProcess(0x1000,False,pid)
    if not handle:
        return False
    try:
        code=ctypes.c_ulong()
        return bool(kernel.GetExitCodeProcess(handle,ctypes.byref(code))) and code.value==259
    finally:
        kernel.CloseHandle(handle)


class Channel:
    def __init__(self,port,timeout=20):
        self._io_lock = threading.RLock()
        self.socket=socket.create_connection(('127.0.0.1',int(port)),timeout=2)
        self.socket.settimeout(timeout)
        try:
            self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self.stream=self.socket.makefile('rb',buffering=65536)
        self.transcript=None

    def cmd(self,command):
        if '\n' in command or '\r' in command:
            raise ValueError('A control command must be one line.')
        with self._io_lock:
            self.socket.sendall((command+'\n').encode('utf-8'))
            line=self.stream.readline(8*1024*1024)
            if not line:
                raise RuntimeError('The game control connection closed.')
            result=json.loads(line)
            if self.transcript:
                self.transcript.write(json.dumps(dict(command=command,result=result))+'\n')
                self.transcript.flush()
            if not result.get('ok'):
                raise RuntimeError('Game refused '+command.split()[0]+': '+' '.join(result.get('output',[])))
            return result

    def state(self,command='netstatus'):
        return json.loads(''.join(self.cmd(command).get('output',[])))

    def close(self):
        self.stream.close()
        self.socket.close()


def wait_for(fn,predicate,timeout=30):
    deadline=time.monotonic()+timeout
    last=None
    while time.monotonic()<deadline:
        last=fn()
        if predicate(last):
            return last
        time.sleep(0.15)
    raise TimeoutError('Game state did not become ready within the bounded wait.')


def upstream_engine_set(root):
    """The pinned upstream v0.5.2 release, as prepared in play/host and play/join."""
    root=Path(root)
    return dict(name='upstream v0.5.2',host=root/'play/host',join=root/'play/join',
                sha256=ENGINE_SHA256,linux_sha256='',binary_name=engine_binary_name(),
                host_args=[],guest_dir='guest')


def engine_set(root, *, os_name: str | None = None):
    """Which prepared engines the companion runs: host folder, join folder, expected hash.

    Default: the pinned upstream release. When play/fork/engine.json exists, the build of the
    owner's engine fork that it describes is used instead (owner's decision, 2026-11-11).
    Delete or rename that file to go back. Host and guest must be the same build, so a set
    always covers both. The manifest can only name a hash and known options; it cannot add
    arbitrary command-line arguments.
    """
    root=Path(root)
    manifest=root/'play/fork/engine.json'
    if not manifest.is_file():
        return upstream_engine_set(root)
    if manifest.is_symlink() or manifest.stat().st_size>64*1024:
        raise ValueError('Fork engine manifest is linked or unexpectedly large.')
    data=json.loads(manifest.read_text(encoding='utf-8'))
    if not isinstance(data,dict):
        raise ValueError('Fork engine manifest must be a JSON object.')
    sha=data.get('sha256')
    if not isinstance(sha,str) or not re.fullmatch(r'[0-9a-f]{64}',sha):
        raise ValueError('Fork engine manifest needs the engine sha256 (64 lowercase hex).')
    linux_sha=data.get('linux_sha256','')
    if linux_sha is None:
        linux_sha=''
    if linux_sha != '' and (not isinstance(linux_sha,str) or not re.fullmatch(r'[0-9a-f]{64}',linux_sha)):
        raise ValueError('Fork engine manifest linux_sha256 must be 64 lowercase hex.')
    seats=data.get('party_seats',0)
    if type(seats) is not int or not 0<=seats<=2:
        raise ValueError('party_seats must be 0, 1 or 2.')
    name=data.get('name','engine fork build')
    if not isinstance(name,str) or not 1<=len(name)<=120:
        raise ValueError('Fork engine manifest name must be 1-120 characters.')
    brain=data.get('guest_brain',False)
    if type(brain) is not bool:
        raise ValueError('guest_brain must be true or false.')
    target_os=os.name if os_name is None else str(os_name).strip().lower()
    active_sha=(linux_sha or sha) if target_os not in ('nt','win32','windows') else sha
    # guest_brain: the host lets a guest's own character on auto-combat be fought for by the game's companion brain.
    return dict(name=name,host=root/'play/fork/host',join=root/'play/fork/join',sha256=active_sha,
                linux_sha256=linux_sha,binary_name=engine_binary_name(target_os),
                host_args=(['--coop-party-seats',str(seats)] if seats else [])+(['--coop-guest-brain'] if brain else []),
                guest_dir='guest-fork')


SEATS_LOOK_SECONDS=5   # how often the host is asked who sits in its party seats
IDS_KEPT_SECONDS=120   # how long who an id belonged to is kept, for a choice carried out after the body was made anew
SEAT_AWAY_SECONDS=120   # how long one seated a moment ago counts as still with them while their body is away
AWAY_WORDS="that player's character is not here"   # the game's own words for a body away for a moment
DUEL_REST_SECONDS=120  # after a duel, how long before either of them can start another


def with_seats(host_args,seats):
    """The host's arguments with the number of party seats asked for (two companions need two). None leaves them as
    the engine set has them. Only the fork's host knows the option; the upstream engine is never given it."""
    args=list(host_args or [])
    if seats is None:
        return args
    if type(seats) is not int or not 0<=seats<=2:
        raise ValueError('party_seats must be 0, 1 or 2.')
    if '--coop-party-seats' in args:
        at=args.index('--coop-party-seats')
        del args[at:at+2]
    return (['--coop-party-seats',str(seats)] if seats else [])+args


def verify_engine(path,sha256=ENGINE_SHA256):
    path=Path(path)
    if path.is_symlink() or not path.is_file():
        raise RuntimeError('Prepared engine is missing or linked.')
    with path.open('rb') as source:
        if hashlib.file_digest(source,'sha256').hexdigest()!=sha256:
            raise RuntimeError('Engine differs from the expected build; refusing to run it.')


# A test run's own copy of the engine is thrown away when the tool that made it ends (the owner's instruction,
# 2026-11-13: each run left about 60 MB behind, 13 GB after 219 runs). Only a copy inside a test run's folder; what
# play runs from is never touched. The engine's logs and any pictures it took stay: they are the record of the run.
# KOTOR_KEEP_TEST_ENGINES=1 keeps the whole copy, for looking into a fault.
TEST_RUN_FOLDERS=('player2-engine-runs','reone-runs')
KEPT_FROM_A_COPY=('.log','.tga','.png','.bmp','.jpg')
_copies_to_discard=[]


def is_test_engine_copy(directory):
    """Whether this is a folder inside one run of a test tool: local/<runs>/<one run>/<the copy>."""
    parts=Path(directory).resolve().parts
    return any(parts[i]=='local' and parts[i+1] in TEST_RUN_FOLDERS and len(parts)>=i+4 for i in range(len(parts)-1))


def discard_engine_copy(directory):
    """Remove a test run's engine copy, all but its logs and pictures. Returns how many files could not be
    removed (the game that ran from it may still be closing)."""
    if not is_test_engine_copy(directory):
        raise ValueError('Not an engine copy inside a test run; nothing removed.')
    left=0
    for path in sorted(Path(directory).rglob('*'),key=lambda p:len(p.parts),reverse=True):
        try:
            if path.is_symlink() or path.is_file():
                if path.suffix.lower() not in KEPT_FROM_A_COPY:
                    path.unlink()
            elif path.is_dir() and not any(path.iterdir()):
                path.rmdir()
        except OSError:
            left+=1
    return left


def _discard_engine_copies(wait=20):
    deadline=time.monotonic()+wait
    for directory in _copies_to_discard:
        while discard_engine_copy(directory) and time.monotonic()<deadline:
            time.sleep(0.5)


def discard_engine_copy_at_exit(directory):
    """Have a test run's engine copy removed when this program ends. False, and nothing done, for any other folder."""
    directory=Path(directory).resolve()
    if os.environ.get('KOTOR_KEEP_TEST_ENGINES')=='1' or not is_test_engine_copy(directory):
        return False
    if directory not in _copies_to_discard:
        if not _copies_to_discard:
            atexit.register(_discard_engine_copies)
        _copies_to_discard.append(directory)
    return True


def copy_runtime(source,destination):
    destination=Path(destination)
    destination.mkdir(parents=True,exist_ok=True)
    discard_engine_copy_at_exit(destination)
    for item in Path(source).iterdir():
        if item.is_file() and item.suffix.lower() in ('.exe','.dll','.erf'):
            if item.is_symlink():
                raise RuntimeError('Linked runtime support file refused.')
            target=destination/item.name
            if target.is_symlink():
                raise RuntimeError('Linked runtime destination refused.')
            if not target.exists():
                shutil.copy2(item,target)
            elif item.read_bytes()!=target.read_bytes():
                raise RuntimeError('Existing runtime file differs; refusing overwrite: '+item.name)


WINDOW='KOTOR_PLAYER2_WINDOW'


def desktop_size():
    """The desktop's size in real pixels, or None when Windows will not say."""
    try:
        user=ctypes.windll.user32
        user.SetProcessDPIAware()   # otherwise a scaled desktop is reported smaller than it is
        size=int(user.GetSystemMetrics(0)),int(user.GetSystemMetrics(1))
    except (AttributeError,OSError):
        return None
    return size if size[0]>=640 and size[1]>=480 else None


def window_arguments(setting=None, desktop=None, *, refresh_rate=None, display_mode=None):
    """How the game you watch is shown. The whole screen, as a borderless window over the desktop (the owner,
    2026-11-13: a fixed 1024 by 768 window read as "the game doesn't support full screen"). KOTOR_PLAYER2_WINDOW set
    to a size such as 1280x720 gives a window of that size instead. Supports 4K (3840x2160), 2K (2560x1440), ultrawide
    (3440x1440), and --refresh-rate (0 = max supported by the display)."""
    setting = os.environ.get(WINDOW, '') if setting is None else setting
    mode = str(display_mode).strip().lower() if display_mode is not None else None
    hz_args = ['--refresh-rate', str(max(0, int(refresh_rate)))] if refresh_rate is not None else []
    sized = re.fullmatch(r'(\d{3,5})x(\d{3,5})(?:@(\d{2,4}|max))?', setting.strip().lower())
    if sized:
        fs_flag = '1' if mode == 'fullscreen' else '0'
        bl_flag = '1' if mode == 'borderless' else '0'
        if sized.group(3):
            hz_args = ['--refresh-rate', '0' if sized.group(3) == 'max' else str(int(sized.group(3)))]
        return ['--fullscreen', fs_flag, '--borderless', bl_flag, '--width', sized.group(1), '--height', sized.group(2)] + hz_args
    size = desktop if desktop is not None else desktop_size()
    if not size:
        return ['--fullscreen', '0', '--borderless', '0', '--width', '1024', '--height', '768'] + hz_args
    fs_flag = '1' if mode == 'fullscreen' else '0'
    bl_flag = '1' if (mode is None or mode == 'borderless') else '0'
    return ['--fullscreen', fs_flag, '--borderless', bl_flag, '--width', str(size[0]), '--height', str(size[1])] + hz_args


def start_engine(executable,game,directory,name,control,*,host_port=None,visible=False,
                 sha256=ENGINE_SHA256,host_args=(),this_pc_only=False,hud='k1',
                 k2_dir=None,k2_merge=False,no_story=False,
                 fake_lag_ms=0,fake_loss_pct=0.0,fake_jitter_ms=0):
    verify_engine(executable,sha256)
    if not (Path(game)/'chitin.key').is_file():
        raise RuntimeError('Isolated game data is missing.')
    command=[str(executable),'--game',str(game),'--hud',str(hud or 'k1'),'--coop-mode','free',
             '--coop-name',name,'--control-port',str(control),'--run-unfocused','1',
             '--headless','0' if visible else '1','--logsev','2']
    if int(fake_lag_ms or 0) > 0:
        command+=['--coop-fake-lag-ms',str(int(fake_lag_ms))]
    if float(fake_loss_pct or 0.0) > 0.0:
        command+=['--coop-fake-loss-pct',str(float(fake_loss_pct))]
    if int(fake_jitter_ms or 0) > 0:
        command+=['--coop-fake-jitter-ms',str(int(fake_jitter_ms))]
    if k2_dir:
        command+=['--k2game',str(k2_dir),'--k2merge','1' if k2_merge else '0']
    if visible:
        command+=window_arguments()
    else:
        command+=['--musicvol','0','--voicevol','0','--soundvol','0','--movievol','0']
    if host_port is not None:
        command+=['--host',str(host_port),'--coop-ask-join','1']+list(host_args)
        if no_story:
            command+=['--coop-no-story']
    output=(Path(directory)/'companion-process.log').open('ab')
    try:
        # A host that only this PC has to reach listens on 127.0.0.1: nothing reaches the network, so Windows
        # Firewall has nothing to ask about. That is every hidden (test) host, and the game you play when it is
        # started for the companion, who joins from this PC. A game started for a friend is never restricted.
        local=host_port is not None and (this_pc_only or not visible)
        env=dict(os.environ,REONE_COOP_LOOPBACK='1' if local else '0') if host_port is not None else None
        proc=subprocess.Popen(command,cwd=directory,stdout=output,stderr=subprocess.STDOUT,env=env,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    finally:
        output.close()
    deadline=time.monotonic()+45
    while time.monotonic()<deadline:
        if proc.poll() is not None:
            raise RuntimeError('Owned game process exited during startup.')
        try:
            return proc,Channel(control)
        except OSError:
            time.sleep(0.2)
    proc.terminate()
    proc.wait(timeout=8)
    raise TimeoutError('Owned game process did not expose its control port.')


def gui_values(channel,tags):
    result={}
    for line in channel.cmd('guidump '+' '.join(tags)).get('output',[]):
        match=re.match(r'(\S+) at=.*?visible=(\d) text="(.*)"',line)
        if match:
            result[match[1]]=dict(visible=match[2]=='1',text=match[3])
    return result


def click(channel,tag):
    channel.cmd('guiclick '+tag)


def allocate_skills(channel,priorities):
    order=list(priorities)+[x for x in SKILLS if x not in priorities]
    # Only visible plus controls may be clicked. The game's own point costs,
    # rank caps and class/cross-class rules remain authoritative.
    for _ in range(128):
        values=gui_values(channel,[SKILL_CONTROLS[x]+'_PLUS_BTN' for x in order])
        skill=next((x for x in order if values.get(SKILL_CONTROLS[x]+'_PLUS_BTN',{}).get('visible')),None)
        if skill is None:
            break
        click(channel,SKILL_CONTROLS[skill]+'_PLUS_BTN')
    else:
        raise RuntimeError('Skill allocation did not converge; character was not accepted.')
    values=gui_values(channel,[SKILL_POINTS[x]+'_POINTS_BTN' for x in SKILLS])
    ranks={x:int(values[SKILL_POINTS[x]+'_POINTS_BTN']['text']) for x in SKILLS}
    click(channel,'BTN_ACCEPT')
    return ranks


def starting_choice(channel,slot,build,choose=None):
    """(choice text, summary, why) for a new character's skills and first feat, or None when the engine
    cannot say what may be chosen (the upstream engine). choose(options) is the companion's own
    pick, as at a level-up; without it, or if it fails, their skill priorities are followed as far
    as the rules allow. build.legal_level_choice keeps the result inside the game's limits."""
    try:
        options=channel.state('coopguestoptions '+str(slot))
    except RuntimeError:
        return None
    picked=None
    if choose:
        try:
            picked=choose(options)
        except Exception:
            picked=None  # a mind that cannot be asked never stops a character being made
    why=''
    if isinstance(picked,dict):
        why=str(picked.get('why') or '').strip()
    else:
        ids={s['name']:s['id'] for s in options['skills']['list']}
        picked=dict(skills=[dict(id=ids[name],ranks=10) for name in build['skill_priority'] if name in ids])
    choice,summary=legal_level_choice(options,picked)
    return choice,summary,why


def create_guest(channel,profile,choose=None):
    build=validate_build(profile['build'])
    slot=CLASS_SLOTS[(build['class_name'],build['gender'])]
    channel.cmd('coopguestscreen')
    # A hidden game or scripted quick path builds directly from coopguestoptions + coopnewguest,
    # carrying alignment ('stand') and LLM/priority starting choices before falling back to clicking GUI controls.
    start=starting_choice(channel,slot,build,choose)
    if start:
        choice,summary,why=start
        try:
            # Their own stand between dark and light is carried on their character in the game from the start.
            stand=(profile.get('alignment') or {}).get('value')
            channel.cmd(f"coopnewguest {slot} {profile['name']} {choice}"+(f' {stand}' if type(stand) is int else ''))
        except RuntimeError:
            start=None  # refused: fall back below
        else:
            return dict(class_name=build['class_name'],gender=build['gender'],skills=summary['skills'],
                        feats=summary['feats'],starting=level_line(summary),starting_why=why,
                        skill_priorities_applied=not why,custom_skills_supported=False,
                        source='quick creation with a chosen first level')
    if gui_values(channel,['BTN_SEL1']).get('BTN_SEL1'):
        click(channel,'BTN_SEL'+str(slot+1))
        click(channel,'CUST_CHAR_BTN')
        click(channel,'BTN_STEPNAME1')
        click(channel,'BTN_ACCEPT')
        click(channel,'BTN_STEPNAME2')
        click(channel,'BTN_RECOMMENDED')
        click(channel,'BTN_ACCEPT')
        click(channel,'BTN_STEPNAME3')
        ranks=allocate_skills(channel,build['skill_priority'])
        click(channel,'BTN_STEPNAME4')
        click(channel,'BTN_RECOMMENDED')
        click(channel,'BTN_ACCEPT')
        click(channel,'BTN_STEPNAME5')
        channel.cmd('key end')
        for _ in range(40):
            channel.cmd('key backspace')
        for char in profile['name'].lower():
            # Identity validation permits underscores/digits, but name-entry key
            # synthesis supports only letters/digits; a readable space for '_'.
            channel.cmd('key '+('space' if char=='_' else char))
        click(channel,'END_BTN')
        click(channel,'BTN_STEPNAME6')
        return dict(class_name=build['class_name'],gender=build['gender'],skills=ranks,skill_priorities_applied=True,
                    custom_skills_supported=True,
                    source='custom character-generation controls; awaiting admitted sheet')
    channel.cmd('coopnewguest '+str(slot)+' '+profile['name'])
    return dict(class_name=build['class_name'],gender=build['gender'],skills=None,
                skill_priorities_applied=False,custom_skills_supported=False,
                source='pinned engine quick creation; engine-recommended skills')


def custom_level_up(channel,priorities):
    before=channel.state()
    if not before.get('sheet',{}).get('levelUp'):
        raise RuntimeError('No legal guest level-up is currently offered.')
    channel.cmd('openmenu character')
    click(channel,'BTN_LEVELUP')
    if not gui_values(channel,['BTN_STEPNAME2']).get('BTN_STEPNAME2'):
        channel.cmd('closescreen')
        raise RuntimeError('This engine does not expose nested skill controls. Preferences are saved; no custom level-up was applied.')
    ranks=None
    for _ in range(8):
        values=gui_values(channel,['BTN_STEPNAME'+str(x) for x in range(1,6)])
        active=next((i for i in range(1,6) if values.get('BTN_STEPNAME'+str(i),{}).get('visible') and
                     _try_step(channel,i)),None)
        if active is None:
            raise RuntimeError('No active level-up step could be opened.')
        if active==5:
            break
        if active==2:
            ranks=allocate_skills(channel,priorities)
        else:
            click(channel,'BTN_RECOMMENDED')
            click(channel,'BTN_ACCEPT')
    after=wait_for(channel.state,lambda x:x.get('sheet',{}).get('level',0)>before['sheet']['level'],timeout=12)
    return dict(level=after['sheet']['level'],skills=ranks)


def _try_step(channel,step):
    # Disabled step buttons can be visible. A click that does not change the
    # page leaves its own step control present; detect that instead of assuming.
    click(channel,'BTN_STEPNAME'+str(step))
    if step==5:
        return channel.state('dumpstate').get('screen')!='character_generation'
    return not gui_values(channel,['BTN_STEPNAME'+str(step)]).get('BTN_STEPNAME'+str(step))


CHAT_LINE_BYTES=190      # the host refuses any chat line over 200 bytes, silently for the speaker
# Curly quotes, long dashes and the like, which models write and the game's font may not draw.
TYPOGRAPHY=str.maketrans({'\u2018':"'",'\u2019':"'",'\u201c':'"','\u201d':'"','\u2013':'-','\u2014':' - ',
                          '\u2010':'-','\u2011':'-','\u2026':'...','\u00a0':' ','\u202f':' '})
CHAT_LINES_PER_REPLY=4   # and allows a guest five lines in five seconds


def chat_lines(text,limit=CHAT_LINE_BYTES,most=CHAT_LINES_PER_REPLY):
    """Split a reply into chat lines the host will accept, at sentence ends where it can."""
    clean=re.sub(r';\s+',' - ',text.translate(TYPOGRAPHY))
    clean=re.sub(r' +',' ',re.sub(r'[\x00-\x1f\x7f;]',' ',clean)).strip()
    lines=[]
    while clean and len(lines)<most:
        if len(clean.encode('utf-8'))<=limit:
            lines.append(clean)
            clean=''
            break
        cut=len(clean.encode('utf-8')[:limit].decode('utf-8',errors='ignore'))
        window=clean[:cut]
        end=max(window.rfind('. '),window.rfind('! '),window.rfind('? '))
        if end>=cut//3:
            split=end+1
        else:
            space=window.rfind(' ')
            split=space if space>=cut//3 else cut
        lines.append(clean[:split].strip())
        clean=clean[split:].strip()
    if clean and lines:
        # More was said than the host lets through at once: show that it was cut.
        kept=lines[-1].encode('utf-8')[:limit-3].decode('utf-8',errors='ignore').rstrip()
        lines[-1]=kept+'...'
    return lines


# With the chat drawn at a readable size (GameBridge.chat_time) a line of the host's full length runs off the edge
# of the screen, which does not wrap it. Lines are then kept this short, and one more of them is allowed.
CHAT_LINE_READABLE=(90,5)


def say(channel,text,heard=None):
    """Says it aloud as chat lines; returns them. heard(lines) is told them all before the first is sent, so whoever
    hears the first can be given the whole of it (a long line goes out as two or more)."""
    limit,most=getattr(channel,'chat_fit',None) or (CHAT_LINE_BYTES,CHAT_LINES_PER_REPLY)
    lines=chat_lines(text,limit,most)
    if heard is not None:
        heard(lines)
    for line in lines:
        channel.cmd('coopsay '+line)
    return lines


def distance(a,b):
    return math.dist(a[:2],b[:2])


# What they see around them, in paces from where they stand. The host's game lists everything within 80 of the
# player; nothing here needs the engine to say more (checked in a hidden game, 2026-11-12: ninety things listed
# at the start of the Endar Spire, the next door twenty-seven paces off).
SEE_NEAR=18                             # anyone and anything
SEE_THINGS=30                           # doors and things that can be used: "go and open that door"
SEEN_FURTHER=('door','placeable')
UNSEEN_TYPES=('waypoint','encounter')   # invisible markers and spawn zones; non-selectable triggers are filtered below


DEED_SCRIPTS=('k_act_darksml','k_act_darkmed','k_act_lightsml','k_act_lightmed')


OPEN_HOST='KOTOR_PLAYER2_OPEN_HOST'


class GameBridge:
    def __init__(self,root,profile,*,host_port=27015,visible=True,host_runtime=None,guest_runtime=None,
                 this_pc_only=None,hud='k1',k2_dir=None,k2_merge=False,no_story=False):
        """host_port, visible and the two runtime folders exist for bot tests, which run a
        hidden host on a free port in disposable copies. Play uses the defaults.

        this_pc_only: a game started for the companion listens on this PC only, so Windows Firewall never
        asks about it. KOTOR_PLAYER2_OPEN_HOST=1 turns that off, for a friend who is to take the seat later
        in the same sitting."""
        self.this_pc_only=(os.environ.get(OPEN_HOST,'') in ('','0')) if this_pc_only is None else bool(this_pc_only)
        self.host_local=False
        self.root=Path(root).resolve()
        self.profile=profile
        self.host=self.guest=None
        self.host_proc=self.guest_proc=None
        self.host_pid=None
        self.last_context={}
        self.last_move=0
        self.host_port=int(host_port)
        self.visible=bool(visible)
        self.host_runtime=Path(host_runtime) if host_runtime else None
        self.guest_runtime=Path(guest_runtime) if guest_runtime else None
        self.hud=str(hud or 'k1')
        self.k2_dir=Path(k2_dir) if k2_dir else None
        self.k2_merge=bool(k2_merge)
        self.no_story=bool(no_story)
        self.engine=None
        self._host_data=None

    def _game_binding(self, *, starting=False, demo=False):
        """Bind both seats to the same installation even if the launcher preference changes."""
        install_repair.require_clear(self.root, 'k1')
        if starting or self._host_data is None:
            folder = self.root/'test-install' if demo else games.copied_game_dir(self.root, 'k1')[0]
            identity = None
        else:
            folder, identity = self._host_data
        install_repair._directory(self.root, folder)
        if identity is not None and (not folder.is_dir() or not os.path.samestat(identity, folder.stat())):
            raise RuntimeError('The game installation changed. Restart the host before connecting.')
        reason = games.check_game_source('k1', folder)
        if reason:
            raise RuntimeError(f'Isolated game data is missing or incomplete. {reason}')
        return folder, folder.stat() if identity is None else identity

    def connect(self):
        record=self.root/'local/live-demo-current.json'
        if record.exists():
            state=json.loads(record.read_text())
            if process_running(state.get('host_pid')):
                # The demo host is the upstream engine; its guest must be the same build.
                binding = self._game_binding(starting=True, demo=True)
                self.engine=upstream_engine_set(self.root)
                verify_engine(self.root/'play/host/engine.exe')
                if process_running(state.get('worker_pid')):
                    run=Path(state['run']).resolve()
                    if not run.is_relative_to(self.root/'local/live-demos'):
                        raise RuntimeError('Unexpected demo handoff directory.')
                    (run/'stop-guest').touch(exist_ok=True)
                    wait_for(lambda:process_running(state['worker_pid']),lambda alive:not alive,timeout=20)
                self.host_pid=state['host_pid']
                self.host=Channel(state['host_control'])
                self._host_data=binding
                name=state.get('guest_name','SimulatedFriend')
                self.profile.configure({'name':name})
                runtime=self.root/'local/player2'/name/'guest'
                runtime.mkdir(parents=True,exist_ok=True)
                old_guest=Path(state['run'])/'join'/('coop_guest_'+name+'.bin')
                target=runtime/old_guest.name
                if old_guest.is_file() and not target.exists():
                    shutil.copy2(old_guest,target)
                return self._start_guest(runtime)
        self.launch_host(for_companion=True)
        return ('Host launched ('+self.engine['name']+'). Start or load your campaign, '
                'then connect the companion.')

    def launch_host(self,for_companion=False):
        """for_companion: the seat is the companion's, who joins from this PC, so the game need not be
        reachable from anywhere else. Started with Player2 off it is for a friend, and listens as it always has."""
        binding=self._game_binding(starting=True)
        chosen=engine_set(self.root)
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            probe.bind(('0.0.0.0',self.host_port))
        runtime=chosen['host']
        if self.host_runtime:
            copy_runtime(runtime,self.host_runtime)
            runtime=self.host_runtime
        local=not self.visible or (bool(for_companion) and self.this_pc_only)
        self.host_proc,self.host=start_engine(runtime/'engine.exe',binding[0],runtime,
            'HostPlayer',available_port(),host_port=self.host_port,visible=self.visible,
            sha256=chosen['sha256'],host_args=with_seats(chosen['host_args'],getattr(self,'party_seats',None) if chosen.get('guest_dir')=='guest-fork' else None),
            this_pc_only=local,hud=self.hud,k2_dir=self.k2_dir,k2_merge=self.k2_merge,no_story=self.no_story)
        self.engine,self._host_data=chosen,binding
        self.host_local=local
        self.host_pid=self.host_proc.pid

    def join(self):
        if self.guest:
            return 'Companion is already connected.'
        self._share_host()
        if not self.host and getattr(self,'host_shared',False):
            raise RuntimeError('Start the game for the first companion before the second one joins it.')
        if not self.host:
            return self.connect()
        engine=self.engine or engine_set(self.root)
        personal=self.root/'local/player2'/self.profile.snapshot()['name']
        runtime=self.guest_runtime or personal/engine['guest_dir']
        if not self.guest_runtime and engine['guest_dir']!='guest':
            # The companion's character is saved beside its engine. Carry it over once when
            # the engine set changes, by copying; the original is left where it was.
            saved='coop_guest_'+self.profile.snapshot()['name']+'.bin'
            if (personal/'guest'/saved).is_file() and not (runtime/saved).exists():
                runtime.mkdir(parents=True,exist_ok=True)
                shutil.copy2(personal/'guest'/saved,runtime/saved)
        return self._start_guest(runtime)

    def _start_guest(self,runtime):
        game_folder, _ = self._game_binding()
        profile=self.profile.snapshot()
        engine=self.engine or engine_set(self.root)
        copy_runtime(engine['join'],runtime)
        self.guest_proc,self.guest=start_engine(runtime/'engine.exe',game_folder,runtime,
                                               profile['name'],available_port(),sha256=engine['sha256'])
        self.guest.cmd(f'coopjoin 127.0.0.1:{self.host_port}')
        net=wait_for(self.guest.state,lambda x:x.get('state') in ('joined','rejected','disconnected') or x.get('progress')=='failed')
        if net.get('state') in ('rejected','disconnected') or net.get('progress')=='failed':
            raise RuntimeError(net.get('failure') or f"Client join failed ({net.get('state')})")
        actual=None
        if not net.get('guest',{}).get('sent'):
            actual=create_guest(self.guest,profile,getattr(self,'start_chooser',None))
        def admit():
            state=self.host.state()
            for client in state.get('clients',[]):
                if client.get('name')==profile['name'] and client.get('approval')=='pending':
                    self.host.cmd(f"coopapprove {int(client['id'])} 1")
            return self.guest.state()
        net=wait_for(admit,lambda x:x.get('sheet',{}).get('valid') and x.get('loaded'),timeout=40)
        self.guest.cmd('openmenu character')
        tags=['LBL_CLASS1','LBL_LEVEL1','LBL_CLASS2','LBL_LEVEL2']
        try:
            # The screen fills in a frame or two after it opens; reading at once can find it blank.
            fields=wait_for(lambda:gui_values(self.guest,tags),lambda f:(f.get('LBL_CLASS1') or {}).get('text'),timeout=8)
        except TimeoutError:
            fields=gui_values(self.guest,tags)
        self.guest.cmd('closescreen')
        if not (fields.get('LBL_CLASS1') or {}).get('text'):
            try:
                cs=self.guest.state('coopsheet')
                cls_list=cs.get('classes') if isinstance(cs,dict) else None
                if isinstance(cls_list,list) and cls_list:
                    c1=cls_list[0]
                    fields['LBL_CLASS1']=dict(visible=True,text=str(c1.get('name') or c1.get('class') or profile['build']['class_name'].title()))
                    fields['LBL_LEVEL1']=dict(visible=True,text=str(c1.get('level') or cs.get('level') or net['sheet']['level']))
                    if len(cls_list)>1:
                        c2=cls_list[1]
                        fields['LBL_CLASS2']=dict(visible=True,text=str(c2.get('name') or c2.get('class') or ''))
                        fields['LBL_LEVEL2']=dict(visible=True,text=str(c2.get('level') or ''))
            except Exception:
                pass
        actual=actual or dict(source='Existing saved guest; no respec performed')
        actual.update(name=net.get('guest',{}).get('name'),level=net['sheet']['level'],
                      character_sheet=fields,verified_at=datetime.now(timezone.utc).isoformat())
        self.profile.record_actual(actual)
        return 'Companion connected. Existing saves were preserved.'

    def observe(self):
        if not self.host or not self.guest:
            return dict(connected=False)
        host=self.host.state('dumpstate 80')
        # Kept whole for the witness, which writes the companion's record from it.
        self.last_host_state=host
        self.last_place=None
        if getattr(self,'place_supported',True):
            try:
                self.last_place=self.host.state('companionstate')
            except RuntimeError as error:
                if 'refused' not in str(error):
                    raise
                self.place_supported=False  # the upstream engine has no such command
        net=self.guest.state()
        # Counts that move when what the companion carries or wears may have changed.
        self.gear_tick=(net.get('inventory',{}).get('updates'),net.get('sheet',{}).get('updates'))
        # Their own sheet, read again whenever the host has sent a new one.
        sheet_tick=net.get('sheet',{}).get('updates')
        if getattr(self,'sheet_supported',True) and (sheet_tick!=getattr(self,'own_tick',None) or not getattr(self,'own_sheet',None)):
            seen=self.sheet()
            if seen is None:
                self.sheet_supported=False  # the upstream engine has no such command
            elif seen:
                self.own_sheet,self.own_tick=seen,sheet_tick
        slot=net.get('slot') if isinstance(net.get('slot'),dict) else {}
        world=self.guest.state('coopdump')
        actor=next((x for x in world.get('objects',[]) if x.get('id')==world.get('controlled')),None)
        leader=next((x for x in host.get('party',[]) if x.get('id')==host.get('leader')),None)
        protected={x['id'] for x in host.get('party',[])}
        if actor:
            protected.add(actor['id'])
        # A fight of theirs, by the game: one of them is in combat, someone near is attacking one of them, or a
        # combat round has one of them in it. (The host's list of rounds holds every fight in the area, and the
        # first area has scripted duels in other rooms the whole time: a round between others is not theirs. And
        # the "in combat" flag alone comes seconds late: seen in a hidden game, they were walked after their
        # partner past an enemy that was already shooting, and never got into the fight.)
        outsider_fight=(any(x.get('attackTarget') in protected and not x.get('dead') for x in host.get('nearby',[]))
                        or any(isinstance(a,dict) and bool(a.get('attacker')) and bool(a.get('target'))
                               and (a.get('attacker') in protected)!=(a.get('target') in protected)
                               for r in host.get('combat') or [] if isinstance(r,dict) for a in r.get('actions') or []))
        prep_casting=time.monotonic()<getattr(self,'prep_cast_until',0) and not any(
            x.get('hostile') and not x.get('dead') and actor and x.get('pos') and distance(actor['pos'],x['pos'])<=SEE_NEAR
            for x in host.get('nearby',[]))
        fighting=(outsider_fight or (not prep_casting and (
            bool(slot.get('inCombat')) or any(x.get('inCombat') for x in host.get('party',[])))))
        mod_now=str(net.get('module') or '').strip().lower()
        if mod_now and mod_now!=getattr(self,'looted_module',mod_now):
            self.looted_ids=set()
        if mod_now:
            self.looted_module=mod_now
        looted_ids=getattr(self,'looted_ids',None) or set()
        objects=[]
        for obj in host.get('nearby',[]):
            if not (actor and obj.get('pos')) or obj.get('type') in UNSEEN_TYPES or obj.get('id')==actor['id']:
                continue
            if obj.get('name') and obj.get('name')==actor.get('name') and obj.get('type','creature')=='creature':
                # Their own body as the host lists it, under the host's id for it (seen 2026-11-23 in the explorer on
                # kotorhaiku at Taris: "Jukar" among what Jukar could see).
                continue
            if obj.get('type')=='placeable' and obj.get('selectable') is False:
                # A thing the game will not let anyone select: its own markers among them (seen 2026-11-18 on Dantooine:
                # "a cutscene marker ... a transition abort object" told as what was around them). By the game's flag,
                # never by name.
                continue
            if obj.get('type')=='trigger' and obj.get('selectable') is not True:
                # Invisible room/script triggers are not selectable; only a mine/trap the party has detected is (trigger.cpp:589).
                continue
            far=distance(actor['pos'],obj['pos'])
            if far<=SEE_NEAR or ((obj.get('type') in SEEN_FURTHER or obj.get('dead')) and far<=SEE_THINGS):
                # hp with maxhp, so that how each of them looks can be shown (persona.seen_health). Seen 2026-11-17: with
                # hp alone, the other companion at 2 of 12 showed no health at all, and was called "unhurt".
                entry={k:obj.get(k) for k in ('id','name','tag','type','pos','hp','maxhp','dead','faction')}
                entry['dist']=round(far,1)
                entry['hostile']=bool(obj.get('hostile') or (obj.get('attackTarget') in protected))
                for key in ('locked','open'):
                    if key in obj:
                        entry[key]=obj[key]  # a door or a container: whether it is shut against them
                if obj.get('hasInventory') and not obj.get('dialog'):
                    entry['container']=True  # a thing that holds things: what is in it is the game's to say (loot.py)
                    if (obj.get('open') is True and obj.get('itemCount')==0) or obj.get('id') in looted_ids:
                        entry['empty']=True
                if obj.get('type')=='trigger':
                    entry['trap']=True       # a mine or trap the party has spotted (scout.py)
                objects.append(entry)
        objects.sort(key=lambda entry:entry['dist'])  # nearest to them first (the host lists by the player)
        security_cam=bool((self.last_place or {}).get('computerCamera')) if isinstance(self.last_place,dict) else False
        allowed=((host.get('screen')=='in_game' and not host.get('conversation')) or security_cam) and (
                 not host.get('paused') and not host.get('movie'))
        # Who else travels in the party right now, by the game's own list: the companion knows them by name.
        others=[x.get('name') or x.get('tag') for x in host.get('party',[])
                if x.get('id')!=host.get('leader') and (x.get('name') or x.get('tag'))]
        # Whoever sits in the other party seat (a second companion, a friend) travels with them too, though the host's
        # party list never has them (seen 2026-11-16: asked to duel the other companion, one said "Renlessa isn't in
        # our party").
        others+=[name for name in self.seated_others(actor) if name not in others]
        # Each of them with the id a gift or a bout is aimed by (seen in a hidden game, 2026-11-16: with names alone,
        # a companion asked to give the other a medpac guessed an id, was refused as "not travelling with you", and
        # then handed it to their partner instead).
        travellers={x.get('name') or x.get('tag'):x.get('id') for x in host.get('party',[])
                    if x.get('id')!=host.get('leader') and (x.get('name') or x.get('tag')) and x.get('id') is not None}
        travellers.update({n:i for n,i in getattr(self,'seats_ids',{}).items() if n in others})
        self._seen_ids(travellers,objects)
        host_legends=[]
        mod_low=str(net.get('module') or '').strip().lower()
        area_low=str((self.last_place or {}).get('areaName') or '').strip().lower() if isinstance(self.last_place,dict) else ''
        if mod_low in ('tar_m02ab','tar_m03ab','tar_m03ae','tat_m17ab','tat_m17ad','tat_m17ae','manm26ab','korr_m33aa','korr_m33ab') or 'cantina' in area_low or 'hunting lodge' in area_low:
            try:
                host_legends=list((self.host.state('netstatus') or {}).get('legends') or [])
            except (RuntimeError,OSError,ValueError,KeyError):
                host_legends=[]
        self.last_context=dict(connected=bool(actor),module=net.get('module'),
            actions_allowed=allowed,own=actor,leader=leader,party_with_you=others[:8],travellers=travellers,
            nearby=objects[:24],
            fighting=fighting,
            security_camera=security_cam,
            legends=host_legends,
            level_up_available=net.get('sheet',{}).get('levelUp',False),
            screen=host.get('screen'),paused=host.get('paused'),
            classes_and_skills=self.profile.snapshot()['actual_build'])
        # Do not send the full raw replica object or private state to the LLM.
        if actor:
            self.last_context['own']={k:actor.get(k) for k in ('id','name','pos','hp','maxhp')}
        if leader:
            self.last_context['leader']={k:leader.get(k) for k in ('id','name','pos','hp','maxhp')}
        stands=(self.last_place or {}).get('playerAlignment') if isinstance(self.last_place,dict) else None
        if type(stands) is int:
            # The game's own measure of what the player has done so far, 0 dark to 100 light.
            self.last_context['partner_alignment']=dict(value=stands,side=side(stands))
        if actor and getattr(self,'own_sheet',None):
            # Live Force points from the host's own creature dump (coopsheet only refreshes when sheet.updates moves).
            host_own=next((x for x in host.get('nearby',[]) if x.get('id')==actor['id']),None) or {}
            if isinstance(host_own.get('fp'),int):
                self.own_sheet=dict(self.own_sheet,force=host_own['fp'],
                                    maxForce=max(int(self.own_sheet.get('maxForce') or 0),int(host_own.get('maxfp') or 0),host_own['fp']))
            if self.last_context.get('fighting') and self.own_sheet.get('stealthed'):
                fresh_sheet=self.sheet()
                if isinstance(fresh_sheet,dict):
                    self.own_sheet=fresh_sheet
            # The game's own record of what they are and can do (build.can_do shows it to the model).
            self.last_context['own_sheet']=self.own_sheet
            self.last_context.pop('classes_and_skills',None)
        return self.last_context

    def intent(self,intent):
        context=self.observe()
        kind=intent['kind']
        if not context.get('connected'):
            return 'Intent remembered; connect the companion to execute it.'
        if not context.get('actions_allowed'):
            return 'Intent deferred while the host is paused, in a menu or in dialogue.'
        if kind=='keep':
            return 'Conversation only; current intent retained.'
        if kind=='wait':
            self.guest.cmd('coopcancel')
            return 'Guest action queue cleared; waiting.'
        if kind=='follow':
            return self.follow()
        if kind=='hand_back':
            return self.hand_back(intent.get('skill'))
        if kind=='level_up' and self.level_options():
            return 'A level is waiting; they are deciding what to take.'
        if kind=='level_up':
            result=custom_level_up(self.guest,self.profile.snapshot()['build']['skill_priority'])
            actual=self.profile.snapshot()['actual_build'] or {}
            actual.update(result)
            self.profile.record_actual(actual)
            return 'Level-up confirmed in the guest sheet: level '+str(result['level'])
        if kind=='duel':
            return self.duel_with(intent['target_id'],context)
        if kind=='gift':
            return self.gift(intent.get('skill'),intent['target_id'],context)
        if kind=='pazaak':
            return self.pazaak_start(intent['target_id'],intent.get('skill'),context)
        if kind in ('use_item','use_power'):
            return self.prep_intent(intent,context)
        if kind=='stealth':
            from . import stealth
            return stealth.execute(self,intent.get('skill'),context,self.gear())
        if kind=='upgrade':
            return self.open_bench(intent['target_id'],context)
        if kind=='shop':
            return self.open_store(intent['target_id'],context)
        target=next((x for x in context.get('nearby',[]) if x['id']==intent['target_id']),None)
        if not target or target.get('dead'):
            # These words reach the companion (controller attempt_line): they are the world's, not the program's.
            raise ValueError('it is no longer there, or no longer alive')
        if kind=='attack' and not target.get('hostile'):
            raise ValueError('no shot was fired: '+(target.get('name') or 'they')+' is no enemy')
        if kind=='approach':
            pos=target['pos']
            if not all(isinstance(x,(int,float)) and math.isfinite(x) for x in pos[:2]):
                raise ValueError('Invalid target position.')
            self.guest.cmd(f'coopmove {pos[0]:.3f} {pos[1]:.3f} 0')
        else:
            command={'attack':'coopattack','interact':'coopuse','use_skill':'coopskill'}[kind]
            middle=' '+intent['skill'] if kind=='use_skill' else ''
            tried=dict(kind=kind,skill=intent.get('skill'),id=target['id'],name=target.get('name') or target.get('tag') or 'it',
                       locked=target.get('locked'),open=target.get('open'),trap=bool(target.get('trap')),since=time.monotonic(),
                       type=target.get('type'),far=target.get('dist') or 0,  # they may have to walk to it first
                       container=bool(target.get('container')))
            if kind=='interact' and getattr(self,'had_container_open',False):
                self.had_container_open=False
                try:
                    self.guest.cmd('coopclose')
                except (RuntimeError,OSError):
                    pass
            try:
                reply=self.guest.cmd(command+middle+' '+str(target['id']))
            except RuntimeError as error:
                if 'no replicated object' in str(error):
                    if target.get('pos'):
                        self.ping_at(target['pos'])
                    why='you marked where it lies, as you cannot reach a floor mine yourself from here' if target.get('trap') else 'you could not reach it from here'
                    self.last_attempt=dict(tried,refused=why)
                    return 'The game refused the '+kind.replace('_',' ')+': '+why+'.'
                raise
            # The host judges every command. Its answer, and for a lock or a terminal what then changes,
            # is what the companion is told happened (controller._watch_attempt).
            accepted,reason=self._verdict(reply)
            if accepted is False and reason=='no slot':
                # No body of theirs at that moment (a scene of the game's own had it; seen in a hidden game,
                # 2026-11-15, as "Can't open it, no slot"): the same as not here, so it is done once they are back.
                raise ValueError("that player's character is not here (no slot)")
            if accepted is False:
                self.last_attempt=dict(tried,refused=reason or 'no reason given')
                return 'The game refused the '+kind.replace('_',' ')+': '+(reason or 'no reason given')+'.'
            if kind in ('interact','use_skill'):
                self.last_attempt=tried
            if accepted:
                return 'The game accepted the '+kind.replace('_',' ')+'; what comes of it is still to be seen.'
        return 'Guest '+kind+' request queued; completion has not been asserted.'

    def _verdict(self,reply,seconds=3):
        """The host's answer to a command just sent: (True or False, its reason in the game's own words),
        or (None, '') when it gave none in time."""
        match=re.search(r'seq=(\d+)',' '.join(reply.get('output',[]) if isinstance(reply,dict) else []))
        if not match:
            return None,''
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            try:
                answer=self.guest.state('coopresult '+match.group(1))
            except RuntimeError:
                return None,''
            if not answer.get('pending'):
                return bool(answer.get('accepted')),str(answer.get('reason') or '').replace('_',' ')
            time.sleep(0.1)
        return None,''

    def _unstick(self,context,own,leader):
        """Following and getting nowhere (the owner, 2026-11-14: "stuck inside a door and she never is able to get
        out of it"). Standing in the same spot for STUCK_SECONDS while their partner is further off than they
        follow at, they first open a shut door beside them; still there as long again, they are set down beside
        their partner, as the game does with one of the party who is left behind. Returns what was done, or ''."""
        now=time.monotonic()
        gap=distance(own,leader)
        gmark=getattr(self,'gap_stuck',None)
        if gap<=7.5:
            self.gap_stuck=None
            gmark=None
        elif gmark is None or gap<gmark['best_gap']-STUCK_MOVED:
            self.gap_stuck=gmark=dict(best_gap=gap,since=now,tried=0)
        mark=getattr(self,'stuck',None)
        pos_moved=mark is None or distance(mark['pos'],own)>STUCK_MOVED
        if pos_moved:
            self.stuck=dict(pos=list(own),since=now,tried=0)
            if gmark is None or now-gmark['since']<STUCK_SECONDS*2:
                return ''
            gmark['since'],gmark['tried']=now,gmark['tried']+1
            door=next((x for x in context.get('nearby',[]) if x.get('type')=='door' and x.get('open') is False
                       and not x.get('locked') and (x.get('dist') or 99)<=STUCK_DOOR_REACH),None)
            if gmark['tried']==1 and door:
                self.guest.cmd('coopdoor '+str(door['id']))
                self.last_move=0
                return 'Stuck by a shut door: opening it.'
            if not self.catch_up(context,leader):
                return ''
            self.stuck=None
            self.gap_stuck=None
            self.following=False
            return 'Stuck: set down beside their partner.'
        if now-mark['since']<STUCK_SECONDS:
            return ''
        mark['since'],mark['tried']=now,mark['tried']+1
        door=next((x for x in context.get('nearby',[]) if x.get('type')=='door' and x.get('open') is False
                   and not x.get('locked') and (x.get('dist') or 99)<=STUCK_DOOR_REACH),None)
        if mark['tried']==1 and door:
            self.guest.cmd('coopdoor '+str(door['id']))
            self.last_move=0
            return 'Stuck by a shut door: opening it.'
        if not self.catch_up(context,leader):
            return ''
        self.stuck=None
        self.gap_stuck=None
        self.following=False
        return 'Stuck: set down beside their partner.'

    def catch_up(self,context,leader):
        """Set their character down beside their partner, by the host's own command for placing a creature. What
        the player had selected is selected again afterwards. False when the game would not."""
        body=(context.get('own') or {}).get('id')
        if not body or not self.host or len(leader)<3:
            return False
        try:
            before=self.host.state('dumpstate').get('selected')
            self.guest.cmd('coopcancel')
            self.host.cmd('selectobjectbyid '+str(int(body)))
            self.host.cmd(f'setposition {leader[0]+0.8:.3f} {leader[1]+0.8:.3f} {leader[2]:.3f}')
            if before and before!=body:
                self.host.cmd('selectobjectbyid '+str(int(before)))
        except RuntimeError:
            return False
        return True

    def follow(self):
        context=self.last_context
        if not context.get('actions_allowed') or not context.get('own') or not context.get('leader'):
            return 'Follow waits for gameplay.'
        own,leader=context['own']['pos'],context['leader']['pos']
        gap=distance(own,leader)
        walking=getattr(self,'following',False)
        if gap<=FOLLOW_STOP:
            self.stuck=None
            self.gap_stuck=None
            if walking:
                # Stop short of the leader instead of walking into them.
                self.guest.cmd('coopcancel')
                self.following=False
            return 'Following; already nearby.'
        if gap<=FOLLOW_START and not walking:
            self.stuck=None
            self.gap_stuck=None
            return 'Following; already nearby.'
        freed=self._unstick(context,own,leader)
        if freed:
            return freed
        if time.monotonic()-getattr(self,'last_move',0)<2:
            return 'Following; waiting for the next movement tick.'
        # Walk to where the leader is standing. That spot is known walkable, so the
        # host can plan a path to it. A point offset from the leader along the straight
        # line between the two (the old target) can lie inside a wall round a corner.
        run='1' if gap>FOLLOW_RUN else '0'
        self.guest.cmd(f'coopmove {leader[0]:.3f} {leader[1]:.3f} {run}')
        self.following=True
        self.last_move=time.monotonic()
        return 'Follow movement queued.'

    # Talking through the game's own conversation screen (talk.py). All of it is asked of the host's game.

    def where(self,target_id):
        """One thing as the host's game last listed it, however far off (its list reaches eighty paces from the
        player): for following a step to its end once it has begun, when the thing has slipped out of what they
        see around them. None when the game no longer lists it."""
        state=getattr(self,'last_host_state',None) or {}
        for obj in list(state.get('nearby',[]))+list(state.get('party',[])):  # someone may have joined the party since
            if obj.get('id')==target_id:
                return obj
        return None

    def ping_at(self,pos):
        """Mark a 3D world spot on the host's HUD (cooppingat <x> <y> <z>). True when sent."""
        if not self.guest or not isinstance(pos,(list,tuple)) or len(pos)<3:
            return False
        if not all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in pos[:3]):
            return False
        try:
            self.guest.cmd(f'cooppingat {pos[0]:.3f} {pos[1]:.3f} {pos[2]:.3f}')
            return True
        except (RuntimeError,OSError,ValueError):
            return False

    def ping_object(self,target_id,context=None):
        """Mark an observed nearby object in 3D space (scout.py). Returns its label when sent, else None."""
        if type(target_id) is not int or target_id<=0:
            return None
        ctx=context if isinstance(context,dict) else (self.last_context or {})
        found=next((x for x in (ctx.get('nearby') or []) if x.get('id')==target_id),None)
        if not found:
            far_obj=self.where(target_id)
            own=(ctx.get('own') or {}).get('pos')
            if far_obj and own and far_obj.get('pos') and distance(own,far_obj['pos'])<=SEE_THINGS:
                found=far_obj
        if not found or not self.ping_at(found.get('pos')):
            return None
        return found.get('name') or found.get('tag') or 'it'

    def seat_held_by_other(self):
        """Who holds the host's party seats when none is left for the companion: a name, or '' when a seat is
        free, when this game keeps no seats, when the companion is in the game, or when no game is running.
        Asked of the host's game."""
        if not self.host or self.guest:
            return ''
        state=self.host.state()
        total=(state.get('options') or {}).get('partySeats',0)
        taken=(state.get('partySeats') or {}).get('taken',0)
        if type(total) is not int or total<=0 or type(taken) is not int or taken<total:
            return ''
        own=self.profile.snapshot()['name']
        others=[c.get('name') for c in state.get('clients',[]) if c.get('name') and c.get('name')!=own]
        return others[0] if others else 'Someone'

    def _host_seat(self):
        """The companion's entry in the host's list of players, or {}."""
        name=self.profile.snapshot()['name']
        clients=self.host.state().get('clients',[])
        return (next((c for c in clients if c.get('welcomed',True) and c.get('name')==name),None)
                or next((c for c in clients if c.get('name')==name),{}))

    def talk_mark(self,on=True):
        """Let the player talk to the companion by clicking them. False when this engine cannot (the upstream build)."""
        try:
            self.host.cmd('cooptalkable '+self.profile.snapshot()['name']+(' 1' if on else ' 0'))
            return True
        except RuntimeError as error:
            if 'refused' in str(error):
                return False
            raise

    def pack_mark(self,on=True):
        """Opt this AI companion seat into the host's native Inventory / Equipment UI (cooppackui). Off for friends."""
        if not self.host:
            return False
        try:
            self.host.cmd('cooppackui '+self.profile.snapshot()['name']+(' 1' if on else ' 0'))
            return True
        except (RuntimeError,OSError,ValueError) as error:
            if 'refused' in str(error) or 'Unknown command' in str(error):
                return False
            return False

    def pack_events(self):
        """Drain host Inventory / Equipment transfers and outfit changes for this companion (cooppackevents)."""
        if not self.host or not getattr(self,'pack_events_supported',True):
            return []
        try:
            data=self.host.state('cooppackevents '+self.profile.snapshot()['name'])
        except (RuntimeError,OSError,ValueError) as error:
            if 'Unknown command' in str(error) or 'refused' in str(error).lower():
                self.pack_events_supported=False
            return []
        events=data.get('events') if isinstance(data,dict) else None
        return [e for e in events if isinstance(e,dict)] if isinstance(events,list) else []

    def talk_requests(self):
        """How many times the player has clicked the companion to talk."""
        return int((self._host_seat().get('guest') or {}).get('talkRequests',0))

    def seat_talk_status(self):
        """Return (client_id, talkable, talk_requests) from the host's live client table, or None when no guest is seated."""
        if not self.host:
            return None
        seat=self._host_seat()
        guest=seat.get('guest') if isinstance(seat,dict) else None
        if not isinstance(guest,dict) or not guest.get('id'):
            return None
        return (seat.get('id'),bool(guest.get('talkable')),int(guest.get('talkRequests',0)))

    def count_deed(self,script):
        """Run one of the game's own scripts for a dark or a light choice on the host. It is the same script the
        game runs when the player picks such a line with anyone; the game moves the player's alignment by its own
        amount. True when it ran."""
        if not self.host or script not in DEED_SCRIPTS:
            return False
        try:
            self.host.cmd('runscript '+script)
        except RuntimeError:
            return False
        return True

    def shift_player_alignment(self,delta):
        """Shift the host player's alignment directly via `setalign` (fallback `k_act_darkmed`), clamped to 0..100."""
        move=int(delta or 0)
        if not self.host or move==0:
            return dict(was=None,now=None,applied=False,method='none')
        stats={}
        try:
            stats=self.player_stats() or {}
        except (RuntimeError,OSError,ValueError):
            stats={}
        cur=stats.get('alignment')
        if type(cur) is not int and isinstance(self.last_place,dict):
            cur=self.last_place.get('playerAlignment')
        was=int(cur) if type(cur) is int else 50
        target=max(0,min(100,was+move))
        leader_id=((self.last_context.get('leader') or {}).get('id')) if isinstance(self.last_context,dict) else None
        actor_ref=f'@{int(leader_id)}' if type(leader_id) is int and leader_id>0 else (str(stats.get('tag') or '').strip())
        if actor_ref and not actor_ref.startswith('@'):
            actor_ref='@'+actor_ref
        try:
            cmd=f'setalign {target} {actor_ref}'.strip()
            self.host.cmd(cmd)
            return dict(was=was,now=target,applied=True,method='setalign')
        except RuntimeError:
            if move<0 and self.count_deed('k_act_darkmed'):
                return dict(was=was,now=max(0,was+move),applied=True,method='k_act_darkmed')
            return dict(was=was,now=was,applied=False,method='none')

    def player_stats(self):
        """What the game's conversation checks read from the player's character, or None on an engine without it."""
        try:
            return self.host.state('conversationstats')
        except RuntimeError as error:
            if 'refused' in str(error):
                return None
            raise

    def talk_open(self,spec_word):
        """Open, or carry on, the conversation on the host's screen. Returns the engine's state; raises
        ValueError with the engine's reason when the screen cannot be opened now."""
        body=int((self._host_seat().get('guest') or {}).get('id',0))
        if not body:
            raise ValueError('the companion is not in the area')
        return self.talk_open_with(body,spec_word)

    def talk_open_with(self,owner,spec_word):
        """Open, or carry on, a conversation on the host's screen with the creature of that id as the one spoken
        to. Raises ValueError with the engine's reason when the screen cannot be opened now."""
        try:
            return json.loads(''.join(self.host.cmd(f'talkopen {int(owner)} {spec_word}').get('output',[])))
        except RuntimeError as error:
            raise ValueError(str(error).partition('Command failed: ')[2] or str(error))

    def player_in_play(self):
        """The player's own character's id when their game is in play with nothing else on the screen, else None.
        Asked of the host alone, so it can be asked before any companion has joined."""
        if not self.host:
            return None
        try:
            state=self.host.state('dumpstate')
        except RuntimeError:
            return None
        clear=state.get('screen')=='in_game' and not state.get('movie') and not state.get('conversation') and not state.get('paused')
        return state.get('leader') if clear and state.get('module') else None

    def talk_state(self):
        return self.host.state('talkstate')

    def chat_time(self,seconds=12,each=0.08,size=2.2):
        """Have the chat on the player's screen be readable: lines stay so many seconds and more for each character
        (the engine's own is 8 for any line), and the chat and the box to type in are drawn at about the size of
        the game's own text (seen in a captured frame, 2026-11-14: they are drawn at about a third of it, and the
        owner could not find the box at all). False on an engine that cannot do the first."""
        try:
            self.host.cmd(f'coopchattime {seconds} {each}')
        except RuntimeError:
            return False
        try:
            self.host.cmd(f'coopchatsize {size}')
            if self.guest is not None:
                self.guest.chat_fit=CHAT_LINE_READABLE   # larger text: shorter lines, so none runs off the screen
        except (RuntimeError,AttributeError):
            pass
        return True

    def hint(self,text,seconds=14):
        """Show a line on the player's screen as the game's own notice, for so many seconds. It is the game
        speaking, not the companion. False when the game cannot show it."""
        try:
            self.host.cmd(f'showbark {int(seconds)} '+' '.join(str(text).split()))
            return True
        except (RuntimeError,AttributeError):
            return False

    def open_chat(self):
        """Open the chat box on the player's screen, as their own chat key does. False when the game refused."""
        try:
            self.host.cmd('key Enter')
            return True
        except RuntimeError:
            return False

    def talk_close(self):
        try:
            self.host.cmd('talkclose')
        except RuntimeError:
            pass

    def sheet(self):
        """What the companion is and can do, from the game: classes, abilities, skills, feats, powers.
        None when the engine cannot say (the upstream engine has no such command); False when their
        body is away for a moment."""
        try:
            return self.guest.state('coopsheet')
        except RuntimeError as error:
            if 'no companion' in str(error):
                return False
            if 'refused' in str(error):
                return None
            raise

    def gear(self):
        """What the companion wears and carries, and where each carried item may go. None when
        the engine cannot say (the upstream engine has no such command); False when their body
        is away for a moment (a change of area, a scene) and it is worth asking again."""
        try:
            return self.guest.state('coopgear')
        except RuntimeError as error:
            if 'no companion' in str(error):
                return False
            if 'refused' in str(error):
                return None
            raise

    def wear(self,tpl,slot):
        """Put a carried item in a slot (tpl None takes off what is there). True once the host has done it."""
        slot=int(slot)
        try:
            self.guest.cmd(f"coopequip {tpl or 'none'} {slot}")
        except RuntimeError as error:
            if 'refused' in str(error):
                return False
            raise
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            held=self.guest.state().get('sheet',{}).get('equipment',{}).get(str(slot),'')
            if held.lower()==(tpl or '').lower():
                return True
            # Their sheet can run many seconds behind what they have on (seen in a hidden game, 2026-11-14: a change
            # the host had made was told as refused). What the game lists as worn is asked as well.
            try:
                seen=self.gear() or {}
            except (RuntimeError,OSError,ValueError):
                seen={}
            on=next((s.get('item') or {} for s in seen.get('slots',[]) if s.get('slot')==slot),None)
            if on is not None and str(on.get('tpl') or '').lower()==(tpl or '').lower():
                return True
            time.sleep(0.15)
        return False

    def host_items(self):
        """What the player carries and could hand over; None when the engine cannot say."""
        try:
            return self.host.state('coopbag')
        except RuntimeError as error:
            if 'refused' in str(error):
                return None
            raise

    def give(self,tpl):
        """The player hands the companion an item from their own inventory. Raises ValueError with the reason."""
        if not isinstance(tpl,str) or not re.fullmatch(r'[A-Za-z0-9_]{1,32}',tpl):
            raise ValueError('That is not an item.')
        try:
            self.host.cmd('coopgive '+self.profile.snapshot()['name']+' '+tpl)
        except RuntimeError as error:
            raise ValueError('Could not hand it over: '+(str(error).partition('Command failed: ')[2] or str(error)))

    def auto_fight(self,on):
        """Put their character on the game's auto-combat, or take it off. On it, and with a host started with the
        guest brain, the game's own companion brain fights for them in a fight (attack feats, Force powers,
        grenades) and leaves them alone out of one. True once the game has taken the request."""
        if not self.guest:
            return False
        try:
            self.guest.cmd('autocombat '+('1' if on else '0'))
            return True
        except (RuntimeError,OSError):
            return False

    def own_alignment(self):
        """The game's own measure of them, 0 dark to 100 light, from the host's list of players; None when it cannot say."""
        if not self.host:
            return None
        try:
            for client in self.host.state().get('clients',[]):
                if client.get('name')==self.profile.snapshot()['name']:
                    value=(client.get('guest') or {}).get('alignment')
                    return value if type(value) is int else None
        except (RuntimeError,OSError,ValueError):
            return None
        return None

    def fight_facts(self):
        """The game's tables behind a fighter's choices (the engine fork's coopfightfacts), read once. None for an
        engine that cannot say."""
        if getattr(self,'_fight_facts',None) is None and self.guest is not None:
            try:
                self._fight_facts=self.guest.state('coopfightfacts')
            except (RuntimeError,OSError,ValueError):
                return None
        return getattr(self,'_fight_facts',None)

    def brain_holds(self,body_id,mask):
        """Tell the game what its brain holds back for their character (the engine fork's brainholds: 1 attack
        feats, 2 Force powers, 4 grenades, 8 healing items). True once the game has taken it; False for an engine
        that cannot."""
        if not self.host:
            return False
        try:
            self.host.cmd(f'brainholds {int(body_id)} {int(mask)}')
            return True
        except (RuntimeError,OSError,ValueError):
            return False

    def own_actions(self,body_id):
        """What the game has queued for their character just now: [(type, feat id, item template, spell id)]."""
        if not self.host:
            return []
        try:
            thing=self.host.state(f'dumpobject {int(body_id)}')
        except (RuntimeError,OSError,ValueError):
            return []
        out=[]
        for action in (thing or {}).get('actions') or []:
            while isinstance(action,dict):
                out.append((action.get('type'),action.get('feat'),action.get('item'),action.get('spell')))
                action=action.get('sub')
        return out

    def use_item(self,tpl,target_id=None):
        """They use a thing they carry, on themselves or on the one named. (True or False, the game's reason), or
        (None, '') when the host gave no answer in time."""
        if not isinstance(tpl,str) or not re.fullmatch(r'[A-Za-z0-9_]{1,32}',tpl):
            return False,'that is not an item'
        try:
            reply=self.guest.cmd('coopitem '+tpl+('' if target_id is None else ' '+str(int(target_id))))
        except RuntimeError as error:
            return False,(str(error).partition('Command failed: ')[2] or str(error))[:120]
        return self._verdict(reply)

    def use_prep_item(self,tpl,target_id=None):
        """Use a carried stimulant, shield or medpac from their bag (coopuseitem resolves both 'guard' and 'heal'
        items by host item id). Returns (accepted, reason)."""
        if not isinstance(tpl,str) or not re.fullmatch(r'[A-Za-z0-9_]{1,32}',tpl):
            return False,'that is not an item'
        prev_seq=0
        try:
            prev_seq=int(((self.guest.state() or {}).get('lastResult') or {}).get('seq') or 0)
        except (RuntimeError,OSError,ValueError,TypeError,AttributeError):
            prev_seq=0
        try:
            self.prep_cast_until=time.monotonic()+5.0
            reply=self.guest.cmd('coopuseitem '+tpl+('' if target_id is None else ' '+str(int(target_id))))
        except RuntimeError as error:
            said=str(error).partition('Command failed: ')[2] or str(error)
            if 'Unknown command' in said or 'refused' in said.lower():
                return self.use_item(tpl,target_id)
            return False,said[:120]
        lines=' '.join(reply.get('output',[]) if isinstance(reply,dict) else [])
        if 'seq=' in lines:
            return self._verdict(reply)
        match=re.search(r'host_item=(\d+)',lines)
        if match and int(match.group(1))<=0:
            return False,'item unavailable'
        self.prep_cast_until=time.monotonic()+8.0
        state={}
        try:
            state=self.guest.state() or {}
        except (RuntimeError,OSError,ValueError,AttributeError):
            return True,'none'
        if 'state' in state:
            time.sleep(0.25)
            try:
                state=self.guest.state() or {}
            except (RuntimeError,OSError,ValueError,AttributeError):
                return True,'none'
        last=state.get('lastResult') or {}
        seq=last.get('seq')
        if type(seq) is int and seq>prev_seq:
            return bool(last.get('accepted')),str(last.get('reason') or '').replace('_',' ')
        return True,'none'

    def use_power(self,spell_id,target_id=None):
        """Cast a Force power on themselves or on a party member (cooppower). Returns (accepted, reason)."""
        if type(spell_id) is not int or spell_id<0:
            return False,'that is not a Force power'
        try:
            self.prep_cast_until=time.monotonic()+8.0
            reply=self.guest.cmd('cooppower '+str(spell_id)+('' if target_id is None else ' '+str(int(target_id))))
        except RuntimeError as error:
            return False,(str(error).partition('Command failed: ')[2] or str(error))[:120]
        accepted,reason=self._verdict(reply)
        if accepted:
            self.prep_cast_until=time.monotonic()+8.0
        return accepted,reason

    def prep_intent(self,intent,context=None):
        """Out-of-combat pre-fight prep and recovery (prep.py): use_item or use_power, validated against their own
        pack and sheet before asking the host."""
        from . import prep
        context=context or self.observe()
        if context.get('fighting'):
            raise ValueError('not in the middle of a fight')
        if intent['kind']=='use_item':
            gear=self.gear() or {}
            item=prep.resolve_prep_item(gear,intent.get('skill'))
            target_id,target_name=prep.allowed_prep_target(
                intent.get('target_id'),context,for_guard=(item.get('use')=='guard'),
                ids_seen=getattr(self,'ids_seen',None))
            accepted,reason=self.use_prep_item(item['tpl'],target_id)
            if accepted is False and reason=='no slot':
                raise ValueError("that player's character is not here (no slot)")
            if accepted is False:
                raise ValueError(reason or 'the game refused it')
            called=item.get('name') or item['tpl']
            done=dict(kind='use_item',tpl=item['tpl'],name=called,healing=(item.get('use')=='heal'),
                      target_id=target_id,target_name=target_name,own=target_id is None)
            self.last_prep=done
            if getattr(self,'last_preps',None) is None:
                self.last_preps=[]
            self.last_preps.append(done)
            return 'Used '+called+(' on '+target_name if target_name else '')+'.'
        own=context.get('own_sheet') or getattr(self,'own_sheet',None) or (self.sheet() or {})
        power=prep.resolve_prep_power(own,intent.get('skill'),self.fight_facts())
        target_id,target_name=prep.allowed_prep_target(
            intent.get('target_id'),context,for_guard=False,ids_seen=getattr(self,'ids_seen',None))
        accepted,reason=self.use_power(power['id'],target_id)
        if accepted is False and reason=='no slot':
            raise ValueError("that player's character is not here (no slot)")
        if accepted is False:
            raise ValueError(reason or 'the game refused it')
        done=dict(kind='use_power',spell=power['id'],name=power['name'],healing=bool(power.get('healing')),
                  target_id=target_id,target_name=target_name,own=target_id is None)
        self.last_prep=done
        if getattr(self,'last_preps',None) is None:
            self.last_preps=[]
        self.last_preps.append(done)
        return 'Used '+power['name']+(' on '+target_name if target_name else '')+'.'

    def open_bench(self,target_id,context=None,asked=''):
        """Walk to a nearby Workbench and open the guest's workbench view (bench.py)."""
        from . import bench
        context=context or self.observe()
        if context.get('fighting'):
            raise ValueError('not in the middle of a fight')
        target=next((x for x in (context.get('nearby') or []) if x.get('id')==target_id),None)
        if not target or target.get('dead'):
            raise ValueError('it is no longer there')
        if not bench.is_workbench_obj(target):
            raise ValueError((target.get('name') or 'that')+' is not a workbench')
        reply=self.guest.cmd('coopuse '+str(int(target_id)))
        accepted,reason=self._verdict(reply)
        if accepted is False and reason=='no slot':
            raise ValueError("that player's character is not here (no slot)")
        if accepted is False:
            raise ValueError(reason or 'the workbench could not be used')
        self.bench_opening=dict(target_id=int(target_id),name=target.get('name') or 'Workbench',
                                since=time.monotonic(),far=target.get('dist') or 0,asked=str(asked or ''))
        return 'Heading to the workbench.'

    def bench_state(self):
        """Read coopbench state JSON on the guest, or {} when unavailable."""
        if not self.guest:
            return {}
        try:
            return self.guest.state('coopbench state') or {}
        except (RuntimeError,OSError,ValueError):
            return {}

    def bench_install(self,item_id,part_id):
        """Submit coopbench send upgrade <item_id> <part_id> and confirm the host installed it on BenchView.
        Returns (installed_bool, rejection_reason)."""
        if not self.guest:
            return False,'no guest'
        before=self.bench_state()
        prev_item=next((x for x in (before.get('items') or []) if x.get('id')==item_id),None)
        if not prev_item:
            return False,'item unavailable'
        prev_sig=(prev_item.get('upgrades'),list(prev_item.get('slots') or []))
        prev_parts=list(before.get('parts') or [])
        try:
            reply=self.guest.cmd(f'coopbench send upgrade {int(item_id)} {int(part_id)}')
        except RuntimeError as error:
            return False,(str(error).partition('Command failed: ')[2] or str(error))[:120]
        if 'refused' in ' '.join(reply.get('output',[]) if isinstance(reply,dict) else []):
            return False,'bench closed'
        deadline=time.monotonic()+3.5
        while time.monotonic()<deadline:
            time.sleep(0.15)
            after=self.bench_state()
            rej=str(after.get('rejection') or '').strip()
            if rej and rej.lower()!='none':
                return False,rej.replace('_',' ')
            cur_item=next((x for x in (after.get('items') or []) if x.get('id')==item_id),None)
            cur_sig=(cur_item.get('upgrades'),list(cur_item.get('slots') or [])) if cur_item else None
            if (cur_sig is not None and cur_sig!=prev_sig) or (after.get('parts') or [])!=prev_parts:
                return True,''
        return False,'timed out waiting for the workbench'

    def bench_close(self):
        """Close the guest workbench screen cleanly."""
        if not self.guest:
            return False
        st=self.bench_state()
        if st.get('screen'):
            try:
                self.guest.cmd('coopbench close')
                return True
            except (RuntimeError,OSError,ValueError):
                pass
        if st.get('open'):
            try:
                self.guest.cmd('closescreen')
                return True
            except (RuntimeError,OSError,ValueError):
                pass
        return False

    def open_store(self,target_id,context=None,asked=''):
        """Walk to or interact with a merchant to open the guest's Free Mode store view (trade.py)."""
        context=context or self.observe()
        if context.get('fighting'):
            raise ValueError('not in the middle of a fight')
        target=next((x for x in (context.get('nearby') or []) if x.get('id')==target_id),None)
        if not target or target.get('dead'):
            raise ValueError('they are no longer there')
        if target.get('hostile'):
            raise ValueError((target.get('name') or 'they')+' is hostile')
        reply=self.guest.cmd('coopuse '+str(int(target_id)))
        accepted,reason=self._verdict(reply)
        if accepted is False and reason=='no slot':
            raise ValueError("that player's character is not here (no slot)")
        if accepted is False:
            raise ValueError(reason or 'could not trade with them')
        self.store_opening=dict(target_id=int(target_id),name=target.get('name') or 'the merchant',
                                since=time.monotonic(),far=target.get('dist') or 0,asked=str(asked or ''))
        return 'Heading to '+(target.get('name') or 'the merchant')+' to check their wares.'

    def accept_store_offer(self):
        """Accept a Free Mode store prompt (coopoffer 1). True when sent."""
        if not self.guest:
            return False
        try:
            self.guest.cmd('coopoffer 1')
            return True
        except (RuntimeError,OSError,ValueError):
            return False

    def store_state(self):
        """Read the guest's open store view (netstatus.store + offer, enriched by coopstore when available)."""
        if not self.guest:
            return {}
        try:
            net=self.guest.state() or {}
        except (RuntimeError,OSError,ValueError):
            return {}
        out=dict(net.get('store') or {})
        if 'id' in out and not out.get('id'):
            out['open']=False
        out['offer']=net.get('offer') or {}
        if out.get('open') and getattr(self,'coopstore_supported',True):
            try:
                rich=self.guest.state('coopstore')
                if isinstance(rich,dict) and rich.get('open'):
                    out['stock']=rich.get('stock') or out.get('stock') or []
                    out['sellable_items']=rich.get('sellable') or []
                    if type(rich.get('credits')) is int:
                        out['credits']=rich['credits']
            except (RuntimeError,OSError,ValueError) as error:
                if 'Unknown command' in str(error) or 'refused' in str(error).lower():
                    self.coopstore_supported=False
        return out

    def store_sell(self,tpl):
        """Sell one unit of tpl from the guest's bag to the open store (coopsell <tpl>)."""
        if not self.guest or not isinstance(tpl,str) or not re.fullmatch(r'[A-Za-z0-9_]{1,32}',tpl):
            return False
        before_st=self.store_state() or {}
        before=int(before_st.get('credits') or 0)
        before_sellable=before_st.get('sellable')
        try:
            reply=self.guest.cmd('coopsell '+tpl)
        except (RuntimeError,OSError,ValueError):
            return False
        if 'coop sell ok' not in ' '.join(reply.get('output',[]) if isinstance(reply,dict) else []).lower():
            return False
        deadline=time.monotonic()+3.0
        while time.monotonic()<deadline:
            time.sleep(0.12)
            cur_st=self.store_state() or {}
            cur=int(cur_st.get('credits') or 0)
            cur_sellable=cur_st.get('sellable')
            if cur>before or (type(before_sellable) is int and type(cur_sellable) is int and cur_sellable<before_sellable):
                return True
        return False

    def store_buy(self,tpl):
        """Buy one unit of tpl from the open store with the guest's own credits (coopbuy <tpl>)."""
        if not self.guest or not isinstance(tpl,str) or not re.fullmatch(r'[A-Za-z0-9_]{1,32}',tpl):
            return False
        before=int((self.store_state() or {}).get('credits') or 0)
        try:
            reply=self.guest.cmd('coopbuy '+tpl)
        except (RuntimeError,OSError,ValueError):
            return False
        if 'coop buy ok' not in ' '.join(reply.get('output',[]) if isinstance(reply,dict) else []).lower():
            return False
        deadline=time.monotonic()+3.0
        while time.monotonic()<deadline:
            time.sleep(0.12)
            cur=int((self.store_state() or {}).get('credits') or 0)
            if cur<before:
                return True
        return False

    def store_close(self):
        """Close the guest's open store screen."""
        if not self.guest:
            return False
        if (self.store_state() or {}).get('open'):
            try:
                self.guest.cmd('closescreen')
                return True
            except (RuntimeError,OSError,ValueError):
                pass
        return False

    def hand_back(self,tpl):
        """They hand the player a thing they carry: the item itself moves, with whatever was done to it (the engine
        fork's cooptakeback). Returns what is said of it. Raises ValueError with the game's reason when it will not."""
        if not isinstance(tpl,str) or not re.fullmatch(r'[A-Za-z0-9_]{1,32}',tpl):
            raise ValueError('that is not an item')
        for attempt in range(2):
            try:
                self.host.cmd('cooptakeback '+self.profile.snapshot()['name']+' '+tpl)
                return 'Handed over: '+tpl+'.'
            except RuntimeError as error:
                said=str(error).partition('Command failed: ')[2] or str(error)
                said=said.partition('Game refused cooptakeback: ')[2] or said
            # What they have in hand or on their back is taken off first, as anyone would before passing it over. The
            # game does not count what is worn as carried: seen in a hidden game, 2026-11-15, the pistol in their hand
            # was refused as "they carry no such item" (or, where the game sees it, "they have it on").
            slot=None
            if not attempt and ('have it on' in said or 'no such item' in said):
                slot=next((s.get('slot') for s in ((self.gear() or {}).get('slots') or [])
                           if str((s.get('item') or {}).get('tpl') or '').lower()==tpl.lower()),None)
            if slot is None:
                raise ValueError(said)
            if not self.wear(None,slot):
                raise ValueError('it is still in your hand or on you, and would not come off')
        raise ValueError(said)

    def take_for_player(self,target_id):
        """Have the game give the player what is in a container someone has opened, as its own screen's button
        does (the engine fork's takefrom). Returns what the game says it gave: dict(container, items, credits).
        None for an engine that cannot. Raises ValueError with the game's reason while it will not: it has not
        been opened, it is locked, or the player has a container screen up."""
        if not self.host:
            return None
        # Named, the companion's own Free Mode copy of it is cleared too, so nothing can come out of it twice.
        name=str(self.profile.snapshot().get('name') or '').strip()
        try:
            try:
                taken=json.loads(''.join(self.host.cmd(f'takefrom {int(target_id)} {name}'.rstrip()).get('output',[])))
            except RuntimeError as error:
                if not (name and 'Usage' in str(error)):
                    raise
                taken=json.loads(''.join(self.host.cmd(f'takefrom {int(target_id)}').get('output',[])))  # an engine before names
        except RuntimeError as error:
            said=str(error).partition('Game refused takefrom: ')[2] or str(error)
            reason=said.partition('takefrom: ')[2]   # its own refusal; anything else is an engine without the command
            if not reason:
                return None
            raise ValueError(reason.strip())
        except ValueError:
            return None
        if self.guest is not None:
            try:
                self.guest.cmd('coopclose')  # their own view of it: nothing of theirs is left open
                self.had_container_open=True
            except (RuntimeError,OSError):
                pass
        if isinstance(taken,dict):
            seen=getattr(self,'looted_ids',None)
            if seen is None:
                self.looted_ids=seen=set()
            seen.add(int(target_id))
            return taken
        return None

    def level_options(self,class_id=None):
        """What the companion may take at its next level (optionally in a multi-class/Jedi `class_id`), or None when no
        level is waiting or the engine cannot say (the upstream engine has no such command)."""
        cmd='cooplevelupoptions'+(' '+str(int(class_id)) if class_id is not None else '')
        try:
            return self.guest.state(cmd)
        except RuntimeError as error:
            if 'refused' in str(error):
                return None
            raise

    def take_level(self,choice):
        """Ask the host for the level with these choices. Returns (accepted, the host's reason)."""
        try:
            reply=self.guest.cmd('cooplevelupchoose '+choice)
        except RuntimeError as error:
            # No level is waiting any more (it was taken, or the host withdrew it): said, not raised.
            return False,str(error).partition('Command failed: ')[2] or str(error)
        match=re.search(r'seq=(\d+)',' '.join(reply.get('output',[])))
        if not match:
            return False,'the request was not sent'
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            answer=self.guest.state('coopresult '+match.group(1))
            if not answer.get('pending'):
                return bool(answer.get('accepted')),str(answer.get('reason') or '')
            time.sleep(0.15)
        return False,'the host did not answer'

    def ready(self):
        """Vote yes on a running area-exit ready check. True when a vote was cast.

        A headless companion never sees the prompt, and with two players one silent
        seat is enough for the host to cancel the exit ("Not everyone is ready to leave").
        """
        try:
            self.guest.cmd('coopready 1')
        except RuntimeError as error:
            if 'no ready check' in str(error):
                return False
            raise
        return True

    def body_file(self,name):
        """Where the game keeps the companion's own character for them: a file beside their engine."""
        engine=self.engine or engine_set(self.root)
        runtime=self.guest_runtime or self.root/'local/player2'/name/engine['guest_dir']
        return Path(runtime)/('coop_guest_'+name+'.bin')

    def forget_seat(self,name):
        """Have the game let go of its own copy of them while they are out of it, so that it takes the character
        they bring when they come in again (the engine fork's coopforgetguest). False for an engine that cannot:
        it then hands its own copy back, and their character stays as the game has it."""
        if not self.host:
            return False
        try:
            self.host.cmd('coopforgetguest '+name)
            return True
        except (RuntimeError,OSError,ValueError):
            return False

    def where_in_journey(self):
        """Ask the game where it stands (played seconds, and the mark its save carries when the engine keeps one)
        when nobody of ours is in it. Kept as last_place. None when it cannot say."""
        if not self.host:
            return None
        try:
            self.last_place=self.host.state('companionstate')
        except (RuntimeError,OSError,ValueError):
            self.last_place=None
        return self.last_place

    def mark_checkpoint(self, mark, previous, serial):
        """Write only if the same session and mark are still current."""
        if not self.host or type(serial) is not int or serial < 0:
            return False
        if not re.fullmatch(r'[A-Za-z0-9._-]{1,48}', mark) or not re.fullmatch(r'[A-Za-z0-9._-]{0,48}', previous):
            return False
        try:
            reply = self.host.cmd(f"companiontag {mark} {serial} {previous or '-'}")
            return reply.get('ok') is True and 'companiontag ' + mark in (reply.get('output') or [])
        except (RuntimeError, OSError, ValueError):
            return False

    def mark_save(self,mark):
        """Have the game carry a mark in the saves made from now on, so that one loaded says which point of which
        journey it was made at. False for an engine that cannot."""
        if not self.host:
            return False
        try:
            self.host.cmd('companiontag '+mark)
            return True
        except (RuntimeError,OSError,ValueError):
            return False

    def leave(self):
        """Take the companion out of the game: it says goodbye to the host and its hidden client
        closes. The host keeps running and the seat is free. The character is saved beside its
        engine and comes back with the next join. True if there was someone to take out."""
        if not self.guest and not self.guest_proc:
            return False
        if self.guest:
            for command in ('coopcancel','coopleave','quit'):
                try:
                    self.guest.cmd(command)
                except (OSError,RuntimeError,ValueError):
                    pass  # already gone, or not in a state to hear it; the client is closed below either way
            try:
                self.guest.close()
            except OSError:
                pass
        if self.guest_proc:
            try:
                self.guest_proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.guest_proc.terminate()
                self.guest_proc.wait(timeout=8)
        self.guest=self.guest_proc=None
        self.gear_tick=None
        self.last_context={}
        return True

    def close(self):
        self.leave()
        if self.host and not getattr(self,'host_shared',False):
            self.host.close()  # The visible host is left running.

    def gift(self,tpl,target_id,context=None):
        """They give a thing they carry to someone travelling with them: their partner (it is handed over), or the
        one in the other party seat (it goes through their partner's pack to them, the only way the game moves a
        thing between two guests). Returns what the panel says; raises ValueError in the world's words."""
        context=context or self.observe()
        tpl=self._carried_id(tpl)
        name=self._carried_label(tpl)   # named now: once it has left their pack, nothing of theirs says what it was
        leader=context.get('leader') or {}
        if target_id==leader.get('id'):
            self.hand_back(tpl)
            self.last_gift=dict(tpl=tpl,name=name,to=leader.get('name') or 'their partner',to_id=target_id,peer=False)
            return 'Given to '+(leader.get('name') or 'their partner')+': '+tpl+'.'
        try:
            state=self.host.state('netstatus')
        except (RuntimeError,OSError,ValueError):
            state={}
        present=set((state.get('partySeats') or {}).get('present') or [])
        seated={c.get('name'):(c.get('guest') or {}).get('id') for c in state.get('clients',[])
                if c.get('name') and (c.get('guest') or {}).get('id') in present}
        to=next((n for n,i in seated.items() if i==target_id),None)
        if not to:
            # Known by the id they were seen with a moment ago: a body in a party seat is made anew now and then, under
            # a new id (seen in a hidden game, 2026-11-16: 343, then 351, then 396 within minutes, and a gift refused
            # as "not travelling with you"). Who they are is their name, and it is still in a seat.
            named=next((n for n,i in (context.get('travellers') or {}).items() if i==target_id),None)
            if named is None:
                # Or by the id they were seen with among those near (seen 2026-11-17: the other companion, badly hurt,
                # was aimed at by the id they stood near with, which the seat list had already moved on from).
                travelling=set(context.get('travellers') or {})
                named=next((x.get('name') for x in context.get('nearby') or [] if x.get('id')==target_id
                            and x.get('name') in travelling),None)
            if named is None:
                named=(getattr(self,'ids_seen',None) or {}).get(target_id,(None,0))[0]   # an id they saw them by lately
            to=named if named in seated else None
            party_names={x.get('name') for x in (self.last_host_state or {}).get('party',[])} if getattr(self,'last_host_state',None) else set()
            if not to and named and named not in party_names and named!=self.profile.snapshot()['name']:
                # Still with them, but their body is away for a moment (a scene of the game's own takes it, and it is
                # made anew after): seen in a hidden game, 2026-11-16, a gift refused, and the next one, with the
                # other gone from what they could see, handed to their partner instead. Held, and given once back.
                raise ValueError(AWAY_WORDS)
        if not to or to==self.profile.snapshot()['name']:
            if target_id in (context.get('travellers') or {}).values():
                # One of the party the game itself keeps (Carth, Mission): the game moves nothing from a guest to them.
                raise ValueError('you have no way to put it in their hands here; give it to your partner to pass on')
            raise ValueError('they are not someone travelling with you')
        self.hand_back(tpl)
        try:
            self.host.cmd(f'coopgive {to} {tpl}')
        except RuntimeError as error:
            raise ValueError('it reached your partner\'s hands but not '+to+'\'s') from error
        self.last_gift=dict(tpl=tpl,name=name,to=to,to_id=target_id,peer=True)
        return 'Given to '+to+': '+tpl+'.'

    def _seen_ids(self,travellers,objects,now=None):
        """Who each id they have lately seen was, for IDS_KEPT_SECONDS. A body in a party seat is made anew every few
        seconds under a new id (seen 2026-11-17: 340, 345, 355, 360 within a minute), so the id a choice was made with
        is often gone by the time it is carried out."""
        now=time.monotonic() if now is None else now
        known=getattr(self,'ids_seen',None)
        if known is None:
            known=self.ids_seen={}
        for name,i in travellers.items():
            known[i]=(name,now)
        for obj in objects:   # only those travelling with them: an enemy's id is nobody a gift can go to
            if obj.get('name') in travellers and obj.get('id') is not None:
                known[obj['id']]=(obj['name'],now)
        for i in [i for i,(_,at) in known.items() if now-at>IDS_KEPT_SECONDS]:
            del known[i]

    def _carried_label(self,tpl):
        """The game's name for a thing they carry, or None when it cannot say."""
        try:
            bag=(self.gear() or {}).get('bag') or []
        except (RuntimeError,OSError,ValueError,AttributeError):
            return None
        return next((i.get('name') for i in bag if str(i.get('tpl') or '').lower()==str(tpl or '').lower() and i.get('name')),None)

    def _carried_id(self,thing):
        """The id of a thing they carry, given its id or the game's own name for it (seen in a hidden game,
        2026-11-16: a gift of "medpac" for g_i_medeqpmnt01). Unchanged when the game cannot say what they carry;
        ValueError when they carry nothing by that id or name."""
        try:
            bag=(self.gear() or {}).get('bag') or []
        except (RuntimeError,OSError,ValueError,AttributeError):   # no guest yet: cannot say
            return thing
        if not bag:
            return thing
        wanted=str(thing or '').strip().lower()
        for item in bag:
            if str(item.get('tpl') or '').lower()==wanted:
                return item['tpl']
        for item in bag:
            if item.get('tpl') and str(item.get('name') or '').strip().lower()==wanted:
                return item['tpl']
        raise ValueError('you are not carrying that')

    def seated_others(self,actor=None):
        """The names of the others in the host's party seats, not this companion. [] when the engine keeps none or
        cannot say. Asked at most every few seconds: who sits in a seat changes seldom."""
        now=time.monotonic()
        if now-getattr(self,'seats_at',float('-inf'))<SEATS_LOOK_SECONDS:
            return getattr(self,'seats_seen',[])
        self.seats_at=now
        try:
            state=self.host.state('netstatus')
        except Exception:   # a host that cannot say who sits where has nobody else seated, as far as they know
            self.seats_seen,self.seats_ids=[],{}
            return []
        present=set((state.get('partySeats') or {}).get('present') or [])
        own=(actor or {}).get('id')
        mine=self.profile.snapshot()['name']
        clients=[(c.get('name'),(c.get('guest') or {}).get('id')) for c in state.get('clients',[])]
        seated=[(n,i) for n,i in clients if n and n!=mine and i in present and i!=own]
        # Someone seated a moment ago and still connected is still travelling with them while their body is away
        # (a scene takes it, and it is made anew under a new id): seen in a hidden game, 2026-11-16, the other
        # companion gone from what one could see, and a gift meant for them handed to the player instead.
        last=getattr(self,'seats_last',{})
        last.update({n:(i,now) for n,i in seated})
        connected={n for n,_ in clients if n}
        for n,(i,when) in list(last.items()):
            if n not in connected or now-when>SEAT_AWAY_SECONDS:
                last.pop(n)
            elif n not in dict(seated):
                seated.append((n,i))
        self.seats_last=last
        self.seats_seen=[n for n,_ in seated]
        self.seats_ids=dict(seated)
        return self.seats_seen

    # Duels (duel.py): the engine fork's coopduel, which does nothing unless called.

    def duel_with(self,target_id,context=None):
        """Begin a duel between the companion and someone travelling with them: their partner, or another in the
        party. Returns what the panel says; raises ValueError with the reason, in the world's words, otherwise."""
        context=context or self.observe()
        own=(context.get('own') or {}).get('id')
        state=self.host.state('dumpstate 40')
        party={x.get('id'):x for x in state.get('party',[])}
        # Those in the party seats (the other companion, a friend) are not in the host's party list; the seats are
        # (seen in a hidden game, 2026-11-16: a duel with the other companion refused as "not travelling with you").
        try:
            seated=(self.host.state('netstatus').get('partySeats') or {}).get('present') or []
        except (RuntimeError,OSError,ValueError):
            seated=[]
        for x in state.get('nearby',[]):
            if x.get('id') in seated:
                party.setdefault(x['id'],x)
        # Seated but not among the forty nearest things the host lists (seen in a hidden game, 2026-11-16: "Quimus isn't
        # traveling with us"): still travelling with them, known by the name they go by.
        for name,i in (context.get('travellers') or {}).items():
            if i in seated:
                party.setdefault(i,dict(id=i,name=name))
        leader=context.get('leader') or {}
        if target_id==leader.get('id'):
            party.setdefault(target_id,leader)
        if target_id not in party:
            # Seen under an id their body has since lost (a party-seat body is made anew now and then): the same
            # person, by name, under the id they have now.
            named=next((n for n,i in (context.get('travellers') or {}).items() if i==target_id),None)
            if named is None:
                # An id they saw them by lately, as a gift is aimed (seen in a hidden game, 2026-11-20: asked to duel the
                # other companion, one chose them by 436; their body was 440 by the time it began, and the bout was
                # refused as "not someone travelling with you").
                named=(getattr(self,'ids_seen',None) or {}).get(target_id,(None,0))[0]
            now=next((i for i,x in party.items() if named and x.get('name')==named),None)
            if now is None and named:
                try:
                    clients=self.host.state('netstatus').get('clients') or []
                except (RuntimeError,OSError,ValueError):
                    clients=[]
                now=next(((c.get('guest') or {}).get('id') for c in clients if c.get('name')==named
                          and (c.get('guest') or {}).get('id') in seated),None)
                if now is not None:
                    party.setdefault(now,dict(id=now,name=named))
            if now is not None:
                target_id=now
        target=party.get(target_id)
        if not own or not target or target_id==own:
            raise ValueError('they are not someone travelling with you')
        if target.get('dead'):
            raise ValueError('it is no longer there, or no longer alive')
        if time.monotonic()-getattr(self,'duel_ended',float('-inf'))<DUEL_REST_SECONDS:
            # Seen 2026-11-16: rematches seconds apart, each over at once with the loser still on the floor of the last.
            raise ValueError('you are still catching your breath from the last bout')
        own_hp=next((x.get('hp') for x in state.get('nearby',[])+state.get('party',[]) if x.get('id')==own),None)
        try:
            self.host.cmd(f'coopduel start {int(own)} {int(target_id)}')
        except RuntimeError as error:
            if 'Unknown command' in str(error) or 'not found' in str(error).lower():
                raise ValueError('a duel cannot be fought here') from error   # an engine without coopduel
            raise
        # How each stood as it began: both are put back to it when it ends (a bout leaves bruises, not wounds).
        self.last_duel=dict(a=int(own),b=int(target_id),against=target.get('name') or 'them',started=time.monotonic(),
                            hp={int(own):own_hp,int(target_id):target.get('hp')})
        return 'Duel begun with '+(target.get('name') or 'them')+'.'

    def duel_restore(self,duel):
        """After a duel, each of the two is given back the health they had when it began, if they have less now."""
        for body,hp in (duel.get('hp') or {}).items():
            if isinstance(hp,int) and hp>0:
                try:
                    self.host.cmd(f'setvitals hp={hp} @{int(body)}')
                except (RuntimeError,OSError,ValueError):
                    pass

    def duel_status(self):
        """How the duels stand, by the game: [dict(a, b, first=dict(hp, max, yielded), second=...)]."""
        out=self.host.cmd('coopduel status').get('output',[])
        for line in out:
            line=line.strip()
            if line.startswith('{'):
                return json.loads(line).get('duels',[])
        return []

    def duel_end(self,a,b):
        self.host.cmd(f'coopduel end {int(a)} {int(b)}')

    def start_sparring_bout(self,context=None,*,wager=0,awaken_trial=False):
        """Begin a non-lethal `coopduel` sparring bout against the host leader, tagging optional wager or Force-awakening trial."""
        if self.host:
            self.talk_close()
            name=self.profile.snapshot()['name']
            deadline=time.monotonic()+2.5
            while time.monotonic()<deadline:
                try:
                    clients=self.host.state('netstatus').get('clients') or []
                    gid=next(((c.get('guest') or {}).get('id') for c in clients if c.get('name')==name),None)
                except (RuntimeError,OSError,ValueError):
                    gid=None
                if gid:
                    obs=self.observe()
                    if (obs.get('own') or {}).get('id')==gid:
                        context=obs
                        break
                time.sleep(0.12)
        context=context or self.observe()
        leader=context.get('leader') or {}
        leader_id=leader.get('id')
        if not leader_id:
            raise ValueError('your partner is not here to spar')
        msg=self.duel_with(int(leader_id),context)
        if isinstance(self.last_duel,dict):
            self.last_duel['wager']=max(0,int(wager or 0))
            self.last_duel['awaken_trial']=bool(awaken_trial)
        if self.guest:
            try:
                self.guest.cmd(f'coopattack {int(leader_id)}')
            except (RuntimeError,OSError,ValueError):
                pass
        return msg

    def awaken_force(self,spell_id,base_fp=40,vfx_row=None):
        """Invoke `coopawaken` on the host for this companion, play optional Force VFX, and refresh `own_sheet`."""
        if not self.host:
            raise ValueError('host is not connected')
        name=self.profile.snapshot()['name']
        res=self.host.state(f'coopawaken {name} {int(spell_id)} {int(base_fp)}')
        gid=res.get('id')
        if vfx_row and gid:
            try:
                self.host.cmd(f'vfx {int(vfx_row)} {int(gid)}')
            except (RuntimeError,OSError,ValueError):
                pass
        if self.guest:
            for _ in range(16):
                time.sleep(0.15)
                fresh=self.sheet()
                if isinstance(fresh,dict) and any(p.get('id')==int(spell_id) for p in (fresh.get('powers') or []) if isinstance(p,dict)):
                    self.own_sheet=fresh
                    break
                if isinstance(fresh,dict):
                    self.own_sheet=fresh
        return res

    def settle_wager(self,delta_to_guest):
        """Atomically settle `delta_to_guest` credits between party gold and this companion's purse (`coopwager`)."""
        if not self.host:
            raise ValueError('host is not connected')
        name=self.profile.snapshot()['name']
        return self.host.state(f'coopwager {name} {int(delta_to_guest)}')

    def write_datapad(self,title,body,tag=''):
        """Create a physical custom-inscribed Datapad item (`g_i_datapad001`) in Party Inventory (`coopnote`)."""
        if not self.host:
            raise ValueError('host is not connected')
        payload=dict(title=str(title or '').strip(),body=str(body or '').strip(),tag=str(tag or '').strip())
        encoded=base64.b64encode(json.dumps(payload,ensure_ascii=False).encode('utf-8')).decode('ascii')
        return self.host.state(f'coopnote {encoded}')

    def upsert_journal_quest(self,payload):
        """Add/update or query custom companion quests in KotOR's native Journal (`coopjournal`)."""
        if not self.host:
            raise ValueError('host is not connected')
        encoded=base64.b64encode(json.dumps(payload,ensure_ascii=False).encode('utf-8')).decode('ascii')
        return self.host.state(f'coopjournal {encoded}')

    def stage_epilogue(self,lines=None):
        """Stage or read personalized companion epilogue lines for KotOR's End Credits (`coopepilogue`)."""
        if not self.host:
            raise ValueError('host is not connected')
        body=dict(lines=list(lines)) if lines is not None else {}
        encoded=base64.b64encode(json.dumps(body,ensure_ascii=False).encode('utf-8')).decode('ascii')
        return self.host.state(f'coopepilogue {encoded}')

    def spawn_legend(self,spec):
        """Spawn an immortal clickable past-campaign Legend NPC in the current safe hub (`cooplegend`)."""
        if not self.host:
            raise ValueError('host is not connected')
        encoded=base64.b64encode(json.dumps(dict(spec or {}),ensure_ascii=False).encode('utf-8')).decode('ascii')
        return self.host.state(f'cooplegend {encoded}')

    # Pazaak with their partner (pazaak.py; the engine's companionpazaak, off unless called)

    def pazaak_start(self,target_id,skill,context=None):
        """Sit the companion down to pazaak with their partner. Raises ValueError, in the world's words, when it
        cannot be now; the game itself limits a stake to what the companion's own purse holds."""
        context=context or self.observe()
        leader=context.get('leader') or {}
        if target_id!=leader.get('id'):
            raise ValueError('pazaak is played with your partner')
        if context.get('fighting') or any(x.get('hostile') and not x.get('dead') for x in context.get('nearby') or []):
            raise ValueError('not with enemies about')
        own=(context.get('own') or {}).get('id')
        if not own:
            raise ValueError('you are not at the table')
        from .pazaak import stake_of
        stake=stake_of(skill)
        try:
            out=self.host.cmd(f'companionpazaak start {int(own)} {stake}').get('output',[])
        except RuntimeError as error:
            raise ValueError(str(error).partition('companionpazaak: ')[2] or 'the cards could not be dealt now')
        started=next((json.loads(line) for line in out if line.strip().startswith('{')),{})
        self.last_pazaak=dict(started,partner=leader.get('name') or 'your partner',stake=stake,own=own)
        limit=started.get('wagerLimit',0)
        return ('Sat down to pazaak with '+(leader.get('name') or 'their partner')+
                (f', for up to {limit} credits.' if limit else ', for fun.'))

    def pazaak_state(self):
        """How the table stands, as the game reports it (companionpazaak state)."""
        out=self.host.cmd('companionpazaak state').get('output',[])
        return next((json.loads(line) for line in out if line.strip().startswith('{')),{})

    def pazaak_builtin(self):
        """The game's own play takes the companion's side for the rest of the match (companionpazaak builtin)."""
        self.host.cmd('companionpazaak builtin')

    def pazaak_move(self,command):
        """One move of the companion's (check_move's command). True when the game took it."""
        out=self.host.cmd('companionpazaak '+command).get('output',[])
        return any(line.strip().endswith(' ok') for line in out)

    @classmethod
    def beside(cls,first,profile,*,guest_runtime=None):
        """A second companion's bridge, in the game the first one's bridge runs: the same host, its own hidden
        client and seat. Closing it takes only its own companion out; the host stays the first bridge's."""
        bridge=cls(first.root,profile,host_port=first.host_port,visible=first.visible,host_runtime=None,
                   guest_runtime=guest_runtime,this_pc_only=first.this_pc_only)
        bridge.first=first
        bridge.host_shared=True
        bridge._share_host()
        return bridge

    def _share_host(self):
        """A second companion's bridge takes the first one's host as it is now: made before the host was started,
        it would otherwise start a second host on the same port (seen in a hidden game, 2026-11-16)."""
        first=getattr(self,'first',None)
        if first is not None:
            self.host,self.engine,self.host_local,self.host_pid=first.host,first.engine,first.host_local,first.host_pid
            self._host_data=first._host_data
