"""Player records: loading, saving, vault snapshots and eviction."""
from __future__ import annotations

from pathlib import Path
import json
import os
import threading
import time
from . import (
    admission,
    alignment,
    party_delivery,
    profile_refresh,
    profile_writes,
    ship_delivery,
    travel_profiles,
    vaults,
)
from .. import destiny as destiny_mod
from .. import mmo_ship_fleet as fleet_mod
from .. import origins as origins_mod
from .. import sandbox as sandbox_mod


class PlayerRecordsMixin:
    """Player records: loading, saving, vault snapshots and eviction."""

    def _evict_player(self, gname, *, transferring: bool = False):
        if not gname:
            return
        prev_cid = self._active_client_cids.pop(gname, None)
        self._clear_pending_menus_for(gname, cid=prev_cid, invoke_dismiss=True)
        if hasattr(self, 'craft_mgr') and hasattr(self.craft_mgr, 'abort_synthesis_session'):
            try:
                self.craft_mgr.abort_synthesis_session(gname)
            except Exception:
                pass
        partner = self.trade_mgr.clear_player(gname)
        if partner:
            self._say(f"[TRADE] Trade between {gname} and {partner} cancelled (player left zone).")
        self.whisper_mgr.clear_player(gname)
        if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
            self.merc_mgr.dismiss_for_owner(self, gname, target='all', force=True)
        if hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None:
            self.holodeck_mgr.on_player_leave(self, gname)
        self._prev_guest_hp.pop(gname, None)
        self._last_combat_hit.pop(gname, None)
        self._despawn_personal_champion(gname)
        for qid, sp in list((getattr(self, 'dq_spawns', None) or {}).items()):
            if isinstance(sp, dict) and str(sp.get('owner') or '').lower() == gname.lower():
                if hasattr(self, '_despawn_dynamic_quest_props'):
                    self._despawn_dynamic_quest_props(qid)
                else:
                    self.dq_spawns.pop(qid, None)
        self._leave_party_by_name(gname, silent=True, evicting=True)
        if not transferring and hasattr(self, 'ops_mgr'):
            self.ops_mgr.prune_player(gname)
        self.party_invites.pop(gname, None)
        self._medbay_grace_until.pop(gname, None)
        party_delivery.forget(self, gname)
        alignment.forget(self, gname)
        self._synced_sanctuary.pop(gname, None)
        self._synced_ffa.pop(gname, None)
        self._synced_order.pop(gname, None)
        self._synced_align_pvp.pop(gname, None)
        ship_delivery.forget(self, gname)
        self._synced_contestant.pop(gname, None)
        self._beacon_contestant_until.pop(gname, None)
        self._zone_entry_grace_sent.discard(gname)
        self._tech_cd.pop(gname, None)
        self._active_guest_names.discard(gname)
        self._dirty_players.discard(gname)
        self._recently_evicted[gname] = time.monotonic() + 5.0
        self.players.pop(gname, None)
        self._profile_versions.pop(gname, None)
        self._initialized_profiles.pop(gname, None)
        self._downed_players.pop(gname, None)
        resume_att = getattr(self, '_resume_attempted', None)
        if isinstance(resume_att, dict):
            resume_att.pop(gname.lower(), None)
        pending_onb = getattr(self, '_pending_resume_onboarding', None)
        if isinstance(pending_onb, dict):
            pending_onb.pop(gname, None)
        deferred_res = getattr(self, '_deferred_resume_players', None)
        if isinstance(deferred_res, set):
            deferred_res.discard(gname)
        paused_res = getattr(self, '_paused_resume_players', None)
        if isinstance(paused_res, set):
            paused_res.discard(gname)
        pending_arr = getattr(self, '_pending_arrival_onboarding', None)
        if isinstance(pending_arr, set):
            pending_arr.discard(gname)
        active_sess = getattr(self, '_active_client_sessions', None)
        evicted_sess = active_sess.pop(gname, None) if isinstance(active_sess, dict) else None
        ev_map = getattr(self, '_evicted_sessions', None)
        if isinstance(ev_map, dict):
            if evicted_sess is not None:
                ev_map[gname] = evicted_sess
            else:
                ev_map.pop(gname, None)
        admission._pop_folded(getattr(self, '_stale_gateway_vault_sessions', None), gname)
        admission._pop_folded(getattr(self, '_stale_gateway_vault_blocked', None), gname)

    def sync_vault_snapshots(self, filter_name: str = '', *, clients=None, check_transfer=None,
                             captured=None, skip_names=()) -> int:
        """Save only active native snapshots whose clients stayed connected through export."""
        auto_skip = (
            self._skip_vault_sync_names()
            if (not check_transfer and hasattr(self, '_skip_vault_sync_names'))
            else set()
        )
        skip_set = set(skip_names or ()) | auto_skip
        if self._held_profiles:
            if clients is None or filter_name:
                return 0
            return admission.save_uncontested(self, clients, skip_names=skip_set)
        if check_transfer:
            clients, _ = check_transfer()
        try:
            before = vaults.roster(clients) if clients is not None else vaults.active(self.host)
            now = time.monotonic()
            selected = {name: session for name, session in before.items()
                        if name not in skip_set
                        and (not filter_name or name.casefold() == filter_name.strip().casefold())
                        and not admission.recently_evicted(self, name, now=now)}
            if not selected:
                return 0
            # Adopt newer clean profiles before export. Never refresh past a
            # concurrent change once the native host has supplied its snapshot.
            for name in list(selected):
                try:
                    travel_profiles.read(self, name)
                except travel_profiles.Paused:
                    if check_transfer:
                        raise
                    del selected[name]
            if not selected:
                return 0
            snapshots = vaults.capture(self, selected, filtered=bool(filter_name))
            if not check_transfer and vaults.active(self.host) != before:
                return 0
        except travel_profiles.Paused:
            if check_transfer:
                raise
            return 0
        except (AttributeError, KeyError, TypeError, ValueError, RuntimeError, OSError):
            return 0
        if check_transfer and vaults.roster(check_transfer()[0]) != before:
            return 0
        try:
            vaults.persist(self, snapshots, check_revision=True)
        except travel_profiles.Paused:
            if check_transfer:
                raise
            # The entire batch was rolled back. Revalidate the remaining live
            # sessions individually, without ever retrying the conflicted row.
            if filter_name or not (self._held_profiles or self._weekly_refresh_required):
                return 0
            try:
                live = self.host.state('netstatus')['clients']
                if vaults.roster(live) != before:
                    return 0
            except (AttributeError, KeyError, TypeError, ValueError, RuntimeError, OSError):
                return 0
            return admission.save_uncontested(self, live, skip_names=skip_set)
        except vaults.OwnerConflict:
            self.events.append('[VAULT] Ambiguous character ownership. Previous snapshot retained.')
            return 0
        if captured is not None:
            captured.update(snapshots)
        if not filter_name:
            self._last_vault_sync = time.monotonic()
        return len(snapshots)

    def import_player_vault(self, name: str, *, require_ack=False, expected=None, check_transfer=None) -> bool:
        """Seed exactly one stored native record. Never fill in missing fields from a cache."""
        store = getattr(self, 'cluster_store', None)
        if check_transfer and store is None:
            return False
        if store is not None:
            key, tok, b64 = self._call_store(store.load_vault_record_unlocked, store.load_vault_record, name)
        else:
            prec = self._ensure_player(name, refresh_from_disk=True)
            key = prec.get('vault_connection') or name
            tok, b64 = str(prec.get('owner_token') or ''), prec.get('vault_b64')
        if not vaults.valid(key, tok, b64) or (expected is not None and expected != (key, tok)):
            return False
        if check_transfer:
            check_transfer()
        elif store is not None:
            # Startup imports native records only. The profile may be a
            # placeholder during market recovery and must not be refreshed.
            if admission.held(self, name) or name in self._weekly_refresh_required:
                return False
            prec = self.players.get(name)
        try:
            res = self._sandbox_op('vault_import', key, tok, b64)
            if require_ack:
                accepted = res.get('ok') is True and res.get('name') == key and res.get('token') == tok
            else:
                accepted = bool((res or {}).get('ok', True))
        except Exception as exc:
            self._log_vault_refusal(name, exc)
            return False
        if accepted:
            if check_transfer:
                check_transfer()
                # A traveller must not refresh an existing destination profile from disk.
                prec = self.players.get(name)
            if prec is not None:
                prec.update(owner_token=tok, vault_b64=b64, vault_connection=key)
        return accepted

    def _log_vault_refusal(self, name: str, exc: Exception) -> None:
        """#275: the world refused the saved character, so the player arrives with a fresh one. Admins hear why."""
        why = str(exc or '').rsplit('vault_import:', 1)[-1].strip() or 'no reason given'
        log_admin = getattr(self, '_log_admin', None)
        if callable(log_admin):
            log_admin(f"[VAULT] {self.zone.zone_id} refused {name}'s saved character ({why[:100]}); "
                      'they arrive with a fresh one.')

    def _players_path(self):
        return self.server_dir / 'players.json'

    def _players_backup_path(self):
        return self.server_dir / 'players.json.bak'

    @staticmethod
    def _read_json_dict(path: Path):
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def _call_store(self, unlocked_fn, locked_fn, *args, **kwargs):
        store = self.cluster_store
        lock = self.shared_players_lock
        if lock is not None:
            lock.acquire()
            try:
                if store.lock is lock:
                    return unlocked_fn(*args, **kwargs)
                return locked_fn(*args, **kwargs)
            finally:
                lock.release()
        return locked_fn(*args, **kwargs)

    def _load_players(self):
        self._profile_versions = {}
        self._initialized_profiles = {}
        self._weekly_refresh_required = set()
        store = getattr(self, 'cluster_store', None)
        if store is not None:
            return self._call_store(
                store.load_all_players_unlocked,
                store.load_all_players,
                include_vaults=True,
                versions=self._profile_versions,
            )
        p = self._players_path()
        bak = self._players_backup_path()
        lock = self.shared_players_lock
        if lock is not None:
            lock.acquire()
        try:
            data = self._read_json_dict(p)
            if data is not None:
                return data
            bdata = self._read_json_dict(bak)
            if bdata is not None:
                try:
                    self.events.append('[VAULT] Recovered character vaults from players.json.bak after corrupt primary file.')
                    self.events = self.events[-20:]
                except Exception:
                    pass
                return bdata
            return {}
        finally:
            if lock is not None:
                lock.release()

    def _save_combat_rewards(self, recipients):
        if not self._weekly_refresh_required or self.cluster_store is None:
            return self._save_players()
        # An unrelated weekly hold must not interrupt a kill. Keep the ordinary
        # flush's per-character conflict handling, even with several recipients.
        names = {admission.character(c) for c in recipients}
        ready = {n: self.players[n] for n in names if n in self.players and not admission.paused(self, n)}
        conflicts = profile_writes.flush(self, ready, targeted=False)
        self._dirty_players.difference_update(ready.keys() - conflicts)
        if conflicts:
            raise travel_profiles.Paused('Profile conflict. Save paused pending reconciliation.')

    def _save_players(self, names=None, *, write_vaults: bool = False, transaction_versions=None, allow_stale_gateway: bool = False):
        store = getattr(self, 'cluster_store', None)
        if store is not None:
            target_names = set(names) if names is not None else (set(self._dirty_players) | set(self._active_guest_names))
            held = {name for name in target_names if admission.held(self, name)}
            if held and names is not None:
                raise vaults.OwnerConflict('Character ownership unresolved')
            target_names -= held
            blocked_transit = (
                set()
                if allow_stale_gateway
                else {name for name in target_names if admission.stale_gateway(self, name)}
            )
            if blocked_transit and names is not None:
                raise vaults.OwnerConflict('Character in gateway transit')
            target_names -= blocked_transit
            # A conflict whose reload failed must not turn into a stale autosave.
            blocked = target_names & self._weekly_refresh_required
            if blocked and names is not None:
                raise RuntimeError('Weekly reward conflict requires profile refresh before saving')
            conflicts = set()
            subset = {pname: self.players[pname] for pname in target_names - blocked if pname in self.players}
            if subset and transaction_versions is not None:
                # Caller owns the store transaction. A shared Lock need not be reentrant.
                store.save_players_unlocked(subset, write_vaults=write_vaults, versions=transaction_versions)
            elif subset and not write_vaults:
                conflicts = profile_writes.flush(self, subset, targeted=names is not None)
                target_names -= conflicts
            elif subset:
                self._call_store(
                    store.save_players_unlocked,
                    store.save_players,
                    subset,
                    write_vaults=write_vaults,
                    versions=self._profile_versions,
                )
            if blocked:
                raise RuntimeError('Weekly reward conflict requires profile refresh before saving')
            if names is None:
                self._dirty_players.difference_update(target_names)
                if not self._dirty_players:
                    self._tick_save_pending = False
            if conflicts:
                # Bulk callers can issue an external grant after this returns.
                raise travel_profiles.Paused('Profile conflict. Save paused pending reconciliation.')
            return
        p = self._players_path()
        bak = self._players_backup_path()
        lock = self.shared_players_lock
        if lock is not None:
            lock.acquire()
        tmp_path = None
        bak_tmp = None
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            primary_existing = self._read_json_dict(p)
            if primary_existing is not None:
                existing = primary_existing
            else:
                if p.is_file():
                    try:
                        raw_bytes = p.read_bytes()
                        if raw_bytes.strip():
                            corrupt_path = p.with_name(f'players.json.corrupt.{int(time.time())}')
                            if not corrupt_path.exists():
                                corrupt_path.write_bytes(raw_bytes)
                    except OSError:
                        pass
                backup_existing = self._read_json_dict(bak)
                existing = backup_existing if backup_existing is not None else {}
            merged = dict(existing)
            target_names = set(names) if names is not None else (set(self._dirty_players) | set(self._active_guest_names))
            blocked_transit = (
                set()
                if allow_stale_gateway
                else {name for name in target_names if admission.stale_gateway(self, name)}
            )
            if blocked_transit and names is not None:
                raise vaults.OwnerConflict('Character in gateway transit')
            target_names -= blocked_transit
            for pname in target_names:
                if pname in self.players:
                    merged[pname] = self.players[pname]
            payload = json.dumps(merged, indent=2)
            nonce = f'{os.getpid()}.{threading.get_ident()}'
            if primary_existing is not None:
                bak_tmp = p.with_name(f'players.json.bak.{nonce}.tmp')
                with bak_tmp.open('w', encoding='utf-8') as bf:
                    bf.write(json.dumps(primary_existing, indent=2))
                    bf.flush()
                    os.fsync(bf.fileno())
                os.replace(bak_tmp, bak)
                bak_tmp = None
            tmp_path = p.with_name(f'players.json.{nonce}.tmp')
            with tmp_path.open('w', encoding='utf-8') as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, p)
            tmp_path = None
            if names is None:
                self._dirty_players.clear()
        finally:
            for orphan in (tmp_path, bak_tmp):
                if orphan is not None:
                    try:
                        orphan.unlink(missing_ok=True)
                    except OSError:
                        pass
            if lock is not None:
                lock.release()

    @staticmethod
    def _new_player_record(name):
        return dict(
            name=name,
            class_key='',
            district='',
            starter_kit_granted=False,
            granted_kits=[],
            granted_items=[],
            drops_received=0,
            faction='freelancer',
            rank='Spacer',
            awakened=False,
            affiliations=[],
            reputation={},
            faction_ranks={},
            unlocked_perks=[],
            hidden_completed=[],
            active_faction_quest=None,
            xp_granted=0,
            credits_granted=0,
            quests_completed=0,
            active_quest=None,
            last_level=1,
            alignment=50,
            pvp_ffa=False,
            pvp_align=False,
            pvp_kills=0,
            pvp_deaths=0,
            bounty_credits=0,
            owner_token='',
            vault_b64='',
            flashpoint_clears=0,
            uniques_earned=[],
            nonforce_spec='',
            starter_feats_granted=False,
            ship_planet=sandbox_mod.DEFAULT_HUB_ZONE_ID,
            last_zone='',
            align_light_boon=0,
            align_dark_boon=0,
            align_mastery_spell=0,
            pending_entry_zone='',
            pending_entry_waypoint='',
            unlocked_ships=['ship_ebon_hawk'],
            active_ship_hull='ship_ebon_hawk',
            ship_guest_invites=[],
            visiting_ship_owner='',
            ship_staging={},
            ship_last_jump_at={},
            ship_fuel_escrow=0,
            ship_crew={},
            ship_upgrades={},
            ship_missions=[],
            party_id=0,
            party_leader='',
            origin_chosen=False,
            starting_zone='',
            background='',
            background_skill_pick='',
            background_offered=False,
            background_seeded=False,
            destiny=destiny_mod.default_state(),
            active_dynamic_quests=[],
            dynamic_quests_completed=0,
            influence=0,
            npc_opinions={},
            bank_credits=0,
            bank_items=[],
            guild_tag='',
            last_death_recap='',
            raid_attunements=[],
            raid_trophies=[],
            raid_titles=[],
            fp_enclave_mastery=False,
            raid_clears=0,
        )

    @staticmethod
    def _apply_defaults(rec):
        rec.setdefault('granted_items', [])
        rec.setdefault('raid_attunements', [])
        rec.setdefault('raid_trophies', [])
        rec.setdefault('raid_titles', [])
        rec.setdefault('fp_enclave_mastery', False)
        rec.setdefault('raid_clears', 0)
        rec.setdefault('affiliations', [])
        rec.setdefault('reputation', {})
        rec.setdefault('faction_ranks', {})
        rec.setdefault('unlocked_perks', [])
        rec.setdefault('hidden_completed', [])
        rec.setdefault('active_faction_quest', None)
        rec.setdefault('alignment', 50)
        rec.setdefault('align_light_boon', 0)
        rec.setdefault('align_dark_boon', 0)
        rec.setdefault('align_mastery_spell', 0)
        rec.setdefault('pvp_ffa', False)
        rec.setdefault('pvp_align', False)
        rec.setdefault('pvp_kills', 0)
        rec.setdefault('pvp_deaths', 0)
        rec.setdefault('bounty_credits', 0)
        rec.setdefault('owner_token', '')
        rec.setdefault('vault_b64', '')
        rec.setdefault('flashpoint_clears', 0)
        rec.setdefault('uniques_earned', [])
        rec.setdefault('nonforce_spec', '')
        rec.setdefault('starter_feats_granted', False)
        rec.setdefault('ship_planet', sandbox_mod.DEFAULT_HUB_ZONE_ID)
        rec.setdefault('last_zone', '')
        rec.setdefault('pending_entry_zone', '')
        rec.setdefault('pending_entry_waypoint', '')
        rec.setdefault('unlocked_ships', ['ship_ebon_hawk'])
        rec.setdefault('active_ship_hull', 'ship_ebon_hawk')
        rec.setdefault('ship_guest_invites', [])
        rec.setdefault('visiting_ship_owner', '')
        fleet_mod.ensure_fleet_fields(rec)
        rec.setdefault('party_id', 0)
        rec.setdefault('party_leader', '')
        rec.setdefault('origin_chosen', False)
        rec.setdefault('starting_zone', '')
        origins_mod.ensure_origin_fields(rec)
        destiny_mod.ensure_destiny_fields(rec)
        rec.setdefault('active_dynamic_quests', [])
        rec.setdefault('dynamic_quests_completed', 0)
        rec.setdefault('influence', 0)
        rec.setdefault('npc_opinions', {})
        rec.setdefault('bank_credits', 0)
        rec.setdefault('bank_items', [])
        rec.setdefault('guild_tag', '')
        rec.setdefault('last_death_recap', '')

    def _ensure_player(self, name, *, refresh_from_disk=False, mark_dirty=False, include_vault=False,
                       weekly_retry=False):
        if admission.held(self, name):
            raise vaults.OwnerConflict('Character ownership unresolved')
        cur = self.players.get(name)
        rec = None if refresh_from_disk else cur
        if rec is None:
            store = getattr(self, 'cluster_store', None)
            disk_row = None
            if store is not None and refresh_from_disk and not include_vault:
                disk_row = profile_refresh.refresh(self, name, cur, weekly_retry=weekly_retry)
                if weekly_retry:
                    self._weekly_refresh_required.discard(name)
            elif store is not None:
                disk_row = self._call_store(
                    store.load_player_unlocked,
                    store.load_player,
                    name,
                    # A newly cached character must carry its native binding for
                    # the next refresh, even on an area that has never hosted it.
                    include_vault=include_vault or cur is None,
                    versions=self._profile_versions,
                )
            else:
                disk = self._load_players()
                if name in disk and isinstance(disk[name], dict):
                    disk_row = disk[name]
            if isinstance(disk_row, dict):
                self._weekly_refresh_required.discard(name)
                if isinstance(cur, dict):
                    prev_vault = str(cur.get('vault_b64') or '')
                    prev_tok = str(cur.get('owner_token') or '')
                    prev_key = cur.get('vault_connection') or name
                    cur.clear()
                    cur.update(disk_row)
                    if not include_vault and prev_vault and not cur.get('vault_b64'):
                        cur.update(owner_token=prev_tok, vault_b64=prev_vault, vault_connection=prev_key)
                    rec = cur
                else:
                    rec = disk_row
                    self.players[name] = rec
            elif isinstance(cur, dict):
                rec = cur
        if rec is None:
            rec = self._new_player_record(name)
            self.players[name] = rec
            self._dirty_players.add(name)
        else:
            profile_refresh.initialize(self, name, rec, self._apply_defaults)
        if mark_dirty:
            self._dirty_players.add(name)
        return rec
