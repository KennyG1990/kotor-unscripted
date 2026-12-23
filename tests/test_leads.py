"""GUIDE-3: leads that come to the player."""
from __future__ import annotations

from pathlib import Path
import random
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from kotor_player2 import (  # noqa: E402
    ailive_compiler as compiler_mod,
    area_card as area_mod,
    factions as factions_mod,
    leads as leads_mod,
    mmo_comlink as comlink_mod,
    sandbox as sbx_mod,
    sandbox_server as sbx_srv,
    story_director as story_mod,
)
from test_dynamic_quests_and_origins import ChatCapableHost, _OfflineAiRouter  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402

ZONE_ID_RE = re.compile(r'\b([a-z]{3,4}_m\d{2}[a-z]{1,2}|\d{3}[a-z]{3}|liv_m99aa)\b')


def _prec(**kw):
    rec = dict(name='Aria', affiliations=[], reputation={}, alignment=50, class_key='soldier', quests_completed=0,
               active_dynamic_quests=[])
    rec.update(kw)
    return rec


def _lead(prec, now, key='k', **kw):
    spec = factions_mod.FACTION_BY_ID['hunters_lodge']
    lead = leads_mod.recruit_lead(random.Random(1), now, prec, spec, 'k1', key=key, form='call', level=5, reason='r')
    lead.update(kw)
    return lead


class CapTests(unittest.TestCase):
    def test_gap_and_hourly_cap(self):
        p = _prec()
        t0 = 10_000.0
        self.assertEqual(leads_mod.can_fire(p, t0), (True, ''))
        leads_mod.record(p, _lead(p, t0, key='a'))
        self.assertEqual(leads_mod.can_fire(p, t0 + 60)[1], 'gap')
        leads_mod.record(p, _lead(p, t0 + 400, key='b'))
        leads_mod.record(p, _lead(p, t0 + 800, key='c'))
        self.assertEqual(leads_mod.can_fire(p, t0 + 1200)[1], 'hourly_cap')
        self.assertTrue(leads_mod.can_fire(p, t0 + 3700)[0])

    def test_book_self_heals_and_keeps_keys(self):
        p = _prec(lead_book=dict(leads=['junk', dict(id='L1', at=1.0)], keys=None))
        b = leads_mod.book(p)
        self.assertEqual([r['id'] for r in b['leads']], ['L1'])
        leads_mod.consume_key(p, 'level:3')
        self.assertTrue(leads_mod.has_key(p, 'level:3'))

    def test_level_jump_gives_one_lead(self):
        p = _prec()
        self.assertIsNone(leads_mod.due_level_mark(p, 2, 'k1'))
        self.assertEqual(leads_mod.due_level_mark(p, 9, 'k1'), 8)
        self.assertTrue(leads_mod.has_key(p, 'level:3') and leads_mod.has_key(p, 'level:5'))
        leads_mod.consume_key(p, 'level:8')
        self.assertIsNone(leads_mod.due_level_mark(p, 9, 'k1'))
        self.assertEqual(leads_mod.due_level_mark(p, 30, 'combined'), 28)


