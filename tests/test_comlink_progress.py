"""Opening a Comlink screen must not replace pending quest progress."""
import pytest

import test_travel_profiles as profiles
from kotor_player2 import mmo_comlink, network_access
from kotor_player2.mmo_server import admission

route = profiles.route


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')


@pytest.mark.parametrize('menu', ['bank', 'story_and_destiny', 'factions', 'bounties_and_titles',
                                  'titles', 'conquest_beacon', 'field_quartermaster'])
@pytest.mark.parametrize('state', ['local', 'newer', 'conflict', 'weekly'])
def test_comlink_keeps_pending_progress(route, menu, state):
    _, d, _, row = route
    p = profiles.quest(d, dirty=state != 'newer')
    profiles.quest(d, 'Bryn')
    store = d.cluster_store
    if state in ('newer', 'conflict'):
        profiles.other_save(d)
    if state == 'weekly':
        d._weekly_refresh_required.add('Aria')
    opened = getattr(mmo_comlink, f'open_{menu}_menu')(d, 7, 'Aria', row)
    if state in ('weekly', 'conflict'):
        assert not opened and not d._pending_menus
        assert profiles.progress(p) == 7
        if state == 'weekly':
            assert 'Aria' in d._weekly_refresh_required
        else:
            assert admission.held(d, 'Aria')
            d._save_players(names=['Bryn'])
        assert profiles.progress(store.load_player('Aria')) == (12 if state == 'conflict' else 1)
    else:
        assert opened
        expected = 12 if state == 'newer' else 7
        assert profiles.progress(p) == expected
        assert profiles.progress(store.load_player('Bryn')) == 1
        d._save_players(names=['Aria'])
        assert profiles.progress(store.load_player('Aria')) == expected


def test_weekly_reload_cannot_discard_progress_earned_after_read_error(route, monkeypatch):
    from kotor_player2.mmo_server import weekly_claims

    _, d, _, row = route
    p = profiles.quest(d, dirty=False)

    def unavailable(*args, **kwargs):
        raise OSError('simulated read error')

    with monkeypatch.context() as patch:
        patch.setattr(d.cluster_store, 'load_player_unlocked', unavailable)
        weekly_claims.recover(d, 'Aria', 'review')
    p['active_faction_quest']['progress'] = 9
    assert not mmo_comlink.open_bounties_and_titles_menu(d, 7, 'Aria', row)
    assert profiles.progress(p) == 9
    assert 'Aria' in d._weekly_refresh_required
    assert profiles.progress(d.cluster_store.load_player('Aria')) == 1
