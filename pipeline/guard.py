"""Refuse small groups, and groups that nearly match an earlier answer."""
import json
import pathlib
import threading

from pipeline.research import MIN_COUNT


class Refused(Exception):
    """The query would reveal too much."""


class QueryGuard:
    def __init__(self, history_file: pathlib.Path):
        self.history_file = history_file
        self.lock = threading.Lock()
        saved = json.loads(history_file.read_text()) if history_file.exists() else []
        self.history = [frozenset(group) for group in saved]

    def release(self, patients: set[str]) -> int:
        """Return the count if it is safe to show, and remember the group.

        Two answers whose groups differ by a few people could be subtracted to
        single them out, so the second one is refused.
        """
        group = frozenset(patients)
        if len(group) < MIN_COUNT:
            raise Refused(f"fewer than {MIN_COUNT} patients")
        with self.lock:
            if any(0 < len(group ^ earlier) < MIN_COUNT for earlier in self.history):
                raise Refused("too close to an earlier query")
            if group not in self.history:
                self.history.append(group)
                self.history_file.write_text(
                    json.dumps([sorted(item) for item in self.history]))
        return len(group)
