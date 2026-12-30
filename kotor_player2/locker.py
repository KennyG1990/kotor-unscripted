"""The key locker: the player's service keys kept encrypted on this PC, and used for a call without being handed to
whoever makes it (2026-11-19), the way tapping a payment card moves money without showing the authorisation
key.

  Kept       local/player2/locker.json, encrypted with Windows Data Protection (DPAPI) for this Windows account on
             this PC, so the file is useless anywhere else. An optional passphrase is mixed in (scrypt, then DPAPI's
             extra secret): with one, nothing on this PC can open the locker without it, programs run as the player
             included. Outside the encryption the file keeps only each key's name, its last four characters and the
             day it was added, so the locker can say what it holds without being opened.
  Entered    only at a keyboard: `add` reads the key without showing it and refuses when no person is typing (input
             piped in, or a program driving it). No command prints a key.
  Used       by the locker itself, as a card terminal is: the companion sends its request to the locker on this PC
             (127.0.0.1, a fresh token every run), and the locker adds the key and sends it on to the one service the
             key was stored for. The address is built from the table below; a caller can name neither the host nor
             any path outside it, redirects are not followed (they would carry the key elsewhere), and a key a
             service echoes back is blanked before the answer is passed on. Nothing about a call is written down.

Two ways to run it. `serve` (tools/key_locker.py serve) opens it in a window of its own, asking for the passphrase if
there is one; the companion finds it through local/player2/locker-session.json. With no passphrase and no window, the
companion opens the locker inside its own program on its first call (the player need not do anything).

What it does not do: Windows can open a locker with no passphrase for any program the player runs; the passphrase is
what closes that. A program run as the player could read the session token and spend through the locker while it is
open, but never learn the key.
"""
import argparse
import base64
import ctypes
from datetime import date
import getpass
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
LOCKER_FILE = Path('local') / 'player2' / 'locker.json'
SESSION_FILE = Path('local') / 'player2' / 'locker-session.json'
TOKEN_HEADER = 'X-Locker-Token'
NAME = re.compile(r'[a-z0-9-]{1,32}')
KEY_TEXT = re.compile(r'[\x21-\x7e]{8,200}')        # printable, no spaces or line breaks: nothing extra gets into a header
LARGEST = 64 * 1024 * 1024                          # an answer (embeddings for a hundred texts fit well inside)
LARGEST_REQUEST = 4 * 1024 * 1024
# Each key goes only to the service it was stored for, at these paths and with these methods.
SERVICES = {
    'openrouter': dict(base='https://openrouter.ai/api/v1', header='Authorization', prefix='Bearer ',
                       paths={'chat/completions': 'POST', 'embeddings': 'POST', 'key': 'GET'},
                       extra={'X-Title': 'KotOR Player2 companion'}),
}
LOCKED = ('Your OpenRouter key is in the key locker, which has a passphrase. Open it with '
          '"python tools/key_locker.py serve" and leave that window open while you play.')


class LockerError(Exception):
    pass


# --- Windows Data Protection -------------------------------------------------------------------------------------

class _Blob(ctypes.Structure):
    _fields_ = [('cbData', ctypes.c_uint32), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _dpapi(data, entropy, protect):
    if sys.platform != 'win32':
        raise LockerError('The key locker needs Windows (it uses Windows Data Protection).')
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    call.argtypes = [ctypes.POINTER(_Blob), ctypes.c_wchar_p, ctypes.POINTER(_Blob), ctypes.c_void_p,
                     ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_Blob)]
    call.restype = ctypes.c_int
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kept = []

    def blob(raw):
        buffer = ctypes.create_string_buffer(raw, len(raw))
        kept.append(buffer)
        return _Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))

    source, extra, out = blob(data), (blob(entropy) if entropy else None), _Blob()
    ok = call(ctypes.byref(source), 'KotOR Player2 key locker' if protect else None,
              ctypes.byref(extra) if extra else None, None, None, 0x1, ctypes.byref(out))   # 0x1: never show a dialog
    if not ok:
        raise LockerError('The locker could not be opened: wrong passphrase, or it was made by another Windows '
                          'account or PC.' if not protect else 'Windows could not encrypt the locker.')
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def _entropy(passphrase, salt):
    if not passphrase:
        return None
    return hashlib.scrypt(passphrase.encode('utf-8'), salt=salt, n=2 ** 15, r=8, p=1, maxmem=2 ** 26, dklen=32)


