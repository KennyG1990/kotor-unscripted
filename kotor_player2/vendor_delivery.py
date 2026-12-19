"""Confirm the native item attached to a vendor debit, without retrying delivery."""
import base64
import json

from . import vendor_credits
from .crafting.rules_attunement import strip_forge_spec_attuned


def confirmed_debit(result, receipt):
    applied = vendor_credits.confirm(result, receipt['previous'], receipt['id'],
                                     receipt['wallet'], -receipt['price'])
    if not applied:
        raise ValueError('Unconfirmed purchase debit')


def deliver(daemon, target, row):
    receipt = row['purchase']
    name = receipt['buyer']
    meta = row.get('metadata') or {}
    kind, payload = 'grant', row['resref']
    if meta.get('craft_kind') == 'forged':
        kind = 'forge_item'
        blob = json.dumps(strip_forge_spec_attuned(meta['forge_spec']), separators=(',', ':'), allow_nan=False)
        payload = base64.b64encode(blob.encode('utf-8')).decode('ascii')
    try:
        reply = daemon._sandbox_op('vendor_item', target, name, receipt['id'], kind, payload)
    except (RuntimeError, OSError):
        reply = None
    _, result = vendor_credits.wallet(daemon, target, name)
    confirmed_debit(result, receipt)
    if reply is not None and (reply.get('ok') is not True or reply.get('guest') != name
                              or str(reply.get('clientId')) != str(target)
                              or reply.get('vendorCredits') != result):
        raise ValueError('Conflicting vendor delivery receipts')
    item = result.get('item')
    if not isinstance(item, dict) or item.get('kind') != kind or type(item.get('applied')) is not bool:
        raise ValueError('No delivery receipt')
    if item['applied']:
        if (item.get('resref') != row['resref'].lower()
                or (kind == 'forge_item' and item.get('craftId') != meta['craft_id'])):
            raise ValueError('Unexpected delivered item')
    return item
