import unittest

from app.main import app


class APIContractTests(unittest.TestCase):
    def test_pipeline_routes_are_registered_in_openapi(self):
        schema = app.openapi()
        paths = schema["paths"]
        expected = {
            "/repositories/context",
            "/repositories/ai-analysis",
            "/repositories/generate-test",
            "/repositories/execute-test",
            "/repositories/verify-test",
            "/repositories/reproduce",
        }
        self.assertTrue(expected.issubset(paths))
        for path in expected:
            self.assertIn("post", paths[path])


if __name__ == "__main__":
    unittest.main()