# --- The locker file ---------------------------------------------------------------------------------------------

class Keys:
    """Opened keys, held in memory only. Shows names, never keys."""

    def __init__(self, keys):
        self._keys = dict(keys)

    def get(self, name):
        return self._keys.get(name, '')

    def names(self):
        return sorted(self._keys)

    def __repr__(self):
        return f'Keys({self.names()})'


class Locker:
    def __init__(self, root=None):
        self.path = Path(root or PACKAGE_ROOT) / LOCKER_FILE

    def _read(self):
        try:
            if self.path.stat().st_size < 256 * 1024:
                kept = json.loads(self.path.read_text(encoding='utf-8'))
                if isinstance(kept, dict) and kept.get('v') == 1:
                    return kept
        except (OSError, ValueError):
            pass
        return {}

    def exists(self):
        return bool(self._read())

    def locked(self):
        """Whether it has a passphrase."""
        return bool(self._read().get('salt'))

    def held(self):
        """What it holds, without opening it: {name: {'ends': last four characters, 'added': day}}."""
        names = self._read().get('names')
        return names if isinstance(names, dict) else {}

    def has(self, name):
        return name in self.held()

    def stamp(self):
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return None

    def open(self, passphrase=None):
        kept = self._read()
        if not kept:
            return Keys({})
        salt = bytes.fromhex(kept['salt']) if kept.get('salt') else b''
        if salt and not passphrase:
            raise LockerError('The locker has a passphrase.')
        try:
            inner = json.loads(_dpapi(base64.b64decode(kept['data']), _entropy(passphrase, salt), False))
            return Keys({name: entry['key'] for name, entry in inner['keys'].items()})
        except LockerError:
            raise
        except (KeyError, TypeError, ValueError) as error:
            raise LockerError('The locker file is damaged.') from error

    def _write(self, keys, passphrase, salt):
        inner = json.dumps(dict(keys={name: dict(key=key) for name, key in keys.items()})).encode('utf-8')
        data = base64.b64encode(_dpapi(inner, _entropy(passphrase, salt), True)).decode('ascii')
        held = self.held()
        names = {name: held.get(name) or dict(ends=key[-4:], added=date.today().isoformat()) for name, key in keys.items()}
        kept = dict(v=1, salt=salt.hex() if passphrase else '', names=names, data=data)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(kept, indent=1), encoding='utf-8')
        os.replace(temporary, self.path)

    def put(self, name, key, passphrase=None, *, new_passphrase=None):
        """Store a key under name. An existing locker is opened with passphrase; a new one takes new_passphrase
        ('' or None: none)."""
        if not NAME.fullmatch(name or ''):
            raise LockerError('A key name is lower-case letters, digits and dashes.')
        if not KEY_TEXT.fullmatch(key or ''):
            raise LockerError('That does not look like a key (8 to 200 characters, no spaces).')
        if self.exists():
            keys = dict(self.open(passphrase)._keys)
            salt = bytes.fromhex(self._read()['salt']) if self.locked() else b''
        else:
            keys, passphrase, salt = {}, new_passphrase or '', secrets.token_bytes(16) if new_passphrase else b''
        keys[name] = key
        current = self.held()
        if name in current and current[name].get('ends') != key[-4:]:
            self._drop_name(name)
        self._write(keys, passphrase, salt)

    def _drop_name(self, name):
        kept = self._read()
        kept.get('names', {}).pop(name, None)
        self.path.write_text(json.dumps(kept, indent=1), encoding='utf-8')

    def remove(self, name, passphrase=None):
        keys = dict(self.open(passphrase)._keys)
        if name not in keys:
            raise LockerError(f'The locker holds no key named {name}.')
        del keys[name]
        salt = bytes.fromhex(self._read()['salt']) if self.locked() else b''
        self._write(keys, passphrase, salt)


# --- The card terminal -------------------------------------------------------------------------------------------

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None                                   # a redirect is answered as it came, never followed with the key


