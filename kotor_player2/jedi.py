"""KotOR II-style hidden Force-sensitivity discovery, 3-tier autobiography awakening, practical trials & Jedi class choice (F7 / F14).

Rules (Decision #8, 2026-11-24):
  - ~28% hidden roll at character creation (`life.SENSITIVE_ODDS = 0.28`), persisted privately and NEVER exposed in
    `controller.snapshot()` or any model prompt.
  - Asking cold never yields "yes": the companion does not know whether they are Force-sensitive.
  - Probing their instincts, close calls, or uncanny memories across separate conversations (`progress: 0..6`, paced so
    it cannot be spammed in a single conversation) gradually unlocks 3 Force-touched autobiography tiers (`33%`, `67%`,
    `100%`) tied to `life.py`'s hidden sign chapters. For non-sensitive companions (~72%), probing caps out honestly
    after 2 conversations (`status='ordinary'`), settling as ordinary skill and luck.
  - At `100%` (`6/6`, `status='ready_for_trial'`) once the player walks a Jedi path, the player chooses a practical
    awakening trial on the conversation screen:
      (A) Push them in a live sparring bout (`coopduel`) until instinct takes over, OR
      (B) Guide them step-by-step into feeling the Force.
  - Awakening runs `coopawaken` + Force VFX immediately (before level-up), granting `FeatType::ForceSensitive` (116),
    40+ starter Force Points, and an alignment-colored first Force power (`Force Push` for Light/Balanced >= 40,
    `Shock` or `Wound` for Dark < 40).
  - Once awakened (`status='unlocked'`), the player can pick their Jedi class (Guardian / Sentinel / Consular) in
    conversation or leave it to the companion's own opinion at their next level-up.
"""
import random

from .build import modifier

JEDI_GUARDIAN = 3
JEDI_CONSULAR = 4
JEDI_SENTINEL = 5
JEDI_BASE_CLASSES = {
    JEDI_GUARDIAN: ('Jedi Guardian', 'front-line lightsaber combat, leaping into fights and standing between allies and harm'),
    JEDI_CONSULAR: ('Jedi Consular', 'deeper command of the Force, mending, warding and bending the fight through will and wisdom'),
    JEDI_SENTINEL: ('Jedi Sentinel', 'balance of blade, practical skills and steady focus, relying on neither brute force nor mysticism alone'),
}
PLAYER_FORCE_CLASS_IDS = frozenset({3, 4, 5, 11, 12, 13, 14, 15, 16})

#KotOR 1 spells.2da IDs & visualeffects.2da row labels verified against test-install/data/2da.bif
SPELL_FORCE_PUSH = 23
SPELL_CURE = 10
SPELL_STUN = 46
SPELL_SHOCK = 43
SPELL_WOUND = 50
SPELL_FEAR = 16

STARTER_POWERS = {
    SPELL_FORCE_PUSH: ('Force Push', 'neutral'),
    SPELL_SHOCK: ('Shock', 'dark'),
    SPELL_WOUND: ('Wound', 'dark'),
    SPELL_FEAR: ('Fear', 'dark'),
    SPELL_CURE: ('Cure', 'light'),
    SPELL_STUN: ('Stun', 'light'),
}

VFX_AWAKEN_LIGHT = 1011   # VFX_PRO_FORCE_AURA
VFX_AWAKEN_PUSH = 1014    # VFX_IMP_FORCE_PUSH
VFX_AWAKEN_DARK = 1009    # VFX_PRO_DRAIN

PROGRESS_MAX = 6
NON_SENSITIVE_CAP = 2
TIER_TITLES = (
    'Tier 1: Uncanny Instincts',
    'Tier 2: Childhood Echoes',
    'Tier 3: The Moment It Answered',
)

SUCCESSES_TO_UNLOCK = 3
FAILURES_TO_CLOSE = 3
BASE_CHANCE = 0.40
MAX_CHANCE = 0.55
HARD_REFUSE_TRUST = 20
CAUTIOUS_TRUST = 40
SIGN_COOLDOWN_PLAYED = 1800

PROBE_LABELS = (
    ('[Ask about their uncanny reflexes]', 'Your reactions are faster than ordinary training explains. Have you always been like that?'),
    ('[Ask when they first noticed a hunch before danger]', 'You mentioned having odd hunches before trouble hits. When did that start for you?'),
    ('[Ask about strange moments from childhood]', 'Looking back at when you were young, was there something you never quite explained to anyone?'),
    ('[Press gently on those childhood echoes]', 'Those small coincidences when you were growing up — tell me what they actually felt like in the moment.'),
    ('[Ask about the closest call they ever walked away from]', 'Tell me about the time you should not have walked away whole, and something moved your hand anyway.'),
    ('[Connect the pattern — ask what they feel right before it happens]', 'Think about every one of those moments together. Right before it happens, what does the world feel like to you?'),
)

TRIAL_MENU_LABEL = '[Awaken the Force in them (ready)]'
TRIAL_MENU_SAID = 'Everything you have told me points to one thing. You can feel the Force — let us prove it.'
TRIAL_SPAR_LABEL = '[Spar with them — make them move on pure instinct]'
TRIAL_SPAR_SAID = 'Raise your guard. Do not think — let instinct move your hands before I strike.'
TRIAL_MEDITATE_LABEL = '[Guide them to quiet their mind and feel the Force]'
TRIAL_MEDITATE_SAID = 'Close your eyes and breathe. Stop fighting that quiet hum behind your thoughts — reach for it.'

CLASS_MENU_LABEL = '[Discuss which Jedi path fits them]'
CLASS_MENU_SAID = 'Now that the Force is awake in you, let us talk about what kind of Jedi you mean to become.'

# Legacy aliases preserved so existing callers & tests remain clean
TEST_LABEL = PROBE_LABELS[0][0]
TEST_SAID = PROBE_LABELS[0][1]
LESSON_LABEL = '[Teach them a lesson in the Force]'
LESSON_SAID = 'Quiet your mind a moment. Let us try another lesson in feeling the Force.'

RULE = (
    '- Force & Jedi discovery: you do NOT know whether you are Force-sensitive unless your own sheet already lists Force '
    'powers or a Jedi class. If asked outright whether you are Force-sensitive or can become a Jedi before awakening, '
    'never say yes — answer honestly from your own ordinary doubts, instincts, or skepticism. When asked about strange '
    'instincts, luck, or close calls, speak naturally in your own voice without naming the Force as a certainty.\n'
)

JEDI_LESSON_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['willing', 'reply', 'thought'],
    properties=dict(
        willing=dict(type='boolean'),
        reply=dict(type='string', maxLength=420),
        thought=dict(type='string', maxLength=260),
    ),
)

