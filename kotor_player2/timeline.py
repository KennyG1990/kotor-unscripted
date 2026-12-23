"""Who they were at every point of the journey, so that a save loaded finds them as they were when it was made.

The owner, 2026-11-14: the companion's memory must be tied to the save file. Different saves must not bleed into
each other; the companion must stay with the player through the whole of a save file; it must survive crashes and
reloads. His case: ten hours played with no save, then a crash. The game comes back ten hours earlier, and a
companion kept outside the game would believe they were ten hours further on.

So nothing about them is kept only "as of now". Each time their state changes it is kept again, stamped with the
game's own count of seconds played, on the branch of the journey it belongs to (the record's branches: a save
loaded begins a new branch from the point it was made at). When the game reports that it stands somewhere else in
the journey, they are put back to the newest state that point can see. Their record of the journey already worked
this way (record.py); this does the same for everything else: who they are, trust, what is owed, what they have set
their heart on, their life as far as written, and their own character as the game keeps it for them.

What the player has set about how the two work together (profile settings) is not part of the journey and is never
taken back.
"""
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time
import zlib

# What belongs to the player and the installation, not to a point in a journey.
KEPT_ACROSS = ('version', 'game_client_id', 'long_memory', 'reads_you', 'speaks_first', 'notices', 'fights', 'heals', 'background', 'joules_cap', 'level_ups', 'equipment',
               'answers', 'answers_moved', 'thoughts', 'thoughts_moved', 'tts', 'stt', 'goal_log')
SLACK_SECONDS = 2          # the game's count going back by more than this means it stands at an earlier point
# A game found this near its beginning, after something else, is a new one. Seen in a hidden game, 2026-11-14: at 90
# a save made a minute and a half into a journey was taken for a new game when it was loaded, and they were made nobody.
NEW_GAME_SECONDS = 10
SCHEMA = '''
CREATE TABLE IF NOT EXISTS states (
    id INTEGER PRIMARY KEY AUTOINCREMENT, branch INTEGER NOT NULL, played INTEGER NOT NULL, wall REAL NOT NULL,
    digest TEXT NOT NULL, data BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS states_by_time ON states (branch, played);
CREATE TABLE IF NOT EXISTS bodies (
    id INTEGER PRIMARY KEY AUTOINCREMENT, branch INTEGER NOT NULL, played INTEGER NOT NULL, wall REAL NOT NULL,
    name TEXT NOT NULL, digest TEXT NOT NULL, data BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS bodies_by_time ON bodies (branch, played);
CREATE TABLE IF NOT EXISTS save_points (
    mark TEXT PRIMARY KEY, branch INTEGER NOT NULL, state_id INTEGER NOT NULL,
    body_id INTEGER NOT NULL, entry_id INTEGER NOT NULL,
    UNIQUE(branch, state_id, body_id, entry_id));
CREATE INDEX IF NOT EXISTS pinned_states ON save_points (state_id);
'''


def journey_part(data):
    """What of a profile belongs to a point in the journey."""
    return {key: value for key, value in data.items() if key not in KEPT_ACROSS}


def _digest(state):
    """The same for two states that differ only in their clock: time passing alone is not a change worth keeping."""
    return hashlib.sha256(json.dumps({k: v for k, v in state.items() if k != 'played'}, sort_keys=True).encode('utf-8')).hexdigest()


def what_happened(played, last, tag, ours, known, tagged_before=False, other_player=False):
    """What the game's report says of where it stands in the journey, set against where they were:
    ('on', None) it goes on from where it was; ('load', branch) it stands at an earlier or another point, on that
    branch; ('new', None) it is another journey.

    played: the game's seconds played. last: the newest second their current branch has seen (None: nothing yet).
    tag: what the save carries, as the engine reports it: 'store.branch' as this program set it, '' for a game with
    none, None for an engine that keeps none (then only the clock can tell). ours: (this store's id, the current
    branch). known: whether a branch id is one of this store's. tagged_before: whether this store has ever set a tag,
    so that a game carrying none is not one of its own."""
    store, branch = ours
    went_back = last is not None and played + SLACK_SECONDS < last
    if tag:
        from_store, _, from_branch = tag.partition('.')
        if from_store != store or not from_branch.isdigit() or not known(int(from_branch)):
            return 'new', None                      # a save this store has never held: nobody of ours is in it
        if int(from_branch) == branch and not went_back:
            return 'on', None
        return 'load', int(from_branch)
    if tag == '' and tagged_before:
        return 'new', None                          # this store marks every game it has been in: this one is new to it
    if other_player or (went_back and played < NEW_GAME_SECONDS):
        return 'new', None                          # by who is played, or by the clock: back at the very beginning
    return ('load', branch) if went_back else ('on', None)


