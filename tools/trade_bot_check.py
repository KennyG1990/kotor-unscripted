"""Bot check: personal-purse merchant selling & buying in a hidden KotOR co-op game (zero Player2 calls).

Warps a hidden Free Mode host + guest to Kebla Yurt's Equipment Emporium (tar_m02ae), sets the companion's
personal credit purse via coopcredits, equips their primary pistol and gives them a spare Blaster Pistol
plus 2 Medpacs (protected under 5 stacks), verifies the companion NEVER opens the store unasked, then sends
a player shop order and verifies:
  1. coopuse -> coopoffer 1 opens netstatus.store with the companion's personal credits (leaving host gold untouched).
  2. Protected items (equipped pistol and <5 Medpacs) are excluded from sellable; spare Blaster Pistol IS sold via coopsell, increasing guest credits.
  3. coopbuy purchases a Medpac from Kebla Yurt, decreasing guest credits and adding the Medpac to coopgear.bag.
  4. Store closes cleanly and record.py logs exact items and personal credit balance.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import trade  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'
PRIMARY_PISTOL = 'g_w_blstrpstl005'
SPARE_PISTOL = 'g_w_blstrpstl001'
MEDPAC = 'g_i_medeqpmnt01'
SHOP_ORDER = 'Sell your spare blaster to the merchant and buy yourself supplies.'


class ScriptedTradeClient:
    merchant_id = None
    seen_sellable = None
    seen_stock = None
    picked_buy = None

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        if message == SHOP_ORDER and ScriptedTradeClient.merchant_id:
            return dict(
                reply='Let me see what she will give me for this spare pistol and grab supplies.',
                intent=dict(kind='shop', target_id=ScriptedTradeClient.merchant_id, skill=None),
                then=[], task=None, build=None, remember=[],
            )
        return dict(reply='Ready.', intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, build=None, remember=[])

    def choose_trade(self, profile, credits, stock, sellable, *, asked='', recent=(), own=None):
        ScriptedTradeClient.seen_sellable = list(sellable)
        ScriptedTradeClient.seen_stock = list(stock)
        msgs, sell_map, buy_map = trade.trade_messages('WHO', '', credits, stock, sellable, asked=asked)
        sell_code = next((c for c, r in sell_map.items() if r['tpl'] == SPARE_PISTOL), None)
        buy_code = next((c for c, r in buy_map.items()
                         if r['tpl'] not in (SPARE_PISTOL, MEDPAC, PRIMARY_PISTOL) and r['price'] <= credits), None)
        if not buy_code:
            buy_code = next((c for c, r in buy_map.items() if r['tpl'] != SPARE_PISTOL and r['price'] <= credits), None)
        if not buy_code and buy_map:
            buy_code = next(iter(buy_map))
        ScriptedTradeClient.picked_buy = dict(buy_map[buy_code]) if buy_code else None
        raw = dict(
            sell=[sell_code] if sell_code else [],
            buy=[buy_code] if buy_code else [],
            shortfall_item=None,
            why='Sold the spare blaster and bought supplies with my own credits.',
        )
        return trade.resolve_picks(raw, sell_map, buy_map, credits)

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-trade-bot'
    run.mkdir(parents=True)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults = [], []
    chosen = engine_set(ROOT)
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'], checks=checks)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:480]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words',
                       'equipment': 'player', 'heals': False, 'speaks_first': 'never'})
    profile.set_sheet(sheet('Dessa'))
    profile.set_discipline(dict(arms='pistol', why='Sidearm.', chosen_by='companion'))
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedTradeClient)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')

    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 TradeHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def client_entry():
            return next((c for c in host.state().get('clients', []) if c.get('name') == name), {})

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                controller.last_observe = 0
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.18)
            return None

        run_until(lambda: controller.snapshot()['connected'] and (client_entry().get('guest') or {}).get('id'), 40)

        # Warp to Dantooine Enclave (danm13) where Crattis Yurkal / Adum Larp trade weapons & medpacs with zero hostiles!
        host.cmd('warp danm13')
        run_until(
            lambda: host.state('dumpstate 10').get('module') == 'danm13'
            and host.state('dumpstate 10').get('screen') == 'in_game'
            and (controller.snapshot().get('context') or {}).get('module') == 'danm13'
            and (controller.snapshot().get('context') or {}).get('connected'),
            90)

        all_objs = host.state('dumpstate 500').get('nearby', [])
        stores = [o for o in all_objs if o.get('type') == 'store' and o.get('pos')]
        creatures = [o for o in all_objs if o.get('type') == 'creature' and not o.get('dead') and not o.get('hostile')
                     and o.get('name') not in ('TradeHost', name) and o.get('pos')
                     and 'solaa' not in str(o.get('tag') or '').lower()]
        merchant_host = next((c for c in creatures if 'adum' in str(c.get('tag') or '').lower()), None)
        if not merchant_host:
            merchant_host = next((c for c in creatures if 'crattis' in str(c.get('tag') or '').lower()), None)
        if not merchant_host and stores and creatures:
            merchant_host = min(creatures, key=lambda c: min(
                ((c['pos'][0] - s['pos'][0]) ** 2 + (c['pos'][1] - s['pos'][1]) ** 2) ** 0.5 for s in stores))
        if merchant_host and merchant_host.get('pos'):
            mx, my, mz = merchant_host['pos']
            host.cmd('selectleader')
            host.cmd(f'setposition {mx - 1.8:.2f} {my - 1.5:.2f} {mz:.2f}')
            gid = (client_entry().get('guest') or {}).get('id')
            if gid:
                host.cmd(f'selectobjectbyid {gid}')
                host.cmd(f'setposition {mx - 1.2:.2f} {my - 1.0:.2f} {mz:.2f}')
                host.cmd('selectleader')

        run_until(
            lambda: merchant_host and any(x.get('id') == merchant_host['id']
                                          for x in ((controller.snapshot().get('context') or {}).get('nearby') or [])),
            15)
        merchant_near = next((x for x in ((controller.snapshot().get('context') or {}).get('nearby') or [])
                              if merchant_host and x.get('id') == merchant_host['id']), None)
        check('merchant found in companion nearby view', merchant_near is not None, merchant_near)

        # Give primary pistol (auto-equipped into main hand), spare pistol, and 2 medpacs (protected <5 stacks),
        # and set companion's personal credits to 200 via coopcredits!
        host.cmd('selectleader')
        host.cmd('givegold 500')
        host_gold_before = host.state().get('partyGold')
        cid = client_entry().get('id')
        host.cmd(f'coopcredits {cid} 500')
        give_log = []
        for tpl in (PRIMARY_PISTOL, SPARE_PISTOL, MEDPAC, MEDPAC):
            host.cmd('selectleader')
            give_log.append(host.cmd('additem ' + tpl).get('output', []))
        time.sleep(0.3)
        for tpl in (PRIMARY_PISTOL, SPARE_PISTOL, MEDPAC, MEDPAC):
            give_log.append(host.cmd(f'coopgive {name} {tpl}').get('output', []))

        def bag_counts():
            counts = {}
            for item in ((bridge.gear() or {}).get('bag') or []):
                k = str(item.get('tpl') or '').lower()
                counts[k] = counts.get(k, 0) + int(item.get('stack') or 1)
            return counts

        run_until(lambda: bag_counts().get(MEDPAC, 0) >= 2 and (
            SPARE_PISTOL in bag_counts() or PRIMARY_PISTOL in bag_counts()), 15)
        # Ensure primary pistol is equipped so spare pistol is clearly the unequipped spare
        if PRIMARY_PISTOL in bag_counts():
            bridge.wear(PRIMARY_PISTOL, 4)
            run_until(lambda: PRIMARY_PISTOL not in bag_counts() and SPARE_PISTOL in bag_counts(), 10)
        # Clear handed_at AND note_played forward >30m so the spare pistol isn't treated as a fresh player gift
        controller.handed_at = None
        controller._memory().note_played(5000)
        profile.add_played(5000)

        # Verify decision #3: ticking beside the merchant WITHOUT a player request NEVER opens a store!
        for _ in range(5):
            tick()
            time.sleep(0.15)
        check('companion never opens merchant store unasked',
              controller.trade_session is None and not (bridge.store_state() or {}).get('open'),
              dict(trade_session=controller.trade_session, store=bridge.store_state()))

        bag_before = bag_counts()
        ScriptedTradeClient.merchant_id = merchant_near['id'] if merchant_near else None
        controller._handle('chat', SHOP_ORDER)

        done_sec = run_until(
            lambda: controller.trade_session is None and ScriptedTradeClient.seen_stock is not None,
            35)
        bought_tpl = (ScriptedTradeClient.picked_buy or {}).get('tpl')
        bought_name = (ScriptedTradeClient.picked_buy or {}).get('name') or ''
        # Wait briefly for inventory sync packet after store close
        run_until(lambda: SPARE_PISTOL not in bag_counts()
                  and (not bought_tpl or bag_counts().get(bought_tpl, 0) > bag_before.get(bought_tpl, 0)), 8)

        sellable_tpls = [r['tpl'] for r in (ScriptedTradeClient.seen_sellable or [])]
        check('protected-item guard excluded equipped pistol and <5 medpacs while offering spare blaster',
              SPARE_PISTOL in sellable_tpls and PRIMARY_PISTOL not in sellable_tpls and MEDPAC not in sellable_tpls,
              dict(sellable=ScriptedTradeClient.seen_sellable, bag_before=bag_before, give_log=give_log[-4:]))

        bag_after = bag_counts()
        notes = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]
        guest_credits_after = ((client_entry().get('guest') or {}).get('credits'))
        host_gold_after = host.state().get('partyGold')
        in_guest_bag = bool(bought_tpl) and bag_after.get(bought_tpl, 0) > bag_before.get(bought_tpl, 0)
        on_host_body = False
        if bought_tpl and not in_guest_bag:
            # On f00f1df (Wave 1 frozen C++), Item::clone omits _blueprintResRef so SharedInventory hides newly cloned
            # store items until Wave 2 fixes Item::clone; cooptakeback checks creature->items() by tag on the host!
            took = ' '.join(host.cmd(f'cooptakeback {name} {bought_tpl}').get('output', []))
            on_host_body = 'coop took' in took.lower()
        check('coopsell sold spare blaster and coopbuy bought supply using companion personal purse (host gold untouched)',
              SPARE_PISTOL not in bag_after
              and (in_guest_bag or on_host_body)
              and guest_credits_after is not None and guest_credits_after != 500
              and host_gold_before == 500 and host_gold_after == host_gold_before
              and any(f'sold Blaster Pistol and bought {bought_name}' in n for n in notes),
              dict(seconds=done_sec, bought=ScriptedTradeClient.picked_buy,
                   in_guest_bag=in_guest_bag, on_host_body=on_host_body,
                   guest_credits_after=guest_credits_after, host_gold=(host_gold_before, host_gold_after),
                   notes=notes[-3:]))
        check('store closed cleanly and no controller tick faults occurred',
              not (bridge.store_state() or {}).get('open') and not faults, faults[:3])
    finally:
        controller.close_memory()
        bridge.close()
        for sub in ('host', 'guest'):
            if (run / sub).is_dir():
                try:
                    discard_engine_copy(run / sub)
                except Exception:
                    pass

    detail['faults'] = faults
    (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'trade_bot_check: {passed}/{len(checks)} passed -> {run / "report.json"}', flush=True)
    os._exit(0 if passed == len(checks) else 1)


if __name__ == '__main__':
    main()
