"""Shared live guest checks for legacy party and ship commands."""
from . import admission, transit


def positive(n):
    return type(n) is int and 0 < n <= 0x7fffffff


def current(daemon, row):
    # Never send a name. The old console checks every name before checking an ID.
    net = admission.checked_roster(daemon.host.state('netstatus'))
    cid = row['id']
    matches = [c for c in net['clients'] if c['id'] == cid]
    visit = row.get('generation')
    return (len(matches) == 1 and transit.same_session(row, matches[0])
            and visit == matches[0].get('generation') == net.get('generation')
            and not any(c['id'] != cid and c.get('name') == str(cid) for c in net['clients']))
