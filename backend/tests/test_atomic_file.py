"""atomic_file.replace_file: a save must survive another process holding state.json open for a moment (Windows)."""

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

from atomic_file import replace_file


class ReplaceFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.path = self.folder / "state.json"
        self.path.write_text("old", encoding="utf-8")
        self.temporary = self.folder / "state.tmp"
        self.temporary.write_text("new", encoding="utf-8")

    def test_plain_replace(self):
        replace_file(self.temporary, self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "new")
        self.assertFalse(self.temporary.exists())

    @unittest.skipUnless(os.name == "nt", "the rename only fails while the file is open on Windows")
    def test_waits_for_a_reader_to_close_the_file(self):
        handle = self.path.open("r", encoding="utf-8")            # the dashboard reading state.json
        threading.Thread(target=lambda: (time.sleep(0.4), handle.close())).start()
        replace_file(self.temporary, self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "new")

    @unittest.skipUnless(os.name == "nt", "the rename only fails while the file is open on Windows")
    def test_gives_up_with_the_error_when_the_file_stays_open(self):
        with self.path.open("r", encoding="utf-8"):
            with self.assertRaises(PermissionError):
                replace_file(self.temporary, self.path, retry_seconds=0.3)


if __name__ == "__main__":
    unittest.main()
