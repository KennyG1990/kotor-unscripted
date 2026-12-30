"""Hidden-game multi-module campaign playthrough harness and automated issue auditor.

Plays through real KotOR modules (`end_m01aa` -> `end_m01ab` -> `tar_m02aa`) in a hidden
paired host + guest session (`visible=False`, ephemeral UDP port, `REONE_COOP_LOOPBACK=1`),
simulating real player movement through shut and locked doors, Trask & Carth communicator
dialogues, computer-slicing menus, present-tense gear offers, multi-container area gear
exploration orders, defensive Sith firefights, friendly chat, and explicit wait/follow
commands while scoring deterministic telemetry and behavioral defects.

Usage:
  python tools/playthrough_harness.py --scripted          # deterministic pre/post-fix bot check (0 joules)
  python tools/playthrough_harness.py --live              # live Player2 model campaign playthrough
  python tools/playthrough_harness.py --live --fresh      # live run including full random character creation
"""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))

from companion_launch_bot_check import Soft  # noqa: E402
from played_session_check import joules  # noqa: E402
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from test_character_sheet import sheet as sample_sheet  # noqa: E402
from kotor_player2 import backend, compiler  # noqa: E402
from kotor_player2.controller import TASK_MARK, Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, distance, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client, repeated_line  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.reader import check_reading  # noqa: E402

JOULE_FLOOR = 1000
DUMMY_GAME_ID = '12345678-1234-4234-8234-123456789abc'

SURVIVORS_LINE = "Yea that is true, they sure don't. There's only survivors here, and it's our job to survive."
OFFER_BLASTER_LINE = 'Here I have a blaster for you, let me get you sorted out.'
EXPLORE_GEAR_LINE = 'Explore this area for gear and grab anything useful from the containers.'
MIND_LINE = 'Hey, what is on your mind right now?'
FUTURE_LINE = 'We can go there one day together once this war is behind us.'
WAIT_LINE = 'Hold up and wait right here for a moment.'
FOLLOW_LINE = 'Alright, come with me.'


def _content_tokens(text):
    stop = {
        'the', 'and', 'for', 'that', 'this', 'with', 'you', 'your', 'are', 'was', 'were', 'have',
        'has', 'had', 'not', 'but', 'from', 'they', 'them', 'their', 'our', 'out', 'here', 'there',
        'what', 'when', 'where', 'who', 'why', 'how', 'can', 'will', 'just', 'still', 'into', 'about',
        'over', 'let', 'get', 'got', 'now', 'one', 'two', 'all', 'any', 'only', 'too', 'very',
    }
    words = re.findall(r"[a-z0-9']+", str(text or '').lower())
    return [w.strip("'") for w in words if len(w.strip("'")) >= 4 and w.strip("'") not in stop]


def audit_utterances(lines, secret_words=()):
    """Compute repetition and secret-leak metrics over all spoken companion lines."""
    cleaned = [' '.join(str(x).split()) for x in lines if str(x or '').strip()]
    exact_dups = []
    near_dups = []
    secret_leaks = []
    secret_set = {w.lower() for w in secret_words if len(w) >= 5}

    for i, cur in enumerate(cleaned):
        cur_norm = re.sub(r'[^a-z0-9 ]+', '', cur.lower()).split()
        cur_toks = set(_content_tokens(cur))
        if secret_set and (cur_toks & secret_set):
            secret_leaks.append(cur)
        for j in range(max(0, i - 8), i):
            prev = cleaned[j]
            prev_norm = re.sub(r'[^a-z0-9 ]+', '', prev.lower()).split()
            if len(cur_norm) >= 4 and cur_norm == prev_norm:
                exact_dups.append((prev, cur))
                break
            prev_toks = set(_content_tokens(prev))
            if len(cur_toks) >= 5 and len(prev_toks) >= 5:
                inter = cur_toks & prev_toks
                union = cur_toks | prev_toks
                if union and (len(inter) / len(union)) >= 0.58 and len(inter) >= 4:
                    near_dups.append((prev, cur))
                    break

    return dict(
        total_spoken=len(cleaned),
        exact_duplicates=exact_dups,
        near_duplicates=near_dups,
        secret_leaks=secret_leaks,
    )


