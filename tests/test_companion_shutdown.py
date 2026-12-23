"""Stop owned worker queues without touching a peer, game or model service."""
from concurrent.futures import CancelledError, ThreadPoolExecutor
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from kotor_player2.company import Company
from kotor_player2.controller import Controller
from kotor_player2.profile import ProfileStore


@pytest.fixture
def pair(tmp_path):
    company = Company()
    controllers = []
    release = Event()
    try:
        for name in ('first', 'second'):
            bridge = SimpleNamespace(host=None, close=Mock())
            controllers.append(Controller(tmp_path, ProfileStore(tmp_path / f'{name}.json'),
                                          bridge=bridge, company=company, client_factory=lambda key: object()))
        yield (*controllers, release)
    finally:
        release.set()
        for controller in controllers:
            controller.stop_event.set()
            if controller.thread.is_alive():
                controller.thread.join(4)
            for pool in pools(controller):
                pool.shutdown(wait=True, cancel_futures=True)
            controller.close_memory()


def pools(controller):
    return [obj for obj in vars(controller).values() if isinstance(obj, ThreadPoolExecutor)] + [
        controller.voice.executor]


def occupy(pool, release):
    ready = Event()

    def hold():
        ready.set()
        return release.wait(8)

    task = pool.submit(hold)
    assert ready.wait(2)
    return task


@pytest.mark.parametrize('manual', [False, True])
def test_stop_cancels_only_owned_queues_and_preserves_running_work(pair, manual):
    first, second, release = pair
    busy = [occupy(pool, release) for pool in pools(first)]
    busy.append(occupy(first.life_executor, release))
    queued = [pool.submit(lambda: None) for pool in pools(first)]
    occupy(second.health_executor, release)
    borrowed = second.health_executor.submit(lambda: 'peer')
    first.health_pending = borrowed
    if not manual:
        first.start()
    first.stop()
    first.stop()
    assert not first.thread.is_alive()
    assert first.bridge.close.call_count == (0 if manual else 1)
    assert all(task.cancelled() for task in queued)
    assert all(task.running() for task in busy)
    assert not borrowed.done()
    for pool in pools(first):
        with pytest.raises(RuntimeError, match='shutdown'):
            pool.submit(lambda: None)
    release.set()
    assert borrowed.result(2) == 'peer'
    assert second.life_executor.submit(lambda: 42).result(2) == 42


def test_queue_cancellation_precedes_slow_bridge_cleanup(pair):
    controller, _, release = pair
    closing = Event()

    def close():
        closing.set()
        release.wait(8)

    controller.bridge.close.side_effect = close
    occupy(controller.life_executor, release)
    occupy(controller.life_executor, release)
    queued = controller.life_executor.submit(lambda: None)
    controller.start()
    stopper = Thread(target=controller.stop)
    stopper.start()
    try:
        assert closing.wait(3)
        assert queued.cancelled()
    finally:
        release.set()
        stopper.join(3)
    assert not stopper.is_alive()


def test_bridge_error_still_closes_voice_memory_and_pools(pair):
    controller, _, _ = pair
    controller.stop_event.set()
    controller.bridge.close.side_effect = RuntimeError('bridge unavailable')
    controller.close_memory = Mock(wraps=controller.close_memory)
    controller.voice.close = Mock(wraps=controller.voice.close)
    with pytest.raises(RuntimeError, match='bridge unavailable'):
        controller.run()
    controller.voice.close.assert_called_once()
    controller.close_memory.assert_called_once()
    for pool in pools(controller):
        with pytest.raises(RuntimeError, match='shutdown'):
            pool.submit(lambda: None)


def test_stop_cancels_while_an_active_tick_is_still_waiting(pair):
    controller, _, release = pair
    entered = Event()
    cancelled = Event()

    def tick():
        entered.set()
        release.wait(8)

    controller.tick = tick
    occupy(controller.life_executor, release)
    occupy(controller.life_executor, release)
    queued = controller.life_executor.submit(lambda: None)
    queued.add_done_callback(lambda task: cancelled.set() if task.cancelled() else None)
    controller.start()
    assert entered.wait(3)
    stopper = Thread(target=controller.stop)
    stopper.start()
    try:
        assert cancelled.wait(2)
        controller.bridge.close.assert_not_called()
    finally:
        release.set()
        stopper.join(3)
    assert not stopper.is_alive()
    controller.bridge.close.assert_called_once()


