"""Share a board through a synced folder (OneDrive, SharePoint, Teams, a
network drive...) so several people can see and edit it at once.

There is no server.  Everything lives next to the board in the shared folder:

    Job.flow                    the board as it was when sharing started (the base)
    Job.flow-sync/
        share.json              which board this is, and when it was shared
        changes-<who>.jsonl     each person's edits, one line per change; only
                                that person ever writes to their file
        people/<who>.json       who has the board open, and when they were last seen

When you edit, Flowboard compares the board with how it was a moment ago and
appends the differences ("task 12: text = ...") to your own changes file.
Every few seconds it reads everyone else's files and merges anything new.
Because nobody writes to anybody else's file, the folder-sync service never
has two versions of the same file to fight over.

Merging is per field and the newest edit wins: if Sam renames a task while
Jo changes its due date, both changes stay; if both rename it, the later
rename wins.  Times are "hybrid logical clocks" (wall time plus a counter and
the person's id), so even clocks that are a little out still give every edit
a single agreed order.  A deleted item stays deleted unless someone re-adds it
later.

New items get ids ending in the person's own two-digit "slot" (e.g. 1207,
1307 for slot 07), so two people can add tasks offline without clashing.

The pure merge functions here (diff, apply_ops, Clock) know nothing about Qt;
SyncSession ties them to a Project and the folder.
"""
from __future__ import annotations

import copy
import json
import os
import random
import time
import uuid
from datetime import datetime, timezone

COLLECTIONS = ("nodes", "edges", "people", "sections", "sprints")
# How each person looks at the board is their own business: these never sync.
PERSONAL_SETTINGS = {"gantt_day_width", "gantt_text_scale", "gantt_start", "gantt_end",
                     "gantt_color_by", "snap", "show_schedule", "show_people", "show_ticks",
                     "box_date_style"}
PERSONAL_FIELDS = {("sections", "collapsed")}     # collapsing a Gantt section is a view choice
SYNC_SUFFIX = "-sync"
PRESENCE_SECONDS = 30           # how often to say "I'm here"
AWAY_SECONDS = 150              # not seen for this long = not here now


def sync_dir(board_path: str) -> str:
    return board_path + SYNC_SUFFIX


def is_shared(board_path: str | None) -> bool:
    return bool(board_path) and os.path.isfile(os.path.join(sync_dir(board_path), "share.json"))


# ============================================================================ clock
class Clock:
    """Hybrid logical clock: 'mmmmmmmmmmmmm-cccc-actor' strings that sort in
    time order, never go backwards, and are unique per person."""

    def __init__(self, actor: str, now=None):
        self.actor = actor
        self.ms = 0
        self.count = 0
        self._now = now or (lambda: int(time.time() * 1000))

    def tick(self) -> str:
        now = self._now()
        if now > self.ms:
            self.ms, self.count = now, 0
        else:
            self.count += 1
        return f"{self.ms:013d}-{self.count:04d}-{self.actor}"

    def observe(self, stamp: str):
        """Move forward past a stamp seen from someone else."""
        try:
            ms, count, _ = stamp.split("-", 2)
            ms, count = int(ms), int(count)
        except ValueError:
            return
        if (ms, count) > (self.ms, self.count):
            self.ms, self.count = ms, count


# ============================================================================ state
def snapshot(data: dict) -> dict:
    """Project.to_dict() -> {collection: {id: item}, "settings": {...}}."""
    out = {c: {item["id"]: copy.deepcopy(item) for item in data.get(c, [])} for c in COLLECTIONS}
    out["settings"] = copy.deepcopy(data.get("settings", {}))
    return out


def to_project_dict(state: dict, next_id: int = 1) -> dict:
    """The other way round, for Project._load_dict()."""
    d = {c: list(copy.deepcopy(state.get(c, {})).values()) for c in COLLECTIONS}
    d["settings"] = copy.deepcopy(state.get("settings", {}))
    ids = [i for c in COLLECTIONS for i in state.get(c, {})]
    d["next_id"] = max([next_id] + [i + 1 for i in ids])
    return d


