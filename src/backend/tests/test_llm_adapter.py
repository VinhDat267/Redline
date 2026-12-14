import json

import httpx
import pytest

from app.core.config import Settings
from app.services.llm_adapter import LLMAdapter, ProviderRequestCancelled


def test_adapter_falls_back_to_openai_when_gemini_times_out():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host or "")
        if request.url.host == "generativelanguage.googleapis.com":
            raise httpx.ReadTimeout("gemini timeout")

        payload = json.loads(request.content.decode("utf-8"))
        assert payload["response_format"] == {"type": "json_object"}

        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "suggested_assignee_user_id": 1,
                                    "recommended_review_status": "in_review",
                                    "explanation": "This change strengthens authentication rules.",
                                    "risk_level": "medium",
                                    "draft_comment": "Please verify the new MFA expectation.",
                                    "suggested_checks": "Review authentication regression tests.",
                                    "confidence": 0.82,
                                }
                            )
                        }
                    }
                ]
            },
        )

    adapter = LLMAdapter(
        settings=_build_ai_settings(),
        client_factory=_build_client_factory(handler),
        max_retries=1,
    )

    result = adapter.generate_ai_review_draft(_sample_payload())

    assert result.provider_used == "openai"
    assert result.fallback_used is True
    assert result.generation_status == "generated"
    assert calls == ["generativelanguage.googleapis.com", "api.openai.com"]


def test_adapter_rejects_resolved_status_and_unknown_assignee():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["generationConfig"]["responseMimeType"] == "application/json"

        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "suggested_assignee_user_id": 9999,
                                            "recommended_review_status": "resolved",
                                            "explanation": "The security requirement now requires MFA.",
                                            "risk_level": "high",
                                            "draft_comment": "Confirm the MFA requirement is implemented.",
                                            "suggested_checks": [
                                                "Review linked security requirements.",
                                                "Run authentication regression tests.",
                                            ],
                                            "confidence": 1.3,
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    adapter = LLMAdapter(
        settings=_build_ai_settings(),
        client_factory=_build_client_factory(handler),
    )

    result = adapter.generate_ai_review_draft(_sample_payload(valid_assignee_ids={1, 2}))

    assert result.provider_used == "gemini"
    assert result.fallback_used is False
    assert result.recommended_review_status == "open"
    assert result.suggested_assignee_user_id is None
    assert result.confidence == 1.0
    assert result.suggested_checks == (
        "Review linked security requirements.\nRun authentication regression tests."
    )


def test_adapter_generates_batched_ai_review_drafts_from_one_provider_call():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host or "")
        payload = json.loads(request.content.decode("utf-8"))
        prompt = payload["contents"][0]["parts"][0]["text"]
        assert "Redline AI Review Batch Copilot" in prompt
        assert '"change_item_id": 101' in prompt
        assert '"change_item_id": 102' in prompt

        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "reviews": [
                                                {
                                                    "change_item_id": 101,
                                                    "suggested_assignee_user_id": 1,
                                                    "recommended_review_status": "in_review",
                                                    "explanation": "Batch review for authentication.",
                                                    "risk_level": "medium",
                                                    "draft_comment": "Check MFA rollout.",
                                                    "suggested_checks": [
                                                        "Review authentication tests.",
                                                    ],
                                                    "confidence": 0.84,
                                                },
                                                {
                                                    "change_item_id": 102,
                                                    "suggested_assignee_user_id": 2,
                                                    "recommended_review_status": "open",
                                                    "explanation": "Batch review for audit logs.",
                                                    "risk_level": "low",
                                                    "draft_comment": "Check audit coverage.",
                                                    "suggested_checks": "Review logging tests.",
                                                    "confidence": 0.74,
                                                },
                                            ]
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    adapter = LLMAdapter(
        settings=_build_ai_settings(),
        client_factory=_build_client_factory(handler),
    )

    results = adapter.generate_ai_review_drafts_batch(
        [
            _sample_payload(valid_assignee_ids={1, 2}),
            {
                **_sample_payload(valid_assignee_ids={1, 2}),
                "change_item_id": 102,
                "change_item": {
                    "change_type": "modified",
                    "section_title": "Audit Logging",
                    "old_content": "Audit logs are retained.",
                    "new_content": "Tamper-proof audit logs are retained.",
                },
            },
        ]
    )

    assert calls == ["generativelanguage.googleapis.com"]
    assert [result.generation_status for result in results] == ["generated", "generated"]
    assert [result.suggested_assignee_user_id for result in results] == [1, 2]
    assert results[0].suggested_checks == "Review authentication tests."
    assert results[1].explanation == "Batch review for audit logs."


