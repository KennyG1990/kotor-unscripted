"""Shared multi-squad raid groups for the open raid arenas."""
from __future__ import annotations

from functools import wraps
import logging
from pathlib import Path
import sqlite3
import threading

from . import cluster_store as store_mod, raid_storage


_PAUSED = '[OPS] Raid group updates paused. Check the registry and retry.'
_REFUSED = (False, _PAUSED)


def _registry(refused, *, serialize=False):
    """Read once under the manager lock. Never publish from a nested savepoint."""
    def decorate(action):
        @wraps(action)
        def apply(self, *args, **kwargs):
            if self._nested():
                return refused
            with self.lock:
                try:
                    if serialize:
                        result = self._serialized(action, *args, **kwargs)
                    else:
                        self._load_unlocked()
                        result = action(self, *args, **kwargs)
                    self._paused = False
                    return result
                except (raid_storage.Unavailable, sqlite3.Error, OSError):
                    self.groups, self.invites, self._revision = {}, {}, None
                    if not self._paused:
                        logging.getLogger(__name__).warning(_PAUSED)
                        self._paused = True
                    return refused
        return apply
    return decorate


MAX_OPS_SQUADS = 3
MAX_OPS_MEMBERS = 12
OPS_CPP_PARTY_OFFSET = 10000


