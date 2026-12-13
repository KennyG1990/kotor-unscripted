"""Read a Free Mode smoke directory offline. Never replay input or change its verdict."""
import argparse
import json
import math
from pathlib import Path
import re


def _position(view, actor):
    matches = [obj for obj in view['objects'] if obj['id'] == actor]
    if len(matches) != 1 or view['controlled'] != actor:
        raise ValueError('Actor changed')
    x, y, _ = matches[0]['pos']
    if not all(type(n) in (int, float) and math.isfinite(n) for n in (x, y)):
        raise ValueError('Invalid position')
    return x, y


def diagnose(events, status):
    """Correlate only the first movement probe. Never infer acceptance from a queued command."""
    unknown = {'decision': 'inconclusive'}
    start = None
    request = None
    moved = False
    last_tick = None
    for event in events:
        if event['role'] != 'GuestPlayer':
            continue
        reply = event['reply']
        command = event['command']
        if request and command != 'coopdump':
            break
        if command.startswith('coopmove '):
            if not start or reply.get('ok') is not True or reply.get('cmd') != command:
                return unknown
            line, = reply['output']
            match = re.fullmatch(r'coop move_to seq=(\d+) actor=(\d+) target=0', line)
            if not match:
                return unknown
            seq, actor = map(int, match.groups())
            if not actor or actor != start['controlled']:
                return unknown
            request = (seq, actor)
            origin = _position(start, actor)
            last_tick = start['tick']
        elif command == 'coopdump':
            if reply.get('ok') is not True:
                return unknown
            view = json.loads(''.join(reply['output']))
            if not request:
                start = view
                continue
            if view['generation'] != start['generation'] or view['tick'] < last_tick:
                return unknown
            last_tick = view['tick']
            moved |= math.dist(origin, _position(view, actor)) > 0.5
    if not request or last_tick <= start['tick']:
        return unknown
    verdict = status.get('lastResult') or {}
    if (status.get('mode') != 'free' or status.get('state') != 'joined'
            or status.get('generation') != start['generation'] or status['slot']['id'] != actor
            or type(verdict.get('seq')) is not int or verdict['seq'] != seq
            or type(verdict.get('hostTick')) is not int
            or not start['tick'] <= verdict['hostTick'] <= status['appliedTick']):
        return unknown
    if verdict.get('accepted') is False:
        decision = 'busy' if verdict.get('reason') == 'busy' else 'rejected'
    elif verdict.get('accepted') is True and verdict.get('reason') == 'none':
        decision = 'accepted'
    else:
        return unknown
    return dict(decision=decision, moved=moved, sequence=seq, host_tick=verdict['hostTick'])


def _matched_host(folder, failed, guest, receipt_tick):
    path = 'host/failure-net.json' if failed else 'host-net.json'
    host = json.loads((folder / path).read_text(encoding='utf-8'))
    row, = host['clients']  # the two-seat smoke has exactly one guest
    if (host['role'] != 'host' or guest['role'] != 'client' or host['mode'] != 'free'
            or not host['module'] or host['module'] != guest['module'] or row['welcomed'] is not True
            or type(host['tick']) is not int or host['tick'] + 1 < receipt_tick):
        raise ValueError('Host mismatch')
    for values in ((host['generation'], row['generation'], guest['generation']),
                   (row['id'], guest['clientId']), (row['guest']['id'], guest['slot']['id'])):
        if any(type(v) is not int or v <= 0 or v != values[0] for v in values):
            raise ValueError('Guest mismatch')
    return host, row


def _busy_source(row, guest, receipt_tick):
    """Only attribute a refusal when the host reports that exact command."""
    try:
        report = row['lastBusyMove']
        for key, expected in (('actor', guest['slot']['id']), ('generation', guest['generation']),
                              ('seq', guest['lastResult']['seq']), ('hostTick', receipt_tick)):
            if type(report[key]) is not int or report[key] != expected:
                return None
        if report['source'] in ('world', 'movie', 'screen', 'conversation', 'commandable', 'clicks', 'script'):
            return report['source']
    except (KeyError, TypeError):
        pass
    return None


def _tutorial_offset(folder, failed, host, receipt_tick):
    """The host reports its next tick. Proximity to a conversation is not a cause."""
    try:
        dump = 'host/failure-state.json' if failed else 'host-state.json'
        state = json.loads((folder / dump).read_text(encoding='utf-8'))
        if state['coop']['role'] != 'host' or not host['module'] == state['module'] == 'end_m01aa':
            return None
        end, = (r for r in state['conversationEnds'] if r['dialog'] == 'end_trask01' and r['entry'] == 45)
        if (end['normal'] is True and type(end['entry']) is int
                and all(type(n) is int for n in (end['tick'], state['tick'], host['tick']))
                and 0 < receipt_tick <= state['tick'] <= host['tick'] and 0 < end['tick'] <= state['tick']):
            return end['tick'] - receipt_tick
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return None


def inspect_run(folder):
    try:
        summary = json.loads((folder / 'result.json').read_text(encoding='utf-8'))
        if summary['mode'] != 'free' or not re.fullmatch('[0-9a-f]{64}', summary['engine_sha256']):
            raise ValueError('Invalid run')
        source = 'guest/failure-net.json' if summary['failed'] else 'guest-net.json'
        status = json.loads((folder / source).read_text(encoding='utf-8'))
        with (folder / 'transcript.jsonl').open(encoding='utf-8') as stream:
            result = diagnose((json.loads(line) for line in stream), status)
        if 'host_tick' in result:
            try:
                host, row = _matched_host(folder, summary['failed'], status, result['host_tick'])
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                return dict(result, engine=summary['engine_sha256'], run_failed=bool(summary['failed']))
            if result['decision'] == 'busy':
                source = _busy_source(row, status, result['host_tick'])
                if source:
                    result['busy_source'] = source
            offset = _tutorial_offset(folder, summary['failed'], host, result['host_tick'])
            if offset is not None:
                result['tutorial_end_minus_receipt_ticks'] = offset
        return dict(result, engine=summary['engine_sha256'], run_failed=bool(summary['failed']))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        return {'decision': 'inconclusive'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    print(json.dumps(inspect_run(parser.parse_args().run)))
