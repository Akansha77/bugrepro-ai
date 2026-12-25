import unittest

from fastapi import HTTPException

from app.main import RepositoryRequest, clone_repository_endpoint, validate_github_url


class RepositoryUrlValidationTests(unittest.TestCase):
    def test_accepts_standard_public_repository_urls(self):
        self.assertEqual(
            validate_github_url("https://github.com/owner-1/project.py.git"),
            ("owner-1", "project.py"),
        )
        self.assertEqual(
            validate_github_url("https://www.github.com/owner/project"),
            ("owner", "project"),
        )

    def test_rejects_ambiguous_or_unsafe_url_forms(self):
        invalid_urls = (
            "http://github.com/owner/project",
            "https://github.com.evil.example/owner/project",
            "https://user@github.com/owner/project",
            "https://github.com:443/owner/project",
            "https://github.com/owner%2fother/project",
            "https://github.com/../project",
            "https://github.com/owner/project?download=1",
            "https://github.com/owner/project#readme",
        )
        for url in invalid_urls:
            with self.subTest(url=url):
                with self.assertRaises(HTTPException):
                    validate_github_url(url)

    def test_rejects_excessively_long_url(self):
        with self.assertRaises(HTTPException):
            validate_github_url("https://github.com/owner/" + "x" * 3000)

    def test_clone_endpoint_maps_upstream_and_timeout_errors(self):
        from unittest.mock import patch

        request = RepositoryRequest(repository_url="https://github.com/owner/project")
        with patch("app.main.clone_repository", return_value={
            "success": False, "error": "remote unavailable"
        }):
            with self.assertRaises(HTTPException) as upstream:
                clone_repository_endpoint(request)
        self.assertEqual(upstream.exception.status_code, 502)

        with patch("app.main.clone_repository", return_value={
            "success": False, "error": "Repository cloning timed out"
        }):
            with self.assertRaises(HTTPException) as timeout:
                clone_repository_endpoint(request)
        self.assertEqual(timeout.exception.status_code, 504)


if __name__ == "__main__":
    unittest.main()
