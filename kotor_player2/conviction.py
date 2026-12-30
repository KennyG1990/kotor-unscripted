"""Arguing a conviction with `[Persuade]` (F10 — Roadmap approved rule, 2026-11-12).

Rule (Roadmap, line 146):
- "A successful Persuade moves a conviction one step at most."
- Only when the player chooses a `[Persuade]` option on the game's conversation screen AND passes the
  engine's real `k_con_perseasy / k_con_persmed / k_con_pershigh` Persuade check (`passed is True`).
  Never on `[Lie]`, `[Force Persuade]`, ordinary talk, or a failed `[Persuade]`.
- Ordinary `[Persuade]` favours ("Come on, open that locker") leave convictions untouched (`challenged: null`).
- When the player's argument genuinely challenges one of the companion's stated convictions, code moves
  that conviction down by at most 1 strength step (`5 -> 4 ... 2 -> 1`, or at `1` softens its wording
  within `1..140` chars while keeping `strength = 1`), with a 15-play-minute cooldown between shifts.
"""
from . import compiler

COOLDOWN_PLAYED = 15 * 60   # seconds of campaign play between conviction shifts
MOVES_KEPT = 12

CONVICTION_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['challenged', 'conceded'],
    properties=dict(
        challenged=dict(
            anyOf=[dict(type='integer', minimum=0, maximum=4), dict(type='null')],
            description='Index (0..N-1) of the conviction directly argued against by the player line, or null if the '
                        'line was only persuading them to do an immediate action/favour rather than arguing a belief.',
        ),
        conceded=dict(
            type='string',
            maxLength=140,
            description='Empty string when challenged is null; otherwise a concise 1-sentence softened version of that '
                        'conviction (10-140 chars) conceding a little ground while still sounding like this character.',
        ),
    ),
)


def can_shift_conviction(profile):
    """True when the companion has a sheet with convictions and is not inside the 15-play-minute cooldown."""
    sheet = (profile or {}).get('sheet')
    if not isinstance(sheet, dict) or not (sheet.get('convictions') or []):
        return False
    moves = (profile or {}).get('conviction_moves') or []
    if not moves:
        return True
    last = moves[-1] if isinstance(moves[-1], dict) else {}
    last_played = last.get('played')
    now_played = int(float((profile or {}).get('played') or 0))
    if type(last_played) is int and 0 <= now_played - last_played < COOLDOWN_PLAYED:
        return False
    return True


def weigh_messages(profile, player_line, partner=''):
    """Build `SPEC-912` Stage 2 packet asking whether a successful `[Persuade]` challenged a core conviction."""
    sheet = (profile or {}).get('sheet') or {}
    ident = sheet.get('identity') or {}
    name = str((profile or {}).get('name') or ident.get('name') or 'Companion')
    who = str(partner or 'your partner').strip() or 'your partner'
    convictions = list(sheet.get('convictions') or [])
    numbered = '\n'.join(
        f"  {idx}: (strength {c.get('strength')}/5) {c.get('belief')}"
        for idx, c in enumerate(convictions)
        if isinstance(c, dict)
    )

    packet = compiler.Packet('companion_conviction', budget=compiler.allowance('companion_conviction'))
    packet.add(
        'rules',
        'WEIGHING A SUCCESSFUL PERSUADE AGAINST CONVICTIONS\n'
        f'- {who} just made a persuasive argument to {name}, and by the game\'s Persuade check {name} was moved a step.\n'
        '- Decide whether the argument directly challenged one of their stated core convictions below, OR whether it '
        'was merely persuading them about an immediate practical errand, favour, item, or tactical step.\n'
        '- If it was only about an immediate favour, errand, or plan (not arguing principle/worldview), set '
        '"challenged": null and "conceded": "".\n'
        '- If it directly challenged one of the numbered convictions below, set "challenged" to that exact index '
        f'(0 to {max(0, len(convictions) - 1)}) and write "conceded": a concise 1-sentence softened version of that '
        'belief (under 130 characters) that concedes a little ground without erasing who they are.\n\n',
    )
    packet.add('convictions', f"{name.upper()}'S CONVICTIONS\n{numbered}\n\n")
    packet.add(
        'format',
        'REPLY FORMAT\n'
        'Return JSON: {"challenged": <integer index or null>, "conceded": "<softened belief or empty string>"}.',
    )
    messages = [
        dict(role='system', content=packet.render()),
        dict(role='user', content=f'{who} argued ([Persuade], succeeded): "{player_line}"'),
    ]
    return messages, packet.trace()


def check_weigh(value, count):
    """Validate model output against the actual conviction list length `count`."""
    if not isinstance(value, dict) or 'challenged' not in value:
        raise ValueError('No conviction verdict.')
    idx = value.get('challenged')
    if idx is None:
        return dict(challenged=None, conceded='')
    if type(idx) is not int or not 0 <= idx < int(count):
        return dict(challenged=None, conceded='')
    conceded = ' '.join(str(value.get('conceded') or '').split()).strip('"\'')[:140]
    return dict(challenged=idx, conceded=conceded)


def record_line(name, partner, move):
    who = partner or 'their partner'
    if move['was'] != move['now']:
        return (f'{name} conceded a point to {who}, holding "{move["was_belief"]}" less fiercely '
                f'(strength {move["was"]} to {move["now"]}).')
    return (f'{name} conceded a point to {who}, softening "{move["was_belief"]}" to "{move["belief"]}".')


def notice_line(name):
    return f'{name} yielded a point on what they believe.'


def start(controller, line, context):
    """Schedule a background check after a passed `[Persuade]` on the conversation screen."""
    if getattr(controller, 'conviction_pending', None) is not None or controller.state.get('mode') != 'player2':
        return False
    prof = controller.profile.snapshot()
    if not prof.get('game_client_id') or not can_shift_conviction(prof):
        return False
    client = controller.client_factory(prof['game_client_id'])
    if not hasattr(client, 'weigh_conviction_persuade'):
        return False
    partner = (context or {}).get('leader', {}).get('name') or controller._partner_name()
    clean_line = ' '.join(str(line or '').split())[:300]
    if not clean_line:
        return False
    future = controller.life_executor.submit(client.weigh_conviction_persuade, prof, clean_line, partner=partner)
    controller.conviction_pending = (
        future,
        prof['name'],
        clean_line,
        partner,
        str((context or {}).get('module') or ''),
        controller.epoch,
    )
    return True


def watch(controller, context):
    """Apply a completed conviction check on the main controller loop."""
    pending = getattr(controller, 'conviction_pending', None)
    if not pending or not pending[0].done():
        return
    future, whose, line, partner, mod, epoch = pending
    controller.conviction_pending = None
    try:
        res = future.result()
    except Exception:
        return
    if not isinstance(res, dict) or res.get('challenged') is None:
        return
    prof = controller.profile.snapshot()
    if epoch != controller.epoch or prof.get('name') != whose:
        return
    move = controller.profile.move_conviction(
        res['challenged'],
        softened=res.get('conceded') or '',
        cause=f'{partner or "You"} argued: "{line[:90]}"',
        partner=partner,
    )
    if not move:
        return
    rec_text = record_line(whose, partner, move)
    try:
        controller._memory().append(
            'noted',
            rec_text,
            how='said',
            people=[partner] if partner and partner != 'Your partner' else [],
            module=mod or (context or {}).get('module') or '',
        )
    except Exception:
        pass
    controller._tell(notice_line(whose))
    controller._set(last_action=rec_text, error='')
