---
id: GUIDE-3
title: Leads That Come to You (Recruiters, Couriers, Comlink Calls, Datapads, Bounty Notices)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: In Progress
labels: enhancement, ux, immersion, quests, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/factions.py, kotor-coop/kotor_player2/dynamic_quests.py, kotor-coop/kotor_player2/story_director.py, kotor-coop/kotor_player2/mmo_comlink.py, kotor-coop/kotor_player2/mmo_progression.py; Ken's requests, 2026-12-10 (#246)
commits: (this branch, see #265)
validation: validation/2026-12-11-guide3-hidden-game-leads.json, validation/2026-12-11-guide3-player2-lead-wording.json, validation/2026-12-11-guide3-blind-player2-testers.json
---

# [GUIDE-3] Leads That Come to You

## Problem

Today the next step of a player's journey mostly lives in menus: the Comlink's 28 screens and its faction-leads list. The galaxy itself rarely reaches out to the player.

## Scope & Target Functions

- **Faction reputation and level milestones** (`factions.py`, `mmo_progression.py`): recruiters seek the player out.
- **Quests and story** (`dynamic_quests.py`, `story_director.py`): leads arrive as couriers, datapads and bounty notices.
- **The Comlink** (`mmo_comlink.py`): becomes a device that receives calls from contacts, not a menu of every system.

## Design & Contracts

A lead is something in the world that points somewhere physical:
- **A recruiter or emissary approaches** the player when they reach a reputation or level threshold, and names where to meet.
- **A courier NPC finds the player** with a message from a contact.
- **A comlink call** from a known contact: a faction officer, a quest giver met earlier, a crew member.
- **A datapad** dropped by an enemy, naming a place or a person.
- **A bounty notice** on the operations board, with a location.

Rules:
- Code decides when a lead fires and where it points. The model, through Player2 or OpenRouter, words it in character.
- Each lead is recorded, so it fires once and can be followed up.
- Leads vary between players and playthroughs, born from what the player did (deeds, faction, places visited).

## Acceptance Criteria

1. Crossing a faction milestone brings a recruiter or a call, naming a real place, without the player opening a menu.
2. Each lead points to a real NPC or place in the galaxy, and following it advances the journey.
3. **Fresh Player2 testers with no instructions** reach a faction and a first quest by following leads. Times and success counts are recorded.

## Negative & Edge-Case Checks

- No lead points to a zone the player can't reach at their level.
- Leads don't stack into spam: a cap applies per hour and per player.
- A lead whose target NPC is dead or gone is re-pointed or withdrawn.
- No lead ever uses a command name or UI instruction.

## Validation

- `pytest` for lead triggers, records and caps.
- A hidden-game run with fresh Player2 testers.

## What was built (2026-12-11)

### `kotor_player2/leads.py` (pure logic, no server state)

**Lead book.** It lives in the player record as `lead_book`, holding leads and fired keys.
- Each trigger has a key and fires once: `level:5`, `rep:republic_fleet:50`, `rank:hunters_lodge:1`, `recruit:<faction>`, `work:first`, `notice:<zone>:<band>`, `datapad:<faction>`.
- Each lead records its id, kind, form, contact, target (zone, place, person), reason, route, the line said, its source (model or fallback) and its status: open → arrived → followed → done, or withdrawn.

**Caps.**
- At most 3 leads an hour per player, at least 3 minutes apart.
- Nothing in a newcomer's first 45 s in a zone, while the greeter and the locals speak.
- A datapad comes at most every 15 minutes, from 10% of kills.

**Where a lead points.**
- Only to a faction the player can join: not a member, not a rival, not excommunicated.
- The player must meet the faction's level and alignment rules: Jedi and Sith from level 8, Jedi at alignment ≥ 35, Sith at ≤ 65, Mandalorians not Force-awakened.
- The target zone must be installed and reachable: a safe zone, or a level band no higher than the player's level + 2.
- **The faction is chosen from the player's deeds:** chronicle traits, alignment, class, standing, and how near its base is, plus some randomness. So two players, or two playthroughs, get different factions.
- Each faction recruits a player at most once.

**Triggers.**
- **First work:** a player with no work yet, 75 s after arriving in a hub with a broker, gets a courier.
- **Rank calls:** a new rank in the player's own faction brings a call to its quartermaster.
- **Standing:** reputation ≥ 50 with a faction the player has not joined brings that faction's envoy or call.
- **Level marks:** K1 levels 3/5/8/11/14/17, more in K2 and combined.
  - The level a character starts at is not counted as earned: its lead calls them a capable newcomer, not someone whose deeds spread.
- **Bounty notices:** someone with finished work and nothing active gets a notice for a reachable bounty, and the board shows that contract.
- **Datapads:** taken from fallen raiders whose camp has an obvious buyer.

**Words.**
- Each kind has a fallback line naming the person, the place and the way there.
- `route_words` gives the way there in the world's terms, e.g. "local transit back to the spaceport, then your ship to Manaan, then local transit to Republic Embassy District".
- A model line is used only if it names the person and the place or planet and has no menu, button, command, key or journal words (`points_to`, `is_clean`). Otherwise the fallback is said and the rejected line is kept on the record.

### `kotor_player2/world_director/leads.py` (`LeadsMixin`)

**When it runs.** It checks every 4 s per player, never in raids or flashpoints.

**How leads arrive.**
- **Safe hubs:** an emissary (a faction envoy) or a courier spawns 6–9 m away, unarmed and neutral, and walks up. It speaks when it arrives.
- **Elsewhere:** the lead is a comlink call.
- **Talking back:** while a messenger waits, the player can talk to them. They know the message and the way there.
- **Leaving:** after 90 s the messenger walks off and its body is removed; it never respawns.
- **Messenger names:** they never share a first name with anyone already in the zone.

**Delivery.**
- Player2 or OpenRouter words each lead through `ai_router.voice_lead`.
- The line comes in private chat, at most two lines.
- If clean, a short bark goes over the messenger, or over the broker for a notice.
- The lead's native journal entry (`journal_to`) says Where, Ask for and Way there.

**Follow-up.**
- **Arriving** in the lead's zone marks it arrived. If its person is gone, it is re-pointed (leader > officer > quartermaster > secret) or withdrawn.
- **Arriving anywhere else** updates the journal's way there from the new zone.
- **Talking to the person** marks it followed. The NPC's prompt then says why the player came, e.g. "came because your people sent an envoy, Jun, to find them".
- **Starting a faction's induction,** or taking work at the board, marks it done.

### Hooks and supporting changes

- **Hooks:**
  - The world tick (`combat_loop._tick_leads`).
  - Mob kills (`_leads_on_kill`).
  - Arrival (`daemon_arrivals`).
  - Induction and contract acceptance (`mmo_progression`).
  - Clicks on a faction NPC or the job board (`_talk_to_hq_npc`, `_open_job_board_menu`).
- **NPC dossier** (`story_director`):
  - `came_because` for the person a lead named.
  - `message` for a messenger.
  - `where` for each active contract: its real place and the way there. Brokers had been inventing places, such as "an old moisture farm east of the Dune Sea".
- **Comlink:** its faction-leads screen opens on "Messages received", which replays the leads. It then lists faction bases by place name, with no zone ids.
- **Arriving and being met** (after blind runs 4 and 5):
  - **The one a lead named calls the player over** (`_due_welcomes`, `_welcome`), once, 10–14 s after the player arrives in their zone and only if the player has not spoken to them yet. The call is a chat line by name, saying where the speaker stands from the player, plus an overhead bark.
  - The words come from Player2 (`voice_lead`, mode `welcome`). They are used only if they are clean and name both the player and the speaker; otherwise the written line is used (`leads.welcome_fallback`).
  - **A leader the lead named invites them in.** When the player came because of a lead and may join, the leader's `INDUCTION AUTHORITY` block tells them to welcome the player, invite them to join in their first words, and propose `start_induction` when the player agrees or asks how (`ailive_compiler._build_induction`).
- **The way there** (after blind runs 2 and 3):
  - Every spaceport hub has a **Local City Transit** kiosk next to its shuttle terminal (`hubs.py`).
  - A lead names the first step the player can see, with a direction (`_first_step_words`).
  - Place names drop menu tags such as "(GenoHaradan)" (`world_news.place_of`).
  - Spoken lines are normalised to plain ASCII punctuation (`leads.plain_text`).

### Tools

- `tools/guide3_hidden_check.py`: the hidden real-game check.
- `tools/guide3_lead_voice_probe.py`: Player2 wording of every lead kind.
- `tools/guide3_lead_testers.py`: the blind Player2 testers.
  - The world is emulated, with the real server in every zone.
  - Travel is real: the transit and docking-bay terminals open the server's own menus, and boarding loads the ship zone with its galaxy map and ramp.
  - Testers carry a comlink and a journal.
  - Leads are switched on or off per run.

## Results (2026-12-11, all Player2 gpt-oss-120b)

### Unit tests

`tests/test_leads.py` has 26 tests covering:
- caps, the settle-in time and real targets;
- unreachable or ineligible factions, once per faction, deeds and variety, and trial orders;
- clean fallbacks, model lines that point wrong, the journal entry, re-pointing and datapad buyers;
- server flows: a courier walks up then speaks, an envoy in a hub versus a call in the field, standing, rank, datapads, arrival and withdrawal, the dossier note, comlink messages and contract routes.

Full suite: 2,349 passed, 6 skipped. The only failures are the 3 known CRLF tests.

### Hidden real game: 8 of 8 checks passed

`tools/guide3_hidden_check.py` ran a dedicated host plus one joining client on Taris Upper City, with no window shown.

1. **The courier lead fired for the newcomer.** Player2 said: "Hey, Newcomer. Paying work's posted at the job board, Upper City South, just south of here. Inspector Garren runs it."
2. **The courier came to the newcomer.** Sollo spawned neutral and walked up to 1.7 m away.
3. **The line arrived after the courier did.** It reached the newcomer's chat about 3 s after the courier's arrival.
4. **The journal had the entry.** The journal tab showed "Word from Sollo" under Active Quests (frame captured).
5. **Following the lead moved it on.** Walking to the broker and using the job board marked it followed; taking a contract ("Murder Case: Republic Informant Dax") marked it done.
6. **The courier left.** It walked off after its stay and its body was removed.
7. **A standing milestone brought an envoy.** Reputation 55 with the Republic brought one, Jun Ralo, who walked up to 2.2 m and said: "Your ship heads to Manaan; from there take local transit to the Republic Embassy District on Manaan. Seek Roland Wann."
8. **A frame was captured** showing the newcomer with the envoy facing her.

### Lead wording: 24 of 24 correct

`tools/guide3_lead_voice_probe.py` ran four rounds of all six kinds: courier with work, envoy, comlink call, rank call, datapad and bounty notice. Every line was Player2's own, named the right person and the place or planet, and passed the clean check.
- Earlier rounds found three slips, all fixed:
  - Callers said "board my ship".
  - A datapad was written as if by the buying faction.
  - "Take your ship" was said when no ship was needed.

### Blind Player2 testers (acceptance 3): met once, in run 6

`tools/guide3_lead_testers.py` sets three fresh Player2 testers loose at level 3, one per hub: Tessa on Tatooine, Brakk on Manaan and Imri on Taris. Each gets 40 turns, and every run is repeated with leads off as a control. Findings are recorded per run in `validation/2026-12-11-guide3-blind-player2-testers.json`.

| Run | Leads delivered (Player2 words) | Found work | Reached the faction's base | Joined a faction | Control (no leads): joined |
|---|---|---|---|---|---|
| 1 | 3 (3) | 2 of 3 | 0 | 0 | 0 of 3 |
| 2 | 3 (3) | 3 of 3 | 0 | 0 | 0 of 3 |
| 3 | 3 (2) | 3 of 3 | 0 | 0 | 0 of 3 |
| 4 | 3 (3) | 3 of 3 | 1 (Tessa) | 0 | 0 of 3 |
| 5 | 3 (3) | 3 of 3 | 1 (Tessa) | 0 | not run |
| 6 | 3 (3) | 3 of 3 | 1 (Brakk) | **1 (Brakk), turn 16, 175 s** | not run |

Every tester found paid work within 3 turns (about 20 s of play), with or without leads. With leads off, none of the 12 control runs joined a faction. What each run taught, and what changed:
- **Run 1.** The envoy's line came 11 s after arrival, buried among four greeter and broker lines; the broker invented directions, and one tester walked into the hub's edge for 30 turns. Leads now wait until the greeter has spoken, and the broker is given the area card.
- **Runs 2 and 3.** Testers were told "take local transit" and walked the hub looking for it. Every spaceport now has a **Local City Transit** kiosk next to the shuttle terminal, and a lead names the first step the player can see ("the Local City Transit, to the east, close by").
- **Run 4.** Tessa followed the envoy on the Local City Transit to the Hunting Lodge and spoke to Fazil, who sent her to the job board instead of inviting her in. A leader the lead named now opens by inviting the player to join, and proposes the induction when they agree.
- **Run 5.** Tessa reached the Lodge again but walked past Fazil to the job board and never spoke to him. The one a lead names now **calls the player over** 10–14 s after they arrive: a line by name, worded by Player2, and an overhead bark.
- **Run 6.** **Brakk joined the Republic by following leads.** The envoy Ivra found him on Ahto West, and he asked her the way. He rode the Local City Transit to the Republic Embassy District, where Roland Wann invited him and started the Republic trial ("Republic: Ahto Kolto Security Sweep"). That took 16 turns and 175 s of play.
  - Wann started the trial on Brakk's first hello, before Brakk said yes. The prompt asks the leader to invite first and start the trial only when the player agrees; the model went ahead.
  - Tessa and Imri spent most of their turns walking into the hub's edges, out of sight of the kiosk.
- **Brakk (runs 4 and 5)** walked 40 m at a time with 12 m of sight and ended far from the hub, then spent 30 turns turning back at the walls. That is a limit of the emulated world (see below), not of the lead.
- **Imri** chose a bounty over the lead in every run. That is a player's choice, and acceptable.

## Limits and open points

- **Acceptance 3 rests on one success in six runs.** In the emulated world most failures were lost walking: straight-line moves of up to 40 m, 12 m of sight, and only "the way ends there" at the hub's edge. In a real hub the kiosk and the people are in view. More runs in the real game would settle it.
- **Leaders may start the trial before the player agrees** (run 6). Joining is still the player's choice: the trial is a quest they can drop.
- **Model lines that name a transit or terminal not standing in the zone** ("Eastwind Transit") are now refused, and the written line is used instead (`leads.invents_a_way`).
- **The job board offers out-of-reach contracts to new players**, marked dangerous, and shows zone ids in some rows: #267.
- **Brokers still invent landmarks** when asked for detail, such as "the cracked stone mound west of the ridge". GUIDE-2's area card covers placed things, not open ground.
- **Datapads are not items for guests.** A guest reads the datapad on the spot (chat plus a journal entry). A real inventory item for guests would need a new engine op; the custom `coopnote` datapad item is host and Free Mode only.
- **The comlink is not yet a call log.** It shows the messages received, but the rest of the comlink is still its old menus (28 screens). Turning it into a device that receives calls is left for a later spec.
- **Blind testers run in an emulated world.** Walking is straight-line with no walls, the sight radius is 12 m, and there is no combat. So contracts cannot be finished there, and levels do not rise during a run. The NPCs, menus, travel and lines are the real server code and the real model.
- **Model slips that remain:**
  - Leads sometimes say "your deeds" to a newcomer who has done little; newcomer leads now give a different reason.
  - The courier once called the board "the Upper City South job board".
