"""Player-to-player trade and guilds."""
from __future__ import annotations

from ..mmo_server import travel_profiles, vaults


class TradeAndGuildMixin:
    """Player-to-player trade and guilds."""

    def _handle_trade_command(self, speaker, guest_entry, arg, clients):
        parts = str(arg or '').strip().split()
        sub = parts[0].lower() if parts else 'status'
        online_by_name = {}
        for c in (clients or ()):
            if isinstance(c, dict):
                cn = ((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
                if cn:
                    online_by_name[cn.lower()] = c
        online_by_name.setdefault(speaker.lower(), guest_entry)

        if sub in ('status', 'info'):
            sess = self.trade_mgr.get_session(speaker)
            if sess is None:
                self._say(f"{speaker}: no active trade. Usage: '!trade <player>', '!trade credits <n>', '!trade add <item> [qty]', '!trade confirm', '!trade cancel'.")
            else:
                p1, p2 = sess['players']
                o1, o2 = sess['offers'][p1.lower()], sess['offers'][p2.lower()]
                c1 = sum(o1['items'].values()) + len(o1.get('forged') or {}) + sum((o1.get('schematics') or {}).values())
                c2 = sum(o2['items'].values()) + len(o2.get('forged') or {}) + sum((o2.get('schematics') or {}).values())
                self._say(
                    f"[TRADE] {p1} ({o1['credits']}cr, {c1} items, ok={o1['confirmed']}) "
                    f"<-> {p2} ({o2['credits']}cr, {c2} items, ok={o2['confirmed']})"
                )
            return
        if sub in ('cancel', 'reject', 'abort'):
            partner = self.trade_mgr.clear_player(speaker)
            if partner:
                self._say(f"[TRADE] {speaker} cancelled trade with {partner}.")
            else:
                self._say(f"{speaker}: no active trade to cancel.")
            return
        if sub == 'confirm':
            _, msg = self.trade_mgr.confirm(self, speaker, online_by_name)
            self._say(msg)
            return
        if sub in ('credits', 'cr', 'gold') and len(parts) >= 2:
            try:
                amt = int(parts[1])
            except ValueError:
                self._say(f"{speaker}: invalid credit amount '{parts[1]}'.")
                return
            _, msg = self.trade_mgr.set_credits(self, guest_entry, speaker, amt)
            self._say(msg)
            return
        if sub == 'add' and len(parts) >= 2:
            qty = 1
            item_q = parts[1]
            if len(parts) >= 3 and parts[-1].isdigit():
                qty = int(parts[-1])
                item_q = ' '.join(parts[1:-1])
            elif len(parts) > 2:
                item_q = ' '.join(parts[1:])
            _, msg = self.trade_mgr.add_item(self, guest_entry, speaker, item_q, qty)
            self._say(msg)
            return

        # Otherwise treat `arg` as target player name to initiate a trade session.
        target = self._find_guest_by_name(clients, str(arg or '').strip())
        if target is None:
            self._say(f"{speaker}: player '{arg}' is not online in this zone for trade.")
            return
        pname = ((target.get('guest') or {}).get('name') or target.get('name') or '').strip()
        _, msg = self.trade_mgr.open_trade(speaker, pname)
        self._say(msg)

    def _confirm_guild_tag(self, speaker, guest_entry):
        group = self.guild_mgr.guild_of(speaker)
        if not group:
            self._say_private(speaker, guest_entry,
                              '[GUILD] Guild updated. Could not confirm membership for your profile.')
            return False
        prec = self._ensure_player(speaker, mark_dirty=True)
        prec['guild_tag'] = group['tag']
        self._dirty_players.add(speaker)
        self._save_players()
        return True

    def _handle_guild_command(self, speaker, guest_entry, arg, clients):
        parts = str(arg or '').strip().split()
        sub = parts[0].lower() if parts else 'info'
        if sub in ('info', 'status', 'roster'):
            self._say_to_player(speaker, guest_entry, self.guild_mgr.info(speaker))
            return
        if sub == 'create' and len(parts) >= 3:
            ok, msg = self.guild_mgr.create(speaker, parts[1], ' '.join(parts[2:]))
            if ok and not self._confirm_guild_tag(speaker, guest_entry):
                return
            self._say(msg)
            return
        if sub == 'invite' and len(parts) >= 2:
            target = self._find_guest_by_name(clients, ' '.join(parts[1:]))
            tname = ((target.get('guest') or {}).get('name') or target.get('name') or ' '.join(parts[1:])) if target else ' '.join(parts[1:])
            _, msg = self.guild_mgr.invite(speaker, tname)
            self._say(msg)
            return
        if sub in ('accept', 'join'):
            ok, msg = self.guild_mgr.accept(speaker)
            if ok and not self._confirm_guild_tag(speaker, guest_entry):
                return
            self._say(msg)
            return
        if sub == 'leave':
            ok, msg = self.guild_mgr.leave(speaker)
            if ok:
                prec = self._ensure_player(speaker, mark_dirty=True)
                prec['guild_tag'] = ''
                self._dirty_players.add(speaker)
                self._save_players()
                self._enforce_ship_access_on_membership_change(speaker, self._find_guest_by_name(clients, speaker), clients)
            self._say(msg)
            return
        if sub == 'kick' and len(parts) >= 2:
            raw_target = ' '.join(parts[1:]).strip()
            target = self._find_guest_by_name(clients, raw_target)
            tname = ((target.get('guest') or {}).get('name') or target.get('name') or '').strip() if target else raw_target
            if target is None:
                canon = next((k for k in list(self.players.keys()) if str(k).lower() == raw_target.lower()), '')
                if canon:
                    tname = canon
            group = self.guild_mgr.guild_of(speaker)
            if group and group['leader'].lower() == speaker.lower() and speaker.lower() != tname.lower():
                member = next((n for n in group['members'] if n.lower() == tname.lower()), None)
                if member is None:
                    self._say_private(speaker, guest_entry, '[GUILD] Player is not a member.')
                    return
                tname = member
                try:
                    kprec = self._ensure_player(tname, refresh_from_disk=True)
                except (travel_profiles.Paused, vaults.OwnerConflict):
                    self._say_private(speaker, guest_entry, '[GUILD] Removal paused. Character progress needs review.')
                    return
            else:
                self._say_private(speaker, guest_entry, '[GUILD] Only the leader may remove another member.')
                return
            ok, msg = self.guild_mgr.kick(speaker, tname)
            if ok:
                kprec['guild_tag'] = ''
                self._dirty_players.add(tname)
                self._save_players()
                self._enforce_ship_access_on_membership_change(tname, target, clients)
            self._say(msg)
            return
        self._say(f"{speaker}: usage '!guild <create <TAG> <Name> | invite <p> | accept | leave | kick <p> | roster>' or '!g <msg>'.")
