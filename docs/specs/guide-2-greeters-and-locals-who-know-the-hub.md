---
id: GUIDE-2
title: Greeters at Arrival and Locals Who Know the Hub
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: In Progress
labels: enhancement, ux, immersion, npc, ailive, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/world_director/hubs.py, kotor-coop/kotor_player2/world_director/respawns.py, kotor-coop/kotor_player2/mmo_server/ai_router.py, kotor-coop/kotor_player2/ailive_compiler.py; #246
commits: (this branch, see #264)
validation: validation/2026-12-11-guide2-hidden-game-greeter.json, validation/2026-12-11-guide2-blind-player2-testers.json
---

# [GUIDE-2] Greeters at Arrival and Locals Who Know the Hub

## Problem

Goal (2026-12-10): the galaxy, not commands, guides players. Today a new arrival gets an `[ARRIVAL]` chat banner and nothing else. Nobody meets them, and nothing in the world tells them where the workbench, quartermaster, faction recruiters or holodeck are. The server knows where it placed each of them (`_spawn_hub_terminals`), but no NPC can tell the player.

## Scope & Target Functions

- **Hub set-up** (`world_director/hubs.py`): place one greeter NPC per hub at the arrival point.
- **Arrivals** (`mmo_server/daemon_arrivals.py`): send each new player to their hub's greeter.
- **NPC conversation** (`mmo_server/ai_router.py`, `ailive_compiler.py`): give hub NPCs an area card.
- **Ambient chatter** (`world_director/npc_barks.py`, `respawns.py`): let it mention nearby places and events.

## Design & Contracts

- **The greeter** is a person in the hub: a dock officer, a fixer or a quartermaster's runner, depending on the planet. It meets each new arrival once, in character. Its words come from an area card built from the hub's real placements: where the workbench, vendors, faction recruiters, holodeck and exits are, and what is dangerous nearby.
- **The area card** is a small block of facts made by code from the server's own state. It goes into every hub NPC's conversation (the grounded NPC prompt), so any local can answer "where can I repair this?" The model words the answer; code supplies the facts.
- **Ambient lines** sometimes mention a nearby place or a current event.
- **No meta text:** no bracketed system banners, no command names, no UI instructions.
- Works with Player2 or OpenRouter. Each NPC has a written fallback line for when no model answers.

## Acceptance Criteria

1. Every hub has a greeter at its arrival point, and each new player hears a greeting that names real nearby places.
2. Asked where something is, a hub NPC answers from the area card, and the answer matches the server's placements.
3. **Fresh Player2 testers with no instructions** find a workbench, a vendor and a faction recruiter. Times and success counts are recorded against a run without greeters.

## Negative & Edge-Case Checks

- A returning player is not greeted again on every login.
- An area card never names a place that isn't in that zone.
- The greeter survives zone resets and is never hostile.
- With no model available, the written fallback still names real places.

## Validation

- `pytest` for area-card building and greeter placement.
- A hidden-game run with fresh Player2 testers, with measured times.

## What was built (2026-12-11)

- `kotor_player2/area_card.py`: the area card. It lists only what the server placed in this zone: terminals, the job-board broker, vendors and hub NPCs, with what each is for. It adds compass directions in words from where the listener stands, the transit exits and the dangerous zones next door. Fourteen named greeters, one per safe planet hub, plus a default. Written fallback lines for the greeting, for directions and for ambient remarks.
- `kotor_player2/world_director/guides.py` (`HubGuidesMixin`):
  - **Greeter:** spawns unarmed and neutral beside the arrival point, comes back if it is lost, and is cleared on zone reset.
  - **Greeting:** each new player is greeted once per hub (the zone goes into `greeted_hubs`). The greeter waits until the newcomer is within 30 m.
  - **Conversation focus:** after a greeting or a click, plain speech goes to that NPC for 75 s while the player stays within 10 m. No keyword is needed.
  - **Ambient remarks:** occasional, about a real nearby place or the current event, never at boot.
- **Prompts:** the grounded NPC prompt carries the card (`area_knowledge` block, priority 85). The greeting (`voice_hub_greeting`) names the newcomer's top three places: crafting, trade and a side to join.
- **Faults the Player2 testers found, now fixed:**
  - Directions were given from the speaker's spot. On a small plaza that turned "north" into "southwest", so they now come from the listener.
  - The Jedi and Sith envoys' joining lead was a `[LORE GATE] ... chat instant-joins ... korr_m35aa` banner. It is now a spoken line naming the master, the place and planet, and the trial.
  - Their prompt said "Not a faction induction recruiter.", which the model repeated aloud. It now holds that spoken line.
  - Job offers were tagged "(title - job board #1)". They now end "It's on the job board: title."

## Results (2026-12-11, all Player2 gpt-oss-120b)

- **Unit tests:** `tests/test_hub_guides.py` (20 tests). Full suite: 2,323 passed, 6 skipped. The only failures are the 3 known CRLF tests.
- **Hidden real game** (`tools/guide2_hidden_check.py`; dedicated host plus one joining client on Taris Upper City, no window shown): 5 of 5 checks passed.
  - The greeter stood 2.3 m from the arrival point, neutral and alive.
  - Its greeting named the workbench, the vendor Larrim and Master Vandar's Envoy.
  - The plain question "where could I get my armour fixed?" got "Head west to the Master Crafting Workbench for repairs." That matches the card's "to the west, close by".
  - "I want to train with the Jedi. Who should I talk to?" named the envoy.
  - A frame was captured from the newcomer's client.
- **Blind testers** (`tools/guide2_blind_testers.py`, acceptance 3): Player2 played a first-time player. It saw only what was within 12 m and was told what it wanted, never where it was. Each of the three hubs (Taris Upper City, Ahto West, Dreshdae) was run with three tester personas, with and without GUIDE-2's greeter and ambient remarks.

  | Condition | Found | Time to all three | Workbench | Vendor | Recruiter |
  |---|---|---|---|---|---|
  | Without greeters | 27 of 27 | 25.4 s, 3.9 turns | 10.7 s | 23.8 s | 12.4 s |
  | With greeters | 27 of 27 | 25.1 s, 4.0 turns | 13.6 s | 21.1 s | 16.6 s |

  Times are simulated walking and talking time, not model latency.
  This run came before the envoy-wording and job-board-line fixes. Afterwards, a separate Player2 probe asked both envoys "are you recruiting?" on Taris and Dreshdae, and each time got the spoken joining line.
- **What the numbers say:** on these hubs everything a newcomer needs stands within about 12 m of the arrival point. Testers found all three in about four turns either way, so the greeter made no measurable difference to finding. Before the direction fix, testers with greeters were slower on Taris (vendor 36 s against 24 s): the greeter's wrong headings sent them the wrong way.

## Limits and open points

- The blind testers run in an emulated world: straight-line walking, no walls, and a 12 m sight radius in place of the camera. The NPCs and their lines are the real server code and the real model.
- In the baseline, local NPCs already knew the area card. Only the greeter and ambient remarks were switched off, which is the comparison the acceptance names.
- Remaining model slips seen in Player2 runs: an envoy once said "we do not enlist" in answer to a looser question, and once named a "dock market" that is not on the card.
- Faction-lead menu rows in the comlink still show zone ids. They are a menu, not speech, and are left for GUIDE-3.
