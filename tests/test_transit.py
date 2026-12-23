"""Exercise transit ownership without constructing the game or a coordinator."""
import threading
from unittest.mock import Mock

import pytest

from kotor_player2.mmo_server.transit import Transit, snapshot


def test_boot_completion_is_consumed_once_and_shutdown_rejects_late_work():
    queue = Transit(threading.RLock())
    plan = dict(shard_key='harbor', zone_id='harbor', port=1, save_slot=2)
    ticket = queue.begin(plan)
    first = dict(id=5, guest=dict(name='Niko', id=20))
    source = object()
    ticket['waiters'].append((source, snapshot(first), 'Niko'))
    assert queue.queued_destination(source, first) == 'harbor'
    first['guest']['id'] = 21
    assert queue.queued_destination(source, first) is None
    register = Mock()
    assert queue.finish('harbor', ticket, {}, register)
    assert not queue.finish('harbor', ticket, {}, register)
    register.assert_called_once()
    assert len(queue.pending) == 1
    queue.close()
    assert not queue.pending
    with pytest.raises(RuntimeError):
        queue.begin(plan)


def test_only_the_correct_destination_or_expiry_releases_arrival():
    queue = Transit(threading.RLock())
    queue.arrivals.update(niko='harbor', ava='cave')
    queue.expires.update(niko=float('inf'), ava=1)
    queue.observe_arrivals('cave', [dict(welcomed=True, guest=dict(name='Niko', id=1))], queue.expires.copy())
    with queue.restart() as allowed:
        assert not allowed
    assert queue.arrivals == {'niko': 'harbor'}
    queue.observe_arrivals('harbor', [dict(welcomed=False, guest=dict(name='Niko', id=2)),
                                      dict(welcomed=True, guest=dict(name='Niko', id=0))], queue.expires.copy())
    assert queue.arrivals == {'niko': 'harbor'}
    clients = [dict(welcomed=True, guest=dict(name='Niko', id=2))]
    queue.observe_arrivals('harbor', clients, observed={})
    assert queue.arrivals == {'niko': 'harbor'}
    queue.observe_arrivals('harbor', clients, observed=queue.expires.copy())
    with queue.restart() as allowed:
        assert allowed and queue.paused
    assert not queue.paused and not queue.expires


def test_shutdown_reaps_a_late_future_only_once():
    queue = Transit(threading.RLock())
    ticket = queue.begin(dict(shard_key='port', zone_id='port', port=1, save_slot=2))
    assert queue.close() == [ticket]
    release = Mock()
    queue.retire(ticket, release, timeout=0)
    release.assert_not_called()
    ticket['future'].set_result({'port': 1})
    release.assert_called_once_with({'port': 1})
    with pytest.raises(RuntimeError):
        queue.complete('port', ticket, {}, Mock(), release, Mock())
    release.assert_called_once()
