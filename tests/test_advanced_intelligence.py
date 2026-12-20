import ast
import pathlib
import re
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
MAIN_PATH = ROOT / "src" / "main.py"


def load_pure_advanced_functions():
    source = MAIN_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {
        "normalize_evidence_records",
        "normalize_advanced_intelligence",
        "validate_advanced_evidence",
    }
    selected = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    if {node.name for node in selected} != names:
        raise AssertionError("Advanced evidence helper functions are missing.")

    namespace = {
        "re": re,
        "normalize_text": lambda value: "" if value is None else str(value).strip(),
        "normalize_list": lambda value: [
            str(item).strip() for item in value
            if item is not None and str(item).strip()
        ] if isinstance(value, list) else [],
    }
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(MAIN_PATH), "exec"), namespace)
    return namespace


class AdvancedEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.functions = load_pure_advanced_functions()

    def test_exact_quote_and_timestamp_are_verified(self):
        analysis = {
            "en": {
                "advanced_intelligence": {
                    "root_cause_analysis": {
                        "evidence": [{
                            "quote": "curah hujan sangat tinggi",
                            "timestamp": "00:04",
                            "reasoning": "Supports the reported cause."
                        }]
                    }
                }
            }
        }
        stats = self.functions["validate_advanced_evidence"](
            "[00:04] curah hujan sangat tinggi memicu banjir",
            analysis
        )
        self.assertEqual(stats["verified_items"], 1)
        self.assertEqual(stats["rejected_items"], 0)
        self.assertEqual(
            len(analysis["en"]["advanced_intelligence"]["root_cause_analysis"]["evidence"]),
            1
        )

    def test_wrong_timestamp_evidence_is_removed(self):
        analysis = {
            "en": {
                "advanced_intelligence": {
                    "root_cause_analysis": {
                        "evidence": [{
                            "quote": "curah hujan sangat tinggi",
                            "timestamp": "00:09"
                        }]
                    }
                }
            }
        }
        stats = self.functions["validate_advanced_evidence"](
            "[00:04] curah hujan sangat tinggi memicu banjir",
            analysis
        )
        self.assertEqual(stats["verified_items"], 0)
        self.assertEqual(stats["rejected_items"], 1)
        self.assertEqual(
            analysis["en"]["advanced_intelligence"]["root_cause_analysis"]["evidence"],
            []
        )

    def test_advanced_schema_normalizes_expected_sections(self):
        result = self.functions["normalize_advanced_intelligence"]({
            "root_cause_analysis": {
                "primary_cause": "Drainage blockage",
                "contributing_factors": ["Heavy rainfall"]
            },
            "argument_evaluation": [{"claim": "Example claim"}],
            "fact_vs_opinion": [{"statement": "Example", "classification": "fact"}],
            "contradictions": [],
            "knowledge_gaps": ["No independent measurement"]
        })
        self.assertEqual(
            result["root_cause_analysis"]["primary_cause"],
            "Drainage blockage"
        )
        self.assertEqual(len(result["argument_evaluation"]), 1)
        self.assertEqual(len(result["fact_vs_opinion"]), 1)
        self.assertEqual(
            result["knowledge_gaps"],
            ["No independent measurement"]
        )


if __name__ == "__main__":
    unittest.main()
