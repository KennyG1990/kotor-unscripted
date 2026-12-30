"""What goes into each Player2 call, and why (AiLive SPEC-912, translated for one companion).

Stage 1 (2026-11-23): every call is traced, nothing changes. A call's messages are cut into their sections by the
headings the prompts already use ("WHO YOU ARE", "OBSERVED NOW (...)", "WHAT JUST HAPPENED"), and each section's size is
written to a local log with the call type, which situational rules went in and which stayed out, how many memories were
recalled, what the model counted, and how long it took. tools/prompt_sizes.py reads the log. The words themselves are
never logged: only names and sizes (the player's lines stay on this PC in their own logs).
"""
import json
from pathlib import Path
import re
import threading
import time

TRACE_NAME = 'prompt-trace.jsonl'
TRACE_LIMIT = 4 * 1024 * 1024       # bytes; the log is moved aside to .old once past this, so it never grows for ever
# Per-call character allowances for the assembled system packet (stage 2, SPEC-912 9.3). Kept sections never drop;
# optional sections drop lowest rank first (era flavour -> full life summary -> recent inner echoes) when a busy turn
# crosses its call's ceiling, and what dropped is logged in prompt-trace.jsonl.
ALLOWANCES = dict(
    companion_decision=19600,
    companion_talk=21000,
    companion_read_and_answer=20500,
    companion_level=12000,
    companion_gear=11000,
    companion_appraisal=11000,
    companion_opening=12000,
    companion_ship_talk=12000,
    companion_diary=13000,
    companion_pazaak=10000,
    companion_duel_lesson=10000,
    companion_loyalty=10000,
    companion_party_view=10000,
    companion_bench=10000,
    companion_trade=10000,
    companion_jedi_lesson=9500,
    companion_jedi_class=9500,
    companion_force_bond=9500,
    companion_part_ways=7500,
    companion_conviction=6500,
    companion_epilogue=6500,
    companion_legend_cameo=5500,
    companion_party_banter=5000,
    companion_homecoming=5000,
)
_HEADING = re.compile(r"^([A-Z][A-Z0-9' ,:\-]{2,}[A-Z0-9])(\s*\(.*\))?\s*:?\s*$")
_lock = threading.Lock()


def allowance(call):
    """The character allowance for this call's system packet, or None when unbounded."""
    return ALLOWANCES.get(call)


def heading(line):
    """The section a line opens, or None: a line in capitals, maybe with a note in brackets after it."""
    match = _HEADING.match(line.strip())
    if not match or len(match.group(1).split()) > 12:
        return None
    return match.group(1).strip()


def sections(messages):
    """[(role: section, characters)] for a call's messages, in order. Text before a message's first heading counts as
    its opening."""
    out = []
    for message in messages or []:
        role = message.get('role', '?')
        name, size = 'opening', 0
        for line in str(message.get('content') or '').split('\n'):
            found = heading(line)
            if found:
                if size:
                    out.append((role + ': ' + name, size))
                name, size = found, len(line) + 1
            else:
                size += len(line) + 1
        if size:
            out.append((role + ': ' + name, size))
    return out


class Packet:
    """A prompt built from named sections, in order (stage 2). Each section is kept always (the rules, who they are,
    the present, what has passed between them, the answer's shape) or may be dropped when the call is over its
    allowance, lowest rank first (flavour before low-ranked memories; SPEC-912 9.3). What was left out, and why, goes
    into the trace: a section dropped for room is not one they never knew."""

    def __init__(self, call, budget=None):
        self.call, self.budget = call, budget
        self.parts, self.skipped = [], []

    def add(self, name, text, *, keep=True, rank=0):
        if not text:
            self.skipped.append([name, 'empty'])
            return self
        self.parts.append(dict(name=name, text=text, keep=keep, rank=rank))
        return self

    def skip(self, name, reason):
        self.skipped.append([name, reason])
        return self

    def render(self):
        parts = list(self.parts)
        if self.budget:
            for part in sorted((p for p in parts if not p['keep']), key=lambda p: p['rank']):
                if sum(len(p['text']) for p in parts) <= self.budget:
                    break
                parts.remove(part)
                self.skipped.append([part['name'], 'over the allowance'])
        self.parts = parts
        return ''.join(p['text'] for p in parts)

    def trace(self):
        return dict(packet=[[p['name'], len(p['text'])] for p in self.parts], skipped=list(self.skipped),
                    budget=self.budget)


def trace_path(root):
    return Path(root) / 'local' / 'player2' / TRACE_NAME if root else None


def write(path, entry):
    """One line of the log; a fault never stops a call."""
    if path is None:
        return
    try:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > TRACE_LIMIT:
                path.replace(path.with_suffix('.jsonl.old'))
            with path.open('a', encoding='utf-8') as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + '\n')
    except Exception:
        pass


def entry(name, messages, *, seconds=None, usage=None, model=None, ok=True, extra=None):
    parts = sections(messages)
    made = dict(at=time.strftime('%Y-%m-%dT%H:%M:%S'), call=name, ok=bool(ok), chars=sum(size for _, size in parts),
                sections=[[section, size] for section, size in parts], model=model,
                prompt_tokens=(usage or {}).get('prompt_tokens'), completion_tokens=(usage or {}).get('completion_tokens'),
                seconds=None if seconds is None else round(seconds, 2))
    made.update(extra or {})
    return made


def read(path):
    """Every entry in the log (and its older half), oldest first."""
    rows = []
    for one in (path.with_suffix('.jsonl.old'), path):
        if one.exists():
            for line in one.read_text(encoding='utf-8').splitlines():
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    return rows