class TargetTests(unittest.TestCase):
    def test_every_faction_points_to_a_real_person_and_place(self):
        for gm in ('k1', 'combined'):
            for spec in factions_mod.FACTIONS:
                for role in ('leader', 'quartermaster'):
                    t = leads_mod.faction_target(spec, gm, role=role)
                    self.assertIn(t['zone_id'], sbx_mod.ZONE_BY_ID)
                    self.assertEqual(t['zone_id'], factions_mod.hq_zone_for_mode(spec.faction_id, gm))
                    self.assertIn(t['npc_tag'], {n.tag for n in spec.npcs})
                    self.assertNotRegex(t['place'], ZONE_ID_RE)
                    self.assertNotIn('(', t['place'])
                    self.assertIn(t['planet'].split()[0], t['place'])

    def test_unreachable_and_ineligible_factions_are_never_picked(self):
        rng = random.Random(3)
        low = _prec()
        for _ in range(40):
            spec = leads_mod.pick_faction(low, 3, 'k1', rng=rng)
            self.assertIsNotNone(spec)
            hq = factions_mod.hq_zone_for_mode(spec.faction_id, 'k1')
            self.assertTrue(sbx_mod.ZONE_BY_ID[hq].is_safe_zone, spec.faction_id)  # no hostile bases at level 3
            self.assertFalse(spec.trial_required)                                   # Jedi and Sith wait for level 8
        bek = _prec(affiliations=['black_vulkars'])
        for _ in range(40):
            spec = leads_mod.pick_faction(bek, 12, 'k1', rng=rng)
            self.assertNotEqual(spec.faction_id, 'hidden_beks')                     # rival of a joined faction
            self.assertNotEqual(spec.faction_id, 'black_vulkars')                   # already a member
        self.assertTrue(leads_mod.zone_reachable('tar_m11aa', 9, 'k1'))
        self.assertFalse(leads_mod.zone_reachable('tar_m11aa', 5, 'k1'))
        self.assertFalse(leads_mod.zone_reachable('301nar', 30, 'k1'))              # KotOR II world on a K1 server
        self.assertFalse(leads_mod.zone_reachable('tat_m17ad', 5, 'k1', installed=lambda z: False))

    def test_each_faction_leads_once(self):
        p = _prec()
        seen = set()
        for _ in range(len(factions_mod.FACTIONS)):
            spec = leads_mod.pick_faction(p, 20, 'k1', rng=random.Random(len(seen)))
            if spec is None:
                break
            self.assertNotIn(spec.faction_id, seen)
            seen.add(spec.faction_id)
            leads_mod.consume_key(p, f'recruit:{spec.faction_id}')
        self.assertGreaterEqual(len(seen), 6)

    def test_deeds_class_and_alignment_shape_who_reaches_out(self):
        hunter = _prec(class_key='scout', chronicle=dict(traits=dict(hunter=4)))
        diplomat = _prec(class_key='soldier', alignment=90, chronicle=dict(traits=dict(diplomat=4, honorable=3)))
        crook = _prec(class_key='scoundrel', alignment=10, chronicle=dict(traits=dict(corrupt=4, ruthless=3)))
        picks = {}
        for name, p in (('hunter', hunter), ('diplomat', diplomat), ('crook', crook)):
            counts = {}
            for seed in range(30):
                fid = leads_mod.pick_faction(p, 12, 'k1', rng=random.Random(seed)).faction_id
                counts[fid] = counts.get(fid, 0) + 1
            picks[name] = max(counts, key=counts.get)
        self.assertIn(picks['hunter'], ('hunters_lodge', 'genoharadan'))
        self.assertIn(picks['diplomat'], ('republic_fleet', 'jedi_order'))
        self.assertIn(picks['crook'], ('the_exchange', 'black_vulkars', 'czerka_corp', 'sith_academy'))
        # Fresh players with nothing to their name yet do not all hear from the same faction.
        fresh = {leads_mod.pick_faction(_prec(class_key=ck), 5, 'k1', rng=random.Random(seed)).faction_id
                 for seed in range(30) for ck in ('soldier', 'scout', 'scoundrel')}
        self.assertGreaterEqual(len(fresh), 4, fresh)

    def test_a_messenger_never_shares_a_name_with_someone_here(self):
        import random
        rng = random.Random(3)
        for _ in range(60):
            self.assertNotEqual(leads_mod.courier_name(rng, ['Pell Dorrin', 'Tavi Orn', 'Moro']).split()[0],
                                'Pell')
        self.assertIn(leads_mod.courier_name(rng, [n for n in leads_mod.COURIER_NAMES]), leads_mod.COURIER_NAMES)

    def test_the_way_there_is_said_in_world_terms(self):
        self.assertEqual(leads_mod.route_words('tat_m17aa', 'tat_m17ad'), 'local transit to Anchorhead Hunting Lodge')
        self.assertEqual(leads_mod.route_words('tar_m02aa', 'danm13'), 'your ship to Dantooine')
        self.assertEqual(leads_mod.route_words('tar_m03aa', 'manm26ae'),
                         'local transit back to the spaceport, then your ship to Manaan, then local transit to '
                         'Republic Embassy District')
        self.assertEqual(leads_mod.route_words('manm26aa', 'manm26aa'), 'right here')
        for a in ('tar_m02aa', 'tat_m17aa', 'ebo_m12aa'):
            for spec in factions_mod.FACTIONS:
                r = leads_mod.route_words(a, factions_mod.hq_zone_for_mode(spec.faction_id, 'k1'))
                self.assertTrue(r and leads_mod.is_clean(r), (a, spec.faction_id, r))
                self.assertNotRegex(r, ZONE_ID_RE)

    def test_trial_orders_wait_for_level_and_alignment(self):
        light = _prec(alignment=90, class_key='guardian')
        self.assertEqual(leads_mod.faction_eligible(light, factions_mod.FACTION_BY_ID['jedi_order'], 5)[1], 'level')
        self.assertTrue(leads_mod.faction_eligible(light, factions_mod.FACTION_BY_ID['jedi_order'], 8)[0])
        self.assertEqual(leads_mod.faction_eligible(light, factions_mod.FACTION_BY_ID['sith_academy'], 8)[1], 'alignment')
        self.assertEqual(leads_mod.faction_eligible(_prec(awakened=True), factions_mod.FACTION_BY_ID['mandalorians'], 8)[1],
                         'awakened')


