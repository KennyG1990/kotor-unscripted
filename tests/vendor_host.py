"""Shared fake native vendor commands for crafting and marketplace tests."""
import json


def vendor_command(host, parts):
    op, target = parts[1:3]
    client = next(c for c in host.clients if str(c['id']) == target)
    name = client['name']
    last = host.vendor_receipts.get(name, {})
    response = dict(ok=True, guest=name, clientId=int(target))
    if op == 'inventory':
        response.update(vendorItem=True, credits=host.wallets[name], items=host.bags[name])
    elif op == 'vendor_credits':
        _, _, _, who, prior, key, expected, delta = parts
        if name != who or prior != last.get('id', '-'):
            raise RuntimeError('stale vendor operation')
        expected, delta = int(expected), int(delta)
        applied = (not getattr(host, 'fail_next_grant_credits', False) and host.wallets[name] == expected
                   and 0 <= expected + delta <= 10_000_000)
        host.fail_next_grant_credits = False
        if applied:
            host.wallets[name] += delta
        last = dict(id=key, previous=prior, expected=expected, delta=delta, applied=applied)
        host.vendor_receipts[name] = last
    elif op == 'vendor_item':
        _, _, _, who, key, kind, data = parts
        if (name != who or last.get('id') != key or not last['applied']
                or last['delta'] >= 0 or 'item' in last):
            raise RuntimeError('no unused debit')
        last['item'] = None
        cmd = f'grant {name} 0 0 {data}' if kind == 'grant' else f'forge_item {name} {data}'
        try:
            reply = json.loads(host.cmd('coopsandbox ' + cmd)['output'][0])
        except RuntimeError:
            reply = dict(ok=False)
        applied = bool(reply['ok'] and (kind == 'forge_item' or reply.get('items') == [data]))
        item = dict(kind=kind, applied=applied)
        if applied:
            item.update(resref=data if kind == 'grant' else reply.get('resref'), craftId=reply.get('craftId'))
        last['item'] = item
    else:
        raise AssertionError(op)
    response['vendorCredits'] = last
    return dict(ok=True, output=[json.dumps(response)])
