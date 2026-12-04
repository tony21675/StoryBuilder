from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path


class WriterHelperImportTests(unittest.TestCase):
    def test_writer_qt_import_does_not_load_legacy_tkinter_ui(self):
        repo_root = Path(__file__).resolve().parents[1]
        script = (
            "import sys; "
            "import writer_qt; "
            "assert 'minimal_writer' not in sys.modules; "
            "assert 'tkinter' not in sys.modules"
        )
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            result.returncode,
            0,
            msg=result.stderr or result.stdout or "Writer Qt import failed",
        )


if __name__ == "__main__":
    unittest.main()
