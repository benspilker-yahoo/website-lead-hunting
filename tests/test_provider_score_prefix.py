import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from update_visual_scoring_ledger import provider_score_prefix


class ProviderScorePrefixTests(unittest.TestCase):
    def test_each_provider_writes_a_separate_score_master(self):
        expected = {
            "ChatGPT": "",
            "Duck.ai": "DUCKAI_",
            "Jev": "JEV_",
            "NIM": "NIM_",
        }
        for provider, prefix in expected.items():
            with self.subTest(provider=provider):
                self.assertEqual(provider_score_prefix(provider), prefix)


if __name__ == "__main__":
    unittest.main()
