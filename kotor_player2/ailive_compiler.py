"""Precondition-Gated Role-Aware Prompt Compiler (`AILIVE-1` / `SPEC-350` & `SPEC-416-v2`).

Every prompt block declares a deterministic `need(ctx)` predicate returning
`(allowed, skip_reason)`. Capabilities/facts an NPC does not possess (e.g., tariff
control for a random street vendor, or HQ inductions for a bounty broker) are omitted
structurally—reducing prompt length 40-60% and eliminating capability hallucinations—
while mandatory grounding/honesty blocks never drop and never fall back to monolithic
full prompts.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import ailive_cards as cards_mod


@dataclass(frozen=True)
class PromptBlock:
    name: str
    need: Callable[[dict], tuple[bool, str]]
    build: Callable[[dict], str]
    required: bool = False
    priority: int = 50


def _build_identity(ctx: dict) -> str:
    npc = ctx.get('npc') or {}
    card = ctx.get('card') or {}
    traits = card.get('traits') or {'duty': 5, 'suspicion': 5, 'greed': 5, 'nerve': 5}
    return (
        f"You are {npc.get('name', 'Arbiter')} ({npc.get('title', npc.get('role', 'npc'))}, "
        f"role={npc.get('role', 'npc')}, faction={npc.get('faction_id') or 'independent'}) "
        f"in {ctx.get('zone_label', 'Galaxy')} ({ctx.get('planet', 'Core')}). "
        f"Traits[duty={traits.get('duty')},suspicion={traits.get('suspicion')},"
        f"greed={traits.get('greed')},nerve={traits.get('nerve')}]."
        + (f" {npc['message']}" if npc.get('message') else '')
    )


def _build_honesty(ctx: dict) -> str:
    return (
        "GROUNDING RULES: Stay strictly in-character (1-2 crisp KotOR sentences, ASCII only, <=135 chars). "
        "NEVER fabricate items, credits, quests, or authority outside provided blocks; if an action is blocked, "
        "respect server truth. Return valid JSON."
    )


def _build_player_relation(ctx: dict) -> str:
    pl = ctx.get('player') or {}
    card = ctx.get('card') or {}
    pname = str(pl.get('name') or 'Traveller')
    rel = cards_mod.get_player_relation(card, pname)
    tone = ctx.get('tone') or {}
    aff = ', '.join(pl.get('affiliations') or ()) or 'Unaligned'
    deeds = '; '.join((rel.get('deeds') or pl.get('recent_deeds') or ())[-2:]) or 'none'
    came = f" They {pl['came_because']}." if pl.get('came_because') else ''
    tone_part = ''
    if not (bool(ctx.get('live_tone_pending')) and tone.get('source') == 'lexical_fallback'):
        tone_part = f"tone={tone.get('tone', 'neutral')},"
    return (
        f"ADDRESSEE: {pname} (Lv {pl.get('level', 1)} {pl.get('class_key', 'spacer')}, "
        f"{pl.get('alignment_band', 'gray')}, factions={aff}). "
        f"Relation(trust={rel.get('trust', 0)},fear={rel.get('fear', 0)},debt={rel.get('debt', 0)}, "
        f"{tone_part}deeds={deeds}).{came}"
    )


def _need_area_card(ctx: dict) -> tuple[bool, str]:
    if str(ctx.get('area_text') or '').strip():
        return True, ''
    return False, 'no_area_card'


def _build_area_card(ctx: dict) -> str:
    return str(ctx.get('area_text') or '')


def _need_can_induct(ctx: dict) -> tuple[bool, str]:
    npc = ctx.get('npc') or {}
    if str(npc.get('role') or '') == 'leader' and bool(npc.get('faction_id')):
        return True, ''
    return False, 'not_faction_leader'


def _build_induction(ctx: dict) -> str:
    ind = ctx.get('induction_status') or {}
    line = f"INDUCTION AUTHORITY: status={ind.get('status', 'unknown')} ({ind.get('detail', '')[:120]})."
    if ind.get('status') == 'eligible':
        if (ctx.get('player') or {}).get('came_because'):
            # GUIDE-3 blind testers reached the leader a lead named, said they were "ready for work", and were sent to
            # the job board: the person who sent for them never asked them to join.
            line += (" They came because your people sent for them: in your first words welcome them and invite them "
                     "to join; if they agree or ask how, propose start_induction now.")
        else:
            line += " You take recruits: if they ask about joining or belonging, invite them; if they agree, propose start_induction."
    return line


def _need_can_adjust_tariff(ctx: dict) -> tuple[bool, str]:
    npc = ctx.get('npc') or {}
    if bool(ctx.get('can_adjust_tariff')) and str(npc.get('role') or '') in ('quartermaster', 'leader', 'commander'):
        return True, ''
    return False, 'no_tariff_authority'


def _build_tariff(ctx: dict) -> str:
    cur = float(ctx.get('tariff_pct', 0.0) or 0.0)
    owner = str(ctx.get('zone_owner') or 'unclaimed')
    return f"TARIFF AUTHORITY: zone_owner={owner}, current_tariff_delta={cur:+.0f}% (authorized band -15%..+25%)."


def _need_frontier_commander(ctx: dict) -> tuple[bool, str]:
    npc = ctx.get('npc') or {}
    if bool(ctx.get('is_contestable_zone')) and str(npc.get('role') or '') in ('commander', 'officer', 'leader'):
        return True, ''
    return False, 'not_frontier_commander'


def _build_conquest(ctx: dict) -> str:
    owner = str(ctx.get('zone_owner') or 'frontier')
    prog = float(ctx.get('capture_progress', 0.0) or 0.0)
    chal = str(ctx.get('zone_challenger') or 'none')
    return f"WARFRONT STATE: owner={owner}, challenger={chal}, progress={prog:.0f}%."


def _need_active_contract(ctx: dict) -> tuple[bool, str]:
    active = ctx.get('active_quests') or ()
    offers = ctx.get('available_offers') or ()
    role = str((ctx.get('npc') or {}).get('role') or '')
    if active or (offers and role in ('quest_broker', 'leader', 'officer', 'bounty')):
        return True, ''
    return False, 'no_contract_context'


def _build_contracts(ctx: dict) -> str:
    act = [f"[{q.get('archetype')}] {q.get('title')} (has_item={q.get('has_required_item')}"
           + (f", where: {q['where']}" if q.get('where') else '') + ')' for q in (ctx.get('active_quests') or ())[:2]]
    off = [f"{idx}:{o.get('title')}" for idx, o in enumerate((ctx.get('available_offers') or ())[:3])]
    parts = []
    if act:
        parts.append('Active: ' + '; '.join(act))
    if off:
        parts.append('Board: ' + '; '.join(off))
    return 'CONTRACTS: ' + ' | '.join(parts)


def _need_world_news(ctx: dict) -> tuple[bool, str]:
    return (True, '') if ctx.get('world_news') else (False, 'no_world_news')


def _build_world_news(ctx: dict) -> str:
    return (f"WORLD NEWS (true; talk of it if asked what is going on, never invent more): {ctx['world_news']}")


def _need_holds_secrets(ctx: dict) -> tuple[bool, str]:
    ledger = (ctx.get('card') or {}).get('ledger') or ()
    if ledger:
        return True, ''
    return False, 'no_secrets_held'


def _build_secrets(ctx: dict) -> str:
    card = ctx.get('card') or {}
    duty = int((card.get('traits') or {}).get('duty', 5))
    lines = [f"{s.get('tier', 'operational')}:{str(s.get('summary') or '')[:80]}" for s in (card.get('ledger') or ())[-3:]]
    opsec = 'STRICT OPSEC (do not leak operational+)' if duty >= 7 else 'discretion advised'
    return f"SECRET LEDGER ({opsec}): " + '; '.join(lines)


def _need_negotiation(ctx: dict) -> tuple[bool, str]:
    neg = ctx.get('negotiation')
    if isinstance(neg, dict) and neg:
        return True, ''
    return False, 'not_in_negotiation'


def _build_negotiation(ctx: dict) -> str:
    neg = ctx.get('negotiation') or {}
    return (
        f"NEGOTIATION BAND: topic={neg.get('topic', 'terms')}, ask={neg.get('ask_value', 0)} cr, "
        f"floor={neg.get('min_tolerance', 0)} cr, current_offer={neg.get('offer_value', 0)} cr, "
        f"patience={neg.get('patience', 0)}."
    )


def _need_recalled_memories(ctx: dict) -> tuple[bool, str]:
    mems = ctx.get('recalled_memories') or ()
    if mems:
        return True, ''
    return False, 'no_recalled_memories'


def _build_memories(ctx: dict) -> str:
    mems = ctx.get('recalled_memories') or ()
    snippets = [f"({m.get('kind', 'mem')}) {str(m.get('text') or '')[:90]}" for m in mems[:3]]
    return 'RECALLED MEMORY: ' + ' | '.join(snippets)


def _need_receipts(ctx: dict) -> tuple[bool, str]:
    rec = (ctx.get('card') or {}).get('receipts') or ()
    if rec:
        return True, ''
    return False, 'no_rejection_receipts'


def _build_receipts(ctx: dict) -> str:
    rec = (ctx.get('card') or {}).get('receipts') or ()
    lines = [f"{r.get('action', 'op')}:{str(r.get('reason') or '')[:70]}" for r in rec[-2:]]
    return 'PRIOR REJECTIONS (respect these limits): ' + '; '.join(lines)


def _need_sim_witness_context(ctx: dict) -> tuple[bool, str]:
    if str(ctx.get('sim_witness_context') or '').strip():
        return (True, '')
    return (False, 'no_sim_witness')


def _build_sim_witness_context(ctx: dict) -> str:
    txt = ' '.join(str(ctx.get('sim_witness_context') or '').split())
    prefix = 'WITNESSED CHRONICLE: '
    budget = 220 - len(prefix)
    if len(txt) > budget:
        txt = txt[: budget - 3].rstrip() + '...'
    return f'{prefix}{txt}'


DEFAULT_PROMPT_BLOCKS: tuple[PromptBlock, ...] = (
    PromptBlock('identity', lambda _ctx: (True, ''), _build_identity, required=True, priority=100),
    PromptBlock('player_relation', lambda _ctx: (True, ''), _build_player_relation, required=True, priority=95),
    PromptBlock('honesty_grounding', lambda _ctx: (True, ''), _build_honesty, required=True, priority=90),
    PromptBlock('area_knowledge', _need_area_card, _build_area_card, required=False, priority=85),
    PromptBlock('world_news', _need_world_news, _build_world_news, required=False, priority=83),
    PromptBlock('negotiation_band', _need_negotiation, _build_negotiation, required=False, priority=80),
    PromptBlock('sim_witness_context', _need_sim_witness_context, _build_sim_witness_context, required=False, priority=78),
    PromptBlock('faction_induction', _need_can_induct, _build_induction, required=False, priority=75),
    PromptBlock('active_contracts', _need_active_contract, _build_contracts, required=False, priority=70),
    PromptBlock('frontier_conquest', _need_frontier_commander, _build_conquest, required=False, priority=65),
    PromptBlock('tariff_authority', _need_can_adjust_tariff, _build_tariff, required=False, priority=60),
    PromptBlock('secret_ledger', _need_holds_secrets, _build_secrets, required=False, priority=55),
    PromptBlock('recalled_memories', _need_recalled_memories, _build_memories, required=False, priority=50),
    PromptBlock('rejection_receipts', _need_receipts, _build_receipts, required=False, priority=40),
)


def compile_npc_prompt(
    ctx: dict,
    *,
    max_chars: int = 1600,
    blocks: tuple[PromptBlock, ...] | None = None,
) -> dict:
    """Compile a minimal precondition-gated prompt for `ctx` with deterministic skip telemetry."""
    registry = blocks if blocks is not None else DEFAULT_PROMPT_BLOCKS
    limit = max(280, int(max_chars or 1600))
    included: list[tuple[PromptBlock, str]] = []
    skipped_reasons: dict[str, str] = {}

    for blk in sorted(registry, key=lambda b: (-int(b.priority), b.name)):
        allowed, reason = blk.need(ctx)
        if not blk.required and not allowed:
            skipped_reasons[blk.name] = str(reason or 'precondition_false')
            continue
        rendered = ' '.join(str(blk.build(ctx) or '').split())
        if not rendered:
            if not blk.required:
                skipped_reasons[blk.name] = 'empty'
            continue
        included.append((blk, rendered))

    def _assemble(items: list[tuple[PromptBlock, str]]) -> str:
        return '\n'.join(txt for _b, txt in items)

    trimmed_blocks: list[str] = []
    # Never drop required blocks; trim lowest-priority optional blocks cleanly when over max_chars.
    while len(_assemble(included)) > limit:
        opt_idxs = [i for i, (b, _t) in enumerate(included) if not b.required]
        if not opt_idxs:
            break
        drop_idx = min(opt_idxs, key=lambda i: int(included[i][0].priority))
        dropped_blk, _ = included.pop(drop_idx)
        trimmed_blocks.append(dropped_blk.name)
        skipped_reasons[dropped_blk.name] = 'budget_trimmed'

    prompt_text = _assemble(included)
    if len(prompt_text) > limit:
        prompt_text = prompt_text[:limit].rstrip()
    return {
        'system_prompt': prompt_text,
        'included_blocks': [b.name for b, _t in included],
        'skipped_reasons': skipped_reasons,
        'trimmed_blocks': trimmed_blocks,
        'char_count': len(prompt_text),
        'est_tokens': max(1, (len(prompt_text) + 3) // 4),
    }