class OpsGroupManager:
    """Manages 2-3 linked !party squads (up to 12 players) inside open raid arenas."""

    def __init__(self, server_dir: Path, lock: threading.RLock | None = None, *, cluster_store=None):
        self.server_dir = Path(server_dir)
        self.lock = lock if lock is not None else threading.RLock()
        self.cluster_store = (
            cluster_store
            if cluster_store is not None
            else store_mod.ClusterStore(self.server_dir, lock=self.lock, keep_open=False)
        )
        self.groups: dict[int, dict] = {}
        self.invites: dict[str, int] = {}
        self._next_ops_id = 1
        self._revision = None
        self._paused = False
        self._load()

    def _nested(self):
        return store_mod.transaction_held(self.lock) or store_mod.transaction_held(self.cluster_store.lock)

    def _load_unlocked(self) -> None:
        store = self.cluster_store
        read = store.load_ops_groups_unlocked if store.lock is self.lock else store.load_ops_groups
        self.groups, self.invites, self._next_ops_id, self._revision = read(with_revision=True)

    @_registry(None)
    def _load(self) -> None:
        """Populate the initial roster if the registry is available."""

    def _serialized(self, action, *args, **kwargs):
        # Disconnect cleanup has no user to retry it. Acquire the writer
        # before reading membership. No host calls within this transaction.
        store = self.cluster_store
        transaction = store.transaction_unlocked if store.lock is self.lock else store.transaction
        with transaction():
            self.groups, self.invites, self._next_ops_id, self._revision = store.load_ops_groups_unlocked(
                with_revision=True)
            result = action(self, *args, **kwargs)
            if result:
                self._revision = store.save_ops_groups_unlocked(
                    self.groups, self.invites, self._next_ops_id, expected=self._revision)
        return None

    def _save_unlocked(self) -> None:
        if self._revision is None or self._nested():
            raise raid_storage.Unavailable('Raid registry unavailable.')
        store = self.cluster_store
        save = store.save_ops_groups_unlocked if store.lock is self.lock else store.save_ops_groups
        expected, self._revision = self._revision, None
        self._revision = save(self.groups, self.invites, self._next_ops_id, expected=expected)

    def _save(self) -> None:
        if self._nested():
            raise raid_storage.Unavailable('Nested raid update.')
        with self.lock:
            self._save_unlocked()

    @staticmethod
    def is_raid_zone(daemon) -> bool:
        return str(getattr(getattr(daemon, 'zone', None), 'kind', '') or '').strip().lower() == 'raid'

    @staticmethod
    def members_of(ops: dict | None) -> list[str]:
        if not isinstance(ops, dict):
            return []
        out: list[str] = []
        for sq in ops.get('squads') or ():
            for m in sq or ():
                if m not in out:
                    out.append(m)
        return out

    def _ops_of_unlocked(self, pname: str) -> dict | None:
        low = str(pname or '').strip().lower()
        if not low:
            return None
        for ops in self.groups.values():
            for m in self.members_of(ops):
                if m.lower() == low:
                    return ops
        return None

    @_registry(None)
    def ops_of(self, pname: str) -> dict | None:
        return self._ops_of_unlocked(pname)

    @_registry(False)
    def same_ops(self, p1: str, p2: str) -> bool:
        o1 = self._ops_of_unlocked(p1)
        o2 = self._ops_of_unlocked(p2)
        return bool(o1 and o2 and o1['id'] == o2['id'])

    @_registry(False)
    def _party_group(self, pname):
        return self._ops_of_unlocked(pname)

    def checked_ops_of(self, pname):
        group = self._party_group(pname)
        if group is False:
            raise raid_storage.Unavailable(_PAUSED)
        return group

    def effective_cpp_party_id(self, daemon, pname: str, base_party_id: int) -> int:
        if not self.is_raid_zone(daemon):
            return int(base_party_id or 0)
        ops = self.checked_ops_of(pname)
        if ops is not None:
            return OPS_CPP_PARTY_OFFSET + int(ops['id'])
        return int(base_party_id or 0)

    def blocks_ai_mercenaries(self, pname: str) -> bool:
        ops = self.ops_of(pname)
        return bool(ops is not None and len(self.members_of(ops)) > 4)

    def _prune_deleted_invites(self) -> None:
        self.invites = {k: oid for k, oid in self.invites.items() if oid in self.groups}

    def _create_unlocked(self, daemon, speaker: str) -> tuple[bool, str]:
        existing = self._ops_of_unlocked(speaker)
        if existing is not None:
            mems = self.members_of(existing)
            return False, f"{speaker}: already in Ops #{existing['id']} ({len(mems)}/{MAX_OPS_MEMBERS})."
        party = daemon._party_of(speaker)
        squad1 = list(party.get('members') or ())[:4] if party else [speaker]
        if speaker not in squad1:
            squad1.insert(0, speaker)
        oid = self._next_ops_id
        self._next_ops_id += 1
        ops = {
            'id': oid,
            'leader': speaker,
            'zone_id': str(getattr(daemon.zone, 'zone_id', '') or ''),
            'squads': [squad1[:4]],
        }
        self.groups[oid] = ops
        inv_drop = [k for k in self.invites if k.lower() == speaker.lower()]
        for k in inv_drop:
            self.invites.pop(k, None)
        return True, f"[OPS #{oid}] {speaker} formed Ops Raid Group ({len(squad1)}/{MAX_OPS_MEMBERS}, 1/{MAX_OPS_SQUADS} squads)."

    @_registry(_REFUSED)
    def create(self, daemon, speaker: str) -> tuple[bool, str]:
        if not self.is_raid_zone(daemon):
            return (
                False,
                f"{speaker}: Ops Raid Groups can only be formed inside open raid arenas (parties stay at 4 here).",
            )
        result = self._create_unlocked(daemon, speaker)
        if result[0]:
            self._save_unlocked()
        return result

    @_registry(_REFUSED)
    def invite(self, daemon, speaker: str, target_query: str, clients) -> tuple[bool, str]:
        if not self.is_raid_zone(daemon):
            return (
                False,
                f"{speaker}: Ops Raid Groups can only be formed inside open raid arenas (parties stay at 4 here).",
            )
        q = str(target_query or '').strip()
        if not q:
            return False, f"{speaker}: name a player to invite."
        target_c = daemon._find_guest_by_name(clients, q) if hasattr(daemon, '_find_guest_by_name') else None
        if not target_c:
            return False, f"{speaker}: no connected player matching '{q}'."
        tname = ((target_c.get('guest') or {}).get('name') or target_c.get('name') or '').strip()
        if not tname or tname.lower() == speaker.lower():
            return False, f"{speaker}: cannot Ops-invite yourself."

        if self._ops_of_unlocked(tname) is not None:
            return False, f"{speaker}: {tname} is already in an Ops Raid Group."
        ops = self._ops_of_unlocked(speaker)
        if ops is None:
            party = daemon._party_of(speaker)
            if party and any(name.lower() == tname.lower() for name in party.get('members') or ()):
                return False, f"{speaker}: form the Ops group with your current squad first."
            ok_c, msg_c = self._create_unlocked(daemon, speaker)
            if not ok_c:
                return False, msg_c
            ops = self._ops_of_unlocked(speaker)
        if ops['leader'].lower() != speaker.lower():
            return False, f"{speaker}: only Ops Leader {ops['leader']} can invite."

        cur_mems = self.members_of(ops)
        t_party = daemon._party_of(tname)
        if t_party and t_party.get('leader', '').lower() == tname.lower():
            incoming = [m for m in t_party.get('members', ()) if m not in cur_mems]
            need_new_squad = len(incoming) > 1
        else:
            incoming = [tname]
            need_new_squad = all(len(sq) >= 4 for sq in ops['squads'])

        if len(cur_mems) + len(incoming) > MAX_OPS_MEMBERS:
            return False, f"{speaker}: Ops #{ops['id']} would exceed {MAX_OPS_MEMBERS} players ({len(cur_mems)}/{MAX_OPS_MEMBERS})."
        if need_new_squad and len(ops['squads']) >= MAX_OPS_SQUADS:
            return False, f"{speaker}: Ops #{ops['id']} already has all {MAX_OPS_SQUADS} squads full."

        self.invites[tname.lower()] = ops['id']
        self._save_unlocked()
        return True, f"[OPS #{ops['id']}] {speaker} invited {tname} to the Ops Raid Group."

    @_registry(_REFUSED)
    def accept(self, daemon, speaker: str) -> tuple[bool, str]:
        if not self.is_raid_zone(daemon):
            return False, f"{speaker}: step into an open raid arena before accepting an Ops Raid invite."
        if self._ops_of_unlocked(speaker) is not None:
            return False, f"{speaker}: leave your current Ops Group first."
        inv_key = next((k for k in self.invites if k.lower() == speaker.lower()), None)
        oid = self.invites.get(inv_key) if inv_key else None
        if oid is None or oid not in self.groups:
            return False, f"{speaker}: no pending Ops Raid invite."
        ops = self.groups[oid]
        cur_mems = self.members_of(ops)
        t_party = daemon._party_of(speaker)
        if t_party and t_party.get('leader', '').lower() == speaker.lower() and len(t_party.get('members') or ()) > 1:
            incoming = [m for m in t_party.get('members', ()) if m not in cur_mems and self._ops_of_unlocked(m) is None]
            if not incoming:
                incoming = [speaker]
            if len(cur_mems) + len(incoming) > MAX_OPS_MEMBERS or len(ops['squads']) >= MAX_OPS_SQUADS:
                return False, f"{speaker}: Ops #{oid} no longer has room for a full squad ({len(cur_mems)}/{MAX_OPS_MEMBERS})."
            ops['squads'].append(incoming[:4])
        else:
            if len(cur_mems) >= MAX_OPS_MEMBERS:
                return False, f"{speaker}: Ops #{oid} is full ({MAX_OPS_MEMBERS}/{MAX_OPS_MEMBERS})."
            slot_sq = next((sq for sq in ops['squads'] if len(sq) < 4), None)
            if slot_sq is not None and len(ops['squads']) >= MAX_OPS_SQUADS:
                slot_sq.append(speaker)
            elif len(ops['squads']) < MAX_OPS_SQUADS:
                if slot_sq is not None and len(ops['squads'][0]) < 4 and len(cur_mems) < 4:
                    slot_sq.append(speaker)
                else:
                    ops['squads'].append([speaker])
            elif slot_sq is not None:
                slot_sq.append(speaker)
            else:
                return False, f"{speaker}: Ops #{oid} squads are full."
        if inv_key:
            self.invites.pop(inv_key, None)
        self._save_unlocked()
        all_mems = self.members_of(ops)
        return True, f"[OPS #{oid}] {speaker} joined Ops Raid Group ({len(all_mems)}/{MAX_OPS_MEMBERS}, {len(ops['squads'])} squads)!"

    def _leave_unlocked(self, pname: str, *, save=True) -> tuple[bool, str, dict | None]:
        low = str(pname or '').strip().lower()
        ops = self._ops_of_unlocked(pname)
        if ops is None:
            return False, f"{pname}: you are not in an Ops Raid Group.", None
        oid = ops['id']
        new_squads = []
        for sq in ops.get('squads') or ():
            kept = [m for m in sq if m.lower() != low]
            if kept:
                new_squads.append(kept)
        ops['squads'] = new_squads
        rem = self.members_of(ops)
        if not rem:
            self.groups.pop(oid, None)
            self._prune_deleted_invites()
            if save:
                self._save_unlocked()
            return True, f"[OPS #{oid}] Ops Raid Group disbanded.", None
        if ops['leader'].lower() == low:
            ops['leader'] = rem[0]
        if save:
            self._save_unlocked()
        return True, f"[OPS #{oid}] {pname} left Ops Raid Group (Leader: {ops['leader']}, {len(rem)}/{MAX_OPS_MEMBERS}).", ops

    @_registry((False, _PAUSED, None))
    def leave(self, pname: str, *, silent: bool = False) -> tuple[bool, str, dict | None]:
        return self._leave_unlocked(pname)

    @_registry(_REFUSED)
    def kick(self, speaker: str, target_query: str) -> tuple[bool, str]:
        ops = self._ops_of_unlocked(speaker)
        if ops is None:
            return False, f"{speaker}: you are not in an Ops Raid Group."
        if ops['leader'].lower() != speaker.lower():
            return False, f"{speaker}: only Ops Leader {ops['leader']} can kick members."
        target = next((m for m in self.members_of(ops) if m.lower() == target_query.strip().lower()), None)
        if not target or target.lower() == speaker.lower():
            return False, f"{speaker}: cannot kick '{target_query}' from Ops #{ops['id']}."
        self._leave_unlocked(target)
        return True, f"[OPS #{ops['id']}] {speaker} removed {target} from the Ops Raid Group."

    @_registry(None, serialize=True)
    def prune_player(self, pname: str):
        low = str(pname or '').strip().lower()
        if not low:
            return False
        had_invite = self.invites.pop(low, None) is not None
        if self._ops_of_unlocked(pname) is not None:
            self._leave_unlocked(pname, save=False)
            return True
        return had_invite

    @_registry(_PAUSED)
    def status(self, pname: str) -> str:
        ops = self._ops_of_unlocked(pname)
        if ops is None:
            return f"{pname}: Solo/Party — Ops groups of 8-12 form inside raid arenas."
        sq_txt = ' | '.join(f"Sq{i + 1}[{','.join(sq)}]" for i, sq in enumerate(ops['squads']))
        mems = self.members_of(ops)
        return f"[OPS #{ops['id']}] Leader: {ops['leader']} ({len(mems)}/{MAX_OPS_MEMBERS}) | {sq_txt}"

    def ops_chat(self, daemon, speaker: str, guest_entry: dict, body: str, clients) -> tuple[bool, str]:
        clean = ' '.join(str(body or '').split())[:150]
        if not clean:
            return False, f"{speaker}: usage '!o <message>'."
        ops = self.ops_of(speaker)
        if ops is None:
            return False, f"{speaker}: join or create an Ops Raid Group first."
        mems_low = {m.lower() for m in self.members_of(ops)}
        line = f"[OPS #{ops['id']}] {speaker}: {clean}"
        for c in clients or ():
            cname = str((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
            if cname.lower() in mems_low and hasattr(daemon, '_say_private'):
                daemon._say_private(cname, c, line)
        if hasattr(daemon, 'events'):
            daemon.events.append(line)
            daemon.events = daemon.events[-20:]
        return True, line
