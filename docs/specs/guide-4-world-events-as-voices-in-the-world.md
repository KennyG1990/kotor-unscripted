---
id: GUIDE-4
title: World Events and Banners Become Voices in the World
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: In Progress
labels: enhancement, ux, immersion, world, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/world_director/clock.py, kotor-coop/kotor_player2/world_director/world_events.py, kotor-coop/kotor_player2/mmo_events.py, kotor-coop/kotor_player2/mmo_krayt.py, kotor-coop/kotor_player2/mmo_server/daemon_messages.py; Ken's requests, 2026-12-10 (#207, #246)
commits: (this branch, see #266)
validation: validation/2026-12-11-guide4-hidden-game-world-cues.json, validation/2026-12-11-guide4-player2-news-wording.json, validation/2026-12-11-guide4-blind-boss-finders.json
---

# [GUIDE-4] World Events and Banners Become Voices in the World

## Problem

Events still reach players as bracketed chat banners: `[WORLD EVENT]`, `[WORLD BOSS]`, `[KRAYT HUNT]`, `[WORLD TIME]`. A banner is the game talking to the player, not the world.

## Scope & Target Functions

- **Announcements:** `world_director/clock.py` (`broadcast_world_event`, `broadcast_world_clock`).
- **Event sources:** world bosses and rifts (`world_director/world_events.py`), galaxy events (`mmo_events.py`), the krayt hunt (`mmo_krayt.py`).
- **Message routing:** `mmo_server/daemon_messages.py`.

## Design & Contracts

Each event gets world cues instead of a banner:
- **Physical cues:** the ground shaking, distant roars, smoke or sirens. Use the engine's existing effects and sounds; anything new to the engine is a do-nothing-unless-called option.
- **NPC talk:** hub NPCs and greeters (GUIDE-2) talk about the event, worded by the model from facts code supplies (what, where, how long).
- **Comlink calls:** a contact calls the player about an event in their region (GUIDE-3).
- **The boss health bar** appears when a player is near the boss.

Server admins still see the raw event lines through RCON.

## Acceptance Criteria

1. No bracketed event banner reaches players. Each event is carried by at least one physical cue and NPC talk.
2. The krayt hunt is noticeable before it surfaces, through tremors and NPC talk in Anchorhead and the Sand People camps.
3. **Fresh Player2 testers** notice a world boss and find it from world cues alone. Success counts and times are recorded.

## Negative & Edge-Case Checks

- Cues are local: a player on another planet isn't shaken by Tatooine's krayt.
- NPC talk about an event stops when the event ends.
- Overlapping events don't drown each other out: the cues are prioritised.
- With no model available, NPCs use written fallback lines.

## Validation

- `pytest` for event-to-cue routing.
- A hidden-game run with Player2 testers, with frames captured of each cue.

## What was built (2026-12-11, first slice)

### `kotor_player2/world_news.py` (pure logic)

- **A news item** is facts, not words to say: kind (krayt, boss, flashpoint, galaxy event, rift, conquest), zone, planet, place name, phase, what is happening, who, where it stands, when it lapses, and whether it is galaxy-wide.
- **Where it is felt** (`reach`): `here` (its zone), `near` (the krayt's Dune Sea reaches Anchorhead, the Hunting Lodge and the Sand People enclave), `planet`, `galaxy` (only galaxy-wide news), or not at all.
- **Tremors** (`tremor_for`) use the engine's own camera shakes, visualeffects.2da rows 6002 (heavy, 1 s, no model) and 6003 (light). They replicate to guests through the existing `vfx` op.
  - The krayt shakes its whole zone hard, and the zones next to it lightly, while it stirs and rises.
  - A boss is felt by its footfalls: heavy within 45 m, light within 120 m, nothing beyond. So the ground itself leads a player to it.
  - Nobody on another planet is shaken.
- **Spoken cues** (`cues_for`): locals talk of anything that reaches their zone; a contact calls about news on the same planet. Galaxy-wide news is talked of everywhere and calls nobody.
- **Priority** (`lead_item`): when news overlaps, the krayt leads, then bosses, flashpoints, invasions, rifts, and territory news last.
- **Written words** for when no model answers: short remarks (at most 72 characters, the overhead line's limit) and calls. A boss in the same zone gets a remark that points its direction from where the local stands.
- **Checks on the model's words**: a remark or call is used only if it is clean (no command or UI words) and names the place; a call that names the way there must give the steps in the right order.
- **Shared between shards** (`WorldNews`): a small file in the server's state folder, written atomically. A local in Anchorhead knows the krayt is stirring in the Dune Sea, though the Dune Sea is another shard. News lapses on its own; an ended event is talked of as over for 90 s, then not at all.

### `kotor_player2/world_director/world_cues.py` (`WorldCuesMixin`)

- `world_event(kind, phase=, what=, zone_id=, key=, name=, pos=, ...)` records the news, sends the raw line to the admin event list (RCON), and starts the cues. The same news kept fresh (same phase, same facts) brings no new words and no new jolt.
- **Each tick:** players feel tremors 35–75 s apart, as strong as the nearest event warrants; a contact on the planet calls once per event, 8–20 s after the news reaches them, never in a newcomer's first 45 s, at most one event call per player per 4 minutes, and never about a zone above the player's reach.
- **The model words it** (`ai_router.voice_news`): once per phase, three remarks locals use in passing, stored on the shared news so every shard's locals say the same things; and each comlink call. Both run through the async queue, with the written lines as fallback.
- **Locals know it:** GUIDE-2's overheard remarks prefer the leading news; grounded NPC talk gets a `WORLD NEWS` block with what, where (a direction when it is in the same zone) and the way there.

### Event sources moved off banners

- `broadcast_world_event` (`world_director/clock.py`) takes the facts as keywords, logs the raw text for admins, and posts news. It no longer calls the cluster's broadcast callback, so no `[WORLD EVENT]` banner reaches any shard. `sandbox_cluster.py` (Antigravity's lane) is untouched; its broadcast method is simply no longer called (noted on #155).
- **Krayt** (`mmo_krayt.py`): alerts, opening, surfacing, the kill, an escape, an unanswered hunt and a stop are phases of one news item per hunt (stirring → open → surfaced → fallen / gone / called off).
- **World bosses** (`world_director/world_events.py`, `combat_loop.py`): a spawn is news with the boss's position, refreshed about once a minute while it lives; a surge or a new fight phase is "fighting"; its fall is "fallen". Each hero is told privately what they took, instead of a zone-wide loot banner.
- **Invasions** (`mmo_events.py`): landing, reinforcements and the commander are "fighting" news at the landing point; the end is "over" or "withdrawn". Participants are told privately where the salvage cache is; the cache's loot line is private.
- **Revan** (`flashpoint.py`) and **territory** (`conquest.py`): galaxy-wide news with plain facts; a rally warrant is local news.
- **Holocron rifts** (`world_director/world_events.py`, second slice): an opening, a claim and a drop are news at the rift; a capture is "over". The one who claims it is told the rules privately, and each hero is told privately what they took. Asking after the rift, and a refused claim, are answered to that player alone in plain words.

### Calls invite fighters (second slice)

Blind testers in the first finder run heard Player2 calls such as "Stay clear, it's dangerous" and "Stay hidden", and never went. A call exists to bring fighters in, so:
- The call prompt now says the contact calls because the player can fight: hunters are heading out, and the player could make the difference. It must never tell them to stay away or hide.
- A call that still warns the player off (`world_news.warns_off`) is replaced by the written one, which now says fighters are heading out and the player could help.

### Calls say the way there (second slice)

In the second finder run, krayt testers felt the tremors and asked a local, who told them the way. They walked past the transit anyway, and neither Player2 call had said how to get there. So:
- **A call about a place elsewhere must say the way** (`world_news.names_the_way`): if the route uses a transit, shuttle or ship, the call must name it. Otherwise the written call is used.
- **Calls get the first step the player can see**, as leads do: "the Local City Transit, to the east, close by". The written call ends with it: "Take local transit to the Dune Sea, from the Local City Transit, to the east, close by."
- **A call that names a transit or terminal not standing in the zone is refused** (`leads.invents_a_way`). Player2 once said "Take the East Dune Transit", and Tatooine has none. The same check now guards GUIDE-3's lead lines.

### Calls guide you in once you arrive (third slice)

In the fourth finder run, all three boss testers reached the Lower City and none found the Enforcer. A Player2 local in the Upper City had said "take transit southward". One tester read that as a direction and walked 230 m south, away from the boss. The call that reached her in the Lower City said only "get there now". So:
- **A call to a player already in the event's zone gives the heading from where they stand.** The written call says "You're close: it's to the northeast, across the plaza from where you stand." A Player2 call must give that heading and no other (`world_news.says_heading`); otherwise the written call is used.
- **A player called from elsewhere gets a short follow-up after arriving**, a few seconds after they enter the zone. It is exempt from the 45 s settle and the four-minute gap between calls, and comes once per event.

## Limits and open points (first slice)

- **No sounds yet.** The sandbox has no op to play a sound; distant roars and sirens need a new engine op (do-nothing-unless-called), with the smoke and friend-seat checks after it. Filed as #269.
- **Fight callouts are plain words now (#268).** Players hear what they see, and admins keep the raw bracketed line with its numbers:
  - **The krayt:** "The krayt rears toward Aria, spitting poisonous saliva. Step aside!" and "A plate of the krayt's hide cracks away: two layers of hide are left."
  - **A world boss's Force Ward and combos:** "Aria and Lyra strike as one (Shatterpoint) and shatter the Swoop Syndicate Enforcer's Force Ward!"
  - **Every raid and flashpoint line** passes through `flashpoint.fp_say`. It drops the bracket tags, keeping the meaning where the tag carries it ("Not enough of you stood together: ..."), strips number asides such as "(900 dmg)" and "(cost 2, 1/3 pts left)", and turns shouting into ordinary capitals.
  - These are written transformations of the old lines, not words from the model. A later pass could give the raid bosses their own barks.
- **System replies remain.** Loot, death recap, medbay, PvP, crafting and holodeck lines answer a player's own action; they are not event banners.
- **Admin replies remain.** `[WORLD TIME]` answers only the admin's own `!settime`.
- **Grounded talk can still warn players off.** In run 5 a Marshal said "best avoid that alley". Calls are checked for this; ordinary NPC talk is not.
- **The direction call has no blind evidence yet.** In run 5 both finders found the boss within seconds of arriving, before any call. Unit tests cover it.

## Results (2026-12-11)

### Acceptance 1 and 2

**Hidden real game, world boss, 8 of 8 checks passed** (`tools/guide4_hidden_check.py`, `validation/2026-12-11-guide4-hidden-game-world-cues.json`):
- Event lines reach only the admins' list.
- The boss is news, and Player2 words what locals say about it.
- The player is shaken hard within 45 m of it, and frames show the whole view move.
- A local remarks on it overhead, and a local answers from the news when asked.
- A contact's call, worded by Player2, names the place.
- Talk of the boss stops after it falls.

**The krayt before it surfaces** is not covered by the hidden run. Two other sources show it:
- **Unit tests:** the stirring krayt is felt, remarked on and called about in Anchorhead, with no banner.
- **Blind finders:** all 8 krayt testers with cues felt tremors in Anchorhead (2 to 5 each). Each also heard a local, or a contact's call, about the Dune Sea.

### Player2 wording, three rounds

Rounds were run with `tools/guide4_news_voice_probe.py` on gpt-oss-120b (`validation/2026-12-11-guide4-player2-news-wording.json`).
- **Round 1** found menu tags in place names and invented meet-ups.
- **Round 2:** every remark was clean, and 12 of 12 calls were clean and named the place.
- **Round 3:** 8 of 8 calls were worded by Player2, invited the player and said the way. Two named a transit that does not exist; such lines are now refused.

### Acceptance 3: blind Player2 finders

Fresh Player2 testers (`tools/guide4_boss_finders.py`, `validation/2026-12-11-guide4-blind-boss-finders.json`) started at a hub with a world event elsewhere:
- a Swoop Syndicate Enforcer roaming the Taris Lower City, or
- the krayt stirring in the Dune Sea.

Each tester was told only to find something big and dangerous, and had 30 turns. A tester found it by coming within 30 m. The emulated world walks in straight lines, sees 12 m (30 m for a boss) and has no combat.

| Run | Change before the run | Boss, with cues | Krayt, with cues | Without cues |
|---|---|---|---|---|
| 1 | first slice | 0 of 2 | - | 0 of 3 |
| 2 | calls invite fighters | 1 of 2 (turn 17, 143 s) | 0 of 2 | 0 of 4 |
| 3 | calls say the way | 2 of 3 (turns 27, 14; 224 s, 156 s) | 1 of 3 (turn 5, 77 s) | - |
| 4 | invented transits refused; harness holodeck bout ends | 0 of 3 | 3 of 3 (turns 14, 23, 9; 122 s, 256 s, 109 s) | - |
| 5 | calls give the heading in the event's zone | 2 of 3 (turns 7, 8; 96 s, 104 s) | - | - |

- **With cues: 9 of 21 found.** The finds averaged 13.8 turns and 143 simulated seconds.
- **Without cues: 0 of 7.**
- **After all fixes (runs 4 and 5): 5 of 9.**

Every find began with a cue:
- a tremor felt at a hub;
- a local's remark or answer naming the place and the way;
- a contact's call.

The misses had three causes:
- Testers walked away from a boss inside its zone (run 4, which led to the heading call).
- Testers chased the harness's holodeck practice fight (run 3).
- A tester stayed in menus and never left the hub (run 5).

**Status: acceptance 3 is met with these limits.**
- Testers find world events from cues alone, and never without them.
- The boss is found less reliably than the krayt (5 of 13 against 4 of 8).
- The emulated walking is cruder than the real game.
