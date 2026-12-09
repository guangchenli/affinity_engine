import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from emit_screened_lrat import check_artifact, leaf_name


class ReceiptLayout(unittest.TestCase):
    def test_names_match_for_nested_one_command_workspace(self):
        with TemporaryDirectory(dir='/tmp') as base:
            root = Path(base)
            folder = root / 'search' / 'edges' / 'example-0' / 'lower'
            folder.mkdir(parents=True)
            (folder / 'receipt.json').write_text(json.dumps({'status': 'rup_checked', 'root': 2}))
            (folder / 'proof.lrat').touch()
            raw = root / 'input.hex'
            normal = root / 'proof-source'
            resumed = root / 'lean-rebuild-abc' / 'proof-source'
            for output in (normal, resumed):
                output.mkdir(parents=True)
                emitted = check_artifact(folder, output, raw)
                self.assertEqual(emitted.stem, leaf_name(folder))
                self.assertIn(f'namespace AffinityEngine.{leaf_name(folder)}', emitted.read_text())
