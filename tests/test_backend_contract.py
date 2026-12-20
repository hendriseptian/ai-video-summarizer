import ast
import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]


class BackendCompatibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_backend_source_parses(self):
        compile(self.tree, "src/main.py", "exec")

    def test_existing_analysis_pipeline_remains_present(self):
        functions = {
            node.name for node in ast.walk(self.tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        expected = {
            "fetch_transcript",
            "analyze_transcript",
            "analyze_large_transcript",
            "build_consistent_analysis",
            "translate_master_to_indonesian",
            "validate_indonesian_translation",
            "monitoring_report",
            "analyze",
        }
        self.assertTrue(expected.issubset(functions))

    def test_cloudflare_workers_ai_call_is_removed(self):
        self.assertNotIn("env.AI.run", self.source)
        self.assertIn("generate_content(", self.source)
        self.assertIn("GEMINI_API_KEY", self.source)

    def test_existing_response_contract_fields_remain(self):
        for field in (
            '"status"', '"video"', '"transcript"', '"ai"', '"processing"',
            '"total_segments"', '"total_chunks"', '"transcript_hash"'
        ):
            self.assertIn(field, self.source)

    def test_transcript_and_request_limits_are_defined(self):
        self.assertIn("MAX_ANALYZE_REQUEST_BYTES", self.source)
        self.assertIn("MAX_TRANSCRIPT_CHARS", self.source)


if __name__ == "__main__":
    unittest.main()
