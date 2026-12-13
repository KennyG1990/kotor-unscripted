"""Shutdown for one companion. A shared health probe may belong to a peer."""
import threading
import time
import warnings


def request_stop(controller):
    cancel_queued(controller)
    thread = controller.thread
    if not thread.is_alive() or thread is threading.current_thread():
        return
    deadline = time.monotonic() + 12
    # Give the normal cleanup path first chance. A stuck tick must not
    # hold an active microphone open for the entire join interval.
    thread.join(timeout=0.1)
    if not thread.is_alive():
        return
    audio = controller.voice.close_active_async()
    thread.join(timeout=max(0, deadline - time.monotonic()))
    if audio:
        audio.join(timeout=max(0, deadline - time.monotonic()))
    if thread.is_alive() or (audio and audio.is_alive()):
        warnings.warn('Companion shutdown is still pending.', RuntimeWarning, stacklevel=2)


def cancel_queued(controller):
    # ThreadPoolExecutor.shutdown is idempotent. The stop caller must not
    # wait for a tick or a slow game disconnect before cancelling the queue.
    controller.voice.begin_close()
    for pool in (controller.life_executor, controller.executor, controller.health_executor,
                 controller.memory_executor, controller.early_executor, controller.held_executor,
                 controller.table_executor):
        pool.shutdown(wait=False, cancel_futures=True)


def finish(controller, *, close_bridge):
    cancel_queued(controller)
    try:
        controller.voice.close()
    finally:
        try:
            if close_bridge:
                controller.bridge.close()
        finally:
            controller.close_memory()