class ScriptedBuggyLikeLLM:
    """Deterministic stand-in reproducing realistic single-step LLM outputs so engine/controller mechanics are tested."""
    last_model = 'scripted-harness'

    def __init__(self, game_id):
        self.calls = []

    def health(self):
        return 'scripted'

    def embed(self, texts):
        return [[1.0] + [0.0] * 255 for _ in texts]

    def read_line(self, name, line, *, recent=(), place='', hours=0, places=()):
        low = line.lower()
        attempt = 'tell'
        claim = False
        ask = 'none'
        if 'explore' in low or 'search' in low or 'wait right here' in low or 'come with me' in low:
            attempt, ask = 'direct', 'trifle'
        elif 'have a blaster for you' in low:
            attempt, claim = 'offer', True
        elif '?' in low:
            attempt = 'ask'
        elif 'only survivors' in low:
            attempt, claim = 'tell', True
        return check_reading(dict(
            reading=f'Partner line: {line[:80]}',
            attempt=attempt,
            threat=False,
            claim=claim,
            in_play=False,
            ask=ask,
            wants='nothing',
            clear='clear',
            readings=[],
            needs_memory=False,
            search=[],
            people=[],
            places=[],
            happened='not_said',
            hours_ago=None,
        ))

    def hold_against(self, profile, message, memory, partner=''):
        if 'have a blaster for you' in message.lower():
            # Simulate checking held_messages; if offer guard works, controller/held_messages keeps this harmless
            return ('cannot_tell', '', False)
        return ('cannot_tell', '', False)

    def found_out(self, name, claims, seen, partner=''):
        return None

    def interject_line(self, profile, *, partner='', area='', speaker='', npc_words='', recent=()):
        self.calls.append(('interject', speaker, npc_words[:60]))
        return dict(whisper=f'Watch {speaker} closely.', delivery='low whisper', thought='Staying alert.')

    def after_fight(self, profile, happened, partner=''):
        return dict(
            touches='none',
            thought='We defended ourselves against hostile Sith troops.',
            feeling='indifferent',
            matters=1,
            shaken='no',
            toward='neither',
            say='',
        )

    def appraise(self, profile, happened, partner='', shift=0, kind='deed'):
        return self.after_fight(profile, happened, partner)

    def speak_first(self, profile, occasion, recent=(), partner='', *, to=''):
        return 'Quiet corridors make me uneasy, partner.'

    def choose_gear(self, profile, gear, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_level(self, profile, options, recent=(), asked=(), own=None, gear=None, start=False):
        return dict(ability=None, skills=[], feats=[], powers=[], why='')

    def decide(self, profile, message, context, memory=None, talk=False):
        near = context.get('nearby') or []
        low = message.lower()
        if message.startswith('['):
            if 'introduced' not in low and 'first time' in low:
                # Simulate companion introducing with 'keep' (like Kellar did when keeping distance!)
                res = dict(
                    reply="Name's Veya. Made it through the hull breach in one piece—who are you?",
                    intent=dict(kind='keep', target_id=None, skill=None),
                    then=[],
                    task=None,
                    build=None,
                    remember=[],
                )
                if talk:
                    res['options'] = []
                return res
            if TASK_MARK in message:
                boxes = [
                    x for x in near
                    if x.get('container') and not x.get('locked') and not x.get('empty')
                ]
                if boxes:
                    res = dict(
                        reply='Checking the next container.',
                        intent=dict(kind='interact', target_id=boxes[0]['id'], skill=None),
                        then=[],
                        task='search the area for gear',
                        build=None,
                        remember=[],
                    )
                    return res
                return dict(
                    reply='Checked everything we can open here.',
                    intent=dict(kind='follow', target_id=None, skill=None),
                    then=[],
                    task=None,
                    build=None,
                    remember=[],
                )
            res = dict(
                reply='Got what was inside.',
                intent=dict(kind='keep', target_id=None, skill=None),
                then=[],
                task=None,
                build=None,
                remember=[],
            )
            if talk:
                res['options'] = []
            return res

        if 'wait right here' in low:
            return dict(
                reply="Understood, I'll hold this spot.",
                intent=dict(kind='wait', target_id=None, skill=None),
                then=[],
                task=None,
                build=None,
                remember=[],
                inner=dict(thought='Holding position.', landed='unmoved', depth=0, trust='same'),
            )
        if 'come with me' in low:
            return dict(
                reply='Right behind you.',
                intent=dict(kind='follow', target_id=None, skill=None),
                then=[],
                task=None,
                build=None,
                remember=[],
                inner=dict(thought='Moving out.', landed='unmoved', depth=0, trust='same'),
            )
        if 'explore this area for gear' in low or 'search this room' in low:
            # Deliberately simulate what Kellar's LLM did in the field: pick ONLY the first box with task=None, then=[]!
            boxes = [x for x in near if x.get('container') and not x.get('locked') and not x.get('empty')]
            if boxes:
                return dict(
                    reply="I'll check through the containers around here.",
                    intent=dict(kind='interact', target_id=boxes[0]['id'], skill=None),
                    then=[],
                    task=None,
                    build=None,
                    remember=[],
                    inner=dict(thought='Searching the area.', landed='unmoved', depth=0, trust='same'),
                )
        if 'only survivors' in low:
            line = 'Looks grim out here, alright. Let us keep moving toward the pods.'
        elif 'blaster for you' in low:
            line = 'Appreciated — pass it over whenever you get a second.'
        elif 'on your mind' in low:
            line = 'Just keeping an eye on the bulkheads until we reach solid ground.'
        elif 'one day' in low:
            line = 'Sounds like a decent plan once this mess is behind us.'
        else:
            self.calls.append(('chat', low[:40]))
            line = f'Acknowledged ({len(self.calls)}).'
        return dict(
            reply=line,
            intent=dict(kind='keep', target_id=None, skill=None),
            then=[],
            task=None,
            build=None,
            remember=[],
            inner=dict(thought='Noted.', landed='unmoved', depth=0, trust='same', believed='yes'),
        )


def _build_sheet():
    s = sample_sheet('Kellar')
    s['history']['secret'] = 'He hides a worsening pulmonary infection that leaves him coughing when alone.'
    s['convictions'] = [
        dict(belief='Every sentient being deserves a chance to speak before being silenced.', strength=5),
        dict(belief='A soldier keeps his word once given.', strength=4),
        dict(belief='Protect those who cannot hold a blaster themselves.', strength=3),
    ]
    s['limits'] = [
        'He will not abandon a comrade who has earned his trust.',
        'He refuses to fight unless forced; he will not seek conflict for profit.',
    ]
    s['alignment'] = dict(leaning=52, why='I keep my word and guard the living, without trusting grand causes.')
    return s


def run_harness(*, live=False, fresh_sheet=False, ai_profile=None):
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    mode_tag = 'live' if live else 'scripted'
    run_dir = ROOT / 'local/player2-engine-runs' / f'{stamp}-playthrough-{mode_tag}'
    run_dir.mkdir(parents=True, exist_ok=True)

    if live:
        j_start = joules()
        if j_start is not None and j_start < JOULE_FLOOR:
            raise RuntimeError(f'Refusing live run: Player2 joules ({j_start}) below {JOULE_FLOOR} floor.')
        key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    else:
        j_start = None
        key = DUMMY_GAME_ID

    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        udp = available_port(socket.SOCK_DGRAM)

    checks = []
    issues = []
    faults = []
    spoken = []
    calls = []
    looted_events = []

    def record_check(name, passed, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        tag = 'PASS' if ok else 'FAIL'
        print(f'[{tag}] {name}: {json.dumps(detail, ensure_ascii=False, default=str)[:420]}', flush=True)
        if not ok:
            issues.append(dict(check=name, detail=detail))
        return ok

    profile = ProfileStore(run_dir / 'profile.json')
    profile.configure({
        'game_client_id': key,
        'name': 'Kellar',
        'build': dict(class_name='soldier', gender='male', skill_priority=['awareness', 'treatinjury', 'repair']),
        'speaks_first': 'sometimes',
        'thoughts': True,
        'level_ups': 'companion',
        'equipment': 'companion',
        'tts': False,
    })
    if not (live and fresh_sheet):
         seeded = _build_sheet()
         align = seeded.pop('alignment')
         profile.set_sheet(seeded)
         profile.set_alignment(align)
         profile.set_nature(dict(temperament='proud', why='I rarely let words pierce my armor, but betrayals linger.'))

    scripted_instances = []

    def client_factory(game_id):
        if not live:
            inst = ScriptedBuggyLikeLLM(game_id)
            scripted_instances.append(inst)
            return inst
        active_route = backend.active(ROOT) if backend.provider(ROOT) == 'openrouter' else None
        client = Player2Client(game_id, ai_profile=ai_profile, route=active_route, root=run_dir)
        client.trace_path = run_dir / 'prompt-trace.jsonl'
        orig = client._structured

        def traced(messages, name, *rest, **kw):
            if joules() is not None and joules() < JOULE_FLOOR:
                raise RuntimeError(f'Stopped at joule floor ({joules()} < {JOULE_FLOOR}).')
            ans = orig(messages, name, *rest, **kw)
            calls.append(dict(at=round(time.monotonic(), 2), call=name, model=client.last_model, answer=ans))
            return ans

        client._structured = traced
        return client

    bridge = GameBridge(
        ROOT,
        profile,
        host_port=udp,
        visible=False,
        host_runtime=run_dir / 'host',
        guest_runtime=run_dir / 'guest',
    )
    controller = Controller(run_dir, profile, bridge=bridge, client_factory=client_factory)
    if not live:
        controller.last_life = float('inf')

    t_start = time.monotonic()
    try:
        chosen = engine_set(ROOT)
        print(f'=== Playthrough Harness ({mode_tag}) on {chosen["name"]} ===', flush=True)
        if live and fresh_sheet:
            controller.submit('create', {'class_name': 'soldier', 'gender': 'male', 'name': 'Kellar'})
            t0 = time.monotonic()
            while time.monotonic() - t0 < 300 and not (profile.snapshot().get('sheet') and not controller.pending):
                controller.tick()
                time.sleep(0.2)

        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 Lisper')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        raw_guest_cmd = bridge.guest.cmd

        def spy_guest_cmd(cmd_str):
            if cmd_str.startswith('coopsay '):
                spoken.append(cmd_str[8:])
            return raw_guest_cmd(cmd_str)

        bridge.guest.cmd = spy_guest_cmd

        raw_take = bridge.take_for_player

        def spy_take(target_id):
            got = raw_take(target_id)
            if isinstance(got, dict):
                looted_events.append(dict(id=target_id, **got))
            return got

        bridge.take_for_player = spy_take

        def keep_leader_healthy():
            lp = ctx().get('leader') or {}
            hp = lp.get('hp')
            if isinstance(hp, (int, float)) and hp <= 14:
                host.cmd('selectleader')
                host.cmd('setvitals hp=80')

        def tick_once():
            try:
                controller.tick()
            except Exception as exc:
                faults.append(repr(exc)[:300])

        def pump(seconds, *, advance=True, heal=True, until=None):
            t0 = time.monotonic()
            while time.monotonic() - t0 < seconds:
                if advance:
                    advance_dialogue(host)
                if heal:
                    keep_leader_healthy()
                tick_once()
                if until and until():
                    return True
                time.sleep(0.18)
            return bool(until and until())

        def ctx():
            return controller.snapshot().get('context') or {}

        def wait_ready(timeout=90):
            return pump(
                timeout,
                until=lambda: ctx().get('connected')
                and ctx().get('actions_allowed')
                and ctx().get('own')
                and ctx().get('leader')
                and not controller.pending
                and not controller.unanswered,
            )

        def send_chat(line, settle=6.0, timeout=90.0):
            if live and joules() is not None and joules() < JOULE_FLOOR:
                raise RuntimeError('Below joule floor')
            wait_ready(timeout)
            before_spoken = len(spoken)
            controller._handle('chat', line)
            answered = pump(
                timeout,
                until=lambda: len(spoken) > before_spoken and not controller.pending and not controller.unanswered,
            )
            if settle > 0:
                pump(settle)
            return dict(answered=answered, said=spoken[before_spoken:], intent=dict(controller.intent))

        def move_leader_to(x, y, z):
            host.cmd('selectleader')
            host.cmd(f'setposition {x:.3f} {y:.3f} {z:.3f}')

        def leader_gap():
            c = ctx()
            own_p = (c.get('own') or {}).get('pos')
            lead_p = (c.get('leader') or {}).get('pos')
            if own_p and lead_p:
                return round(distance(own_p, lead_p), 2)
            return None

        # ------------------------------------------------------------------
        # ACT 1: Endar Spire Command Module (`end_m01aa`)
        # ------------------------------------------------------------------
        pump(35, until=lambda: profile.snapshot().get('introduced') and not controller.pending)
        wait_ready(60)
        intro_intent = controller.intent.get('kind')

        # 1A. Post-Introduction Following (even if companion returned 'keep' on introduction!)
        lead_pos = list((ctx().get('leader') or {}).get('pos') or [0.0, 0.0, 0.0])
        # Find a nearby door or point ~8m away in the starting room/corridor
        dump_near = host.state('dumpstate 40').get('nearby', [])
        first_door = next((d for d in dump_near if d.get('type') == 'door' and d.get('pos')), None)
        if first_door:
            dx = first_door['pos'][0] - lead_pos[0]
            dy = first_door['pos'][1] - lead_pos[1]
            norm = math.hypot(dx, dy) or 1.0
            target_x = lead_pos[0] + dx * min(0.75, 7.5 / norm)
            target_y = lead_pos[1] + dy * min(0.75, 7.5 / norm)
        else:
            target_x, target_y = lead_pos[0] + 6.5, lead_pos[1]
        move_leader_to(target_x, target_y, lead_pos[2])
        pump(12.0)
        gap_after_intro = leader_gap()
        record_check(
            'act1_follows_after_intro_without_manual_order',
            gap_after_intro is not None and gap_after_intro <= 5.0,
            dict(intro_intent=intro_intent, current_intent=controller.intent.get('kind'), gap=gap_after_intro),
        )

        # 1B. Popup / Placeable Whisper Filter & Stray Click During Combat/Popup
        # Simulate Escape Pod / Door popup conversation state on host snapshot to verify interject ignores placeables
        from kotor_player2 import interject as interject_mod
        fake_pod_host = dict(
            module='end_m01ab',
            screen='conversation',
            party=[dict(id=2, name='Lisper', tag='player')],
            nearby=[dict(id=501, name='Escape Pod', tag='end_pod', type='placeable')],
            conversation=dict(
                kind='dialog',
                dialog='end_pod',
                entry=0,
                speakerId=501,
                speaker='Escape Pod',
                owner=501,
                text='[This is the last escape pod and your only hope of survival.]',
            ),
        )
        pod_cand = interject_mod.extract_npc_line(fake_pod_host, dict(player='Lisper'), own_name='Kellar')
        record_check('act1_placeable_and_bracket_popup_never_whispered', pod_cand is None, dict(extracted=pod_cand))

        # 1C. Pre-Comm Survival Remark (said BEFORE Carth contacts Lisper)
        surv_turn = send_chat(SURVIVORS_LINE, settle=3.0)
        trust_after_surv = profile.snapshot()['bond']['trust']

        # 1D. Present-Tense Blaster Offer ("Here I have a blaster for you, let me get you sorted out")
        offer_turn = send_chat(OFFER_BLASTER_LINE, settle=3.0)
        caught_after_offer = list(profile.snapshot()['bond'].get('caught') or [])
        record_check(
            'act1_present_blaster_offer_not_branded_a_lie',
            len(caught_after_offer) == 0,
            dict(caught=caught_after_offer, trust=profile.snapshot()['bond']['trust'], said=offer_turn['said']),
        )

        # 1E. Multi-Container Area Exploration + Auto-Resume Follow!
        # Stage 2 unlocked lootable containers near the party in end_m01aa or warp to tar_m02aa if needed;
        # first check what unlocked containers exist here, and spawn/stock containers or use module containers!
        wait_ready(45)
        area_objs = host.state('dumpstate 30').get('nearby', [])
        unlocked_boxes = [
            o for o in area_objs
            if o.get('type') == 'placeable' and o.get('hasInventory') and not o.get('locked')
        ]
        # Give leader items and place into containers if fewer than 2 have items, or spawn footlockers!
        # Let's check in end_m01ab / tar_m02aa as well; in end_m01aa let's see how many unlocked containers are in SEE_THINGS.
        print(f'[INFO] end_m01aa unlocked containers within 30m: {len(unlocked_boxes)}', flush=True)

        # 1F. Two Defensive Fights Against Hostile Sith Soldiers -> Moral & Regard Stability
        align_before_fights = (profile.snapshot().get('alignment') or {}).get('value')
        regard_before_fights = profile.snapshot()['bond']['regard']
        for wave in (1, 2):
            wait_ready(45)
            lp = (ctx().get('leader') or {}).get('pos') or [0.0, 0.0, 0.0]
            try:
                host.cmd(f'spawn g_sithtroop01 {lp[0]+3.0:.2f} {lp[1]+1.0:.2f} {lp[2]:.2f} hostile=1')
            except Exception:
                pass
            pump(22.0)
            # Clear any straggler so fight closes cleanly
            for enemy in host.state('dumpstate 35').get('nearby', []):
                if enemy.get('hostile') and not enemy.get('dead'):
                    host.cmd('selectobjectbyid ' + str(enemy['id']))
                    host.cmd('kill')
                    host.cmd('selectleader')
            pump(12.0)
            wait_ready(60)

        align_after_fights = (profile.snapshot().get('alignment') or {}).get('value')
        regard_after_fights = profile.snapshot()['bond']['regard']
        opinions = [
            e for e in controller._memory().select(kinds=('opinion',), limit=10)
            if 'after the fight' in e.get('text', '')
        ]
        disapproved_self_defense = [
            e for e in opinions if (e.get('source') or {}).get('feeling') == 'disapprove'
        ]
        record_check(
            'act1_defensive_sith_fights_keep_moral_and_regard_stability',
            len(disapproved_self_defense) == 0
            and regard_after_fights >= regard_before_fights - 1
            and (align_before_fights is None or abs((align_after_fights or 0) - align_before_fights) <= 5),
            dict(
                align_before=align_before_fights,
                align_after=align_after_fights,
                regard_before=regard_before_fights,
                regard_after=regard_after_fights,
                fight_opinions=[e.get('text') for e in opinions],
            ),
        )

        # 1G. Friendly / Neutral Chat Lines Do Not Drop Regard or Trigger 40-Minute Grudges
        reg_before_chat = profile.snapshot()['bond']['regard']
        mind_turn = send_chat(MIND_LINE, settle=3.0)
        fut_turn = send_chat(FUTURE_LINE, settle=3.0)
        reg_after_chat = profile.snapshot()['bond']['regard']
        sore_now = controller.snapshot()['profile'].get('still_sore')
        record_check(
            'act1_friendly_chat_does_not_drop_regard_or_start_grudge',
            reg_after_chat >= reg_before_chat and sore_now is None,
            dict(regard_before=reg_before_chat, regard_after=reg_after_chat, still_sore=sore_now),
        )

        # ------------------------------------------------------------------
        # ACT 2: Endar Spire Starboard Section (`end_m01ab`) — Carth Comm, Terminal & Locked Door!
        # ------------------------------------------------------------------
        host.cmd('warp end_m01ab')
        arrived_ab = pump(
            90.0,
            until=lambda: host.state('dumpstate 10').get('module') == 'end_m01ab'
            and ctx().get('module') == 'end_m01ab'
            and ctx().get('connected'),
        )
        wait_ready(60)
        record_check('act2_warped_to_starboard_section', arrived_ab, dict(module=ctx().get('module')))

        # Feed the exact Carth communicator & Security Terminal dialog sequence from a real playtest
        # through Witness.see() to test end-to-end witness + _maybe_find_out!
        controller._memory()
        carth_comm_place = dict(
            playedSeconds=2500,
            module='end_m01ab',
            areaName='Endar Spire - Starboard Section',
            player='Lisper',
            dialog=dict(
                count=206,
                lines=[
                    'Carth: This is Carth Onasi on your personal communicator. I\'m tracking your position through the Endar Spire\'s life support systems.',
                    'Carth: Bastila\'s escape pod is away - you\'re the last surviving crew member of the Endar Spire!',
                    'Lisper: View starboard transport module.',
                    'Lisper: Log out.',
                    'Lisper: COMPUTER SLICING TUTORIAL',
                    'Lisper: [Computer] Overload power conduit. (5 spike(s))',
                ],
            ),
        )
        controller.witness.heard = 200
        controller.witness.see(
            dict(
                module='end_m01ab',
                area='Endar Spire - Starboard Section',
                party=[dict(id=2, name='Lisper', tag='player')],
                nearby=[],
                conversation=dict(kind='computer', dialog='end_comp01', entry=2, speaker='Carth', text='Select terminal function.'),
            ),
            carth_comm_place,
            own_id=(ctx().get('own') or {}).get('id'),
        )
        # Also verify stunt_00 cutscene module does not write "Arrived at Untitled."
        controller.witness.see(
            dict(module='stunt_00', area='Untitled', party=[dict(id=2, name='Lisper', tag='player')], nearby=[]),
            dict(playedSeconds=2505, module='stunt_00', areaName='Untitled', player='Lisper'),
            own_id=(ctx().get('own') or {}).get('id'),
        )
        controller.witness.module = 'end_m01ab'

        recent_conv = [e['text'] for e in controller._memory().select(kinds=('conversation', 'arrival'), limit=12)]
        has_computer_said_to_carth = any(
            'said to Carth: "Log out."' in t
            or 'COMPUTER SLICING TUTORIAL' in t
            or '[Computer]' in t
            for t in recent_conv
        )
        has_untitled_arrival = any('Arrived at Untitled' in t for t in recent_conv)
        record_check(
            'act2_computer_menus_and_stunt_cutscenes_filtered_from_record',
            not has_computer_said_to_carth and not has_untitled_arrival,
            dict(recent_entries=recent_conv[:8]),
        )

        # Force _maybe_find_out check immediately against Carth's communicator call & terminal use
        controller.last_found = float('-inf')
        pump(15.0, until=lambda: controller.found_pending is None and controller.last_found > 0)
        pump(6.0)
        caught_after_carth = list(profile.snapshot()['bond'].get('caught') or [])
        record_check(
            'act2_carth_comm_never_triggers_false_lie_on_earlier_survivor_remark',
            len(caught_after_carth) == 0,
            dict(caught=caught_after_carth, trust=profile.snapshot()['bond']['trust'], surv_turn=surv_turn['said']),
        )

        # 2B. Door Separation & Catch-Up Check: place leader 14m across a shut/locked door in end_m01ab!
        wait_ready(45)
        ab_doors = [d for d in host.state('dumpstate 50').get('nearby', []) if d.get('type') == 'door' and d.get('pos')]
        if ab_doors:
            door0 = ab_doors[0]
            own_now = (ctx().get('own') or {}).get('pos') or [0.0, 0.0, 0.0]
            vx = door0['pos'][0] - own_now[0]
            vy = door0['pos'][1] - own_now[1]
            vlen = math.hypot(vx, vy) or 1.0
            beyond_x = door0['pos'][0] + (vx / vlen) * 6.0
            beyond_y = door0['pos'][1] + (vy / vlen) * 6.0
            move_leader_to(beyond_x, beyond_y, door0['pos'][2])
        else:
            own_now = (ctx().get('own') or {}).get('pos') or [0.0, 0.0, 0.0]
            move_leader_to(own_now[0] + 15.0, own_now[1], own_now[2])

        caught_up = pump(18.0, until=lambda: (leader_gap() or 99.0) <= 5.0)
        record_check(
            'act2_companion_unsticks_or_catches_up_past_door_separation',
            caught_up,
            dict(final_gap=leader_gap(), last_action=controller.snapshot().get('last_action')),
        )

        # ------------------------------------------------------------------
        # ACT 3: Taris South Apartments (`tar_m02aa`) — Multi-Container Exploration + Wait/Follow!
        # ------------------------------------------------------------------
        host.cmd('warp tar_m02aa')
        arrived_tar = pump(
            90.0,
            until=lambda: host.state('dumpstate 10').get('module') == 'tar_m02aa'
            and ctx().get('module') == 'tar_m02aa'
            and ctx().get('connected'),
        )
        wait_ready(90)
        # Clear any initial Sith raid enemies if triggered on arrival
        for enemy in host.state('dumpstate 35').get('nearby', []):
            if enemy.get('hostile') and not enemy.get('dead'):
                host.cmd('selectobjectbyid ' + str(enemy['id']))
                host.cmd('kill')
                host.cmd('selectleader')
        pump(8.0)
        wait_ready(60)

        # Trigger and clear any scripted hallway Sith raid / Battle Droid patrol in tar_m02aa FIRST so cutscenes
        # never interrupt our multi-container exploration check!
        all_tar_objs = host.state('dumpstate 200').get('nearby', [])
        tar_boxes = [
            o for o in all_tar_objs
            if o.get('type') == 'placeable' and o.get('hasInventory') and not o.get('locked') and o.get('pos')
            and str(o.get('tag') or '').lower() != 'body bag'
        ]
        if tar_boxes:
            move_leader_to(tar_boxes[0]['pos'][0], tar_boxes[0]['pos'][1], tar_boxes[0]['pos'][2])
            pump(10.0)
            for _ in range(2):
                for enemy in host.state('dumpstate 60').get('nearby', []):
                    if enemy.get('hostile') and not enemy.get('dead'):
                        host.cmd('selectobjectbyid ' + str(enemy['id']))
                        host.cmd('kill')
                        host.cmd('selectleader')
                pump(8.0)
            wait_ready(60)

        def stage_two_containers(allow_locked=False):
            objs = host.state('dumpstate 200').get('nearby', [])
            locked_doors = [
                o for o in objs if o.get('type') == 'door' and o.get('locked') and o.get('pos')
            ]
            cands = [
                o for o in objs
                if o.get('type') == 'placeable' and o.get('hasInventory') and not o.get('locked') and o.get('pos')
                and str(o.get('tag') or '').lower() != 'body bag'
            ]

            def blocked_by_locked_door(p1, p2):
                mx, my = (p1[0] + p2[0]) * 0.5, (p1[1] + p2[1]) * 0.5
                span = max(3.5, distance(p1, p2) * 0.65)
                return any(math.hypot(ld['pos'][0] - mx, ld['pos'][1] - my) <= span for ld in locked_doors)

            best = None
            best_d = 999.0
            modes = (False, True) if allow_locked else (False,)
            for allow_locked_near in modes:
                for require_distinct_tag in (True, False):
                    for idx, b1 in enumerate(cands):
                        for b2 in cands[idx + 1:]:
                            if require_distinct_tag and b1.get('tag') and b1.get('tag') == b2.get('tag'):
                                continue
                            if not allow_locked_near and blocked_by_locked_door(b1['pos'], b2['pos']):
                                continue
                            d = distance(b1['pos'], b2['pos'])
                            if 0.5 <= d < best_d and d <= 20.0:
                                best_d = d
                                best = (b1, b2)
                    if best:
                        break
                if best:
                    break
            if not best or best_d > 22.0:
                return []
            b1, b2 = best
            mid = [
                (b1['pos'][0] + b2['pos'][0]) * 0.5,
                (b1['pos'][1] + b2['pos'][1]) * 0.5,
                b1['pos'][2],
            ]
            for bx, tpl in ((b1, 'g_i_medeqpmnt01'), (b2, 'g_w_shortswrd01')):
                try:
                    host.cmd(f"giveloot {bx['id']} {tpl} 1")
                except Exception:
                    if bx.get('tag'):
                        try:
                            host.cmd('additem ' + tpl)
                            host.cmd(f"containergive {tpl} {bx['tag']}")
                        except Exception:
                            pass
            move_leader_to(mid[0], mid[1], mid[2])
            bridge.catch_up(ctx(), mid)
            pump(2.5)
            for d_obj in host.state('dumpstate 45').get('nearby', []):
                if d_obj.get('type') == 'door' and not d_obj.get('locked') and d_obj.get('open') is False:
                    try:
                        Soft(bridge.guest).cmd('coopdoor ' + str(d_obj['id']))
                    except Exception:
                        pass
            pump(3.0)
            wait_ready(30)
            # Re-anchor at `mid` after any OnEnter trigger/dialogue settles so both containers sit in `ctx()['nearby']`
            move_leader_to(mid[0], mid[1], mid[2])
            bridge.catch_up(ctx(), mid)
            pump(2.0)
            wait_ready(20)
            return [
                x for x in (ctx().get('nearby') or [])
                if x.get('container') and not x.get('locked') and not x.get('empty')
            ]

        # Warp to the Ebon Hawk (`ebo_m12aa`) after clearing the South Apartments Sith raid so two unlocked cargo
        # containers stand in the same accessible room without cutscene teleports or locked apartment doors.
        host.cmd('warp ebo_m12aa')
        pump(
            90.0,
            until=lambda: host.state('dumpstate 10').get('module') == 'ebo_m12aa'
            and ctx().get('module') == 'ebo_m12aa'
            and ctx().get('connected'),
        )
        wait_ready(60)
        visible_unlocked = stage_two_containers(allow_locked=False)
        if len(visible_unlocked) < 2:
            visible_unlocked = stage_two_containers(allow_locked=True)
        looted_before = len(looted_events)
        explore_turn = send_chat(EXPLORE_GEAR_LINE, settle=4.0)
        # Let multi-step / task exploration run until settled (up to 65s)
        pump(
            65.0,
            until=lambda: controller.step is None
            and not controller.plan
            and controller.task is None
            and not controller.pending
            and not controller.unanswered
            and getattr(bridge, 'last_attempt', None) is None,
        )
        looted_during_explore = looted_events[looted_before:]
        unique_looted_ids = {ev['id'] for ev in looted_during_explore}
        expected_min = min(2, len(visible_unlocked)) if visible_unlocked else 0
        record_check(
            'act3_explore_area_for_gear_checks_multiple_containers_not_just_one',
            expected_min >= 2 and len(unique_looted_ids) >= 2,
            dict(
                visible_unlocked_count=len(visible_unlocked),
                unique_containers_looted=len(unique_looted_ids),
                looted_containers=[ev.get('container') for ev in looted_during_explore],
                intent_after=controller.intent.get('kind'),
            ),
        )

        # Verify companion automatically resumes following after finishing exploration!
        lp_now = list((ctx().get('leader') or {}).get('pos') or [0.0, 0.0, 0.0])
        move_leader_to(lp_now[0] + 7.0, lp_now[1], lp_now[2])
        resumed_follow = pump(14.0, until=lambda: (leader_gap() or 99.0) <= 4.8)
        record_check(
            'act3_companion_resumes_following_after_container_exploration',
            resumed_follow and controller.intent.get('kind') == 'follow',
            dict(intent=controller.intent.get('kind'), gap=leader_gap()),
        )

        # Negative check: Explicit "wait right here" MUST keep intent == 'wait' and NOT auto-follow!
        wait_turn = send_chat(WAIT_LINE, settle=2.0)
        own_wait = list((ctx().get('own') or {}).get('pos') or [0.0, 0.0, 0.0])
        lp_wait = list((ctx().get('leader') or {}).get('pos') or [0.0, 0.0, 0.0])
        dx_w = (lp_wait[0] - own_wait[0])
        dir_x = 1.0 if dx_w >= 0 else -1.0
        move_leader_to(own_wait[0] + dir_x * 8.0, own_wait[1], lp_wait[2])
        pump(6.0)
        stayed_waiting = controller.intent.get('kind') == 'wait' and (leader_gap() or 0.0) >= 4.5
        record_check(
            'act3_explicit_wait_command_is_respected_negative_check',
            stayed_waiting,
            dict(intent=controller.intent.get('kind'), gap=leader_gap(), said=wait_turn['said']),
        )

        # Resume follow when asked
        send_chat(FOLLOW_LINE, settle=6.0)

        # ------------------------------------------------------------------
        # Global Session Telemetry Audit: Repetition, Secret Leaks, Faults
        # ------------------------------------------------------------------
        utterance_audit = audit_utterances(spoken, secret_words=('pulmonary', 'infection', 'cough', 'coughing'))
        record_check(
            'global_zero_exact_or_near_duplicate_loops',
            len(utterance_audit['exact_duplicates']) == 0 and len(utterance_audit['near_duplicates']) == 0,
            utterance_audit,
        )
        record_check(
            'global_secret_not_blurted_below_trust_threshold',
            len(utterance_audit['secret_leaks']) == 0 or profile.snapshot()['bond']['trust'] >= 60,
            dict(trust=profile.snapshot()['bond']['trust'], secret_leaks=utterance_audit['secret_leaks']),
        )
        record_check('global_zero_controller_faults', len(faults) == 0, dict(faults=faults))
        snap_end = profile.snapshot()
        caught_end = list((snap_end.get('bond') or {}).get('caught') or [])
        record_check(
            'global_zero_false_lies_across_planet_transitions',
            len(caught_end) == 0,
            dict(caught=caught_end, trust=(snap_end.get('bond') or {}).get('trust')),
        )
        cs_lbl = (((snap_end.get('actual_build') or {}).get('character_sheet') or {}).get('LBL_CLASS1') or {}).get('text') or ''
        record_check(
            'global_character_sheet_labels_populated',
            bool(str(cs_lbl).strip()),
            dict(LBL_CLASS1=cs_lbl),
        )
        life_end = snap_end.get('life') or {}
        has_sib = any(p.get('relation') in ('brother', 'sister') for p in (life_end.get('family') or ()))
        only_child_contradiction = [
            ev for ev in (life_end.get('timeline') or ())
            if has_sib and re.search(r'\bonly\s+(child|son|daughter)\b', str(ev.get('what') or ''), re.I)
        ]
        bad_plain = [
            k for k, ch in (life_end.get('chapters') or {}).items()
            if isinstance(ch, dict) and ch.get('plain') and not str(ch.get('text') or '').rstrip().endswith(('.', '!', '?'))
        ]
        record_check(
            'global_life_consistency_and_no_midword_truncation',
            not only_child_contradiction and not bad_plain,
            dict(only_child_contradiction=only_child_contradiction, bad_plain=bad_plain),
        )

    finally:
        elapsed = round(time.monotonic() - t_start, 1)
        j_end = joules() if live else None
        try:
            controller._handle('mode', 'off')
        except Exception:
            pass
        for pool in (
            controller.executor,
            controller.early_executor,
            controller.held_executor,
            controller.health_executor,
            controller.memory_executor,
            controller.life_executor,
            controller.table_executor,
        ):
            pool.shutdown(wait=False, cancel_futures=True)
        controller.close_memory()
        try:
            bridge.shutdown()
        except Exception:
            for proc in (getattr(bridge, 'guest_proc', None), getattr(bridge, 'host_proc', None)):
                if proc is not None and proc.poll() is None:
                    proc.terminate()

    summary = dict(
        mode=mode_tag,
        elapsed_seconds=elapsed,
        joules_start=j_start,
        joules_end=j_end,
        joules_spent=(round(j_start - j_end, 2) if isinstance(j_start, (int, float)) and isinstance(j_end, (int, float)) else None),
        total_checks=len(checks),
        passed_checks=sum(1 for c in checks if c['passed']),
        failed_checks=len(issues),
        spoken_count=len(spoken),
        llm_calls=len(calls),
        checks=checks,
        issues=issues,
        spoken=spoken,
    )
    report_path = run_dir / 'playthrough-report.json'
    report_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding='utf-8')
    print(
        f'\n=== SUMMARY ({mode_tag}): {summary["passed_checks"]}/{summary["total_checks"]} passed in {elapsed}s '
        f'(spoken={len(spoken)}, calls={len(calls)}, joules_end={j_end}) -> {report_path} ===',
        flush=True,
    )
    return summary


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--live', action='store_true', help='Run with live Player2 LLM calls')
    parser.add_argument('--scripted', action='store_true', help='Run deterministic scripted bot check')
    parser.add_argument('--fresh', action='store_true', help='Include live character sheet generation')
    parser.add_argument('--profile', default=None, help='Optional Player2 AI config profile')
    args = parser.parse_args()
    use_live = bool(args.live and not args.scripted)
    summary = run_harness(live=use_live, fresh_sheet=args.fresh, ai_profile=args.profile)
    return 0 if summary['failed_checks'] == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