class WordsTests(unittest.TestCase):
    def _all_forms(self):
        p = _prec()
        now = 1000.0
        rng = random.Random(2)
        spec = factions_mod.FACTION_BY_ID['czerka_corp']
        out = []
        for form in ('call', 'emissary', 'datapad'):
            ld = leads_mod.recruit_lead(rng, now, p, spec, 'k1', key=form, form=form, level=5, reason='r')
            if form == 'emissary':
                ld['contact'] = leads_mod.envoy_contact(spec, rng)
            if form == 'datapad':
                ld['camp'] = 'Desert Gammorean Raiders'
            out.append(ld)
        out.append(leads_mod.rank_lead(rng, now, spec, 'k1', 1, 'Corporate Agent', level=6))
        work_t = dict(zone_id='tat_m17aa', planet='Tatooine', place='the job board', where='northwest, close by',
                      npc_tag='mmo_quest_broker', npc_name='Dock Officer Lessa', npc_title='Job Board')
        out.append(leads_mod.make_lead(rng, now, key='work:first', kind='work', form='courier',
                                       contact=dict(name='Tavi', title='courier'), target=work_t, reason='r', level=3))
        out.append(leads_mod.make_lead(rng, now, key='n', kind='notice', form='notice',
                                       contact=dict(name='Dock Officer Lessa'), target=work_t, reason='r', level=6,
                                       extra=dict(notice_title='Bounty: Krayt Poacher', notice_place='Dune Sea on Tatooine')))
        return out

    def test_every_fallback_names_person_and_place_and_no_ui(self):
        for ld in self._all_forms():
            line = leads_mod.fallback_line(ld, 'Aria')
            self.assertTrue(leads_mod.is_clean(line), line)
            self.assertTrue(leads_mod.points_to(line, ld), (ld['kind'], ld['form'], line))
            self.assertNotRegex(line, ZONE_ID_RE)

    def test_model_lines_are_checked_before_they_are_said(self):
        ld = self._all_forms()[0]
        good = 'Aria, Greeta Holda wants you at the Czerka Office on Tatooine. Do not keep her waiting.'
        self.assertEqual(leads_mod.accept_line(good, ld, 'FB'), (good, True))
        for bad in ('Come see us soon, friend.',                                  # no person, no place
                    'Greeta Holda wants a word. Come by sometime.',               # no place
                    'Open your menu and pick Czerka Office to meet Greeta Holda.',  # UI words
                    'Type !join czerka at the Czerka Office, Greeta Holda waits.',  # command
                    '[Journal] Greeta Holda, Czerka Office.'):
            self.assertEqual(leads_mod.accept_line(bad, ld, 'FB'), ('FB', False), bad)

    def test_journal_entry_tracks_the_lead(self):
        ld = self._all_forms()[0]
        ld['line'] = 'Aria, Greeta Holda wants you at the Czerka Office on Tatooine.'
        j = leads_mod.journal_payload(ld)
        self.assertTrue(j['plot_id'].startswith('lead_') and len(j['plot_id']) <= 32)
        self.assertEqual((j['state'], j['completed']), (10, False))
        self.assertIn('Where: the Czerka Office on Tatooine', j['text'])
        self.assertIn('Ask for: Greeta Holda', j['text'])
        self.assertEqual(j['planet_id'], 6)
        for st, val in (('arrived', 40), ('followed', 70), ('done', 100)):
            leads_mod.set_status(ld, st, 5.0)
            self.assertEqual(leads_mod.journal_payload(ld)['state'], val)
        leads_mod.set_status(ld, 'withdrawn', 6.0, note='Gone.')
        j = leads_mod.journal_payload(ld)
        self.assertTrue(j['completed'])
        self.assertIn('Gone.', j['text'])
        self.assertIsNone(leads_mod._META_RE.search(j['text'].replace('Ask for', '')))

    def test_repoint_or_withdraw(self):
        ld = _lead(_prec(), 1.0)
        leader = ld['target']['npc_tag']
        self.assertIs(leads_mod.repoint(ld, [dict(tag=leader, faction_id='hunters_lodge')]), ld)
        alt = dict(tag='p2legend_hq_bh_officer', name='Officer Zel', title='Tracker', role='officer', faction_id='hunters_lodge')
        moved = leads_mod.repoint(ld, [dict(tag='other', faction_id='czerka_corp'), alt])
        self.assertEqual(moved['target']['npc_name'], 'Officer Zel')
        self.assertTrue(moved['repointed'])
        self.assertIsNone(leads_mod.repoint(_lead(_prec(), 1.0), [dict(tag='x', faction_id='czerka_corp')]))

    def test_datapads_come_only_from_people(self):
        self.assertEqual(leads_mod.datapad_buyers('Sith Patrol Squad'), ('republic_fleet', 'jedi_order'))
        self.assertEqual(leads_mod.datapad_buyers('Czerka Slaver Patrol'), ('wookiee_resistance',))
        self.assertEqual(leads_mod.datapad_buyers('Rakghoul Pack'), ())
        self.assertEqual(leads_mod.datapad_buyers("Tuk'ata Stalker Pack"), ())