class Broker:
    """Holds opened keys and makes calls with them for whoever has this run's token, on this PC only."""

    def __init__(self, keys, *, opener=None):
        self._keys = keys
        self.token = secrets.token_urlsafe(32)
        self.opener = opener or build_opener(ProxyHandler({}), _NoRedirect())
        self.server = self.port = None

    def reload(self, keys):
        self._keys = keys

    def start(self):
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
        self.server.daemon_threads = True
        self.server.broker = self
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, name='key-locker', daemon=True).start()
        return self

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def forward(self, name, path, method, body):
        """(status, body, content type) of one call made with the key stored under name."""
        service, key = SERVICES[name], self._keys.get(name)
        if not key:
            return _said(404, f'The locker holds no {name} key.')
        headers = {'Content-Type': 'application/json', service['header']: service['prefix'] + key, **service['extra']}
        request = Request(service['base'] + '/' + path, body, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=310) as response:
                status, data, kind = response.status, response.read(LARGEST), response.headers.get('Content-Type')
        except HTTPError as error:
            status, kind = error.code, (error.headers.get('Content-Type') if error.headers else None)
            try:
                data = error.read(LARGEST)
            except Exception:
                data = b''
        except (URLError, TimeoutError, OSError):
            return _said(504, f'The locker could not reach {name}.')
        return status, data.replace(key.encode('utf-8'), b'[key]'), kind or 'application/json'

    def __repr__(self):
        return f'Broker(port={self.port}, {self._keys!r})'


def _said(status, message):
    return status, json.dumps(dict(error=dict(message=message))).encode('utf-8'), 'application/json'


class _Handler(BaseHTTPRequestHandler):
    server_version = 'KeyLocker'
    sys_version = ''

    def log_message(self, *args):
        pass                                          # nothing about a call is written anywhere

    def do_GET(self):
        self._use('GET')

    def do_POST(self):
        self._use('POST')

    def _use(self, method):
        broker = self.server.broker
        status, data, kind = self._answer(broker, method)
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _answer(self, broker, method):
        if not hmac.compare_digest(self.headers.get(TOKEN_HEADER, '').encode(), broker.token.encode()):
            return _said(403, 'Not a caller of this locker.')
        if self.headers.get('Origin'):
            return _said(403, 'Web pages cannot use the locker.')
        name, _, path = self.path.lstrip('/').partition('/')
        if name not in SERVICES or SERVICES[name]['paths'].get(path) != method:
            return _said(404, 'The locker makes no such call.')
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            return _said(400, 'Bad length.')
        if length > LARGEST_REQUEST:
            return _said(413, 'Too large.')
        body = self.rfile.read(length) if length else None
        return broker.forward(name, path, method, body)


# --- How the companion finds it ----------------------------------------------------------------------------------

def _alive(pid):
    if sys.platform != 'win32':
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(0x1000, False, int(pid))         # query limited information; never os.kill here
    if not handle:
        return False
    try:
        code = ctypes.c_uint32()
        kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
        return code.value == 259                                    # still running
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def session(root=None):
    """The open locker window's {'port', 'token'}, or None."""
    try:
        kept = json.loads((Path(root or PACKAGE_ROOT) / SESSION_FILE).read_text(encoding='utf-8'))
        if isinstance(kept, dict) and isinstance(kept.get('port'), int) and isinstance(kept.get('token'), str) \
                and isinstance(kept.get('pid'), int) and _alive(kept['pid']):
            return kept
    except (OSError, ValueError):
        pass
    return None


_inside = {}
_inside_lock = threading.Lock()


def _broker_inside(locker):
    """The locker opened inside this program (no passphrase), reopened when the file changes."""
    with _inside_lock:
        held = _inside.get(str(locker.path))
        stamp = locker.stamp()
        if held is None:
            held = [Broker(locker.open()).start(), stamp]
            _inside[str(locker.path)] = held
        elif held[1] != stamp:
            held[0].reload(locker.open())
            held[1] = stamp
        return held[0]


def stop_inside():
    with _inside_lock:
        for broker, _ in _inside.values():
            broker.stop()
        _inside.clear()


