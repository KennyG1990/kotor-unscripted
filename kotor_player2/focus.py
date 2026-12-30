"""What a reply is told: only what bears on the line, found by meaning.

Retrieval is meant to give the model only what is relevant, not everything at once (2026-11-15).
Measured on one companion that day: of about 13,200
characters a reply was sent, the memories found by meaning were 407; the rules (7,714) and the rest went in whole,
every time, whatever had been said.

Now a few rules that make them who they are go every time. Each of the rest is for a kind of moment, described in a
sentence; the player's line is set beside those sentences by meaning (the same embeddings as memory recall), and the
closest are sent. The game's own facts add what they must: in a fight, the rules for fighting; on a job, the rules for
jobs; asked to do something, the rules for doing. No word lists. If the meaning cannot be found (no embeddings, a
fault), everything is sent, as before.
"""
import math

# What each situational rule is for: a few moments it serves, said as a player might say them. They are anchors for
# meaning, compared by embeddings and the closest one taken; they are never matched as words.
FOR = dict(
    party=('What do you think of the others travelling with us?', 'Tell me what you make of our companions.',
           'Do you trust the people in our group?', 'What do you think of him?', 'Is she someone you would rely on?'),
    self=('What are you good at?', 'Could you handle that, with your training?', 'What can you do that I cannot?',
          'Are you any good with that skill?'),
    loot=('What is in that chest?', 'Open the footlocker and see what is inside.', 'Search that crate for anything useful.',
          'Did you find anything in the locker?', 'Look in it again, maybe we missed something.'),
    gear=('Put on the armour I gave you.', 'What are you wearing?', 'Use the better weapon.', 'Take that off and wear this.'),
    discipline=('How do you fight?', 'What weapon do you prefer?', 'Would you use the Force in a fight?',
                'Do you use light side or dark side powers?'),
    nearby=('Go over to that console.', 'What can you see around here?', 'Where is the door?', 'Walk over to him.',
            'Point out that mine or locker for me.'),
    then=('Go to the door and then open it.', 'First check the crate, then come back to me.',
          'Do this, and after that do that.'),
    task=('Search this whole room.', 'Try every door along this corridor.', 'Keep at it until you have checked everything.'),
    fighting=('Watch out, they are attacking!', 'Kill that one first.', 'Stay alive in this fight.'),
    hand_back=('Give me that back.', 'Hand me the pistol you are carrying.', 'Can I have my rifle back?',
               'Pass that over to me.'),
    use_skill=('Pick the lock on that door.', 'Slice into that terminal.', 'Repair that droid.', 'Disarm the mine.'),
    build=('What will you learn when you get stronger?', 'Change your skills.', 'How do you want to grow at your next level?'),
    duel=('Spar with me.', 'Let us have a practice bout.', 'Fight a friendly duel with him.', 'Draw on me and test yourself.'),
    gift=('Give that to one of the others.', 'Hand them something from your pack.', 'Pass a medpac to our companion.',
          'Offer her a present.'),
    pazaak=('Play a hand of pazaak with me.', 'Care for a card game?', 'Deal a round of pazaak for credits.',
            'Want to play cards?'),
    life=('Tell me about your childhood and your family.', 'Where did you grow up before all this?',
          'What was your life like back home?', 'Who were your parents, and what did you used to do?',
          'Tell me more about your past.'),
    prep=('Take a stim and get ready before we open that door.', 'Heal me up before we move on.',
          'Put up a Force barrier or buff us before the fight.', 'Patch yourself up with a medpac or the Force.',
          'Get your shields and stims ready, there is trouble ahead.'),
    bench=('Upgrade your weapon or armour at the workbench.', 'Fit those upgrade parts onto my blaster and hand it back.',
           'Put a scope, cell or underlay into your gear at the bench.', 'See what upgrades fit at the workbench.'),
    trade=('Browse that merchant\'s stock and see what they are selling.', 'Sell your spare blasters and junk to the shopkeeper.',
           'Buy yourself medpacs or supplies from that trader with your credits.', 'Check what that vendor has for sale.'),
    stealth=('Cloak up and sneak ahead in stealth mode.', 'Turn on your stealth belt and slip past the guards.',
             'Come out of stealth and drop your cloak.', 'Sneak over to that terminal, door or mine under stealth.'),
    jedi=('Can you feel the Force?', 'Let me test whether you are Force-sensitive.',
          'Train with me as a Jedi Padawan.', 'Would you learn the ways of the Force and carry a lightsaber?'),
)
MOST = 3            # situational rules chosen by meaning, at most
FLOOR = 0.45        # and only those this close to the line (measured: small talk stays under it)
SPREAD = 0.15       # and within this of the closest one
CARRY = ('self', 'gear', 'hand_back', 'gift', 'discipline', 'use_skill', 'loot', 'build', 'prep', 'bench', 'trade', 'stealth', 'jedi')   # rules that need their sheet and pack in front of them
_vectors = {}


def _unit(values):
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


def scores(line, embed):
    """{rule: how close the line is to the nearest of its moments}, or None when meaning cannot be had."""
    if embed is None or not isinstance(line, str) or not line.strip():
        return None
    try:
        missing = [(key, text) for key, texts in FOR.items() for text in texts if (key, text) not in _vectors]
        for start in range(0, len(missing), 90):
            part = missing[start:start + 90]
            for pair, vector in zip(part, embed([text for _, text in part])):
                _vectors[pair] = _unit(vector)
        query = _unit(embed([line[:600]])[0])
    except Exception:
        return None
    return {key: max(sum(a * b for a, b in zip(query, _vectors[(key, text)])) for text in texts) for key, texts in FOR.items()}


def by_meaning(line, embed):
    """The situational rules closest in meaning to the line: a set of keys, or None when meaning cannot be had."""
    scored = scores(line, embed)
    if scored is None:
        return None
    best = max(scored.values())
    ranked = sorted(scored, key=scored.get, reverse=True)
    return {key for key in ranked[:MOST] if scored[key] >= FLOOR and scored[key] >= best - SPREAD}


def by_facts(context, reading, task_on):
    """What the game's own facts call for, whatever was said."""
    context, reading = context or {}, reading or {}
    keys = set()
    if context.get('fighting'):
        keys |= {'fighting', 'discipline'}
    if (context.get('own_sheet') or {}).get('stealthed'):
        keys.add('stealth')
    if task_on:
        keys |= {'task', 'then', 'nearby'}
    if reading.get('people'):
        keys.add('party')                            # someone named, by their first reading of the line: who travels with them
    if reading.get('ask') not in (None, 'none') or reading.get('attempt') in ('direct', 'pressure'):
        keys |= {'nearby', 'then', 'self'}           # asked to do something: what is around, how to go about it, whether they can
        if not context.get('fighting'):
            from . import bench
            if bench.nearby_workbench(context) is not None:
                keys.add('bench')
    return keys


def chosen(meaning, context, reading, task_on):
    """The keys to send, or None for all of them."""
    if meaning is None:
        return None
    keys = set(meaning) | by_facts(context, reading, task_on)
    if keys & {'loot', 'use_skill'}:
        keys |= {'nearby', 'then'}
    if keys & {'nearby', 'self', 'loot'} and any(
        isinstance(x, dict) and (x.get('locked') or x.get('trap'))
        for x in (context or {}).get('nearby') or ()
    ):
        keys.add('use_skill')
    if (reading or {}).get('attempt') == 'direct':
        keys.add('task')
    if keys & set(CARRY):
        keys.add('sheet')
    return keys
