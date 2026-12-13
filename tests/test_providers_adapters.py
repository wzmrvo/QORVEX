import json
import unittest

import httpx

from qorvex_core.app.catalog.models import AccessStatus
from qorvex_core.app.catalog.registry import ModelCatalog
from qorvex_core.app.orchestration.errors import FailureClass, ProviderError
from qorvex_core.app.providers.anthropic_adapter import AnthropicProvider
from qorvex_core.app.providers.gemini_adapter import GeminiProvider
from qorvex_core.app.providers.openai_adapter import OpenAIProvider


class OpenAIAdapterTests(unittest.TestCase):
    def test_generate_stream_list_and_error_classification(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "gpt-6.2-sol"}, {"id": "gpt-6.4-preview"}]})
            payload = json.loads(request.content.decode())
            if payload.get("stream"):
                sse = (
                    'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n'
                    'data: {"choices":[{"delta":{"content":"OpenAI"}}]}\n\n'
                    "data: [DONE]\n\n"
                )
                return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})
            return httpx.Response(
                200,
                json={
                    "model": "gpt-6.2-sol",
                    "choices": [{"message": {"content": "OpenAI ok"}}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
                },
            )

        catalog = ModelCatalog(env={"OPENAI_API_KEY": "sk-test"})
        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = OpenAIProvider(api_key="sk-test", http_client=client, catalog=catalog)

        self.assertTrue(adapter.check_configuration())
        self.assertEqual(adapter.check_access_status("gpt-6.2-sol"), AccessStatus.PAID_REQUIRED)
        self.assertIn("gpt-6.4-preview", adapter.list_models())

        res = adapter.generate([{"role": "user", "content": "Hi"}], options={"model": "gpt-6.2-sol"})
        self.assertEqual(res["content"], "OpenAI ok")
        self.assertEqual(res["usage"], {"input_tokens": 12, "output_tokens": 4, "total_tokens": 16})

        chunks = list(adapter.stream([{"role": "user", "content": "Hi"}]))
        self.assertEqual("".join(chunks), "Hello OpenAI")

        def err_handler(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                429,
                json={"error": {"code": "insufficient_quota", "message": "No credits left"}},
            )

        err_adapter = OpenAIProvider(
            api_key="sk-test",
            http_client=httpx.Client(transport=httpx.MockTransport(err_handler)),
        )
        with self.assertRaises(ProviderError) as ctx:
            err_adapter.generate([{"role": "user", "content": "Hi"}])
        self.assertEqual(ctx.exception.failure_class, FailureClass.CREDITS_EXHAUSTED)


class AnthropicAdapterTests(unittest.TestCase):
    def test_system_extraction_generate_stream_and_overloaded(self):
        captured_payloads = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "claude-sonnet-5-5"}]})
            payload = json.loads(request.content.decode())
            captured_payloads.append(payload)
            if payload.get("stream"):
                sse = (
                    'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Claude "}}\n\n'
                    'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"stream"}}\n\n'
                )
                return httpx.Response(200, content=sse.encode())
            return httpx.Response(
                200,
                json={
                    "model": "claude-sonnet-5-5",
                    "content": [{"type": "text", "text": "Claude response"}],
                    "usage": {"input_tokens": 15, "output_tokens": 6},
                },
            )

        adapter = AnthropicProvider(
            api_key="sk-ant-test",
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        res = adapter.generate(
            [
                {"role": "system", "content": "Be concise."},
                {"role": "user", "content": "Hello"},
            ]
        )
        self.assertEqual(res["content"], "Claude response")
        self.assertEqual(captured_payloads[0]["system"], "Be concise.")
        self.assertEqual(res["usage"]["total_tokens"], 21)
        self.assertEqual("".join(adapter.stream([{"role": "user", "content": "Hi"}])), "Claude stream")

        err_adapter = AnthropicProvider(
            api_key="sk-ant-test",
            http_client=httpx.Client(
                transport=httpx.MockTransport(
                    lambda _r: httpx.Response(529, json={"error": {"type": "overloaded_error", "message": "Overloaded"}})
                )
            ),
        )
        with self.assertRaises(ProviderError) as ctx:
            err_adapter.generate([{"role": "user", "content": "Hi"}])
        self.assertEqual(ctx.exception.failure_class, FailureClass.SERVICE_OUTAGE)


class GeminiAdapterTests(unittest.TestCase):
    def test_role_mapping_generate_stream_and_quota_error(self):
        captured = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"models": [{"name": "models/gemini-3.8-flash"}]})
            payload = json.loads(request.content.decode())
            captured.append(payload)
            if "streamGenerateContent" in request.url.path:
                sse = (
                    'data: {"candidates":[{"content":{"parts":[{"text":"Gem "}]}}]}\n\n'
                    'data: {"candidates":[{"content":{"parts":[{"text":"ok"}]}}]}\n\n'
                )
                return httpx.Response(200, content=sse.encode())
            return httpx.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": "Gemini reply"}]}}],
                    "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 3, "totalTokenCount": 12},
                },
            )

        catalog = ModelCatalog(env={"GEMINI_API_KEY": "AIzaTest"})
        adapter = GeminiProvider(
            api_key="AIzaTest",
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
            catalog=catalog,
        )
        self.assertEqual(adapter.check_access_status("gemini-3.8-flash"), AccessStatus.UNVERIFIED)
        self.assertIn("gemini-3.8-flash", adapter.list_models())

        res = adapter.generate(
            [
                {"role": "system", "content": "System context"},
                {"role": "user", "content": "Q1"},
                {"role": "assistant", "content": "A1"},
                {"role": "user", "content": "Q2"},
            ]
        )
        self.assertEqual(res["content"], "Gemini reply")
        self.assertEqual(res["usage"], {"input_tokens": 9, "output_tokens": 3, "total_tokens": 12})
        self.assertEqual(captured[0]["systemInstruction"]["parts"][0]["text"], "System context")
        self.assertEqual(captured[0]["contents"][1]["role"], "model")
        self.assertEqual("".join(adapter.stream([{"role": "user", "content": "Hi"}])), "Gem ok")

        err_adapter = GeminiProvider(
            api_key="AIzaTest",
            http_client=httpx.Client(
                transport=httpx.MockTransport(
                    lambda _r: httpx.Response(
                        429,
                        json={"error": {"status": "RESOURCE_EXHAUSTED", "message": "Quota exhausted"}},
                    )
                )
            ),
        )
        with self.assertRaises(ProviderError) as ctx:
            err_adapter.generate([{"role": "user", "content": "Hi"}])
        self.assertEqual(ctx.exception.failure_class, FailureClass.QUOTA_REQUESTS_EXHAUSTED)


if __name__ == "__main__":
    unittest.main()