def route(name, root=None, model=''):
    """The route for a service through the locker, or None when the locker holds no key for it. A locker with a
    passphrase and no window open gives a route with no key that says how to open it."""
    from .backend import Route
    locker = Locker(root)
    if not locker.has(name):
        return None
    open_window = session(root)
    if open_window:
        port, token = open_window['port'], open_window['token']
    elif locker.locked():
        return Route(name, chat_url=None, embed_url=None, health_url=None, auth='locker', model=model,
                     name='OpenRouter', no_key=LOCKED)
    else:
        try:
            broker = _broker_inside(locker)
        except LockerError as error:
            return Route(name, chat_url=None, embed_url=None, health_url=None, auth='locker', model=model,
                         name='OpenRouter', no_key=str(error))
        port, token = broker.port, broker.token
    via = f'http://127.0.0.1:{port}/{name}'
    return Route(name, chat_url=via + '/chat/completions', embed_url=via + '/embeddings', health_url=via + '/key',
                 auth='locker', key=token, model=model, name='OpenRouter')


# --- At the keyboard ---------------------------------------------------------------------------------------------

def _typed(prompt, stdin):
    if not stdin.isatty():
        raise LockerError('Run this in a terminal and type it yourself: the locker takes keys and passphrases only '
                          'from a keyboard, never from a program or a pipe.')
    return getpass.getpass(prompt)


def main(argv=None, *, stdin=None, out=None):
    stdin, out = stdin or sys.stdin, out or sys.stdout
    parser = argparse.ArgumentParser(prog='key_locker', description='The companion\'s encrypted key locker.')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('add', help='store a key (typed, never shown)').add_argument('name', choices=sorted(SERVICES))
    commands.add_parser('list', help='what the locker holds (names and last four characters)')
    commands.add_parser('remove', help='take a key out').add_argument('name')
    commands.add_parser('serve', help='open the locker in this window for the companion to use')
    parser.add_argument('--root', default=str(PACKAGE_ROOT), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    locker = Locker(args.root)
    try:
        if args.command == 'list':
            held = locker.held()
            print('The locker is empty.' if not held else '\n'.join(
                f'{name}: ending {entry.get("ends", "????")}, added {entry.get("added", "?")}'
                for name, entry in sorted(held.items())) + ('\n(passphrase set)' if locker.locked() else ''), file=out)
        elif args.command == 'add':
            key = _typed(f'Paste your {args.name} key (it will not show), then Enter: ', stdin).strip()
            if locker.exists():
                passphrase = _typed('Locker passphrase: ', stdin) if locker.locked() else None
                locker.put(args.name, key, passphrase)
            else:
                first = _typed('Choose a passphrase for the locker (Enter for none): ', stdin)
                if first and _typed('Type it again: ', stdin) != first:
                    raise LockerError('The two passphrases differ; nothing was stored.')
                locker.put(args.name, key, new_passphrase=first)
            del key
            print(f'Stored. The locker holds {args.name}, ending {locker.held()[args.name]["ends"]}.', file=out)
        elif args.command == 'remove':
            passphrase = _typed('Locker passphrase: ', stdin) if locker.locked() else None
            locker.remove(args.name, passphrase)
            print(f'Removed {args.name}.', file=out)
        elif args.command == 'serve':
            return _serve(locker, args.root, stdin, out)
    except LockerError as error:
        print(error, file=out)
        return 1
    return 0


def _serve(locker, root, stdin, out):
    if not locker.held():
        raise LockerError('The locker is empty. Add a key first: python tools/key_locker.py add openrouter')
    passphrase = _typed('Locker passphrase: ', stdin) if locker.locked() else None
    broker = Broker(locker.open(passphrase)).start()
    path = Path(root) / SESSION_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(port=broker.port, token=broker.token, pid=os.getpid())), encoding='utf-8')
    print(f'The locker is open on this PC only, holding {", ".join(sorted(locker.held()))}. '
          'Leave this window open while you play; Ctrl+C closes it.', file=out, flush=True)
    try:
        while True:
            threading.Event().wait(1)                     # in short waits, so Ctrl+C is heard on Windows
    except KeyboardInterrupt:
        pass
    finally:
        broker.stop()
        try:
            path.unlink()
        except OSError:
            pass
        print('The locker is closed.', file=out)
    return 0
