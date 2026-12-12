"""The record: everything the companion witnessed, kept for the whole campaign.

Append-only. An entry is written once, by code, when something happens, and is never changed
or removed: the database itself refuses UPDATE and DELETE on entries. Summaries and the search
index sit beside the entries and can be rebuilt from them; the entries cannot be rebuilt from
anything, so nothing here ever discards one.

The record follows the save. Each entry carries the campaign's played time. When an earlier
save is loaded the played time goes back; from then on new entries belong to a new branch and
the entries that came after that point on the old branch are hidden, not deleted.
"""
import json
from pathlib import Path
import re
import sqlite3
import threading
import time

KINDS = ('arrival', 'fight', 'fell', 'level', 'party', 'conversation', 'said_player', 'said_self',
         'noted', 'opinion', 'summary', 'story', 'life')
# How the companion knows it: saw it, heard it said, was told by the player, said it, concluded it.
HOW = ('saw', 'heard', 'told', 'said', 'concluded', 'lived')
# A played-time step back larger than this means an earlier save was loaded.
REWIND_SECONDS = 45
# Spoken lines shorter than this are small talk ("Lead on."). They are kept and found by their words, but
# not indexed by meaning: measured with real embeddings, they score as close to a question as a real memory.
SPEECH_WORTH_INDEXING = 48

# Which world a module belongs to, from the game's own module naming.
# Dantooine's modules are named danm13, danm14aa and so on (read from the game's own module list, 2026-11-14: with
# only 'dan_' here, Dantooine was never recognised). 'dan_' is kept for records written from test fixtures.
PLANETS = (('end_', 'the Endar Spire'), ('tar_', 'Taris'), ('danm', 'Dantooine'), ('dan_', 'Dantooine'), ('tat_', 'Tatooine'),
           ('kas_', 'Kashyyyk'), ('manm', 'Manaan'), ('korr_', 'Korriban'), ('lev_', 'the Leviathan'),
           ('unk_', 'the Unknown World'), ('sta_', 'the Star Forge'), ('ebo_', 'the Ebon Hawk'),
           ('m12ab', 'the Ebon Hawk'), ('liv_', 'Yavin Station'))

SCHEMA = '''
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS branches (
    id INTEGER PRIMARY KEY, parent INTEGER, forked_at INTEGER, opened REAL NOT NULL);
CREATE TABLE IF NOT EXISTS fork_limits (
    child INTEGER PRIMARY KEY, last_entry INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    branch INTEGER NOT NULL, played INTEGER NOT NULL, wall REAL NOT NULL,
    kind TEXT NOT NULL, how TEXT NOT NULL,
    planet TEXT NOT NULL DEFAULT '', area TEXT NOT NULL DEFAULT '', module TEXT NOT NULL DEFAULT '',
    people TEXT NOT NULL DEFAULT '[]', text TEXT NOT NULL, source TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS entries_by_time ON entries (branch, played);
CREATE TRIGGER IF NOT EXISTS entries_never_change BEFORE UPDATE ON entries
    BEGIN SELECT RAISE(ABORT, 'the record is append-only: entries are never changed'); END;
CREATE TRIGGER IF NOT EXISTS entries_never_leave BEFORE DELETE ON entries
    BEGIN SELECT RAISE(ABORT, 'the record is append-only: entries are never removed'); END;
CREATE TABLE IF NOT EXISTS vectors (
    entry INTEGER PRIMARY KEY, model TEXT NOT NULL, dims INTEGER NOT NULL, vector BLOB NOT NULL);
'''


def planet_of(module):
    module = (module or '').lower()
    for prefix, name in PLANETS:
        if module.startswith(prefix):
            return name
    return ''


