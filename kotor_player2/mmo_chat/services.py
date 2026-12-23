"""Kolto crystals."""
from __future__ import annotations

from .. import mmo_ship_fleet as fleet_mod
from ..mmo_server import admission


class ServicesMixin:
    """Kolto crystals."""

    def _buy_kolto_crystal(self, speaker: str, guest_entry: dict):
        if admission.service_blocked(self, speaker):
            return False
        prec = self._ensure_player(speaker)
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else speaker
        raw_credits = (guest_entry.get('guest') or {}).get('credits')
        try:
            inv_res = self._sandbox_op('inventory', tref)
            if isinstance(inv_res, dict) and inv_res.get('credits') is not None:
                raw_credits = inv_res.get('credits')
        except RuntimeError:
            pass
        if raw_credits is not None:
            avail = int(raw_credits)
        else:
            avail = int(prec.get('server_credits') or 0)
        crate_cost, disc_note = fleet_mod.medpac_requisition_cost(self, speaker, 200)
        if avail < crate_cost:
            self._say(f'{speaker}: Kolto Supply Crate costs {crate_cost} cr (you have {avail} cr).')
            return False
        try:
            res = self._sandbox_op('grant', tref, 0, -crate_cost, '-')
        except RuntimeError as err:
            self._say(f'{speaker}: Kolto Supply requisition failed ({err}).')
            return False
        new_cr = int(res['credits']) if isinstance(res, dict) and 'credits' in res else max(0, avail - crate_cost)
        prec['server_credits'] = new_cr
        self._dirty_players.add(speaker)
        self._save_players()
        crystal_tpl = 'u_l_crys_01' if getattr(self.zone, 'game_id', 'k1') == 'k2' else 'g_w_sbrcrstl01'
        crystal_name = 'Focusing Crystal' if crystal_tpl == 'u_l_crys_01' else 'Adegan Crystal'
        self._give_item_to_guest(tref, 'g_i_medeqpmnt02')
        self._give_item_to_guest(tref, crystal_tpl)
        note_str = f' [{disc_note}]' if disc_note else ''
        self._say(f'[SUPPLY] {speaker} requisitioned Advanced Medpac & {crystal_name} (-{crate_cost} cr{note_str}, {new_cr} cr left)!')
        return True
