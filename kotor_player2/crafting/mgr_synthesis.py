"""Synthesis sessions at the workbench, from start to the finished forged item."""
from __future__ import annotations

import base64
import json
import time
from .. import mmo_economy as econ

from .catalog import (
    AUGMENT_ESSENCES,
    CHASSIS_FRAMES,
    CRAFT_FLAG_REQUIRES_ATTUNEMENT,
    GADGET_CATALOG,
    IMPLANT_TIER_BASES,
    IMPRINTABLE_FEATS,
    RAID_CATALYSTS,
    SUBCOMPONENT_RECIPES,
    VARIANT_SCHEMATICS,
)
from .rules_attunement import (
    gear_attune_cost,
    gear_attune_enabled,
)
from .rules_cosmetics import (
    _canonical_set_planet,
    resolve_cosmetic_variant,
    validate_cosmetic_pair,
)
from .rules_crystals import (
    check_essence_fit_cap,
    derive_crystal_grade,
    format_graded_saber_name,
)
from .rules_forging import (
    _step_session_action,
    derive_forged_properties,
)
from .rules_gadgets import (
    gadget_point_cost,
    gadget_power_level,
    list_phase1_gadgets,
)
from .rules_implants import (
    build_implant_properties,
    implant_install_dc,
)
from .rules_quality import (
    build_turn_condition,
    derive_quality_tier,
)