def diff(old: dict, new: dict) -> list[dict]:
    """The edits that turn snapshot `old` into `new`, without timestamps:
    {"k": collection, "id": id, "op": "set" | "del", "f": field or "*", "v": value}"""
    ops = []
    for c in COLLECTIONS:
        a, b = old.get(c, {}), new.get(c, {})
        for i in b.keys() - a.keys():
            ops.append({"k": c, "id": i, "op": "set", "f": "*", "v": b[i]})
        for i in a.keys() - b.keys():
            ops.append({"k": c, "id": i, "op": "del"})
        for i in a.keys() & b.keys():
            for f, v in b[i].items():
                if a[i].get(f) != v and (c, f) not in PERSONAL_FIELDS:
                    ops.append({"k": c, "id": i, "op": "set", "f": f, "v": v})
    sa, sb = old.get("settings", {}), new.get("settings", {})
    for f, v in sb.items():
        if sa.get(f) != v and f not in PERSONAL_SETTINGS:
            ops.append({"k": "settings", "id": None, "op": "set", "f": f, "v": v})
    return ops


class Merger:
    """Applies timestamped edits to a snapshot; the newest edit of each field wins."""

    def __init__(self, state: dict | None = None):
        self.state = state if state is not None else snapshot({})
        self.stamps: dict[tuple, str] = {}        # (k, id, field) -> stamp of the winning edit
        self.created: dict[tuple, str] = {}       # (k, id) -> stamp it was (re)created
        self.deleted: dict[tuple, str] = {}       # (k, id) -> stamp it was deleted

    def apply(self, op: dict) -> bool:
        """Apply one edit if it's the newest for what it touches; True if it changed anything."""
        t, k, i = op.get("t", ""), op.get("k"), op.get("id")
        if (k == "settings" and op.get("f") in PERSONAL_SETTINGS) or (k, op.get("f")) in PERSONAL_FIELDS:
            return False                           # (from an older version: ignore)
        if k == "settings":
            key = ("settings", None, op["f"])
            if t <= self.stamps.get(key, ""):
                return False
            self.stamps[key] = t
            self.state.setdefault("settings", {})[op["f"]] = copy.deepcopy(op["v"])
            return True
        if k not in COLLECTIONS:
            return False
        coll = self.state.setdefault(k, {})
        if op["op"] == "del":
            if t <= self.deleted.get((k, i), ""):
                return False
            self.deleted[(k, i)] = t
            if self.created.get((k, i), "") > t:
                return False                       # re-added after this delete
            return coll.pop(i, None) is not None
        if op["f"] == "*":                         # (re)create the whole item
            if t <= self.created.get((k, i), ""):
                return False
            self.created[(k, i)] = t
            if self.deleted.get((k, i), "") > t:
                return False                       # deleted after this was added
            item = copy.deepcopy(op["v"])
            old = coll.get(i)
            # fields edited more recently than this creation keep their values
            if old is not None:
                for f in list(item):
                    if self.stamps.get((k, i, f), "") > t:
                        item[f] = old.get(f, item[f])
            coll[i] = item
            for f in item:
                if self.stamps.get((k, i, f), "") < t:
                    self.stamps[(k, i, f)] = t
            return True
        key = (k, i, op["f"])
        if t <= self.stamps.get(key, ""):
            return False
        self.stamps[key] = t
        if i not in coll:                          # deleted (or not seen yet): nothing to change
            return False
        coll[i][op["f"]] = copy.deepcopy(op["v"])
        return True


def apply_plain(state: dict, ops: list[dict]):
    """Apply edits to a snapshot with no timestamp checks (used to carry
    other people's edits into the undo history)."""
    for op in ops:
        k, i = op.get("k"), op.get("id")
        if k == "settings":
            state.setdefault("settings", {})[op["f"]] = copy.deepcopy(op["v"])
        elif k in COLLECTIONS:
            coll = state.setdefault(k, {})
            if op["op"] == "del":
                coll.pop(i, None)
            elif op["f"] == "*":
                coll[i] = copy.deepcopy(op["v"])
            elif i in coll:
                coll[i][op["f"]] = copy.deepcopy(op["v"])