def test_adapter_normalizes_requirement_extraction_candidates():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        prompt = payload["contents"][0]["parts"][0]["text"]
        assert "Redline AI Requirement Extractor" in prompt
        assert "REQ-AUTH-001" in prompt

        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "requirements": [
                                                {
                                                    "requirement_code": "REQ-AUTH-001",
                                                    "title": "Administrator MFA",
                                                    "description": "Admins must use MFA.",
                                                    "source_section": "Functional Requirements",
                                                    "source_block_key": "body-main-block-0001",
                                                    "confidence": 1.4,
                                                },
                                                {
                                                    "requirement_code": "",
                                                    "title": "Missing code should be ignored",
                                                },
                                            ]
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    adapter = LLMAdapter(
        settings=_build_ai_settings(),
        client_factory=_build_client_factory(handler),
    )

    result = adapter.generate_requirement_candidates(
        {
            "document_version_id": 10,
            "parse_run_id": 20,
            "blocks": [
                {
                    "block_key": "body-main-block-0001",
                    "content": "REQ-AUTH-001 The system shall require administrator MFA.",
                }
            ],
        }
    )

    assert result.provider_used == "gemini"
    assert result.fallback_used is False
    assert len(result.candidates) == 1
    assert result.candidates[0].requirement_code == "REQ-AUTH-001"
    assert result.candidates[0].confidence == 1.0


def test_adapter_generates_contract_chat_answer_from_grounded_evidence():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["generationConfig"]["responseMimeType"] == "application/json"
        prompt = payload["contents"][0]["parts"][0]["text"]
        assert "Redline Contract Q&A Assistant" in prompt
        assert "liability cap" in prompt
        assert "cite it inline" in prompt

        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "answer": "The liability cap is $1,000,000 [1].",
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    adapter = LLMAdapter(
        settings=_build_ai_settings(),
        client_factory=_build_client_factory(handler),
    )

    result = adapter.generate_contract_chat_answer(
        {
            "question": "What is the liability cap?",
            "contract": {"title": "Vendor NDA"},
            "recent_messages": [],
            "evidence": [
                {
                    "citation_number": 1,
                    "section_title": "Limitation of Liability",
                    "content": "The liability cap is limited to $1,000,000.",
                }
            ],
        }
    )

    assert result.provider_used == "gemini"
    assert result.fallback_used is False
    assert result.error_message is None
    assert result.content == "The liability cap is $1,000,000 [1]."


def test_contract_chat_answer_honors_cancel_before_provider_call():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host or "")
        return httpx.Response(500, json={})

    adapter = LLMAdapter(
        settings=_build_ai_settings(),
        client_factory=_build_client_factory(handler),
    )

    with pytest.raises(ProviderRequestCancelled):
        adapter.generate_contract_chat_answer(
            {
                "question": "What is the liability cap?",
                "contract": {"title": "Vendor NDA"},
                "recent_messages": [],
                "evidence": [],
            },
            should_cancel=lambda: True,
        )

    assert calls == []


def _build_ai_settings() -> Settings:
    return Settings(
        ai_primary_provider="gemini",
        ai_gemini_api_key="gemini-test-key",
        ai_gemini_model="gemini-2.5-flash",
        ai_fallback_provider="openai",
        ai_openai_api_key="openai-test-key",
        ai_openai_model="gpt-4.1-mini",
        ai_openai_base_url="https://api.openai.com/v1",
    )


