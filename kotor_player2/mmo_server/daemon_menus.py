"""Menus sent to players' screens, their expiry, and redirecting guests."""
from __future__ import annotations

import base64
import json
import time
from .. import sandbox, settings_page

from . import admission, transit, travel_profiles, vaults
from .menu_actions import _BoundMenuActions


class RemoteMenusMixin:
    """Menus sent to players' screens, their expiry, and redirecting guests."""

    @staticmethod
    def _invoke_menu_dismiss(entry) -> None:
        cb = getattr(entry, 'on_dismiss', None)
        if callable(cb):
            try:
                cb()
            except Exception:
                pass

    def _clear_pending_menus_for(self, player_name: str = '', cid=None, *, invoke_dismiss: bool = True) -> int:
        p_low = str(player_name or '').strip().lower()
        cid_int = None
        if cid is not None:
            try:
                cid_int = int(cid)
            except (TypeError, ValueError):
                cid_int = None
        to_drop = []
        for k, entry in list(self._pending_menus.items()):
            matched = False
            if cid_int is not None and k == cid_int:
                matched = True
            elif p_low and isinstance(k, str) and k.strip().lower() == p_low:
                matched = True
            elif isinstance(entry, _BoundMenuActions):
                if p_low and entry.player_name.lower() == p_low:
                    matched = True
                elif cid_int is not None and entry.cid == cid_int:
                    matched = True
            if matched:
                to_drop.append(k)
        for k in to_drop:
            removed = self._pending_menus.pop(k, None)
            if invoke_dismiss and removed is not None:
                self._invoke_menu_dismiss(removed)
        return len(to_drop)

    def _prune_expired_menus(self, now: float) -> None:
        expired_keys = [
            k
            for k, entry in list(self._pending_menus.items())
            if isinstance(entry, _BoundMenuActions)
            and entry.ttl > 0.0
            and (now - entry.created_at) > entry.ttl
        ]
        for k in expired_keys:
            removed = self._pending_menus.pop(k, None)
            if removed is not None:
                self._invoke_menu_dismiss(removed)

    def _latest_clients(self):
        try:
            net = self.host.state('netstatus')
            return list((net or {}).get('clients') or ())
        except Exception:
            return []

    def send_remote_menu(
        self,
        client_ref,
        spec: dict,
        actions: list,
        *,
        player_name: str = '',
        origin_pos=None,
        ttl: float = 120.0,
        max_dist: float | None = 20.0,
        menu_kind: str = '',
        on_dismiss=None,
    ) -> bool:
        """Validate `ModMenuSpec` invariants (`settings_page._validate_spec`) and push to guest HUD."""
        clean_spec = dict(spec)
        clean_spec['button'] = settings_page._clip_utf8(clean_spec.get('button') or 'Menu', 24).strip() or 'Menu'
        clean_spec['title'] = settings_page._clip_utf8(clean_spec.get('title') or 'Menu', 40).strip() or 'Menu'
        clean_spec['back'] = settings_page._clip_utf8(clean_spec.get('back') or 'Close', 16).strip() or 'Close'
        clean_spec['text'] = settings_page._wrap_desc(str(clean_spec.get('text') or '').splitlines() or [''])
        clean_spec['rows'] = [
            settings_page._clip_utf8(r, 64).strip() or '-'
            for r in (clean_spec.get('rows') or ())[:5]
        ]
        settings_page._validate_spec(clean_spec)
        payload = json.dumps(clean_spec, separators=(',', ':'), ensure_ascii=True).encode('utf-8')
        b64 = base64.b64encode(payload).decode('ascii')
        try:
            key = int(client_ref)
            int_cid = key
        except (TypeError, ValueError):
            key = str(client_ref)
            int_cid = None

        resolved_name = str(player_name or '').strip()
        resolved_pos = origin_pos
        def _resolve_from_clients(pool) -> bool:
            nonlocal resolved_name, resolved_pos, int_cid
            for c in pool:
                if not isinstance(c, dict):
                    continue
                cname = str((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
                c_cid = c.get('id')
                hit = (int_cid is not None and c_cid is not None and int(c_cid) == int_cid) or (
                    resolved_name and cname.lower() == resolved_name.lower()
                ) or (
                    not resolved_name and isinstance(key, str) and cname.lower() == key.lower()
                )
                if hit:
                    if not resolved_name:
                        resolved_name = cname
                    if resolved_pos is None:
                        pos = (c.get('guest') or {}).get('position')
                        if isinstance(pos, (list, tuple)) and len(pos) >= 2:
                            resolved_pos = (
                                float(pos[0]),
                                float(pos[1]),
                                float(pos[2]) if len(pos) >= 3 else 0.0,
                            )
                    if int_cid is None and c_cid is not None:
                        try:
                            int_cid = int(c_cid)
                        except (TypeError, ValueError):
                            pass
                    return True
            return False

        if not resolved_name or resolved_pos is None:
            found = bool(self._latest_clients_cache and _resolve_from_clients(self._latest_clients_cache))
            if not found:
                _resolve_from_clients(self._latest_clients())
        if not resolved_name and int_cid is not None:
            for pname, pcid in self._active_client_cids.items():
                if pcid == int_cid:
                    resolved_name = pname
                    break
        if not resolved_name and isinstance(key, str):
            resolved_name = key
        if admission.service_blocked(self, resolved_name) or admission.service_blocked_target(self, client_ref):
            return False

        prev_entry = self._pending_menus.get(key)
        if isinstance(prev_entry, _BoundMenuActions):
            new_kind = str(menu_kind or '').strip()
            same_owner = bool(
                resolved_name
                and prev_entry.player_name
                and prev_entry.player_name.lower() == resolved_name.lower()
            )
            if not (same_owner and new_kind and prev_entry.menu_kind == new_kind):
                self._invoke_menu_dismiss(prev_entry)

        self._pending_menus[key] = _BoundMenuActions(
            actions or (),
            cid=int_cid,
            player_name=resolved_name,
            created_at=time.monotonic(),
            ttl=float(ttl),
            origin_pos=resolved_pos,
            max_dist=max_dist,
            menu_kind=menu_kind,
            on_dismiss=on_dismiss,
            zone_id=self.zone.zone_id,
        )
        try:
            res = self._sandbox_op('send_menu', client_ref, b64)
            ok = bool((res or {}).get('ok', True))
            if ok:
                self.menus_opened += 1
            else:
                self._pending_menus.pop(key, None)
            return ok
        except Exception as err:
            self._pending_menus.pop(key, None)
            self.last_give_error = f'send_menu {client_ref}: {err}'
            return False

    def redirect_guest(self, client_or_name, target_addr, *, prepared_name=None, session=None,
                       check_destination=None):
        gname = None
        try:
            net = self.host.state('netstatus')
            for c in (net or {}).get('clients') or ():
                if str(c.get('id')) == str(client_or_name) or str((c.get('guest') or {}).get('name') or c.get('name') or '').lower() == str(client_or_name).lower():
                    gname = (c.get('guest') or {}).get('name') or c.get('name')
                    break
        except Exception:
            pass
        if session is not None and (not gname or gname != session['guest']['name']
                                    or str(session['id']) != str(client_or_name)):
            return False
        if prepared_name is not None and gname != prepared_name:
            return False
        if gname is None and str(client_or_name) in self.players:
            gname = str(client_or_name)
        if gname and prepared_name is None:
            self.sync_vault_snapshots(filter_name=gname)

        # Persist departure before the destination reads it, but undo it on a refused redirect.
        player = self.players.get(gname)
        previous = {}
        if player is not None:
            quest = player.get('active_faction_quest')
            if isinstance(quest, dict) and (quest.get('is_hidden') or gname in self.hidden_spawns):
                previous['active_faction_quest'] = quest
                player['active_faction_quest'] = None
            if sandbox.is_ship_zone(self.zone.zone_id) and player.get('visiting_ship_owner'):
                previous['visiting_ship_owner'] = player['visiting_ship_owner']
                player['visiting_ship_owner'] = ''
        allow_stale = bool(gname and admission.stale_gateway(self, gname))
        ok = False
        try:
            if gname:
                if session is not None:
                    travel_profiles.save(self, [gname], allow_stale_gateway=allow_stale)
                else:
                    self._save_players(names=[gname], allow_stale_gateway=allow_stale)
            if check_destination:
                check_destination()
            if session is not None and not transit.connected(self, session):
                return False
            res = self._sandbox_op('redirect', client_or_name, target_addr)
            ok = res.get('ok') is True
        except (RuntimeError, vaults.OwnerConflict) as err:
            self.last_give_error = str(err)
        finally:
            if not ok and previous:
                player.update(previous)
                self._dirty_players.add(gname)
                try:
                    if session is not None:
                        travel_profiles.save(self, [gname], allow_stale_gateway=allow_stale)
                    else:
                        self._save_players(names=[gname], allow_stale_gateway=allow_stale)
                except (RuntimeError, vaults.OwnerConflict) as err:
                    self.last_give_error = str(err)
        if ok and gname:
            try:
                self._evict_player(gname, transferring=True)
            except Exception as err:
                # The native redirect is committed. Cancelling its route would strand the guest.
                self.last_give_error = f'redirect cleanup failed: {type(err).__name__}'
        return ok