JEDI_PROBE_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['willing', 'reply', 'thought'],
    properties=dict(
        willing=dict(type='boolean'),
        reply=dict(type='string', maxLength=460),
        thought=dict(type='string', maxLength=260),
    ),
)

JEDI_CLASS_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['class_id', 'adopt_lightsaber', 'why'],
    properties=dict(
        class_id=dict(type='integer', enum=sorted(JEDI_BASE_CLASSES)),
        adopt_lightsaber=dict(type='boolean'),
        why=dict(type='string', maxLength=260),
    ),
)

SIGN_LINES = dict(
    danm13=(
        'As you stepped onto these grounds, the air seemed to hum behind your eyes for a single heartbeat — '
        'a strange, quiet stillness you have no name for.'
    ),
    near_death=(
        'In the last instant of that fight, when it nearly took you down, your hands moved a fraction of a second '
        'before you knew why — a cold, sudden certainty with no name to it.'
    ),
    force_near=(
        'A moment ago, standing close by when the air shifted, a faint prickle ran behind your ribs like static '
        'before a storm and was gone.'
    ),
)

VALID_STATUSES = ('untried', 'probing', 'trying', 'ready_for_trial', 'ordinary', 'unlocked', 'closed', 'jedi')


def default_state():
    """Observable discovery & training state stored on `profile['jedi']` (never holds `sensitive`)."""
    return dict(
        status='untried',
        progress=0,               # 0..PROGRESS_MAX (6)
        tiers_unlocked=0,         # 0..3
        unlocked_chapters=[],     # chapter keys unlocked through Force-instinct conversations
        last_probe_convo=0,       # conversation counter when last probed (prevents 1-convo spam)
        awakened=False,           # True once coopawaken granted Force Sensitive + starter power
        awakened_power=None,      # spell ID granted at awakening (e.g. 23 Force Push, 43 Shock, 50 Wound)
        awakened_power_name='',
        awakened_how='',          # 'sparring' | 'meditation'
        class_chosen_by='',       # 'player' | 'companion' | ''
        successes=0,
        failures=0,
        last_lesson_level=0,
        chosen_class=None,        # 3, 4, or 5 once chosen for upcoming Jedi level
        adopt_lightsaber=True,
        chosen_why='',
    )