def _sample_payload(valid_assignee_ids: set[int] | None = None) -> dict[str, object]:
    return {
        "change_item_id": 101,
        "valid_assignee_ids": valid_assignee_ids or {1, 2},
        "change_item": {
            "change_type": "modified",
            "section_title": "Authentication",
            "old_content": "Users log in with username and password.",
            "new_content": "Users log in with username, password, and MFA.",
        },
        "linked_requirements": [],
        "impacted_tests": [],
        "recent_comments": [],
        "project_members": [
            {"user_id": 1, "display_name": "Vinh"},
            {"user_id": 2, "display_name": "Reviewer"},
        ],
    }


def _build_client_factory(handler):
    transport = httpx.MockTransport(handler)

    def factory(*, timeout: float) -> httpx.Client:
        return httpx.Client(transport=transport, timeout=timeout)

    return factory


def test_adapter_retries_on_transient_error_then_succeeds():
    """Verify that the adapter retries a transient 503 and succeeds on the next attempt."""
    calls: list[str] = []
    attempt_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempt_count
        calls.append(request.url.host or "")

        if request.url.host == "generativelanguage.googleapis.com":
            attempt_count += 1
            if attempt_count == 1:
                return httpx.Response(503, json={"error": {"message": "Service Unavailable"}})
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "suggested_assignee_user_id": 1,
                                                "recommended_review_status": "open",
                                                "explanation": "Retry succeeded.",
                                                "risk_level": "low",
                                            }
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        return httpx.Response(500, json={})

    adapter = LLMAdapter(
        settings=_build_ai_settings(),
        client_factory=_build_client_factory(handler),
        max_retries=3,
        retry_base_delay=0.01,
    )

    result = adapter.generate_ai_review_draft(_sample_payload())

    assert result.provider_used == "gemini"
    assert result.fallback_used is False
    assert result.generation_status == "generated"
    assert result.explanation == "Retry succeeded."
    assert calls == [
        "generativelanguage.googleapis.com",
        "generativelanguage.googleapis.com",
    ]