class SynthesisMixin:
    """Synthesis sessions at the workbench, from start to the finished forged item."""

    def start_synthesis_session(
        self,
        pname: str,
        frame_key: str,
        *,
        subcomponent_ids: tuple[str, str, str] | None = None,
        catalyst_id: str | None = None,
        essence_id: str | None = None,
        feat_key: str | None = None,
        cosmetic_id: str | None = None,
        custom_name: str | None = None,
        skills: dict[str, int] | None = None,
        seed: int | None = None,
        implant_level: int = 1,
        augment_modules: list | None = None,
        wearer_level: int = 12,
        k2_available: bool = True,
        gadget_id: str | None = None,
    ) -> tuple[bool, str, dict | None]:
        if (blk := self._transit_blocked(None, pname, 'synthesis')) is not None:
            return False, blk[1], None
        fkey = str(frame_key or '').strip().lower()
        frame = CHASSIS_FRAMES.get(fkey)
        if frame is None:
            return False, f"{pname}: unknown frame '{frame_key}'.", None
        gkey = ''
        if fkey == 'gadget':
            gkey = str(gadget_id or 'overload').strip().lower()
            gmeta = GADGET_CATALOG.get(gkey)
            if gmeta is None or int(gmeta.get('phase') or 1) != 1:
                opts = ', '.join(g['gadget_id'] for g in list_phase1_gadgets())
                return False, f"{pname}: invalid or inactive gadget '{gadget_id}' (Phase 1 options: {opts}).", None
        imp_lvl = int(implant_level or 1)
        imp_mods: list = []
        if fkey == 'implant':
            if imp_lvl == 1 and str(cosmetic_id or '').strip().lower() in ('mk2', 'mk3'):
                imp_lvl = 2 if str(cosmetic_id).strip().lower() == 'mk2' else 3
            if imp_lvl not in IMPLANT_TIER_BASES:
                return False, f"{pname}: invalid implant level '{implant_level}' (expected 1, 2, or 3).", None
            imp_mods = list(augment_modules) if augment_modules is not None else [{'id': 'skill_chip', 'skill': 'treat_injury'}]
            ok_imp, err_imp, _ip, _iflags = build_implant_properties(
                imp_mods,
                level=wearer_level,
                implant_level=imp_lvl,
                k2_available=k2_available,
            )
            if not ok_imp:
                return False, f'{pname}: {err_imp}', None
            if not cosmetic_id:
                cosmetic_id = IMPLANT_TIER_BASES[imp_lvl]['cosmetic_id']
        ok_cos, err_cos, cos_meta = resolve_cosmetic_variant(fkey, cosmetic_id)
        if not ok_cos or cos_meta is None:
            return False, f'{pname}: {err_cos}', None

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            needed_kinds = frame['parts']
            picked: list[dict] = []
            if subcomponent_ids:
                if len(subcomponent_ids) != 3:
                    return False, f'{pname}: select exactly 3 sub-components.', None
                seen_ids = set()
                for idx, sid in enumerate(subcomponent_ids):
                    if sid in seen_ids:
                        return False, f'{pname}: duplicate sub-component {sid}.', None
                    seen_ids.add(sid)
                    sc = next((s for s in rec['subcomponents'] if s.get('sub_id') == sid), None)
                    if sc is None or sc.get('kind') != needed_kinds[idx]:
                        return False, f"{pname}: slot {idx + 1} requires '{needed_kinds[idx]}' sub-component.", None
                    picked.append(dict(sc))
            else:
                # Auto-pick best available sub-component for each required slot
                for kind in needed_kinds:
                    matches = sorted(
                        (s for s in rec['subcomponents'] if s.get('kind') == kind),
                        key=lambda s: int(s.get('quality') or 0),
                        reverse=True,
                    )
                    if not matches:
                        return False, f"{pname}: missing sub-component '{SUBCOMPONENT_RECIPES[kind]['name']}'.", None
                    picked.append(dict(matches[0]))

            cat = (catalyst_id or '').strip().lower() or None
            is_spec = self.has_specialization_for_frame(rec.get('specializations') or (), fkey)
            if cat:
                if cat not in RAID_CATALYSTS or int(rec['catalysts'].get(cat) or 0) < 1:
                    return False, f"{pname}: missing Raid Catalyst '{catalyst_id}'.", None
                if not is_spec:
                    req_specs = ' or '.join(self._matching_specs_for_frame(fkey) or ['matching profession'])
                    return False, (
                        f"{pname}: forging BoP {RAID_CATALYSTS[cat]['name']} ({frame['name']}) "
                        f"requires {req_specs} specialization. Learn it at a workbench first."
                    ), None

            ess = (essence_id or '').strip().lower() or None
            if ess:
                if ess not in AUGMENT_ESSENCES or int(rec['essences'].get(ess) or 0) < 1:
                    return False, f"{pname}: missing Essence '{essence_id}'.", None

            fk = (feat_key or '').strip().lower() or None
            if fk and fk not in IMPRINTABLE_FEATS:
                return False, f"{pname}: unknown imprint feat '{feat_key}'.", None

            avg_q = int(round(sum(int(sc.get('quality') or 400) for sc in picked) / 3.0))
            avg_stab = int(round(sum(int((sc.get('stats') or {}).get('stability', 500)) for sc in picked) / 3.0))
            # Check discovered variant bonus
            variant_bonus = 0
            for vslug in rec.get('schematics') or ():
                vspec = VARIANT_SCHEMATICS.get(vslug)
                if vspec and vspec['family'] == fkey:
                    variant_bonus = max(variant_bonus, int(vspec['bonus_q']))
            if cat:
                avg_q = min(1000, avg_q + int(RAID_CATALYSTS[cat]['quality_bonus']))
            avg_q = min(1000, avg_q + variant_bonus)
            start_stab = max(36, min(68, 34 + avg_stab // 30))
            start_q = max(250, min(920, int(avg_q * 0.72)))
            if is_spec:
                start_stab = min(78, start_stab + 10)
                start_q = min(940, start_q + 80)
            s_seed = int(seed if seed is not None else int(time.time() * 1000) % 1_000_000)
            spec_tag = ' [Specialist]' if is_spec else ''
            sess_ts = round(time.time(), 2)
            sess = {
                'player': pname,
                'frame_key': fkey,
                'frame_name': frame['name'],
                'sub_ids': [sc['sub_id'] for sc in picked],
                'subcomponents': picked,
                'catalyst_id': cat,
                'essence_id': ess,
                'feat_key': fk,
                'cosmetic_id': cos_meta['cosmetic_id'],
                'implant_level': imp_lvl if fkey == 'implant' else 0,
                'augment_modules': imp_mods if fkey == 'implant' else [],
                'wearer_level': int(wearer_level or 12),
                'k2_available': bool(k2_available),
                'gadget_id': gkey if fkey == 'gadget' else '',
                'custom_name': str(custom_name or '').strip()[:56],
                'skills': dict(skills or {'repair': 5, 'computer_use': 5, 'treat_injury': 4, 'demolitions': 4, 'awareness': 4}),
                'seed': s_seed,
                'turn': 1,
                'max_turns': 8,
                'progress': 0,
                'quality': start_q,
                'stability': start_stab,
                'stabilize_left': 2,
                'condition': build_turn_condition(s_seed, 1),
                'finished': False,
                'outcome': '',
                'corrupt_bonus_applied': False,
                'specialist': bool(is_spec),
                'started_at': sess_ts,
                'updated_at': sess_ts,
                'last_log': f'Loaded {picked[0]["name"]} + 2 modules{spec_tag} (Start Q{start_q}, Stab {start_stab}).',
            }
            self.sessions[pname.lower()] = sess
            return True, sess['last_log'], sess

    def prune_stale_sessions(self, *, now_ts: float | None = None, max_idle_sec: float = 1800.0) -> list[str]:
        """Abort idle or already-finished synthesis sessions so abandoned work orders reopen cleanly."""
        now = float(time.time() if now_ts is None else now_ts)
        cutoff = max(60.0, float(max_idle_sec))
        removed: list[str] = []
        for pkey, sess in list(self.sessions.items()):
            if not isinstance(sess, dict):
                self.sessions.pop(pkey, None)
                removed.append(pkey)
                continue
            last_ts = float(sess.get('updated_at') or sess.get('started_at') or 0.0)
            if sess.get('finished') or (last_ts > 0.0 and (now - last_ts) >= cutoff):
                ok, _ = self.abort_synthesis_session(pkey)
                if ok:
                    removed.append(pkey)
        return removed

    def abort_synthesis_session(self, pname: str) -> tuple[bool, str]:
        pkey = str(pname or '').strip().lower()
        sess = self.sessions.get(pkey)
        if not isinstance(sess, dict):
            return False, f'{pname}: no active Workbench Synthesis session to abort.'
        wo_id = str(sess.get('work_order_id') or '').strip()
        if wo_id:
            with self.lock:
                if not self._load_background_unlocked():
                    return False, 'Crafting paused. Work order retained for retry.'
                order = next((o for o in self.data.get('work_orders') or () if o.get('order_id') == wo_id), None)
                if (
                    isinstance(order, dict)
                    and order.get('status') == 'claimed'
                    and str(order.get('crafter') or '').lower() == pkey
                ):
                    order['status'] = 'open'
                    order['crafter'] = None
                    order['claimed_at'] = None
                    order['expires_at'] = None
                    if not self._save_background_unlocked():
                        return False, 'Crafting paused. Work order retained for retry.'
        if self.sessions.get(pkey) is sess:
            self.sessions.pop(pkey, None)
        return True, f'[WORKBENCH] {pname} aborted synthesis — all parts, catalysts & credits preserved.'

    def advance_synthesis_session(self, daemon, guest_entry: dict | None, pname: str, action: str) -> tuple[bool, str, dict | None]:
        if (blk := self._transit_blocked(daemon, pname, 'synthesis')) is not None:
            return False, blk[1], None
        act_low = str(action or '').strip().lower()
        if act_low in ('abort', 'cancel', 'quit'):
            ok_a, msg_a = self.abort_synthesis_session(pname)
            return ok_a, msg_a, None
        sess = self.sessions.get(pname.lower())
        if not isinstance(sess, dict):
            return False, f'{pname}: no active Workbench Synthesis session.', None
        if sess.get('finished'):
            self.sessions.pop(pname.lower(), None)
            return False, f'{pname}: stale synthesis session cleared — start a new forge when ready.', None
        ok, step_msg = _step_session_action(sess, action)
        if not ok:
            return False, step_msg, sess
        sess['updated_at'] = round(time.time(), 2)
        if not sess.get('finished'):
            return True, step_msg, sess

        # Completed session -> finalize outcome atomically!
        outcome = sess.get('outcome')
        if outcome in ('blowout', 'timeout'):
            self.sessions.pop(pname.lower(), None)
            return self._handle_failed_synthesis(daemon, guest_entry, pname, sess, step_msg)
        return self._finalize_forged_item(daemon, guest_entry, pname, sess)

    def _handle_failed_synthesis(self, daemon, guest_entry, pname: str, sess: dict, reason_msg: str) -> tuple[bool, str, dict | None]:
        """Consume sub-components on blow-out/timeout, keep BoP Raid Catalyst intact, and reset any claimed Work Order."""
        wo_id = str(sess.get('work_order_id') or '').strip()
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            sub_ids = set(sess.get('sub_ids') or ())
            rec['subcomponents'] = [s for s in rec['subcomponents'] if s.get('sub_id') not in sub_ids]
            if wo_id:
                order = next((o for o in self.data.get('work_orders') or () if o.get('order_id') == wo_id), None)
                if isinstance(order, dict) and order.get('status') == 'claimed':
                    order['status'] = 'open'
                    order['crafter'] = None
                    order['claimed_at'] = None
                    order['expires_at'] = None
            self._save_unlocked()
        cat = sess.get('catalyst_id')
        cat_note = (
            f" Work Order {wo_id} reopened cleanly with customer's BoP {RAID_CATALYSTS[cat]['name']} in escrow!"
            if wo_id and cat
            else (f" Your BoP {RAID_CATALYSTS[cat]['name']} was recovered intact!" if cat else '')
        )
        return False, f'[CRAFT FAILED] {pname}: {reason_msg}{cat_note}', sess

    @staticmethod
    def _deliver_forge_spec(daemon, recipient: str, spec: dict) -> tuple[bool, str]:
        if daemon is None or getattr(daemon, 'host', None) is None:
            return False, 'offline'
        try:
            net = daemon.host.state('netstatus') or {}
        except Exception:
            net = {}
        entry = None
        rlow = str(recipient or '').strip().lower()
        for cl in (net.get('clients') or ()):
            if str((cl or {}).get('name') or '').strip().lower() == rlow:
                entry = cl
                break
        if entry is None:
            return False, 'recipient_offline'
        tref = econ._target_ref(entry, recipient)
        b64 = base64.b64encode(json.dumps(spec, separators=(',', ':')).encode('utf-8')).decode('ascii')
        try:
            fres = daemon._sandbox_op('forge_item', tref, b64)
            if isinstance(fres, dict) and fres.get('ok'):
                return True, ''
            return False, 'forge_item_rejected'
        except RuntimeError as err:
            return False, str(err)

    def _finalize_forged_item(self, daemon, guest_entry: dict | None, pname: str, sess: dict) -> tuple[bool, str, dict | None]:
        fkey = sess['frame_key']
        frame = CHASSIS_FRAMES[fkey]
        quality = int(sess['quality'])
        stability = int(sess['stability'])
        attune_on = gear_attune_enabled(daemon)
        ess_req = sess.get('essence_id')
        tier_pre = derive_quality_tier(quality, stability)
        saber_grade, saber_dc = (
            derive_crystal_grade(quality, tier_pre, catalyst_id=sess.get('catalyst_id'))
            if fkey in ('lightsaber', 'shortsaber')
            else ('', 0)
        )
        if ess_req and tier_pre != 'Degraded':
            base_only_props, _, _ = derive_forged_properties(
                frame_key=fkey,
                quality=quality,
                stability=stability,
                subcomponents=sess['subcomponents'],
                catalyst_id=sess.get('catalyst_id'),
                essence_id=None,
                feat_key=None,
                gear_attunement_enabled=attune_on,
                gadget_id=sess.get('gadget_id') or None,
            )
            pre_step4 = base_only_props[:-3] if (tier_pre == 'Corrupted' and len(base_only_props) >= 3) else base_only_props
            ok_ess_fit, ess_fit_err, _ = check_essence_fit_cap(
                pre_step4,
                ess_req,
                frame_key=fkey,
                grade_dc=saber_dc,
                max_props=3 if tier_pre == 'Corrupted' else 5,
            )
            if not ok_ess_fit:
                self.sessions.pop(pname.lower(), None)
                return False, f'{pname}: {ess_fit_err} — inputs & credits preserved.', None

        imp_lvl = int(sess.get('implant_level') or 1) if fkey == 'implant' else 0
        imp_mods = list(sess.get('augment_modules') or ()) if fkey == 'implant' else []
        w_lvl = int(sess.get('wearer_level') or 12)
        k2_avail = bool(sess.get('k2_available', True))
        if fkey == 'implant' and not imp_mods:
            imp_mods = [{'id': 'skill_chip', 'skill': 'treat_injury'}]

        g_id = str(sess.get('gadget_id') or '').strip().lower() if fkey == 'gadget' else ''
        if fkey == 'gadget' and not g_id:
            g_id = 'overload'
        props, flags, tier = derive_forged_properties(
            frame_key=fkey,
            quality=quality,
            stability=stability,
            subcomponents=sess['subcomponents'],
            catalyst_id=sess.get('catalyst_id'),
            essence_id=ess_req,
            feat_key=sess.get('feat_key'),
            gear_attunement_enabled=attune_on,
            implant_modules=len(imp_mods),
            implant_level=imp_lvl or 1,
            augment_modules=imp_mods or None,
            wearer_level=w_lvl,
            k2_available=k2_avail,
            gadget_id=g_id or None,
        )
        wo_id = str(sess.get('work_order_id') or '').strip()
        gid = getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1'
        ok_cos, err_cos, cos_meta = resolve_cosmetic_variant(fkey, sess.get('cosmetic_id'), game_id=gid)
        if not ok_cos or cos_meta is None:
            self.sessions.pop(pname.lower(), None)
            return False, f'{pname}: {err_cos}', None
        resref = str(cos_meta['resref'])
        model_var = int(cos_meta['model_var'])
        tex_var = int(cos_meta.get('texture_var', -1))
        ok_pair, err_pair = validate_cosmetic_pair(
            fkey,
            resref,
            model_var,
            texture_var=(tex_var if tex_var >= 1 else None),
            game_id=gid,
        )
        if not ok_pair:
            self.sessions.pop(pname.lower(), None)
            return False, f'{pname}: {err_pair}', None
        set_planet_counts: dict[str, int] = {}
        for sc in (sess.get('subcomponents') or ()):
            pl = _canonical_set_planet(str((sc or {}).get('planet') or ''))
            if pl:
                set_planet_counts[pl] = set_planet_counts.get(pl, 0) + 1
        if set_planet_counts:
            set_planet = min(set_planet_counts.items(), key=lambda kv: (-kv[1], kv[0]))[0]
        else:
            z_planet = str(getattr(getattr(daemon, 'zone', None), 'planet', '') or '')
            set_planet = _canonical_set_planet(z_planet)
        tref = econ._target_ref(guest_entry, pname)

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            sub_ids = list(sess.get('sub_ids') or ())
            removed_subs = [s for s in rec['subcomponents'] if s.get('sub_id') in sub_ids]
            if len(removed_subs) != 3:
                self.sessions.pop(pname.lower(), None)
                return False, f'{pname}: sub-components changed before finalizing — craft aborted.', None

            order = None
            recipient = pname
            fee = int(frame['base_cost'])
            cat = sess.get('catalyst_id')
            ess = sess.get('essence_id')
            def _release_wedged_session() -> None:
                self.sessions.pop(pname.lower(), None)
                if wo_id and order is not None and order.get('status') == 'claimed':
                    order['status'] = 'open'
                    order['crafter'] = None
                    order['claimed_at'] = None
                    order['expires_at'] = None
                    try:
                        self._save_unlocked()
                    except Exception:
                        pass

            if wo_id:
                order = next((o for o in self.data.get('work_orders') or () if o.get('order_id') == wo_id), None)
                if not isinstance(order, dict) or order.get('status') != 'claimed' or str(order.get('crafter') or '').lower() != pname.lower():
                    self.sessions.pop(pname.lower(), None)
                    return False, f'{pname}: Work Order {wo_id} claim is no longer active.', None
                recipient = str(order['customer'])
                fee = 0  # Customer already escrowed fee + BoP Catalyst + optional essence
            else:
                if cat and int(rec['catalysts'].get(cat) or 0) < 1:
                    _release_wedged_session()
                    return False, f'{pname}: Raid Catalyst no longer in stock.', None
                if ess and int(rec['essences'].get(ess) or 0) < 1:
                    _release_wedged_session()
                    return False, f'{pname}: Augment Essence no longer in stock.', None

                if guest_entry is not None and daemon is not None:
                    try:
                        credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
                    except RuntimeError as err:
                        _release_wedged_session()
                        return False, f'{pname}: cannot verify wallet ({err}).', None
                    if credits < fee:
                        _release_wedged_session()
                        return False, f'{pname}: need {fee} cr assembly fee (have {credits} cr).', None
                    try:
                        daemon._sandbox_op('grant', tref, 0, -fee, '-')
                    except RuntimeError as err:
                        _release_wedged_session()
                        return False, f'{pname}: fee deduction failed ({err}).', None

            craft_id = self._alloc_craft_id_unlocked()
            custom_name = str(sess.get('custom_name') or '').strip()
            if not custom_name:
                if fkey == 'gadget' and g_id in GADGET_CATALOG:
                    custom_name = f"{tier} {GADGET_CATALOG[g_id]['name']} Wrist Gadget"[:56]
                else:
                    custom_name = format_graded_saber_name(
                        fkey, tier, quality, catalyst_id=cat, essence_id=ess,
                    )
            maker_mark = (
                f'Forged by {pname} for {recipient} - Q{quality}'[:64]
                if wo_id
                else f'Forged by {pname} - Q{quality}'[:64]
            )

            spec = {
                'resref': resref,
                'craft_id': craft_id,
                'name': custom_name,
                'maker_mark': maker_mark,
                'durability': 100,
                'flags': flags,
                'model_var': model_var,
                'equip': False,
                'props': props,
            }
            if tex_var >= 1:
                spec['texture_var'] = tex_var
            if set_planet:
                spec['set_planet'] = set_planet

            if wo_id:
                delivered_live, _ = self._deliver_forge_spec(daemon, recipient, spec)
                if not delivered_live:
                    qlist = list(self.data['pending_deliveries'].get(recipient.lower()) or [])
                    qlist.append(spec)
                    self.data['pending_deliveries'][recipient.lower()] = qlist
            elif daemon is not None:
                b64 = base64.b64encode(json.dumps(spec, separators=(',', ':')).encode('utf-8')).decode('ascii')
                try:
                    fres = daemon._sandbox_op('forge_item', tref, b64)
                    if not isinstance(fres, dict) or not fres.get('ok'):
                        raise RuntimeError('forge_item rejected spec')
                except RuntimeError as err:
                    if guest_entry is not None:
                        try:
                            daemon._sandbox_op('grant', tref, 0, fee, '-')
                        except RuntimeError:
                            pass
                    _release_wedged_session()
                    return False, f'{pname}: forging failed ({err}) — inputs & credits preserved.', None

            # Commit material consumption only AFTER engine delivery/escrow persistence
            rec['subcomponents'] = [s for s in rec['subcomponents'] if s.get('sub_id') not in sub_ids]
            if wo_id and order is not None:
                payout = int(order['fee'])
                self.data['pending_payouts'][pname.lower()] = int(self.data['pending_payouts'].get(pname.lower()) or 0) + payout
                order['status'] = 'completed'
                order['craft_id'] = craft_id
                order['completed_at'] = time.time()
            else:
                if cat:
                    rec['catalysts'][cat] = int(rec['catalysts'].get(cat) or 0) - 1
                if ess:
                    rec['essences'][ess] = int(rec['essences'].get(ess) or 0) - 1

            gmeta_led = GADGET_CATALOG.get(g_id) if (fkey == 'gadget' and g_id) else None
            gp_lvl_led = gadget_power_level(int(gmeta_led['base_level']), quality, tier, catalyst_id=cat) if gmeta_led else 0
            ledger_entry = {
                'craft_id': craft_id,
                'owner': recipient,
                'maker': pname,
                'bound_to': recipient if (wo_id or cat) else '',
                'work_order_id': wo_id or '',
                'frame_key': fkey,
                'cosmetic_id': cos_meta['cosmetic_id'],
                'texture_var': tex_var,
                'set_planet': set_planet,
                'resref': resref,
                'name': custom_name,
                'maker_mark': maker_mark,
                'quality': quality,
                'tier': tier,
                'stability': stability,
                'flags': flags,
                'catalyst_id': cat or '',
                'essence_id': ess or '',
                'feat_key': sess.get('feat_key') or '',
                'subcomponents': [dict(sc) for sc in (sess.get('subcomponents') or ())],
                'crystal_grade': saber_grade,
                'crystal_dc': saber_dc,
                'implant_level': imp_lvl,
                'implant_modules': len(imp_mods),
                'augment_modules': imp_mods,
                'install_dc': implant_install_dc(quality, tier, catalyst_id=cat) if fkey == 'implant' else 0,
                'installed': False,
                'installed_by': '',
                'install_retry_until': 0.0,
                'gadget_id': g_id,
                'gadget_row': int(gmeta_led['row']) if gmeta_led else 0,
                'gadget_power_level': gp_lvl_led,
                'gadget_point_cost': gadget_point_cost(gp_lvl_led) if gmeta_led else 0,
                'gadget_concentration': bool(gmeta_led['concentration']) if gmeta_led else False,
                'gadget_primer': str(gmeta_led['tech_primer']) if gmeta_led else '',
                'requires_attunement': bool(flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT),
                'attune_cost': gear_attune_cost(tier=tier, quality=quality, catalyst_id=cat),
                'attuned': False,
                'attuned_by': '',
                'attuned_at': 0.0,
                'pending_attune_by': '',
                'durability': 100,
                'props': props,
                'forge_spec': spec,
                'material_value': int(order['fee']) if (wo_id and order is not None) else fee,
            }
            self.data['crafted_ledger'][craft_id] = ledger_entry
            self._save_unlocked()
            self.sessions.pop(pname.lower(), None)

        if wo_id and order is not None:
            delivery_note = 'delivered live' if (daemon is not None and delivered_live) else 'queued for login collection'
            return True, (
                f"[WORK ORDER] {pname} completed {wo_id}: {custom_name} ({craft_id}, Q{quality}, {tier}, "
                f"BoP -> {recipient}, {delivery_note})! Collect the {order['fee']} cr payout at a workbench."
            ), ledger_entry
        return True, f"[FORGED] {pname} crafted {custom_name} ({craft_id}, Q{quality}, {tier}) — {len(props)} stats!", ledger_entry