def clean_state(raw):
    """Sanitize `profile['jedi']`, guaranteeing no hidden keys can ever sit inside it."""
    base = default_state()
    if not isinstance(raw, dict):
        return base
    status = raw.get('status')
    if status in VALID_STATUSES:
        base['status'] = status
    for key in ('progress', 'tiers_unlocked', 'last_probe_convo', 'successes', 'failures', 'last_lesson_level'):
        val = raw.get(key)
        if type(val) is int and val >= 0:
            base[key] = val
    base['progress'] = min(PROGRESS_MAX, base['progress'])
    base['tiers_unlocked'] = min(3, max(base['tiers_unlocked'], base['progress'] // 2))
    if isinstance(raw.get('unlocked_chapters'), list):
        base['unlocked_chapters'] = [str(k)[:24] for k in raw['unlocked_chapters'][:6] if isinstance(k, str) and k]
    if isinstance(raw.get('awakened'), bool):
        base['awakened'] = raw['awakened']
    if type(raw.get('awakened_power')) is int and raw['awakened_power'] in STARTER_POWERS:
        base['awakened_power'] = raw['awakened_power']
        base['awakened_power_name'] = STARTER_POWERS[raw['awakened_power']][0]
    elif isinstance(raw.get('awakened_power_name'), str):
        base['awakened_power_name'] = ' '.join(raw['awakened_power_name'].split())[:40]
    if raw.get('awakened_how') in ('sparring', 'meditation', ''):
        base['awakened_how'] = raw['awakened_how']
    if raw.get('class_chosen_by') in ('player', 'companion', ''):
        base['class_chosen_by'] = raw['class_chosen_by']
    cls = raw.get('chosen_class')
    if cls in JEDI_BASE_CLASSES:
        base['chosen_class'] = cls
    if isinstance(raw.get('adopt_lightsaber'), bool):
        base['adopt_lightsaber'] = raw['adopt_lightsaber']
    if isinstance(raw.get('chosen_why'), str):
        base['chosen_why'] = ' '.join(raw['chosen_why'].split())[:260]
    return base


def progress_percent(state):
    st = clean_state(state)
    if st['status'] in ('unlocked', 'jedi') or st['awakened']:
        return 100
    return min(100, round(100 * st['progress'] / PROGRESS_MAX))


def panel_view(raw):
    """Read-only summary safe for `controller.snapshot()` (never leaks `sensitive`)."""
    state = clean_state(raw)
    tiers = [TIER_TITLES[i] for i in range(min(3, state['tiers_unlocked']))]
    return dict(
        status=state['status'],
        progress=state['progress'],
        progress_max=PROGRESS_MAX,
        progress_pct=progress_percent(state),
        tiers_unlocked=state['tiers_unlocked'],
        tiers=tiers,
        awakened=state['awakened'],
        awakened_power=state['awakened_power_name'] or None,
        awakened_how=state['awakened_how'] or None,
        class_chosen_by=state['class_chosen_by'] or None,
        successes=state['successes'],
        failures=state['failures'],
        last_lesson_level=state['last_lesson_level'],
        chosen_class=JEDI_BASE_CLASSES[state['chosen_class']][0] if state['chosen_class'] in JEDI_BASE_CLASSES else None,
    )


def starter_power_for_alignment(alignment=None):
    """Pick the companion's first awakened Force power from their current alignment (0 dark .. 100 light).

    - Dark-inclined (< 40): Shock (< 25) or Wound (25..39)
    - Balanced or Light (>= 40 or None): Force Push (23)
    """
    val = 50 if type(alignment) is not int else alignment
    if val < 25:
        return SPELL_SHOCK, 'Shock', VFX_AWAKEN_DARK
    if val < 40:
        return SPELL_WOUND, 'Wound', VFX_AWAKEN_DARK
    return SPELL_FORCE_PUSH, 'Force Push', (VFX_AWAKEN_LIGHT if val >= 65 else VFX_AWAKEN_PUSH)


def player_jedi_level(place):
    """Total Jedi / Force class levels on the host's player character from `companionstate.playerClasses`."""
    if not isinstance(place, dict):
        return 0
    total = 0
    for entry in place.get('playerClasses') or []:
        if not isinstance(entry, dict):
            continue
        cid = entry.get('id')
        cname = str(entry.get('name') or '').lower()
        lvl = entry.get('level')
        if type(lvl) is int and lvl > 0 and (cid in PLAYER_FORCE_CLASS_IDS or 'jedi' in cname or 'sith' in cname):
            total += lvl
    return total


def companion_level(own_sheet, profile=None):
    """Current total character level of the companion."""
    if isinstance(own_sheet, dict):
        lvl = own_sheet.get('level')
        if type(lvl) is int and lvl > 0:
            return lvl
        classes = [c.get('level') for c in (own_sheet.get('classes') or []) if isinstance(c, dict) and type(c.get('level')) is int]
        if classes:
            return sum(classes)
    actual = (profile or {}).get('actual_build') if isinstance(profile, dict) else None
    if isinstance(actual, dict) and type(actual.get('level')) is int and actual['level'] > 0:
        return actual['level']
    return 1


def companion_has_jedi_class(own_sheet):
    """True once the game's own sheet shows a Jedi class on the companion."""
    if not isinstance(own_sheet, dict):
        return False
    for entry in own_sheet.get('classes') or []:
        if not isinstance(entry, dict):
            continue
        if entry.get('class') in JEDI_BASE_CLASSES or entry.get('id') in JEDI_BASE_CLASSES:
            return True
        if 'jedi' in str(entry.get('name') or '').lower():
            return True
    return False


def wisdom_score_of(own_sheet):
    """Companion's Wisdom score from `coopsheet`, defaulting to 10."""
    if isinstance(own_sheet, dict):
        abilities = own_sheet.get('abilities')
        if isinstance(abilities, dict) and type(abilities.get('wisdom')) is int:
            return abilities['wisdom']
        if isinstance(abilities, list):
            for entry in abilities:
                if isinstance(entry, dict) and str(entry.get('name') or '').lower() == 'wisdom' and type(entry.get('score')) is int:
                    return entry['score']
    return 10


def can_probe_instincts(profile, own_sheet, convo_seq=1, *, signs_seen=()):
    """True when the conversation screen can offer the next multi-conversation Force-instinct probe row.

    Unlocks once the player has witnessed an unlabelled sign, already opened the thread, or built a little rapport
    (`trust >= 30`), and is paced to at most once per conversation (`convo_seq`).
    """
    if companion_has_jedi_class(own_sheet):
        return False
    state = clean_state((profile or {}).get('jedi'))
    if state['awakened'] or state['status'] in ('ready_for_trial', 'ordinary', 'unlocked', 'closed', 'jedi'):
        return False
    if state['progress'] >= PROGRESS_MAX:
        return False
    if state['last_probe_convo'] > 0 and int(convo_seq or 0) <= state['last_probe_convo']:
        return False
    trust = int((((profile or {}).get('bond') or {}).get('trust')) if isinstance((profile or {}).get('bond'), dict) else 25)
    if state['progress'] == 0 and trust < 30 and not signs_seen:
        return False
    return True


def probe_row(profile):
    """(label, player_spoken_line) for the next instinct/past probe step."""
    state = clean_state((profile or {}).get('jedi'))
    idx = min(len(PROBE_LABELS) - 1, max(0, state['progress']))
    return PROBE_LABELS[idx]


def can_offer_trial(profile, own_sheet, place):
    """True when the companion has reached 100% discovery (`ready_for_trial`) and the player has a Jedi class."""
    if companion_has_jedi_class(own_sheet):
        return False
    state = clean_state((profile or {}).get('jedi'))
    if state['awakened'] or state['status'] != 'ready_for_trial':
        return False
    return player_jedi_level(place) > 0


def can_discuss_jedi_class(profile, own_sheet):
    """True once awakened (`status == 'unlocked'`) before they have taken their first Jedi class level."""
    if companion_has_jedi_class(own_sheet):
        return False
    state = clean_state((profile or {}).get('jedi'))
    return state['status'] == 'unlocked'


def can_offer_lesson(profile, own_sheet, place):
    """Legacy per-level lesson gate (kept compatible with F7 unit callers; yields to trial/probe arc when active)."""
    if player_jedi_level(place) <= 0 or companion_has_jedi_class(own_sheet):
        return False
    state = clean_state((profile or {}).get('jedi'))
    if state['status'] not in ('untried', 'trying'):
        return False
    lvl = companion_level(own_sheet, profile)
    return lvl > state['last_lesson_level']


def lesson_row(profile):
    state = clean_state((profile or {}).get('jedi'))
    if state['successes'] == 0 and state['failures'] == 0 and state['progress'] == 0:
        return TEST_LABEL, TEST_SAID
    return LESSON_LABEL, LESSON_SAID


def sign_memory_fragment(profile, step_index):
    """Extract the relevant pre-written `life.py` chapter or sign cue for `step_index` (0..5) WITHOUT leaking `sensitive`."""
    life_data = (profile or {}).get('life')
    if not isinstance(life_data, dict):
        return None, ''
    hidden = life_data.get('hidden') if isinstance(life_data.get('hidden'), dict) else {}
    signs = list(hidden.get('signs') or [])
    chapters = life_data.get('chapters') if isinstance(life_data.get('chapters'), dict) else {}
    if not signs:
        return None, ''
    tier_idx = min(len(signs) - 1, max(0, int(step_index) // 2))
    chap_key = signs[tier_idx]
    chap = chapters.get(chap_key)
    if isinstance(chap, dict) and chap.get('text'):
        return chap_key, f"From your own past (ages {chap.get('from_age')} to {chap.get('to_age')}): {chap['text']}"
    from .life import SIGNS
    kind = hidden.get('kind')
    if hidden.get('sensitive') and kind in SIGNS:
        what, cause = SIGNS[kind]
        return chap_key, f'Something from your life that you always put down to {cause}: {what}.'
    return chap_key, 'One odd stroke of luck from your past that looked uncanny for a moment, though it had a plain everyday cause.'


def probe_messages(briefing_text, can_do_text, *, trust, partner, state, player_line, memory_hint='', is_sensitive_settled_ordinary=False):
    """Build the structured prompt for one KotOR II-style instinct/memory probe conversation."""
    step = state['progress'] + 1
    trust_note = (
        f'Your trust in {partner or "your partner"} is {trust} of 100. '
        + ('Below 20, you do not trust them enough to open up about private oddities — brush them off (`willing`: false).'
           if trust < HARD_REFUSE_TRUST else
           'Between 20 and 39, you are guarded: only share a small piece if the question feels honest (`willing`: true or false).'
           if trust < CAUTIOUS_TRUST else
           'You trust them enough to answer honestly (`willing`: true) in your own voice.')
    )
    if is_sensitive_settled_ordinary:
        thread_note = (
            'Looking honestly at your life, there really is nothing supernatural hiding underneath your reflexes — just '
            'hard experience, habits you paid for, and ordinary luck. Say so plainly in your own personality.'
        )
    elif memory_hint:
        thread_note = (
            'Draw naturally on this real thread from your life (in 2 to 4 plain sentences, without reciting everything at once, '
            'and NEVER using the words "Force-sensitive", "the Force", or "Jedi" as if you already knew what it was): '
            + memory_hint
        )
    else:
        thread_note = (
            'Recall a small, vague moment where your instincts, ears, or timing moved a fraction of a second faster than '
            'you could explain — something you always shrugged off as luck, nerves, or habit.'
        )
    system = (
        f'Your travelling partner ({partner or "your partner"}) is asking about something subtle they noticed in you '
        f'(conversation thread {step}). Decide whether you open up right now (`willing`: true or false), speak your reply '
        'in 2 to 4 natural in-world sentences (`reply`), and include a brief private `thought`.\n'
        '- CRITICAL: You do NOT know whether you are Force-sensitive. Never claim to be Force-sensitive or a Jedi.\n'
        '- ' + trust_note + '\n'
        '- ' + thread_note + '\n'
        '- Never mention progress bars, tiers, percentages, stats, dice, or game mechanics.\n\n'
        + briefing_text
        + ('\n\n' + can_do_text if can_do_text else '')
    )
    return [dict(role='system', content=system), dict(role='user', content=player_line)]


def resolve_probe(state, *, willing, is_sensitive, convo_seq=1, unlocked_chapter=None):
    """Advance the multi-conversation Force discovery state by 1 step (cannot spam twice in the same `convo_seq`)."""
    nxt = clean_state(state)
    if not willing:
        return nxt, dict(advanced=False, status=nxt['status'], progress=nxt['progress'], pct=progress_percent(nxt), tier_unlocked=None)
    nxt['last_probe_convo'] = max(nxt['last_probe_convo'] + 1, int(convo_seq or 1))
    if not is_sensitive:
        nxt['progress'] = min(NON_SENSITIVE_CAP, nxt['progress'] + 1)
        if nxt['progress'] >= NON_SENSITIVE_CAP:
            nxt['status'] = 'ordinary'
        else:
            nxt['status'] = 'probing'
        return nxt, dict(
            advanced=True,
            settled_ordinary=(nxt['status'] == 'ordinary'),
            status=nxt['status'],
            progress=nxt['progress'],
            pct=progress_percent(nxt),
            tier_unlocked=None,
        )
    prev_tiers = nxt['tiers_unlocked']
    nxt['progress'] = min(PROGRESS_MAX, nxt['progress'] + 1)
    nxt['tiers_unlocked'] = min(3, nxt['progress'] // 2)
    if unlocked_chapter and unlocked_chapter not in nxt['unlocked_chapters']:
        nxt['unlocked_chapters'].append(unlocked_chapter)
    nxt['status'] = 'ready_for_trial' if nxt['progress'] >= PROGRESS_MAX else 'probing'
    new_tier = TIER_TITLES[nxt['tiers_unlocked'] - 1] if nxt['tiers_unlocked'] > prev_tiers else None
    return nxt, dict(
        advanced=True,
        settled_ordinary=False,
        status=nxt['status'],
        progress=nxt['progress'],
        pct=progress_percent(nxt),
        tier_unlocked=new_tier,
    )


def probe_outcome_lines(name, partner, outcome):
    """(screen_followup, record_note, notice_bar) after a discovery probe exchange — never leaks `sensitive` early."""
    partner = partner or 'their partner'
    if not outcome.get('advanced'):
        return (
            '',
            f'{name} brushed off {partner}\'s question about their instincts for now.',
            f'{name} kept that to themselves for now.',
        )
    if outcome.get('settled_ordinary'):
        return (
            f'({name}\'s story adds up to hard-won grit and ordinary luck — nothing more arcane underneath.)',
            f'Talking with {partner}, it became clear {name}\'s sharp instincts come from ordinary experience and grit alone.',
            f'{name}\'s instincts are ordinary grit — no hidden Force echo.',
        )
    pct = outcome['pct']
    tier = outcome.get('tier_unlocked')
    if outcome['status'] == 'ready_for_trial':
        return (
            f'(Awakening 100% — {TIER_TITLES[2]} unlocked. A clear pattern runs through {name}\'s life; '
            'when you walk the Jedi path, you can push them to awaken it through sparring or guided focus.)',
            f'Across six conversations with {partner}, a unmistakable pattern of lifelong Force echoes emerged in {name}\'s past (100% — ready for practical awakening).',
            f'{name}: Force echo pattern complete (100%) — ready for practical trial!',
        )
    if tier:
        return (
            f'(Unexplained instincts: {pct}% — {tier} unlocked.)',
            f'{name} shared another piece of their past with {partner} ({tier}, {pct}%).',
            f'{name} — {tier} ({pct}%).',
        )
    return (
        f'(Unexplained instincts: {pct}% — talk with them again later to follow the thread.)',
        f'{name} spoke with {partner} about an unexplained hunch from their past ({pct}%).',
        f'Unexplained instincts with {name}: {pct}%.',
    )


def trial_exchange(name, player_tag='', hold=60):
    """Conversation sub-screen at 100% discovery offering practical sparring vs guided meditation."""
    line = (
        f'(Every thread {name} has trusted you with points to the same quiet current. How will you try to wake '
        f'the Force in {name}?)'
    )
    wire = [
        dict(label=TRIAL_SPAR_LABEL, line=TRIAL_SPAR_SAID, end=True),
        dict(label=TRIAL_MEDITATE_LABEL, line=TRIAL_MEDITATE_SAID),
        dict(label='Back to talking.', line='Back to talking.'),
        dict(label="That's all for now.", line="That's all for now.", end=True),
    ]
    rows = [
        dict(kind='jedi_trial_spar'),
        dict(kind='jedi_trial_meditate'),
        dict(kind='back'),
        dict(kind='leave'),
    ]
    return dict(line=line, playerTag=player_tag or '', hold=int(hold), read=2, mouth=0.1, options=wire), rows


def class_choice_exchange(name, current_choice=None, why='', player_tag='', hold=60):
    """Conversation sub-screen letting the player pick the companion's Jedi class or leave it to their opinion."""
    cur_name = JEDI_BASE_CLASSES[current_choice][0] if current_choice in JEDI_BASE_CLASSES else ''
    intro = (
        f'{name} says: "{why}" ' if why else ''
    ) + (
        f'(Current path for {name}\'s next level: {cur_name}. You can choose their Jedi tradition or leave it to them.)'
        if cur_name else
        f'(Choose which Jedi tradition {name} will enter at their next level, or let them choose from their own convictions.)'
    )
    wire = [
        dict(label='[Jedi Guardian — front-line blade]', line='Walk the path of a Jedi Guardian — bring the blade to the front.'),
        dict(label='[Jedi Sentinel — balance & skill]', line='Walk the path of a Jedi Sentinel — keep your wits and balance.'),
        dict(label='[Jedi Consular — mastery of the Force]', line='Walk the path of a Jedi Consular — deepen your command of the Force.'),
        dict(label='[Let them choose their own Jedi path]', line='The Force answered you, not me. Choose the Jedi path that fits who you are.'),
        dict(label='Back to talking.', line='Back to talking.'),
    ]
    rows = [
        dict(kind='jedi_pick_class', class_id=JEDI_GUARDIAN),
        dict(kind='jedi_pick_class', class_id=JEDI_SENTINEL),
        dict(kind='jedi_pick_class', class_id=JEDI_CONSULAR),
        dict(kind='jedi_pick_class', class_id=None),
        dict(kind='back'),
    ]
    return dict(line=intro[:580], playerTag=player_tag or '', hold=int(hold), read=2, mouth=0.1, options=wire), rows


def meditation_trial_messages(briefing_text, can_do_text, *, trust, partner, power_name, alignment=50):
    """Prompt for the guided Force-awakening moment when the companion reaches out and learns their first power."""
    tone = 'sharp, fierce, and drawn to raw power' if (type(alignment) is int and alignment < 40) else 'clear, steady, and unmistakably real'
    system = (
        f'After many conversations piecing together strange moments from your life, {partner or "your partner"} is '
        'guiding you to stop holding back and feel the Force directly.\n'
        f'- Your trust in {partner or "your partner"} is {trust} of 100. '
        + ('Below 20, refuse (`willing`: false).' if trust < HARD_REFUSE_TRUST else
           'Unless your deepest core conviction violently rejects touching the Force even now (`willing`: false), let yourself try (`willing`: true).')
        + f'\n- If `willing` is true: as you reach out, the Force answers you ({tone}) — and you feel `{power_name}` '
        'wake in your hands for the first time. Speak 2 to 4 vivid, personal sentences in your own voice reacting to '
        'discovering it was real all along (`reply`), plus a short private `thought`.\n'
        '- Never mention spell IDs, Force Point numbers, percentages, or video-game mechanics.\n\n'
        + briefing_text
        + ('\n\n' + can_do_text if can_do_text else '')
    )
    return [dict(role='system', content=system), dict(role='user', content=TRIAL_MEDITATE_SAID)]


def finish_awakening(state, *, spell_id, spell_name, how):
    """Mark `state` awakened with `spell_id` (`Force Push` / `Shock` / `Wound`) and unlock Jedi class progression."""
    nxt = clean_state(state)
    nxt['progress'] = PROGRESS_MAX
    nxt['tiers_unlocked'] = 3
    nxt['awakened'] = True
    nxt['awakened_power'] = spell_id
    nxt['awakened_power_name'] = spell_name
    nxt['awakened_how'] = how
    nxt['status'] = 'unlocked'
    return nxt


def spar_awakening_note(partner, power_name):
    """Stage direction spoken right as the sparring bout snaps the Force awake in the companion."""
    return (
        f'[In the middle of sparring with {partner or "your partner"}, pushed past conscious thought, the Force '
        f'suddenly snapped awake in you — `{power_name}` surged through your hands for the first time, proving every '
        f'uncanny instinct of your life was the Force! Speak to {partner or "your partner"} right now in 2 to 3 '
        'breathless, in-character sentences about what just happened.]'
    )


def lesson_chance(is_sensitive, wisdom_score=10, teacher_jedi_level=1):
    """Probability of passing a single willing lesson: 0.0 if not sensitive, 0.40..0.55 if sensitive."""
    if not is_sensitive:
        return 0.0
    wis_mod = max(0, modifier(wisdom_score))
    teacher = max(1, min(8, int(teacher_jedi_level or 1)))
    chance = BASE_CHANCE + 0.02 * wis_mod + 0.015 * (teacher - 1)
    return round(min(MAX_CHANCE, max(BASE_CHANCE, chance)), 4)


def lesson_messages(briefing_text, can_do_text, *, trust, partner, state, teacher_jedi_level):
    """Build the structured prompt asking whether the companion agrees to try a Force lesson (never sees `sensitive`)."""
    first = state['successes'] == 0 and state['failures'] == 0
    progress = (
        'They have not tried testing or teaching you in the Force before.'
        if first else
        f"You have tried {state['successes'] + state['failures']} lesson(s) together so far: "
        f"{state['successes']} time(s) you felt something faintly answer, and {state['failures']} time(s) there was nothing."
    )
    trust_note = (
        f'Your trust in {partner or "your partner"} is {trust} of 100. '
        + ('Below 20, you do not trust them enough to let them near your mind — refuse (`willing`: false).'
           if trust < HARD_REFUSE_TRUST else
           'Between 20 and 39, you are still wary of them: agree only if your curiosity or beliefs outweigh that caution; '
           'if your beliefs distrust the Jedi or the Force, or you do not want them in your head, refuse (`willing`: false).'
           if trust < CAUTIOUS_TRUST else
           'You trust them enough to consider it honestly, UNLESS your own convictions oppose or despise the Jedi or the Force — '
           'if your beliefs reject the Jedi or the Force, refuse (`willing`: false) in your own words.')
    )
    system = (
        'Your travelling partner walks the path of a Jedi and has just offered to '
        + ('see whether you can feel the Force.' if first else 'walk you through another lesson in feeling the Force.')
        + ' Decide as yourself whether you are willing to try right now (`willing`: true or false), and speak your answer '
        'in 1 to 3 plain in-world sentences (`reply`), plus a brief private `thought`.\n'
        '- You do NOT know whether you are Force-sensitive. Do not claim certainty either way; if willing, you are only '
        'agreeing to quiet your mind and try.\n'
        '- ' + trust_note + '\n'
        '- ' + progress + '\n'
        '- Never mention dice, rolls, stats, trust numbers, schemas, or game mechanics.\n\n'
        + briefing_text
        + ('\n\n' + can_do_text if can_do_text else '')
    )
    user = (TEST_SAID if first else LESSON_SAID) + f' (spoken by {partner or "your partner"}, Jedi level {max(1, int(teacher_jedi_level or 1))})'
    return [dict(role='system', content=system), dict(role='user', content=user)]


def check_lesson(value, trust=50):
    """Validate `JEDI_LESSON_SCHEMA` / `JEDI_PROBE_SCHEMA` response and enforce hard trust floor."""
    if not isinstance(value, dict) or not isinstance(value.get('willing'), bool):
        raise ValueError('invalid Jedi lesson answer')
    reply = ' '.join(str(value.get('reply') or '').split())[:460]
    if not reply:
        raise ValueError('empty Jedi lesson reply')
    thought = ' '.join(str(value.get('thought') or '').split())[:260]
    willing = value['willing'] and int(trust if type(trust) is int else 50) >= HARD_REFUSE_TRUST
    return dict(willing=willing, reply=reply, thought=thought)


def resolve_lesson(state, *, willing, is_sensitive, level, wisdom_score=10, teacher_jedi_level=1, rng=None):
    """Advance `state` after a lesson exchange. Returns `(new_state, outcome_dict)`."""
    nxt = clean_state(state)
    if not willing:
        return nxt, dict(tried=False, passed=False, chance=0.0, status=nxt['status'])
    rng = rng or random.SystemRandom()
    chance = lesson_chance(is_sensitive, wisdom_score=wisdom_score, teacher_jedi_level=teacher_jedi_level)
    passed = bool(is_sensitive and rng.random() < chance)
    nxt['last_lesson_level'] = max(nxt['last_lesson_level'], int(level or 1))
    if passed:
        nxt['successes'] += 1
        nxt['progress'] = max(nxt['progress'], min(PROGRESS_MAX, nxt['successes'] * 2))
        nxt['tiers_unlocked'] = max(nxt['tiers_unlocked'], min(3, nxt['successes']))
        nxt['status'] = 'unlocked' if nxt['successes'] >= SUCCESSES_TO_UNLOCK else 'trying'
    else:
        nxt['failures'] += 1
        nxt['status'] = 'closed' if nxt['failures'] >= FAILURES_TO_CLOSE else 'trying'
    return nxt, dict(
        tried=True,
        passed=passed,
        chance=chance,
        status=nxt['status'],
        successes=nxt['successes'],
        failures=nxt['failures'],
    )


def outcome_lines(name, partner, outcome):
    """(screen_followup, record_note, notice_bar) describing what happened in the trial without leaking `sensitive`."""
    partner = partner or 'their partner'
    if not outcome.get('tried'):
        return (
            '',
            f'{name} declined {partner}\'s offer to test or train them in the Force.',
            f'{name} declined the lesson.',
        )
    s, f = outcome['successes'], outcome['failures']
    if outcome['status'] == 'unlocked':
        return (
            f'Something answers this time — clear and unmistakable. ({name} has found their connection to the Force '
            'and can take a Jedi path at their next level.)',
            f'In a lesson with {partner}, {name} felt the Force answer clearly ({s} successes). At their next level they may train as a Jedi.',
            f'{name} felt the Force answer — Jedi training unlocked at next level!',
        )
    if outcome['status'] == 'closed':
        return (
            f'Silence again. Whatever might or might not have been there, the door stays shut. ({name} cannot be trained as a Jedi.)',
            f'{name} tried a final Force lesson with {partner}, and nothing answered ({f} failures). That path is closed.',
            f'Nothing answered {name} in the Force. That path is closed.',
        )
    if outcome['passed']:
        return (
            f'For a breath, something stirs — faint, quick, and real — before slipping out of reach. (Lesson {s} of {SUCCESSES_TO_UNLOCK} succeeded.)',
            f'In a Force lesson with {partner}, {name} felt a brief, real stirring ({s} of {SUCCESSES_TO_UNLOCK}).',
            f'{name} felt a faint stirring in the Force ({s}/{SUCCESSES_TO_UNLOCK}).',
        )
    return (
        'Only quiet and ordinary breath. Nothing answers this time — try again after they have grown another level.',
        f'{name} tried a Force lesson with {partner}, and felt nothing answer this time.',
        f'Nothing answered {name} in this lesson.',
    )


def class_messages(briefing_text, can_do_text, alignment=None):
    """Prompt asking which Jedi class fits who they are once training is unlocked."""
    stand = (
        f'The game currently measures your deeds at {alignment} of 100 (0 dark, 100 light).'
        if type(alignment) is int else ''
    )
    choices = '\n'.join(f'  id {cid} {title}: {desc}' for cid, (title, desc) in sorted(JEDI_BASE_CLASSES.items()))
    system = (
        'The Force has awakened in you. At your next level you are taking your first step into one of the three Jedi '
        'traditions. Choose as yourself — from your character, your skills, and where you stand between light and dark — '
        'which path is yours, and whether you will take up a lightsaber when you hold one (`adopt_lightsaber`).\n'
        + choices + '\n'
        + (stand + '\n' if stand else '')
        + '"why" is one or two sentences in your own voice. No game numbers or rules.\n\n'
        + briefing_text
        + ('\n\n' + can_do_text if can_do_text else '')
    )
    return [dict(role='system', content=system), dict(role='user', content='Which Jedi path do you take?')]


def check_jedi_class(value):
    """Validate `JEDI_CLASS_SCHEMA` response."""
    if not isinstance(value, dict) or value.get('class_id') not in JEDI_BASE_CLASSES:
        raise ValueError('invalid Jedi class choice')
    adopt = bool(value.get('adopt_lightsaber', True))
    why = ' '.join(str(value.get('why') or '').split())[:260]
    if not why:
        raise ValueError('no reason given for Jedi class')
    return dict(class_id=value['class_id'], adopt_lightsaber=adopt, why=why)


def fallback_jedi_class(own_sheet):
    """Deterministic fallback when running without a live model: pick by highest relevant ability."""
    if isinstance(own_sheet, dict) and isinstance(own_sheet.get('abilities'), list):
        by_name = {str(a.get('name') or '').lower(): int(a.get('score') or 10)
                   for a in own_sheet['abilities'] if isinstance(a, dict)}
        if by_name.get('wisdom', 10) >= max(by_name.get('strength', 10), by_name.get('dexterity', 10)) + 2:
            return JEDI_CONSULAR
        if by_name.get('intelligence', 10) >= 14:
            return JEDI_SENTINEL
    return JEDI_GUARDIAN


def maybe_sign(is_sensitive, seen_signs, event_kind, *, played=0, last_sign_played=None, module=''):
    """Return `(sign_text, sign_key)` if an unlabelled sign fires for a Force-sensitive companion, else `(None, None)`."""
    if not is_sensitive:
        return None, None
    seen = set(seen_signs or ())
    if event_kind == 'arrival':
        if str(module or '').lower() == 'danm13' and 'danm13' not in seen:
            return SIGN_LINES['danm13'], 'danm13'
        return None, None
    if event_kind == 'near_death':
        if last_sign_played is not None and played - last_sign_played < SIGN_COOLDOWN_PLAYED:
            return None, None
        if 'near_death' not in seen or (last_sign_played is not None and played - last_sign_played >= SIGN_COOLDOWN_PLAYED):
            return SIGN_LINES['near_death'], 'near_death'
    if event_kind == 'force_near' and 'force_near' not in seen:
        return SIGN_LINES['force_near'], 'force_near'
    return None, None


# Controller orchestration helpers (keeps controller.py compact)

def awaken_companion(ctrl, *, how='meditation'):
    """Execute `coopawaken` + Force VFX on the host, granting `ForceSensitive` + alignment-colored starter power."""
    prof = ctrl.profile.snapshot()
    align = ctrl._own_alignment()
    if type(align) is not int:
        align = int(((prof.get('alignment') or {}).get('value')) if isinstance(prof.get('alignment'), dict) else 50)
    spell_id, spell_name, vfx_row = starter_power_for_alignment(align)
    engine_res = None
    if getattr(ctrl.bridge, 'host', None) and hasattr(ctrl.bridge, 'awaken_force'):
        engine_res = ctrl.bridge.awaken_force(spell_id, base_fp=40, vfx_row=vfx_row)
        if isinstance(getattr(ctrl.bridge, 'own_sheet', None), dict):
            ctx = dict(ctrl.state.get('context') or {}, own_sheet=ctrl.bridge.own_sheet)
            ctrl._set(context=ctx)
    new_state = finish_awakening(prof.get('jedi'), spell_id=spell_id, spell_name=spell_name, how=how)
    ctrl.profile.set_jedi_state(new_state)
    # Refresh combat style so they know they can use Force powers now
    ctrl.style_stamp = None
    ctrl.style_tried = float('-inf')
    ctrl.last_level_try = float('-inf')
    return dict(spell_id=spell_id, spell_name=spell_name, vfx_row=vfx_row, engine=engine_res, state=new_state)


def extra_talk_rows(ctrl):
    """Return contextual Jedi discovery / awakening / class-choice rows for `_talk_extra_rows`."""
    ctx = ctrl.state.get('context') or {}
    prof = ctrl.profile.snapshot()
    place = getattr(ctrl.bridge, 'last_place', None) or {}
    own = ctx.get('own_sheet')
    convo_seq = max(1, int(getattr(ctrl, 'jedi_convo_seq', 1) or 1))
    if can_offer_trial(prof, own, place):
        return [(dict(label=TRIAL_MENU_LABEL, line=TRIAL_MENU_SAID), dict(kind='jedi_trial_menu'))]
    if can_discuss_jedi_class(prof, own):
        return [(dict(label=CLASS_MENU_LABEL, line=CLASS_MENU_SAID), dict(kind='jedi_class_menu'))]
    signs = ctrl.profile.jedi_signs_seen() if hasattr(ctrl.profile, 'jedi_signs_seen') else ()
    if can_probe_instincts(prof, own, convo_seq=convo_seq, signs_seen=signs):
        plabel, pline = probe_row(prof)
        return [(dict(label=plabel, line=pline), dict(kind='jedi_probe', line=pline))]
    return []


def handle_talk_choice(ctrl, done, context):
    """Handle `jedi_*` conversation row selections. Returns True if handled."""
    from . import talk as talking
    kind = done.get('kind')
    if kind not in ('jedi_probe', 'jedi_trial_menu', 'jedi_trial_spar', 'jedi_trial_meditate',
                    'jedi_class_menu', 'jedi_pick_class'):
        return False
    prof = ctrl.profile.snapshot()
    stats = (ctrl.bridge.player_stats() if hasattr(ctrl.bridge, 'player_stats') else None) or {}
    ptag = stats.get('tag', '')

    if kind == 'jedi_trial_menu':
        spec, rows = trial_exchange(prof['name'], ptag)
        ctrl._show_talk_spec(spec, rows, phase='choosing')
        return True

    if kind == 'jedi_class_menu':
        jstate = clean_state(prof.get('jedi'))
        spec, rows = class_choice_exchange(prof['name'], current_choice=jstate.get('chosen_class'),
                                           why=jstate.get('chosen_why', ''), player_tag=ptag)
        ctrl._show_talk_spec(spec, rows, phase='choosing')
        return True

    if kind == 'jedi_pick_class':
        row = done.get('row') or {}
        cid = row.get('class_id')
        jstate = clean_state(prof.get('jedi'))
        if cid in JEDI_BASE_CLASSES:
            jstate['chosen_class'] = cid
            jstate['class_chosen_by'] = 'player'
            cname = JEDI_BASE_CLASSES[cid][0]
            msg = f"Chosen {cname} for {prof['name']}'s next level."
        else:
            jstate['chosen_class'] = None
            jstate['class_chosen_by'] = 'companion'
            msg = f"Left {prof['name']}'s Jedi tradition to their own choice at next level."
        ctrl.profile.set_jedi_state(jstate)
        ctrl.level_decided = None
        ctrl.last_level_try = float('-inf')
        ctrl._set(last_action=msg, error='')
        ctrl._tell(msg)
        last = getattr(ctrl, 'talk_last', None)
        if not (last and ctrl._show_exchange(*last)):
            ctrl._talk_over()
        return True

    if kind == 'jedi_trial_spar':
        ctrl.talk = None
        try:
            ctrl.bridge.duel_ended = float('-inf')
            msg = ctrl.bridge.start_sparring_bout(context, awaken_trial=True)
            ctrl._set(last_action='Force awakening sparring trial begun with ' + prof['name'] + '. ' + msg, error='')
            ctrl._tell(f'Sparring trial with {prof["name"]} — push them until the Force wakes!')
        except (ValueError, RuntimeError, OSError) as error:
            ctrl._set(last_action='Could not start sparring trial: ' + str(error)[:120])
        return True

    if ctrl.pending:
        return True

    own = (context or {}).get('own_sheet')
    partner = ctrl._partner_name()
    client = ctrl.client_factory(prof['game_client_id']) if prof.get('game_client_id') else None
    import time as _time

    if kind == 'jedi_probe':
        convo_seq = max(1, int(getattr(ctrl, 'jedi_convo_seq', 1) or 1))
        jstate = clean_state(prof.get('jedi'))
        is_sens = ctrl.profile.jedi_sensitive(rng=ctrl.jedi_rng, sensitive=ctrl.life_roll)
        chap_key, mem_hint = sign_memory_fragment(prof, jstate['progress'])
        will_settle_ordinary = (not is_sens) and (jstate['progress'] + 1 >= NON_SENSITIVE_CAP)
        _, default_line = probe_row(prof)
        pline = (done.get('row') or {}).get('line') or default_line

        def ask_probe():
            if client is not None and hasattr(client, 'jedi_probe'):
                return client.jedi_probe(prof, own=own, partner=partner, player_line=pline,
                                         memory_hint=mem_hint, settled_ordinary=will_settle_ordinary)
            trust = int(((prof.get('bond') or {}).get('trust')) if isinstance(prof.get('bond'), dict) else 25)
            willing = trust >= HARD_REFUSE_TRUST
            reply = ('Honestly, just years of paying attention and getting lucky when it counted.'
                     if will_settle_ordinary else
                     'Sometimes I get a strange prickle right before things go sideways. Always figured it was just nerves.'
                     if willing else 'Leave it alone. Everybody gets lucky sometimes.')
            return dict(willing=willing, reply=reply, thought='')

        ctrl.talk = dict(phase='answering')
        fut = ctrl.executor.submit(ask_probe)
        ctrl.pending = (fut, ctrl.epoch, ('jedi_probe', dict(line=pline, chap_key=chap_key, convo_seq=convo_seq, context=dict(context or {}))))
        ctrl.last_think = _time.monotonic()
        ctrl._set(busy=True, error='', last_action='Talking through unexplained moments from their past.')
        return True

    if kind == 'jedi_trial_meditate':
        align = ctrl._own_alignment()
        if type(align) is not int:
            align = int(((prof.get('alignment') or {}).get('value')) if isinstance(prof.get('alignment'), dict) else 50)
        _, power_name, _ = starter_power_for_alignment(align)

        def ask_trial():
            if client is not None and hasattr(client, 'jedi_meditation_trial'):
                return client.jedi_meditation_trial(prof, own=own, partner=partner, power_name=power_name, alignment=align)
            trust = int(((prof.get('bond') or {}).get('trust')) if isinstance(prof.get('bond'), dict) else 25)
            willing = trust >= HARD_REFUSE_TRUST
            return dict(
                willing=willing,
                reply=(f'Wait — I felt that! Every hair on my arms stood up at once, like the air answered my hand.'
                       if willing else 'No. Stop trying to pull something out of me.'),
                thought='',
            )

        ctrl.talk = dict(phase='answering')
        fut = ctrl.executor.submit(ask_trial)
        ctrl.pending = (fut, ctrl.epoch, ('jedi_trial_meditate', dict(line=TRIAL_MEDITATE_SAID, context=dict(context or {}))))
        ctrl.last_think = _time.monotonic()
        ctrl._set(busy=True, error='', last_action='Guiding them to feel the Force.')
        return True

    return False


def finish_pending(ctrl, kind, future, epoch, meta):
    """Complete async `'jedi_probe'` or `'jedi_trial_meditate'` on the controller loop."""
    if epoch != ctrl.epoch or ctrl.state['mode'] != 'player2':
        ctrl._talk_over()
        return
    try:
        ans = future.result()
    except Exception as error:
        ctrl._talk_over()
        ctrl._set(last_action='The conversation step could not be completed: ' + str(error)[:120])
        return
    prof = ctrl.profile.snapshot()
    ctx = meta.get('context') or ctrl.state.get('context') or {}
    partner = ctrl._partner_name()
    inner = dict(thought=ans['thought'], landed='unmoved', trust='same') if ans.get('thought') else None

    if kind == 'jedi_probe':
        is_sens = ctrl.profile.jedi_sensitive(rng=ctrl.jedi_rng, sensitive=ctrl.life_roll)
        new_state, outcome = resolve_probe(
            prof.get('jedi'),
            willing=bool(ans.get('willing')),
            is_sensitive=is_sens,
            convo_seq=meta.get('convo_seq', 1),
            unlocked_chapter=meta.get('chap_key'),
        )
        ctrl.profile.set_jedi_state(new_state)
        if outcome.get('advanced') and meta.get('chap_key'):
            try:
                ctrl.profile.note_life_told([meta['chap_key']], ans['reply'])
            except Exception:
                pass
        ctrl.profile.record_turn(meta.get('line') or TEST_SAID, ans['reply'], [], None, inner, where=ctrl._where())
        screen_note, rec_note, bar_note = probe_outcome_lines(prof['name'], partner, outcome)
        try:
            ctrl._memory().append('noted', rec_note, how='saw', module=ctx.get('module') or '')
        except Exception:
            pass
        ctrl._tell(bar_note)
        ctrl._set(last_action=rec_note, error='')
        shown = ans['reply'] + (' ' + screen_note if screen_note else '')
        last_opts = (getattr(ctrl, 'talk_last', None) or ('', []))[1]
        if ctrl.talk and ctrl.talk.get('phase') == 'answering' and ctrl._show_exchange(shown, last_opts, inner=inner, spoken=ans['reply']):
            return
        if ctrl.bridge.guest:
            ctrl._say(shown, inner=inner)
        return

    if kind == 'jedi_trial_meditate':
        ctrl.profile.record_turn(meta.get('line') or TRIAL_MEDITATE_SAID, ans['reply'], [], None, inner, where=ctrl._where())
        if not ans.get('willing'):
            rec = f"{prof['name']} pulled back from {partner}'s guided Force attunement."
            ctrl._tell(f"{prof['name']} pulled back for now.")
            ctrl._set(last_action=rec, error='')
            last_opts = (getattr(ctrl, 'talk_last', None) or ('', []))[1]
            if ctrl.talk and ctrl.talk.get('phase') == 'answering' and ctrl._show_exchange(ans['reply'], last_opts, inner=inner):
                return
            if ctrl.bridge.guest:
                ctrl._say(ans['reply'], inner=inner)
            return
        awoke = awaken_companion(ctrl, how='meditation')
        pname = awoke['spell_name']
        screen_note = (
            f'(The Force answers! {prof["name"]} gained Force Sensitive and learned {pname} — '
            'and can now choose a Jedi class at their next level.)'
        )
        rec_note = (
            f'Guided by {partner}, {prof["name"]} awakened to the Force, learning {pname} on the spot '
            'and unlocking Jedi training at their next level.'
        )
        try:
            ctrl._memory().append('noted', rec_note, how='lived', module=ctx.get('module') or '')
        except Exception:
            pass
        ctrl._tell(f'{prof["name"]} awakened to the Force — learned {pname}!')
        ctrl._set(last_action=rec_note, error='')
        shown = ans['reply'] + ' ' + screen_note
        last_opts = (getattr(ctrl, 'talk_last', None) or ('', []))[1]
        if ctrl.talk and ctrl.talk.get('phase') == 'answering' and ctrl._show_exchange(shown, last_opts, inner=inner, spoken=ans['reply']):
            return
        if ctrl.bridge.guest:
            ctrl._say(shown, inner=inner)


def on_duel_awakening(ctrl, duel):
    """If a completed (or mid-bout) `coopduel` was a Force-awakening sparring trial, trigger `awaken_companion`."""
    if not isinstance(duel, dict) or not duel.get('awaken_trial'):
        return None
    prof = ctrl.profile.snapshot()
    jstate = clean_state(prof.get('jedi'))
    if jstate['awakened']:
        return None
    awoke = awaken_companion(ctrl, how='sparring')
    pname = awoke['spell_name']
    partner = ctrl._partner_name()
    rec_note = (
        f'During a sparring trial with {partner}, instinct took over and the Force snapped awake in {prof["name"]}, '
        f'unlocking {pname} and Jedi training at their next level.'
    )
    try:
        ctrl._memory().append('noted', rec_note, how='lived',
                              module=(ctrl.state.get('context') or {}).get('module') or '')
    except Exception:
        pass
    ctrl._tell(f'{prof["name"]} awakened {pname} mid-bout!')
    ctrl._set(last_action=rec_note, error='')
    ctrl.peer_waiting.insert(0, spar_awakening_note(partner, pname))
    return awoke
