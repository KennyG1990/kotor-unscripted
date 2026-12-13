"""Build status rows without enrolling guests or modifying gameplay records."""
import sqlite3

from ..mmo_progression import effective_level


def _profile(profiles, name, store):
    record = profiles.get(name)
    if record is None and name and store is not None:
        record = store.load_player(name, include_vault=False)
    return record or {}


def standalone_row(client, profiles, store, galaxy_mode, party_of):
    guest = client.get('guest') or {}
    name = guest.get('name') or client.get('name')
    profile = _profile(profiles, name, store)
    return dict(
        id=client.get('id'), name=name, level=effective_level(guest, profile, galaxy_mode),
        xp=guest.get('xp', 0), credits=guest.get('credits', 0),
        party_id=(party_of(name) or {}).get('id', 0),
        alignment=int(profile.get('alignment', 50)),
        pvp_kills=int(profile.get('pvp_kills', 0)),
        pvp_deaths=int(profile.get('pvp_deaths', 0)),
        bounty_credits=int(profile.get('bounty_credits', 0)),
        affiliations=list(profile.get('affiliations') or ()),
        reputation=dict(profile.get('reputation') or {}),
    )


def shard_rows(zone, port, clients, profiles, store, galaxy_mode):
    """Use live values first, then a detached profile for an uncached name.

    A missing store means the coordinator already reported degraded storage.
    Never load a vault or register a version for a diagnostic read.
    """
    details, players, issues = [], [], []
    for client in clients:
        guest = client.get('guest') or {}
        name = guest.get('name') or client.get('name')
        try:
            profile = _profile(profiles, name, store)
        except (sqlite3.Error, OSError):
            issues.append(f'Player profile unavailable on {zone}')
            profile = {}
        if store is None:
            level = guest.get('level') or profile.get('last_level') or 1
        else:
            level = effective_level(guest, profile, galaxy_mode)

        violations = int(client.get('violations') or 0)
        if violations > 0:
            issues.append(f'Player {name} on {zone} has {violations} protocol violation(s)')
        common = dict(
            id=client.get('id'), name=name, level=level,
            address=str(client.get('address') or ''),
            ping_ms=int(client.get('pingMs') if client.get('pingMs') is not None else -1),
        )
        details.append(dict(
            **common, acks=int(client.get('acks') or 0), resends=int(client.get('resends') or 0),
            accepted=int(client.get('commandsAccepted') or 0),
            rejected=int(client.get('commandsRejected') or 0), violations=violations,
            phase=int(client.get('phase') or 0), hp=guest.get('hp', 0),
        ))
        players.append(dict(
            **common, zone=zone, port=port, xp=guest.get('xp', 0), credits=guest.get('credits', 0),
            affiliations=list(profile.get('affiliations') or ()),
            reputation=dict(profile.get('reputation') or {}),
        ))
    return details, players, issues
