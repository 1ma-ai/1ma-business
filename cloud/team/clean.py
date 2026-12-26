"""How long things are kept: 30 days all of them, after that the last 100 versions of a file while there is room.

Never removed: the present version, one that is cited, and what an unfinished undo needs.
"""
import itertools
import os
import subprocess
import sys
import time
import traceback

from store import DAYS, days_ago

# The versions of a file that stay while no more than this part of the folder is in use.
VERSIONS, USED = 100, 0.8
# The most rows that leave in one hold of the lock.
PIECE = 1000
# What has been in the trash too long, with all that is in it. What an unfinished undo looks at waits for it.
EXPIRED = """
WITH RECURSIVE needed (id) AS (
  SELECT item FROM undo_item JOIN undo ON undo.id = run WHERE finished IS NULL
  UNION SELECT parent FROM undo_item JOIN undo ON undo.id = run WHERE finished IS NULL AND parent IS NOT NULL
  UNION SELECT parent FROM needed JOIN item USING (id)),
expired (id) AS (
  SELECT id FROM item WHERE trashed < ? AND id NOT IN needed
  UNION SELECT item.id FROM expired JOIN item ON item.parent = expired.id)
"""
CONTENTS = EXPIRED + "SELECT item, number, size, 1 AS goes FROM version WHERE item IN expired"
# What still has a cited version stays, and so do the folders above it.
# DELETE stands first: sqlite3 counts no rows of a statement that begins with WITH.
ITEMS = f"""
DELETE FROM item WHERE id IN ({EXPIRED}
  SELECT id FROM expired WHERE NOT EXISTS (SELECT 1 FROM version WHERE item = expired.id)
  AND NOT EXISTS (SELECT 1 FROM item WHERE parent = expired.id) LIMIT ?)
"""
# A version's age counts from the moment the next one replaced it. Without `goes` it leaves only for the room.
REPLACED = f"""
SELECT * FROM (
  SELECT item, number, size, lag(time) OVER newest AS replaced, row_number() OVER newest > {VERSIONS} AS goes
  FROM version WINDOW newest AS (PARTITION BY item ORDER BY number DESC))
WHERE replaced < ? ORDER BY goes DESC, replaced
"""
# CROSS JOIN starts with the runs so SQLite can look up each target by (run, item).
LEAVES = """
DELETE FROM version WHERE item = ? AND number = ? AND (item, number) NOT IN cited AND NOT EXISTS (
  SELECT 1 FROM undo CROSS JOIN undo_item ON run = undo.id
  WHERE finished IS NULL AND undo_item.item = version.item AND undo_item.version = version.number)
"""


def leave(store, which, before, over):
    """The rows of some versions first, so that nobody finds them, then their files.

    The list may take seconds, so it is read beside the work. What a version is needed for is asked when it leaves.
    """
    with store.beside() as look:
        for piece in itertools.batched(look.execute(which, (before,)), PIECE):
            with store.alone() as db:
                for item, number, size, *_, goes in piece:
                    if (goes or max(over) > 0) and db.execute(LEAVES, (item, number)).rowcount:
                        db.execute("INSERT INTO gone VALUES (?, ?)", (item, number))
                        over[:] = over[0] - size - (1 << 12), over[1] - 1
            store.sweep()


def once(store):
    with store.copy_lock() as free:
        if not free:
            return False
        before, left = days_ago(DAYS), os.statvfs(store.files)
        # Bytes and files in use beyond the part. Counted down, not measured again: a disk may free them later.
        over = [
            (left.f_blocks * (1 - USED) - left.f_bavail) * left.f_frsize,
            left.f_files * (1 - USED) - left.f_favail,
        ]
        with store.alone() as db:
            db.execute("DELETE FROM undo WHERE time < ?", (before,))
            db.execute("DELETE FROM undo_item WHERE run NOT IN (SELECT id FROM undo)")
        leave(store, CONTENTS, before, over)
        removed = True
        while removed:  # what is in a folder goes before it
            with store.alone() as db:
                removed = db.execute(ITEMS, (before, PIECE)).rowcount
                db.execute("DELETE FROM rights WHERE unit <> 'root' AND unit NOT IN (SELECT id FROM item)")
        leave(store, REPLACED, before, over)
        with store.held():
            if store.db.execute("SELECT 1 FROM applied WHERE old").fetchone():
                store.apply()
        return True


def run(store):
    """For as long as the service lives: an hour after its start, then daily, and when something found no room."""
    pause = 3600
    while True:
        store.tight.wait(pause)
        store.tight.clear()
        pause = 3600
        try:
            if subprocess.run(
                ["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                capture_output=True, text=True, timeout=10, check=True,
            ).stdout == "yes\n":
                pause = (24 if once(store) else 1) * 3600
            else:
                print("nothing is cleaned up: the clock is not known to be right", file=sys.stderr, flush=True)
        except Exception as error:
            print(type(error).__name__, *traceback.format_tb(error.__traceback__), file=sys.stderr, flush=True)
        time.sleep(60)
