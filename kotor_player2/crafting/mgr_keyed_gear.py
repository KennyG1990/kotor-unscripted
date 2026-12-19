"""GEAR-3: keyed gear slot budgets and short-rest keying."""
from __future__ import annotations

from contextlib import nullcontext
import time
from .. import mmo_economy as econ

from .catalog import (
    CRAFT_FLAG_ATTUNED,
    CRAFT_FLAG_REQUIRES_ATTUNEMENT,
)
from .rules_attunement import (
    gear_attune_cost,
    gear_attune_enabled,
    gear_attune_slots,
)


class KeyedGearMixin:
    """GEAR-3: keyed gear slot budgets and short-rest keying."""

    # -----------------------------------------------------------------------
    # GEAR-3: Keyed Gear (`gear_attune`) Slot Budgets & Short-Rest Keying
    # -----------------------------------------------------------------------

    def _live_craft_ids_for_player(self, daemon, guest_entry: dict | None, pname: str) -> set[str] | None:
        if daemon is None or guest_entry is None:
            return None
        try:
            _, inv_items = econ.inspect_inventory(daemon, guest_entry, pname)
            return {
                str(it.get('craftId') or '').strip()
                for it in (inv_items or ())
                if str(it.get('craftId') or '').strip()
            }
        except Exception:
            return None

    def _owned_keyable_ledger_items_unlocked(
        self,
        pname: str,
        live_cids: set[str] | None = None,
    ) -> list[dict]:
        pkey = str(pname or '').strip().lower()
        out = []
        for cid, led in (self.data.get('crafted_ledger') or {}).items():
            if not isinstance(led, dict):
                continue
            if str(led.get('owner') or '').strip().lower() != pkey:
                continue
            if live_cids is not None and str(cid) not in live_cids:
                continue
            flags = int(led.get('flags') or 0)
            req = bool(led.get('requires_attunement') or (flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT))
            if req:
                out.append(led)
        return out

    @staticmethod
    def _ledger_attune_cost(led: dict) -> int:
        if led.get('attune_cost') is not None:
            return max(1, int(led.get('attune_cost') or 1))
        return gear_attune_cost(
            tier=str(led.get('tier') or 'Standard'),
            quality=int(led.get('quality') or 0),
            catalyst_id=led.get('catalyst_id') or None,
            is_raid_unique=bool(led.get('is_raid_unique')),
        )

    def player_gear_attune_summary(self, daemon, guest_entry: dict | None, pname: str) -> dict:
        enabled = gear_attune_enabled(daemon)
        lvl = (
            daemon._effective_level(guest_entry)
            if (daemon is not None and guest_entry is not None and hasattr(daemon, '_effective_level'))
            else 1
        )
        cap = gear_attune_slots(lvl)
        live_cids = self._live_craft_ids_for_player(daemon, guest_entry, pname)
        with self.lock:
            self._load_unlocked()
            items = [dict(led) for led in self._owned_keyable_ledger_items_unlocked(pname, live_cids)]
        pkey = str(pname or '').strip().lower()
        used = 0
        attuned_ids: list[str] = []
        pending_ids: list[str] = []
        for led in items:
            cost = self._ledger_attune_cost(led)
            flags = int(led.get('flags') or 0)
            is_att = bool((led.get('attuned') or (flags & CRAFT_FLAG_ATTUNED)) and str(led.get('attuned_by') or pname).lower() == pkey)
            is_pend = bool(str(led.get('pending_attune_by') or '').strip().lower() == pkey)
            if is_att:
                used += cost
                attuned_ids.append(str(led['craft_id']))
            elif is_pend:
                used += cost
                pending_ids.append(str(led['craft_id']))
        return {
            'enabled': enabled,
            'level': lvl,
            'cap': cap,
            'used': used,
            'attuned_ids': attuned_ids,
            'pending_ids': pending_ids,
            'items': items,
        }

    def queue_gear_attune(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        craft_id: str,
        *,
        guest_origin: bool = False,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, pname, 'keyed gear')) is not None:
            return blk
        if guest_origin:
            return False, f"[KEYED] {pname}: guests cannot directly modify keyed gear slots."
        if not gear_attune_enabled(daemon):
            return False, f"[KEYED] {pname}: Keyed Gear rule is currently disabled on this server."
        cid = str(craft_id or '').strip()
        if not cid:
            return False, f"[KEYED] {pname}: specify a valid forged item craft_id."
        live_cids = self._live_craft_ids_for_player(daemon, guest_entry, pname)
        lvl = (
            daemon._effective_level(guest_entry)
            if (daemon is not None and guest_entry is not None and hasattr(daemon, '_effective_level'))
            else 1
        )
        cap = gear_attune_slots(lvl)
        pkey = str(pname or '').strip().lower()
        with self.lock:
            self._load_unlocked()
            led = (self.data.get('crafted_ledger') or {}).get(cid)
            if not isinstance(led, dict):
                return False, f"[KEYED] {pname}: unknown or non-forged item '{cid}'."
            if str(led.get('owner') or '').strip().lower() != pkey:
                return False, f"[KEYED] {pname}: item '{cid}' belongs to another player."
            if live_cids is not None and cid not in live_cids:
                return False, f"[KEYED] {pname}: item '{led.get('name', cid)}' is not in your inventory or equipped gear."
            flags = int(led.get('flags') or 0)
            req = bool(led.get('requires_attunement') or (flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT))
            if not req:
                return False, f"[KEYED] {pname}: '{led.get('name', cid)}' works at full power without keying."
            if led.get('attuned') or (flags & CRAFT_FLAG_ATTUNED):
                return False, f"[KEYED] {pname}: '{led.get('name', cid)}' is already keyed."
            if str(led.get('pending_attune_by') or '').strip().lower() == pkey:
                return False, f"[KEYED] {pname}: '{led.get('name', cid)}' is already queued for your next short rest."

            owned = self._owned_keyable_ledger_items_unlocked(pname, live_cids)
            used = sum(
                self._ledger_attune_cost(row)
                for row in owned
                if (row.get('attuned') or (int(row.get('flags') or 0) & CRAFT_FLAG_ATTUNED))
                or str(row.get('pending_attune_by') or '').strip().lower() == pkey
            )
            cost = self._ledger_attune_cost(led)
            if (used + cost) > cap:
                return (
                    False,
                    f"[KEYED] {pname}: no keyed slots left ({used}/{cap} keyed, '{led.get('name', cid)}' needs {cost}).",
                )
            led['pending_attune_by'] = pname
            self._save_unlocked()
        return (
            True,
            f"[KEYED QUEUED] {pname}: '{led.get('name', cid)}' ({cost} slot{'s' if cost != 1 else ''}) will key at your next short rest (120 s out of combat).",
        )

    def complete_short_rest_attunement(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        *,
        now: float | None = None,
    ) -> tuple[list[str], str]:
        if self._transit_blocked(daemon, pname, 'keyed gear') is not None:
            return [], ''
        if not gear_attune_enabled(daemon):
            return [], ''
        ts = float(time.time() if now is None else now)
        live_cids = self._live_craft_ids_for_player(daemon, guest_entry, pname)
        lvl = (
            daemon._effective_level(guest_entry)
            if (daemon is not None and guest_entry is not None and hasattr(daemon, '_effective_level'))
            else 1
        )
        cap = gear_attune_slots(lvl)
        pkey = str(pname or '').strip().lower()
        tref = econ._target_ref(guest_entry, pname) if guest_entry is not None else pname

        keyed_now: list[str] = []
        skipped_names: list[str] = []
        with self.lock:
            self._load_unlocked()
            owned = self._owned_keyable_ledger_items_unlocked(pname, live_cids)
            used = sum(
                self._ledger_attune_cost(row)
                for row in owned
                if row.get('attuned') or (int(row.get('flags') or 0) & CRAFT_FLAG_ATTUNED)
            )
            for row in owned:
                if str(row.get('pending_attune_by') or '').strip().lower() != pkey:
                    continue
                cost = self._ledger_attune_cost(row)
                if (used + cost) <= cap:
                    used += cost
                    row['attuned'] = True
                    row['attuned_by'] = pname
                    row['attuned_at'] = ts
                    row['pending_attune_by'] = ''
                    row['flags'] = int(row.get('flags') or 0) | CRAFT_FLAG_ATTUNED
                    if isinstance(row.get('forge_spec'), dict):
                        row['forge_spec']['flags'] = int(row['forge_spec'].get('flags') or 0) | CRAFT_FLAG_ATTUNED
                    keyed_now.append(str(row['craft_id']))
                else:
                    row['pending_attune_by'] = ''
                    skipped_names.append(str(row.get('name') or row['craft_id']))
            if keyed_now or skipped_names:
                self._save_unlocked()

        if daemon is not None and guest_entry is not None and keyed_now:
            failed_cids: list[str] = []
            for cid in list(keyed_now):
                try:
                    res = daemon._sandbox_op('item_attune', tref, cid, 'on')
                    if isinstance(res, dict) and res.get('ok') is False:
                        failed_cids.append(cid)
                except RuntimeError as err:
                    msg = str(err).lower()
                    if 'unknown' in msg or 'unsupported' in msg:
                        continue
                    failed_cids.append(cid)
            if failed_cids:
                failed_set = set(failed_cids)
                keyed_now = [cid for cid in keyed_now if cid not in failed_set]
                with self.lock:
                    self._load_unlocked()
                    for cid in failed_cids:
                        row = (self.data.get('crafted_ledger') or {}).get(cid)
                        if not isinstance(row, dict):
                            continue
                        used = max(0, used - self._ledger_attune_cost(row))
                        row['attuned'] = False
                        row['attuned_by'] = ''
                        row['attuned_at'] = 0.0
                        row['flags'] = int(row.get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
                        if isinstance(row.get('forge_spec'), dict):
                            row['forge_spec']['flags'] = int(row['forge_spec'].get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
                    self._save_unlocked()
        if not keyed_now:
            return [], ''
        return keyed_now, f"[KEYED] {pname}: keyed {len(keyed_now)} item(s) after short rest ({used}/{cap} keyed)."

    def unattune_gear(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        craft_id: str,
        *,
        guest_origin: bool = False,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, pname, 'keyed gear')) is not None:
            return blk
        if guest_origin:
            return False, f"[KEYED] {pname}: guests cannot directly unkey items."
        cid = str(craft_id or '').strip()
        if not cid:
            return False, f"[KEYED] {pname}: specify a valid forged item craft_id."
        pkey = str(pname or '').strip().lower()
        tref = econ._target_ref(guest_entry, pname) if guest_entry is not None else pname
        item_name = cid
        with self.lock:
            self._load_unlocked()
            led = (self.data.get('crafted_ledger') or {}).get(cid)
            if not isinstance(led, dict):
                return False, f"[KEYED] {pname}: unknown or non-forged item '{cid}'."
            if str(led.get('owner') or '').strip().lower() != pkey:
                return False, f"[KEYED] {pname}: item '{cid}' belongs to another player."
            item_name = str(led.get('name') or cid)
            flags = int(led.get('flags') or 0)
            was_keyed = bool(led.get('attuned') or (flags & CRAFT_FLAG_ATTUNED) or str(led.get('pending_attune_by') or '').strip().lower() == pkey)
            if not was_keyed:
                return False, f"[KEYED] {pname}: '{item_name}' is not currently keyed."
            led['attuned'] = False
            led['attuned_by'] = ''
            led['attuned_at'] = 0.0
            led['pending_attune_by'] = ''
            led['flags'] = flags & ~CRAFT_FLAG_ATTUNED
            if isinstance(led.get('forge_spec'), dict):
                led['forge_spec']['flags'] = int(led['forge_spec'].get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
            self._save_unlocked()

        if daemon is not None and guest_entry is not None:
            try:
                daemon._sandbox_op('item_attune', tref, cid, 'off')
            except RuntimeError:
                pass
        return True, f"[KEYED] {pname}: unkeyed '{item_name}'."

    def clear_item_attunement(self, craft_id: str, *, reason: str = 'transferred', lock_held: bool = False) -> bool:
        """Clear keying flags when a forged item changes hands or enters the Galactic Vault."""
        cid = str(craft_id or '').strip()
        if not cid:
            return False
        with (nullcontext() if lock_held else self.lock):
            self._load_unlocked()
            led = (self.data.get('crafted_ledger') or {}).get(cid)
            if not isinstance(led, dict):
                return False
            owner = str(led.get('owner') or '').strip()
            att_by = str(led.get('attuned_by') or '').strip()
            if (owner and self._transit_blocked(None, owner, 'keyed gear') is not None) or (
                att_by and self._transit_blocked(None, att_by, 'keyed gear') is not None
            ):
                return False
            flags = int(led.get('flags') or 0)
            changed = bool(
                led.get('attuned')
                or led.get('attuned_by')
                or led.get('pending_attune_by')
                or (flags & CRAFT_FLAG_ATTUNED)
            )
            led['attuned'] = False
            led['attuned_by'] = ''
            led['attuned_at'] = 0.0
            led['pending_attune_by'] = ''
            led['flags'] = flags & ~CRAFT_FLAG_ATTUNED
            if isinstance(led.get('forge_spec'), dict):
                led['forge_spec']['flags'] = int(led['forge_spec'].get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
            if changed:
                self._save_unlocked()
            return changed

    def enforce_level_cap_after_respec(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        new_level: int = 1,
    ) -> list[str]:
        """Unkey newest keyed items until total slot cost fits `gear_attune_slots(new_level)`."""
        if self._transit_blocked(daemon, pname, 'keyed gear') is not None:
            return []
        cap = gear_attune_slots(new_level)
        pkey = str(pname or '').strip().lower()
        tref = econ._target_ref(guest_entry, pname) if guest_entry is not None else pname
        unkeyed: list[str] = []
        with self.lock:
            self._load_unlocked()
            owned = self._owned_keyable_ledger_items_unlocked(pname)
            # Clear pending queues first, then unkey newest keyed items until within cap
            for row in owned:
                if str(row.get('pending_attune_by') or '').strip().lower() == pkey:
                    row['pending_attune_by'] = ''
                    unkeyed.append(str(row['craft_id']))
            active = [
                row for row in owned
                if row.get('attuned') or (int(row.get('flags') or 0) & CRAFT_FLAG_ATTUNED)
            ]
            used = sum(self._ledger_attune_cost(row) for row in active)
            if used > cap:
                active.sort(key=lambda r: float(r.get('attuned_at') or 0.0), reverse=True)
                for row in active:
                    if used <= cap:
                        break
                    used -= self._ledger_attune_cost(row)
                    row['attuned'] = False
                    row['attuned_by'] = ''
                    row['attuned_at'] = 0.0
                    row['flags'] = int(row.get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
                    if isinstance(row.get('forge_spec'), dict):
                        row['forge_spec']['flags'] = int(row['forge_spec'].get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
                    cid = str(row['craft_id'])
                    if cid not in unkeyed:
                        unkeyed.append(cid)
            if unkeyed:
                self._save_unlocked()

        if daemon is not None and guest_entry is not None:
            for cid in unkeyed:
                try:
                    daemon._sandbox_op('item_attune', tref, cid, 'off')
                except RuntimeError:
                    pass
        return unkeyed

    def transfer_forged_ownership(self, craft_id: str, new_owner: str, *, lock_held: bool = False) -> bool:
        """Update forged item ownership after a sale and clear prior attunement state."""
        cid = str(craft_id or '').strip()
        if not cid:
            return False
        with (nullcontext() if lock_held else self.lock):
            self._load_unlocked()
            led = (self.data.get('crafted_ledger') or {}).get(cid)
            if not isinstance(led, dict):
                return False
            flags = int(led.get('flags') or 0)
            led['owner'] = str(new_owner or '').strip()
            led['attuned'] = False
            led['attuned_by'] = ''
            led['attuned_at'] = 0.0
            led['pending_attune_by'] = ''
            led['flags'] = flags & ~CRAFT_FLAG_ATTUNED
            if isinstance(led.get('forge_spec'), dict):
                led['forge_spec']['flags'] = int(led['forge_spec'].get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
            self._save_unlocked()
            return True
