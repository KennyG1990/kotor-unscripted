"""Read LOAD-1 events shared by dedicated servers, clients and the launcher."""
import json
import math
from pathlib import Path

from .diagnostics import scrub_sensitive_text


def _metric(value, convert=int):
    """A bad counter must not discard the error reported on the same line."""
    try:
        number = convert(value or 0)
    except (ValueError, TypeError, OverflowError):
        return convert(0)
    if isinstance(number, float) and not math.isfinite(number):
        return 0.0
    return number


def _events(raw):
    # A writer may still be flushing the final line.
    for line in raw[:raw.rfind(b'\n') + 1].decode('utf-8', errors='replace').split('\n'):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        yield dict(
            ts_ms=_metric(event.get('ts_ms')),
            kind=str(event.get('kind') or 'stage'),
            stage=str(event.get('stage') or ''),
            resource=scrub_sensitive_text(str(event.get('resource') or '')),
            source=scrub_sensitive_text(str(event.get('source') or '')),
            loaded_count=_metric(event.get('loaded_count')),
            missing_count=_metric(event.get('missing_count')),
            error_count=_metric(event.get('error_count')),
            ms=_metric(event.get('ms'), float),
            fatal=bool(event.get('fatal')),
            detail=scrub_sensitive_text(str(event.get('detail') or '')),
        )


def _update(summary, event):
    for key in ('loaded_count', 'missing_count', 'error_count'):
        summary[key] = max(summary[key], event[key])
    failed = event['fatal'] or event['kind'] == 'fatal'
    # The engine truncates the file on startup. Keep a terminal failure
    # and its stage together even when another thread emits progress.
    if summary['fatal'] and not failed:
        return
    if event['stage']:
        summary['stage'] = event['stage']
    if failed:
        summary['fatal'] = True
        summary['ready'] = False
        detail = ': '.join(part for part in (event['resource'], event['detail']) if part)
        summary['fatal_detail'] = detail or event['stage'] or 'fatal_load_error'
    elif event['kind'] == 'ready' or event['stage'] == 'ready':
        summary['ready'] = True


def read_load_telemetry(path, *, cursor: int = 0, max_events: int = 200) -> dict:
    """Read complete NDJSON events from `LOAD-1` `--load-telemetry` output without failing on partial writes."""
    tpath = Path(path) if path else None
    safe_cursor = max(0, int(cursor or 0))
    cap = max(1, min(1000, int(max_events or 200)))
    summary = dict(
        ok=True,
        exists=False,
        stage='idle',
        loaded_count=0,
        missing_count=0,
        error_count=0,
        fatal=False,
        fatal_detail='',
        ready=False,
        events=[],
        next_cursor=safe_cursor,
    )
    if tpath is None or not tpath.is_file():
        return summary
    try:
        raw = tpath.read_bytes()
    except OSError:
        return summary
    summary['exists'] = True
    if b'\n' not in raw:
        return summary
    parsed = list(_events(raw))
    for event in parsed:
        _update(summary, event)
    total = len(parsed)
    if safe_cursor > total:
        safe_cursor = 0
    slice_events = parsed[safe_cursor:safe_cursor + cap]
    summary['events'] = slice_events
    summary['next_cursor'] = safe_cursor + len(slice_events)
    return summary