class Timeline:
    def __init__(self, path):
        self.path = Path(path)
        if self.path.is_symlink():
            raise ValueError('Linked timeline refused.')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=NORMAL')
        with self.lock, self.db:
            self.db.executescript(SCHEMA)

    def close(self):
        with self.lock:
            self.db.close()

    def keep(self, branch, played, state):
        """Keep their state as of this second of play on this branch. One that differs from the last kept there only
        in its clock is not kept again. True when it was kept."""
        branch, played, digest = int(branch), int(played), _digest(state)
        with self.lock, self.db:
            last = self.db.execute('SELECT id, played, digest FROM states WHERE branch = ? ORDER BY played DESC, id DESC LIMIT 1',
                                   (branch,)).fetchone()
            if last and last[2] == digest and last[1] <= played:
                return False
            blob = zlib.compress(json.dumps(state).encode('utf-8'), 6)
            if last and last[1] == played and not self.db.execute(
                    'SELECT 1 FROM save_points WHERE state_id = ? LIMIT 1', (last[0],)).fetchone():
                self.db.execute('UPDATE states SET wall = ?, digest = ?, data = ? WHERE id = ?', (time.time(), digest, blob, last[0]))
            else:
                self.db.execute('INSERT INTO states (branch, played, wall, digest, data) VALUES (?, ?, ?, ?, ?)',
                                (branch, played, time.time(), digest, blob))
            # Save creation is invisible here. Any changed second could be the next load target.
            return True

    def _newest(self, table, columns, lineage, played):
        for branch, limit in lineage:
            cap = int(played) if limit is None else min(int(played), int(limit))
            row = self.db.execute(f'SELECT {columns} FROM {table} WHERE branch = ? AND played <= ? ORDER BY played DESC, id DESC LIMIT 1',
                                  (int(branch), cap)).fetchone()
            if row:
                return row
        return None

    def at(self, lineage, played):
        """Their state as that point of the journey can see it: (state, the second it was kept at), or None when
        nothing had been kept by then (they were not there yet). lineage: the record's, current branch first."""
        with self.lock:
            row = self._newest('states', 'data, played', lineage, played)
        return (json.loads(zlib.decompress(row[0]).decode('utf-8')), row[1]) if row else None

    def first_person(self, branches):
        """The earliest state kept on any of these branches in which they exist: (state, the second it was kept
        at), or None. Who the companion of a journey is, when the game stands before they were there."""
        branches = [int(b) for b in branches]
        if not branches:
            return None
        with self.lock:
            # Stream compressed states so finding the first companion does not load a whole campaign.
            rows = self.db.execute('SELECT data, played FROM states WHERE branch IN (' + ','.join('?' * len(branches)) +
                                   ') ORDER BY played, id', branches)
            for data, played in rows:
                state = json.loads(zlib.decompress(data).decode('utf-8'))
                if state.get('sheet'):
                    return state, played
        return None

    def first_body(self, branches, name):
        """Their own character as it was first kept on any of these branches: (whose, the file's bytes), or None."""
        branches = [int(b) for b in branches]
        if not branches:
            return None
        with self.lock:
            row = self.db.execute('SELECT name, data FROM bodies WHERE name = ? AND branch IN (' + ','.join('?' * len(branches)) +
                                  ') ORDER BY played, id LIMIT 1', [name] + branches).fetchone()
        return (row[0], zlib.decompress(row[1])) if row else None

    def keep_body(self, branch, played, name, data):
        """Keep their own character as the game keeps it for them (the file beside their engine), when it has changed."""
        digest = hashlib.sha256(data).hexdigest()
        with self.lock, self.db:
            last = self.db.execute('SELECT digest, name FROM bodies WHERE branch = ? ORDER BY played DESC, id DESC LIMIT 1',
                                   (int(branch),)).fetchone()
            if last and last[0] == digest and last[1] == name:
                return False
            self.db.execute('INSERT INTO bodies (branch, played, wall, name, digest, data) VALUES (?, ?, ?, ?, ?, ?)',
                            (int(branch), int(played), time.time(), name, digest, zlib.compress(data, 6)))
            return True

    def body_at(self, lineage, played):
        """(whose it is, the file's bytes) as that point of the journey can see it, or None."""
        with self.lock:
            row = self._newest('bodies', 'name, data', lineage, played)
        return (row[0], zlib.decompress(row[1])) if row else None

    def count(self):
        with self.lock:
            return self.db.execute('SELECT COUNT(*) FROM states').fetchone()[0]
