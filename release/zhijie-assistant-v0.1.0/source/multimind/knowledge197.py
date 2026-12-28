"""One SQLite database per book, one atomic checkpoint per chapter.

A branch shares immutable chapter versions, never a moving pointer to its parent.
Only already structured evidence enters the store. Role views contain no citation text.
"""
from contextlib import closing, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from .timeline197 import Change, Entry, Memory, project, tick
from .world196 import _check_id, _plain, _digest


_SCHEMA = """
CREATE TABLE IF NOT EXISTS identity (
    singleton INTEGER PRIMARY KEY CHECK (singleton=1), book TEXT NOT NULL,
    schema_version INTEGER NOT NULL CHECK (schema_version=1)
);
CREATE TABLE IF NOT EXISTS branch (
    name TEXT PRIMARY KEY, parent TEXT REFERENCES branch(name), fork_version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS chapter (
    id INTEGER PRIMARY KEY, by_branch TEXT NOT NULL REFERENCES branch(name),
    n INTEGER NOT NULL, size INTEGER NOT NULL, source_hash TEXT NOT NULL,
    payload_hash TEXT NOT NULL, UNIQUE(by_branch,n)
);
CREATE TABLE IF NOT EXISTS checkpoint (
    branch TEXT NOT NULL REFERENCES branch(name), version INTEGER NOT NULL,
    chapter_id INTEGER NOT NULL REFERENCES chapter(id),
    PRIMARY KEY(branch, version), UNIQUE(branch,chapter_id)
);
CREATE TABLE IF NOT EXISTS event (
    chapter_id INTEGER NOT NULL REFERENCES chapter(id), seq INTEGER NOT NULL,
    finish INTEGER NOT NULL, story INTEGER, payload TEXT NOT NULL,
    PRIMARY KEY(chapter_id,seq)
);
CREATE INDEX IF NOT EXISTS event_time ON event(chapter_id,finish,story);
"""


def _integer(n, name):
    if tick(n, name) == 0:
        raise ValueError(name)
    return n


def _identity(record):
    # A retry may have a different upstream request or 196 event ID.
    return _digest({k: v for k, v in record.items() if k != "origin"})


