# KotOR: Unscripted — North Star

> **What this is:** the experience we are building toward and the decisions that bound it. It says what players
> should feel and what the mod must and must not be, not how the code is laid out or how far along it is.
> It is the one long-lived document in this repo: status, plans, handoffs and after-action reviews are entries on
> [Project #9](https://github.com/users/KennyG1990/projects/9), and each feature is a spec in `docs/specs/`.
> Changes to this file need Ken's OK, recorded on the board.
>
> Written 2026-12-10 from the 2026-11-11 North Star in Notion ("KotOR Player2 Companion — North Star Design"),
> the README, the specs, and Ken's standing decisions.

## The north star

> You start Knights of the Old Republic and nobody is reading from a script. The companion at your side is a person
> of their own: born for your game, bound by the same rules as Carth or Mission, able to answer anything you say,
> and changed only by what you do and how well you argue. Friends can take a seat in your party. And when you want
> more, the same galaxy can be shared by a whole server of players. It is still KotOR throughout: its d20 rules,
> its worlds, its look.

In Ken's words: the companion should feel like a real Star Wars NPC, with an entire personality that can be changed
with enough persuasion, that follows the same rules as the vanilla NPCs, and adds to the game in a way that feels
dramatic and engaging.

## Pillars, in priority order

1. **The Persistent Galaxy.** A self-hosted persistent world for a server of players — the primary active focus
   (Ken, 2026-12-13).
2. **The companion as its own person.** Complete and in maintenance (Ken, 2026-12-13); the original founding intent of
   the project (Ken, 2026-11-11).
3. **Friends at your side.** Story Co-op (friends take over your party, up to 3) and Free Co-op (everyone brings a
   hero, up to 8).
4. **One Old Republic.** KotOR I and KotOR II as one game.

## 1. The companion

### Five principles

1. **A person, not a chatbot.** A name, a past, a secret, a way of speaking, wants, needs and a current intent of
   their own. They are not you: they do not adopt your goals by default or agree just to agree. They do not know
   they are in a game, and they do not know the story ahead.
2. **Bound by the game's rules.** Whatever applies to a vanilla companion applies to them: class, level, feats,
   equipment limits, the party of three, falling in combat, staying quiet in cutscenes. They get no power the game
   would not give Carth. This vanilla parity rule applies to the single-player companion; Persistent Galaxy hired
   companions are not bound by single-player lore parity and may gain group-scaled combat power (such as Force-Bond
   Tiers 5–10; Ken, 2026-12-13).
3. **Words have weight.** Anything they say they will do, they do through a real game action, or they don't say it.
   What you say to them is remembered and can move them.
4. **Changeable, but not cheap.** Beliefs shift through persuasion and through what they watch you do. Change is
   slow, earned and visible, and it can go wrong. **The dice decide and the model writes the scene:** a persuasion
   attempt is your real Persuade skill and a d20 roll against how strongly they hold the belief, never the model's
   judgement of how convincing you were.
5. **Drama over chatter.** Fewer, better moments: an argument before a hard choice, a confession at the right time,
   silence when silence is right.

### The journey

- **Choosing them.** Gender, class, name and personality, each optional. "Surprise me" fills all four. The full
  character is written once, before play, and saved with the campaign. Companions are mostly human (Ken,
  2026-12-10).
- **Meeting them.** They present themselves in the Taris hideout after the crash, as another survivor Carth pulled
  from the wreck (Ken, 2026-11-11). It is a real first conversation, written from their character, so no two
  campaigns open with the same lines.
- **Travelling together.** They follow, fight, heal and loot like a vanilla companion. They speak up sparingly, hear
  your conversations with others and comment afterwards, and take plain-word orders that they carry out with real
  actions, telling you when they can't.
- **Disagreeing.** They react to light and dark choices according to who they are. They object before a choice when
  they can and remember it afterwards.
- **Their own story.** A personal arc in stages that opens with levels and trust. They ask to talk when they have
  something to say, and the turning point depends on you.
- **The end of the road.** At the final choice they take a side, decided by everything that came before.

### How they work

- **Wants vary and feel random.** They come in many kinds, are born from play, and differ between playthroughs.
  The same want never becomes the same quest every time.
- **They can become a Jedi through play.** About one in four is secretly Force-sensitive from creation, which even
  they don't know. Talking through close calls and uncanny moments across many conversations uncovers it. Once you
  walk a Jedi path, a trial awakens them and they take a Jedi class (owner ruling #8, 2026-11-24;
  `kotor_player2/jedi.py`).
- **The model reads intent.** There are no hand-written command lists or weighted keyword rules. The model
  understands what you meant, and memory is found by meaning plus exact words.
- **Memory of the whole journey.** Code writes down everything they witness as it happens, and nothing is deleted.
  Summaries sit on top of the originals and never replace them. Memory follows the save, so loading an earlier
  save hides what came after it. Asked about something that never happened, they say they don't remember, and
  they never fill the gap.
- **The game is the authority on the present.** Health, position, who is hostile: always read live, never recalled.
- **They always fight.** Their feelings show in what they say, never in holding back or choosing targets. The
  game's own AI runs their combat, and the mod does not steer it.
- **Any Player2 model.** Everything must work with whichever model the player's Player2 app runs, Claude and
  reasoning models included. The mod cannot choose the model.
- **Part of the game.** The companion launches with the game and is used entirely from inside it. The browser
  panel is a developer's tool, never something a player needs.
- **Cheap to run.** By default the companion stays under 200 Player2 joules a day.
- **Private sheet.** The hidden parts of the companion's sheet (their secret, personal story, and underlying numbers)
  stay hidden from the player (Ken, 2026-12-13).
- **Mind tricks carry a price.** Mind tricks can work on the companion now, at a heavy trust and reactance cost later
  (Ken, 2026-12-13).

### What the companion must never do

- Know or hint at the plot ahead, including the game's central twist.
- Claim an action happened that the game did not perform.
- Change story state, or grant items or experience, by talking.
- Speak as a modern person, or mention being an AI, a model, a mod or a game.
- Break the rating of the game it lives in.
- Block the story: refuse to board the ship or hold an area exit.
- Leave the party on their own (ruling, 2026-11-12). Only the player can part ways with them, in a safe port or
  aboard the Ebon Hawk and out of combat (`kotor_player2/retire.py`).

## 2. The Persistent Galaxy

- A BioWare Neverwinter Nights–style **persistent world**, self-hosted on a gaming PC, a mini PC or a VPS. It is
  not a theme-park MMO, and player-facing text calls it the **Persistent Galaxy**, never "MMO" (BRAND-1).
- Up to 32 players per planet and 64–128 across sharded worlds. Each planet runs on demand as its own
  shard, which can run without a GPU.
- Any KotOR I or II world as a starting point, then factions with trials and ranks, raids that scale to the group,
  crafting and an economy, alignment PvP in frontier zones, dynamic quests on every world, and chat for party,
  faction and server.
- Saber swings and Force powers are kept in step on every player's screen.
- Already built for it: 23 playable species with 3D portraits (RACE-1..4), a Combat Holodeck for practice and boss
  duels (ARENA-1), hold-E revive of a downed ally (REVIVE-1), ambient AI life on every world (AILIVE-1..3),
  hireable mercenaries (MERC-1) and opt-in Signature Lieutenants (MERC-2).

## 3. Friends at your side

- A party seat is filled either by a friend or by the companion. **Companion work must never remove or interfere
  with the friend path.** Companion behaviour lives in `kotor_player2/`, which plays its own hidden client from
  outside the engine. It never goes into the engine's guest code.
- Joining a friend should be as easy as a join code.

## 4. One Old Republic

- With KotOR II installed, its feats, Force powers, classes and worlds join the original campaign, and its
  interface look is an option. New interface pieces, like the quick wheel, match KotOR II's style.
- Combat stays the game's d20 system. Lightsaber forms are chosen the vanilla way, further forms are earned through
  training, and additions follow d20 rules.

## What it is not

These are Ken's decisions. Reopen one only by asking him on the board.

- Not a remaster and not a theme-park MMO.
- No swoop mounts (retired by MOUNT-2, 2026-12-10).
- No Trakata or Aqinos lightsaber forms (FORMS-4).
- No 6-DoF space flight or starfighter dogfighting (Ken, 2026-12-13).
- No game files shipped or downloaded. It needs the player's own copy and never touches their original install or
  saves.
- Free and open source.

## How we will know we are there

Each of these is a scene we can run and watch.

1. **First meeting.** Start a new game with "Surprise me" and a companion introduces themselves after the opening.
   Start again: a different person, with a different introduction.
2. **One of the party.** Their portrait is on the party HUD, they level when you do, and they get back up after a
   lost fight.
3. **Honest hands.** Ask for something they can do and it happens. Ask for something they can't and they say so.
4. **No spoilers.** Leading questions about the story's future get nothing they could not know.
5. **A real disagreement.** A choice that crosses one of their convictions draws an objection in character, and
   they raise it again later.
6. **Earned change.** Over a session, persuasion moves one conviction, each roll is visible, and their later
   behaviour reflects it.
7. **Twenty hours ago.** Late in a campaign, ask what you did together on the first planet. They tell you what
   actually happened, and say plainly what they were not there for.
8. **It never happened.** Asked about an event that did not occur, they say they don't remember it.
9. **Their own mind.** In one session they raise a topic of their own, ask about you, and want something you did
   not offer.
10. **Thirty quiet minutes.** Play half an hour without addressing them. They speak a handful of times, never over
    dialogue, and never repeat themselves.
11. **A friend joins.** A friend joins with a join code and plays alongside the companion, and neither path breaks
    the other.
12. **A full planet.** Thirty-two players share one planet with sabers and Force powers in step, and players
    travel between shards without losing their character.

## Open calls

None currently open (Ken settled both companion calls on 2026-12-13: hidden sheet stays private; mind tricks work at a
heavy trust and reactance cost later).