def test_voice_error_still_releases_memory(pair):
    controller, _, _ = pair
    controller.voice.close = Mock(side_effect=RuntimeError('voice unavailable'))
    controller.close_memory = Mock(wraps=controller.close_memory)
    with pytest.raises(RuntimeError, match='voice unavailable'):
        controller.stop()
    controller.close_memory.assert_called_once()
    controller.bridge.close.assert_not_called()


def active_voice(controller, kind):
    voice = controller.voice
    voice.enabled = True
    voice.client = Mock()
    voice.client.list_voices.return_value = []
    voice.client.speak.return_value = ''
    if kind == 'play':
        assert voice.speak_line(dict(game_client_id='original'), 'Hello')
    else:
        assert voice.start_listening('original', {})
    voice.executor.submit(lambda: None).result(3)
    if kind == 'play':
        voice.client.speak.assert_called_once()
    else:
        voice.client.start_stt.assert_called_once()
    voice.poll_events()
    voice.client.reset_mock()
    return voice


@pytest.mark.parametrize('action', ['skip', 'cancel', 'switch', 'finish'])
def test_queued_voice_cleanup_survives_stop_without_starting_new_audio(pair, action):
    controller, _, release = pair
    voice = active_voice(controller, 'play' if action in ('skip', 'switch') else 'capture')
    occupy(voice.executor, release)
    if action == 'skip':
        voice.stop_speaking('original')
    elif action == 'switch':
        assert voice.start_listening('original', {})
    elif action == 'cancel':
        voice.cancel_listening('original')
    else:
        assert voice.finish_listening('original')
    controller.stop()
    controller.stop()
    release.set()
    voice.executor.shutdown(wait=True)
    if action in ('skip', 'switch'):
        voice.client.stop_speaking.assert_called_once_with('original')
        voice.client.stop_stt.assert_not_called()
    else:
        voice.client.stop_stt.assert_called_once_with('original')
    voice.client.start_stt.assert_not_called()
    voice.client.speak.assert_not_called()


def test_completed_voice_stop_is_never_replayed_on_close(pair):
    first, _, _ = pair
    voice = active_voice(first, 'play')
    voice.stop_speaking('original')
    voice.executor.submit(lambda: None).result(2)
    first.stop()
    voice.client.stop_speaking.assert_called_once_with('original')


@pytest.mark.parametrize('kind', ['start', 'finish_requested', 'speak'])
def test_shutdown_during_voice_start_closes_only_after_success(pair, kind):
    first, _, release = pair
    voice = first.voice
    voice.enabled = True
    voice.client = Mock()
    voice.client.list_voices.return_value = []
    entered = Event()

    def delay(*args, **kwargs):
        entered.set()
        release.wait(8)
        return ''

    if kind == 'speak':
        voice.client.speak.side_effect = delay
        assert voice.speak_line(dict(game_client_id='original'), 'Hello')
    else:
        voice.client.start_stt.side_effect = delay
        assert voice.start_listening('original', {})
    assert entered.wait(3)
    if kind == 'finish_requested':
        assert voice.finish_listening('original')
    voice.close('replacement')
    voice.client.stop_stt.assert_not_called()
    voice.client.stop_speaking.assert_not_called()
    release.set()
    voice.executor.shutdown(wait=True)
    stop = voice.client.stop_speaking if kind == 'speak' else voice.client.stop_stt
    stop.assert_called_once_with('original')
    assert voice.poll_events() == []


def test_close_during_finish_never_stops_twice_or_forwards_late_text(pair):
    first, _, release = pair
    voice = active_voice(first, 'capture')
    entered = Event()

    def finish(game):
        entered.set()
        release.wait(8)
        return 'late'

    voice.client.stop_stt.side_effect = finish
    assert voice.finish_listening('original')
    assert entered.wait(3)
    voice.close('replacement')
    release.set()
    voice.executor.shutdown(wait=True)
    voice.client.stop_stt.assert_called_once_with('original')
    assert voice.poll_events() == []


def test_queued_audio_that_never_started_does_not_stop_a_peer(pair):
    first, _, release = pair
    voice = first.voice
    voice.enabled = True
    voice.client = Mock()
    occupy(voice.executor, release)
    assert voice.speak_line(dict(game_client_id='same'), 'Hello')
    assert voice.start_listening('same', {})
    voice.close('same')
    release.set()
    voice.executor.shutdown(wait=True)
    assert voice.client.mock_calls == []