# --- in the server ---

class _LiveRouter(_OfflineAiRouter):
    def __init__(self, spoken=None):
        self.spoken = spoken
        self.packets = []

    def has_live_backend(self):
        return True

    def submit_async(self, player_name, request_kind, fn, callback, *, fallback=None, timeout_sec=12.0,
                     bypass_cooldown=False, now=None):
        callback(fn())
        return True, 'queued'

    def voice_lead(self, packet, *, fallback):
        self.packets.append(packet)
        t = packet['target']
        spoken = self.spoken or f"{packet['player']['name']}, {t['npc_name']} wants you at {t['place']}."
        return dict(spoken=spoken, npc_bark='A word, friend.', source='player2', model='test-model')


def _boot(tmp: Path, zone_id: str, *, router=None, level=4, pos=(10.0, 20.0, 0.0), settled=True):
    root = _make_fake_mod_root(tmp / 'mod')
    mod_dir = root / 'test-install' / 'modules'
    mod_dir.mkdir(parents=True, exist_ok=True)
    for zid in (zone_id, 'tar_m02aa', 'tar_m03aa', 'tat_m17aa', 'tat_m17ad', 'tat_m17ag', 'manm26aa', 'manm26ab',
                'manm26ae', 'kas_m23aa', 'liv_m99aa', 'danm13', 'korr_m35aa'):
        (mod_dir / f'{zid}.rim').write_bytes(b'RIM ')
    host = ChatCapableHost(module=zone_id)
    host.add_client(7, 'Aria', list(pos), credits=500, level=level)
    cfg = sbx_srv.SandboxServerConfig(zone_id=zone_id, galaxy_mode='k1', bot_count=0, jedi_unlock_level=8).clean()
    daemon = sbx_srv.SandboxServerDaemon(root, host, tmp / 'srv', cfg, ai_router=router or _OfflineAiRouter(), seed=17)
    daemon.initialize_world()
    clock = [100_000.0]
    daemon._lead_clock = lambda: clock[0]
    daemon._lead_state()['next_tick'] = float('inf')  # nothing fires while the zone boots
    daemon.step()
    if settled:   # most tests start after the newcomer's first moments in the zone
        daemon._lead_state()['first_seen']['Aria'] = clock[0] - leads_mod.SETTLE_SEC - 1.0
    return daemon, host, clock


def _tick(daemon, clock, advance=0.0):
    clock[0] += advance
    daemon._lead_state()['next_tick'] = 0.0
    daemon._tick_leads(0.0, daemon.host.clients)


def _said_to_aria(host):
    return [m for who, m in host.direct_messages if who in ('7', '207', 'Aria')]


def _heard(host):
    """Everything said to Aria, joined: a long call arrives as two chat lines."""
    return ' '.join(_said_to_aria(host))


