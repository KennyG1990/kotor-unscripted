"""Managed .NET 10 SocietySim.Cli JSON-lines process client and paired checkpoint helpers."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time


class SocietySimError(RuntimeError):
    """Base error raised for Society Sim protocol, config, or execution failures."""


class SocietySimUnavailable(SocietySimError):
    """Raised when the .NET 10 runtime, CLI DLL, or subprocess stream is unavailable."""


class SocietySimTimeout(SocietySimError):
    """Raised when a Society Sim RPC or durability poll exceeds its deadline."""


_CREATION_FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def resolve_cli_dll(configured_path: str = '', *, root: Path | None = None) -> Path | None:
    """Resolve `SocietySim.Cli.dll` from explicit config, env override, or local staging."""
    raw = str(configured_path or '').strip()
    if raw:
        p = Path(raw)
        if p.is_dir():
            p = p / 'SocietySim.Cli.dll'
        try:
            return p if p.is_file() else None
        except OSError:
            return None
    candidates: list[Path] = []
    env_raw = str(os.environ.get('KOTOR_SOCIETY_SIM_DLL') or '').strip()
    if env_raw:
        ep = Path(env_raw)
        if ep.is_dir():
            ep = ep / 'SocietySim.Cli.dll'
        candidates.append(ep)
    repo_root = Path(root) if root is not None else Path(__file__).resolve().parents[2]
    candidates.append(repo_root / 'local' / 'society_sim' / 'SocietySim.Cli.dll')
    for cand in candidates:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def society_sim_availability(configured_path: str = '', *, root: Path | None = None) -> dict:
    """Return zero-subprocess boolean availability flags for Launcher & CLI diagnostics."""
    dll = resolve_cli_dll(configured_path, root=root)
    has_binary = dll is not None
    has_dotnet = bool(shutil.which('dotnet'))
    needs_dotnet = bool(dll is not None and str(dll).lower().endswith('.dll'))
    return {
        'ready': bool(has_binary and (not needs_dotnet or has_dotnet)),
        'has_binary': bool(has_binary),
        'has_dotnet': bool(has_dotnet),
    }


def probe_modules(cli_dll: Path | str, *, dotnet: str = 'dotnet', timeout_sec: float = 10.0) -> dict:
    """Inspect advertised Society Sim modules and capabilities cleanly."""
    dll_path = Path(cli_dll)
    if not dll_path.is_file():
        raise SocietySimUnavailable(f'SocietySim CLI binary not found: {dll_path}')
    try:
        res = subprocess.run(
            [dotnet, str(dll_path), 'modules'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=float(timeout_sec),
            creationflags=_CREATION_FLAGS,
        )
    except (OSError, subprocess.SubprocessError) as err:
        raise SocietySimUnavailable(f'Failed probing SocietySim modules: {err}') from err
    if res.returncode != 0:
        raise SocietySimUnavailable(f'SocietySim modules exited {res.returncode}: {res.stderr.strip()}')
    try:
        parsed = json.loads(res.stdout)
    except ValueError as err:
        raise SocietySimUnavailable(f'Invalid SocietySim modules JSON: {err}') from err
    if not isinstance(parsed, dict) or 'modules' not in parsed:
        raise SocietySimUnavailable('Malformed SocietySim modules descriptor.')
    return parsed


def write_pair_marker(marker_path: Path, *, payload_sha256: str, host_meta: dict) -> Path:
    """Atomically write the host-side pairing marker next to a Society Sim checkpoint."""
    path = Path(marker_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
    payload = {
        'schema': 1,
        'payloadSha256': str(payload_sha256),
        'host': dict(host_meta or {}),
    }
    try:
        with tmp.open('w', encoding='utf-8') as f:
            json.dump(payload, f, separators=(',', ':'), allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return path


def read_pair_marker(marker_path: Path) -> dict | None:
    """Read and minimally validate a paired checkpoint marker JSON file."""
    path = Path(marker_path)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    sha = str(raw.get('payloadSha256') or '').strip()
    if len(sha) != 64:
        return None
    return raw


def checkpoint_lock_held(checkpoint_path: Path) -> bool:
    """Return True if `.sim.lock` is actively held by another running sidecar."""
    cp = Path(checkpoint_path)
    lock_path = cp.with_name(f'{cp.name}.lock')
    if not lock_path.is_file():
        return False
    if os.name == 'nt':
        try:
            with open(lock_path, 'r+b'):
                return False
        except OSError:
            return True
    try:
        import fcntl
    except ImportError:
        return False
    try:
        with open(lock_path, 'r+b') as fh:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
                return False
            except OSError:
                return True
    except OSError:
        return True


def quarantine_corrupt_checkpoint(slot_path: Path, marker_path: Path) -> list[str]:
    """Quarantine broken `.sim` / marker artifacts without mutating any game DB files."""
    moved: list[str] = []
    stamp = time.time_ns()
    for p in (Path(slot_path), Path(marker_path)):
        if p.exists():
            dst = p.with_name(f'{p.name}.corrupt.{stamp}')
            suffix = 0
            while dst.exists():
                suffix += 1
                dst = p.with_name(f'{p.name}.corrupt.{stamp}.{suffix}')
            try:
                os.replace(p, dst)
                moved.append(dst.name)
            except OSError:
                try:
                    shutil.move(str(p), str(dst))
                    moved.append(dst.name)
                except OSError:
                    p.unlink(missing_ok=True)
                    moved.append(p.name)
        lock_sidecar = p.with_name(f'{p.name}.lock')
        if lock_sidecar.exists() and not checkpoint_lock_held(Path(slot_path)):
            lock_sidecar.unlink(missing_ok=True)
    return moved


@dataclass
class _ProcBuffers:
    stdout_q: queue.Queue[str | None]
    stderr_lines: deque[str]


class SocietySimClient:
    """Thread-safe JSON-lines RPC bridge to one `SocietySim.Cli` session."""

    def __init__(
        self,
        cli_dll: Path | str,
        *,
        manifest_path: Path | str,
        checkpoint_path: Path | str | None = None,
        expected_sha256: str | None = None,
        dotnet: str = 'dotnet',
        default_timeout_sec: float = 5.0,
        startup_timeout_sec: float = 12.0,
    ) -> None:
        self.cli_dll = Path(cli_dll)
        self.manifest_path = Path(manifest_path)
        self.checkpoint_path = Path(checkpoint_path) if checkpoint_path is not None else None
        self.dotnet = str(dotnet or 'dotnet')
        self.default_timeout_sec = max(0.2, float(default_timeout_sec))
        self._io_lock = threading.RLock()
        self._seq = 0
        self._closed = False
        self._buffers = _ProcBuffers(queue.Queue(), deque(maxlen=24))

        if not self.cli_dll.is_file():
            raise SocietySimUnavailable(f'SocietySim CLI binary not found: {self.cli_dll}')
        if not self.manifest_path.is_file():
            raise SocietySimUnavailable(f'SocietySim manifest not found: {self.manifest_path}')

        args = [self.dotnet, str(self.cli_dll), 'connect', str(self.manifest_path)]
        if self.checkpoint_path is not None:
            self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
            args.append(str(self.checkpoint_path))
            if expected_sha256:
                args.append(str(expected_sha256))

        try:
            self.process = subprocess.Popen(
                args,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding='utf-8',
                bufsize=1,
                creationflags=_CREATION_FLAGS,
            )
        except OSError as err:
            raise SocietySimUnavailable(f'Failed starting SocietySim process: {err}') from err

        self._stdout_thread = threading.Thread(target=self._drain_stdout, daemon=True)
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stdout_thread.start()
        self._stderr_thread.start()

        try:
            greeting_raw = self._read_line(timeout_sec=float(startup_timeout_sec))
            greeting = json.loads(greeting_raw)
            if not isinstance(greeting, dict) or not greeting.get('ready'):
                raise SocietySimUnavailable(f'SocietySim rejected startup: {greeting}')
            self.setup = greeting
        except SocietySimError:
            self.close()
            raise
        except Exception as err:
            self.close()
            raise SocietySimUnavailable(f'SocietySim invalid startup greeting: {err}') from err

    def _drain_stdout(self) -> None:
        pipe = self.process.stdout
        try:
            if pipe is not None:
                for line in pipe:
                    self._buffers.stdout_q.put(line)
        except Exception:
            pass
        finally:
            self._buffers.stdout_q.put(None)

    def _drain_stderr(self) -> None:
        pipe = self.process.stderr
        try:
            if pipe is not None:
                for line in pipe:
                    txt = line.rstrip('\r\n')
                    if txt:
                        self._buffers.stderr_lines.append(txt)
        except Exception:
            pass

    def _stderr_tail(self) -> str:
        return ' | '.join(self._buffers.stderr_lines)

    def _read_line(self, *, timeout_sec: float) -> str:
        try:
            item = self._buffers.stdout_q.get(timeout=max(0.05, float(timeout_sec)))
        except queue.Empty as err:
            self.close(force_kill=True)
            raise SocietySimTimeout(
                f'SocietySim reply timed out after {timeout_sec:.2f}s ({self._stderr_tail()})'
            ) from err
        if item is None:
            rc = self.process.poll()
            tail = self._stderr_tail()
            self.close(force_kill=True)
            raise SocietySimUnavailable(
                f'SocietySim exited unexpectedly (rc={rc}; {tail})'
            )
        return item

    def is_alive(self) -> bool:
        return (not self._closed) and (self.process.poll() is None)

    def call(self, op: str, /, *, timeout_sec: float | None = None, **data) -> dict:
        """Send one JSON-lines RPC request and validate its matching reply."""
        with self._io_lock:
            if self._closed or self.process.poll() is not None or self.process.stdin is None:
                raise SocietySimUnavailable(f'SocietySim session closed before {op}')
            self._seq += 1
            req_id = self._seq
            payload = {'id': req_id, 'op': str(op), 'data': data}
            try:
                line = json.dumps(payload, separators=(',', ':'), allow_nan=False) + '\n'
                self.process.stdin.write(line)
                self.process.stdin.flush()
            except (OSError, ValueError) as err:
                self.close(force_kill=True)
                raise SocietySimUnavailable(f'SocietySim pipe write failed on {op}: {err}') from err

            eff_timeout = self.default_timeout_sec if timeout_sec is None else max(0.05, float(timeout_sec))
            reply_raw = self._read_line(timeout_sec=eff_timeout)
            try:
                reply = json.loads(reply_raw)
            except ValueError as err:
                self.close(force_kill=True)
                raise SocietySimError(f'Malformed JSON reply on {op}: {err}') from err
            if not isinstance(reply, dict) or reply.get('id') != req_id:
                self.close(force_kill=True)
                raise SocietySimError(f'Out-of-order SocietySim reply on {op}: {reply!r}')
            if not reply.get('ok'):
                raise SocietySimError(str(reply.get('error') or f'{op} failed'))
            result = reply.get('result')
            return result if isinstance(result, dict) else {'value': result}

    def begin_save_durable(self, *, timeout_sec: float = 15.0) -> dict:
        """Start an async `beginSave` write and wait until durable receipt completes."""
        started = self.call('beginSave', timeout_sec=timeout_sec)
        ticket = started.get('ticket')
        if not ticket:
            raise SocietySimError(f'SocietySim beginSave missing ticket: {started!r}')
        deadline = time.monotonic() + max(0.5, float(timeout_sec))
        while time.monotonic() < deadline:
            status = self.call('saveStatus', ticket=ticket, timeout_sec=timeout_sec)
            state = status.get('state')
            if state == 'durable':
                return status
            if state != 'writing':
                raise SocietySimError(f'SocietySim save failed: {status}')
            time.sleep(0.005)
        raise SocietySimTimeout('SocietySim beginSave timed out awaiting durable receipt')

    def export_checkpoint(self, dest_path: Path, *, timeout_sec: float = 15.0) -> dict:
        """Locklessly export a verified checkpoint file."""
        return self.call('exportCheckpoint', path=str(Path(dest_path)), timeout_sec=timeout_sec)

    def close(self, *, force_kill: bool = False) -> None:
        with self._io_lock:
            if self._closed:
                return
            self._closed = True
            proc = self.process
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
            except OSError:
                pass
            if force_kill and proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass
            try:
                if proc.poll() is None:
                    proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=2.0)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            for pipe in (proc.stdout, proc.stderr):
                try:
                    if pipe is not None:
                        pipe.close()
                except OSError:
                    pass

    def __enter__(self) -> SocietySimClient:
        return self

    def __exit__(self, *_args) -> None:
        self.close()
