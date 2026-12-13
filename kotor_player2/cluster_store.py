"""Transactional SQLite WAL Cluster Persistence & Vault Blob Separation (`DATA-1`).

Replaces five independent full-file JSON rewrites (`players.json`, `conquest.json`,
`guilds.json`, `crafting.json`, `vendors.json`) with one transactional SQLite WAL
database at `<state_dir>/cluster.db`:
- `players` stores lightweight profile JSON (`vault_b64` stripped) for O(1) indexed updates.
- `player_vaults` isolates heavy binary `GuestCharacter` snapshots (`vault_b64`) and is only
  written when vault snapshots actually change.
- Normalized tables store `conquest_territories`, `guilds` / `guild_invites`,
  `crafting_players`, and `vendor_listings` + domain metadata, supporting atomic multi-table
  transactions and lossless one-time legacy JSON migration on first boot.
"""
from __future__ import annotations

from collections import ChainMap
from collections.abc import MutableMapping
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import time

from . import world_identity
from .mmo_server import vaults


_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS schema_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS players (
        name TEXT PRIMARY KEY,
        profile_json TEXT NOT NULL,
        updated_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS weekly_claims (
        player_key TEXT NOT NULL,
        week TEXT NOT NULL,
        slot TEXT NOT NULL,
        confirmed INTEGER NOT NULL DEFAULT 0 CHECK (confirmed IN (0, 1)),
        PRIMARY KEY (player_key, week, slot)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS weekly_pending ON weekly_claims (confirmed) WHERE confirmed = 0
    """,
    """
    CREATE TABLE IF NOT EXISTS weekly_first_progress (
        id TEXT PRIMARY KEY,
        player_key TEXT NOT NULL,
        week TEXT NOT NULL,
        slots TEXT NOT NULL,
        record TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS player_vaults (
        name TEXT PRIMARY KEY,
        owner_token TEXT NOT NULL DEFAULT '',
        vault_b64 TEXT NOT NULL DEFAULT '',
        connection_name TEXT NOT NULL DEFAULT '',
        updated_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS vendor_rollback (
        name TEXT PRIMARY KEY COLLATE NOCASE,
        operation TEXT UNIQUE NOT NULL,
        kind TEXT NOT NULL,
        reference TEXT NOT NULL,
        digest TEXT NOT NULL,
        exited INTEGER NOT NULL DEFAULT 0
    )
    """,
    # Any later vault write voids the proof, even if identical bytes are restored.
    # REPLACE fires INSERT but may skip DELETE with default connection settings.
    """
    CREATE TRIGGER IF NOT EXISTS vendor_vault_insert AFTER INSERT ON player_vaults
    BEGIN DELETE FROM vendor_rollback WHERE name = NEW.name; END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS vendor_vault_update AFTER UPDATE ON player_vaults
    BEGIN DELETE FROM vendor_rollback WHERE name = OLD.name OR name = NEW.name; END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS vendor_vault_delete AFTER DELETE ON player_vaults
    BEGIN DELETE FROM vendor_rollback WHERE name = OLD.name; END
    """,
    """
    CREATE TABLE IF NOT EXISTS conquest_territories (
        zone_id TEXT PRIMARY KEY,
        state_json TEXT NOT NULL,
        updated_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS conquest_meta (
        key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS guilds (
        tag TEXT PRIMARY KEY,
        state_json TEXT NOT NULL,
        updated_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS guild_invites (
        player_lower TEXT PRIMARY KEY,
        guild_tag TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS crafting_players (
        player_lower TEXT PRIMARY KEY,
        state_json TEXT NOT NULL,
        updated_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS crafting_meta (
        key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS vendor_listings (
        listing_id TEXT PRIMARY KEY,
        state_json TEXT NOT NULL,
        updated_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS vendor_meta (
        key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ops_groups (
        ops_id INTEGER PRIMARY KEY,
        state_json TEXT NOT NULL,
        updated_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ops_invites (
        player_lower TEXT PRIMARY KEY,
        ops_id INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ops_meta (
        key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL
    )
    """,
)

_COMPACT_SEPARATORS = (',', ':')


def _safe_int(val, default: int = 0) -> int:
    if isinstance(val, bool) or val is None:
        return int(default)
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val) if math.isfinite(val) else int(default)
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return int(default)
        try:
            f = float(s)
            return int(f) if math.isfinite(f) else int(default)
        except (TypeError, ValueError, OverflowError):
            return int(default)
    try:
        return int(val)
    except (TypeError, ValueError, OverflowError):
        return int(default)


def _parse_ops_int(val) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val) if math.isfinite(val) and val.is_integer() else None
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        try:
            f = float(s)
        except (TypeError, ValueError, OverflowError):
            return None
        return int(f) if math.isfinite(f) and f.is_integer() else None
    try:
        return int(val)
    except (TypeError, ValueError, OverflowError):
        return None


def _json_dumps_compact(obj) -> str:
    return json.dumps(obj, separators=_COMPACT_SEPARATORS, ensure_ascii=True, allow_nan=False)


def _enable_wal(conn):
    """A competing first opener can make journal_mode return SQLITE_BUSY immediately."""
    deadline = time.monotonic() + 5
    while True:
        try:
            mode = conn.execute('PRAGMA journal_mode=WAL').fetchone()
        except sqlite3.OperationalError as exc:
            if getattr(exc, 'sqlite_errorcode', None) != sqlite3.SQLITE_BUSY or time.monotonic() >= deadline:
                raise
            time.sleep(0.025)
        else:
            if not mode or mode[0] != 'wal':
                raise sqlite3.OperationalError('Could not enable cluster database journal')
            return


def _bound_vault(conn, name):
    row = conn.execute('SELECT connection_name FROM player_vaults WHERE name = ?', (name,)).fetchone()
    return row[0] if row else ''


def _vault_digest(owner_token: str, vault_b64: str) -> str:
    h = hashlib.sha256()
    h.update(str(owner_token or '').encode('utf-8'))
    h.update(b'\x00')
    h.update(str(vault_b64 or '').encode('utf-8'))
    return h.hexdigest()


def _read_json_file(path: Path):
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def profile_payload(record: dict) -> str:
    return _json_dumps_compact({k: v for k, v in record.items()
                                if k not in ('vault_b64', 'vault_connection')})


def profile_version(payload: str) -> bytes:
    """Track a daemon's last observed hot row without keeping another copy of it."""
    return hashlib.sha256(payload.encode('utf-8')).digest()


_transactions = threading.local()


def transaction_held(lock):
    """A sibling store can share the same non-reentrant lock on this thread."""
    return any(lock is held for held in getattr(_transactions, 'locks', ()))


class UnreadableMarket(ValueError):
    """A partial market snapshot must never replace the authoritative ledger."""


class ClusterStore:
    """Thread-safe transactional SQLite WAL store shared across MMO cluster shards and managers."""

    def __init__(self, state_dir, *, lock=None, keep_open: bool = True):
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.state_dir / 'cluster.db'
        self._world_id = world_identity.preflight(self.db_path)
        self._db_identity = self.db_path.stat() if self.db_path.is_file() else None
        self.lock = lock if lock is not None else threading.RLock()
        self.keep_open = bool(keep_open)
        self._conn: sqlite3.Connection | None = None
        self._tx_conn: sqlite3.Connection | None = None
        self._tx_depth: int = 0
        self._schema_ready: bool = False
        # Sticky for this coordinator lifetime. Never resume a conflicting
        # group on another area while an operator is reviewing its records.
        self.paused_parties: set[int] = set()
        self._wal_configured: bool = False
        self._vault_hashes: MutableMapping[str, str] = {}
        self.hot_player_writes: int = 0
        self.vault_blob_writes: int = 0
        self.vendor_listing_row_writes: int = 0
        self.migrated_domains: list[str] = []
        with self.lock:
            try:
                self._ensure_schema_unlocked()
                self.migrate_legacy_json_if_needed_unlocked()
            except BaseException:
                if self._conn is not None:
                    self._conn.close()
                    self._conn = None
                raise

    def _configure_connection(self, conn: sqlite3.Connection, *, init_wal: bool = False) -> None:
        conn.execute('PRAGMA busy_timeout=5000')
        if init_wal or not self._wal_configured:
            _enable_wal(conn)
            self._wal_configured = True
        conn.execute('PRAGMA synchronous=NORMAL')
        conn.execute('PRAGMA foreign_keys=ON')

    def require_database(self) -> None:
        """An initialized store must never bootstrap another world during recovery."""
        if self._db_identity is None:
            return
        try:
            if os.path.samestat(self._db_identity, self.db_path.stat()):
                return
        except OSError:
            pass
        raise sqlite3.OperationalError('Cluster database missing or replaced') from None

    def _open_new_connection(self, *, init_wal: bool = False) -> sqlite3.Connection:
        mode = 'rwc' if self._db_identity is None and self._world_id is None else 'rw'
        conn = sqlite3.connect(
            self.db_path.absolute().as_uri() + '?mode=' + mode,
            uri=True,
            timeout=15.0,
            isolation_level=None,
            check_same_thread=False,
        )
        try:
            if self._db_identity is None:
                self._db_identity = self.db_path.stat()
            else:
                self.require_database()
            if not self._schema_ready and self._world_id is not None:
                world_identity.verify(conn, self._world_id)
            self._configure_connection(conn, init_wal=init_wal)
            return conn
        except BaseException:
            conn.close()
            raise

    @contextlib.contextmanager
    def _use_conn_unlocked(self):
        self.require_database()
        if self._tx_conn is not None:
            yield self._tx_conn
            return
        if self.keep_open:
            if self._conn is None:
                self._conn = self._open_new_connection(init_wal=not self._wal_configured)
            yield self._conn
            return
        conn = self._open_new_connection(init_wal=not self._wal_configured)
        try:
            yield conn
        finally:
            try:
                conn.close()
            except Exception:
                pass

    @contextlib.contextmanager
    def transaction_unlocked(self):
        """Publish changed vault digests only after SQLite commits this level."""
        parent = self._vault_hashes
        changes = {}
        self._vault_hashes = ChainMap(changes, parent)
        try:
            with self._sql_transaction_unlocked() as conn:
                yield conn
            parent.update(changes)
        finally:
            self._vault_hashes = parent

    @contextlib.contextmanager
    def _sql_transaction_unlocked(self):
        """Use BEGIN IMMEDIATE and nested savepoints under the same store lock."""
        self._ensure_schema_unlocked()
        if self._tx_conn is not None:
            self.require_database()
            self._tx_depth += 1
            sp_name = f'sp_{self._tx_depth}'
            self._tx_conn.execute(f'SAVEPOINT {sp_name}')
            try:
                yield self._tx_conn
                self.require_database()
                self._tx_conn.execute(f'RELEASE SAVEPOINT {sp_name}')
            except BaseException:
                self._tx_conn.execute(f'ROLLBACK TO SAVEPOINT {sp_name}')
                self._tx_conn.execute(f'RELEASE SAVEPOINT {sp_name}')
                raise
            finally:
                self._tx_depth -= 1
            return

        with self._use_conn_unlocked() as conn:
            conn.execute('BEGIN IMMEDIATE')
            self._tx_conn = conn
            previous = getattr(_transactions, 'locks', ())
            _transactions.locks = (*previous, self.lock)
            self._tx_depth = 0
            try:
                yield conn
                self.require_database()
                conn.execute('COMMIT')
            except BaseException:
                if conn.in_transaction:
                    conn.execute('ROLLBACK')
                raise
            finally:
                _transactions.locks = previous
                self._tx_conn = None
                self._tx_depth = 0

    @contextlib.contextmanager
    def transaction(self):
        with self.lock:
            with self.transaction_unlocked() as conn:
                yield conn

    def _ensure_schema_unlocked(self) -> None:
        if self._schema_ready:
            return
        with self._use_conn_unlocked() as conn:
            conn.execute('BEGIN IMMEDIATE')
            try:
                for stmt in _SCHEMA_STATEMENTS:
                    conn.execute(stmt)
                columns = {row[1] for row in conn.execute('PRAGMA table_info(player_vaults)')}
                if 'connection_name' not in columns:
                    conn.execute("ALTER TABLE player_vaults ADD COLUMN connection_name TEXT NOT NULL DEFAULT ''")
                conn.execute(
                    "INSERT OR IGNORE INTO schema_meta (key, value) VALUES ('schema_version', '1')"
                )
                identity = world_identity.establish(conn, self._world_id)
                conn.execute('COMMIT')
            except Exception:
                try:
                    conn.execute('ROLLBACK')
                except Exception:
                    pass
                raise
            self.require_database()
            if self._world_id is None:
                # A later cold start must be able to recognize the base without its WAL.
                world_identity.checkpoint_initial(conn, self.db_path, identity)
                world_identity.verify_disk(self.db_path, identity, base_only=True)
            world_identity.publish(self.db_path, identity)
            self._world_id = identity
        self._schema_ready = True

    def set_keep_open(self, keep_open: bool) -> None:
        with self.lock:
            self.keep_open = bool(keep_open)
            if not self.keep_open and self._conn is not None and self._tx_conn is None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None

    def close(self) -> None:
        with self.lock:
            if self._conn is not None:
                try:
                    self.require_database()
                    self._conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                except Exception:
                    pass
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None

    def __enter__(self) -> ClusterStore:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Legacy JSON -> SQLite WAL one-time migration
    # ------------------------------------------------------------------

    def _meta_flag_unlocked(self, conn: sqlite3.Connection, key: str) -> str:
        row = conn.execute('SELECT value FROM schema_meta WHERE key = ?', (key,)).fetchone()
        return str(row[0]) if row else ''

    def _set_meta_flag_unlocked(self, conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute(
            'INSERT OR REPLACE INTO schema_meta (key, value) VALUES (?, ?)',
            (key, str(value)),
        )

    def _archive_legacy_files(self, names: tuple[str, ...]) -> None:
        backup_dir = self.state_dir / 'legacy-json-backup'
        for fname in names:
            src = self.state_dir / fname
            if src.is_file():
                try:
                    backup_dir.mkdir(parents=True, exist_ok=True)
                    dst = backup_dir / fname
                    if not dst.exists():
                        shutil.copy2(src, dst)
                except OSError:
                    pass

    def migrate_legacy_json_if_needed_unlocked(self) -> list[str]:
        """Losslessly import any pre-existing legacy `*.json` files into `cluster.db` once per domain."""
        migrated_now: list[str] = []
        now_ts = time.time()

        with self.transaction_unlocked() as conn:
            # 1. players.json / players.json.bak
            if self._meta_flag_unlocked(conn, 'legacy_players_migrated') != '1':
                count_existing = int(conn.execute('SELECT COUNT(*) FROM players').fetchone()[0])
                p_path = self.state_dir / 'players.json'
                p_bak = self.state_dir / 'players.json.bak'
                p_data = _read_json_file(p_path)
                if p_data is None:
                    p_data = _read_json_file(p_bak)
                if count_existing == 0 and isinstance(p_data, dict):
                    valid_items = [(str(k), v) for k, v in p_data.items() if str(k).strip() and isinstance(v, dict)]
                    for pname, prec in valid_items:
                        tok = str(prec.get('owner_token') or '').strip()
                        b64 = str(prec.get('vault_b64') or '').strip()
                        key = prec.get('vault_connection') or ''
                        profile = {k: v for k, v in prec.items() if k not in ('vault_b64', 'vault_connection')}
                        conn.execute(
                            'INSERT OR REPLACE INTO players (name, profile_json, updated_at) VALUES (?, ?, ?)',
                            (pname, _json_dumps_compact(profile), now_ts),
                        )
                        if b64 or (tok and tok != '0'):
                            conn.execute(
                                'INSERT OR REPLACE INTO player_vaults '
                                '(name, owner_token, vault_b64, updated_at, connection_name) VALUES (?, ?, ?, ?, ?)',
                                (pname, tok, b64, now_ts, key),
                            )
                            self._vault_hashes[pname] = _vault_digest(tok, b64)
                    self._set_meta_flag_unlocked(conn, 'legacy_players_migrated', '1')
                    migrated_now.append('players')
                elif not p_path.is_file() and not p_bak.is_file():
                    self._set_meta_flag_unlocked(conn, 'legacy_players_migrated', '1')

            # 2. conquest.json / conquest.json.bak
            if self._meta_flag_unlocked(conn, 'legacy_conquest_migrated') != '1':
                count_c = int(conn.execute('SELECT COUNT(*) FROM conquest_territories').fetchone()[0])
                c_path = self.state_dir / 'conquest.json'
                c_bak = self.state_dir / 'conquest.json.bak'
                c_data = _read_json_file(c_path)
                if c_data is None or not isinstance(c_data.get('territories'), dict):
                    c_data = _read_json_file(c_bak)
                if count_c == 0 and isinstance(c_data, dict) and isinstance(c_data.get('territories'), dict):
                    self._write_conquest_conn(conn, c_data, now_ts)
                    self._set_meta_flag_unlocked(conn, 'legacy_conquest_migrated', '1')
                    migrated_now.append('conquest')
                elif not c_path.is_file() and not c_bak.is_file():
                    self._set_meta_flag_unlocked(conn, 'legacy_conquest_migrated', '1')

            # 3. guilds.json + guild_invites.json
            if self._meta_flag_unlocked(conn, 'legacy_guilds_migrated') != '1':
                count_g = int(conn.execute('SELECT COUNT(*) FROM guilds').fetchone()[0])
                g_path = self.state_dir / 'guilds.json'
                i_path = self.state_dir / 'guild_invites.json'
                g_data = _read_json_file(g_path)
                i_data = _read_json_file(i_path)
                if count_g == 0 and (isinstance(g_data, dict) or isinstance(i_data, dict)):
                    self._write_guilds_conn(
                        conn,
                        {k: v for k, v in (g_data or {}).items() if isinstance(v, dict)},
                        {str(k).lower(): str(v).upper() for k, v in (i_data or {}).items() if isinstance(v, str)},
                        now_ts,
                    )
                    self._set_meta_flag_unlocked(conn, 'legacy_guilds_migrated', '1')
                    migrated_now.append('guilds')
                elif not g_path.is_file() and not i_path.is_file():
                    self._set_meta_flag_unlocked(conn, 'legacy_guilds_migrated', '1')

            # 4. crafting.json
            if self._meta_flag_unlocked(conn, 'legacy_crafting_migrated') != '1':
                count_cr = int(conn.execute('SELECT COUNT(*) FROM crafting_players').fetchone()[0])
                cr_path = self.state_dir / 'crafting.json'
                cr_data = _read_json_file(cr_path)
                if count_cr == 0 and isinstance(cr_data, dict):
                    self._write_crafting_conn(conn, cr_data, now_ts)
                    self._set_meta_flag_unlocked(conn, 'legacy_crafting_migrated', '1')
                    migrated_now.append('crafting')
                elif not cr_path.is_file():
                    self._set_meta_flag_unlocked(conn, 'legacy_crafting_migrated', '1')

            # 5. vendors.json
            if self._meta_flag_unlocked(conn, 'legacy_vendors_migrated') != '1':
                count_v = int(conn.execute('SELECT COUNT(*) FROM vendor_listings').fetchone()[0])
                v_path = self.state_dir / 'vendors.json'
                v_data = _read_json_file(v_path)
                if count_v == 0 and isinstance(v_data, dict):
                    self._write_vendors_conn(conn, v_data, now_ts)
                    self._set_meta_flag_unlocked(conn, 'legacy_vendors_migrated', '1')
                    migrated_now.append('vendors')
                elif not v_path.is_file():
                    self._set_meta_flag_unlocked(conn, 'legacy_vendors_migrated', '1')

            # 6. ops_groups.json
            if self._meta_flag_unlocked(conn, 'legacy_ops_groups_migrated') != '1':
                count_o = int(conn.execute('SELECT COUNT(*) FROM ops_groups').fetchone()[0])
                o_path = self.state_dir / 'ops_groups.json'
                o_data = _read_json_file(o_path)
                if count_o == 0 and isinstance(o_data, dict):
                    raw_groups = o_data.get('groups')
                    groups: dict[int, dict] = {}
                    if isinstance(raw_groups, dict):
                        for k, v in raw_groups.items():
                            gid = _parse_ops_int(k)
                            if gid is not None and isinstance(v, dict):
                                groups[gid] = v
                    raw_invites = o_data.get('invites')
                    invites: dict[str, int] = {}
                    if isinstance(raw_invites, dict):
                        for k, v in raw_invites.items():
                            clean_k = str(k).strip().lower()
                            oid_v = _parse_ops_int(v)
                            if clean_k and oid_v is not None and oid_v > 0:
                                invites[clean_k] = oid_v
                    next_raw = _safe_int(o_data.get('next_ops_id'), default=0)
                    next_oid = max(1, next_raw or (max(groups.keys(), default=0) + 1))
                    self._write_ops_groups_conn(conn, groups, invites, next_oid, now_ts)
                    self._set_meta_flag_unlocked(conn, 'legacy_ops_groups_migrated', '1')
                    migrated_now.append('ops_groups')
                elif not o_path.is_file():
                    self._set_meta_flag_unlocked(conn, 'legacy_ops_groups_migrated', '1')

        if migrated_now:
            archive_map = {
                'players': ('players.json', 'players.json.bak'),
                'conquest': ('conquest.json', 'conquest.json.bak'),
                'guilds': ('guilds.json', 'guild_invites.json'),
                'crafting': ('crafting.json',),
                'vendors': ('vendors.json',),
                'ops_groups': ('ops_groups.json',),
            }
            for dom in migrated_now:
                self._archive_legacy_files(archive_map.get(dom, ()))
                if dom not in self.migrated_domains:
                    self.migrated_domains.append(dom)
        return migrated_now

    # ------------------------------------------------------------------
    # Players & Vault Blob Separation
    # ------------------------------------------------------------------

    def load_all_players_unlocked(self, *, include_vaults: bool = True, versions=None) -> dict[str, dict]:
        self._ensure_schema_unlocked()
        out: dict[str, dict] = {}
        with self._use_conn_unlocked() as conn:
            for name, pjson in conn.execute('SELECT name, profile_json FROM players'):
                try:
                    rec = json.loads(pjson)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                rec.setdefault('name', name)
                rec.setdefault('vault_b64', '')
                out[name] = rec
                if versions is not None:
                    versions[name] = profile_version(pjson)
            if include_vaults:
                for name, tok, b64, key in conn.execute(
                        'SELECT name, owner_token, vault_b64, connection_name FROM player_vaults'):
                    digest = _vault_digest(tok, b64)
                    self._vault_hashes[name] = digest
                    rec = out.get(name)
                    if isinstance(rec, dict):
                        rec.update(owner_token=tok, vault_b64=b64)
                        if key:
                            rec['vault_connection'] = key
        return out

    def load_all_players(self, *, include_vaults: bool = True, versions=None) -> dict[str, dict]:
        with self.lock:
            return self.load_all_players_unlocked(include_vaults=include_vaults, versions=versions)

    def load_player_unlocked(self, name: str, *, include_vault: bool = False, versions=None) -> dict | None:
        self._ensure_schema_unlocked()
        pname = str(name or '').strip()
        if not pname:
            return None
        with self._use_conn_unlocked() as conn:
            row = conn.execute('SELECT profile_json FROM players WHERE name = ?', (pname,)).fetchone()
            if not row:
                return None
            try:
                rec = json.loads(row[0])
            except ValueError:
                return None
            if not isinstance(rec, dict):
                return None
            rec.setdefault('name', pname)
            rec.setdefault('vault_b64', '')
            if versions is not None:
                versions[pname] = profile_version(row[0])
            if include_vault:
                row = self._read_vault(conn, pname)
                if row:
                    key, tok, b64 = row
                    rec.update(owner_token=tok, vault_b64=b64)
                    if key:
                        rec['vault_connection'] = key
            return rec

    def load_player(self, name: str, *, include_vault: bool = False, versions=None) -> dict | None:
        with self.lock:
            return self.load_player_unlocked(name, include_vault=include_vault, versions=versions)

    def load_vault_record_unlocked(self, name: str) -> tuple[str, str, str]:
        self._ensure_schema_unlocked()
        pname = str(name or '').strip()
        if not pname:
            return '', '', ''
        with self._use_conn_unlocked() as conn:
            row = self._read_vault(conn, pname)
            return (row[0] or pname, row[1], row[2]) if row else ('', '', '')

    def _read_vault(self, conn, pname):
        row = conn.execute(
            'SELECT connection_name, owner_token, vault_b64 FROM player_vaults WHERE name = ?',
            (pname,),
        ).fetchone()
        if row:
            self._vault_hashes[pname] = _vault_digest(row[1], row[2])
        return row

    def load_vault_record(self, name: str) -> tuple[str, str, str]:
        with self.lock:
            return self.load_vault_record_unlocked(name)

    def load_player_vault_unlocked(self, name: str) -> tuple[str, str]:
        return self.load_vault_record_unlocked(name)[1:]

    def load_player_vault(self, name: str) -> tuple[str, str]:
        with self.lock:
            return self.load_player_vault_unlocked(name)

    def save_players_unlocked(self, records: dict[str, dict], *, write_vaults: bool = False, versions=None) -> int:
        if not records:
            return 0
        now_ts = time.time()
        written = 0
        observed = {}
        with self.transaction_unlocked() as conn:
            if write_vaults:
                vaults.validate_writes(conn, records)
            for pname, prec in records.items():
                if not pname or not isinstance(prec, dict):
                    continue
                payload = profile_payload(prec)
                conn.execute(
                    """
                    INSERT INTO players (name, profile_json, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(name) DO UPDATE SET
                        profile_json = excluded.profile_json,
                        updated_at = excluded.updated_at
                    """,
                    (pname, payload, now_ts),
                )
                if versions is not None:
                    observed[pname] = profile_version(payload)
                self.hot_player_writes += 1
                written += 1

                tok = str(prec.get('owner_token') or '').strip()
                b64 = str(prec.get('vault_b64') or '').strip()
                if b64 or (write_vaults and tok and tok != '0'):
                    digest = _vault_digest(tok, b64)
                    if write_vaults or self._vault_hashes.get(pname) != digest:
                        key = prec.get('vault_connection') or ''
                        # An ordinary profile flush has no live proof of vault ownership.
                        if not write_vaults and (key or _bound_vault(conn, pname)):
                            continue
                        conn.execute(
                            """
                            INSERT INTO player_vaults (name, owner_token, vault_b64, updated_at, connection_name)
                            VALUES (?, ?, ?, ?, ?)
                            ON CONFLICT(name) DO UPDATE SET
                                owner_token = excluded.owner_token,
                                connection_name = excluded.connection_name,
                                vault_b64 = excluded.vault_b64,
                                updated_at = excluded.updated_at
                            """,
                            (pname, tok, b64, now_ts, key),
                        )
                        self._vault_hashes[pname] = digest
                        self.vault_blob_writes += 1
            self._set_meta_flag_unlocked(conn, 'legacy_players_migrated', '1')
        if versions is not None:
            versions.update(observed)
        return written

    def save_players(self, records: dict[str, dict], *, write_vaults: bool = False, versions=None) -> int:
        with self.lock:
            return self.save_players_unlocked(records, write_vaults=write_vaults, versions=versions)

    def save_player_vault_unlocked(self, name: str, owner_token: str, vault_b64: str) -> None:
        pname = str(name or '').strip()
        if not pname:
            return
        tok = str(owner_token or '').strip()
        b64 = str(vault_b64 or '').strip()
        digest = _vault_digest(tok, b64)
        now_ts = time.time()
        with self.transaction_unlocked() as conn:
            if _bound_vault(conn, pname) not in ('', pname):
                raise ValueError('Character requires a connection-bound vault export')
            conn.execute(
                """
                INSERT INTO player_vaults (name, owner_token, vault_b64, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    owner_token = excluded.owner_token,
                    vault_b64 = excluded.vault_b64,
                    updated_at = excluded.updated_at
                """,
                (pname, tok, b64, now_ts),
            )
            self._vault_hashes[pname] = digest
            self.vault_blob_writes += 1

    def save_player_vault(self, name: str, owner_token: str, vault_b64: str) -> None:
        with self.lock:
            self.save_player_vault_unlocked(name, owner_token, vault_b64)

    # ------------------------------------------------------------------
    # Conquest
    # ------------------------------------------------------------------

    @staticmethod
    def _write_conquest_conn(conn: sqlite3.Connection, state: dict, now_ts: float) -> None:
        terrs = state.get('territories') or {}
        conn.execute('DELETE FROM conquest_territories')
        for zid, trec in terrs.items():
            if not isinstance(trec, dict):
                continue
            conn.execute(
                'INSERT INTO conquest_territories (zone_id, state_json, updated_at) VALUES (?, ?, ?)',
                (str(zid), _json_dumps_compact(trec), now_ts),
            )
        meta = {
            'version': state.get('version', 1),
            'galaxy_mode': state.get('galaxy_mode', 'k1'),
            'save_seq': state.get('save_seq', 0),
            'cooldowns': state.get('cooldowns') or {},
            'rally_cooldowns': state.get('rally_cooldowns') or {},
            'history': state.get('history') or [],
        }
        for k, v in meta.items():
            conn.execute(
                'INSERT OR REPLACE INTO conquest_meta (key, value_json) VALUES (?, ?)',
                (k, _json_dumps_compact(v)),
            )

    def conquest_save_seq_unlocked(self) -> int:
        self._ensure_schema_unlocked()
        with self._use_conn_unlocked() as conn:
            row = conn.execute("SELECT value_json FROM conquest_meta WHERE key = 'save_seq'").fetchone()
            if not row:
                return 0
            try:
                return max(0, _safe_int(json.loads(row[0]), default=0))
            except (ValueError, TypeError):
                return 0

    def load_conquest_unlocked(self) -> dict | None:
        self._ensure_schema_unlocked()
        with self._use_conn_unlocked() as conn:
            terr_rows = conn.execute('SELECT zone_id, state_json FROM conquest_territories').fetchall()
            meta_rows = conn.execute('SELECT key, value_json FROM conquest_meta').fetchall()
            if not terr_rows and not meta_rows:
                return None
            out: dict = {'territories': {}}
            for zid, sjson in terr_rows:
                try:
                    trec = json.loads(sjson)
                except ValueError:
                    trec = None
                if isinstance(trec, dict):
                    out['territories'][zid] = trec
            for k, vjson in meta_rows:
                try:
                    out[k] = json.loads(vjson)
                except ValueError:
                    pass
            return out

    def load_conquest(self) -> dict | None:
        with self.lock:
            return self.load_conquest_unlocked()

    def save_conquest_unlocked(self, state: dict) -> None:
        now_ts = time.time()
        with self.transaction_unlocked() as conn:
            self._write_conquest_conn(conn, state, now_ts)
            self._set_meta_flag_unlocked(conn, 'legacy_conquest_migrated', '1')

    def save_conquest(self, state: dict) -> None:
        with self.lock:
            self.save_conquest_unlocked(state)

    # ------------------------------------------------------------------
    # Guilds & Invites
    # ------------------------------------------------------------------

    @staticmethod
    def _write_guilds_conn(conn: sqlite3.Connection, guilds: dict, invites: dict, now_ts: float) -> None:
        conn.execute('DELETE FROM guilds')
        for tag, grec in (guilds or {}).items():
            if not isinstance(grec, dict):
                continue
            conn.execute(
                'INSERT INTO guilds (tag, state_json, updated_at) VALUES (?, ?, ?)',
                (str(tag), _json_dumps_compact(grec), now_ts),
            )
        conn.execute('DELETE FROM guild_invites')
        for plower, tag in (invites or {}).items():
            if isinstance(tag, str) and tag:
                conn.execute(
                    'INSERT INTO guild_invites (player_lower, guild_tag) VALUES (?, ?)',
                    (str(plower).lower(), str(tag).upper()),
                )

    def load_guilds_unlocked(self) -> tuple[dict[str, dict], dict[str, str]]:
        self._ensure_schema_unlocked()
        guilds: dict[str, dict] = {}
        invites: dict[str, str] = {}
        with self._use_conn_unlocked() as conn:
            for tag, sjson in conn.execute('SELECT tag, state_json FROM guilds'):
                try:
                    grec = json.loads(sjson)
                except ValueError:
                    grec = None
                if isinstance(grec, dict):
                    guilds[tag] = grec
            for plower, tag in conn.execute('SELECT player_lower, guild_tag FROM guild_invites'):
                invites[str(plower).lower()] = str(tag).upper()
        return guilds, invites

    def load_guilds(self) -> tuple[dict[str, dict], dict[str, str]]:
        with self.lock:
            return self.load_guilds_unlocked()

    def save_guilds_unlocked(self, guilds: dict[str, dict], invites: dict[str, str]) -> None:
        now_ts = time.time()
        with self.transaction_unlocked() as conn:
            self._write_guilds_conn(conn, guilds, invites, now_ts)
            self._set_meta_flag_unlocked(conn, 'legacy_guilds_migrated', '1')

    def save_guilds(self, guilds: dict[str, dict], invites: dict[str, str]) -> None:
        with self.lock:
            self.save_guilds_unlocked(guilds, invites)

    # ------------------------------------------------------------------
    # Crafting
    # ------------------------------------------------------------------

    @staticmethod
    def _write_crafting_conn(conn: sqlite3.Connection, state: dict, now_ts: float) -> None:
        players = state.get('players') or {}
        conn.execute('DELETE FROM crafting_players')
        for plower, rec in players.items():
            if not isinstance(rec, dict):
                continue
            conn.execute(
                'INSERT INTO crafting_players (player_lower, state_json, updated_at) VALUES (?, ?, ?)',
                (str(plower).lower(), _json_dumps_compact(rec), now_ts),
            )
        meta_keys = (
            'version', 'server_seed', 'next_sub_id', 'next_craft_id', 'next_order_id', 'next_harvester_id',
            'crafted_ledger', 'work_orders', 'pending_deliveries', 'pending_payouts',
            'harvesters', 'harvester_vault',
        )
        for k in meta_keys:
            if k in state:
                conn.execute(
                    'INSERT OR REPLACE INTO crafting_meta (key, value_json) VALUES (?, ?)',
                    (k, _json_dumps_compact(state[k])),
                )

    def read_locker_unlocked(self, key: str) -> dict | None:
        # Never replace a malformed crafting row with an empty locker.
        if self._tx_conn is None:
            raise RuntimeError('Locker reads require a transaction')
        row = self._tx_conn.execute(
            'SELECT state_json FROM crafting_players WHERE player_lower=?', (key,)).fetchone()
        if row is None:
            return None
        record = json.loads(row[0])
        if not isinstance(record, dict):
            raise ValueError('Unreadable crafting record')
        return record

    def write_locker_unlocked(self, key: str, record: dict) -> None:
        if self._tx_conn is None:
            raise RuntimeError('Locker writes require a transaction')
        self._tx_conn.execute(
            'INSERT INTO crafting_players (player_lower, state_json, updated_at) VALUES (?, ?, ?) '
            'ON CONFLICT(player_lower) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at',
            (key, _json_dumps_compact(record), time.time()))

    def load_crafting_unlocked(self) -> dict | None:
        self._ensure_schema_unlocked()
        with self._use_conn_unlocked() as conn:
            prows = conn.execute('SELECT player_lower, state_json FROM crafting_players').fetchall()
            mrows = conn.execute('SELECT key, value_json FROM crafting_meta').fetchall()
            if not prows and not mrows:
                return None
            out: dict = {'players': {}}
            for plower, sjson in prows:
                try:
                    rec = json.loads(sjson)
                except ValueError:
                    rec = None
                if isinstance(rec, dict):
                    out['players'][plower] = rec
            for k, vjson in mrows:
                try:
                    out[k] = json.loads(vjson)
                except ValueError:
                    pass
            return out

    def load_crafting(self) -> dict | None:
        with self.lock:
            return self.load_crafting_unlocked()

    def save_crafting_unlocked(self, state: dict) -> None:
        now_ts = time.time()
        with self.transaction_unlocked() as conn:
            self._write_crafting_conn(conn, state, now_ts)
            self._set_meta_flag_unlocked(conn, 'legacy_crafting_migrated', '1')

    def save_crafting(self, state: dict) -> None:
        with self.lock:
            self.save_crafting_unlocked(state)

    # ------------------------------------------------------------------
    # Vendors
    # ------------------------------------------------------------------

    def _write_vendors_conn(self, conn: sqlite3.Connection, state: dict, now_ts: float) -> int:
        listings = state.get('listings') or {}
        desired: dict[str, str] = {}
        for lid, lrec in listings.items():
            if not isinstance(lrec, dict):
                continue
            desired[str(lid)] = _json_dumps_compact(lrec)

        existing = {
            str(lid): sjson
            for lid, sjson in conn.execute('SELECT listing_id, state_json FROM vendor_listings').fetchall()
        }
        to_delete = [lid for lid in existing if lid not in desired]
        to_upsert = [(lid, payload) for lid, payload in desired.items() if existing.get(lid) != payload]

        for lid in to_delete:
            conn.execute('DELETE FROM vendor_listings WHERE listing_id = ?', (lid,))
        for lid, payload in to_upsert:
            conn.execute(
                'INSERT OR REPLACE INTO vendor_listings (listing_id, state_json, updated_at) VALUES (?, ?, ?)',
                (lid, payload, now_ts),
            )
        row_ops = len(to_delete) + len(to_upsert)
        self.vendor_listing_row_writes += row_ops
        meta_keys = (
            'version', 'next_listing_id', 'next_vendor_id',
            'shelves', 'player_vendors', 'npc_quota', 'payout_history',
        )
        for k in meta_keys:
            if k in state:
                conn.execute(
                    'INSERT OR REPLACE INTO vendor_meta (key, value_json) VALUES (?, ?)',
                    (k, _json_dumps_compact(state[k])),
                )
        return row_ops

    def load_vendors_unlocked(self, *, strict=False) -> dict | None:
        self._ensure_schema_unlocked()
        with self._use_conn_unlocked() as conn:
            lrows = conn.execute('SELECT listing_id, state_json FROM vendor_listings').fetchall()
            mrows = conn.execute('SELECT key, value_json FROM vendor_meta').fetchall()
            if not lrows and not mrows:
                return None
            out: dict = {'listings': {}}
            for lid, sjson in lrows:
                try:
                    rec = json.loads(sjson)
                except ValueError:
                    rec = None
                if isinstance(rec, dict):
                    out['listings'][lid] = rec
                elif strict:
                    raise UnreadableMarket('Unreadable vendor listing')
            for k, vjson in mrows:
                if strict and k == 'listings':
                    raise UnreadableMarket('Conflicting vendor listing storage')
                try:
                    out[k] = json.loads(vjson)
                except ValueError:
                    if strict:
                        raise UnreadableMarket('Unreadable vendor metadata') from None
            if strict:
                for key in ('shelves', 'player_vendors', 'npc_quota'):
                    if not isinstance(out.get(key, {}), dict):
                        raise UnreadableMarket('Invalid vendor ledger')
                if not isinstance(out.get('payout_history', []), list):
                    raise UnreadableMarket('Invalid payout history')
                for key in ('version', 'next_listing_id', 'next_vendor_id'):
                    if type(out.get(key, 1)) is not int or out.get(key, 1) < 1:
                        raise UnreadableMarket('Invalid vendor sequence')
            return out

    def load_vendors(self, *, strict=False) -> dict | None:
        with self.lock:
            return self.load_vendors_unlocked(strict=strict)

    def save_vendor_recovery_unlocked(self, state: dict, kind: str, reference: str) -> None:
        """Only change the proven reservation. Never prune other rows during recovery."""
        with self.transaction_unlocked() as conn:
            if kind == 'purchase':
                payload = _json_dumps_compact(state['listings'][reference])
                result = conn.execute(
                    'UPDATE vendor_listings SET state_json=?, updated_at=? WHERE listing_id=?',
                    (payload, time.time(), reference))
            else:
                key = {'stall': 'player_vendors', 'shelf': 'shelves'}[kind]
                result = conn.execute('UPDATE vendor_meta SET value_json=? WHERE key=?',
                                      (_json_dumps_compact(state[key]), key))
            if result.rowcount != 1:
                raise ValueError('Missing vendor recovery record')

    def save_vendors_unlocked(self, state: dict) -> None:
        now_ts = time.time()
        with self.transaction_unlocked() as conn:
            # Full replacements also run during startup delivery recovery.
            # The targeted receipt repair deliberately has its own write path.
            self.load_vendors_unlocked(strict=True)
            self._write_vendors_conn(conn, state, now_ts)
            self._set_meta_flag_unlocked(conn, 'legacy_vendors_migrated', '1')

    def save_vendors(self, state: dict) -> None:
        with self.lock:
            self.save_vendors_unlocked(state)

    # ------------------------------------------------------------------
    # Ops Raid Groups
    # ------------------------------------------------------------------

    @staticmethod
    def _write_ops_groups_conn(
        conn: sqlite3.Connection,
        groups: dict[int, dict],
        invites: dict[str, int],
        next_ops_id: int,
        now_ts: float,
    ) -> None:
        conn.execute('DELETE FROM ops_groups')
        for oid, orec in (groups or {}).items():
            if not isinstance(orec, dict):
                continue
            oid_int = _parse_ops_int(oid)
            if oid_int is None:
                continue
            conn.execute(
                'INSERT INTO ops_groups (ops_id, state_json, updated_at) VALUES (?, ?, ?)',
                (oid_int, _json_dumps_compact(orec), now_ts),
            )
        conn.execute('DELETE FROM ops_invites')
        for pname, oid in (invites or {}).items():
            clean_p = str(pname or '').strip().lower()
            if not clean_p:
                continue
            oid_int = _parse_ops_int(oid)
            if oid_int is None:
                continue
            conn.execute(
                'INSERT OR REPLACE INTO ops_invites (player_lower, ops_id) VALUES (?, ?)',
                (clean_p, oid_int),
            )
        safe_next = max(1, _safe_int(next_ops_id, default=1))
        conn.execute(
            'INSERT OR REPLACE INTO ops_meta (key, value_json) VALUES (?, ?)',
            ('next_ops_id', _json_dumps_compact(safe_next)),
        )

    def load_ops_groups_unlocked(self) -> tuple[dict[int, dict], dict[str, int], int]:
        self._ensure_schema_unlocked()
        groups: dict[int, dict] = {}
        invites: dict[str, int] = {}
        next_ops_id = 1
        with self._use_conn_unlocked() as conn:
            for oid, sjson in conn.execute('SELECT ops_id, state_json FROM ops_groups'):
                try:
                    orec = json.loads(sjson)
                except ValueError:
                    orec = None
                oid_int = _parse_ops_int(oid)
                if isinstance(orec, dict) and oid_int is not None:
                    groups[oid_int] = orec
            for plower, oid in conn.execute('SELECT player_lower, ops_id FROM ops_invites'):
                oid_int = _parse_ops_int(oid)
                if oid_int is not None:
                    invites[str(plower).lower()] = oid_int
            row = conn.execute("SELECT value_json FROM ops_meta WHERE key = 'next_ops_id'").fetchone()
            if row:
                try:
                    next_ops_id = max(1, _safe_int(json.loads(row[0]), default=1))
                except (ValueError, TypeError):
                    next_ops_id = 1
        next_ops_id = max(next_ops_id, max(groups.keys(), default=0) + 1)
        return groups, invites, next_ops_id

    def load_ops_groups(self) -> tuple[dict[int, dict], dict[str, int], int]:
        with self.lock:
            return self.load_ops_groups_unlocked()

    def save_ops_groups_unlocked(
        self,
        groups: dict[int, dict],
        invites: dict[str, int],
        next_ops_id: int,
    ) -> None:
        now_ts = time.time()
        with self.transaction_unlocked() as conn:
            self._write_ops_groups_conn(conn, groups, invites, next_ops_id, now_ts)
            self._set_meta_flag_unlocked(conn, 'legacy_ops_groups_migrated', '1')

    def save_ops_groups(
        self,
        groups: dict[int, dict],
        invites: dict[str, int],
        next_ops_id: int,
    ) -> None:
        with self.lock:
            self.save_ops_groups_unlocked(groups, invites, next_ops_id)
