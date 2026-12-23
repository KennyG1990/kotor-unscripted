"""GEAR-2: installing cybernetic implants at the workbench (Treat Injury)."""
from __future__ import annotations

import math
import random
import time
from .. import mmo_economy as econ

from .catalog import IMPLANT_INSTALL_RETRY_COOLDOWN_SEC
from .rules_cosmetics import _infer_frame_key_from_ledger
from .rules_implants import implant_install_dc
from .rules_quality import _player_crafting_skills


class ImplantInstallMixin:
    """GEAR-2: installing cybernetic implants at the workbench (Treat Injury)."""

    # -----------------------------------------------------------------------
    # GEAR-2: Workbench Cybernetic Implant Installation (Treat Injury)
    # -----------------------------------------------------------------------

    def attempt_implant_install(
        self,
        daemon,
        guest_entry: dict | None,
        wearer_name: str,
        craft_id: str,
        *,
        installer_name: str | None = None,
        treat_injury: int | None = None,
        d20_roll: int | None = None,
        now_ts: float | None = None,
    ) -> tuple[bool, str, dict]:
        """Execute a workbench d20 + Treat Injury surgical install check for a forged cybernetic implant."""
        if (blk := self._transit_blocked(daemon, wearer_name, 'implant surgery')) is not None:
            return False, blk[1], {}
        ts = float(time.time() if now_ts is None else now_ts)
        cid_want = str(craft_id or '').strip()
        wlow = str(wearer_name or '').strip().lower()
        if not cid_want:
            return False, f"{wearer_name}: specify a valid forged implant craft_id.", {}

        if daemon is not None and guest_entry is not None:
            try:
                _, inv_items = econ.inspect_inventory(daemon, guest_entry, wearer_name)
            except RuntimeError as err:
                return False, f"{wearer_name}: cannot verify inventory ({err}).", {}
            if not any(str(it.get('craftId') or '').lower() == cid_want.lower() for it in (inv_items or ())):
                return False, f"{wearer_name}: implant '{cid_want}' not found in your inventory.", {}

        installer = str(installer_name or wearer_name).strip()
        skill_val = (
            int(treat_injury)
            if treat_injury is not None
            else int(_player_crafting_skills(daemon, installer).get('treat_injury', 5))
        )
        roll_val = max(1, min(20, int(d20_roll) if d20_roll is not None else random.randint(1, 20)))

        with self.lock:
            self._load_unlocked()
            real_cid, led = self._find_ledger_entry_unlocked(cid_want)
            if led is None:
                return False, f"{wearer_name}: implant '{cid_want}' not found.", {}
            if str(led.get('owner') or '').strip().lower() != wlow:
                return False, f"{wearer_name}: '{real_cid}' belongs to another character.", {}
            if _infer_frame_key_from_ledger(led) != 'implant':
                return False, f"{wearer_name}: '{led.get('name', real_cid)}' is not a cybernetic implant.", {}
            if led.get('installed'):
                return False, f"{wearer_name}: '{led.get('name', real_cid)}' is already medically installed.", {'craft_id': real_cid}

            retry_at = float(led.get('install_retry_until') or 0.0)
            if ts < retry_at:
                wait_s = max(1, int(math.ceil(retry_at - ts)))
                return (
                    False,
                    f"[IMPLANT INSTALL] {wearer_name}: surgical recovery cooldown active ({wait_s}s remaining; item preserved).",
                    {'craft_id': real_cid, 'cooldown_remaining': wait_s},
                )

            dc = int(
                led.get('install_dc')
                or implant_install_dc(
                    int(led.get('quality') or 400),
                    str(led.get('tier') or 'Standard'),
                    catalyst_id=led.get('catalyst_id') or None,
                )
            )
            total = roll_val + skill_val
            item_name = str(led.get('name') or real_cid)
            detail = {
                'craft_id': real_cid,
                'wearer': wearer_name,
                'installer': installer,
                'd20': roll_val,
                'treat_injury': skill_val,
                'total': total,
                'dc': dc,
            }
            if total >= dc:
                led['installed'] = True
                led['installed_by'] = installer
                led['install_retry_until'] = 0.0
                self._save_unlocked()
                msg = (
                    f"[IMPLANT INSTALL] {installer} -> {wearer_name} ({item_name}): "
                    f"d20({roll_val}) + Treat Injury({skill_val}) = {total} vs DC {dc} -> INSTALLED!"
                )
                return True, msg, {**detail, 'installed': True}

            led['install_retry_until'] = ts + IMPLANT_INSTALL_RETRY_COOLDOWN_SEC
            self._save_unlocked()
            msg = (
                f"[IMPLANT INSTALL] {installer} -> {wearer_name} ({item_name}): "
                f"d20({roll_val}) + Treat Injury({skill_val}) = {total} vs DC {dc} -> FAILED "
                f"(item kept safely; retry in 10m)."
            )
            return False, msg, {**detail, 'installed': False, 'retry_at': led['install_retry_until']}
