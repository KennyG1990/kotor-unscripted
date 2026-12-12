"""Match a single credit change to its native receipt, even after a lost reply."""
import re


def inventory(daemon, target, name):
    if not re.fullmatch('[1-9][0-9]*', str(target)):
        raise ValueError('Missing customer connection')
    view = daemon._sandbox_op('inventory', target, 'vendor')
    if (view.get('ok') is not True or view.get('guest') != name or str(view.get('clientId')) != str(target)
            or type(view.get('credits')) is not int or not isinstance(view.get('vendorCredits'), dict)):
        raise ValueError('Host did not confirm vendor payment support')
    last = view['vendorCredits']
    if last and not re.fullmatch('[a-f0-9]{32}', str(last.get('id', ''))):
        raise ValueError('Invalid previous vendor operation')
    return view


def wallet(daemon, target, name):
    view = inventory(daemon, target, name)
    return view['credits'], view['vendorCredits']


def apply(daemon, target, name, previous, key, initial, amount):
    """Never repeat the mutation. Only query the same connection on a lost reply."""
    try:
        response = daemon._sandbox_op('vendor_credits', target, name, previous.get('id', '-'),
                                      key, initial, amount)
    except (RuntimeError, OSError):
        response = {}
    if (response.get('ok') is True and response.get('guest') == name
            and str(response.get('clientId')) == str(target)
            and isinstance(response.get('vendorCredits'), dict)):
        result = response['vendorCredits']
    else:
        _, result = wallet(daemon, target, name)
    return confirm(result, previous.get('id', '-'), key, initial, amount)


def confirm(result, previous_id, key, initial, amount):
    if (result.get('id') != key or result.get('previous') != previous_id
            or type(result.get('applied')) is not bool
            or type(result.get('expected')) is not int or result['expected'] != initial
            or type(result.get('delta')) is not int or result['delta'] != amount):
        raise ValueError('Unconfirmed native payment')
    return result['applied']
