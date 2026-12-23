"""Persistent Guilds/Clans & Private Whispers for KotOR: Unscripted MMO shards."""
from __future__ import annotations

from functools import wraps
import logging
import sqlite3
from pathlib import Path
import re
import threading
import weakref

from . import cluster_store as store_mod, guild_storage


GUILD_TAG_RE = re.compile(r'^[A-Za-z0-9]{2,6}$')
MAX_GUILD_MEMBERS = 40
MAX_GUILD_INVITES = 512


def _has_control_chars(text: object) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in str(text or ''))


def _strip_control_chars(text: object) -> str:
    cleaned = ''.join(' ' if ch in '\t\r\n' else ('' if (ord(ch) < 32 or ord(ch) == 127) else ch) for ch in str(text or ''))
    return ' '.join(cleaned.split()).strip()


_PAUSED = '[GUILD] Guild updates paused. Check the guild registry and retry.'


def _guild_update(action):
    @wraps(action)
    def apply(self, *args, **kwargs):
        if self._nested():
            return False, _PAUSED
        with self.lock:
            try:
                self._load_unlocked()
                return action(self, *args, **kwargs)
            except (guild_storage.Unavailable, sqlite3.Error, OSError):
                self._pause()
                return False, _PAUSED
    return apply


class GuildManager:
    """Shared SQLite guild registry with optimistic concurrency checks."""

    def __init__(self, server_dir, *, lock=None, cluster_store=None):
        self.server_dir = Path(server_dir)
        self.lock = lock if lock is not None else threading.RLock()
        self.cluster_store = (
            cluster_store
            if cluster_store is not None
            else store_mod.ClusterStore(self.server_dir, lock=self.lock, keep_open=False)
        )
        self.guilds: dict[str, dict] = {}
        self.invites: dict[str, str] = {}  # player_lower -> guild_tag
        self._revision = None
        self._paused = False
        self._daemon = None
        self._load()

    def _transit_blocked(self, *players: str) -> tuple[bool, str] | None:
        ref = getattr(self, '_daemon', None)
        daemon = ref() if isinstance(ref, weakref.ReferenceType) else ref
        if daemon is None:
            return None
        from .mmo_server import admission
        for player in players:
            pname = str(player or '').strip()
            if pname and admission.service_blocked(daemon, pname):
                return False, f"[GUILD] {pname}: hyperspace transit in progress - guilds unavailable until arrival."
        return None

    def _nested(self):
        return store_mod.transaction_held(self.lock) or store_mod.transaction_held(self.cluster_store.lock)

    def _pause(self):
        self.guilds, self.invites, self._revision = {}, {}, None
        if not self._paused:
            logging.getLogger(__name__).warning(_PAUSED)
            self._paused = True

    def _load_unlocked(self) -> None:
        store = self.cluster_store
        read = store.load_guilds_unlocked if store.lock is self.lock else store.load_guilds
        self.guilds, self.invites, self._revision = read(with_revision=True)

    def _load(self) -> None:
        if self._nested():
            return
        with self.lock:
            try:
                self._load_unlocked()
                self._paused = False
            except (guild_storage.Unavailable, sqlite3.Error, OSError):
                self._pause()

    def _save_unlocked(self) -> None:
        if self._revision is None or self._nested():
            raise guild_storage.Unavailable('Guild registry unavailable.')
        # The saved snapshot was checked at load. Prune only stale local
        # invitations before applying the established oldest-first limit.
        self.invites = {name: tag for name, tag in self.invites.items() if tag in self.guilds}
        while len(self.invites) > MAX_GUILD_INVITES:
            self.invites.pop(next(iter(self.invites)))
        store = self.cluster_store
        save = store.save_guilds_unlocked if store.lock is self.lock else store.save_guilds
        expected, self._revision = self._revision, None
        self._revision = save(self.guilds, self.invites, expected=expected)
        self._paused = False

    def _save(self) -> None:
        if self._nested():
            raise guild_storage.Unavailable('Nested guild update.')
        with self.lock:
            self._save_unlocked()

    def _guild_of_unlocked(self, player_name: str) -> dict | None:
        low = str(player_name or '').strip().lower()
        if not low:
            return None
        for g in self.guilds.values():
            if any(str(m).lower() == low for m in (g.get('members') or ())):
                return g
        return None

    def guild_of(self, player_name: str) -> dict | None:
        if self._nested():
            return None
        with self.lock:
            try:
                self._load_unlocked()
                self._paused = False
                g = self._guild_of_unlocked(player_name)
                if g is not None and 'name' not in g:
                    return dict(g, name=g['tag'])
                return g
            except (guild_storage.Unavailable, sqlite3.Error, OSError):
                self._pause()
                return None

    @_guild_update
    def create(self, founder: str, raw_tag: str, raw_name: str) -> tuple[bool, str]:
        if (blk := self._transit_blocked(founder)) is not None:
            return blk
        if self._guild_of_unlocked(founder) is not None:
            return False, f"{founder}: leave your current guild before creating a new one."
        tag = str(raw_tag or '').strip().upper()
        if not GUILD_TAG_RE.match(tag):
            return False, f"{founder}: guild tag must be 2..6 alphanumeric characters (e.g. ORDO)."
        if _has_control_chars(raw_name):
            return False, f"{founder}: guild name cannot contain control characters."
        name = ' '.join(str(raw_name or '').split()).strip()
        if len(name) < 3 or len(name) > 32:
            return False, f"{founder}: guild name must be 3..32 characters."
        if tag in self.guilds:
            return False, f"{founder}: guild tag <{tag}> is already taken."
        if any(str(g.get('name') or '').lower() == name.lower() for g in self.guilds.values()):
            return False, f"{founder}: guild name '{name}' already exists."
        self.guilds[tag] = {
            'tag': tag,
            'name': name,
            'leader': founder,
            'members': [founder],
        }
        self._save_unlocked()
        return True, f"[GUILD] {founder} founded <{tag}> {name}!"

    @_guild_update
    def invite(self, inviter: str, target: str) -> tuple[bool, str]:
        if (blk := self._transit_blocked(inviter, target)) is not None:
            return blk
        g = self._guild_of_unlocked(inviter)
        if g is None:
            return False, f"{inviter}: you are not in a guild."
        if str(g.get('leader') or '').lower() != inviter.lower():
            return False, f"{inviter}: only Guild Leader {g.get('leader')} can invite members."
        clean_target = _strip_control_chars(target)
        if not clean_target:
            return False, f"{inviter}: specify a player name to invite."
        if clean_target.lower() == inviter.lower():
            return False, f"{inviter}: cannot invite yourself."
        if self._guild_of_unlocked(clean_target) is not None:
            return False, f"{inviter}: {clean_target} is already in a guild."
        if len(g.get('members') or ()) >= MAX_GUILD_MEMBERS:
            return False, f"{inviter}: <{g['tag']}> is full ({MAX_GUILD_MEMBERS} members max)."
        self.invites.pop(clean_target.lower(), None)
        self.invites[clean_target.lower()] = g['tag']
        self._save_unlocked()
        return True, f"[GUILD] {inviter} invited {clean_target} to <{g['tag']}> {g.get('name', g['tag'])}."

    @_guild_update
    def accept(self, player: str) -> tuple[bool, str]:
        if (blk := self._transit_blocked(player)) is not None:
            return blk
        if self._guild_of_unlocked(player) is not None:
            if self.invites.pop(player.lower(), None) is not None:
                self._save_unlocked()
            return False, f"{player}: already in a guild."
        tag = self.invites.pop(player.lower(), None)
        if not tag or tag not in self.guilds:
            self._save_unlocked()
            return False, f"{player}: no pending guild invitation."
        g = self.guilds[tag]
        members = list(g.get('members') or ())
        if len(members) >= MAX_GUILD_MEMBERS:
            self._save_unlocked()
            return False, f"{player}: <{tag}> is full ({MAX_GUILD_MEMBERS} members max)."
        if not any(m.lower() == player.lower() for m in members):
            members.append(player)
        g['members'] = members
        self._save_unlocked()
        return True, f"[GUILD] {player} joined <{tag}> {g.get('name', g['tag'])} ({len(members)} members)!"

    @_guild_update
    def leave(self, player: str) -> tuple[bool, str]:
        if (blk := self._transit_blocked(player)) is not None:
            return blk
        g = self._guild_of_unlocked(player)
        if g is None:
            return False, f"{player}: you are not in a guild."
        tag = g['tag']
        low = player.lower()
        members = [m for m in (g.get('members') or ()) if str(m).lower() != low]
        if not members:
            self.guilds.pop(tag, None)
            self.invites = {k: v for k, v in self.invites.items() if v != tag}
            self._save_unlocked()
            return True, f"[GUILD] {player} left <{tag}> — guild disbanded."
        g['members'] = members
        if str(g.get('leader') or '').lower() == low:
            g['leader'] = members[0]
            self._save_unlocked()
            return True, f"[GUILD] {player} left <{tag}> (New Leader: {g['leader']})."
        self._save_unlocked()
        return True, f"[GUILD] {player} left <{tag}>."

    @_guild_update
    def kick(self, actor: str, target: str) -> tuple[bool, str]:
        if (blk := self._transit_blocked(actor, target)) is not None:
            return blk
        g = self._guild_of_unlocked(actor)
        if g is None:
            return False, f"{actor}: you are not in a guild."
        if str(g.get('leader') or '').lower() != actor.lower():
            return False, f"{actor}: only Guild Leader {g['leader']} can kick members."
        if str(target or '').strip().lower() == actor.lower():
            return False, f"{actor}: leave the guild instead of kicking yourself."
        tlow = str(target or '').strip().lower()
        members = list(g.get('members') or ())
        kept = [m for m in members if str(m).lower() != tlow]
        if len(kept) == len(members):
            return False, f"{actor}: {target} is not in <{g['tag']}>."
        g['members'] = kept
        self._save_unlocked()
        return True, f"[GUILD] {actor} removed {target} from <{g['tag']}>."

    def info(self, player: str) -> str:
        g = self.guild_of(player)
        if g is None:
            return _PAUSED if self._paused else f"{player}: not in a guild."
        members = ', '.join(g.get('members') or ())
        return f"[GUILD <{g['tag']}> {g.get('name', g['tag'])}] Leader: {g['leader']} | Members ({len(g.get('members') or ())}): {members}"

    def guild_chat(self, daemon, speaker: str, guest_entry: dict, text: str, clients: list) -> tuple[bool, str]:
        clean = _strip_control_chars(text)[:150]
        if not clean:
            return False, f"{speaker}: usage '!g <message>'."
        g = self.guild_of(speaker)
        if g is None:
            return False, _PAUSED if self._paused else f"{speaker}: you are not in a guild."
        member_lows = {str(m).lower() for m in (g.get('members') or ())}
        line = f"[GUILD <{g['tag']}>] {speaker}: {clean}"
        delivered = 0
        seen_cids = set()
        for c in (clients or ()):
            if not isinstance(c, dict):
                continue
            cname = ((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
            if cname.lower() in member_lows:
                cid = c.get('id')
                tref = str(int(cid)) if cid is not None else cname
                try:
                    daemon._sandbox_op('say_to', tref, line)
                    delivered += 1
                    seen_cids.add(cname.lower())
                except RuntimeError:
                    pass
        if speaker.lower() not in seen_cids:
            cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
            tref = str(int(cid)) if cid is not None else speaker
            try:
                daemon._sandbox_op('say_to', tref, line)
                delivered += 1
            except RuntimeError:
                pass
        return True, line


class WhisperManager:
    """Private 1-to-1 whispers (`/w`, `!w`, `!tell`, `!r`) delivered via `say_to` without public chat leak."""

    def __init__(self):
        self.last_sender: dict[str, str] = {}

    def clear_player(self, player_name: str) -> None:
        low = str(player_name or '').strip().lower()
        if low:
            self.last_sender.pop(low, None)

    def whisper(self, daemon, sender: str, sender_entry: dict, target_name: str, text: str, clients: list) -> tuple[bool, str]:
        msg = _strip_control_chars(text)[:145]
        tname = _strip_control_chars(target_name)
        if not tname or not msg:
            return False, f"{sender}: usage '/w <player> <message>' or '!w <player> <message>'."
        if tname.lower() == sender.lower():
            return False, f"{sender}: cannot whisper yourself."
        target = None
        for c in (clients or ()):
            if not isinstance(c, dict):
                continue
            cn = ((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
            if cn.lower() == tname.lower():
                target = c
                tname = cn
                break
        if target is None:
            return False, f"{sender}: '{tname}' is not online in this shard."

        tref_in = str(int(target['id'])) if target.get('id') is not None else tname
        tref_out = str(int(sender_entry['id'])) if (isinstance(sender_entry, dict) and sender_entry.get('id') is not None) else sender
        inbox_line = f"[WHISPER from {sender}]: {msg}"
        echo_line = f"[WHISPER to {tname}]: {msg}"
        try:
            daemon._sandbox_op('say_to', tref_in, inbox_line)
        except RuntimeError as err:
            return False, f"{sender}: could not deliver whisper ({err})."
        try:
            daemon._sandbox_op('say_to', tref_out, echo_line)
        except RuntimeError:
            pass
        self.last_sender[tname.lower()] = sender
        return True, echo_line

    def reply(self, daemon, sender: str, sender_entry: dict, text: str, clients: list) -> tuple[bool, str]:
        target_name = self.last_sender.get(str(sender or '').strip().lower())
        if not target_name:
            return False, f"{sender}: nobody has whispered you recently."
        return self.whisper(daemon, sender, sender_entry, target_name, text, clients)