def test_adapter_exhausts_retries_then_falls_back():
    """Verify that all retries for Gemini are exhausted before falling back to OpenAI."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host or "")
        if request.url.host == "generativelanguage.googleapis.com":
            return httpx.Response(503, json={"error": {"message": "Service Unavailable"}})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "suggested_assignee_user_id": 2,
                                    "recommended_review_status": "open",
                                    "explanation": "Fallback after retries.",
                                }
                            )
                        }
                    }
                ]
            },
        )

    adapter = LLMAdapter(
        settings=_build_ai_settings(),
        client_factory=_build_client_factory(handler),
        max_retries=2,
        retry_base_delay=0.01,
    )

    result = adapter.generate_ai_review_draft(_sample_payload())

    assert result.provider_used == "openai"
    assert result.fallback_used is True
    assert result.generation_status == "generated"
    assert result.explanation == "Fallback after retries."
    assert calls == [
        "generativelanguage.googleapis.com",
        "generativelanguage.googleapis.com",
        "api.openai.com",
    ]


def test_gemini_uses_header_api_key_and_system_instruction():
    recorded_requests: list[httpx.Request] = []
    recorded_post_kwargs: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded_requests.append(request)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "suggested_assignee_user_id": 1,
                                            "recommended_review_status": "in_review",
                                            "explanation": "Header auth and systemInstruction verified.",
                                            "risk_level": "medium",
                                            "confidence": 0.9,
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    transport = httpx.MockTransport(handler)

    class RecordingClient:
        def __init__(self, *, timeout: float) -> None:
            self._client = httpx.Client(transport=transport, timeout=timeout)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            self._client.close()

        def post(self, url, *, headers=None, json=None, params=None):
            recorded_post_kwargs.append(
                {
                    "url": url,
                    "headers": headers,
                    "json": json,
                    "params": params,
                }
            )
            return self._client.post(url, headers=headers, json=json, params=params)

    adapter = LLMAdapter(
        settings=_build_ai_settings(),
        client_factory=RecordingClient,
    )

    result = adapter.generate_ai_review_draft(_sample_payload())

    assert result.generation_status == "generated"
    assert len(recorded_requests) == 1
    assert len(recorded_post_kwargs) == 1
    req = recorded_requests[0]
    post_call = recorded_post_kwargs[0]
    assert req.headers.get("x-goog-api-key") == "gemini-test-key"
    assert post_call["params"] is None
    assert "key" not in req.url.params
    assert "key=" not in str(req.url)
    body = post_call["json"]
    assert isinstance(body, dict)
    assert "systemInstruction" in body
    assert "Redline AI Review Copilot" in body["systemInstruction"]["parts"][0]["text"]


def test_compute_retry_delay_caps_huge_and_infinite_retry_after():
    from app.services.llm_adapter import MAX_RETRY_DELAY_SECONDS, ProviderRateLimitError

    adapter = LLMAdapter(settings=_build_ai_settings(), retry_base_delay=2.0)

    assert MAX_RETRY_DELAY_SECONDS == 30.0
    assert adapter._compute_retry_delay(ProviderRateLimitError("429", retry_after=86400.0), 1) == 30.0
    assert adapter._compute_retry_delay(ProviderRateLimitError("429", retry_after=float("inf")), 1) == 30.0

    nan_delay = adapter._compute_retry_delay(ProviderRateLimitError("429", retry_after=float("nan")), 1)
    neg_inf_delay = adapter._compute_retry_delay(ProviderRateLimitError("429", retry_after=float("-inf")), 1)
    neg_delay = adapter._compute_retry_delay(ProviderRateLimitError("429", retry_after=-10.0), 1)
    assert 0.0 < nan_delay <= 30.0
    assert 0.0 < neg_inf_delay <= 30.0
    assert 0.0 < neg_delay <= 30.0

    # Exponential backoff itself should also cap at MAX_RETRY_DELAY_SECONDS
    assert adapter._compute_retry_delay(ProviderRateLimitError("429", retry_after=None), 10) == 30.0


def test_batch_normalization_rejects_bool_ids_and_mismatched_change_item_id():
    from app.services.llm_adapter import ProviderRetryableError

    adapter = LLMAdapter(settings=_build_ai_settings())
    payloads = [
        _sample_payload(valid_assignee_ids={1, 2}),
        {
            **_sample_payload(valid_assignee_ids={1, 2}),
            "change_item_id": 102,
        },
    ]

    # Out-of-order with mismatched/missing ID must NOT fall back to positional assignment
    with pytest.raises(ProviderRetryableError):
        adapter._normalize_batch_results(
            {
                "reviews": [
                    {
                        "change_item_id": 102,
                        "explanation": "Item B review",
                        "recommended_review_status": "open",
                    },
                    {
                        "change_item_id": 999,
                        "explanation": "Unknown item review",
                        "recommended_review_status": "open",
                    },
                ]
            },
            payloads=payloads,
            provider_used="gemini",
            fallback_used=False,
        )

    # Boolean change_item_id must NOT match integer ID 1
    with pytest.raises(ProviderRetryableError):
        adapter._normalize_batch_results(
            {
                "reviews": [
                    {
                        "change_item_id": True,
                        "explanation": "Bool ID should fail",
                        "recommended_review_status": "open",
                    },
                ]
            },
            payloads=[{**_sample_payload(valid_assignee_ids={1, 2}), "change_item_id": 1}],
            provider_used="gemini",
            fallback_used=False,
        )

    # Valid IDs with out-of-order responses match by change_item_id and sanitize fields
    results = adapter._normalize_batch_results(
        {
            "reviews": [
                {
                    "change_item_id": 102,
                    "suggested_assignee_user_id": True,
                    "recommended_review_status": "in_review",
                    "explanation": "Review for 102",
                    "risk_level": "critical",
                    "confidence": "NaN",
                },
                {
                    "change_item_id": 101,
                    "suggested_assignee_user_id": 2,
                    "recommended_review_status": "open",
                    "explanation": "Review for 101",
                    "risk_level": "HIGH",
                    "confidence": 0.75,
                },
            ]
        },
        payloads=payloads,
        provider_used="gemini",
        fallback_used=False,
    )
    assert [item.explanation for item in results] == ["Review for 101", "Review for 102"]
    assert results[0].suggested_assignee_user_id == 2
    assert results[0].risk_level == "high"
    assert results[0].confidence == 0.75
    assert results[1].suggested_assignee_user_id is None
    assert results[1].risk_level is None
    assert results[1].confidence is None


@pytest.mark.parametrize(
    ("fallback_provider", "extra_settings"),
    [
        ("openai", {"ai_openai_api_key": None}),
        ("openai", {"ai_openai_api_key": "   "}),
        ("openai_fallback", {"ai_openai_fallback_api_key": None}),
        ("openai_fallback", {"ai_openai_fallback_api_key": ""}),
    ],
)
def test_adapter_skips_fallback_provider_when_fallback_api_key_is_missing(
    fallback_provider: str,
    extra_settings: dict[str, object],
):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host or "")
        return httpx.Response(503, json={"error": {"message": "Service Unavailable"}})

    ai_settings = Settings(
        _env_file=None,
        ai_primary_provider="gemini",
        ai_gemini_api_key="gemini-test-key",
        ai_fallback_provider=fallback_provider,
        **extra_settings,
    )
    adapter = LLMAdapter(
        settings=ai_settings,
        client_factory=_build_client_factory(handler),
        max_retries=1,
    )

    result = adapter.generate_ai_review_draft(_sample_payload())

    assert result.generation_status == "failed"
    assert result.provider_used == "gemini"
    assert result.fallback_used is False
    assert result.error_message == "gemini request failed with status 503."
    assert calls == ["generativelanguage.googleapis.com"]


def test_interactive_services_use_interactive_limits_while_batch_keeps_defaults(monkeypatch):
    from app.core.config import settings as app_settings
    from app.services import (
        ai_batch_jobs,
        ai_review_drafts,
        ai_summary,
        ai_traceability,
        contract_chat,
        requirement_candidates,
    )
    from app.services.llm_adapter import DEFAULT_MAX_RETRIES, DEFAULT_TIMEOUT_SECONDS

    monkeypatch.setattr(app_settings, "ai_interactive_timeout_seconds", 17.5, raising=False)
    monkeypatch.setattr(app_settings, "ai_interactive_max_retries", 2, raising=False)

    interactive_adapters = [
        ai_review_drafts.get_llm_adapter(),
        ai_summary.get_llm_adapter(),
        contract_chat.get_llm_adapter(),
        requirement_candidates.get_llm_adapter(),
        ai_traceability.get_llm_adapter(),
    ]
    for adapter in interactive_adapters:
        assert adapter.timeout_seconds == 17.5
        assert adapter.max_retries == 2

    batch_adapter = ai_batch_jobs.get_llm_adapter()
    assert batch_adapter.timeout_seconds == DEFAULT_TIMEOUT_SECONDS
    assert batch_adapter.max_retries == DEFAULT_MAX_RETRIES


def test_interactive_vs_batch_adapter_apply_different_timeouts_and_retries_at_transport():
    from app.services.llm_adapter import (
        DEFAULT_MAX_RETRIES,
        DEFAULT_TIMEOUT_SECONDS,
        create_interactive_llm_adapter,
    )

    recorded_timeouts: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": {"message": "Service Unavailable"}})

    transport = httpx.MockTransport(handler)

    def recording_factory(*, timeout: float) -> httpx.Client:
        recorded_timeouts.append(timeout)
        return httpx.Client(transport=transport, timeout=timeout)

    ai_settings = Settings(
        _env_file=None,
        ai_primary_provider="gemini",
        ai_gemini_api_key="gemini-test-key",
        ai_fallback_provider="",
        ai_interactive_timeout_seconds=12.0,
        ai_interactive_max_retries=1,
    )

    interactive_adapter = create_interactive_llm_adapter(
        settings=ai_settings,
        client_factory=recording_factory,
        retry_base_delay=0.0,
    )
    interactive_result = interactive_adapter.generate_ai_review_draft(_sample_payload())
    assert interactive_result.generation_status == "failed"
    assert recorded_timeouts == [12.0]

    recorded_timeouts.clear()
    batch_adapter = LLMAdapter(
        settings=ai_settings,
        client_factory=recording_factory,
        retry_base_delay=0.0,
    )
    batch_result = batch_adapter.generate_ai_review_draft(_sample_payload())
    assert batch_result.generation_status == "failed"
    assert recorded_timeouts == [DEFAULT_TIMEOUT_SECONDS] * DEFAULT_MAX_RETRIES