# ============================================================================ journals
class Journal:
    """Reads one person's changes file a bit at a time (only whole lines)."""

    def __init__(self, path: str):
        self.path = path
        self.offset = 0
        self.size = 0

    def read_new(self) -> list[dict]:
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return []
        if size < self.offset:                     # replaced (e.g. tidied up): read it all again
            self.offset = 0
        if size == self.offset:
            return []
        with open(self.path, "rb") as fh:
            fh.seek(self.offset)
            chunk = fh.read(size - self.offset)
        end = chunk.rfind(b"\n")
        if end < 0:
            return []                              # half a line so far: wait for the rest
        self.offset += end + 1
        out = []
        for line in chunk[:end].splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                op = json.loads(line.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue                           # a damaged line: skip it
            if isinstance(op, dict) and "t" in op and "k" in op:
                out.append(op)
        return out


def _json_default(o):
    return o.isoformat() if hasattr(o, "isoformat") else str(o)


# ============================================================================ session
class SyncSession:
    """Keeps one open Project in step with a shared folder.

        s = SyncSession(project, "S:/Jobs/Rig.flow", actor="a1b2c3d4", name="Chris")
        s.start()          # load the base, replay everyone's changes
        ...after each local change:   s.push()
        ...every few seconds:         s.pull()   -> True if others changed something
    """

    def __init__(self, project, board_path: str, actor: str, name: str = "",
                 person: int | None = None, now=None):
        self.project = project
        self.path = os.path.abspath(board_path)
        self.dir = sync_dir(self.path)
        self.actor = actor
        self.name = name
        self.person = person
        self.clock = Clock(actor, now)
        self.merger = Merger()
        self.journals: dict[str, Journal] = {}
        self.last: dict = snapshot({})
        self.own_file = os.path.join(self.dir, f"changes-{actor}.jsonl")
        self.slot = 1
        self.pulled = 0                            # edits merged from others so far
        self._presence_at = 0.0

    # ----------------------------------------------------------- set-up
    @staticmethod
    def share(project, board_path: str):
        """Turn a board into a shared one at `board_path` (in a synced folder)."""
        project.save(board_path)
        d = sync_dir(os.path.abspath(board_path))
        os.makedirs(os.path.join(d, "people"), exist_ok=True)
        info = {"board": uuid.uuid4().hex, "base": os.path.basename(board_path),
                "shared": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "app": "Flowboard", "format": 1}
        with open(os.path.join(d, "share.json"), "w", encoding="utf-8") as fh:
            json.dump(info, fh, indent=2)
        with open(os.path.join(d, "README.txt"), "w", encoding="utf-8") as fh:
            fh.write("This folder keeps a shared Flowboard board in step between people.\n"
                     "Open the .flow file next to it in Flowboard. Don't edit or delete these\n"
                     "files: each changes-*.jsonl file holds one person's edits.\n")

    def board_id(self) -> str:
        try:
            with open(os.path.join(self.dir, "share.json"), encoding="utf-8") as fh:
                return json.load(fh).get("board", "")
        except (OSError, ValueError):
            return ""

    def start(self):
        """Load the base board and everyone's changes, newest edit winning."""
        from . import storage
        os.makedirs(os.path.join(self.dir, "people"), exist_ok=True)
        base = storage.load(self.path)
        state = snapshot(base)
        self.merger = Merger(state)
        ops = []
        for path in self._journal_paths():
            j = self.journals.setdefault(path, Journal(path))
            ops += j.read_new()
        ops.sort(key=lambda o: o["t"])
        for op in ops:
            self.merger.apply(op)
            self.clock.observe(op["t"])
        self.slot = self._pick_slot()
        self.project._load_dict(to_project_dict(self.merger.state, base.get("next_id", 1)))
        self.merger.state = snapshot(self.project.to_dict())    # same shape as later snapshots
        self.project.path = self.path
        self.project.id_slot = self.slot
        self.project._undo.clear()
        self.project._redo.clear()
        self.project.reset.emit()
        self.project.changed.emit()
        self.project._set_dirty(False)
        self.last = snapshot(self.project.to_dict())
        self.say_here(force=True)

    def _journal_paths(self) -> list[str]:
        try:
            names = os.listdir(self.dir)
        except OSError:
            return []
        # any .jsonl counts, including a sync service's "conflict copy" of one
        return sorted(os.path.join(self.dir, n) for n in names if n.endswith(".jsonl"))

    def _pick_slot(self) -> int:
        """A two-digit number nobody else in this folder uses (01-99)."""
        taken = {}
        for who, info in self.others().items():
            if isinstance(info.get("slot"), int):
                taken[info["slot"]] = who
        mine = self._read_presence(self.actor).get("slot")
        if isinstance(mine, int) and taken.get(mine, self.actor) == self.actor and 1 <= mine <= 99:
            return mine
        rnd = random.Random(self.actor)            # stable for this person
        order = list(range(1, 100))
        rnd.shuffle(order)
        return next((s for s in order if s not in taken), order[0])

    # ----------------------------------------------------------- push / pull
    def push(self) -> int:
        """Write my changes since last time to my changes file.  Returns how many."""
        now_state = snapshot(self.project.to_dict())
        ops = diff(self.last, now_state)
        if not ops:
            return 0
        lines = []
        for op in ops:
            op["t"] = self.clock.tick()
            op["a"] = self.actor
            self.merger.apply(op)
            lines.append(json.dumps(op, default=_json_default, separators=(",", ":")))
        os.makedirs(self.dir, exist_ok=True)
        with open(self.own_file, "a", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        j = self.journals.setdefault(self.own_file, Journal(self.own_file))
        j.offset = os.path.getsize(self.own_file)    # my own lines are already applied
        self.last = now_state
        self.project._set_dirty(False)
        return len(ops)

    def pull(self) -> bool:
        """Merge anything new from other people.  True if the board changed."""
        self.push()                                 # my edits first, so they get stamped
        ops = []
        for path in self._journal_paths():
            j = self.journals.setdefault(path, Journal(path))
            new = j.read_new()
            if path == self.own_file:
                continue                            # (only on a fresh start)
            ops += new
        if not ops:
            self.say_here()
            return False
        ops.sort(key=lambda o: o["t"])
        changed = []
        for op in ops:
            self.clock.observe(op["t"])
            if self.merger.apply(op):
                changed.append(op)
        self.say_here()
        if not changed:
            return False
        self.pulled += len(changed)
        p = self.project
        # keep other people's edits when I undo: put them into my undo history too
        for stack in (p._undo, p._redo):
            for k, snap in enumerate(stack):
                st = snapshot(snap)
                apply_plain(st, changed)
                stack[k] = to_project_dict(st, snap.get("next_id", 1))
        keep_next = p._next_id
        merged = to_project_dict(self.merger.state, keep_next)
        mine = p.to_dict()
        for f in PERSONAL_SETTINGS:                # my zoom, date range, text size... stay mine
            if f in mine["settings"]:
                merged["settings"][f] = mine["settings"][f]
        collapsed = {s["id"]: s.get("collapsed") for s in mine.get("sections", [])}
        for s in merged.get("sections", []):
            if s["id"] in collapsed:
                s["collapsed"] = collapsed[s["id"]]
        p._load_dict(merged)
        p._next_id = max(p._next_id, keep_next)
        p.reset.emit()
        p.changed.emit()
        p._set_dirty(False)
        self.last = snapshot(p.to_dict())
        return True

    # ----------------------------------------------------------- presence
    def _presence_path(self, actor: str) -> str:
        return os.path.join(self.dir, "people", f"{actor}.json")

    def _read_presence(self, actor: str) -> dict:
        try:
            with open(self._presence_path(actor), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def say_here(self, force=False, leaving=False):
        now = time.time()
        if not force and not leaving and now - self._presence_at < PRESENCE_SECONDS:
            return
        self._presence_at = now
        info = {"actor": self.actor, "name": self.name, "person": self.person, "slot": self.slot,
                "seen": now, "open": not leaving}
        try:
            os.makedirs(os.path.join(self.dir, "people"), exist_ok=True)
            tmp = self._presence_path(self.actor) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(info, fh)
            os.replace(tmp, self._presence_path(self.actor))
        except OSError:
            pass

    def others(self) -> dict[str, dict]:
        """{actor: presence info} for everyone else who has opened this board."""
        out = {}
        try:
            names = os.listdir(os.path.join(self.dir, "people"))
        except OSError:
            return out
        for n in names:
            if n.endswith(".json") and n[:-5] != self.actor:
                info = self._read_presence(n[:-5])
                if info:
                    out[n[:-5]] = info
        return out

    def here_now(self) -> list[dict]:
        now = time.time()
        return [i for i in self.others().values()
                if i.get("open") and now - float(i.get("seen", 0)) < AWAY_SECONDS]

    def close(self):
        try:
            self.push()
        finally:
            self.say_here(leaving=True)