class KnowledgeBase:
    MAIN = "original"

    def __init__(self, directory, book: str):
        self.book = _check_id(book, "book")
        self.path = Path(directory) / (sha256(book.encode()).hexdigest() + ".sqlite")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.executescript(_SCHEMA)
            db.execute("INSERT OR IGNORE INTO identity VALUES (1,?,1)", (book,))
            self._check(db)
            db.execute("INSERT OR IGNORE INTO branch VALUES (?,NULL,0)", (self.MAIN,))

    def _check(self, db):
        if db.execute("SELECT book,schema_version FROM identity").fetchone() != (self.book, 1):
            raise ValueError("wrong_database")

    @contextmanager
    def _connection(self, *, write=False):
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            self._check(db)
            yield db

    @staticmethod
    def _head(db, branch):
        _check_id(branch, "branch")
        if not db.execute("SELECT 1 FROM branch WHERE name=?", (branch,)).fetchone():
            raise ValueError("unknown_branch")
        return db.execute("SELECT COALESCE(MAX(version),0) FROM checkpoint WHERE branch=?",
                          (branch,)).fetchone()[0]

    def head(self, branch=MAIN):
        with self._connection() as db:
            return self._head(db, branch)

    def story_head(self, branch=MAIN):
        """Return the greatest committed story-clock value on ``branch``.

        Chapter character offsets are local to each chapter.  Production
        callers can use this value as the base for the next chapter so that
        audience and memory validation remains on one monotonically
        increasing story axis.
        """
        with self._connection() as db:
            head = self._head(db, branch)
            row = db.execute("""
                SELECT COALESCE(MAX(e.story),0)
                FROM checkpoint k JOIN event e ON e.chapter_id=k.chapter_id
                WHERE k.branch=? AND k.version<=? AND e.story IS NOT NULL
            """, (branch, head)).fetchone()
            return int(row[0] or 0)

    def seed_opening(self, changes, memories=()):
        """Separate, immutable book baseline. No source, checkpoint or invented chapter."""
        changes, memories = tuple(changes), tuple(memories)
        if not all(isinstance(c, Change) for c in changes) or not all(
                isinstance(m, Memory) and m.learned == 0 for m in memories):
            raise ValueError("opening_schema")
        record = dict(story=0, changes=[_plain(c) for c in changes],
                      memories=[_plain(m) for m in memories], origin="genesis.opening",
                      evidence=None)
        self._validate([], record)
        payload = json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False)
        with self._connection(write=True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS opening(id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
            previous = self._opening(db)
            if previous == [record]:
                return
            if previous or db.execute("SELECT 1 FROM checkpoint LIMIT 1").fetchone():
                raise ValueError("opening_already_sealed")
            db.execute("INSERT INTO opening VALUES(1,?)", (payload,))

    @staticmethod
    def _opening(db):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='opening'").fetchone():
            return []
        return [json.loads(r[0]) for r in db.execute("SELECT payload FROM opening")]

    def has_opening(self):
        with self._connection() as db:
            return bool(self._opening(db))

    def fork(self, name, *, parent=MAIN, version=None):
        _check_id(name, "branch")
        with self._connection(write=True) as db:
            head = self._head(db, parent)
            if version is None:
                version = head
            if tick(version, "version") > head:
                raise ValueError("future_version")
            if db.execute("SELECT 1 FROM branch WHERE name=?", (name,)).fetchone():
                raise ValueError("branch_exists")
            db.execute("INSERT INTO branch VALUES (?,?,?)", (name, parent, version))
            db.execute("""INSERT INTO checkpoint
                          SELECT ?,version,chapter_id FROM checkpoint WHERE branch=? AND version<=?""",
                       (name, parent, version))
            return version

    @staticmethod
    def _records(db, branch, version, n, offset, story):
        rows = db.execute("""
            SELECT e.payload FROM checkpoint k JOIN chapter c ON c.id=k.chapter_id
              JOIN event e ON e.chapter_id=c.id
            WHERE k.branch=? AND k.version<=? AND (c.n<? OR (c.n=? AND e.finish<=?))
              AND (e.story IS NULL OR e.story<=?) ORDER BY k.version,e.seq
        """, (branch, version, n, n, offset, story))
        return KnowledgeBase._opening(db) + [json.loads(r[0]) for r in rows]

    def matches_source(self, chapter, text, *, branch=MAIN):
        """Verify a coordinator handoff without reading or storing prose in a role packet."""
        with self._connection() as db:
            row = db.execute("""SELECT c.source_hash FROM checkpoint k JOIN chapter c
                ON c.id=k.chapter_id WHERE k.branch=? AND c.n=?""", (branch,chapter)).fetchone()
        return bool(row and row[0] == sha256(text.encode()).hexdigest())

    def pending_handoffs(self, branch=MAIN):
        """Read host-only handoffs durably sealed with this branch's chapters."""
        with self._connection() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chapter_handoff'").fetchone():
                return []
            return [(n, json.loads(data)) for n,data in db.execute(
                "SELECT c.n,h.data FROM chapter_handoff h JOIN chapter c ON c.id=h.chapter_id "
                "WHERE c.by_branch=? ORDER BY c.n", (branch,))]

    def acknowledge_handoff(self, chapter, branch=MAIN):
        with self._connection(write=True) as db:
            db.execute("DELETE FROM chapter_handoff WHERE chapter_id IN "
                       "(SELECT id FROM chapter WHERE by_branch=? AND n=?)", (branch,chapter))

    def append(self, chapter, text, entries, *, expected, branch=MAIN, handoff=None):
        """Atomically seal one complete chapter. Exact retransmission returns its version."""
        _integer(chapter, "chapter")
        tick(expected, "expected")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("empty_chapter")
        records = []
        seen = set()
        for entry in entries:
            if not isinstance(entry, Entry):
                raise TypeError("structured_entry_required")
            ev = entry.evidence
            if ev.book != self.book or ev.chapter != chapter:
                raise ValueError("wrong_source")
            ev.verify(text)
            data = _plain(entry)
            # Keep only locators and digests in indexed memory. No source text in knowledge packets.
            del data["evidence"]["quote"]
            identity = _identity(data)
            if identity not in seen:
                records.append(data)
                seen.add(identity)
        records.sort(key=lambda r: (r["evidence"]["end"], r["evidence"]["start"]))
        source_hash = sha256(text.encode()).hexdigest()
        payload_hash = _digest([source_hash, records])
        with self._connection(write=True) as db:
            head = self._head(db, branch)
            previous = db.execute("""SELECT k.version,c.payload_hash,c.id,c.source_hash FROM checkpoint k
                JOIN chapter c ON c.id=k.chapter_id WHERE k.branch=? AND c.n=?""",
                                  (branch, chapter)).fetchone()
            if previous:
                if previous[1] == payload_hash:
                    return previous[0]
                if previous[3] == source_hash:
                    old = [json.loads(row[0]) for row in db.execute(
                        "SELECT payload FROM event WHERE chapter_id=? ORDER BY seq", (previous[2],))]
                    if (_digest([source_hash, old]) == previous[1] and
                            list(map(_identity, old)) == list(map(_identity, records))):
                        return previous[0]
                raise ValueError("chapter_already_sealed")
            if head != expected:
                raise ValueError("stale_version")
            if chapter != head + 1:
                raise ValueError("chapter_gap")
            cid = db.execute("INSERT INTO chapter(by_branch,n,size,source_hash,payload_hash) VALUES (?,?,?,?,?)",
                             (branch, chapter, len(text), source_hash, payload_hash)).lastrowid
            db.execute("INSERT INTO checkpoint VALUES(?,?,?)", (branch, head + 1, cid))
            if handoff is not None:
                # Private outbox. The commit and its follow-up work succeed or roll back together.
                db.execute("CREATE TABLE IF NOT EXISTS chapter_handoff("
                           "chapter_id INTEGER PRIMARY KEY REFERENCES chapter(id), data TEXT NOT NULL)")
                db.execute("INSERT INTO chapter_handoff VALUES(?,?)",
                           (cid, json.dumps(handoff, ensure_ascii=False, allow_nan=False)))
            if records:
                history = self._records(db, branch, head, chapter, 0, 2**63 - 1)
                for index, record in enumerate(records):
                    self._validate(history, record)
                    history.append(record)
                    db.execute("INSERT INTO event VALUES(?,?,?,?,?)",
                               (cid, index, record["evidence"]["end"], record["story"],
                                json.dumps(record, ensure_ascii=False, allow_nan=False)))
            return head + 1

    @staticmethod
    def _validate(history, record):
        """Check both the effective past and later transitions affected by an insertion."""
        t = record["story"]
        changes = record["changes"]
        ticket = record.get("pending_id")
        if ticket and any(r.get("pending_id") == ticket for r in history):
            raise ValueError("duplicate_pending")
        if record.get("resolves"):
            def fields(items):
                return {(c["subject"], c["kind"], c["key"]) for c in items}
            pending = {r["pending_id"]: r for r in history if r.get("pending_id")}
            closed = {key for r in history for key in r.get("resolves", ())}
            for key in record["resolves"]:
                if key in closed or key not in pending:
                    raise ValueError("unknown_pending")
                if not fields(pending[key]["changes"]) <= fields(changes):
                    raise ValueError("unrelated_resolution")
        actors = {a for c in changes for a in c["audience"]}
        ids = {c["subject"] for c in changes}
        ids.update(c["value"] for c in changes if c["kind"] == "relation")
        for m in record["memories"]:
            actors.add(m["observer"])
            if m["speaker"] is not None:
                actors.add(m["speaker"])
            ids.add(m["subject"])
        known, created = {}, {}
        for r in [*history, record]:
            if r["story"] is not None and not r.get("pending_id"):
                for c in r["changes"]:
                    if c["kind"] == "entity":
                        ident = c["subject"]
                        if ident in known and known[ident] != c["key"]:
                            raise ValueError("identity_conflict")
                        known[ident] = c["key"]
                        created[ident] = min(created.get(ident, r["story"]), r["story"])
        pending_ids = {c["subject"] for c in changes if c["kind"] == "entity"}
        if ids - known.keys() - pending_ids:
            raise ValueError("unknown_entity")
        if any(known.get(a) != "人物" for a in actors):
            raise ValueError("unknown_actor")
        for m in record["memories"]:
            participants = {m["observer"], m["subject"]}
            if m["speaker"] is not None:
                participants.add(m["speaker"])
            if any(i not in created or created[i] > m["learned"] for i in participants):
                raise ValueError("premature_memory")
        if t is None or ticket is not None:
            return
        for c in changes:
            if any(created[a] > dict(c["acquired"]).get(a, t) for a in c["audience"]):
                raise ValueError("premature_audience")
        times = {t}
        for r in [*history, record]:
            if r["story"] is not None and r["story"] >= t:
                times.add(r["story"])
            times.update(c["until"] for c in r["changes"] if c["until"] is not None and c["until"] >= t)
        for at in sorted(times):
            project([*history, record], at, role="world", validate=True)

    def _prefix(self, chapter, story, branch, offset, version):
        tick(chapter, "chapter")
        tick(story)
        with self._connection() as db:
            head = self._head(db, branch)
            if version is None:
                version = head
            if tick(version, "version") > head or chapter > version:
                raise ValueError("outside_read_boundary")
            if chapter == 0:
                opening = self._opening(db)
                if not opening or offset not in (None, 0):
                    raise ValueError("chapter")
                return opening
            size = db.execute("""SELECT c.size FROM checkpoint k JOIN chapter c ON c.id=k.chapter_id
                WHERE k.branch=? AND k.version=? AND c.n=?""", (branch, chapter, chapter)).fetchone()[0]
            if offset is None:
                offset = size
            if tick(offset, "offset") > size:
                raise ValueError("outside_read_boundary")
            return self._records(db, branch, version, chapter, offset, story)

    def view(self, *, chapter, story, role, actor=None, branch=MAIN, offset=None, version=None):
        """Read exactly the sealed prefix; offset counts consumed characters in the final chapter."""
        records = self._prefix(chapter, story, branch, offset, version)
        return project(records, story, role=role, actor=actor)

    def world_and_actors(self, *, chapter, branch=MAIN, story=2**63-1):
        """Read one sealed prefix once, then filter it independently for each character."""
        records = self._prefix(chapter, story, branch, None, chapter)
        world = project(records, story, role="world").packet()
        viewers = {}
        for ident, row in world["entities"].items():
            if row["kind"] != "人物":
                continue
            try:
                viewers[ident] = project(records, story, role="actor", actor=ident).packet()
            except ValueError as exc:
                if str(exc) != "actor_unavailable":
                    raise
        return world, viewers

    def trace(self, subject, key, *, chapter, story, branch=MAIN, offset=None, version=None):
        """Privileged fact lineage for review. Never send this to a role or prompt."""
        history = []
        for record in self._prefix(chapter, story, branch, offset, version):
            for c in record["changes"]:
                if (c["subject"], c["key"]) != (subject, key):
                    continue
                history.append(dict(evidence=record["evidence"], origin=record["origin"],
                                    story=record["story"], kind=c["kind"], value=c["value"],
                                    end=c["end"], until=c["until"], pending_id=record.get("pending_id"),
                                    resolves=record.get("resolves", [])))
        return history

    def audit(self, branch=MAIN):
        """Offline integrity check of the privileged log, independent of role views."""
        with self._connection() as db:
            head = self._head(db, branch)
            hashes = []
            parent, fork = db.execute("SELECT parent,fork_version FROM branch WHERE name=?", (branch,)).fetchone()
            if fork > head or (parent is None) != (branch == self.MAIN):
                raise ValueError("branch_integrity")
            prefix = dict(db.execute("SELECT version,chapter_id FROM checkpoint WHERE branch=? AND version<=?",
                                     (parent, fork)))
            for n, cid, source, expected, version, owner, size in db.execute("""
                SELECT c.n,c.id,c.source_hash,c.payload_hash,k.version,c.by_branch,c.size
                FROM checkpoint k JOIN chapter c
                ON c.id=k.chapter_id WHERE k.branch=? ORDER BY k.version""", (branch,)):
                if version != n or (prefix.get(n) != cid if n <= fork else owner != branch):
                    raise ValueError("branch_integrity")
                entries = []
                for seq, finish, t, payload in db.execute(
                    "SELECT seq,finish,story,payload FROM event WHERE chapter_id=? ORDER BY seq", (cid,)):
                    data = json.loads(payload)
                    ev = data["evidence"]
                    if (seq != len(entries) or data["story"] != t or ev["end"] != finish
                        or finish > size or ev["chapter"] != n or ev["book"] != self.book
                        or ev["digest"] != source):
                        raise ValueError("event_index")
                    entries.append(data)
                if n != len(hashes)+1 or expected != _digest([source, entries]):
                    raise ValueError("chapter_integrity")
                hashes.append(expected)
            if len(hashes) != head:
                raise ValueError("version_integrity")
            opening = self._opening(db)
            return _digest([self.book, hashes, opening] if opening else [self.book, hashes])
