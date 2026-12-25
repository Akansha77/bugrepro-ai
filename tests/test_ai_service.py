import json
import os
import unittest
from unittest.mock import patch

from app.ai_service import AIConfigurationError, AIServiceError, analyze_bug_with_ai


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size=-1):
        body = json.dumps(self.payload).encode("utf-8")
        return body if size < 0 else body[:size]


class RawFakeResponse(FakeResponse):
    def __init__(self, body):
        self.body = body

    def read(self, size=-1):
        return self.body if size < 0 else self.body[:size]


class AIServiceTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "test-key", "GEMINI_MODEL": "gemini-3.8-flash"},
            clear=True,
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.jitter = patch("app.ai_service.random.uniform", side_effect=lambda low, high: high)
        self.jitter.start()
        self.addCleanup(self.jitter.stop)
        self.context = {
            "files": [{"path": "app/auth.py", "content": "def login(): pass"}],
            "file_count": 1,
            "total_characters": 17,
            "truncated": False,
        }

    @patch("app.ai_service.urlopen")
    def test_sends_context_and_returns_analysis(self, mock_urlopen):
        mock_urlopen.return_value = FakeResponse({
            "model": "gemini-3.8-flash",
            "choices": [{"message": {"content": "Likely issue in login."}}],
        })
        result = analyze_bug_with_ai("Login fails", self.context)
        self.assertEqual(result["analysis"], "Likely issue in login.")
        self.assertEqual(result["model"], "gemini-3.8-flash")
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(mock_urlopen.call_args.kwargs["timeout"], 120)
        self.assertEqual(
            request.full_url,
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        )
        self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
        sent = json.loads(request.data.decode("utf-8"))
        prompt = json.loads(sent["messages"][1]["content"])
        self.assertEqual(prompt["bug_description"], "Login fails")
        self.assertEqual(prompt["code_context"], self.context)

    def test_requires_provider_configuration(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(AIConfigurationError):
                analyze_bug_with_ai("Login fails", self.context)

    def test_requires_gemini_model(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}, clear=True):
            with self.assertRaisesRegex(AIConfigurationError, "GEMINI_MODEL"):
                analyze_bug_with_ai("Login fails", self.context)

    @patch("app.ai_service.urlopen")
    def test_rejects_placeholder_model_before_provider_request(self, mock_urlopen):
        with patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "test-key", "GEMINI_MODEL": "your-gemini-3.8-flash"},
            clear=True,
        ):
            with self.assertRaisesRegex(AIConfigurationError, "still a placeholder"):
                analyze_bug_with_ai("Login fails", self.context)
        mock_urlopen.assert_not_called()

    @patch("app.ai_service.urlopen")
    def test_provider_error_does_not_expose_api_key(self, mock_urlopen):
        from urllib.error import HTTPError

        mock_urlopen.side_effect = HTTPError(
            "https://generativelanguage.googleapis.com/", 401,
            "invalid test-key", hdrs=None, fp=None,
        )
        with self.assertRaises(AIServiceError) as raised:
            analyze_bug_with_ai("Login fails", self.context)
        self.assertNotIn("test-key", str(raised.exception))

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen")
    def test_retries_transient_http_error_then_succeeds(self, mock_urlopen, mock_sleep):
        from urllib.error import HTTPError

        mock_urlopen.side_effect = [
            HTTPError("https://generativelanguage.googleapis.com/", 503, "unavailable", None, None),
            FakeResponse({
                "model": "gemini-3.8-flash",
                "choices": [{"message": {"content": "Recovered analysis."}}],
            }),
        ]

        result = analyze_bug_with_ai("Login fails", self.context)

        self.assertEqual(result, {"model": "gemini-3.8-flash", "analysis": "Recovered analysis."})
        self.assertEqual(mock_urlopen.call_count, 2)
        self.assertEqual([call.args[0] for call in mock_sleep.call_args_list], [1])

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen")
    def test_exhausts_three_total_attempts_for_transient_http_errors(self, mock_urlopen, mock_sleep):
        from urllib.error import HTTPError

        mock_urlopen.side_effect = [
            HTTPError("https://generativelanguage.googleapis.com/", 503, "unavailable", None, None)
            for _ in range(3)
        ]

        with self.assertRaises(AIServiceError) as raised:
            analyze_bug_with_ai("Login fails", self.context)

        self.assertEqual(raised.exception.category, "provider_unavailable")
        self.assertEqual(mock_urlopen.call_count, 3)
        self.assertEqual([call.args[0] for call in mock_sleep.call_args_list], [1, 2])

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen")
    def test_honors_bounded_retry_after_and_logs_sanitized_stage(
        self, mock_urlopen, mock_sleep
    ):
        from urllib.error import HTTPError

        mock_urlopen.side_effect = [
            HTTPError(
                "https://generativelanguage.googleapis.com/", 503, "unavailable",
                {"Retry-After": "7"}, None,
            ),
            FakeResponse({"choices": [{"message": {"content": "Recovered."}}]}),
        ]

        with self.assertLogs("app.ai_service", level="INFO") as captured:
            result = analyze_bug_with_ai(
                "Private bug text", self.context, stage_name="bug_analysis"
            )

        self.assertEqual(result["analysis"], "Recovered.")
        mock_sleep.assert_called_once_with(7.0)
        self.assertTrue(any(record.ai_stage == "bug_analysis" for record in captured.records))
        request_record = next(
            record for record in captured.records
            if str(record.msg).startswith("Gemini request prepared")
        )
        self.assertGreater(request_record.request_bytes, 0)
        logs = "\n".join(
            f"{record.msg} {record.__dict__}" for record in captured.records
        )
        self.assertNotIn("test-key", logs)
        self.assertNotIn("Private bug text", logs)

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen")
    def test_caps_retry_after_delay(self, mock_urlopen, mock_sleep):
        from urllib.error import HTTPError
        from app.ai_service import MAX_RETRY_AFTER_SECONDS

        mock_urlopen.side_effect = [
            HTTPError(
                "https://generativelanguage.googleapis.com/", 503, "unavailable",
                {"Retry-After": "999"}, None,
            ),
            FakeResponse({"choices": [{"message": {"content": "Recovered."}}]}),
        ]

        analyze_bug_with_ai("Login fails", self.context)

        mock_sleep.assert_called_once_with(float(MAX_RETRY_AFTER_SECONDS))

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen")
    def test_total_retry_budget_prevents_waiting_past_deadline(self, mock_urlopen, mock_sleep):
        from urllib.error import HTTPError

        with patch("app.ai_service.MAX_TOTAL_RETRY_DURATION_SECONDS", 0.25):
            mock_urlopen.side_effect = HTTPError(
                "https://generativelanguage.googleapis.com/", 503, "busy",
                {"Retry-After": "30"}, None,
            )
            with self.assertRaises(AIServiceError) as raised:
                analyze_bug_with_ai("Login fails", self.context)
        self.assertEqual(raised.exception.category, "provider_unavailable")
        mock_urlopen.assert_called_once()
        mock_sleep.assert_not_called()

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen")
    def test_retries_network_timeout(self, mock_urlopen, mock_sleep):
        import socket

        mock_urlopen.side_effect = [
            socket.timeout("request timed out"),
            FakeResponse({"choices": [{"message": {"content": "Recovered analysis."}}]}),
        ]

        result = analyze_bug_with_ai("Login fails", self.context)

        self.assertEqual(result["analysis"], "Recovered analysis.")
        self.assertEqual(mock_urlopen.call_count, 2)
        mock_sleep.assert_called_once_with(1)

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen")
    def test_retries_timeout_wrapped_in_url_error(self, mock_urlopen, mock_sleep):
        import socket
        from urllib.error import URLError

        mock_urlopen.side_effect = [
            URLError(socket.timeout("request timed out")),
            FakeResponse({"choices": [{"message": {"content": "Recovered analysis."}}]}),
        ]

        result = analyze_bug_with_ai("Login fails", self.context)

        self.assertEqual(result["analysis"], "Recovered analysis.")
        self.assertEqual(mock_urlopen.call_count, 2)
        mock_sleep.assert_called_once_with(1)

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen")
    def test_does_not_retry_non_timeout_url_error(self, mock_urlopen, mock_sleep):
        from urllib.error import URLError

        mock_urlopen.side_effect = URLError(ConnectionRefusedError("connection refused"))

        with self.assertRaisesRegex(AIServiceError, "Gemini could not be reached"):
            analyze_bug_with_ai("Login fails", self.context)

        mock_urlopen.assert_called_once()
        mock_sleep.assert_not_called()

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen", side_effect=ConnectionResetError("connection reset"))
    def test_normalizes_connection_reset_without_retry(self, mock_urlopen, mock_sleep):
        with self.assertRaisesRegex(AIServiceError, "Gemini could not complete the request"):
            analyze_bug_with_ai("Login fails", self.context)
        mock_urlopen.assert_called_once()
        mock_sleep.assert_not_called()

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen")
    def test_does_not_retry_authentication_or_permanent_client_errors(self, mock_urlopen, mock_sleep):
        from urllib.error import HTTPError

        for status in (401, 400):
            with self.subTest(status=status):
                mock_urlopen.reset_mock()
                mock_sleep.reset_mock()
                mock_urlopen.side_effect = HTTPError(
                    "https://generativelanguage.googleapis.com/", status,
                    "permanent failure", None, None,
                )
                with self.assertRaises(AIServiceError) as raised:
                    analyze_bug_with_ai("Login fails", self.context)
                self.assertEqual(
                    raised.exception.category,
                    "provider_auth_error" if status == 401 else "provider_configuration_error",
                )
                mock_urlopen.assert_called_once()
                mock_sleep.assert_not_called()

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen")
    def test_fallback_model_succeeds_after_primary_unavailable(self, mock_urlopen, _sleep):
        from urllib.error import HTTPError

        with patch.dict(os.environ, {"GEMINI_FALLBACK_MODEL": "verified-fallback-model"}):
            mock_urlopen.side_effect = [
                HTTPError("https://generativelanguage.googleapis.com/", 503, "busy", None, None),
                HTTPError("https://generativelanguage.googleapis.com/", 503, "busy", None, None),
                HTTPError("https://generativelanguage.googleapis.com/", 503, "busy", None, None),
                FakeResponse({"choices": [{"message": {"content": "Fallback analysis."}}]}),
            ]
            result = analyze_bug_with_ai("Login fails", self.context)

        models = [json.loads(call.args[0].data.decode("utf-8"))["model"] for call in mock_urlopen.call_args_list]
        self.assertEqual(models, ["gemini-3.8-flash"] * 3 + ["verified-fallback-model"])
        self.assertEqual(result, {"model": "verified-fallback-model", "analysis": "Fallback analysis."})

    @patch("app.ai_service._provider_request")
    def test_fallback_receives_reserved_time_after_primary_budget(self, mock_request):
        from app.ai_service import AIProviderUnavailableError

        with patch.dict(os.environ, {"GEMINI_FALLBACK_MODEL": "verified-fallback-model"}):
            mock_request.side_effect = [
                AIProviderUnavailableError("Primary unavailable"),
                json.dumps({"choices": [{"message": {"content": "Fallback response."}}]}),
            ]
            with patch("app.ai_service.time.monotonic", return_value=100.0):
                result = analyze_bug_with_ai("Login fails", self.context)

        primary_deadline = mock_request.call_args_list[0].kwargs["deadline"]
        fallback_deadline = mock_request.call_args_list[1].kwargs["deadline"]
        self.assertEqual(primary_deadline, 280.0)
        self.assertEqual(fallback_deadline, 460.0)
        self.assertEqual(result["analysis"], "Fallback response.")

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen")
    def test_both_models_unavailable_returns_retryable_provider_error(self, mock_urlopen, _sleep):
        from urllib.error import HTTPError

        with patch.dict(os.environ, {"GEMINI_FALLBACK_MODEL": "verified-fallback-model"}):
            mock_urlopen.side_effect = [
                HTTPError("https://generativelanguage.googleapis.com/", 503, "busy", None, None)
                for _ in range(6)
            ]
            with self.assertRaises(AIServiceError) as raised:
                analyze_bug_with_ai("Login fails", self.context)
        self.assertEqual(raised.exception.category, "provider_unavailable")
        self.assertEqual(mock_urlopen.call_count, 6)

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen")
    def test_rate_limited_primary_does_not_try_fallback(self, mock_urlopen, mock_sleep):
        from urllib.error import HTTPError

        with patch.dict(os.environ, {"GEMINI_FALLBACK_MODEL": "verified-fallback-model"}):
            mock_urlopen.side_effect = [
                HTTPError("https://generativelanguage.googleapis.com/", 429, "busy", None, None)
                for _ in range(3)
            ]
            with self.assertRaises(AIServiceError) as raised:
                analyze_bug_with_ai("Login fails", self.context)
        self.assertEqual(raised.exception.category, "provider_rate_limited")
        self.assertEqual(mock_urlopen.call_count, 3)
        self.assertEqual(mock_sleep.call_count, 2)

    @patch("app.ai_service.time.sleep")
    @patch("app.ai_service.urlopen")
    def test_fallback_is_not_attempted_after_authentication_error(self, mock_urlopen, mock_sleep):
        from urllib.error import HTTPError

        with patch.dict(os.environ, {"GEMINI_FALLBACK_MODEL": "verified-fallback-model"}):
            mock_urlopen.side_effect = HTTPError(
                "https://generativelanguage.googleapis.com/", 401, "secret test-key", None, None
            )
            with self.assertLogs("app.ai_service", level="WARNING") as logs:
                with self.assertRaises(AIServiceError) as raised:
                    analyze_bug_with_ai("Login fails", self.context)
        self.assertEqual(raised.exception.category, "provider_auth_error")
        self.assertEqual(mock_urlopen.call_count, 1)
        mock_sleep.assert_not_called()
        self.assertNotIn("test-key", str(logs.output))
        self.assertNotIn("test-key", str(raised.exception))

    @patch("app.ai_service.urlopen")
    def test_rejects_invalid_fallback_model_before_provider_request(self, mock_urlopen):
        with patch.dict(os.environ, {"GEMINI_FALLBACK_MODEL": "not a model id"}):
            with self.assertRaises(AIConfigurationError):
                analyze_bug_with_ai("Login fails", self.context)
        mock_urlopen.assert_not_called()

    def test_rejects_context_without_files(self):
        with self.assertRaisesRegex(ValueError, "No relevant source files"):
            analyze_bug_with_ai("Login fails", {"files": []})

    @patch("app.ai_service.urlopen")
    def test_rejects_malformed_provider_response(self, mock_urlopen):
        mock_urlopen.return_value = FakeResponse({"unexpected": True})
        with self.assertRaises(AIServiceError):
            analyze_bug_with_ai("Login fails", self.context)

    @patch("app.ai_service.urlopen")
    def test_rejects_oversized_provider_response(self, mock_urlopen):
        from app.ai_service import MAX_AI_RESPONSE_BYTES

        mock_urlopen.return_value = RawFakeResponse(b"x" * (MAX_AI_RESPONSE_BYTES + 1))
        with self.assertRaisesRegex(AIServiceError, "oversized response"):
            analyze_bug_with_ai("Login fails", self.context)

    @patch("app.ai_service.urlopen")
    def test_rejects_invalid_utf8_provider_response(self, mock_urlopen):
        mock_urlopen.return_value = RawFakeResponse(b"\xff")
        with self.assertRaisesRegex(AIServiceError, "invalid response"):
            analyze_bug_with_ai("Login fails", self.context)

    def test_rejects_oversized_request_context_before_network_call(self):
        from app.ai_service import MAX_AI_REQUEST_BYTES

        huge_context = {"files": [{"path": "x.py", "content": "x" * MAX_AI_REQUEST_BYTES}]}
        with patch("app.ai_service.urlopen") as mock_urlopen:
            with self.assertRaisesRegex(ValueError, "context is too large"):
                analyze_bug_with_ai("Bug", huge_context)
        mock_urlopen.assert_not_called()

    @patch("app.main.Path.exists", return_value=True)
    @patch("app.main.Path.is_dir", return_value=True)
    @patch("app.main.build_code_context")
    @patch("app.main.analyze_bug")
    def test_api_endpoint_connects_context_to_ai(
        self, mock_analyze, mock_context, mock_is_dir, mock_exists
    ):
        from app.main import (
            RepositoryContextRequest,
            analyze_repository_bug_endpoint,
            app,
        )

        mock_context.return_value = self.context
        mock_analyze.return_value = {
            "model": "test-model",
            "analysis": "Likely issue in login.",
        }
        request = RepositoryContextRequest(
            clone_id="00000000-0000-0000-0000-000000000001",
            bug_description="Login fails",
        )

        result = analyze_repository_bug_endpoint(request)

        self.assertEqual(result["ai_analysis"]["analysis"], "Likely issue in login.")
        mock_context.assert_called_once()
        mock_analyze.assert_called_once_with("Login fails", self.context)
        self.assertIn(
            "/repositories/ai-analysis",
            {route.path for route in app.routes},
        )


if __name__ == "__main__":
    unittest.main()