def test_finish_requested_during_failed_start_returns_an_empty_result(pair):
    first, _, release = pair
    voice = first.voice
    voice.enabled = True
    voice.client = Mock()
    entered = Event()

    def failed(*args, **kwargs):
        entered.set()
        release.wait(8)
        raise RuntimeError('unavailable')

    voice.client.start_stt.side_effect = failed
    assert voice.start_listening('original', {}, source='talk')
    assert entered.wait(3)
    assert not voice.start_listening('replacement', {})
    assert voice.finish_listening('original')
    assert not voice.finish_listening('original')
    release.set()
    voice.executor.submit(lambda: None).result(3)
    event, = voice.poll_events()
    assert event['kind'] == 'stopped' and event['source'] == 'talk'
    assert not event['send'] and not event['text'] and event['error'] == 'unavailable'
    voice.client.stop_stt.assert_not_called()


def test_cancel_during_finish_discards_the_result_without_an_extra_stop(pair):
    first, _, release = pair
    voice = active_voice(first, 'capture')
    occupy(voice.executor, release)
    voice.client.stop_stt.return_value = 'discard this'
    assert voice.finish_listening('original')
    voice.cancel_listening('original')
    release.set()
    voice.executor.submit(lambda: None).result(3)
    assert voice.poll_events() == []
    voice.client.stop_stt.assert_called_once_with('original')


@pytest.mark.parametrize('mode', ['catalog', 'transcript'])
def test_no_new_playback_or_late_transcript_during_slow_bridge_close(pair, mode):
    controller, _, release = pair
    closing = Event()
    entered = Event()
    allow_result = Event()

    def close():
        closing.set()
        release.wait(8)

    def blocked(*args):
        entered.set()
        allow_result.wait(8)
        return [] if mode == 'catalog' else 'late'

    controller.bridge.close.side_effect = close
    if mode == 'catalog':
        voice = controller.voice
        voice.enabled = True
        voice.client = Mock()
        voice.client.list_voices.side_effect = blocked
        assert voice.speak_line(dict(game_client_id='original'), 'Hello')
    else:
        voice = active_voice(controller, 'capture')
        voice.client.stop_stt.side_effect = blocked
        assert voice.finish_listening('original')
    assert entered.wait(3)
    controller.start()
    stopper = Thread(target=controller.stop)
    stopper.start()
    try:
        assert closing.wait(3)
        allow_result.set()
        voice.executor.shutdown(wait=True)
        voice.client.speak.assert_not_called()
        assert voice.poll_events() == []
    finally:
        release.set()
        allow_result.set()
        stopper.join(3)
    assert not stopper.is_alive()


def test_active_capture_stops_before_bridge_disconnect(pair):
    first, _, _ = pair
    voice = active_voice(first, 'capture')
    order = []
    first.bridge.close.side_effect = lambda: order.append('bridge')
    voice.client.stop_stt.side_effect = lambda game_id: order.append(game_id)
    first.start()
    first.stop()
    assert order == ['original', 'bridge']


@pytest.mark.parametrize('complete', [True, False])
def test_shutdown_never_turns_a_late_reading_into_another_prompt(pair, complete):
    first, _, release = pair
    entered = Event()
    first._memory = lambda: SimpleNamespace(last_played=0)
    first._since_they_spoke = lambda *args: []
    first._held_beside = first._answer_early = lambda *args: None
    client = SimpleNamespace(decide=Mock(return_value={'reply': 'unexpected'}))

    def read(*args):
        entered.set()
        release.wait(8)
        return {'clear': 'clear'}, {'skip': True}, {'reply': 'late'} if complete else None

    first._read_and_answer = read
    future = first.executor.submit(first._think, client, first.profile.snapshot(), 'Hello', {})
    assert entered.wait(3)
    first.stop()
    release.set()
    try:
        with pytest.raises(CancelledError):
            future.result(3)
    finally:
        client.decide.assert_not_called()


def test_active_microphone_stop_does_not_wait_for_blocked_tick(pair):
    controller, _, release = pair
    voice = active_voice(controller, 'capture')
    entered = Event()
    stopped = Event()

    def tick():
        entered.set()
        release.wait(8)

    controller.tick = tick
    voice.client.stop_stt.side_effect = lambda game_id: stopped.set()
    controller.start()
    assert entered.wait(3)
    stopper = Thread(target=controller.stop)
    stopper.start()
    try:
        assert stopped.wait(2)
        controller.bridge.close.assert_not_called()
    finally:
        release.set()
        stopper.join(3)
    voice.client.stop_stt.assert_called_once_with('original')
    assert not stopper.is_alive()
