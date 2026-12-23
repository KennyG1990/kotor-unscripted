"""Crafting specializations: learning, dropping and matching them."""
from __future__ import annotations

from .. import mmo_economy as econ

from .catalog import (
    CRAFT_SPECIALIZATIONS,
    MAX_SPECIALIZATIONS,
    SPEC_RESPEC_COST,
)


class SpecializationsMixin:
    """Crafting specializations: learning, dropping and matching them."""

    @staticmethod
    def has_specialization_for_frame(specs: list[str] | tuple[str, ...], frame_key: str) -> bool:
        fk = str(frame_key or '').strip().lower()
        for sk in specs or ():
            info = CRAFT_SPECIALIZATIONS.get(str(sk).strip().lower())
            if info and fk in info.get('frames', ()):
                return True
        return False

    @staticmethod
    def has_specialization_for_part(specs: list[str] | tuple[str, ...], part_kind: str) -> bool:
        pk = str(part_kind or '').strip().lower()
        for sk in specs or ():
            info = CRAFT_SPECIALIZATIONS.get(str(sk).strip().lower())
            if info and pk in info.get('parts', ()):
                return True
        return False

    @staticmethod
    def _matching_specs_for_frame(frame_key: str) -> list[str]:
        fk = str(frame_key or '').strip().lower()
        return [
            CRAFT_SPECIALIZATIONS[sk]['name']
            for sk, info in CRAFT_SPECIALIZATIONS.items()
            if fk in info.get('frames', ())
        ]

    def get_specializations(self, pname: str) -> list[str]:
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            return list(rec.get('specializations') or ())

    def learn_specialization(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        spec_key: str,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, pname, 'specialization')) is not None:
            return blk
        sk = str(spec_key or '').strip().lower()
        spec = CRAFT_SPECIALIZATIONS.get(sk)
        if spec is None:
            opts = ', '.join(sorted(CRAFT_SPECIALIZATIONS))
            return False, f"{pname}: unknown profession '{spec_key}'. Choices: {opts}."
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            specs = [s for s in (rec.get('specializations') or []) if s in CRAFT_SPECIALIZATIONS]
            if sk in specs:
                return True, f"[SPEC] {pname} already specializes in {spec['name']}."
            if len(specs) >= MAX_SPECIALIZATIONS:
                cur_names = ', '.join(CRAFT_SPECIALIZATIONS[s]['name'] for s in specs)
                return False, (
                    f"{pname}: already holds {MAX_SPECIALIZATIONS}/{MAX_SPECIALIZATIONS} professions "
                    f"({cur_names}). Drop one first at a workbench ({SPEC_RESPEC_COST} cr)."
                )
            specs.append(sk)
            rec['specializations'] = specs
            self._save_unlocked()
        return True, f"[SPEC] {pname} learned crafting profession: {spec['name']} ({len(specs)}/{MAX_SPECIALIZATIONS})!"

    def drop_specialization(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        spec_key: str,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, pname, 'specialization')) is not None:
            return blk
        sk = str(spec_key or '').strip().lower()
        spec = CRAFT_SPECIALIZATIONS.get(sk)
        if spec is None:
            return False, f"{pname}: unknown profession '{spec_key}'."
        tref = econ._target_ref(guest_entry, pname)
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            specs = [s for s in (rec.get('specializations') or []) if s in CRAFT_SPECIALIZATIONS]
            if sk not in specs:
                return False, f"{pname}: not specialized in {spec['name']}."
            active_sess = self.sessions.get(pname.lower())
            if isinstance(active_sess, dict):
                return False, f"{pname}: finish or abort active Workbench synthesis before respeccing."
            for order in self.data.get('work_orders') or ():
                if (
                    str(order.get('status') or '') == 'claimed'
                    and str(order.get('crafter') or '').lower() == pname.lower()
                    and sk in [k for k, v in CRAFT_SPECIALIZATIONS.items() if order.get('frame_key') in v.get('frames', ())]
                ):
                    return False, f"{pname}: complete claimed Work Order {order.get('order_id')} before dropping {spec['name']}."

            if guest_entry is not None and daemon is not None:
                try:
                    credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
                except RuntimeError as err:
                    return False, f'{pname}: cannot verify wallet ({err}).'
                if credits < SPEC_RESPEC_COST:
                    return False, f"{pname}: need {SPEC_RESPEC_COST} cr to unlearn {spec['name']} (have {credits} cr)."
                try:
                    daemon._sandbox_op('grant', tref, 0, -SPEC_RESPEC_COST, '-')
                except RuntimeError as err:
                    return False, f'{pname}: respec fee deduction failed ({err}).'

            rec['specializations'] = [s for s in specs if s != sk]
            try:
                self._save_unlocked()
            except Exception as err:
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, SPEC_RESPEC_COST, '-')
                    except RuntimeError:
                        pass
                return False, f'{pname}: failed saving respec ({err}).'
        return True, f"[SPEC] {pname} unlearned {spec['name']} for {SPEC_RESPEC_COST} cr."