class Record:
    def __init__(self, path):
        self.path = Path(path)
        if self.path.is_symlink():
            raise ValueError('Linked record refused.')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = self._open()
        # Write-ahead logging: a commit no longer waits for a full disk sync, and a power cut can cost
        # the last moments written but cannot corrupt the file.
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=NORMAL')
        with self.lock, self.db:
            self.db.executescript(SCHEMA)
            try:
                self.db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5("
                                "text, people, place, tokenize='unicode61 remove_diacritics 2')")
                self.has_words = True
            except sqlite3.OperationalError:
                self.has_words = False  # this Python's SQLite has no full-text search; recall scans instead
            if not self.db.execute('SELECT 1 FROM branches').fetchone():
                self.db.execute('INSERT INTO branches (id, parent, forked_at, opened) VALUES (1, NULL, NULL, ?)',
                                (time.time(),))
                self.db.execute("INSERT OR REPLACE INTO meta VALUES ('branch', '1')")
        self.branch = int(self._meta('branch', '1'))
        row = self.db.execute('SELECT MAX(played) FROM entries WHERE branch = ?', (self.branch,)).fetchone()
        self.last_played = row[0] if row and row[0] is not None else self._fork_point(self.branch)

    def _open(self):
        """Open the file. A file that is not a readable record is set aside, never written over."""
        try:
            db = sqlite3.connect(self.path, check_same_thread=False)
            db.execute('SELECT name FROM sqlite_master LIMIT 1').fetchall()
            return db
        except sqlite3.DatabaseError:
            aside = self.path.with_name(self.path.name + '.unreadable-' + time.strftime('%Y%m%dT%H%M%S'))
            try:
                db.close()
            except Exception:
                pass
            self.path.rename(aside)
            self.set_aside = aside
            return sqlite3.connect(self.path, check_same_thread=False)

    def _meta(self, key, default=None):
        row = self.db.execute('SELECT value FROM meta WHERE key = ?', (key,)).fetchone()
        return row[0] if row else default

    def _fork_point(self, branch):
        row = self.db.execute('SELECT forked_at FROM branches WHERE id = ?', (branch,)).fetchone()
        return row[0] if row and row[0] is not None else None

    # Time and saves

    def note_played(self, played):
        """Tell the record the campaign's played time. Returns True when an earlier save was loaded."""
        if not isinstance(played, int) or played < 0:
            return False
        with self.lock:
            rewound = self.last_played is not None and played + REWIND_SECONDS < self.last_played
            if rewound:
                with self.db:
                    cursor = self.db.execute('INSERT INTO branches (parent, forked_at, opened) VALUES (?, ?, ?)',
                                             (self.branch, played, time.time()))
                    self.branch = cursor.lastrowid
                    self.db.execute("INSERT OR REPLACE INTO meta VALUES ('branch', ?)", (str(self.branch),))
            self.last_played = played if rewound or self.last_played is None else max(self.last_played, played)
            return rewound

    def last_entry(self):
        with self.lock:
            return self.db.execute('SELECT coalesce(max(id), 0) FROM entries').fetchone()[0]

    def fork(self, parent, played, *, last_entry=None):
        """Begin a new branch of the journey from a point of another: what was written on `parent` up to that second
        of play is remembered on it, and nothing after. A save loaded is this (timeline.py). Returns the new branch."""
        with self.lock, self.db:
            cursor = self.db.execute('INSERT INTO branches (parent, forked_at, opened) VALUES (?, ?, ?)',
                                     (int(parent), int(played), time.time()))
            self.branch = cursor.lastrowid
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('branch', ?)", (str(self.branch),))
            if last_entry is not None:
                self.db.execute('INSERT INTO fork_limits VALUES (?, ?)', (self.branch, int(last_entry)))
            self.last_played = int(played)
            return self.branch

    def new_journey(self):
        """Begin a journey of its own: a branch with nothing behind it, which remembers nothing of the others."""
        with self.lock, self.db:
            cursor = self.db.execute('INSERT INTO branches (parent, forked_at, opened) VALUES (NULL, NULL, ?)', (time.time(),))
            self.branch = cursor.lastrowid
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('branch', ?)", (str(self.branch),))
            self.last_played = None
            return self.branch

    def journey_branches(self):
        """Every branch of the journey the current one belongs to: all that grew from the same beginning."""
        with self.lock:
            parents = dict(self.db.execute('SELECT id, parent FROM branches').fetchall())

        def root(branch):
            while parents.get(branch) is not None:
                branch = parents[branch]
            return branch
        mine = root(self.branch)
        return sorted(branch for branch in parents if root(branch) == mine)

    def known(self, branch):
        with self.lock:
            return bool(self.db.execute('SELECT 1 FROM branches WHERE id = ?', (int(branch),)).fetchone())

    def store_id(self):
        """A name of this record's own, made once: what marks a save as one this companion has been in."""
        with self.lock:
            found = self._meta('store')
            if not found:
                import secrets
                found = secrets.token_hex(4)
                with self.db:
                    self.db.execute("INSERT OR REPLACE INTO meta VALUES ('store', ?)", (found,))
            return found

    def player(self, name=None):
        """Whose journey this is: the player character's name, kept for the journey the current branch belongs to
        the first time it is given. Returns the name kept, or None."""
        with self.lock:
            key = 'player:' + str(self.lineage()[-1][0])
            kept = self._meta(key)
            if not kept and name:
                with self.db:
                    self.db.execute('INSERT OR REPLACE INTO meta VALUES (?, ?)', (key, str(name)[:80]))
                kept = str(name)[:80]
            return kept

    def tagged(self, now=None):
        """Whether this record has ever marked a game as one of its own; now=True notes that it has."""
        with self.lock:
            if now:
                with self.db:
                    self.db.execute("INSERT OR REPLACE INTO meta VALUES ('tagged', '1')")
            return self._meta('tagged') == '1'

    def lineage(self, branch=None):
        """[(branch, latest played time visible on it)], current branch first. None means all of it."""
        chain, branch, limit = [], self.branch if branch is None else int(branch), None
        while branch is not None:
            chain.append((branch, limit))
            row = self.db.execute('SELECT parent, forked_at FROM branches WHERE id = ?', (branch,)).fetchone()
            if not row or row[0] is None:
                break
            limit = row[1] if limit is None else min(limit, row[1])
            branch = row[0]
        return chain

    def _visible(self):
        """SQL condition and parameters selecting the entries this point in the campaign can remember."""
        parts, params = [], []
        # Each child's save may cut its parent off partway through a played second.
        # The restriction also applies to all older ancestors of that parent.
        cutoff = None
        with self.lock:
            for branch, limit in self.lineage():
                terms = ['branch = ?']
                params.append(branch)
                if limit is not None:
                    terms.append('played <= ?')
                    params.append(limit)
                if cutoff is not None:
                    terms.append('id <= ?')
                    params.append(cutoff)
                parts.append('(' + ' AND '.join(terms) + ')')
                row = self.db.execute('SELECT last_entry FROM fork_limits WHERE child = ?', (branch,)).fetchone()
                if row:
                    cutoff = row[0] if cutoff is None else min(cutoff, row[0])
        return '(' + ' OR '.join(parts) + ')', params

    # Writing

    def append(self, kind, text, *, how, played=None, module='', area='', people=(), source=None):
        """Write one entry. There is no way to change or remove it afterwards."""
        if kind not in KINDS or how not in HOW:
            raise ValueError('Unknown kind of memory.')
        text = ' '.join(str(text).split())[:1200]
        if not text:
            raise ValueError('An entry needs words.')
        people = [str(p)[:60] for p in people if p][:12]
        with self.lock:
            if played is not None:
                self.note_played(played)
            when = self.last_played if self.last_played is not None else 0
            planet = planet_of(module)
            with self.db:
                cursor = self.db.execute(
                    'INSERT INTO entries (branch, played, wall, kind, how, planet, area, module, people, text, source) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    (self.branch, when, time.time(), kind, how, planet, area or '', module or '',
                     json.dumps(people), text, json.dumps(source or {})))
                if self.has_words:
                    self.db.execute('INSERT INTO words (rowid, text, people, place) VALUES (?, ?, ?, ?)',
                                    (cursor.lastrowid, text, ' '.join(people), ' '.join(x for x in (planet, area) if x)))
            return cursor.lastrowid

    # Reading

    COLUMNS = 'id, branch, played, wall, kind, how, planet, area, module, people, text, source'

    @staticmethod
    def _entry(row):
        entry = dict(zip(('id', 'branch', 'played', 'wall', 'kind', 'how', 'planet', 'area', 'module',
                          'people', 'text', 'source'), row))
        entry['people'] = json.loads(entry['people'])
        entry['source'] = json.loads(entry['source'])
        return entry

    def count(self, visible_only=True):
        with self.lock:
            if not visible_only:
                return self.db.execute('SELECT COUNT(*) FROM entries').fetchone()[0]
            where, params = self._visible()
            return self.db.execute('SELECT COUNT(*) FROM entries WHERE ' + where, params).fetchone()[0]

    def select(self, *, kinds=None, planet=None, played_from=None, played_to=None, newest_first=True, limit=50, ids=None):
        """Visible entries, filtered. Everything recall and the context packet read goes through here."""
        where, params = self._visible()
        if ids is not None:
            ids = [int(i) for i in ids]
            if not ids:
                return []
            where += ' AND id IN (' + ','.join('?' * len(ids)) + ')'
            params += ids
        if kinds:
            where += ' AND kind IN (' + ','.join('?' * len(kinds)) + ')'
            params += list(kinds)
        if planet:
            where += ' AND planet = ?'
            params.append(planet)
        if played_from is not None:
            where += ' AND played >= ?'
            params.append(int(played_from))
        if played_to is not None:
            where += ' AND played <= ?'
            params.append(int(played_to))
        order = 'DESC' if newest_first else 'ASC'
        with self.lock:
            rows = self.db.execute(f'SELECT {self.COLUMNS} FROM entries WHERE {where} '
                                   f'ORDER BY played {order}, id {order} LIMIT ?', params + [int(limit)]).fetchall()
        return [self._entry(row) for row in rows]

    def about(self, name, *, limit=3):
        """Visible entries about this person, newest first: those that list them among the people in it, or that hold
        their whole name. (Who-you-know, compiler.py stage 3: what the record holds of someone, and nothing else.)"""
        name = ' '.join(str(name or '').split())
        if len(name) < 2:
            return []
        where, params = self._visible()
        with self.lock:
            rows = self.db.execute(f'SELECT {self.COLUMNS} FROM entries WHERE {where} AND (people LIKE ? OR instr(text, ?) > 0) '
                                   f'ORDER BY played DESC, id DESC LIMIT ?',
                                   params + ['%' + json.dumps(name) + '%', name, int(limit)]).fetchall()
        return [self._entry(row) for row in rows]

    def search_words(self, terms, *, limit=40, planet=None, played_from=None, played_to=None):
        """Entries matching any of the words, best first, as (entry, score from 0 to 1)."""
        terms = [t for t in terms if re.fullmatch(r"[\w'-]{2,40}", t)][:24]
        if not terms:
            return []
        where, params = self._visible()
        extra = ''
        if planet:
            extra += ' AND e.planet = ?'
            params.append(planet)
        if played_from is not None:
            extra += ' AND e.played >= ?'
            params.append(int(played_from))
        if played_to is not None:
            extra += ' AND e.played <= ?'
            params.append(int(played_to))
        where = where.replace('branch', 'e.branch').replace('played <=', 'e.played <=').replace('id <=', 'e.id <=')
        with self.lock:
            if self.has_words:
                match = ' OR '.join('"' + t.replace('"', '') + '"' for t in terms)
                columns = ', '.join('e.' + c for c in self.COLUMNS.split(', '))
                rows = self.db.execute(
                    f'SELECT {columns}, bm25(words, 1.0, 2.0, 1.5) FROM words JOIN entries e ON e.id = words.rowid '
                    f'WHERE words MATCH ? AND {where}{extra} ORDER BY bm25(words, 1.0, 2.0, 1.5) LIMIT ?',
                    [match] + params + [int(limit)]).fetchall()
                scored = [(self._entry(row[:-1]), -row[-1]) for row in rows]
            else:
                columns = ', '.join('e.' + c for c in self.COLUMNS.split(', '))
                rows = self.db.execute(f'SELECT {columns} FROM entries e WHERE {where}{extra}', params).fetchall()
                scored = []
                for row in rows:
                    entry = self._entry(row)
                    hay = (entry['text'] + ' ' + ' '.join(entry['people']) + ' ' + entry['planet'] + ' ' + entry['area']).lower()
                    hits = sum(1 for t in terms if t.lower() in hay)
                    if hits:
                        scored.append((entry, float(hits)))
                scored.sort(key=lambda pair: -pair[1])
                scored = scored[:limit]
        top = max((score for _, score in scored), default=0.0)
        return [(entry, score / top if top > 0 else 0.0) for entry, score in scored]

    def entries_with_word(self, word):
        """How many visible entries contain the word. Lets a search tell a telling word from a common one
        by this record's own contents, in whatever language it is written."""
        word = str(word).lower()
        if not re.fullmatch(r"[\w'-]{2,40}", word):
            return 0
        where, params = self._visible()
        with self.lock:
            if self.has_words:
                where = where.replace('branch', 'e.branch').replace('played <=', 'e.played <=').replace('id <=', 'e.id <=')
                return self.db.execute(
                    f'SELECT COUNT(*) FROM words JOIN entries e ON e.id = words.rowid WHERE words MATCH ? AND {where}',
                    ['"' + word.replace('"', '') + '"'] + params).fetchone()[0]
            rows = self.db.execute('SELECT text FROM entries WHERE ' + where, params).fetchall()
        return sum(1 for (text,) in rows if word in text.lower())

    def people_known(self):
        with self.lock:
            where, params = self._visible()
            rows = self.db.execute('SELECT DISTINCT people FROM entries WHERE ' + where + " AND people != '[]'", params).fetchall()
        names = set()
        for (raw,) in rows:
            names.update(json.loads(raw))
        return names

    def planets_visited(self):
        with self.lock:
            where, params = self._visible()
            rows = self.db.execute('SELECT planet, MIN(played) FROM entries WHERE ' + where +
                                   " AND planet != '' GROUP BY planet ORDER BY MIN(played)", params).fetchall()
        return [row[0] for row in rows]

    # The search index by meaning. Rebuildable: these rows may be replaced, the entries may not.

    def without_vectors(self, model, limit=64):
        with self.lock:
            rows = self.db.execute(
                'SELECT e.id, e.text, e.planet, e.area FROM entries e LEFT JOIN vectors v ON v.entry = e.id AND v.model = ? '
                "WHERE v.entry IS NULL AND (e.kind NOT IN ('said_player', 'said_self') OR length(e.text) >= ?) "
                'ORDER BY e.id LIMIT ?', (model, SPEECH_WORTH_INDEXING, int(limit))).fetchall()
        return [dict(id=row[0], text=row[1], planet=row[2], area=row[3]) for row in rows]

    def store_vectors(self, model, dims, vectors):
        """vectors: {entry id: bytes of little-endian float32}."""
        with self.lock, self.db:
            self.db.executemany('INSERT OR REPLACE INTO vectors (entry, model, dims, vector) VALUES (?, ?, ?, ?)',
                                [(int(entry), model, int(dims), blob) for entry, blob in vectors.items()])

    def vectors(self, model):
        """(entry ids, list of vector bytes) for the visible entries indexed with this model."""
        where, params = self._visible()
        where = where.replace('branch', 'e.branch').replace('played <=', 'e.played <=').replace('id <=', 'e.id <=')
        with self.lock:
            rows = self.db.execute('SELECT v.entry, v.vector FROM vectors v JOIN entries e ON e.id = v.entry '
                                   'WHERE v.model = ? AND ' + where, [model] + params).fetchall()
        return [row[0] for row in rows], [row[1] for row in rows]

    def close(self):
        with self.lock:
            self.db.close()