class ServerLeadTests(unittest.TestCase):
    def test_fresh_arrival_hears_of_work_from_a_courier_who_walks_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tat_m17aa', level=2)
            daemon._pending_greetings.clear()
            _tick(daemon, clock)
            self.assertEqual(leads_mod.book(daemon._ensure_player('Aria'))['leads'], [])  # not yet: let them land
            _tick(daemon, clock, leads_mod.FIRST_WORK_DELAY_SEC + 1)
            prec = daemon._ensure_player('Aria')
            (lead,) = leads_mod.book(prec)['leads']
            self.assertEqual((lead['kind'], lead['form'], lead['status']), ('work', 'courier', 'open'))
            self.assertEqual(_said_to_aria(host), [])          # still walking up
            _tick(daemon, clock, 8.0)
            self.assertEqual(lead['target']['npc_name'], daemon.quest_broker['name'])
            msg = _said_to_aria(host)[-1]
            self.assertIn('job board', msg)
            self.assertTrue(leads_mod.is_clean(msg.split('] ', 1)[1]))
            self.assertTrue(any(c.startswith('moveto ') for c in host.commands))
            (mess,) = daemon._lead_state()['messengers'].values()
            # The courier can be asked about the message while they wait.
            courier = daemon.hub_legends[mess['tag']]
            self.assertEqual(courier['role'], 'messenger')
            self.assertNotIn(courier['name'], {p['name'] for p in area_mod.build_area_card(daemon)['places']})
            dossier = story_mod.build_npc_ground_truth_dossier(daemon, courier, 'Aria', host.clients[0], 'Where is it?')
            prompt = compiler_mod.compile_npc_prompt(dossier, max_chars=2200)['system_prompt']
            self.assertIn('job board', prompt)
            self.assertIn(daemon.quest_broker['name'], prompt)
            self.assertTrue(any(p[1]['plot_id'] == f"lead_{lead['id']}" for p in host.journal_packets))
            _tick(daemon, clock, leads_mod.COURIER_STAY_SEC + 1)
            self.assertFalse(daemon._lead_state()['messengers'])
            self.assertNotIn(mess['tag'], daemon.hub_legends)     # gone for good, never respawned
            self.assertTrue(any(c.split()[1:3] == ['remove_object', str(mess['id'])] for c in host.commands
                                if c.startswith('coopsandbox')))
            # Taking work closes it, and the courier never comes back.
            offer = story_mod.StoryDirector.compose_offers_for_player(prec, daemon.zone, player_name='Aria',
                                                                     player_level=2, rng=daemon.rng)[0]
            self.assertTrue(daemon._accept_dynamic_quest('Aria', host.clients[0], offer))
            self.assertEqual(leads_mod.find(daemon._ensure_player('Aria'), lead['id'])['status'], 'done')

    def test_level_mark_brings_an_envoy_in_a_safe_hub_and_a_call_elsewhere(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tat_m17aa', level=5, router=_LiveRouter())
            daemon._pending_greetings.clear()
            prec = daemon._ensure_player('Aria')
            prec['quests_completed'] = 1
            _tick(daemon, clock)
            _tick(daemon, clock, 8.0)
            (lead,) = leads_mod.book(daemon._ensure_player('Aria'))['leads']
            self.assertEqual((lead['kind'], lead['form'], lead['key']), ('recruit', 'emissary', 'level:5'))
            self.assertEqual(lead['source'], 'player2')
            spec = factions_mod.FACTION_BY_ID[lead['faction_id']]
            self.assertIn(lead['target']['npc_tag'], {n.tag for n in spec.npcs})
            self.assertIn(lead['target']['npc_name'], _heard(host))
            self.assertTrue(leads_mod.has_key(daemon._ensure_player('Aria'), f"recruit:{spec.faction_id}"))
            # The cap holds: nothing more for five minutes even with marks due.
            daemon._ensure_player('Aria')['reputation'] = {'czerka_corp': 60}
            _tick(daemon, clock, 30)
            self.assertEqual(len(leads_mod.book(daemon._ensure_player('Aria'))['leads']), 1)
            _tick(daemon, clock, leads_mod.MIN_GAP_SEC)
            self.assertEqual(len(leads_mod.book(daemon._ensure_player('Aria'))['leads']), 2)
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tar_m03aa', level=5)
            prec = daemon._ensure_player('Aria')
            prec['quests_completed'] = 1
            _tick(daemon, clock)
            (lead,) = leads_mod.book(daemon._ensure_player('Aria'))['leads']
            self.assertEqual(lead['form'], 'call')
            self.assertTrue(_said_to_aria(host)[-1].startswith('[Comlink - '))

    def test_a_job_board_stands_by_the_broker_and_its_rows_speak_in_places(self):
        import math
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tat_m17aa', level=3)
            board = daemon.terminals['job_board']
            self.assertEqual(board['name'], 'Job Board')
            self.assertLess(math.dist(board['pos'][:2], daemon.quest_broker['pos'][:2]), 5.0)
            self.assertIn('Job Board', [pl['name'] for pl in area_mod.build_area_card(daemon)['places']])
            menus = []
            daemon.send_remote_menu = lambda cid, spec, acts, **k: menus.append((spec, acts)) or True
            daemon.board_offers = [
                dict(qid='a', title='Bounty: Sand-Skiff Killer Marok', target_zone='tat_m18aa', archetype='bounty'),
                dict(qid='b', title='Mediate: Water Guild vs Czerka', target_zone='tat_m17aa', archetype='mediation'),
            ]
            daemon._poll_interactions(host.clients, {}, 0.0, polled_events=[
                dict(clientId=7, player='Aria', role='job_board', targetId=int(board['id']))])
            rows = menus[-1][0]['rows']
            self.assertEqual(rows[0], '1. Mediate: Water Guild vs Czerka - here')     # reachable contract shown
            self.assertFalse(any('Marok' in r or 'Dune Sea' in r or 'dangerous' in r for r in rows), rows)
            self.assertFalse([r for r in rows if re.search(r'\b[a-z]{3}_m\d', r)])     # no zone ids

    def test_the_way_there_exists_a_spaceport_has_a_local_transit_kiosk(self):
        # Blind testers told "take local transit to the Hunting Lodge" walked the spaceport looking for it (2026-12-11).
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tat_m17ab', level=3)
            kiosk = daemon.terminals['local_transit']
            self.assertEqual(kiosk['name'], 'Local City Transit')
            self.assertIn('Local City Transit', [pl['name'] for pl in area_mod.build_area_card(daemon)['places']])
            menus = []
            daemon.send_remote_menu = lambda cid, spec, acts, **k: menus.append((spec, acts)) or True
            daemon._poll_interactions(host.clients, {}, 0.0, polled_events=[
                dict(clientId=7, player='Aria', role='local_transit', targetId=int(kiosk['id']))])
            rows = menus[-1][0]['rows']
            self.assertTrue(any('Anchorhead Hunting Lodge' in r for r in rows), rows)
            self.assertTrue(any('Czerka Office' in r for r in rows), rows)

    def test_a_lead_names_the_first_step_the_player_can_see(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tat_m17ab', level=3)
            here = (host.clients[0].get('guest') or {}).get('position')
            step = daemon._first_step_words('local transit to Anchorhead Hunting Lodge', here)
            self.assertTrue(step.startswith('the Local City Transit'), step)
            self.assertIn(',', step)                                    # with a direction from where they stand
            ship = daemon._first_step_words('your ship to Manaan, then local transit to Ahto East', here)
            self.assertIn('Docking Terminal', ship)
            self.assertEqual(daemon._first_step_words('right here', here), '')
            brief = leads_mod.messenger_brief(dict(kind='faction', route='local transit to Anchorhead Hunting Lodge',
                                                   first_step=step, target=dict(npc_name='Fazil', place='the lodge'),
                                                   contact=dict(faction="Hunters' Lodge")), 'Aria')
            self.assertIn('It starts at the Local City Transit', brief)

    def test_a_line_that_gives_the_way_in_the_wrong_order_is_not_said(self):
        lead = dict(kind='recruit', form='call', route='local transit back to the spaceport, then your ship to Tatooine, '
                                                        'then local transit to Anchorhead Hunting Lodge',
                    target=dict(npc_name='Fazil the Huntmaster', place='the Anchorhead Hunting Lodge on Tatooine',
                                planet='Tatooine'))
        wrong = 'Meet Fazil the Huntmaster at the Anchorhead Hunting Lodge. Take your ship, transit to spaceport, then on.'
        right = 'Meet Fazil the Huntmaster at the Anchorhead Hunting Lodge. Transit to the spaceport, then your ship.'
        self.assertEqual(leads_mod.accept_line(wrong, lead, 'FALLBACK'), ('FALLBACK', False))
        self.assertEqual(leads_mod.accept_line(right, lead, 'FALLBACK'), (right, True))

    def test_a_recruiter_invites(self):
        spec = factions_mod.FACTION_BY_ID['republic_fleet']
        lead = leads_mod.recruit_lead(random.Random(1), 0.0, {}, spec, 'k1', key='level:3', form='emissary', level=3,
                                      reason='a capable newcomer')
        lead['contact'] = leads_mod.envoy_contact(spec, random.Random(2))
        self.assertIn('wants you with us', leads_mod.fallback_line(lead, 'Brakk'))
        lead['form'] = 'call'
        self.assertIn('We want you with us', leads_mod.fallback_line(lead, 'Brakk'))

    def test_npcs_know_where_a_contract_leads_and_the_way_there(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tat_m17aa', level=3)
            prec = daemon._ensure_player('Aria')
            prec['active_dynamic_quests'] = [dict(qid='q1', title='Bounty: Sand-Skiff Killer Marok', archetype='bounty',
                                                  target_zone='tat_m18aa', stages=[], stage_index=0)]
            dossier = story_mod.build_npc_ground_truth_dossier(daemon, daemon.quest_broker, 'Aria', host.clients[0],
                                                               'Where is the beacon?')
            (q,) = dossier['active_quests']
            self.assertEqual(q['where'], 'Dune Sea on Tatooine; way there: local transit to Dune Sea')
            prompt = compiler_mod.compile_npc_prompt(dossier, max_chars=2600)['system_prompt']
            self.assertIn('local transit to Dune Sea', prompt)

    def test_nothing_comes_in_a_newcomers_first_moments(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tar_m03aa', level=5, settled=False)
            _tick(daemon, clock)
            _tick(daemon, clock, leads_mod.SETTLE_SEC - 5.0)
            self.assertEqual(leads_mod.book(daemon._ensure_player('Aria'))['leads'], [])
            _tick(daemon, clock, 6.0)
            (lead,) = leads_mod.book(daemon._ensure_player('Aria'))['leads']
            # Level 5 is where this character began, not something they earned out there.
            self.assertEqual(leads_mod.book(daemon._ensure_player('Aria'))['start_level'], 5)
            self.assertIn('newcomer', lead['reason'])

    def test_a_level_earned_in_play_is_a_milestone(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tar_m03aa', level=3)
            prec = daemon._ensure_player('Aria')
            leads_mod.book(prec)['start_level'] = 1
            leads_mod.consume_key(prec, 'level:3')
            host.clients[0]['guest']['level'] = 5
            prec['last_level'] = 5
            _tick(daemon, clock)
            (lead,) = leads_mod.book(daemon._ensure_player('Aria'))['leads']
            self.assertEqual(lead['key'], 'level:5')
            self.assertIn('what you have done', lead['reason'])

    def test_a_model_line_that_points_wrong_is_not_said(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tar_m03aa', level=5,
                                        router=_LiveRouter(spoken='Come find us at the cantina. Open the faction menu.'))
            daemon._ensure_player('Aria')['quests_completed'] = 1
            _tick(daemon, clock)
            (lead,) = leads_mod.book(daemon._ensure_player('Aria'))['leads']
            self.assertEqual(lead['source'], 'fallback')
            self.assertIn('menu', lead['rejected_model_line'])
            self.assertNotIn('menu', _heard(host))
            self.assertIn(lead['target']['npc_name'], _heard(host))

    def test_reputation_milestone_brings_that_faction(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tar_m03aa', level=4)
            prec = daemon._ensure_player('Aria')
            prec['quests_completed'] = 1
            leads_mod.consume_key(prec, 'level:3')
            factions_mod.apply_reputation_delta(prec, 'republic_fleet', 55)
            _tick(daemon, clock)
            (lead,) = leads_mod.book(daemon._ensure_player('Aria'))['leads']
            self.assertEqual((lead['faction_id'], lead['key']), ('republic_fleet', 'rep:republic_fleet:50'))
            self.assertIn('Republic Embassy District on Manaan', _heard(host))

    def test_following_a_lead_to_the_base_moves_it_on_and_the_leader_knows_why(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tat_m17ad', level=5)
            prec = daemon._ensure_player('Aria')
            spec = factions_mod.FACTION_BY_ID['hunters_lodge']
            lead = leads_mod.record(prec, leads_mod.recruit_lead(daemon.rng, clock[0], prec, spec, 'k1', key='level:5',
                                                                 form='call', level=5, reason='r'))
            gone = leads_mod.record(prec, leads_mod.recruit_lead(daemon.rng, clock[0], prec, spec, 'k1', key='x',
                                                                 form='call', level=5, reason='r'))
            gone['target']['npc_tag'] = 'p2legend_nobody'
            gone['faction_id'] = 'czerka_corp'
            daemon._leads_on_arrival('Aria', host.clients[0])
            self.assertEqual(lead['status'], 'arrived')
            self.assertEqual(gone['status'], 'withdrawn')
            leader = daemon.hub_legends[lead['target']['npc_tag']]
            dossier = story_mod.build_npc_ground_truth_dossier(daemon, leader, 'Aria', host.clients[0], 'I got your call.')
            self.assertIn('called them over the comlink', dossier['player']['came_because'])
            self.assertEqual(lead['status'], 'followed')
            prompt = compiler_mod.compile_npc_prompt(dossier, max_chars=2200)['system_prompt']
            self.assertIn('called them over the comlink', prompt)
            if dossier['induction_status'].get('status') == 'eligible':
                # The leader who sent for them opens with the invitation (blind run 4: Fazil only pointed at the board).
                self.assertIn('invite them to join', prompt)
            out = daemon._start_faction_induction(host.clients[0], 'hunters_lodge')
            self.assertTrue(out.get('started'), out)
            self.assertEqual(lead['status'], 'done')

    def _arrive_at_the_lodge(self, tmp, router=None):
        daemon, host, clock = _boot(Path(tmp), 'tat_m17ad', level=5, router=router)
        prec = daemon._ensure_player('Aria')
        spec = factions_mod.FACTION_BY_ID['hunters_lodge']
        lead = leads_mod.record(prec, leads_mod.recruit_lead(daemon.rng, clock[0], prec, spec, 'k1', key='level:5',
                                                             form='call', level=5, reason='r'))
        daemon._leads_on_arrival('Aria', host.clients[0])
        return daemon, host, clock, lead, daemon.hub_legends[lead['target']['npc_tag']]

    def test_the_one_a_lead_named_calls_the_player_over_once_after_they_arrive(self):
        # Blind run 5 (2026-12-11): Tessa reached the Lodge and walked past Fazil to the job board.
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock, lead, npc = self._arrive_at_the_lodge(tmp)
            self.assertEqual(lead['status'], 'arrived')
            _tick(daemon, clock, advance=5.0)
            self.assertNotIn('Over here', _heard(host))                       # not over the greeter's welcome
            _tick(daemon, clock, advance=leads_mod.WELCOME_DELAY[1])
            first = npc['name'].split(',')[0].split()[0]
            self.assertIn(f"[{lead['target']['npc_name']}] Aria! Over here: I'm", _heard(host))
            self.assertIn(first, _heard(host))
            self.assertTrue(any(c.startswith(f"coopsandbox npc_bark {npc['id']} ") and 'Aria' in c for c in host.commands))
            self.assertEqual(lead['welcome_source'], 'fallback')
            said = len(_said_to_aria(host))
            _tick(daemon, clock, advance=60.0)
            self.assertEqual(len(_said_to_aria(host)), said)                   # once

    def test_player2_words_the_call_over_and_it_must_name_both(self):
        with tempfile.TemporaryDirectory() as tmp:
            router = _LiveRouter(spoken="Aria! Fazil here, over by the trophy wall. Come, the Lodge wants you.")
            daemon, host, clock, lead, npc = self._arrive_at_the_lodge(tmp, router=router)
            _tick(daemon, clock, advance=leads_mod.WELCOME_DELAY[1] + 1.0)
            welcome = [p for p in router.packets if p.get('mode') == 'welcome']
            self.assertEqual(len(welcome), 1)
            self.assertEqual(lead['target']['npc_name'], 'Fazil the Huntmaster')
            self.assertEqual(lead['welcome_source'], 'player2')
            self.assertIn('trophy wall', _heard(host))
            line, used = leads_mod.accept_welcome('Hey you! Over here.', lead, 'Aria', 'fb')
            self.assertEqual((line, used), ('fb', False))                      # names nobody: the written line

    def test_a_lead_that_names_a_transit_that_is_not_here_is_not_used(self):
        # Blind run 5 (2026-12-11): "Take the Eastwind Transit east to the Lodge." No such transit stands there.
        lead = dict(kind='recruit', form='emissary', route='local transit to the Anchorhead Hunting Lodge',
                    contact=dict(name='Sollo'), target=dict(npc_name='Fazil the Huntmaster',
                                                            place='the Anchorhead Hunting Lodge'))
        ways = ['Local City Transit']
        said = "Tessa, Fazil the Huntmaster wants you at the Anchorhead Hunting Lodge. Take the {} east."
        self.assertEqual(leads_mod.accept_line(said.format('Eastwind Transit'), lead, 'fb', ways), ('fb', False))
        self.assertTrue(leads_mod.accept_line(said.format('Local City Transit'), lead, 'fb', ways)[1])

    def test_no_call_over_once_the_player_has_spoken_with_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock, lead, npc = self._arrive_at_the_lodge(tmp)
            story_mod.build_npc_ground_truth_dossier(daemon, npc, 'Aria', host.clients[0], 'Hello.')
            self.assertEqual(lead['status'], 'followed')
            _tick(daemon, clock, advance=leads_mod.WELCOME_DELAY[1] + 1.0)
            self.assertNotIn('Over here', _heard(host))

    def test_rank_up_brings_a_call_naming_the_quartermaster(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tar_m03aa', level=6)
            prec = daemon._ensure_player('Aria')
            prec.update(quests_completed=3, affiliations=['czerka_corp'])
            for m in leads_mod.LEVEL_MARKS_K1:
                leads_mod.consume_key(prec, f'level:{m}')
            factions_mod.apply_reputation_delta(prec, 'czerka_corp', 120)
            _tick(daemon, clock)
            (lead,) = leads_mod.book(daemon._ensure_player('Aria'))['leads']
            qm = next(n for n in factions_mod.FACTION_BY_ID['czerka_corp'].npcs if n.role == 'quartermaster')
            self.assertEqual((lead['kind'], lead['target']['npc_tag']), ('rank', qm.tag))
            self.assertIn(qm.name.split(',')[0], _heard(host))

    def test_datapad_on_a_fallen_enemy(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tar_m03aa', level=5)
            prec = daemon._ensure_player('Aria')
            daemon.rng.random = lambda: 0.0
            self.assertIsNone(daemon._leads_on_kill(dict(name='Rakghoul Pack'), host.clients))
            lead = daemon._leads_on_kill(dict(name='Sith Patrol Squad'), host.clients)
            self.assertEqual((lead['form'], lead['faction_id']), ('datapad', 'republic_fleet'))
            self.assertTrue(_said_to_aria(host)[-1].startswith('[Datapad] '))
            clock[0] += 400
            self.assertIsNone(daemon._leads_on_kill(dict(name='Sith Patrol Squad'), host.clients))  # one per 15 min
            self.assertEqual(len(leads_mod.book(prec)['leads']), 1)

    def test_comlink_lists_messages_then_bases_in_place_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host, clock = _boot(Path(tmp), 'tar_m03aa', level=5)
            daemon._ensure_player('Aria')['quests_completed'] = 1
            _tick(daemon, clock)
            sent = []
            daemon.send_remote_menu = lambda cid, spec, actions: sent.append((spec, actions)) or True
            comlink_mod.open_faction_leads_menu(daemon, 7, 'Aria', host.clients[0], page=0)
            spec, actions = sent[-1]
            self.assertEqual(spec['title'], 'MESSAGES RECEIVED')
            self.assertEqual(len(spec['rows']), len(actions))
            actions[-1]()
            spec2, _ = sent[-1]
            self.assertTrue(spec2['title'].startswith('FACTION BASES'))
            for txt in [spec['text'], spec2['text']] + spec['rows'] + spec2['rows']:
                self.assertNotRegex(txt, ZONE_ID_RE)


if __name__ == '__main__':
    unittest.main()
