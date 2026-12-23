"""Unit & HTTP tests for Arma-style Dedicated Sandbox Server, AI fallback ping, loot stripper, 5-phase boss & Lv 8 trials."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import launcher_app, sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.player2 import Player2Error  # noqa: E402
from test_launcher_server import _make_fake_kotor, _make_fake_mod_root  # noqa: E402


def _entry(host, name):
    """The client entry the server hands a system when this player acts in the world."""
    return next(c for c in host.clients if c['name'] == name)


class FakeDedicatedHost:
    """In-memory dedicated host console double for testing world simulation & trials without engine.exe."""

    def __init__(self, module='danm14aa'):
        self.commands = []
        self.selected = 1
        self.next_id = 500
        self.boss_hp = 400
        self.boss_dead = False
        self.trial_champ_id = None
        self.trial_champ_dead = False
        self.chat_lines = []
        self.clients = [
            dict(
                id=7,
                name='Kael',
                guest=dict(id=200, name='Kael', level=1, xp=0, credits=100, hp=30, position=[12.0, 12.0, 0.0]),
            )
        ]
        self.containers = [
            dict(id=301, tag='chest_a', type='placeable', hasInventory=True, itemCount=3, pos=[15.0, 15.0, 0.0]),
            dict(id=302, tag='chest_b', type='placeable', hasInventory=True, itemCount=2, pos=[18.0, 15.0, 0.0]),
        ]
        self.legends = []
        self.spawned = []
        self.leader_items = []
        self.module = module
        self.guest_classes = {200: 0}
        self.positions = {}
        self.granted_by_who = {}
        self.perks = []
        self.tuned_npcs = []
        self.revived = []
        self.redirects = []
        self.object_actions = {}
        self.vault_strict = True
        self.vault_store = {}
        self.placeables = []
        self.interactions = []
        self.menus_sent = []
        self.hud_updates = []
        self.phase_isolate = False
        self.expected_phases = {}
        self.phases = {}
        self.phase_messages = []
        self.direct_messages = []
        self.doors_opened = 0
        self.outbound_cluster_chat = []
        self.injected_chat = []
        self.barks = []

    def _find_client(self, who):
        low = str(who).lower()
        for c in self.clients:
            gname = str((c.get('guest') or {}).get('name') or c.get('name') or '').lower()
            if str(c.get('id')) == str(who) or gname == low:
                return c
        return None

    def cmd(self, command):
        self.commands.append(command)
        if command == 'dedicated shutdown':
            return dict(ok=True, output=['{"ok":true,"shuttingDown":true}'])
        if command == 'dedicated save':
            self.request_id = getattr(self, 'request_id', 0) + 1
            return dict(ok=True, output=[json.dumps(dict(ok=True, saving=True, slot=getattr(self, 'save_slot', 1000), requestId=self.request_id))])
        parts = command.split()
        verb = parts[0] if parts else ''
        if verb == 'coopsandbox' and len(parts) >= 2:
            op = parts[1].lower()
            if op in ('stage_restart', 'cancel_restart'):
                pending = op == 'stage_restart'
                if (pending and getattr(self, 'prepared', None)) or (
                        not pending and getattr(self, 'prepared', None) not in (None, parts[2])):
                    return dict(ok=False)
                self.prepared = parts[2] if pending else None
                return dict(ok=True, output=[json.dumps(dict(ok=True, attempt=parts[2], restartPending=pending))])
            if op == 'init_host':
                return dict(ok=True, output=[json.dumps(dict(ok=True, module=self.module, leader=1, neutralized=0))])
            if op == 'spawn':
                tpl = parts[2]
                x, y, z = float(parts[3]), float(parts[4]), float(parts[5])
                hp_ov = int(parts[7]) if len(parts) >= 8 else 0
                self.next_id += 1
                cid = self.next_id
                mhp = hp_ov if hp_ov > 0 else (400 if tpl == 'g_darkjedi005' else 80)
                self.spawned.append(dict(id=cid, tpl=tpl, type='creature', maxhp=mhp, hp=mhp, dead=False, pos=[x, y, z]))
                return dict(ok=True, output=[json.dumps(dict(ok=True, id=cid, tpl=tpl, hp=mhp, maxhp=mhp))])
            if op == 'grant':
                who, xp_d, cr_d = parts[2], int(parts[3]), int(parts[4])
                csv_items = parts[5] if len(parts) >= 6 else '-'
                added = []
                if csv_items and csv_items != '-':
                    added = [t.strip().lower() for t in csv_items.split(',') if t.strip() and t.strip() != '-']
                bucket = self.granted_by_who.setdefault(str(who), [])
                bucket.extend(added)
                c = self._find_client(who)
                if c:
                    c['guest']['xp'] = int(c['guest'].get('xp') or 0) + max(0, xp_d)
                    c['guest']['credits'] = min(10000000, max(0, int(c['guest'].get('credits') or 0) + cr_d))
                recipient = (c.get('name') or (c.get('guest') or {}).get('name')) if c else who
                return dict(ok=True, output=[json.dumps(dict(ok=True, guest=recipient, xp=(c['guest']['xp'] if c else xp_d),
                            credits=(c['guest']['credits'] if c else cr_d), items=added, skipped=[]))])
            if op == 'move':
                who = parts[2]
                pos = [float(parts[3]), float(parts[4]), float(parts[5])]
                self.positions[str(who)] = pos
                c = self._find_client(who)
                if c:
                    c['guest']['position'] = pos
                    if len(parts) >= 7:
                        try:
                            new_hp = int(parts[6])
                            if new_hp > 0:
                                mhp = int(c['guest'].get('maxHp') or c['guest'].get('maxhp') or 100)
                                c['guest']['hp'] = mhp if new_hp >= 9000 else min(mhp, new_hp)
                        except ValueError:
                            pass
                return dict(ok=True, output=[json.dumps(dict(ok=True, id=(c['guest']['id'] if c else 0)))])
            if op == 'rest':
                who = parts[2]
                c = self._find_client(who)
                if c:
                    mhp = int(c['guest'].get('maxHp') or c['guest'].get('maxhp') or 100)
                    c['guest']['hp'] = mhp
                    mfp = int(c['guest'].get('maxFp') or c['guest'].get('maxfp') or 40)
                    c['guest']['fp'] = mfp
                return dict(ok=True, output=[json.dumps(dict(ok=True, rested=True, long_rests=1, short_rests=0))])
            if op == 'party' and parts[2] in ('set', 'clear') or op == 'pvp' and parts[2] == 'peace':
                target = self._find_client(parts[-1])
                if not target:
                    payload = dict(ok=False)
                elif op == 'pvp':
                    payload = dict(ok=True, cleared=target['name'])
                elif parts[2] == 'set':
                    payload = dict(ok=True, party_id=int(parts[3]), members=[target['name']])
                else:
                    payload = dict(ok=True, party_id=0, player=target['name'])
                return dict(ok=True, output=[json.dumps(payload)])
            if op == 'set_alignment':
                target = self._find_client(parts[2])
                payload = (dict(ok=True, player=target['name'], good_evil=int(parts[3]))
                           if target else dict(ok=False))
                return dict(ok=True, output=[json.dumps(payload)])
            if op in ('party', 'pvp', 'npc_order'):
                return dict(ok=True, output=[json.dumps(dict(ok=True, op=op, args=parts[2:]))])
            if op == 'phase':
                sub = parts[2].lower() if len(parts) >= 3 else 'status'
                if sub == 'isolate':
                    self.phase_isolate = (len(parts) >= 4 and parts[3] != '0')
                    return dict(ok=True, output=[json.dumps(dict(ok=True, isolate=self.phase_isolate))])
                if sub == 'expect' and len(parts) >= 5:
                    self.expected_phases[parts[3]] = int(parts[4])
                    return dict(ok=True, output=[json.dumps(dict(ok=True, player=parts[3], phase_id=int(parts[4])))])
                if sub == 'set' and len(parts) >= 5:
                    target = self._find_client(parts[3])
                    if not target:
                        raise RuntimeError('no such player')
                    self.phases[parts[3]] = int(parts[4])
                    return dict(ok=True, output=[json.dumps(dict(ok=True, player=target['name'], phase_id=int(parts[4])))])
                if sub == 'clear_all':
                    self.phase_isolate = False
                    self.expected_phases.clear()
                    self.phases.clear()
                    return dict(ok=True, output=[json.dumps(dict(ok=True))])
                return dict(ok=True, output=[json.dumps(dict(ok=True, isolate=self.phase_isolate, guests=[]))])
            if op == 'say_phase' and len(parts) >= 4:
                self.phase_messages.append((int(parts[2]), ' '.join(parts[3:])))
                return dict(ok=True, output=[json.dumps(dict(ok=True, phase_id=int(parts[2]), sent=1))])
            if op == 'say_to' and len(parts) >= 4:
                self.direct_messages.append((parts[2], ' '.join(parts[3:])))
                return dict(ok=True, output=[json.dumps(dict(ok=True, guest=parts[2]))])
            if op == 'open_doors':
                self.doors_opened += 1
                return dict(ok=True, output=[json.dumps(dict(ok=True, opened=4))])
            if op == 'revive':
                who = parts[2]
                pos = [float(parts[3]), float(parts[4]), float(parts[5])]
                pct = int(parts[6]) if len(parts) >= 7 else 100
                self.revived.append((str(who), pos, pct))
                self.positions[str(who)] = pos
                c = self._find_client(who)
                if c:
                    c['guest']['hp'] = 60
                    c['guest']['position'] = pos
                return dict(ok=True, output=[json.dumps(dict(ok=True, hp=60, dead=False))])
            if op == 'redirect':
                who, target = parts[2], parts[3]
                self.redirects.append((str(who), target))
                c = self._find_client(who)
                if c in self.clients:
                    self.clients.remove(c)
                return dict(ok=True, output=[json.dumps(dict(ok=True, guest=who, target=target))])
            if op == 'chat_poll':
                msgs = list(self.outbound_cluster_chat)
                self.outbound_cluster_chat.clear()
                return dict(ok=True, output=[json.dumps(dict(ok=True, messages=msgs))])
            if op == 'chat_inject' and len(parts) >= 6:
                import base64 as _b64
                ch_id = parts[2]
                col = int(parts[3])
                sname = _b64.b64decode(parts[4]).decode('utf-8', 'replace')
                tbody = _b64.b64decode(parts[5]).decode('utf-8', 'replace')
                tgt = ' '.join(parts[6:]) if len(parts) >= 7 else ''
                self.injected_chat.append(dict(channel=ch_id, colour=col, name=sname, text=tbody, target=tgt))
                return dict(ok=True, output=[json.dumps(dict(ok=True, channel=ch_id, target=tgt))])
            if op == 'set_faction':
                return dict(ok=True, output=[json.dumps(dict(ok=True))])
            if op == 'kill':
                kid = int(parts[2])
                for s in self.spawned:
                    if s['id'] == kid:
                        s['dead'] = True
                        s['hp'] = 0
                return dict(ok=True, output=[json.dumps(dict(ok=True, id=kid))])
            if op == 'perk':
                who = parts[2]
                feats = [] if parts[3] == '-' else [int(x) for x in parts[3].split(',') if x]
                spells = [] if parts[4] == '-' else [int(x) for x in parts[4].split(',') if x]
                fp_bonus = int(parts[5]) if len(parts) >= 6 and parts[5] != '-' else 0
                self.perks.append(dict(who=who, feats=feats, spells=spells, fp_bonus=fp_bonus))
                return dict(ok=True, output=[json.dumps(dict(ok=True, guest=who, feats=feats, spells=spells, fp=fp_bonus))])
            if op == 'abort_dialog':
                return dict(ok=True, output=[json.dumps(dict(ok=True, aborted=False))])
            if op == 'tune_npc':
                cid = int(parts[2])
                hp_spec = parts[3]
                fp_pool = 0 if parts[4] == '-' else int(parts[4])
                ai_prof = parts[5]
                ent = next((s for s in self.spawned if s['id'] == cid), None)
                mhp = int(ent['maxhp']) if ent else 100
                cur = int(ent['hp']) if ent else 100
                if hp_spec and hp_spec != '-':
                    if hp_spec.lower().startswith('x'):
                        new_m = max(50, int(round(mhp * float(hp_spec[1:]))))
                    else:
                        new_m = max(50, int(hp_spec))
                    new_c = new_m if cur >= mhp else max(1, int(round(cur * new_m / max(1, mhp))))
                    mhp, cur = new_m, new_c
                    if ent:
                        ent['maxhp'] = mhp
                        ent['hp'] = cur
                        if ent['tpl'] == 'g_darkjedi005':
                            self.boss_hp = cur
                rec = dict(id=cid, hp=cur, maxhp=mhp, fp=fp_pool, maxfp=fp_pool, ai_profile=ai_prof)
                self.tuned_npcs.append(rec)
                return dict(ok=True, output=[json.dumps(dict(ok=True, **rec))])
            if op == 'npc_status':
                cid = int(parts[2])
                ent = next((s for s in self.spawned if s['id'] == cid), None)
                tuned = next((t for t in reversed(self.tuned_npcs) if t['id'] == cid), None)
                return dict(ok=True, output=[json.dumps(dict(
                    ok=True,
                    id=cid,
                    hp=(ent['hp'] if ent else 0),
                    maxhp=(ent['maxhp'] if ent else 0),
                    fp=(tuned['fp'] if tuned else 0),
                    maxfp=(tuned['maxfp'] if tuned else 0),
                    dead=(ent['dead'] if ent else True),
                    ai_profile=(tuned['ai_profile'] if tuned else 'default'),
                    rounds=2,
                    force_casts=2,
                    combos=1,
                    last_reason='combo:exploit_cc',
                    last_spell=25,
                ))])
            if op == 'damage':
                cid = int(parts[2])
                amt = int(parts[3])
                ent = next((s for s in self.spawned if s['id'] == cid), None)
                if ent:
                    if ent['tpl'] == 'g_darkjedi005':
                        self.boss_hp = max(1, self.boss_hp - amt)
                        ent['hp'] = self.boss_hp
                    else:
                        ent['hp'] = max(0, int(ent['hp']) - amt)
                        if ent['hp'] == 0:
                            ent['dead'] = True
                    return dict(ok=True, output=[json.dumps(dict(ok=True, id=cid, hp=ent['hp'], maxhp=ent['maxhp'], dead=ent['dead']))])
                return dict(ok=True, output=[json.dumps(dict(ok=True, id=cid, hp=100))])
            if op == 'sethp':
                cid = int(parts[2])
                hpv = int(parts[3])
                ent = next((s for s in self.spawned if s['id'] == cid), None)
                if ent:
                    clamped = max(1, min(int(ent['maxhp']), hpv))
                    ent['hp'] = clamped
                    if ent['tpl'] == 'g_darkjedi005':
                        self.boss_hp = clamped
                    return dict(ok=True, output=[json.dumps(dict(ok=True, id=cid, hp=clamped, maxhp=ent['maxhp']))])
                return dict(ok=True, output=[json.dumps(dict(ok=True, id=cid, hp=hpv))])
            if op == 'vfx':
                return dict(ok=True, output=[json.dumps(dict(ok=True, row=int(parts[2]), target_id=int(parts[3]) if parts[3].isdigit() else 0))])
            if op == 'safe_point':
                return dict(ok=True, output=[json.dumps(dict(ok=True, x=float(parts[2]), y=float(parts[3]), z=float(parts[4]), clearance=1.2, on_walkmesh=True))])
            if op == 'vault_mode':
                self.vault_strict = bool(int(parts[2]))
                return dict(ok=True, output=[json.dumps(dict(ok=True, strict=self.vault_strict))])
            if op == 'vault_export':
                filt = parts[2].lower() if len(parts) >= 3 else ''
                for c in self.clients:
                    gn = (c.get('guest') or {}).get('name') or c.get('name')
                    if gn:
                        self.vault_store.setdefault(gn, dict(name=gn, token=str(1000 + int(c['id'])), b64='RkFLRV9WQVVMVA=='))
                out_players = [
                    rec for gn, rec in self.vault_store.items()
                    if not filt or str(gn).lower() == filt
                ]
                return dict(ok=True, output=[json.dumps(dict(ok=True, players=out_players))])
            if op == 'vault_import':
                pname, tok, b64 = parts[2], parts[3], parts[4]
                self.vault_store[pname] = dict(name=pname, token=tok, b64=b64)
                return dict(ok=True, output=[json.dumps(dict(ok=True, name=pname, token=tok))])
            if op == 'spawn_placeable':
                self.next_id += 1
                pid = self.next_id
                rec = dict(id=pid, appearance=int(parts[2]), tag=parts[3], role=parts[4],
                           x=float(parts[5]), y=float(parts[6]), z=float(parts[7]),
                           name=' '.join(parts[9:]))
                self.placeables.append(rec)
                return dict(ok=True, output=[json.dumps(dict(ok=True, **rec))])
            if op == 'remove_object':
                oid = int(parts[2])
                self.placeables = [p for p in self.placeables if p['id'] != oid]
                self.containers = [c for c in self.containers if c.get('id') != oid]
                self.spawned = [s for s in self.spawned if int(s.get('id') or 0) != oid]
                return dict(ok=True, output=[json.dumps(dict(ok=True, removed=True, id=oid))])
            if op == 'inventory':
                who = parts[2]
                c = self._find_client(who)
                cr = int((c.get('guest') or {}).get('credits') or 0) if c else 0
                raw_items = list(self.granted_by_who.get(str(who), ()))
                items = [dict(resref=rr, name=rr, stack=1) for rr in raw_items]
                return dict(ok=True, output=[json.dumps(dict(ok=True, credits=cr, items=items))])
            if op == 'take_item' and len(parts) >= 4:
                who = parts[2]
                tpl = str(parts[3]).strip().lower()
                cnt = max(1, int(parts[4])) if len(parts) >= 5 else 1
                bag = self.granted_by_who.setdefault(str(who), [])
                removed = 0
                kept = []
                for rr in bag:
                    if rr.lower() == tpl and removed < cnt:
                        removed += 1
                    else:
                        kept.append(rr)
                self.granted_by_who[str(who)] = kept
                return dict(ok=True, output=[json.dumps(dict(ok=True, removed=removed))])
            if op == 'npc_bark' and len(parts) >= 6:
                self.barks.append((parts[2], ' '.join(parts[6:])))
                return dict(ok=True, output=[json.dumps(dict(ok=True))])
            if op == 'interact_poll':
                evs = list(self.interactions)
                self.interactions.clear()
                return dict(ok=True, output=[json.dumps(dict(ok=True, events=evs))])
            if op == 'send_menu':
                self.menus_sent.append((parts[2], parts[3]))
                return dict(ok=True, output=[json.dumps(dict(ok=True, guest=parts[2]))])
            if op in ('mmo_hud', 'mmo_hud_to'):
                self.hud_updates.append(parts[-1])
                return dict(ok=True, output=[json.dumps(dict(ok=True, updates=len(self.hud_updates)))])
            if op == 'set_name':
                return dict(ok=True, output=[json.dumps(dict(ok=True))])
            if op == 'promote_class' and len(parts) >= 4:
                who = parts[2]
                cls_id = int(parts[3])
                c = self._find_client(who)
                if c is None:
                    raise RuntimeError('guest not found')
                lvl = max(int(c['guest'].get('level') or 1), 1 if int(c['guest'].get('xp') or 0) < 28000 else 8)
                if lvl < 8:
                    raise RuntimeError('promote_class requires level >= 8')
                cur_cls = self.guest_classes.get(c['guest']['id'], 0)
                if cur_cls in (3, 4, 5) and cls_id in (9, 10, 17):
                    raise RuntimeError('Force users cannot take non-Force advanced classes')
                self.guest_classes[c['guest']['id']] = cls_id
                c['guest']['classes'] = [{'clazz': cls_id, 'level': lvl}]
                return dict(ok=True, output=[json.dumps(dict(ok=True, class_id=cls_id, level=lvl))])
            if op == 'set_level' and len(parts) >= 4:
                who = parts[2]
                lvl = max(1, min(20, int(parts[3])))
                c = self._find_client(who)
                if c is None:
                    raise RuntimeError('guest not found')
                c['guest']['level'] = lvl
                c['guest']['xp'] = max(int(c['guest'].get('xp') or 0), ((lvl - 1) * lvl // 2) * 1000)
                return dict(ok=True, output=[json.dumps(dict(ok=True, level=lvl))])
        elif verb == 'selectobjectbyid':
            self.selected = int(parts[1])
        elif verb == 'selectleader':
            self.selected = 1
        elif verb == 'giveloot':
            self.leader_items.append(parts[2])
        elif verb == 'setposition' and len(parts) >= 4:
            self.positions[self.selected] = [float(parts[1]), float(parts[2]), float(parts[3])]
        elif verb == 'warp' and len(parts) >= 2:
            self.module = parts[1].lower()
            self.spawned = []
            self.legends = []
        elif verb == 'coopawaken':
            pass
        elif verb == 'coopchat':
            return dict(ok=True, output=list(self.chat_lines))
        elif verb == 'setvitals':
            target_id = next((int(p[1:]) for p in parts if p.startswith('@') and p[1:].isdigit()), None)
            boss_ids = {s['id'] for s in self.spawned if s['tpl'] == 'g_darkjedi005'}
            if target_id is None or target_id in boss_ids:
                for p in parts:
                    if p.startswith('hp='):
                        self.boss_hp = int(p.split('=', 1)[1])
        return dict(ok=True, output=[])

    def state(self, command='netstatus'):
        if command == 'dedicated status':
            return dict(state='running', saveSlot=getattr(self, 'save_slot', 1000), manualSave=dict(id=self.request_id, result='durable'))
        if command == 'netstatus':
            return dict(clients=list(self.clients), legends=list(self.legends))
        if command.startswith('dumpstate'):
            nearby = list(self.containers) + list(self.legends)
            for s in self.spawned:
                entry = dict(s)
                if entry['tpl'] == 'g_darkjedi005':
                    entry['hp'] = self.boss_hp
                    entry['dead'] = self.boss_dead
                if self.trial_champ_id and entry['id'] == self.trial_champ_id:
                    entry['dead'] = self.trial_champ_dead
                nearby.append(entry)
            return dict(
                module=self.module,
                screen='in_game',
                paused=False,
                tick=99,
                leader=1,
                leaderPos=[10.0, 10.0, 0.0],
                nearby=nearby,
            )
        if command.startswith('dumpobject '):
            oid = int(command.split()[1])
            return dict(id=oid, actions=list(self.object_actions.get(oid) or ()))
        if command.startswith('cooplegend '):
            import base64
            spec = json.loads(base64.b64decode(command.split(' ', 1)[1]).decode('utf-8'))
            self.next_id += 1
            entry = dict(id=self.next_id, tag=spec['tag'], name=spec['name'], type='creature',
                         maxhp=120, hp=120, dead=False, talkRequests=0, position=[11.0, 11.0, 0.0], pos=[11.0, 11.0, 0.0])
            self.legends.append(entry)
            return entry
        return {}


class AiFallbackPingTests(unittest.TestCase):
    def test_openrouter_primary_fallback_auth_error_and_player2(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. Primary OpenRouter succeeds directly -> fallback_used=False
            class PrimaryOkClient:
                last_model = 'anthropic/claude-haiku-5.5'

                def __init__(self, gid, *, route=None, root=None, **kw):
                    self.route = route

                def _structured_call(self, messages, name, schema, resource, check, **kw):
                    return check(dict(connected=True, greeting='Sector beacons online.'))

            res1 = sbx_srv.ping_ai_backend(
                root,
                dict(ai_provider='openrouter', primary_model='anthropic/claude-haiku-5.5',
                     fallback_models=['google/gemini-2.5-flash']),
                explicit_key='sk-or-test-1234567890',
                client_factory=PrimaryOkClient,
            )
            self.assertTrue(res1['ok'])
            self.assertFalse(res1['fallback_used'])
            self.assertEqual(res1['model_used'], 'anthropic/claude-haiku-5.5')
            self.assertIn('Yep, connected!', res1['message'])

            # 2. Primary 503 fails -> automatically succeeds on fallback_models[0]
            seen_models = []

            class FallbackClient:
                last_model = None

                def __init__(self, gid, *, route=None, root=None, **kw):
                    self.route = route

                def _structured_call(self, messages, name, schema, resource, check, **kw):
                    seen_models.append(self.route.model)
                    if self.route.model == 'anthropic/claude-haiku-5.5':
                        err = Player2Error('Upstream overloaded')
                        err.status = 503
                        raise err
                    self.last_model = self.route.model
                    return check(dict(connected=True, greeting='Fallback relay responding.'))

            res2 = sbx_srv.ping_ai_backend(
                root,
                dict(ai_provider='openrouter', primary_model='anthropic/claude-haiku-5.5',
                     fallback_models=['google/gemini-2.5-flash', 'deepseek/deepseek-chat-v3.1']),
                explicit_key='sk-or-test-1234567890',
                client_factory=FallbackClient,
            )
            self.assertTrue(res2['ok'])
            self.assertTrue(res2['fallback_used'])
            self.assertEqual(res2['model_used'], 'google/gemini-2.5-flash')
            self.assertEqual(seen_models, ['anthropic/claude-haiku-5.5', 'google/gemini-2.5-flash'])

            # 3. 401 bad key stops immediately without burning fallback calls
            calls_401 = []

            class BadKeyClient:
                def __init__(self, gid, *, route=None, root=None, **kw):
                    self.route = route

                def _structured_call(self, *a, **kw):
                    calls_401.append(self.route.model)
                    err = Player2Error('Unauthorized key')
                    err.status = 401
                    raise err

            res3 = sbx_srv.ping_ai_backend(
                root,
                dict(ai_provider='openrouter', primary_model='anthropic/claude-haiku-5.5',
                     fallback_models=['google/gemini-2.5-flash']),
                explicit_key='sk-or-bad-key-123456',
                client_factory=BadKeyClient,
            )
            self.assertFalse(res3['ok'])
            self.assertEqual(len(calls_401), 1)

            # 4. Player2 ping works too
            outer = self

            class P2OkClient:
                last_model = 'player2-default'

                def __init__(self, gid, *, route=None, root=None, **kw):
                    self.route = route

                def _structured_call(self, messages, name, schema, resource, check, **kw):
                    outer.assertEqual(self.route.provider, 'player2')
                    return check(dict(connected=True, greeting='Player2 daemon ready.'))

            res4 = sbx_srv.ping_ai_backend(root, dict(ai_provider='player2'), client_factory=P2OkClient)
            self.assertTrue(res4['ok'], res4.get('message'))
            self.assertEqual(res4['provider'], 'player2')


class DedicatedEconomyBossAndTrialTests(unittest.TestCase):
    def test_strip_static_uniques_seed_chests_and_5_phase_boss_plus_lv8_trial(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = sbx_srv.SandboxServerConfig(
                zone_id='danm14aa', bot_count=0, xp_multiplier=1.0,
                jedi_unlock_level=8, chest_respawn_sec=120, boss_force_ward=False,
                admin_players=['Kael', 'Aria', 'Jax'],
            ).clean()
            host = FakeDedicatedHost()
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
            daemon = sbx_srv.SandboxServerDaemon(root, host, root / 'srv', cfg, ai_router=router, seed=3)
            boot = daemon.initialize_world()

            # 1. Static containers stripped and seeded with randomized non-unique loot ONLY
            self.assertEqual(boot['containers_stripped'], 2)
            self.assertEqual(boot['containers_seeded'], 2)
            self.assertIn('takefrom 301', host.commands)
            self.assertIn('takefrom 302', host.commands)
            cg_items = [c.split()[1] for c in host.commands if c.startswith('containergive ')]
            self.assertGreaterEqual(len(cg_items), 2)
            self.assertTrue(all(not sbx_srv.is_unique_item(i) for i in cg_items))

            # Negative cooldown check: chest does not prematurely refill before chest_respawn_sec
            before_cg = len(cg_items)
            daemon.step()
            after_cg = len([c for c in host.commands if c.startswith('containergive ')])
            self.assertEqual(before_cg, after_cg)

            # 2. Level gate: Lv 1 Kael cannot begin the Jedi trials
            lv1 = daemon._start_faction_induction(_entry(host, 'Kael'), 'jedi_order')
            self.assertEqual(lv1.get('reason'), 'level_too_low')
            daemon.step()
            self.assertFalse(daemon.players['Kael']['awakened'])
            self.assertTrue(any('Earn Level 8' in e for e in daemon.events))

            # 3. Promote Kael to Lv 8; the Jedi Enclave HQ (danm13) Lore Induction completes Awakening
            host.clients[0]['guest']['xp'] = 28000
            host.clients[0]['guest']['level'] = 8
            daemon.step()
            self.assertFalse(daemon.players['Kael']['awakened'])

            # Arrive at Jedi Enclave HQ (danm13) to undertake Master Vandar's Three Trials
            daemon.zone = sbx_srv.sandbox_mod.ZONE_BY_ID['danm13']
            ind_res = daemon._start_faction_induction(host.clients[0], 'jedi_order')
            self.assertTrue(ind_res['started'])
            qid = ind_res['qid']
            # Stage 0: Code Trial Pillar -> answer Jedi Code right option (menu 0)
            nid = daemon.dq_spawns[qid]['nexus_id']
            host.interactions.append({'clientId': 7, 'player': 'Kael', 'role': f'dq_nexus_{qid}', 'targetId': nid})
            daemon.step()
            host.chat_lines.append('Kael: !_menu 0')
            daemon.step()
            # Stage 1: Trial Arbiter Sentinel defeated
            champ_id = daemon.dq_spawns[qid]['champion_id']
            for sp in host.spawned:
                if sp['id'] == champ_id:
                    sp['dead'] = True
            daemon.step()
            # Stage 2: Loot Attuned Adegan Crystal -> Turn in to Master Vandar!
            did = daemon.dq_spawns[qid]['drop_id']
            host.interactions.append({'clientId': 7, 'player': 'Kael', 'role': f'dq_drop_{qid}', 'targetId': did})
            daemon.step()
            ok_ti, _ = daemon._handle_dynamic_quest_turnin('Kael', host.clients[0], daemon.players['Kael']['active_dynamic_quests'][0])
            daemon.zone = sbx_srv.sandbox_mod.ZONE_BY_ID['danm14aa']
            self.assertTrue(ok_ti)
            self.assertTrue(daemon.players['Kael']['awakened'])
            self.assertEqual(daemon.players['Kael']['rank'], 'Padawan')
            self.assertIn('jedi_order', daemon.players['Kael']['affiliations'])
            self.assertTrue(any(c.startswith('coopsandbox perk 7 ') for c in host.commands))
            self.assertIn('g_w_lghtsbr01', host.granted_by_who.get('7', []))
            self.assertIn('g_a_jedirobe01', host.granted_by_who.get('7', []))

            # 4. 4-Phase Raid World Boss: multi-factor HP pool (>= 2000), dynamic player scaling,
            #    percentage phase transitions (75% -> 50% -> 25%) WITHOUT resetting HP to 100%, and loot drop.
            self.assertEqual(daemon.boss['total_phases'], 4)
            self.assertEqual(daemon.boss['phase'], 4)
            self.assertGreaterEqual(daemon.boss['maxhp'], 2000)
            self.assertGreaterEqual(host.boss_hp, 2000)
            boss_tune = next((t for t in host.tuned_npcs if t['id'] == daemon.boss['id']), None)
            self.assertIsNotNone(boss_tune)
            self.assertEqual(boss_tune['ai_profile'], 'raid_boss')
            self.assertGreaterEqual(boss_tune['maxfp'], 400)

            base_boss_hp = daemon.boss['maxhp']
            # Joining 2 additional players (total 3) scales Phase-1 Raid Boss HP upward
            host.clients.extend([
                dict(id=8, name='Lyra', guest=dict(id=201, name='Lyra', level=5, xp=10000, credits=200, hp=60, position=[13.0, 12.0, 0.0])),
                dict(id=9, name='Vex', guest=dict(id=202, name='Vex', level=5, xp=10000, credits=200, hp=60, position=[14.0, 12.0, 0.0])),
            ])
            daemon.step()
            self.assertGreater(daemon.boss['maxhp'], base_boss_hp)
            scaled_mhp = daemon.boss['maxhp']

            for frac, expected_phase in ((0.74, 3), (0.49, 2), (0.24, 1)):
                target_hp = int(scaled_mhp * frac)
                host.boss_hp = target_hp
                daemon.step()
                self.assertEqual(daemon.boss['phase'], expected_phase)
                self.assertEqual(host.boss_hp, target_hp)  # Never resets HP back to 100%!
            host.boss_hp = 0
            host.boss_dead = True
            daemon.step()
            self.assertEqual(daemon.boss_kills, 1)
            self.assertIsNone(daemon.boss['id'])
            from kotor_player2 import mmo_economy as _econ_mod, mmo_raids as _raids_mod
            valid_non_bis = {tpl for tpl, _ in _raids_mod.WORLD_BOSS_NON_BIS_LOOT_K1}
            given_to_kael = set(host.granted_by_who.get('7', []))
            self.assertTrue(bool(given_to_kael & valid_non_bis))
            self.assertFalse(any(_econ_mod.is_raid_restricted(it) for it in given_to_kael))

    def test_starter_kits_districts_mob_drops_chest_loot_and_planetary_travel(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            mod_dir = root / 'test-install' / 'modules'
            mod_dir.mkdir(parents=True, exist_ok=True)
            (mod_dir / 'danm14aa.rim').write_bytes(b'RIM ')
            (mod_dir / 'danm13.rim').write_bytes(b'RIM ')
            (mod_dir / 'ebo_m12aa.rim').write_bytes(b'RIM ')
            (mod_dir / 'korr_m33aa.rim').write_bytes(b'RIM ')
            cfg = sbx_srv.SandboxServerConfig(
                zone_id='danm14aa', bot_count=0, xp_multiplier=1.0,
                jedi_unlock_level=8, chest_respawn_sec=120, boss_force_ward=False,
                admin_players=['Kael', 'Aria', 'Jax'],
            ).clean()
            host = FakeDedicatedHost()
            host.clients = [
                dict(id=7, name='Aria', guest=dict(id=200, name='Aria', level=1, xp=0, credits=100, hp=30, position=[12.0, 12.0, 0.0], classes=[{'clazz': 0, 'level': 1}])),
                dict(id=8, name='Vex', guest=dict(id=201, name='Vex', level=1, xp=0, credits=100, hp=30, position=[12.0, 12.0, 0.0], classes=[{'clazz': 1, 'level': 1}])),
                dict(id=9, name='Jax', guest=dict(id=202, name='Jax', level=1, xp=0, credits=100, hp=30, position=[12.0, 12.0, 0.0], classes=[{'clazz': 2, 'level': 1}])),
            ]
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
            daemon = sbx_srv.SandboxServerDaemon(root, host, root / 'srv', cfg, ai_router=router, seed=7)
            daemon.initialize_world()
            daemon.step()

            # Zero legacy coopgive / spawncreature / selectobjectbyid shortcuts used
            self.assertFalse(any(c.startswith(('coopgive ', 'spawncreature ', 'givexp ')) for c in host.commands))

            # 1. All 3 classes received proficiency-legal starter gear & spread districts
            aria_items = set(host.granted_by_who.get('7', []))
            vex_items = set(host.granted_by_who.get('8', []))
            jax_items = set(host.granted_by_who.get('9', []))
            self.assertIn('g_a_class6001', aria_items)
            self.assertIn('g_a_class5001', vex_items)
            self.assertIn('g_a_class4001', jax_items)
            self.assertEqual(daemon.players['Aria']['district'], 'hub_plaza')
            self.assertEqual(daemon.players['Vex']['district'], 'frontier_camp')
            self.assertEqual(daemon.players['Jax']['district'], 'outpost_ridge')

            # 2. Negative & positive !spawn + !class commands
            host.chat_lines.append('Jax: !spawn nowhere_land')
            daemon.step()
            self.assertTrue(any('districts here are' in e for e in daemon.events))
            host.chat_lines.append('Jax: !spawn hub_plaza')
            daemon.step()
            self.assertEqual(daemon.players['Jax']['district'], 'hub_plaza')
            self.assertIn('9', host.positions)

            # 3. Guaranteed non-unique monster gear drop on first camp kill + !loot chest claim
            first_camp = daemon.camps[0]
            dead_mid = next(iter(first_camp['mobs']))
            for entry in host.spawned:
                if entry['id'] == dead_mid:
                    entry['dead'] = True
            daemon.step()
            self.assertGreaterEqual(daemon.mob_drops_granted, 1)
            for pname in ('Aria', 'Vex', 'Jax'):
                self.assertEqual(daemon.players[pname]['drops_received'], 1)
            all_given = [tpl for bucket in host.granted_by_who.values() for tpl in bucket]
            self.assertTrue(all(not sbx_srv.is_unique_item(tpl) for tpl in all_given))

            # !loot claims nearby chest once, then respects cooldown
            daemon._claim_nearby_chest(_entry(host, 'Aria'), time.monotonic())
            daemon.step()
            self.assertTrue(any('[CHEST]' in e for e in daemon.events))

            # 4. Ebon Hawk Travel Rules: direct cross-planet teleport from danm14aa is rejected!
            daemon._travel_to_zone('Aria', 'korr_m33aa', guest_entry=_entry(host, 'Aria'))
            daemon.step()
            self.assertEqual(daemon.zone.zone_id, 'danm14aa')
            self.assertTrue(any('[EBON HAWK REQUIRED]' in e for e in daemon.events))

            # Same-planet travel (`danm14aa -> danm13` Jedi Enclave Spaceport) -> `!board` -> `ebo_m12aa` -> disembark `korr_m33aa`
            daemon._travel_to_zone('Aria', 'danm13', guest_entry=_entry(host, 'Aria'))
            daemon.step()
            self.assertEqual(daemon.zone.zone_id, 'danm13')
            daemon._travel_to_zone('Aria', 'korr_m33aa', guest_entry=_entry(host, 'Aria'))  # still blocked until boarding Ebon Hawk
            daemon.step()
            self.assertEqual(daemon.zone.zone_id, 'danm13')
            daemon._board_ship('Aria', _entry(host, 'Aria'), '', clients=host.clients)
            daemon.step()
            self.assertEqual(daemon.zone.zone_id, 'ebo_m12aa')
            # the galaxy map charts the course, the boarding ramp sets the crew down
            self.assertFalse(daemon._chart_ebon_hawk_course('Aria', 'kas_m22aa', host.clients))
            daemon.step()
            self.assertTrue(any('not installed' in e for e in daemon.events))
            self.assertTrue(daemon._chart_ebon_hawk_course('Aria', 'korr_m33aa', host.clients))
            daemon._disembark_ebon_hawk_crew('Aria', _entry(host, 'Aria'), 'korr_m33aa', host.clients)
            daemon.step()
            self.assertEqual(daemon.zone.zone_id, 'korr_m33aa')
            self.assertGreaterEqual(daemon.travels_completed, 2)


class LauncherDedicatedSandboxHttpTests(unittest.TestCase):
    def test_simultaneous_dedicated_server_client_and_ping_endpoints(self):
        class OkPingClient:
            last_model = 'openai/gpt-4o-mini'

            def __init__(self, gid, *, route=None, root=None, **kw):
                self.route = route

            def _structured_call(self, messages, name, schema, resource, check, **kw):
                return check(dict(connected=True, greeting='Connected cleanly!'))

        server_launches, client_launches = [], []

        class FakeProc:
            def __init__(self, pid):
                self.pid = pid
                self._alive = True

            def poll(self):
                return None if self._alive else 0

            def wait(self, timeout=4):
                self._alive = False
                return 0

            def terminate(self):
                self._alive = False

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            root = _make_fake_mod_root(tmp_path / 'mod')
            state = launcher_app.LauncherState(
                root,
                balance_fn=lambda: 0.0,
                server_spawner=lambda cmd, cfg_p: server_launches.append(cmd) or FakeProc(61001),
                client_spawner=lambda cmd, info: client_launches.append(cmd) or FakeProc(62002),
                sandbox_client_factory=OkPingClient,
            )
            server = launcher_app.make_launcher_server(state, port=0)
            threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True).start()
            base = f'http://127.0.0.1:{server.server_port}'
            try:
                # Negative: cannot start dedicated server before KotOR retail data copied
                with self.assertRaises(HTTPError) as err:
                    urlopen(Request(base + '/api/sandbox/start-server', data=b'{}',
                                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token}, method='POST'))
                self.assertEqual(err.exception.code, 400)

                # Copy fake retail game files
                retail = _make_fake_kotor(tmp_path / 'retail')
                state._folder_picker = lambda initial_dir='': str(retail)
                urlopen(Request(
                    base + '/api/start-copy',
                    data=json.dumps(dict(source=str(retail), game_id='k1')).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )).read()
                for _ in range(40):
                    if json.loads(urlopen(base + '/api/state').read())['copy_job']['state'] == 'done':
                        break
                    threading.Event().wait(0.05)

                # 1. Ping AI with fallback list
                ping_res = json.loads(urlopen(Request(
                    base + '/api/sandbox/ping-ai',
                    data=json.dumps(dict(
                        ai_provider='openrouter',
                        primary_model='openai/gpt-4o-mini',
                        fallback_models=['google/gemini-2.5-flash'],
                        api_key='sk-or-test-key-987654321',
                    )).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )).read())
                self.assertTrue(ping_res['ok'])
                self.assertIn('Yep, connected!', ping_res['message'])

                # 2. Start Dedicated Server
                srv_res = json.loads(urlopen(Request(
                    base + '/api/sandbox/start-server',
                    data=json.dumps(dict(port=27019, zone_id='korr_m36aa', jedi_unlock_level=8, xp_multiplier=0.5)).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )).read())
                self.assertTrue(srv_res['ok'])
                self.assertEqual(srv_res['address'], '127.0.0.1:27019')
                self.assertTrue(srv_res['server']['running'])

                # 3. Connect Client AT THE SAME TIME while Dedicated Server stays running!
                cli_res = json.loads(urlopen(Request(
                    base + '/api/sandbox/connect-client',
                    data=json.dumps(dict(address='127.0.0.1:27019', player_name='Revanchist', base_class='soldier')).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )).read())
                self.assertTrue(cli_res['ok'])
                self.assertEqual(cli_res['pid'], 62002)

                status = json.loads(urlopen(base + '/api/sandbox/server-status').read())
                self.assertTrue(status['running'])

                # 4. Stop server cleanly
                stop_res = json.loads(urlopen(Request(base + '/api/sandbox/stop-server', data=b'{}',
                                                      headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token}, method='POST')).read())
                self.assertTrue(stop_res['ok'])
                self.assertFalse(stop_res['server']['running'])
            finally:
                server.shutdown()
                server.server_close()


class MultiShardClusterAndMedbayTests(unittest.TestCase):
    def test_32_player_zone_and_128_galaxy_config_and_zero_enemy_scaling_args(self):
        cfg = sbx_srv.SandboxServerConfig(max_players=32, max_galaxy_players=96, zone_id='danm14aa', port=27020).clean()
        self.assertEqual(cfg.max_players, 32)
        self.assertEqual(cfg.max_galaxy_players, 96)
        self.assertEqual(sbx_srv.SandboxServerConfig(max_players=99, max_galaxy_players=250).clean().max_players, 32)
        self.assertEqual(sbx_srv.SandboxServerConfig(max_players=99, max_galaxy_players=250).clean().max_galaxy_players, 128)
        # Negative invariant: galaxy cap cannot drop below per-zone cap.
        self.assertEqual(sbx_srv.SandboxServerConfig(max_players=24, max_galaxy_players=8).clean().max_galaxy_players, 24)
        cmd = sbx_clu.build_dedicated_args(Path('engine.exe'), Path('game'), cfg, 29000)
        self.assertIn('32', cmd)
        idx_scale = cmd.index('--coop-enemy-scaling')
        self.assertEqual(cmd[idx_scale + 1], '0.0')

    def test_per_player_travel_redirects_single_client_reuses_shard_and_reaps_idle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            mod_dir = root / 'test-install' / 'modules'
            mod_dir.mkdir(parents=True, exist_ok=True)
            for zid in ('danm14aa', 'danm13', 'ebo_m12aa', 'korr_m33aa'):
                (mod_dir / f'{zid}.rim').write_bytes(b'RIM ')
            hosts = {}

            def spawner(shard_cfg, shard_dir):
                h = FakeDedicatedHost(module=shard_cfg.zone_id)
                if shard_cfg.zone_id == 'danm13':
                    h.clients = [
                        dict(id=7, name='Aria', guest=dict(id=200, name='Aria', level=3, xp=3500, credits=200, hp=40, position=[12.0, 12.0, 0.0], classes=[{'clazz': 0, 'level': 3}])),
                        dict(id=8, name='Vex', guest=dict(id=201, name='Vex', level=3, xp=3500, credits=200, hp=40, position=[14.0, 12.0, 0.0], classes=[{'clazz': 1, 'level': 3}])),
                    ]
                else:
                    h.clients = []
                hosts[shard_cfg.zone_id] = h
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='danm13', port=27016, max_players=16, bot_count=0, idle_shard_ttl_sec=30,
            ).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, root / 'cluster', cfg, shard_spawner=spawner, seed=11,
            )
            cluster.boot_gateway()
            t0 = cluster.shards['danm13']['booted_at']
            cluster.step_all(now=t0 + 1.0)

            # Negative: direct cross-planet teleport from danm13 is rejected; must board Ebon Hawk first
            cluster.shards['danm13']['daemon']._travel_to_zone('Aria', 'korr_m33aa', guest_entry=_entry(hosts['danm13'], 'Aria'))
            cluster.step_all(now=t0 + 1.5)
            self.assertNotIn('korr_m33aa', cluster.shards)

            # Aria boards Ebon Hawk alone -> demands new shard + ONLY Aria redirected; Vex stays on danm13!
            cluster.shards['danm13']['daemon']._board_ship('Aria', _entry(hosts['danm13'], 'Aria'), '', clients=hosts['danm13'].clients)
            cluster.step_all(now=t0 + 2.0)
            self.assertIn('ebo_m12aa', cluster.shards)
            ebo_port = cluster.shards['ebo_m12aa']['port']
            self.assertEqual(hosts['danm13'].module, 'danm13')
            self.assertEqual(hosts['danm13'].redirects, [('7', f':{ebo_port}')])
            self.assertEqual([c['name'] for c in hosts['danm13'].clients], ['Vex'])

            # Aria arrives on ebo_m12aa; Vex also boards -> reuses SAME ebo_m12aa shard!
            hosts['ebo_m12aa'].clients.append(
                dict(id=1, name='Aria', guest=dict(id=210, name='Aria', level=3, xp=3500, credits=200, hp=40, position=[10.0, 10.0, 0.0], classes=[{'clazz': 0, 'level': 3}]))
            )
            cluster.shards['danm13']['daemon']._travel_to_zone('Vex', 'ebon_hawk', guest_entry=_entry(hosts['danm13'], 'Vex'))
            cluster.step_all(now=t0 + 3.0)
            self.assertEqual(len(cluster.shards), 2)
            self.assertEqual(ebo_port, cluster.shards['ebo_m12aa']['port'])
            self.assertIn(('8', f':{ebo_port}'), hosts['danm13'].redirects)

            # Both clients have to arrive before this is an idle shard.
            hosts['ebo_m12aa'].clients[0]['welcomed'] = True
            hosts['ebo_m12aa'].clients.append(dict(id=2, welcomed=True, name='Vex', guest=dict(id=211, name='Vex')))
            cluster.step_all(now=t0 + 4.0)
            self.assertFalse(cluster._expected_shard_for_player)
            # Empty non-gateway shard hibernates cleanly once grace + idle_shard_ttl_sec elapse
            hosts['ebo_m12aa'].clients.clear()
            t_ebo = cluster.shards['ebo_m12aa']['booted_at']
            cluster.step_all(now=t_ebo + 10.0)
            self.assertIn('ebo_m12aa', cluster.shards)
            cluster.step_all(now=t_ebo + 45.0)
            self.assertNotIn('ebo_m12aa', cluster.shards)
            self.assertIn('danm13', cluster.shards)

    def test_no_second_wind_and_individual_medbay_revive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            cfg = sbx_srv.SandboxServerConfig(
                zone_id='danm14aa', bot_count=0,
                admin_players=['Kael', 'Aria', 'Jax'],
            ).clean()
            host = FakeDedicatedHost()
            host.clients[0]['guest']['hp'] = 10  # below old 35 threshold
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
            daemon = sbx_srv.SandboxServerDaemon(root, host, root / 'srv', cfg, ai_router=router, seed=5)
            daemon.initialize_world()

            # 1. Zero second-wind HP buffing
            daemon.step()
            self.assertFalse(any(c.startswith('setvitals hp=85') for c in host.commands))
            self.assertEqual(host.clients[0]['guest']['hp'], 10)

            # 2. Death triggers 3s countdown -> coopsandbox revive back at district
            host.clients[0]['guest']['hp'] = 0
            net = host.state('netstatus')
            dump = host.state('dumpstate 1000')
            daemon._update_combat_and_spawns(net, dump, 100.0)
            self.assertEqual(host.revived, [])
            daemon._update_combat_and_spawns(net, dump, 102.0)
            self.assertEqual(host.revived, [])
            daemon._update_combat_and_spawns(net, dump, 103.5)
            self.assertEqual(len(host.revived), 1)
            self.assertEqual(host.revived[0][0], '7')
            self.assertEqual(host.clients[0]['guest']['hp'], 60)

            # 3. Corpse decay / 1-HP in-place respawn keeps 3s Medbay countdown alive
            host.clients[0]['guest']['hp'] = 0
            daemon._update_combat_and_spawns(net, dump, 200.0)
            self.assertIn('Kael', daemon._downed_players)
            host.clients[0]['guest']['id'] = 209
            host.clients[0]['guest']['hp'] = 1
            daemon._update_combat_and_spawns(net, dump, 202.0)
            self.assertIn('Kael', daemon._downed_players)
            self.assertEqual(len(host.revived), 1)
            daemon._update_combat_and_spawns(net, dump, 203.2)
            self.assertEqual(len(host.revived), 2)
            self.assertEqual(host.clients[0]['guest']['hp'], 60)

    def test_stray_story_conversation_and_movie_cleared_on_dedicated_step(self):
        # Vanilla story bosses like g_bandon trigger Screen::Conversation on dedicated hosts;
        # City hubs must have no World Boss entry.
        self.assertNotIn('korr_m33aa', sbx_srv.BOSS_BY_ZONE)
        for zid in ('danm14aa', 'korr_m36aa', 'tat_m18aa', 'tar_m03aa'):
            self.assertNotEqual(sbx_srv.BOSS_BY_ZONE[zid][1], 'g_bandon')
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            cfg = sbx_srv.SandboxServerConfig(zone_id='korr_m33aa', bot_count=0).clean()
            conv_state = dict(
                entryEnded=True,
                replies=[{'index': 0, 'text': '[Skip]', 'node': 0}],
            )
            movie_flag = True

            class StraySceneHost(FakeDedicatedHost):
                def state(self, command='netstatus'):
                    out = super().state(command)
                    if command.startswith('dumpstate'):
                        out['movie'] = movie_flag
                        out['conversation'] = conv_state
                    return out

            host = StraySceneHost(module='korr_m33aa')
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
            daemon = sbx_srv.SandboxServerDaemon(root, host, root / 'srv', cfg, ai_router=router, seed=3)
            daemon.initialize_world()

            daemon.step()
            self.assertIn('skipmovie', host.commands)
            self.assertIn('autoskipenable 1', host.commands)
            self.assertIn('pickreply 0', host.commands)
            self.assertTrue(daemon._autoskip_active)

            movie_flag = False
            conv_state = None
            daemon.step()
            self.assertIn('autoskipenable 0', host.commands)
            self.assertFalse(daemon._autoskip_active)

    def test_periodic_per_slot_camp_patrol_and_ambient_npc_respawns(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = sbx_srv.SandboxServerConfig(
                zone_id='danm14aa', bot_count=1, camp_respawn_sec=30,
                patrol_respawn_sec=40, npc_respawn_sec=20, boss_hp_multiplier=5.0,
            ).clean()
            host = FakeDedicatedHost(module='danm14aa')
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
            daemon = sbx_srv.SandboxServerDaemon(root, host, root / 'srv', cfg, ai_router=router, seed=5)
            try:
                daemon.initialize_world()

                # 1. Partial camp kill (1 of 2 mobs slain): second mob stays alive, slain slot waits on camp_respawn_sec
                camp0 = daemon.camps[0]
                self.assertEqual(len(camp0['slots']), 2)
                slain_slot = camp0['slots'][0]
                victim_id = slain_slot['mob_id']
                survivor_id = camp0['slots'][1]['mob_id']
                for s in host.spawned:
                    if s['id'] == victim_id:
                        s['dead'] = True
                net = host.state('netstatus')
                dump = host.state('dumpstate 1000')
                daemon._update_combat_and_spawns(net, dump, 100.0)
                self.assertIsNone(slain_slot['mob_id'])
                self.assertIn(survivor_id, camp0['mobs'])

                # Negative check: before cooldown expires, slot stays empty
                daemon._update_combat_and_spawns(net, dump, 110.0)
                self.assertIsNone(slain_slot['mob_id'])

                # Anti-spawn-camp deferral: living player within 8m delays respawn by +10s
                host.clients[0]['guest']['position'] = list(slain_slot['pos'])
                daemon._update_combat_and_spawns(net, dump, 131.0)
                self.assertIsNone(slain_slot['mob_id'])
                self.assertEqual(slain_slot['defer_count'], 1)

                # Once player steps well clear (> 8m) and deferred window arrives, slain slot respawns cleanly
                host.clients[0]['guest']['position'] = [100.0, 100.0, 0.0]
                daemon._update_combat_and_spawns(net, dump, 145.0)
                self.assertIsNotNone(slain_slot['mob_id'])
                self.assertNotEqual(slain_slot['mob_id'], victim_id)

                # 2. Wandering patrol kill -> cooldown -> periodic respawn
                self.assertGreaterEqual(len(daemon.patrols), 1)
                pat0 = daemon.patrols[0]
                old_pid = pat0['mob_id']
                for s in host.spawned:
                    if s['id'] == old_pid:
                        s['dead'] = True
                dump2 = host.state('dumpstate 1000')
                daemon._update_combat_and_spawns(net, dump2, 200.0)
                self.assertIsNone(pat0['mob_id'])
                daemon._update_combat_and_spawns(net, dump2, 220.0)
                self.assertIsNone(pat0['mob_id'])
                daemon._update_combat_and_spawns(net, dump2, 245.0)
                self.assertIsNotNone(pat0['mob_id'])
                self.assertNotEqual(pat0['mob_id'], old_pid)
            finally:
                daemon.shutdown()

            # 3. Missing/dead HQ legend & ambient NPC recovery after npc_respawn_sec (safe HQ danm13)
            hq_cfg = sbx_srv.SandboxServerConfig(
                zone_id='danm13', bot_count=0, npc_respawn_sec=20,
            ).clean()
            hq_host = FakeDedicatedHost(module='danm13')
            hq_router = sbx_srv.SandboxAiRouter(root, hq_cfg, explicit_key='')
            hq_daemon = sbx_srv.SandboxServerDaemon(root, hq_host, root / 'srv_hq', hq_cfg, ai_router=hq_router, seed=6)
            try:
                hq_daemon.initialize_world()
                leg_tag = next(iter(hq_daemon.hub_legends))
                old_lid = hq_daemon.hub_legends[leg_tag]['id']
                hq_host.legends = [x for x in hq_host.legends if x['id'] != old_lid]
                hq_daemon.last_npc_check = 0.0
                dump3 = hq_host.state('dumpstate 1000')
                hq_daemon._maintain_ambient_and_hq_npcs(300.0, {x['id']: x for x in dump3['nearby']})
                self.assertGreater(hq_daemon.hub_legends[leg_tag].get('down_until', 0.0), 300.0)
                hq_daemon.last_npc_check = 0.0
                hq_daemon._maintain_ambient_and_hq_npcs(325.0, {x['id']: x for x in dump3['nearby']})
                self.assertNotEqual(hq_daemon.hub_legends[leg_tag]['id'], old_lid)
                self.assertNotIn('down_until', hq_daemon.hub_legends[leg_tag])
            finally:
                hq_daemon.shutdown()


class RingBufferHost(FakeDedicatedHost):
    """Mimics the C++ engine `coopchat 100` 100-line ring buffer cap."""

    def cmd(self, line):
        if str(line or '').strip().startswith('coopchat'):
            return dict(ok=True, output=list(self.chat_lines[-100:]))
        return super().cmd(line)


class SandboxAdversarialQoLTests(unittest.TestCase):
    def _make_daemon(self, tmp, *, zone_id='danm14aa', host=None, srv_dir=None, lock=None, transfer_cb=None):
        root = _make_fake_mod_root(Path(tmp) / 'mod')
        mod_dir = root / 'test-install' / 'modules'
        mod_dir.mkdir(parents=True, exist_ok=True)
        for zid in ('danm14aa', 'danm13', 'korr_m33aa', 'korr_m35aa', 'tar_m11aa', 'manm26aa'):
            (mod_dir / f'{zid}.rim').write_bytes(b'RIM ')
        cfg = sbx_srv.SandboxServerConfig(
            zone_id=zone_id, bot_count=0, xp_multiplier=1.0,
            jedi_unlock_level=8, chest_respawn_sec=120,
            patrol_respawn_sec=35.0, npc_respawn_sec=20.0,
        ).clean()
        h = host or FakeDedicatedHost(module=zone_id)
        sdir = Path(srv_dir) if srv_dir is not None else (root / 'srv')
        sdir.mkdir(parents=True, exist_ok=True)
        d = sbx_srv.SandboxServerDaemon(
            root, h, sdir, cfg,
            ai_router=sbx_srv.SandboxAiRouter(root, cfg, explicit_key=''),
            seed=11,
            transfer_callback=transfer_cb,
            shared_players_lock=lock,
        )
        d.initialize_world()
        return root, cfg, h, d

    def test_chat_ring_buffer_wrap_no_replay_and_exact_verb_matching(self):
        with tempfile.TemporaryDirectory() as tmp:
            host = RingBufferHost(module='danm14aa')
            host.clients = [
                dict(id=7, name='Aria', guest=dict(id=200, name='Aria', level=5, xp=10000, credits=100, hp=60, maxHp=60, fp=30, maxFp=30, position=[12.0, 12.0, 0.0], classes=[{'clazz': 0, 'level': 5}])),
            ]
            _, _, host, daemon = self._make_daemon(tmp, host=host)
            host.chat_lines = [f'Ambient{i}: filler chat {i}' for i in range(99)]
            daemon.step()

            # Flood 30 lines (>20 old tail width and crossing 100 ring buffer cap)
            host.chat_lines.append('Aria: !')
            host.chat_lines.append('Aria: !joined hidden_beks')
            host.chat_lines.append('Aria: !xyzunknown')
            for i in range(27):
                host.chat_lines.append(f'Spammer: flood {i}')
            daemon.step()

            # A typed `!word` is plain speech (GUIDE-1): it joins nothing and gets no system reply
            self.assertNotIn('hidden_beks', daemon.players['Aria'].get('affiliations', []))
            self.assertFalse([line for line in daemon.events if 'xyzunknown' in line or 'unknown command' in line])
            daemon.step()
            self.assertFalse([line for line in daemon.events if 'xyzunknown' in line or 'unknown command' in line])

    def test_multishard_players_json_roundtrip_no_clobber(self):
        with tempfile.TemporaryDirectory() as tmp:
            import threading
            shared_dir = Path(tmp) / 'shared_srv'
            lock = threading.Lock()
            transfers = []
            host_a = FakeDedicatedHost(module='tar_m02aa')
            host_b = FakeDedicatedHost(module='tar_m11aa')
            vex_guest = dict(id=8, name='Vex', guest=dict(id=201, name='Vex', level=4, xp=6000, credits=250, hp=55, maxHp=55, fp=0, maxFp=0, position=[12.0, 12.0, 0.0], classes=[{'clazz': 1, 'level': 4}]))
            aria_guest = dict(id=7, name='Aria', guest=dict(id=200, name='Aria', level=4, xp=6000, credits=250, hp=55, maxHp=55, fp=0, maxFp=0, position=[12.0, 12.0, 0.0], classes=[{'clazz': 0, 'level': 4}]))
            host_a.clients = [aria_guest, vex_guest]

            def on_transfer(src_daemon, g_entry, target_zid):
                transfers.append((src_daemon.zone.zone_id, (g_entry.get('guest') or {}).get('name'), target_zid))
                return True

            _, _, host_a, shard_a = self._make_daemon(tmp, zone_id='tar_m02aa', host=host_a, srv_dir=shared_dir, lock=lock, transfer_cb=on_transfer)
            shard_b = sbx_srv.SandboxServerDaemon(
                shard_a.root, host_b, shared_dir,
                sbx_srv.SandboxServerConfig(zone_id='tar_m11aa', bot_count=0).clean(),
                ai_router=sbx_srv.SandboxAiRouter(shard_a.root, shard_a.config, explicit_key=''),
                seed=12, transfer_callback=on_transfer, shared_players_lock=lock,
            )
            shard_b.initialize_world()

            shard_a.step()
            # Vex travels on-planet to Hidden Beks HQ on Shard B
            shard_a._travel_to_zone('Vex', 'hidden beks', guest_entry=vex_guest)
            shard_a.step()
            self.assertEqual(transfers[-1], ('tar_m02aa', 'Vex', 'tar_m11aa'))
            host_a.clients = [aria_guest]
            host_b.clients = [vex_guest]
            shard_b.step()

            # On Shard B, completing HQ Leader Lore Induction grants hidden_beks
            shard_b.step()
            self.assertNotIn('hidden_beks', shard_b.players['Vex']['affiliations'])
            shard_b._complete_faction_induction(vex_guest, shard_b._default_player_faction(shard_b.players['Vex'], 'hidden_beks'), shard_b.players['Vex'])
            self.assertIn('hidden_beks', shard_b.players['Vex']['affiliations'])

            # Concurrently on Shard A, Aria gets XP + saves -> must NOT clobber Vex's hidden_beks on disk
            shard_a._grant_xp_and_credits(aria_guest, 500, 100)
            shard_a.step()
            self.assertTrue((shared_dir / 'cluster.db').is_file())
            on_disk = shard_a.cluster_store.load_all_players()
            self.assertIn('hidden_beks', on_disk['Vex']['affiliations'])

            # Vex returns to Taris Spaceport (Shard A) -> Shard A reloads Vex's updated disk record
            shard_b._travel_to_zone('Vex', 'taris', guest_entry=vex_guest)
            shard_b.step()
            host_b.clients = []
            host_a.clients = [aria_guest, vex_guest]
            shard_a.step()
            self.assertIn('hidden_beks', shard_a.players['Vex']['affiliations'])

    def test_resolve_zone_aliases_qol_commands_and_champion_cleanup(self):
        from kotor_player2 import sandbox as sbx_mod
        with tempfile.TemporaryDirectory() as tmp:
            host = FakeDedicatedHost(module='danm14aa')
            aria = dict(id=7, name='Aria', guest=dict(id=200, name='Aria', level=8, xp=30000, credits=100, hp=35, maxHp=90, fp=5, maxFp=40, position=[12.0, 12.0, 0.0], classes=[{'clazz': 0, 'level': 8}]))
            host.clients = [aria]
            _, _, host, daemon = self._make_daemon(tmp, host=host)
            self.assertEqual(sbx_mod.resolve_zone('jedi enclave').zone_id, 'danm13')
            self.assertEqual(sbx_mod.resolve_zone('sith academy').zone_id, 'korr_m35aa')
            self.assertEqual(sbx_mod.resolve_zone('hidden beks').zone_id, 'tar_m11aa')
            self.assertEqual(sbx_mod.resolve_zone('dantooine').zone_id, 'danm13')
            self.assertEqual(sbx_mod.resolve_zone('courtyard').zone_id, 'danm14aa')
            self.assertEqual(sbx_mod.resolve_zone('cantina').zone_id, 'tar_m02ae')
            self.assertEqual(sbx_mod.resolve_zone('hub').zone_id, 'manm26ad')
            daemon.step()

            # Test !zones hq, !boss, !where

            # !rest negative check in hostile open-world frontier (danm14aa)
            daemon._rest_in_safe_zone('Aria', _entry(host, 'Aria'))
            self.assertTrue(any('only rest inside a city hub or safe zone' in line for line in daemon.events))

            # !unstuck pulls player back & immediate repeat is blocked by cooldown
            aria['guest']['position'] = [120.0, 120.0, 0.0]
            daemon._return_stuck_player_to_safety('Aria', _entry(host, 'Aria'))
            self.assertTrue(any('[UNSTUCK]' in line for line in daemon.events))
            daemon._return_stuck_player_to_safety('Aria', _entry(host, 'Aria'))
            self.assertTrue(any('can be moved again in' in line for line in daemon.events))

            # Safe City Hub (manm26aa): !rest refused while enemies threaten nearby, succeeds once clear
            hub_host = FakeDedicatedHost(module='manm26aa')
            hub_host.clients = [dict(id=7, name='Aria', guest=dict(id=200, name='Aria', level=8, xp=30000, credits=100, hp=35, maxHp=90, fp=5, maxFp=40, position=[10.0, 10.0, 0.0]))]
            _, _, hub_host, hub_daemon = self._make_daemon(tmp, zone_id='manm26aa', host=hub_host, srv_dir=Path(tmp) / 'srv_hub')
            self.assertTrue(hub_daemon._zone_is_safe())
            hub_pt = hub_daemon.districts['hub_plaza']
            hub_host.spawned.append(dict(id=999, tpl='g_kathhound01', type='creature', maxhp=80, hp=80, dead=False, pos=list(hub_pt)))
            hub_daemon.camps = [dict(
                name='Test Threat',
                xp=10,
                credits=5,
                templates=('g_kathhound01',),
                anchor=hub_pt,
                mobs={999: dict(xp=10, credits=5)},
                slots=[dict(slot_idx=0, pos=hub_pt, mob_id=999, tpl='g_kathhound01', maxhp=80, xp=10, credits=5, respawn_at=0.0, defer_count=0)],
                respawn_at=0.0,
            )]
            hub_daemon._rest_in_safe_zone('Aria', _entry(hub_host, 'Aria'))
            self.assertTrue(any("can't rest with enemies nearby!" in line for line in hub_daemon.events))

            hub_daemon.camps = []
            hub_daemon.boss = None
            hub_daemon._rest_in_safe_zone('Aria', _entry(hub_host, 'Aria'))
            hub_daemon.step()
            self.assertTrue(any(c.startswith('coopsandbox rest ') for c in hub_host.commands))
            self.assertEqual(hub_host.clients[0]['guest']['hp'], 90)
            self.assertEqual(hub_host.clients[0]['guest']['fp'], 40)
            self.assertTrue(any('[REST]' in line for line in hub_daemon.events), f'events={hub_daemon.events[-5:]}')

            # A direct trial champion spawns; abandoning the quest cleans it up
            daemon.step()
            tr1 = daemon._handle_trial_request(aria, 'jedi')
            self.assertTrue(tr1.get('accepted'))
            self.assertIn('Aria', daemon.trials)
            champ_id = daemon.trials['Aria']['champion_id']
            daemon._abandon_active_quests('Aria', _entry(host, 'Aria'))
            daemon.step()
            self.assertNotIn('Aria', daemon.trials)
            self.assertIn(f'coopsandbox kill {champ_id}', host.commands)

            # Orphaned trial champion cleanup after >15s disconnect in _update_combat_and_spawns
            import time as _time
            tr2 = daemon._handle_trial_request(aria, 'jedi')
            self.assertTrue(tr2.get('accepted'))
            self.assertIn('Aria', daemon.trials)
            champ_id2 = daemon.trials['Aria']['champion_id']
            dump_alive = host.state('dumpstate 1000')
            host.clients = []
            t_dc = _time.monotonic() + 1.0
            daemon._update_combat_and_spawns(dict(clients=[]), dump_alive, t_dc)
            self.assertIn('Aria', daemon.trials)
            daemon._update_combat_and_spawns(dict(clients=[]), dump_alive, t_dc + 20.0)
            self.assertNotIn('Aria', daemon.trials)
            self.assertIn(f'coopsandbox kill {champ_id2}', host.commands)

            # Raid boss spells drop SpeedMastery(37) and carry ResistColdHeatEnergy(40),ForceMind(22)
            boss_spells = sbx_srv.SandboxServerDaemon._FORCE_BOSS_SPELLS.split(',')
            self.assertNotIn('37', boss_spells)
            self.assertIn('40', boss_spells)
            self.assertIn('22', boss_spells)


class SandboxPartyAndPvpTests(unittest.TestCase):
    def _make_multi_host(self):
        host = FakeDedicatedHost(module='danm14aa')
        host.clients = [
            dict(id=7, name='Aria', guest=dict(id=200, name='Aria', level=5, xp=10000, credits=100, hp=60, maxHp=120, position=[10.0, 10.0, 0.0])),
            dict(id=8, name='Lyra', guest=dict(id=201, name='Lyra', level=5, xp=10000, credits=100, hp=90, maxHp=120, position=[11.0, 10.0, 0.0])),
            dict(id=9, name='Malgus', guest=dict(id=202, name='Malgus', level=5, xp=10000, credits=100, hp=120, maxHp=120, position=[12.0, 10.0, 0.0])),
            dict(id=10, name='Vex', guest=dict(id=203, name='Vex', level=5, xp=10000, credits=100, hp=120, maxHp=120, position=[13.0, 10.0, 0.0])),
            dict(id=11, name='Canderous', guest=dict(id=204, name='Canderous', level=5, xp=10000, credits=100, hp=120, maxHp=120, position=[14.0, 10.0, 0.0])),
        ]
        return host

    def test_custom_party_sanctuary_alignment_rally_and_bounties(self):
        import time as _time
        from contextlib import ExitStack
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as workers:
            root = Path(tmp)
            cfg = sbx_srv.SandboxServerConfig(
                zone_id='danm14aa', bot_count=0, xp_multiplier=1.0,
            ).clean()
            host = self._make_multi_host()
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
            # All three daemons share this router and its temporary usage file.
            workers.callback(router.shutdown, wait=True)
            daemon = sbx_srv.SandboxServerDaemon(root, host, root / 'srv', cfg, ai_router=router, seed=21)
            daemon.initialize_world()
            daemon.step()

            # 1. Open-world danm14aa is NEVER a sanctuary (even at hub_plaza), while 0-hostile City Hub manm26aa IS a Sanctuary
            sanc_cmds = [c for c in host.commands if c.startswith('coopsandbox pvp sanctuary ')]
            self.assertTrue(sanc_cmds and all(c.endswith(' 0') for c in sanc_cmds))
            self.assertIn('coopsandbox pvp sanctuary 7 0', host.commands)
            self.assertIn('coopsandbox pvp sanctuary 9 0', host.commands)

            safe_host = FakeDedicatedHost(module='manm26aa')
            safe_cfg = sbx_srv.SandboxServerConfig(zone_id='manm26aa', bot_count=0).clean()
            safe_daemon = sbx_srv.SandboxServerDaemon(root, safe_host, root / 'srv_safe', safe_cfg, ai_router=router, seed=21)
            safe_daemon.initialize_world()
            safe_daemon.step()
            self.assertIsNone(safe_daemon.boss)
            self.assertEqual(safe_daemon.camps, [])
            self.assertIn('coopsandbox pvp sanctuary 7 1', safe_host.commands)

            # Negative check: any native living hostile creature disables safe zone protection on a zone
            unsafe_host = FakeDedicatedHost(module='manm26aa')
            unsafe_host.containers.append(dict(id=9901, type='creature', hostile=True, faction=1, dead=False, pos=[20.0, 20.0, 0.0]))
            unsafe_daemon = sbx_srv.SandboxServerDaemon(root, unsafe_host, root / 'srv_unsafe', safe_cfg, ai_router=router, seed=21)
            unsafe_daemon.initialize_world()
            unsafe_daemon.step()
            self.assertTrue(unsafe_daemon._zone_has_default_hostiles)
            self.assertFalse(unsafe_daemon._zone_is_safe())
            self.assertIn('coopsandbox pvp sanctuary 7 0', unsafe_host.commands)

            # 2. Party invite / accept / 4-player max cap / kick / leave + C++ party sync
            daemon._handle_party_command('Aria', _entry(host, 'Aria'), 'invite Lyra', host.clients)
            daemon._handle_party_command('Lyra', _entry(host, 'Lyra'), 'accept', host.clients)
            daemon._handle_party_command('Aria', _entry(host, 'Aria'), 'invite Malgus', host.clients)
            daemon._handle_party_command('Malgus', _entry(host, 'Malgus'), 'accept', host.clients)
            daemon._handle_party_command('Aria', _entry(host, 'Aria'), 'invite Vex', host.clients)
            daemon._handle_party_command('Vex', _entry(host, 'Vex'), 'accept', host.clients)
            daemon.step()
            party = daemon._party_of('Aria')
            self.assertIsNotNone(party)
            self.assertEqual(party['members'], ['Aria', 'Lyra', 'Malgus', 'Vex'])
            self.assertIn(f"coopsandbox party set {party['id']} 7", host.commands)
            self.assertIn(f"coopsandbox party set {party['id']} 8", host.commands)

            # Negative: 5th player invite rejected at 4/4 cap
            daemon._handle_party_command('Aria', _entry(host, 'Aria'), 'invite Canderous', host.clients)
            daemon.step()
            self.assertTrue(any('already full (4/4)' in e for e in daemon.events))

            # Kick & Leave clean C++ party
            daemon._handle_party_command('Aria', _entry(host, 'Aria'), 'kick Malgus', host.clients)
            daemon._handle_party_command('Vex', _entry(host, 'Vex'), 'leave', host.clients)
            daemon.step()
            self.assertEqual(daemon._party_of('Aria')['members'], ['Aria', 'Lyra'])
            self.assertIsNone(daemon._party_of('Malgus'))
            self.assertIn('coopsandbox party clear 9', host.commands)
            self.assertIn('coopsandbox party clear 10', host.commands)

            # 3. !rally heals only party mates within 22m + negative cooldown + negative solo check
            host.clients[0]['guest']['position'] = [10.0, 10.0, 0.0]
            host.clients[1]['guest']['position'] = [12.0, 10.0, 0.0]
            host.clients[0]['guest']['hp'] = 50
            daemon._handle_rally_command('Lyra', _entry(host, 'Lyra'), '', host.clients, {}, time.monotonic())
            daemon.step()
            self.assertGreater(host.clients[0]['guest']['hp'], 50)
            self.assertTrue(any('[PARTY RALLY]' in e for e in daemon.events))

            # Negative: immediate repeat hits 20s cooldown
            daemon._handle_rally_command('Lyra', _entry(host, 'Lyra'), '', host.clients, {}, time.monotonic())
            daemon.step()
            self.assertTrue(any('rally ready in' in e for e in daemon.events))

            # Negative: solo player cannot !rally
            daemon._handle_rally_command('Malgus', _entry(host, 'Malgus'), '', host.clients, {}, time.monotonic())
            daemon.step()
            self.assertTrue(any('requires a custom party' in e for e in daemon.events))

            # 4. Alignment command & faction alignment shift
            daemon._handle_align_command('Aria', _entry(host, 'Aria'), 'light')
            daemon._handle_align_command('Malgus', _entry(host, 'Malgus'), 'dark')
            daemon.step()
            self.assertEqual(daemon.players['Aria']['alignment'], 85)
            self.assertEqual(daemon.players['Malgus']['alignment'], 15)
            self.assertIn('coopsandbox set_alignment 7 85', host.commands)
            self.assertIn('coopsandbox set_alignment 9 15', host.commands)

            # 5. Party synergy XP sharing across mates within 45m
            xp_aria_before = daemon.players['Aria']['xp_granted']
            xp_lyra_before = daemon.players['Lyra']['xp_granted']
            daemon._on_mob_killed(
                dict(name='Kath Pack'),
                dict(xp=100, credits=50),
                [host.clients[0]],
                host.clients,
            )
            self.assertGreater(daemon.players['Aria']['xp_granted'] - xp_aria_before, 100)
            self.assertGreater(daemon.players['Lyra']['xp_granted'] - xp_lyra_before, 100)

            # 6. Negative: unaffiliated Light Aria vs Dark Malgus stay protected in PvE until `!pvp align on`
            host.clients[0]['guest']['position'] = [50.0, 50.0, 0.0]
            host.clients[2]['guest']['position'] = [52.0, 50.0, 0.0]
            host.clients[0]['guest']['hp'] = 0
            dump_now = host.state('dumpstate 1000')
            t0 = _time.monotonic() + 25.0
            daemon._update_combat_and_spawns(host.state('netstatus'), dump_now, t0)
            self.assertEqual(daemon.players['Malgus']['pvp_kills'], 0)
            self.assertEqual(daemon.players['Aria']['pvp_deaths'], 0)
            self.assertIn('coopsandbox pvp order 7 none', host.commands)
            self.assertIn('coopsandbox pvp align 7 0', host.commands)

            # Evacuate & opt both into Alignment PvP -> Force War kill & 5s Medbay sanctuary grace apply
            daemon._update_combat_and_spawns(host.state('netstatus'), dump_now, t0 + 3.2)
            daemon._handle_pvp_command('Aria', _entry(host, 'Aria'), 'align on', time.monotonic())
            daemon._handle_pvp_command('Malgus', _entry(host, 'Malgus'), 'align on', time.monotonic())
            daemon.step()
            self.assertIn('coopsandbox pvp align 7 1', host.commands)
            self.assertIn('coopsandbox pvp align 9 1', host.commands)
            host.clients[0]['guest']['position'] = [50.0, 50.0, 0.0]
            host.clients[2]['guest']['position'] = [52.0, 50.0, 0.0]
            host.clients[0]['guest']['hp'] = 0  # Aria downed near Dark Malgus outside sanctuary
            t_war = t0 + 10.0
            daemon._medbay_grace_until.clear()
            daemon._update_combat_and_spawns(host.state('netstatus'), dump_now, t_war)
            self.assertEqual(daemon.players['Malgus']['pvp_kills'], 1)
            self.assertEqual(daemon.players['Aria']['pvp_deaths'], 1)
            self.assertTrue(any('[FORCE WAR PVP]' in e for e in daemon.events))

            # After 3.2s, Aria evacuates to Medbay with 15s sanctuary grace & peace clear
            daemon._update_combat_and_spawns(host.state('netstatus'), dump_now, t_war + 3.2)
            self.assertTrue(any('15s sanctuary grace' in e for e in daemon.events))
            self.assertIn('coopsandbox pvp peace 7', host.commands)

            # 7. Unflagged Canderous cannot be FFA-ganked by Vex; mutual FFA awards Outlaw bounty, then Aria claims it
            daemon._handle_align_command('Aria', _entry(host, 'Aria'), 'neutral')
            daemon._handle_align_command('Malgus', _entry(host, 'Malgus'), 'neutral')
            daemon._handle_pvp_command('Aria', _entry(host, 'Aria'), 'align off', time.monotonic())
            daemon._handle_pvp_command('Malgus', _entry(host, 'Malgus'), 'align off', time.monotonic())
            daemon.step()
            host.clients[3]['guest']['position'] = [60.0, 60.0, 0.0]
            host.clients[4]['guest']['position'] = [62.0, 60.0, 0.0]
            daemon.players['Vex']['alignment'] = 50
            daemon.players['Vex']['pvp_ffa'] = True
            daemon.players['Canderous']['alignment'] = 50
            daemon.players['Canderous']['pvp_ffa'] = False
            host.clients[4]['guest']['hp'] = 0
            t1 = t_war + 30.0
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t1)
            self.assertEqual(daemon.players['Vex']['bounty_credits'], 0)

            # Reset Canderous & opt both Vex + Canderous into mutual FFA
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t1 + 3.2)
            daemon._medbay_grace_until.clear()
            daemon.players['Canderous']['pvp_ffa'] = True
            host.clients[4]['guest']['position'] = [62.0, 60.0, 0.0]
            host.clients[4]['guest']['hp'] = 0
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t1 + 10.0)
            self.assertEqual(daemon.players['Vex']['bounty_credits'], 150)

            # Now Aria (!pvp on) claims Vex's 150cr Outlaw Bounty
            daemon.players['Aria']['pvp_ffa'] = True
            host.clients[0]['guest']['position'] = [60.0, 60.0, 0.0]
            host.clients[3]['guest']['hp'] = 0
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t1 + 11.0)
            self.assertEqual(daemon.players['Vex']['bounty_credits'], 0)
            self.assertTrue(any('[BOUNTY CLAIMED]' in e for e in daemon.events))

    def test_holocron_rift_force_resonance_combos_and_boss_force_ward(self):
        import time as _time
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = sbx_srv.SandboxServerConfig(
                zone_id='danm14aa', bot_count=0, xp_multiplier=1.0, rift_hold_sec=10,
            ).clean()
            host = self._make_multi_host()
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
            daemon = sbx_srv.SandboxServerDaemon(root, host, root / 'srv', cfg, ai_router=router, seed=33)
            daemon.initialize_world()
            daemon.step()

            # 1. Contested Holocron Relic Rift spawn + negative checks + carrier death drop + 10s capture
            daemon._handle_rift_command('Aria', _entry(host, 'Aria'), '', time.monotonic())
            daemon.step()
            self.assertIsNotNone(daemon.relic_rift)
            self.assertTrue(daemon.relic_rift['active'])
            self.assertGreaterEqual(len(daemon.relic_rift['guards']), 2)
            rpos = daemon.relic_rift['pos']
            opened = daemon._news().items[daemon.relic_rift['news_key']]   # GUIDE-4: news at its place, not a banner
            self.assertEqual((opened['kind'], opened['phase'], opened['pos'][:2]), ('rift', 'awake', list(rpos[:2])))

            # Negative: far away claim rejected
            host.clients[0]['guest']['position'] = [rpos[0] + 25.0, rpos[1], 0.0]
            daemon._handle_claim_command('Aria', _entry(host, 'Aria'), time.monotonic())
            daemon.step()
            self.assertIsNone(daemon.relic_rift['carrier'])
            self.assertTrue(any('within 10 m' in text for _who, text in host.direct_messages))

            # Negative: downed player cannot claim even nearby
            host.clients[0]['guest']['position'] = [rpos[0] + 1.0, rpos[1], 0.0]
            host.clients[0]['guest']['hp'] = 0
            daemon._handle_claim_command('Aria', _entry(host, 'Aria'), time.monotonic())
            daemon.step()
            self.assertIsNone(daemon.relic_rift['carrier'])
            self.assertTrue(any('cannot claim the holocron' in text for _who, text in host.direct_messages))

            # Living player claims Holocron -> FFA PvP flagged + VFX glow
            host.clients[0]['guest']['hp'] = 80
            daemon.step()  # back on her feet before she reaches for it
            daemon._handle_claim_command('Aria', _entry(host, 'Aria'), time.monotonic())
            daemon.step()
            self.assertEqual(daemon.relic_rift['carrier'], 'Aria')
            self.assertIn('coopsandbox pvp ffa 7 1', host.commands)
            self.assertIn('coopsandbox vfx 1011 7', host.commands)

            # Carrier death drops the Holocron at death spot & clears FFA flag
            host.clients[0]['guest']['hp'] = 0
            t_now = _time.monotonic() + 2.0
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t_now)
            self.assertIsNone(daemon.relic_rift['carrier'])
            self.assertTrue(any('[HOLOCRON DROPPED!]' in e for e in daemon.events))   # the admin's raw line
            rift_news = daemon._news().items[daemon.relic_rift['news_key']]
            self.assertIn('Aria fell and the holocron lies loose', rift_news['what'])
            self.assertIn('coopsandbox pvp ffa 7 0', host.commands)

            # Lyra claims & holds for rift_hold_sec -> +50% XP/credits + Mantle of the Force crystal
            host.clients[1]['guest']['position'] = [rpos[0] + 1.5, rpos[1], 0.0]
            host.clients[1]['guest']['hp'] = 80
            daemon._handle_claim_command('Lyra', _entry(host, 'Lyra'), time.monotonic())
            daemon.step()
            self.assertEqual(daemon.relic_rift['carrier'], 'Lyra')
            lyra_xp_before = daemon.players['Lyra']['xp_granted']
            t_cap = float(daemon.relic_rift['capture_at']) + 0.5
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t_cap)
            self.assertEqual(daemon.rifts_captured, 1)
            self.assertFalse(daemon.relic_rift['active'])
            self.assertGreaterEqual(daemon.players['Lyra']['xp_granted'] - lyra_xp_before, 900)
            self.assertIn('g_w_sbrcrstl18', host.granted_by_who.get('8', []))
            self.assertTrue(any('[HOLOCRON CAPTURED!]' in e for e in daemon.events))  # the admin's raw line
            # GUIDE-4: no rift banner reaches players' chat; the heroes are told privately what they took.
            self.assertFalse([c for c in host.commands if c.startswith('coopsay') and 'HOLOCRON' in c.upper()])
            self.assertTrue(any(who == '8' and 'You anchored the holocron' in text
                                for who, text in host.direct_messages))

            # 2. Cross-Player Force Resonance Combos & Boss Force Ward
            boss_id = int(daemon.boss['id'])
            # Drop boss to 74% HP -> Force Ward activates + spawns 2 blaster guards
            host.boss_hp = int(daemon.boss['maxhp'] * 0.74)
            t_boss = t_cap + 2.0
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t_boss)
            self.assertTrue(daemon.boss.get('ward_active'))
            self.assertEqual(len(daemon.boss.get('ward_guards') or ()), 2)
            self.assertTrue(any('[BOSS FORCE WARD!]' in e for e in daemon.events))

            # Negative: solo damage while ward_active takes 80% mitigation (400 raw -> 80 net)
            ward_before = int(host.boss_hp)
            host.boss_hp = max(1, ward_before - 400)
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t_boss + 0.5)
            self.assertEqual(host.boss_hp, ward_before - 80)

            # Negative: single player cannot self-detonate Force Push + Throw Lightsaber on boss (real C++ snake_case dumpobject)
            aria_gid = int(host.clients[0]['guest']['id'])
            lyra_gid = int(host.clients[1]['guest']['id'])
            host.clients[0]['guest']['hp'] = 80
            host.object_actions[aria_gid] = [dict(type='cast_spell_at_object', spell=23, target=boss_id)]  # ForcePush
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t_boss + 1.0)
            host.object_actions[aria_gid] = [dict(type='cast_spell_at_object', spell=49, target=boss_id)]  # LightSaberThrow
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t_boss + 1.2)
            self.assertTrue(daemon.boss.get('ward_active'))
            self.assertEqual(daemon.wards_shattered, 0)

            # Allied 2nd player (Lyra, party or non-hostile) detonates via use_talent_on_object -> SHATTERPOINT + WARD SHATTERED!
            daemon._handle_party_command('Aria', _entry(host, 'Aria'), 'create', host.clients)
            daemon._handle_party_command('Aria', _entry(host, 'Aria'), 'invite Lyra', host.clients)
            daemon._handle_party_command('Lyra', _entry(host, 'Lyra'), 'accept', host.clients)
            daemon.step()
            host.object_actions[aria_gid] = []
            host.object_actions[lyra_gid] = [dict(type='use_talent_on_object', sub=dict(type='cast_spell_at_object', spell=4, target=boss_id))]  # LightSaberThrowAdvanced
            hp_before_shatter = host.boss_hp
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t_boss + 1.6)
            self.assertFalse(daemon.boss.get('ward_active'))
            self.assertEqual(daemon.wards_shattered, 1)
            self.assertGreaterEqual(daemon.force_combos_triggered, 1)
            self.assertEqual(host.boss_hp, hp_before_shatter - 350)
            self.assertTrue(any('[WARD SHATTERED!]' in e and 'SHATTERPOINT!' in e for e in daemon.events))
            # #268: players hear it in plain words; the bracketed lines are the admin's
            said = [c for c in host.commands if c.startswith('coopsay ')]
            self.assertFalse([c for c in said if 'WARD SHATTERED' in c or 'BOSS FORCE WARD' in c or 'FORCE COMBO' in c])
            self.assertTrue(any('shatter' in c and 'Force Ward' in c for c in said))

            # Negative: opposing Light vs Dark players (not in party) cannot combo off each other; allied Lightning combo works
            daemon._handle_align_command('Aria', _entry(host, 'Aria'), 'light')
            daemon._handle_align_command('Malgus', _entry(host, 'Malgus'), 'dark')
            daemon.step()
            malgus_gid = int(host.clients[2]['guest']['id'])
            host.clients[2]['guest']['hp'] = 80
            host.object_actions[aria_gid] = [dict(type='cast_spell_at_object', spell=29, target=boss_id)]  # Hold
            host.object_actions[lyra_gid] = []
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t_boss + 4.5)
            combos_before = daemon.force_combos_triggered
            host.object_actions[malgus_gid] = [dict(type='cast_spell_at_object', spell=35, target=boss_id)]  # Lightning
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t_boss + 4.8)
            self.assertEqual(daemon.force_combos_triggered, combos_before)
            # Allied Lyra detonates Hold with Force Lightning -> TEMPEST CHAIN!
            host.object_actions[lyra_gid] = [dict(type='cast_spell_at_object', spell=35, target=boss_id)]
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t_boss + 5.1)
            self.assertEqual(daemon.force_combos_triggered, combos_before + 1)
            self.assertTrue(any('TEMPEST CHAIN!' in e for e in daemon.events))

    def test_nonforce_kits_tech_combos_ward_shatter_and_lv8_spec(self):
        import time as _time
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = FakeDedicatedHost(module='danm14aa')
            aria = dict(
                id=7, name='Aria',
                guest=dict(id=200, name='Aria', level=1, xp=0, credits=100, hp=60, position=[12.0, 12.0, 0.0], classes=[{'clazz': 0, 'level': 1}]),
            )
            vex = dict(
                id=8, name='Vex',
                guest=dict(id=201, name='Vex', level=1, xp=0, credits=100, hp=60, position=[14.0, 12.0, 0.0], classes=[{'clazz': 1, 'level': 1}]),
            )
            jax = dict(
                id=9, name='Jax',
                guest=dict(id=202, name='Jax', level=1, xp=0, credits=100, hp=60, position=[13.0, 14.0, 0.0], classes=[{'clazz': 2, 'level': 1}]),
            )
            host.clients = [aria, vex, jax]
            cfg = sbx_srv.SandboxServerConfig(
                zone_id='danm14aa', bot_count=0, jedi_unlock_level=8, boss_force_ward=True,
            ).clean()
            daemon = sbx_srv.SandboxServerDaemon(
                root, host, root / 'srv', cfg,
                ai_router=sbx_srv.SandboxAiRouter(root, cfg, explicit_key=''),
                seed=9,
            )
            daemon.initialize_world()
            daemon.step()

            # 1. Upgraded non-Force kits + martial feats granted automatically
            self.assertIn('g_w_rptnblstr01', host.granted_by_who.get('7', []))
            self.assertIn('g_w_dsrptrfl001', host.granted_by_who.get('8', []))
            self.assertIn('g_w_dsrptpstl001', host.granted_by_who.get('9', []))
            self.assertTrue(any(p['who'] == '7' and 30 in p['feats'] and 84 in p['feats'] for p in host.perks))

            # 2. Tech Combo via Adhesive Grenade (spell 92) + Rapid Shot (use_feat 30) shatters Boss Force Ward!
            boss_id = int(daemon.boss['id'])
            bpos = daemon.boss['anchor']
            aria['guest']['position'] = [bpos[0] - 4.0, bpos[1], bpos[2]]
            vex['guest']['position'] = [bpos[0] + 4.0, bpos[1], bpos[2]]
            daemon.boss['ward_active'] = True
            t0 = _time.monotonic() + 30.0
            host.object_actions[200] = [dict(type='cast_spell_at_object', spell=92, target=boss_id)]  # Adhesive Grenade primer
            host.object_actions[201] = []
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t0)
            host.object_actions[201] = [dict(type='use_feat', feat=30, target=boss_id)]  # Rapid Shot detonates
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t0 + 0.5)
            self.assertFalse(daemon.boss['ward_active'])
            self.assertEqual(daemon.wards_shattered, 1)
            self.assertTrue(any('CONCUSSIVE BREACH!' in e for e in daemon.events))

            # 3. Retired !tech / !spec chat commands do not deal damage or grant specs
            daemon.boss['ward_active'] = True
            daemon.step()
            self.assertTrue(daemon.boss['ward_active'])

            # Solo vanilla Ion Grenade (spell 95) shatters Boss Force Ward directly (no !tech required!)
            host.object_actions[200] = [dict(type='cast_spell_at_object', spell=95, target=boss_id)]
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate 1000'), t0 + 5.0)
            self.assertFalse(daemon.boss['ward_active'])
            self.assertEqual(daemon.wards_shattered, 2)
            self.assertTrue(any('[WARD SHATTERED!]' in e and 'ORDNANCE BREACH!' in e for e in daemon.events))

            # 4. Lv-8 Operations Board Class Promotion (Lv 1 refused, Lv 8 Soldier -> Commando, mutual exclusion vs Force)
            low_res = daemon._promote_player_class('Aria', aria, 'commando')
            self.assertFalse(low_res['promoted'])
            self.assertEqual(low_res['reason'], 'level_too_low')

            daemon.players['Jax']['awakened'] = True
            force_blk = daemon._promote_player_class('Jax', jax, 'commando')
            self.assertFalse(force_blk['promoted'])
            self.assertEqual(force_blk['reason'], 'force_locked')

            aria['guest']['xp'] = 28000
            aria['guest']['level'] = 8
            ok_prom = daemon._promote_player_class('Aria', aria, 'commando')
            self.assertTrue(ok_prom['promoted'])
            self.assertEqual(ok_prom['class_id'], 17)
            self.assertTrue(daemon.players['Aria']['nonforce_locked'])
            self.assertFalse(daemon.players['Aria']['awakened'])
            self.assertIn('g_w_rptnblstr03', host.granted_by_who.get('7', []))

            # NonForce-locked Commando is blocked from Jedi Trial or Force class promotion
            trial_blk = daemon._handle_trial_request(aria, 'jedi')
            self.assertFalse(trial_blk['accepted'])
            self.assertEqual(trial_blk['reason'], 'nonforce_locked')
            cls_blk = daemon._promote_player_class('Aria', aria, 'guardian')
            self.assertFalse(cls_blk['promoted'])
            self.assertEqual(cls_blk['reason'], 'nonforce_locked')

            # 5. COMBAT-3 Distracting Blow (313) & Trip Attack (314) prime Tech combos
            # with an 8s window, ignore self-target casts during polling, and enforce
            # no self-detonation & same-alignment rules.
            daemon.boss['hp'] = 2000
            daemon.boss['maxhp'] = 2000
            daemon.boss['ward_active'] = False
            daemon.events.clear()
            t1 = _time.monotonic() + 50.0
            # Self-targeted personal cast must not prime the player themselves
            host.object_actions[200] = [dict(type='cast_spell_at_object', spell=313, target=200)]
            daemon._poll_force_combos(host.clients, {}, t1, guest_actions={200: host.object_actions[200]})
            self.assertNotIn(200, daemon._force_primers)

            # Enemy-targeted Distracting Blow (313) primes Tech combo; partner Rapid Shot detonates
            self.assertFalse(daemon.record_force_cast('Aria', 313, boss_id, now=t1, clients=host.clients))
            self.assertIn(boss_id, daemon._force_primers)
            self.assertEqual(daemon._force_primers[boss_id]['kind'], 'tech')
            # Self-detonation blocked
            self.assertFalse(daemon.record_combat_feat('Aria', 30, boss_id, now=t1 + 0.5, clients=host.clients))
            # Cross-alignment Light/Dark blocked
            daemon.players['Aria']['alignment'] = 85  # Light
            daemon.players['Vex']['alignment'] = 15   # Dark
            self.assertFalse(daemon.record_combat_feat('Vex', 30, boss_id, now=t1 + 0.6, clients=host.clients))
            # Aligned partner Vex detonates Trip Attack (314) within 8s
            daemon.players['Vex']['alignment'] = 80
            daemon._force_primers.pop(boss_id, None)
            self.assertFalse(daemon.record_force_cast('Aria', 314, boss_id, now=t1 + 1.0, clients=host.clients))
            self.assertTrue(daemon.record_combat_feat('Vex', 30, boss_id, now=t1 + 2.0, clients=host.clients))
            self.assertTrue(any('CONCUSSIVE BREACH!' in e for e in daemon.events))

            # 5. Lv-20 Star Forge Raid gate blocks Lv 8 from Ebon Hawk, allows Lv 20
            daemon.zone = sbx_srv.sandbox_mod.ZONE_BY_ID['ebo_m12aa']
            self.assertFalse(daemon._travel_to_zone('Aria', 'raid_star_forge', guest_entry=aria))
            self.assertTrue(any('[RAID GATE]' in e for e in daemon.events))

    def test_npc_combat_barks_and_day_night_world_clock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = RingBufferHost(module='danm14aa')
            aria = dict(
                id=7, name='Aria',
                guest=dict(
                    id=200, name='Aria', level=6, xp=15000, credits=200,
                    hp=80, maxHp=80, fp=30, maxFp=30,
                    position=[12.0, 12.0, 0.0],
                    classes=[{'clazz': 0, 'level': 6}],
                ),
            )
            host.clients = [aria]
            cfg = sbx_srv.SandboxServerConfig(
                zone_id='danm14aa', bot_count=0,
                admin_players=['Kael', 'Aria', 'Jax'],
            ).clean()
            daemon = sbx_srv.SandboxServerDaemon(
                root, host, root / 'srv', cfg,
                ai_router=sbx_srv.SandboxAiRouter(root, cfg, explicit_key=''),
                seed=11,
            )
            daemon.initialize_world()

            # Template-aware combat bark selection (sentient spoken lines vs beast growls)
            sith_bark = sbx_srv.select_combat_bark_for_template('g_darkjedi01', hp_ratio=0.9, tier='mob')
            self.assertTrue(bool(sith_bark['text']))
            boss_bark = sbx_srv.select_combat_bark_for_template('g_darkjedi005', hp_ratio=0.35, tier='raid_boss')
            self.assertEqual(boss_bark['style'], 2)
            beast_bark = sbx_srv.select_combat_bark_for_template('g_kathhound01', hp_ratio=1.0, tier='mob')
            self.assertEqual(beast_bark['text'], '')
            self.assertGreaterEqual(beast_bark['sound_entry'], 0)

            # Nearby hostile triggers npc_bark once and obeys cooldown suppression
            daemon.boss = None
            daemon.patrols = []
            host.spawned.append(dict(
                id=501, tpl='g_darkjedi01', pos=[15.0, 12.0, 0.0],
                hp=90, maxhp=100, dead=False, inCombat=True,
            ))
            by_id = {x['id']: x for x in host.spawned}
            daemon.camps = [dict(
                name='Test', xp=100, credits=50, templates=('g_darkjedi01',),
                anchor=(15.0, 12.0, 0.0), mobs={501: dict(tpl='g_darkjedi01', maxhp=100, xp=100, credits=50)}, slots=[],
            )]
            daemon._poll_hostile_combat_barks(by_id, host.clients, 50.0)
            sent_barks = [c for c in host.commands if c.startswith('coopsandbox npc_bark 501 ')]
            self.assertEqual(len(sent_barks), 1)
            # Negative check: cooldown prevents spamming within 3.0s / 9.0s
            daemon._poll_hostile_combat_barks(by_id, host.clients, 52.0)
            daemon._poll_hostile_combat_barks(by_id, host.clients, 56.0)
            self.assertEqual(len([c for c in host.commands if c.startswith('coopsandbox npc_bark 501 ')]), 1)

            # !settime aliases and numeric hours broadcast coopsandbox set_time
            host.chat_lines.extend(['Aria: !settime dusk', 'Aria: !settime', 'Aria: !settime 0.5'])
            daemon.step()
            time_cmds = [c for c in host.commands if c.startswith('coopsandbox set_time ')]
            self.assertGreaterEqual(len(time_cmds), 3)
            self.assertAlmostEqual(daemon.world_hour, 0.5, places=1)
            self.assertTrue(any('Dusk' in e for e in daemon.events))

    def test_github_updater_detects_remote_commit_blocks_dirty_and_rolls_restart(self):
        import subprocess
        from kotor_player2 import github_updater as upd_mod

        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            bare = tpath / 'remote.git'
            seed_work = tpath / 'seed'
            server_repo = tpath / 'server_repo'
            subprocess.run(['git', 'init', '--bare', str(bare)], check=True, capture_output=True)
            subprocess.run(['git', 'clone', str(bare), str(seed_work)], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(seed_work), 'checkout', '-b', 'main'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(seed_work), 'config', 'user.email', 'test@example.com'], check=True)
            subprocess.run(['git', '-C', str(seed_work), 'config', 'user.name', 'Test'], check=True)
            (seed_work / 'version.txt').write_text('v1\n', encoding='utf-8')
            subprocess.run(['git', '-C', str(seed_work), 'add', 'version.txt'], check=True)
            subprocess.run(['git', '-C', str(seed_work), 'commit', '-m', 'v1'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(seed_work), 'push', '-u', 'origin', 'main'], check=True, capture_output=True)

            subprocess.run(['git', 'clone', '-b', 'main', str(bare), str(server_repo)], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(server_repo), 'config', 'user.email', 'srv@example.com'], check=True)
            subprocess.run(['git', '-C', str(server_repo), 'config', 'user.name', 'Srv'], check=True)

            mgr = upd_mod.GitHubUpdateManager(
                server_repo,
                github_repo='local/test',
                branch='main',
                remote_url=str(bare),
            )
            chk0 = mgr.check_for_update()
            self.assertTrue(chk0['ok'])
            self.assertFalse(chk0['update_available'])

            # Push v2 to remote
            (seed_work / 'version.txt').write_text('v2\n', encoding='utf-8')
            subprocess.run(['git', '-C', str(seed_work), 'commit', '-am', 'v2'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(seed_work), 'push', 'origin', 'main'], check=True, capture_output=True)

            chk1 = mgr.check_for_update()
            self.assertTrue(chk1['ok'])
            self.assertTrue(chk1['update_available'])
            self.assertEqual(chk1['blocked_reason'], '')

            # Negative check: dirty tracked file refuses auto-update
            (server_repo / 'version.txt').write_text('dirty-local\n', encoding='utf-8')
            blocked = mgr.apply_update()
            self.assertFalse(blocked['ok'])
            self.assertEqual(blocked['error'], 'dirty_worktree')

            # Clean tracked file -> fast-forwards cleanly
            subprocess.run(['git', '-C', str(server_repo), 'checkout', '--', 'version.txt'], check=True)
            applied = mgr.apply_update()
            self.assertTrue(applied['ok'])
            self.assertTrue(applied['updated'])
            self.assertEqual((server_repo / 'version.txt').read_text(encoding='utf-8').strip(), 'v2')

            # Rolling restart stages a cancellable notice + reboots gateway on same port
            mod_root = _make_fake_mod_root(Path(tmp) / 'mod')
            (mod_root / 'test-install' / 'modules').mkdir(parents=True, exist_ok=True)
            (mod_root / 'test-install' / 'modules' / 'danm14aa.rim').write_bytes(b'RIM ')
            hosts_seen = []

            def spawner(shard_cfg, shard_dir):
                h = FakeDedicatedHost(module=shard_cfg.zone_id)
                hosts_seen.append(h)
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='danm14aa', port=27044, bot_count=0,
                auto_update_enabled=False, github_branch='main', github_remote_url=str(bare),
            ).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(mod_root, mod_root / 'cluster', cfg, shard_spawner=spawner)
            cluster.boot_gateway()
            res = cluster.perform_rolling_update_restart(reason='Scheduled patch restart')
            self.assertTrue(res['ok'])
            self.assertEqual(res['update_restarts'], 1)
            self.assertEqual(len(hosts_seen), 2)
            self.assertTrue(any(c.startswith('coopsandbox stage_restart ') for c in hosts_seen[0].commands))
            self.assertIn('dedicated shutdown', hosts_seen[0].commands)
            self.assertEqual(cluster.shards['danm14aa']['port'], 27044)

    def test_contiguous_shard_ports_udp_mux_vault_and_hub_terminals(self):
        import base64
        import socket
        from kotor_player2 import sandbox as sandbox_mod, settings_page

        with tempfile.TemporaryDirectory() as tmp:
            mod_root = _make_fake_mod_root(Path(tmp) / 'mod')
            mod_dir = mod_root / 'test-install' / 'modules'
            mod_dir.mkdir(parents=True, exist_ok=True)
            for rim in ('manm26aa.rim', 'danm14aa.rim', 'danm13.rim', 'ebo_m12aa.rim', 'tar_m02aa.rim'):
                (mod_dir / rim).write_bytes(b'RIM ')

            self.assertTrue(sandbox_mod.zone_installed(mod_root, 'fp_enclave'))
            self.assertEqual(sandbox_mod.ZONE_BY_ID['fp_enclave'].engine_module, 'danm13')
            self.assertEqual(sbx_clu._module_for_zone('fp_enclave'), 'danm13')

            hosts = {}

            def spawner(shard_cfg, shard_dir):
                h = FakeDedicatedHost(module=sbx_clu._module_for_zone(shard_cfg.zone_id))
                if shard_cfg.zone_id != 'manm26ad':
                    h.clients = []  # The prewarmed destination has no guest before travel.
                hosts[shard_cfg.zone_id] = h
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            # Negative boundary: span skips 27015 cleanly when base port is 27014; defaults to manm26ad Docking Bay Hub
            cfg = sbx_srv.SandboxServerConfig(
                port=27014, shard_port_span=8, bot_count=0,
            ).clean()
            self.assertEqual(cfg.zone_id, 'manm26ad')
            cluster = sbx_clu.SandboxClusterCoordinator(mod_root, mod_root / 'cluster', cfg, shard_spawner=spawner)
            cluster.boot_gateway()
            fp = cluster.ensure_shard('fp_enclave')
            self.assertNotEqual(fp['port'], 27015)
            self.assertGreaterEqual(fp['port'], 27016)
            self.assertLess(fp['port'], 27014 + 8)

            # All City Hub Terminals spawned in safe Spaceport Hub (manm26ad) + HUD Safe Zone ON;
            # click ebon_board -> remote ModMenu -> !_menu 0 boards ebo_m12aa -> Galaxy Map -> Boarding Ramp -> fp_enclave!
            hub_host = hosts['manm26ad']
            self.assertEqual({p['role'] for p in hub_host.placeables}, {'ebon_board', 'local_transit', 'kolto_tank', 'ops_board', 'craft_bench', 'holodeck_term', 'job_board'})
            board_term = next(p for p in hub_host.placeables if p['role'] == 'ebon_board')
            self.assertTrue(board_term['tag'].startswith('mmo_'))
            hub_host.interactions.append(
                dict(clientId=7, player='Kael', actorId=200, targetId=board_term['id'], tag=board_term['tag'], role='ebon_board')
            )
            cluster.step_all()
            self.assertEqual(len(hub_host.menus_sent), 1)
            menu_spec = json.loads(base64.b64decode(hub_host.menus_sent[0][1]).decode('utf-8'))
            settings_page._validate_spec(menu_spec)
            self.assertEqual(menu_spec['title'], 'EBON HAWK DOCKING BAY')
            self.assertTrue(len(hub_host.hud_updates) >= 1)
            hud_json = json.loads(base64.b64decode(hub_host.hud_updates[-1]).decode('utf-8'))
            self.assertIn('ot', hud_json)
            self.assertTrue(hud_json['sn'])

            # Pick row 0 (Board the Ebon Hawk) via !_menu 0 -> vault exported & imported BEFORE redirect
            traveller = _entry(hub_host, 'Kael')
            hub_host.chat_lines.append('Kael: !_menu 0')
            cluster.step_all()
            self.assertIn('ebo_m12aa', cluster.shards)
            ebo = cluster.shards['ebo_m12aa']
            ebo_host = hosts['ebo_m12aa']
            self.assertIn('Kael', ebo_host.vault_store)
            self.assertTrue(len(hub_host.redirects) == 1)
            self.assertIn(f':{ebo["port"]}', hub_host.redirects[0][1])

            self.assertNotIn(traveller, hub_host.clients)
            self.assertFalse(ebo_host.clients)
            ebo_host.clients.append(traveller)
            # Inside Ebon Hawk: Galaxy Map + Boarding Ramp + Kolto Locker spawned; chart Flashpoint & disembark!
            self.assertEqual({p['role'] for p in ebo_host.placeables}, {'galaxy_map', 'ebon_ramp', 'kolto_tank', 'holodeck_term', 'ship_vault', 'craft_bench'})
            gmap = next(p for p in ebo_host.placeables if p['role'] == 'galaxy_map')
            ebo_host.interactions.append(
                dict(clientId=7, player='Kael', actorId=200, targetId=gmap['id'], tag=gmap['tag'], role='galaxy_map')
            )
            cluster.step_all()
            gmap_spec = json.loads(base64.b64decode(ebo_host.menus_sent[-1][1]).decode('utf-8'))
            settings_page._validate_spec(gmap_spec)
            self.assertEqual(gmap_spec['title'], 'EBON HAWK - GALAXY MAP')
            # Page 1 Row 4 -> Page 2, Row 4 -> Page 3 (Raids & Flashpoints), Row 0 -> fp_enclave
            ebo_host.chat_lines.append('Kael: !_menu 4')
            cluster.step_all()
            ebo_host.chat_lines.append('Kael: !_menu 4')
            cluster.step_all()
            p3_spec = json.loads(base64.b64decode(ebo_host.menus_sent[-1][1]).decode('utf-8'))
            settings_page._validate_spec(p3_spec)
            self.assertIn('Leviathan', p3_spec['rows'][1])
            self.assertIn('Star Forge', p3_spec['rows'][2])
            ebo_host.chat_lines.append('Kael: !_menu 0')  # Plot course to fp_enclave
            cluster.step_all()
            self.assertEqual(ebo['daemon'].players['Kael']['ship_planet'], 'fp_enclave')

            ramp = next(p for p in ebo_host.placeables if p['role'] == 'ebon_ramp')
            ebo_host.interactions.append(
                dict(clientId=7, player='Kael', actorId=200, targetId=ramp['id'], tag=ramp['tag'], role='ebon_ramp')
            )
            cluster.step_all()
            ramp_spec = json.loads(base64.b64decode(ebo_host.menus_sent[-1][1]).decode('utf-8'))
            settings_page._validate_spec(ramp_spec)
            self.assertEqual(ramp_spec['title'], 'EBON HAWK BOARDING RAMP')
            ebo_host.chat_lines.append('Kael: !_menu 0')  # Disembark to charted fp_enclave
            cluster.step_all()
            self.assertIn('Kael', hosts['fp_enclave'].vault_store)
            self.assertTrue(len(ebo_host.redirects) == 1)
            self.assertIn(f':{fp["port"]}', ebo_host.redirects[0][1])

            # Open-world danm14aa shard spawns Local Surface Transit + veins + conquest (no hub/broker/safe terminals), HUD sn=False
            dan = cluster.ensure_shard('danm14aa')
            dan_host = hosts['danm14aa']
            self.assertEqual({p['role'] for p in dan_host.placeables}, {'local_transit', 'craft_node_0', 'craft_node_1', 'craft_node_2', 'conquest_beacon'})
            self.assertFalse(dan['daemon']._is_in_sanctuary('Kael', [10.0, 10.0, 0.0], 100.0))
            self.assertFalse(fp['daemon']._is_in_sanctuary('Kael', [10.0, 10.0, 0.0], 100.0))

            # Test ClusterUdpMux bidirectional loopback forwarding + reserve_transfer (ENet new ephemeral socket on redirect)
            be1 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            be1.bind(('127.0.0.1', 0))
            be1.settimeout(2.0)
            be2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            be2.bind(('127.0.0.1', 0))
            be2.settimeout(2.0)
            mux_port = sbx_clu.eng_mod.available_port(socket.SOCK_DGRAM)
            mux = sbx_clu.ClusterUdpMux('127.0.0.1', mux_port, be1.getsockname()[1])
            cli = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            cli.settimeout(2.0)
            cli2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            cli2.settimeout(2.0)
            try:
                cli.sendto(b'PING_HUB', ('127.0.0.1', mux_port))
                pkt, from_proxy = be1.recvfrom(1024)
                self.assertEqual(pkt, b'PING_HUB')
                be1.sendto(b'PONG_HUB', from_proxy)
                reply, _ = cli.recvfrom(1024)
                self.assertEqual(reply, b'PONG_HUB')

                old_caddr = mux.resolve_client_addr(f'127.0.0.1:{from_proxy[1]}')
                mux.reserve_transfer('127.0.0.1', be2.getsockname()[1], ttl_sec=5.0, old_client_addr=old_caddr)
                be1.sendto(b'REDIRECT_FP', from_proxy)
                self.assertEqual(cli.recvfrom(1024)[0], b'REDIRECT_FP')

                cli2.sendto(b'PING_FP', ('127.0.0.1', mux_port))
                pkt2, from_proxy2 = be2.recvfrom(1024)
                self.assertEqual(pkt2, b'PING_FP')
                be2.sendto(b'PONG_FP', from_proxy2)
                reply2, _ = cli2.recvfrom(1024)
                self.assertEqual(reply2, b'PONG_FP')
            finally:
                cli.close()
                cli2.close()
                mux.stop()
                be1.close()
                be2.close()
                cluster.shutdown()

    def test_instanced_ebon_hawk_party_vs_solo_phasing(self):
        import base64
        from kotor_player2 import sandbox as sandbox_mod, settings_page

        with tempfile.TemporaryDirectory() as tmp:
            mod_root = _make_fake_mod_root(Path(tmp) / 'mod')
            mod_dir = mod_root / 'test-install' / 'modules'
            mod_dir.mkdir(parents=True, exist_ok=True)
            for rim in ('manm26ad.rim', 'manm26aa.rim', 'danm13.rim', 'tat_m17ab.rim', 'tat_m17aa.rim', 'ebo_m12aa.rim'):
                (mod_dir / rim).write_bytes(b'RIM ')

            hosts = {}

            def spawner(shard_cfg, shard_dir):
                h = FakeDedicatedHost(module=sbx_clu._module_for_zone(shard_cfg.zone_id))
                if shard_cfg.zone_id == 'manm26ad':
                    h.clients = [
                        dict(id=1, name='Aria', guest=dict(id=201, name='Aria', level=5, xp=1000, credits=200, hp=80, position=[10.0, 10.0, 0.0])),
                        dict(id=2, name='Kira', guest=dict(id=202, name='Kira', level=5, xp=1000, credits=200, hp=80, position=[11.0, 10.0, 0.0])),
                        dict(id=3, name='SoloVex', guest=dict(id=203, name='SoloVex', level=5, xp=1000, credits=200, hp=80, position=[12.0, 10.0, 0.0])),
                    ]
                else:
                    h.clients = []
                hosts[shard_cfg.zone_id] = h
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(
                zone_id='manm26ad', port=27060, shard_port_span=10, bot_count=0,
            ).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(mod_root, mod_root / 'cluster', cfg, shard_spawner=spawner)
            try:
                gw = cluster.boot_gateway()
                gw_d = gw['daemon']
                gw_h = hosts['manm26ad']

                # Form Party #1 (Aria leader, Kira member); SoloVex stays solo
                gw_d._handle_party_command('Aria', _entry(gw_h, 'Aria'), 'invite Kira', gw_h.clients)
                gw_d._handle_party_command('Kira', _entry(gw_h, 'Kira'), 'accept', gw_h.clients)
                cluster.step_all()
                self.assertEqual(gw_d._party_of('Aria')['id'], 1)
                self.assertEqual(gw_d._party_of('Kira')['id'], 1)
                self.assertIsNone(gw_d._party_of('SoloVex'))

                # SoloVex checks Boarding Hatch -> Solo label; Kira sees "Aria's Ebon Hawk"
                board_term = next(p for p in gw_h.placeables if p['role'] == 'ebon_board')
                gw_h.interactions.append(dict(clientId=3, player='SoloVex', actorId=203, targetId=board_term['id'], tag=board_term['tag'], role='ebon_board'))
                gw_h.interactions.append(dict(clientId=2, player='Kira', actorId=202, targetId=board_term['id'], tag=board_term['tag'], role='ebon_board'))
                cluster.step_all()
                spec_vex = json.loads(base64.b64decode(gw_h.menus_sent[-2][1]).decode('utf-8'))
                spec_kira = json.loads(base64.b64decode(gw_h.menus_sent[-1][1]).decode('utf-8'))
                settings_page._validate_spec(spec_vex)
                settings_page._validate_spec(spec_kira)
                self.assertIn('Solo', spec_vex['rows'][0])
                self.assertIn("Aria's Ebon Hawk", spec_kira['rows'][0])

                # Individual walk-on boarding: Aria boards FIRST -> Kira and SoloVex stay on manm26ad!
                gw_d._board_ship('Aria', _entry(gw_h, 'Aria'), '', clients=gw_h.clients)
                cluster.step_all()
                self.assertIn('ebo_m12aa', cluster.shards)
                ebo = cluster.shards['ebo_m12aa']
                ebo_d = ebo['daemon']
                ebo_h = hosts['ebo_m12aa']
                self.assertTrue(ebo_h.phase_isolate)
                self.assertGreaterEqual(ebo_h.doors_opened, 1)
                self.assertEqual(ebo_h.expected_phases.get('Aria'), 1)
                self.assertEqual([r[0] for r in gw_h.redirects], ['1'])  # Only Aria moved!
                self.assertEqual(gw_d._party_of('Kira')['leader'], 'Aria')
                ebo_h.clients.append(dict(id=1, name='Aria', guest=dict(id=201, name='Aria', level=5, xp=1000, credits=200, hp=80, position=[52.0, 75.0, 1.8])))

                # Aria charts course to danm13 BEFORE Kira boards
                ebo_d._handle_party_command('Aria', _entry(ebo_h, 'Aria'), 'status', ebo_h.clients)
                cluster.step_all()
                self.assertTrue(ebo_d._chart_ebon_hawk_course('Aria', 'danm13', ebo_h.clients))
                self.assertEqual(ebo_d._ensure_player('Aria')['ship_planet'], 'danm13')

                # Kira walks onto Aria's Ebon Hawk -> receives phase 1 AND preserves Aria's danm13 course!
                gw_d._board_ship('Kira', _entry(gw_h, 'Kira'), '', clients=gw_h.clients)
                cluster.step_all()
                self.assertTrue(any("walking onto Aria's Ebon Hawk" in ev for ev in gw_d.events))
                self.assertEqual(ebo_h.expected_phases.get('Kira'), 1)
                self.assertEqual(ebo_d._ship_instance_for('Aria', refresh_owner=True)['ship_planet'], 'danm13')
                ebo_h.clients.append(dict(id=2, name='Kira', guest=dict(id=202, name='Kira', level=5, xp=1000, credits=200, hp=80, position=[53.0, 75.0, 1.8])))

                # SoloVex boards -> receives unique solo phase >= 1_000_000 on same shard!
                solo_pid = sandbox_mod.ebon_hawk_phase_id(party_id=0, player_name='SoloVex')
                self.assertGreaterEqual(solo_pid, 1_000_000)
                gw_d._board_ship('SoloVex', _entry(gw_h, 'SoloVex'), '', clients=gw_h.clients)
                cluster.step_all()
                self.assertEqual(ebo_h.expected_phases.get('SoloVex'), solo_pid)
                ebo_h.clients.append(dict(id=3, name='SoloVex', guest=dict(id=203, name='SoloVex', level=5, xp=1000, credits=200, hp=80, position=[54.0, 75.0, 1.8])))
                cluster.step_all()

                # Verify per-client phased HUD + non-clipped <=32 char course text + negative captain check on Kira
                self.assertEqual(ebo_h.phases.get('1'), 1)
                self.assertEqual(ebo_h.phases.get('2'), 1)
                self.assertEqual(ebo_h.phases.get('3'), solo_pid)
                ship_huds = [json.loads(base64.b64decode(u).decode('utf-8')) for u in ebo_h.hud_updates]
                self.assertTrue(any(h.get('od') == 'Course: Dantooine -> Ramp' and len(h['od']) <= 32 for h in ship_huds))

                # Negative: Kira (non-leader) cannot hijack Galaxy Map or !travel!
                gmap = next(p for p in ebo_h.placeables if p['role'] == 'galaxy_map')
                ebo_h.interactions.append(dict(clientId=2, player='Kira', actorId=202, targetId=gmap['id'], tag=gmap['tag'], role='galaxy_map'))
                cluster.step_all()
                kira_nav = json.loads(base64.b64decode(ebo_h.menus_sent[-1][1]).decode('utf-8'))
                settings_page._validate_spec(kira_nav)
                self.assertEqual(kira_nav['title'], 'EBON HAWK - NAV CONSOLE')
                self.assertFalse(ebo_d._chart_ebon_hawk_course('Kira', 'tat_m17ab', ebo_h.clients))
                self.assertTrue(any(who == '2' and 'Only Party Leader Aria' in msg for who, msg in ebo_h.direct_messages))
                self.assertEqual(ebo_d._ship_instance_for('Aria')['ship_planet'], 'danm13')

                # SoloVex charts tat_m17ab on Solo Ebon Hawk -> say_phase goes ONLY to solo_pid!
                ebo_h.phase_messages.clear()
                self.assertTrue(ebo_d._chart_ebon_hawk_course('SoloVex', 'tat_m17ab', ebo_h.clients))
                self.assertEqual([pm[0] for pm in ebo_h.phase_messages], [solo_pid])
                self.assertEqual(ebo_d._ship_instance_for('Aria')['ship_planet'], 'danm13')

                # SoloVex disembarks via Ramp -> ONLY SoloVex leaves ebo_m12aa; Aria+Kira stay!
                ebo_h.redirects.clear()
                ramp = next(p for p in ebo_h.placeables if p['role'] == 'ebon_ramp')
                ebo_h.interactions.append(dict(clientId=3, player='SoloVex', actorId=203, targetId=ramp['id'], tag=ramp['tag'], role='ebon_ramp'))
                cluster.step_all()
                ebo_h.chat_lines.append('SoloVex: !_menu 0')
                cluster.step_all()
                self.assertEqual([r[0] for r in ebo_h.redirects], ['3'])
                self.assertIn('SoloVex', hosts['tat_m17ab'].vault_store)
                self.assertEqual(len(ebo_h.clients), 2)

                # Test dynamic mid-ship !party leave re-phases Kira into solo, then re-join and leader disembarks BOTH together!
                ebo_d._handle_party_command('Kira', _entry(ebo_h, 'Kira'), 'leave', ebo_h.clients)
                cluster.step_all()
                kira_solo_pid = sandbox_mod.ebon_hawk_phase_id(party_id=0, player_name='Kira')
                self.assertEqual(ebo_h.phases.get('2'), kira_solo_pid)
                self.assertEqual(ebo_d._ensure_player('Kira')['ship_planet'], 'danm13')

                ebo_d._handle_party_command('Aria', _entry(ebo_h, 'Aria'), 'invite Kira', ebo_h.clients)
                ebo_d._handle_party_command('Kira', _entry(ebo_h, 'Kira'), 'accept', ebo_h.clients)
                cluster.step_all()
                self.assertEqual(ebo_h.phases.get('2'), 1)

                # Verify ramp reads course dynamically even if course changed after ramp menu opened,
                # AND another shard's periodic sync_vault_snapshots() cannot clobber Aria's ship_planet!
                self.assertTrue(ebo_d._chart_ebon_hawk_course('Aria', 'tat_m17ab', ebo_h.clients))
                ebo_h.redirects.clear()
                ebo_h.interactions.append(dict(clientId=1, player='Aria', actorId=201, targetId=ramp['id'], tag=ramp['tag'], role='ebon_ramp'))
                cluster.step_all()
                aria_ramp = json.loads(base64.b64decode(ebo_h.menus_sent[-1][1]).decode('utf-8'))
                settings_page._validate_spec(aria_ramp)
                self.assertIn('Disembark Crew (2)', aria_ramp['rows'][0])
                self.assertTrue(ebo_d._chart_ebon_hawk_course('Aria', 'danm13', ebo_h.clients))
                tat_d = cluster.shards['tat_m17ab']['daemon']
                hosts['tat_m17ab'].clients = [dict(id=3, name='SoloVex', guest=dict(id=203, name='SoloVex', level=5, xp=1000, credits=200, hp=80, position=[12.0, 10.0, 0.0]))]
                tat_d.players['Aria'] = dict(tat_d._ensure_player('Aria'), ship_planet='manm26ad')
                tat_d.sync_vault_snapshots()
                self.assertEqual(ebo_d._ship_instance_for('Aria', refresh_owner=True)['ship_planet'], 'danm13')
                ebo_h.chat_lines.append('Aria: !_menu 0')
                cluster.step_all()
                self.assertEqual({r[0] for r in ebo_h.redirects}, {'1', '2'})
                self.assertEqual({r[1] for r in ebo_h.redirects}, {':' + str(cluster.shards['danm13']['port'])})
                self.assertIn('Aria', hosts['danm13'].vault_store)
                self.assertIn('Kira', hosts['danm13'].vault_store)
            finally:
                cluster.shutdown()

    def test_multishard_global_planet_local_party_combat_and_server_chat(self):
        with tempfile.TemporaryDirectory() as td:
            mod_root = _make_fake_mod_root(Path(td))
            hosts = {}

            def spawner(shard_cfg, shard_dir):
                h = FakeDedicatedHost(module=sbx_clu._module_for_zone(shard_cfg.zone_id))
                h.clients = []
                hosts[shard_cfg.zone_id] = h
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', server_name='MmoChatTest', port=29600, shard_port_span=14, bot_count=0).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(mod_root, mod_root / 'cluster', cfg, shard_spawner=spawner, loopback_only=True)
            try:
                cluster.boot_gateway()
                cluster.ensure_shard('tar_m03aa')
                cluster.ensure_shard('danm13')
                cluster.ensure_shard('ebo_m12aa')

                # Populate Aria (tar_m02aa, party 1), Kira (danm13, party 1), SoloVex (danm13, party 0)
                tar_u_h, tar_u_d = hosts['tar_m02aa'], cluster.shards['tar_m02aa']['daemon']
                tar_l_h = hosts['tar_m03aa']
                dan_h, dan_d = hosts['danm13'], cluster.shards['danm13']['daemon']
                ebo_h = hosts['ebo_m12aa']

                tar_u_h.clients = [dict(id=1, name='Aria', guest=dict(id=201, name='Aria', level=5, xp=1000, credits=200, hp=80, position=[10.0, 10.0, 0.0]))]
                dan_h.clients = [
                    dict(id=2, name='Kira', guest=dict(id=202, name='Kira', level=5, xp=1000, credits=200, hp=80, position=[20.0, 20.0, 0.0])),
                    dict(id=3, name='SoloVex', guest=dict(id=203, name='SoloVex', level=5, xp=1000, credits=200, hp=80, position=[25.0, 25.0, 0.0])),
                ]
                tar_u_d._ensure_player('Aria')['party_id'] = 1
                dan_d._ensure_player('Kira')['party_id'] = 1
                dan_d._ensure_player('SoloVex')['party_id'] = 0
                tar_u_d._save_players()
                dan_d._save_players()

                # 1. Global chat relays from tar_m02aa -> ALL other shards
                tar_u_h.outbound_cluster_chat.append(dict(seq=1, sender=1, name='Aria', colour=1, channel='global', text='LFG Star Forge!', phase=0))
                cluster.step_all()
                for z in ('tar_m03aa', 'danm13', 'ebo_m12aa'):
                    self.assertTrue(any(m['channel'] == 'global' and m['text'] == 'LFG Star Forge!' for m in hosts[z].injected_chat), z)
                self.assertFalse(tar_u_h.injected_chat, 'source shard should not duplicate its own global message')

                # 2. Planet chat relays to same planet ONLY (tar_m02aa -> tar_m03aa), NOT danm13 or ebo_m12aa
                for fh in hosts.values():
                    fh.injected_chat.clear()
                tar_u_h.outbound_cluster_chat.append(dict(seq=2, sender=1, name='Aria', colour=1, channel='planet', text='Hidden Bek alert', phase=0))
                cluster.step_all()
                self.assertEqual([m['text'] for m in tar_l_h.injected_chat], ['Hidden Bek alert'])
                self.assertEqual(dan_h.injected_chat, [])
                self.assertEqual(ebo_h.injected_chat, [])

                # Negative: private phase planet chat on ebo_m12aa never leaks off-ship
                ebo_h.outbound_cluster_chat.append(dict(seq=1, sender=4, name='SoloVex', colour=2, channel='planet', text='Private bridge chat', phase=1000001))
                cluster.step_all()
                for z in ('tar_m02aa', 'tar_m03aa', 'danm13'):
                    self.assertFalse(any(m['text'] == 'Private bridge chat' for m in hosts[z].injected_chat), z)

                # 3. Party chat relays across shards ONLY to matching party member name (Kira, NOT SoloVex)
                for fh in hosts.values():
                    fh.injected_chat.clear()
                tar_u_h.outbound_cluster_chat.append(dict(seq=3, sender=1, name='Aria', colour=1, channel='party', text='Meet at Dantooine ramp', phase=0))
                cluster.step_all()
                self.assertEqual(dan_h.injected_chat, [dict(channel='party', colour=1, name='Aria', text='Meet at Dantooine ramp', target='Kira')])

                # 4. Combat helper emits [#C] wire prefix while keeping daemon.events clean
                tar_u_d._say_combat('Aria hits Rakghoul (d20 18 -> 24 vs Def 16, 22 dmg)')
                self.assertIn('Aria hits Rakghoul (d20 18 -> 24 vs Def 16, 22 dmg)', tar_u_d.events[-1])
                self.assertIn('coopsay [#C] Aria hits Rakghoul (d20 18 -> 24 vs Def 16, 22 dmg)', tar_u_h.commands[-1])
            finally:
                cluster.shutdown()

    def test_terminal_appearances_story_ambusher_cleanup_and_native_transitions(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod_root = Path(tmp) / 'mod'
            _make_fake_mod_root(mod_root)
            hosts = {}

            def spawner(shard_cfg, shard_dir):
                h = FakeDedicatedHost(module=shard_cfg.zone_id)
                if shard_cfg.zone_id == 'tar_m02aa':
                    # Vanilla Taris Upper City South spawns OnEnter cutscene ambushers (Trooper1/droid1/droid2)
                    # alongside peaceful NPCs (Ithorian). Safe Sanctuary must strip ambushers & stay safe.
                    h.containers.extend([
                        dict(id=8801, tag='Trooper1', type='creature', hostile=True, faction=1, dead=False, pos=[89.0, 123.9, 0.0]),
                        dict(id=8802, tag='droid1', type='creature', hostile=True, faction=1, dead=False, pos=[90.8, 124.2, 0.0]),
                        dict(id=8803, tag='droid2', type='creature', hostile=True, faction=1, dead=False, pos=[88.2, 125.7, 0.0]),
                        dict(id=8804, tag='Ithorian', type='creature', hostile=False, faction=5, dead=False, pos=[102.8, 88.1, 0.0]),
                    ])
                if shard_cfg.zone_id != 'tar_m02aa':
                    h.clients = []
                hosts[shard_cfg.zone_id] = h
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(port=32000, shard_port_span=10, zone_id='tar_m02aa', bot_count=0).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(mod_root, mod_root / 'cluster', cfg, shard_spawner=spawner)
            try:
                gw = cluster.boot_gateway()
                tar_d = gw['daemon']
                tar_h = hosts['tar_m02aa']

                # 1. tar_m02aa must strip cutscene Sith ambushers, keep Ithorian, stay Safe Zone with 0 camps/boss
                self.assertFalse(tar_d._zone_has_default_hostiles)
                self.assertTrue(tar_d._zone_is_safe())
                self.assertIsNone(tar_d.boss)
                self.assertEqual(tar_d.camps, [])
                remaining_ids = {c['id'] for c in tar_h.containers}
                self.assertTrue({8801, 8802, 8803}.isdisjoint(remaining_ids))
                self.assertIn(8804, remaining_ids)

                # 2. Check exact placeables.2da IDs across Hub, Spaceport, Ebon Hawk, and Open-World zones (never 103 or 63!)
                cluster.ensure_shard('manm26ad')
                cluster.ensure_shard('ebo_m12aa')
                cluster.ensure_shard('danm14aa')
                for zname, expected_roles in (
                    ('tar_m02aa', {'ebon_board': 53, 'local_transit': 53, 'kolto_tank': 53, 'ops_board': 23, 'craft_bench': 168, 'holodeck_term': 53, 'job_board': 53}),
                    ('manm26ad', {'ebon_board': 53, 'local_transit': 53, 'kolto_tank': 53, 'ops_board': 23, 'craft_bench': 168, 'holodeck_term': 53, 'job_board': 53}),
                    ('ebo_m12aa', {'galaxy_map': 23, 'ebon_ramp': 53, 'kolto_tank': 67, 'holodeck_term': 53, 'ship_vault': 67, 'craft_bench': 23}),
                    ('danm14aa', {'local_transit': 53, 'craft_node_0': 72, 'craft_node_1': 133, 'craft_node_2': 77, 'conquest_beacon': 53}),
                ):
                    by_role = {p['role']: p['appearance'] for p in hosts[zname].placeables}
                    self.assertEqual(by_role, expected_roles, zname)
                    self.assertNotIn(103, by_role.values(), zname)
                    self.assertNotIn(63, by_role.values(), zname)

                # 3. Native module_transition walk-triggers route valid MMO zones and reject sealed side-rooms
                tar_h.interactions.append(
                    dict(clientId=7, player='Kael', actorId=200, targetId=901, tag='tar_m02af', role='module_transition')
                )
                cluster.step_all()
                self.assertEqual(tar_h.redirects, [])
                self.assertTrue(any('tar_m02af' in ev and 'sealed' in ev for ev in tar_d.events))

                tar_h.interactions.append(
                    dict(clientId=7, player='Kael', actorId=200, targetId=902, tag='ebo_m12aa', role='module_transition')
                )
                cluster.step_all()
                self.assertEqual(len(tar_h.redirects), 1)
                self.assertIn(f":{cluster.shards['ebo_m12aa']['port']}", tar_h.redirects[0][1])
            finally:
                cluster.shutdown()

    def test_kolto_supply_crate_deducts_credits_and_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = FakeDedicatedHost(module='manm26aa')
            aria = dict(
                id=7, name='Aria',
                guest=dict(id=200, name='Aria', level=5, xp=10000, credits=500, hp=80, position=[1.0, 2.0, 0.0]),
            )
            host.clients = [aria]
            cfg = sbx_srv.SandboxServerConfig(zone_id='manm26aa', bot_count=0).clean()
            daemon = sbx_srv.SandboxServerDaemon(
                root, host, root / 'srv', cfg,
                ai_router=sbx_srv.SandboxAiRouter(root, cfg, explicit_key=''),
                seed=5,
            )
            daemon.initialize_world()

            # Negative: < 200 credits refuses purchase with zero grant commands
            aria['guest']['credits'] = 150
            daemon._ensure_player('Aria')['server_credits'] = 150
            self.assertFalse(daemon._buy_kolto_crystal('Aria', aria))
            self.assertEqual(host.granted_by_who.get('7', []), [])

            # Positive: >= 200 credits deducts -200 BEFORE granting medpac + crystal
            aria['guest']['credits'] = 500
            daemon._ensure_player('Aria')['server_credits'] = 500
            self.assertTrue(daemon._buy_kolto_crystal('Aria', aria))
            self.assertIn('coopsandbox grant 7 0 -200 -', host.commands)
            self.assertEqual(daemon._ensure_player('Aria')['server_credits'], 300)
            self.assertIn('g_i_medeqpmnt02', host.granted_by_who.get('7', []))
            self.assertIn('g_w_sbrcrstl01', host.granted_by_who.get('7', []))

            # Negative: engine grant error aborts without awarding free items
            orig_sandbox_op = daemon._sandbox_op
            host.granted_by_who['7'] = []
            aria['guest']['credits'] = 400
            def failing_grant(op, *args):
                if op == 'grant' and len(args) >= 3 and int(args[2]) < 0:
                    raise RuntimeError('simulated engine error')
                return orig_sandbox_op(op, *args)
            daemon._sandbox_op = failing_grant
            try:
                self.assertFalse(daemon._buy_kolto_crystal('Aria', aria))
                self.assertEqual(host.granted_by_who.get('7', []), [])
            finally:
                daemon._sandbox_op = orig_sandbox_op

    def test_cpp_alignment_change_adopted_on_tick_and_preserved_across_reconnect(self):
        import time as _time
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = FakeDedicatedHost(module='manm26aa')
            aria = dict(
                id=7, name='Aria',
                guest=dict(id=200, name='Aria', alignment=50, level=5, xp=10000, credits=100, hp=80, position=[1.0, 2.0, 0.0]),
            )
            host.clients = [aria]
            cfg = sbx_srv.SandboxServerConfig(zone_id='manm26aa', bot_count=0).clean()
            daemon = sbx_srv.SandboxServerDaemon(
                root, host, root / 'srv', cfg,
                ai_router=sbx_srv.SandboxAiRouter(root, cfg, explicit_key=''),
                seed=7,
            )
            daemon.initialize_world()

            # Initial sync establishes _synced_align['Aria'] == 50
            t0 = _time.monotonic()
            daemon._sync_guest_party_and_pvp(host.clients, t0)
            self.assertIn('coopsandbox set_alignment 7 50', host.commands)
            self.assertEqual(daemon.players['Aria']['alignment'], 50)

            # Positive: C++ mutates guest alignment (e.g. Dark Side dialog / RCON set_alignment 0);
            # daemon adopts 0 cleanly into players['Aria']['alignment'] & persists before evict/reconnect.
            host.commands.clear()
            aria['guest']['alignment'] = 0
            daemon._sync_guest_party_and_pvp(host.clients, t0 + 1.0)
            self.assertEqual(daemon.players['Aria']['alignment'], 0)
            self.assertNotIn('coopsandbox set_alignment 7 50', host.commands)

            # Evict + reconnect on new client id=8 -> must push 0 (never clobber back to 50)
            daemon._evict_player('Aria')
            host.commands.clear()
            aria_rejoin = dict(
                id=8, name='Aria',
                guest=dict(id=205, name='Aria', alignment=0, level=5, xp=10000, credits=100, hp=80, position=[1.0, 2.0, 0.0]),
            )
            host.clients = [aria_rejoin]
            daemon._sync_guest_party_and_pvp(host.clients, t0 + 5.0)
            self.assertIn('coopsandbox set_alignment 8 0', host.commands)
            self.assertNotIn('coopsandbox set_alignment 8 50', host.commands)

            # Negative: explicit Python alignment override (50/0 -> 85) pushes 85 instead of adopting stale 0
            host.commands.clear()
            daemon.players['Aria']['alignment'] = 85
            daemon._sync_guest_party_and_pvp(host.clients, t0 + 6.0)
            self.assertIn('coopsandbox set_alignment 8 85', host.commands)
            self.assertEqual(daemon.players['Aria']['alignment'], 85)

    def test_field_revive_extends_party_evac_and_pauses_while_being_revived(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            cfg = sbx_srv.SandboxServerConfig(zone_id='danm14aa', bot_count=0).clean()
            host = FakeDedicatedHost()
            # Two partied guests within 30m: Kael (id=7, guest id=200) and Aria (id=8, guest id=201)
            host.clients[0]['guest']['position'] = [12.0, 12.0, 0.0]
            host.clients.append(dict(
                id=8,
                name='Aria',
                guest=dict(id=201, name='Aria', level=1, xp=0, credits=100, hp=0, beingRevived=False, position=[14.0, 12.0, 0.0]),
            ))
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
            daemon = sbx_srv.SandboxServerDaemon(root, host, root / 'srv', cfg, ai_router=router, seed=9)
            daemon.initialize_world()
            daemon.parties[1] = {'id': 1, 'leader': 'Kael', 'members': ['Kael', 'Aria']}

            net = host.state('netstatus')
            dump = host.state('dumpstate 1000')

            # 1. With a living party ally (Kael), Aria's evac window is 15s (stays downed at +5s, zero evac).
            daemon._update_combat_and_spawns(net, dump, 100.0)
            self.assertIn('Aria', daemon._downed_players)
            self.assertAlmostEqual(daemon._downed_players['Aria']['evac_delay'], 15.0)
            daemon._update_combat_and_spawns(net, dump, 105.0)
            self.assertEqual(host.revived, [])

            # 2. While beingRevived=True, timer pauses cleanly even past +18s.
            host.clients[1]['guest']['beingRevived'] = True
            daemon._update_combat_and_spawns(net, dump, 118.0)
            self.assertEqual(host.revived, [])
            self.assertIn('Aria', daemon._downed_players)

            # 3. Completing field revive (hp=35, same guest id) clears downed state without Medbay evac.
            host.clients[1]['guest']['beingRevived'] = False
            host.clients[1]['guest']['hp'] = 35
            daemon._update_combat_and_spawns(net, dump, 119.0)
            self.assertNotIn('Aria', daemon._downed_players)
            self.assertEqual(host.revived, [])

            # 4. Cancelling revive past 15s active elapsed triggers Medbay evac normally.
            host.clients[1]['guest']['hp'] = 0
            daemon._update_combat_and_spawns(net, dump, 200.0)
            host.clients[1]['guest']['beingRevived'] = True
            daemon._update_combat_and_spawns(net, dump, 204.0)
            host.clients[1]['guest']['beingRevived'] = False
            daemon._update_combat_and_spawns(net, dump, 218.5)
            self.assertEqual(len(host.revived), 0)  # 4s paused -> 14.5s active elapsed (< 15s)
            daemon._update_combat_and_spawns(net, dump, 219.2)
            self.assertEqual(len(host.revived), 1)
            self.assertEqual(host.revived[0][0], '8')

    def test_combat2_safe_zone_rest_and_kolto_tank_use_rest_op_and_respect_refusal(self):
        import base64
        from kotor_player2 import settings_page
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            cfg = sbx_srv.SandboxServerConfig(zone_id='manm26aa', bot_count=0).clean()
            host = FakeDedicatedHost(module='manm26aa')
            host.clients = [dict(
                id=7,
                name='Aria',
                guest=dict(id=200, name='Aria', level=8, xp=30000, credits=100, hp=35, maxHp=90, fp=5, maxFp=40, position=[10.0, 10.0, 0.0]),
            )]
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
            daemon = sbx_srv.SandboxServerDaemon(root, host, root / 'srv', cfg, ai_router=router, seed=9)
            daemon.initialize_world()

            # 1. kolto_tank calls coopsandbox rest (not move 9999) and renders restored menu text.
            host.interactions.append(dict(
                clientId=7,
                player='Aria',
                actorId=200,
                targetId=501,
                tag='mmo_kolto_tank',
                role='kolto_tank',
            ))
            daemon.step()
            rest_cmds = [c for c in host.commands if c.startswith('coopsandbox rest ')]
            self.assertEqual(rest_cmds, ['coopsandbox rest 7'])
            self.assertFalse(any(c.startswith('coopsandbox move ') and '9999' in c for c in host.commands))
            self.assertEqual(host.clients[0]['guest']['hp'], 90)
            self.assertEqual(host.clients[0]['guest']['fp'], 40)
            self.assertTrue(len(host.menus_sent) >= 1)
            kolto_spec = json.loads(base64.b64decode(host.menus_sent[-1][1]).decode('utf-8'))
            settings_page._validate_spec(kolto_spec)
            self.assertIn('rested abilities restored', ' '.join(kolto_spec['text'].split()))

            # 2. If engine coopsandbox rest returns rested=False (hostile nearby / combat),
            #    _rest_in_safe_zone does NOT pack a medpac or start cooldown, and kolto shows combat message.
            orig_cmd = host.cmd
            def _combat_refused_rest(command):
                if str(command).startswith('coopsandbox rest '):
                    host.commands.append(command)
                    return dict(ok=True, output=[json.dumps(dict(ok=True, rested=False))])
                return orig_cmd(command)
            host.cmd = _combat_refused_rest
            host.menus_sent.clear()
            daemon.events.clear()
            daemon._rest_cd.clear()
            daemon._rest_in_safe_zone('Aria', dict(id=7, guest=host.clients[0]['guest']))
            self.assertNotIn('Aria', daemon._rest_cd)
            self.assertTrue(any("can't rest while in combat" in line for line in daemon.events))

            host.interactions.append(dict(
                clientId=7,
                player='Aria',
                actorId=200,
                targetId=501,
                tag='mmo_kolto_tank',
                role='kolto_tank',
            ))
            daemon.step()
            self.assertTrue(len(host.menus_sent) >= 1)
            refused_spec = json.loads(base64.b64decode(host.menus_sent[-1][1]).decode('utf-8'))
            settings_page._validate_spec(refused_spec)
            self.assertIn('active combat - full rest unavailable', ' '.join(refused_spec['text'].split()))


if __name__ == '__main__':
    unittest.main()
