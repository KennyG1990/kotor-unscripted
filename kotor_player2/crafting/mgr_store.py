"""The crafting state file: loading, atomic saves, crafter records and id counters."""
from __future__ import annotations

from pathlib import Path
import json
import logging
import os
import threading
import weakref
from .. import cluster_store as store_mod
from ..crafting_storage import CraftingConflict


class CraftingStoreMixin:
    """The crafting state file: loading, atomic saves, crafter records and id counters."""

    def __init__(self, server_dir, *, server_seed: int = 42, lock=None, cluster_store=None):
        self.server_dir = Path(server_dir)
        self.server_seed = int(server_seed)
        self.lock = lock if lock is not None else threading.RLock()
        self.cluster_store = (
            cluster_store
            if cluster_store is not None
            else store_mod.ClusterStore(self.server_dir, lock=self.lock, keep_open=False)
        )
        self.data = self._empty_state(self.server_seed)
        self._revision = None
        self._paused = False
        self._daemon = None
        self.sessions: dict[str, dict] = {}
        self._load()

    def _transit_blocked(self, daemon, pname: str, service: str = 'crafting') -> tuple[bool, str] | None:
        from ..mmo_server import admission
        ref = getattr(self, '_daemon', None)
        d = daemon if daemon is not None else (ref() if isinstance(ref, weakref.ReferenceType) else ref)
        if d is not None and admission.service_blocked(d, pname):
            return False, f'{pname}: hyperspace transit in progress - {service} unavailable until arrival.'
        return None

    def _crafting_path(self) -> Path:
        return self.server_dir / 'crafting.json'

    @staticmethod
    def _empty_state(seed: int) -> dict:
        return {
            'version': 1,
            'server_seed': int(seed),
            'next_sub_id': 1,
            'next_craft_id': 1,
            'next_order_id': 1,
            'next_harvester_id': 1,
            'players': {},
            'crafted_ledger': {},
            'work_orders': [],
            'pending_deliveries': {},
            'pending_payouts': {},
            'harvesters': [],
            'harvester_vault': {},
        }

    @staticmethod
    def _atomic_write_json(path: Path, payload: dict) -> None:
        tmp = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            nonce = f'{os.getpid()}.{threading.get_ident()}'
            tmp = path.with_name(f'{path.name}.{nonce}.tmp')
            with tmp.open('w', encoding='utf-8') as f:
                f.write(json.dumps(payload, indent=2))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            tmp = None
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def _load_unlocked(self) -> dict:
        store = self.cluster_store
        read = store.load_crafting_unlocked if store.lock is self.lock else store.load_crafting
        self._revision = None
        raw, revision = read(with_revision=True)
        state = self._empty_state(self.server_seed)
        if raw:
            state.update(raw)
        self.data = state
        self._revision = revision
        self._paused = False
        return state

    def _pause_unlocked(self):
        self._revision = None
        if not self._paused:
            logging.getLogger(__name__).warning('Crafting paused. Check saved lockers and metadata before retrying.')
            self._paused = True

    def _load_background_unlocked(self) -> bool:
        try:
            self._load_unlocked()
        except CraftingConflict:
            self._pause_unlocked()
            return False
        return True

    def _save_background_unlocked(self) -> bool:
        try:
            self._save_unlocked()
        except CraftingConflict:
            self._pause_unlocked()
            return False
        return True

    def _load(self) -> dict:
        with self.lock:
            # A damaged full snapshot must not prevent targeted bank recovery.
            self._load_background_unlocked()
            return self.data

    def _save_unlocked(self) -> None:
        if self._revision is None:
            raise CraftingConflict('Crafting unavailable. Reload before saving.')
        store = self.cluster_store
        save = store.save_crafting_unlocked if store.lock is self.lock else store.save_crafting
        expected, self._revision = self._revision, None
        self._revision = save(self.data, expected=expected)

    @staticmethod
    def _empty_crafter(name: str) -> dict:
        return {
            'name': name,
            'materials': [],       # list of {'lot_id', 'family', 'planet', 'bucket', 'stats', 'qty'}
            'subcomponents': [],   # list of {'sub_id', 'kind', 'family', 'quality', 'stats', 'qty'}
            'essences': {},        # essence_id -> count
            'catalysts': {},       # catalyst_id -> count (BoP RAID-2)
            'salvage_cores': {},   # salvage_core_t1..t3 -> count
            'repair_kits': 0,
            'schematics': [],      # unlocked variant slugs
            'schematic_scrolls': {},  # tradeable blueprint_<slug> -> count
            'transponder_keys': {},   # raid_key -> count (RAID-1 single-use keys)
            're_pity': {},         # family -> int
            'specializations': [], # up to MAX_SPECIALIZATIONS (CRAFT-5)
            'harvester_deeds': 0,  # CRAFT-7 deployable frontier deeds
        }

    def _ensure_crafter_unlocked(self, name: str) -> dict:
        key = str(name or '').strip().lower()
        rec = self.data['players'].get(key)
        if not isinstance(rec, dict):
            rec = self._empty_crafter(name)
            self.data['players'][key] = rec
        else:
            tmpl = self._empty_crafter(rec.get('name') or name)
            for k, v in tmpl.items():
                if k not in rec:
                    rec[k] = v
                elif type(rec[k]) is not type(v):
                    raise CraftingConflict('Invalid crafting stock. Check saved locker.')
        return rec

    def _alloc_sub_id_unlocked(self) -> str:
        idx = int(self.data.get('next_sub_id') or 1)
        self.data['next_sub_id'] = idx + 1
        return f'sc{idx:04d}'

    def _alloc_craft_id_unlocked(self) -> str:
        idx = int(self.data.get('next_craft_id') or 1)
        self.data['next_craft_id'] = idx + 1
        return f'cr{idx:05d}'

    def _alloc_order_id_unlocked(self) -> str:
        idx = int(self.data.get('next_order_id') or 1)
        self.data['next_order_id'] = idx + 1
        return f'wo{idx:04d}'

    def _alloc_harvester_id_unlocked(self) -> str:
        idx = int(self.data.get('next_harvester_id') or 1)
        self.data['next_harvester_id'] = idx + 1
        return f'hv{idx:04d}'
