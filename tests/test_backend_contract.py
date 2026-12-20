import ast
import pathlib
import sys
import types
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]


class BackendCompatibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

        # Cloudflare Workers bindings are not available in GitHub Actions.
        # Stub only the runtime bridge so the FastAPI module can be imported.
        sys.path.insert(0, str(ROOT / "src"))
        workers_stub = types.ModuleType("workers")
        workers_stub.asgi = types.SimpleNamespace(entrypoint=lambda app: app)
        workers_stub.env = types.SimpleNamespace(GEMINI_API_KEY=None)
        sys.modules["workers"] = workers_stub

        import main as backend_main
        cls.backend_main = backend_main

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
        self.assertIn("MAX_MONITORING_REQUEST_BYTES", self.source)
        self.assertIn("MAX_TRANSCRIPT_CHARS", self.source)

    def test_chunked_analysis_carries_limited_prior_context(self):
        self.assertIn("previous_context", self.source)
        self.assertIn("chunk_context_chars = 3000", self.source)
        self.assertIn("CURRENT TRANSCRIPT CHUNK", self.source)

    def test_gemini_model_is_configurable_without_frontend_changes(self):
        self.assertIn('AI_MODEL = "gemini-3.8-flash"', self.source)
        self.assertIn('"GEMINI_MODEL"', self.source)

    def test_gemini_response_text_is_extracted(self):
        response = {
            "candidates": [{
                "content": {"parts": [{"text": '{"ok": true}'}]}
            }]
        }
        self.assertEqual(
            self.backend_main.extract_ai_text(response),
            '{"ok": true}'
        )
        self.assertEqual(
            self.backend_main.parse_ai_json(response),
            {"ok": True}
        )

    def test_youtube_url_validation_uses_exact_hostname(self):
        valid = "https://www.youtube.com/watch?v=8SffxP4cSpk"
        self.assertEqual(
            self.backend_main.normalize_youtube_url(valid),
            valid
        )
        self.assertEqual(
            self.backend_main.normalize_youtube_url(
                "https://youtu.be/8SffxP4cSpk"
            ),
            valid
        )
        self.assertEqual(
            self.backend_main.normalize_youtube_url(
                "https://www.youtube.com/shorts/8SffxP4cSpk"
            ),
            valid
        )
        self.assertEqual(
            self.backend_main.normalize_youtube_url(
                "https://evil.example/youtube.com/watch?v=8SffxP4cSpk"
            ),
            ""
        )

    def test_error_response_uses_real_http_status(self):
        response = self.backend_main.error_response(
            "Invalid request", "validation_error", 422
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn(b'"http_status":422', response.body)

    def test_advanced_fields_and_usage_are_additive(self):
        self.assertIn('"advanced_intelligence"', self.source)
        self.assertIn('"ai_usage"', self.source)
        self.assertIn('"ai_provider"', self.source)


if __name__ == "__main__":
    unittest.main()
