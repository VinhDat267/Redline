from io import BytesIO

from docx import Document as DocxDocument
from sqlalchemy import select

from app.models import (
    AIReviewDraft,
    ChangeItem,
    ChangeItemRequirementLink,
    Requirement,
    RequirementTestCaseMapping,
    TestCase as CaseModel,
)
from app.services.llm_adapter import (
    NormalizedTraceabilitySuggestion,
    NormalizedTraceabilitySuggestionResult,
)


def _build_compare_docx(requirement_line: str) -> bytes:
    document = DocxDocument()
    document.add_paragraph("Requirements", style="Heading 1")
    document.add_paragraph(requirement_line)

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _create_parsed_compare_versions(client, auth_headers) -> tuple[int, int, int]:
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Change Item API Project", "description": "Change item endpoint coverage"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Change Item API Spec",
            "document_type": "SPEC",
            "description": "Change item target document",
        },
        headers=auth_headers,
    )
    assert document_response.status_code == 201
    document_id = document_response.json()["data"]["id"]

    source_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "change-item-source.docx",
                _build_compare_docx("The system shall support login."),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0", "notes": "Change item source"},
        headers=auth_headers,
    )
    assert source_response.status_code == 201
    source_version_id = source_response.json()["data"]["id"]

    target_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "change-item-target.docx",
                _build_compare_docx("The system shall support secure login."),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.1", "notes": "Change item target"},
        headers=auth_headers,
    )
    assert target_response.status_code == 201
    target_version_id = target_response.json()["data"]["id"]

    parse_source_response = client.post(
        f"/api/v1/document-versions/{source_version_id}/parse",
        headers=auth_headers,
    )
    parse_target_response = client.post(
        f"/api/v1/document-versions/{target_version_id}/parse",
        headers=auth_headers,
    )
    assert parse_source_response.status_code == 200
    assert parse_target_response.status_code == 200

    return document_id, source_version_id, target_version_id


def _create_compare_run(client, auth_headers) -> int:
    document_id, source_version_id, target_version_id = _create_parsed_compare_versions(client, auth_headers)
    response = client.post(
        f"/api/v1/documents/{document_id}/compare-runs",
        json={"source_version_id": source_version_id, "target_version_id": target_version_id},
        headers=auth_headers,
    )
    assert response.status_code == 201
    return response.json()["data"]["id"]


def _create_change_item(client, auth_headers, session_factory) -> int:
    compare_run_id = _create_compare_run(client, auth_headers)
    with session_factory() as session:
        change_item = session.scalar(
            select(ChangeItem).where(ChangeItem.compare_run_id == compare_run_id).order_by(ChangeItem.id)
        )
        assert change_item is not None
        return change_item.id


def _compare_run_setup_for_change_item(session_factory, change_item_id: int) -> dict[str, int]:
    with session_factory() as session:
        change_item = session.get(ChangeItem, change_item_id)
        assert change_item is not None
        compare_run = change_item.compare_run
        return {
            "document_id": compare_run.source_version.document_id,
            "compare_run_id": compare_run.id,
            "source_version_id": compare_run.source_version_id,
            "target_version_id": compare_run.target_version_id,
        }


def _reparse_target_version_for_change_item(client, auth_headers, session_factory, change_item_id: int) -> None:
    target_version_id = _compare_run_setup_for_change_item(session_factory, change_item_id)["target_version_id"]
    response = client.post(f"/api/v1/document-versions/{target_version_id}/parse", headers=auth_headers)
    assert response.status_code == 200


def _supersede_compare_run_for_change_item(client, auth_headers, session_factory, change_item_id: int) -> int:
    setup = _compare_run_setup_for_change_item(session_factory, change_item_id)
    response = client.post(
        f"/api/v1/documents/{setup['document_id']}/compare-runs",
        json={
            "source_version_id": setup["source_version_id"],
            "target_version_id": setup["target_version_id"],
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    superseding_compare_run_id = response.json()["data"]["id"]
    assert superseding_compare_run_id != setup["compare_run_id"]
    return superseding_compare_run_id


def _assert_stale_compare_mutation(response) -> None:
    assert response.status_code == 422
    assert "stale" in response.json()["detail"].lower()


def _assert_superseded_compare_mutation(response) -> None:
    assert response.status_code == 422
    assert "superseded" in response.json()["detail"].lower()


def _create_compare_run_with_requirement_links(client, auth_headers, session_factory) -> int:
    compare_run_id = _create_compare_run(client, auth_headers)

    with session_factory() as session:
        change_item = session.scalar(
            select(ChangeItem).where(ChangeItem.compare_run_id == compare_run_id).order_by(ChangeItem.id)
        )
        assert change_item is not None

        requirement = Requirement(
            document_id=change_item.source_version.document_id,
            requirement_code="REQ-LOGIN-001",
            title="Secure login",
            description="The system shall support secure login.",
            source_section=change_item.section_title,
            status="active",
        )
        test_case = CaseModel(
            project_id=change_item.source_version.document.project_id,
            test_case_code="TC-LOGIN-001",
            title="Verify secure login",
            description="Regression coverage for secure login.",
            priority="high",
            status="ready",
        )
        session.add_all([requirement, test_case])
        session.flush()

        session.add(
            RequirementTestCaseMapping(
                requirement_id=requirement.id,
                test_case_id=test_case.id,
                notes="Security traceability",
            )
        )
        session.add(
            ChangeItemRequirementLink(
                change_item_id=change_item.id,
                requirement_id=requirement.id,
                notes="Compare item linked to secure login requirement",
            )
        )
        session.commit()

        return change_item.id


def _seed_active_requirement(session_factory, change_item_id: int, *, code: str = "REQ-LOGIN-001") -> int:
    with session_factory() as session:
        change_item = session.get(ChangeItem, change_item_id)
        assert change_item is not None
        requirement = Requirement(
            document_id=change_item.source_version.document_id,
            requirement_code=code,
            title="Secure login",
            description="The system shall support secure login.",
            source_section=change_item.section_title,
            status="active",
        )
        session.add(requirement)
        session.commit()
        return requirement.id


def test_get_change_item_returns_review_context_and_impact_aggregate(
    client,
    auth_headers,
    session_factory,
):
    change_item_id = _create_compare_run_with_requirement_links(client, auth_headers, session_factory)

    response = client.get(f"/api/v1/change-items/{change_item_id}", headers=auth_headers)

    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["id"] == change_item_id
    assert payload["review_status"] == "open"
    assert payload["linked_requirements"][0]["requirement_code"] == "REQ-LOGIN-001"
    assert payload["impacted_tests"][0]["test_case_code"] == "TC-LOGIN-001"
    assert payload["comments"] == []


def test_patch_change_item_updates_review_status_and_assignee(client, auth_headers):
    change_item_id = _create_compare_run(client, auth_headers)

    response = client.patch(
        f"/api/v1/change-items/{change_item_id}",
        json={"review_status": "resolved", "assignee_user_id": 1},
        headers=auth_headers,
    )

    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["review_status"] == "resolved"
    assert payload["assignee_user_id"] == 1


def test_patch_change_item_rejects_invalid_review_status(client, auth_headers):
    change_item_id = _create_compare_run(client, auth_headers)

    response = client.patch(
        f"/api/v1/change-items/{change_item_id}",
        json={"review_status": "done"},
        headers=auth_headers,
    )

    assert response.status_code == 422


def test_patch_change_item_can_clear_assignee_and_summary(client, auth_headers):
    change_item_id = _create_compare_run(client, auth_headers)

    seed_response = client.patch(
        f"/api/v1/change-items/{change_item_id}",
        json={
            "review_status": "in_review",
            "assignee_user_id": 1,
            "summary": "Follow up on the secure login wording.",
        },
        headers=auth_headers,
    )
    assert seed_response.status_code == 200

    clear_response = client.patch(
        f"/api/v1/change-items/{change_item_id}",
        json={"assignee_user_id": None, "summary": None},
        headers=auth_headers,
    )

    assert clear_response.status_code == 200
    payload = clear_response.json()["data"]
    assert payload["assignee_user_id"] is None
    assert payload["summary"] is None


def test_post_change_item_comment_persists_review_discussion(client, auth_headers):
    change_item_id = _create_compare_run(client, auth_headers)

    response = client.post(
        f"/api/v1/change-items/{change_item_id}/comments",
        json={"content": "Need a security regression check before resolving this item."},
        headers=auth_headers,
    )

    assert response.status_code == 201
    payload = response.json()["data"]
    assert payload["content"] == "Need a security regression check before resolving this item."

    detail_response = client.get(f"/api/v1/change-items/{change_item_id}", headers=auth_headers)
    assert detail_response.status_code == 200
    detail_payload = detail_response.json()["data"]
    assert len(detail_payload["comments"]) == 1
    assert detail_payload["comments"][0]["content"] == payload["content"]


def test_stale_compare_run_rejects_change_item_review_ai_and_traceability_mutations(
    client,
    auth_headers,
    session_factory,
):
    from app.services.ai_traceability import build_suggestion_token

    change_item_id = _create_change_item(client, auth_headers, session_factory)
    existing_link_requirement_id = _seed_active_requirement(
        session_factory,
        change_item_id,
        code="REQ-EXISTING-LINK-001",
    )
    manual_requirement_id = _seed_active_requirement(
        session_factory,
        change_item_id,
        code="REQ-MANUAL-LINK-002",
    )
    ai_requirement_id = _seed_active_requirement(
        session_factory,
        change_item_id,
        code="REQ-AI-LINK-003",
    )

    existing_link_response = client.post(
        f"/api/v1/change-items/{change_item_id}/requirement-links",
        json={"requirement_id": existing_link_requirement_id},
        headers=auth_headers,
    )
    assert existing_link_response.status_code == 201

    _reparse_target_version_for_change_item(client, auth_headers, session_factory, change_item_id)

    _assert_stale_compare_mutation(
        client.patch(
            f"/api/v1/change-items/{change_item_id}",
            json={"review_status": "resolved"},
            headers=auth_headers,
        )
    )
    _assert_stale_compare_mutation(
        client.post(
            f"/api/v1/change-items/{change_item_id}/comments",
            json={"content": "This comment should not attach to stale compare truth."},
            headers=auth_headers,
        )
    )
    _assert_stale_compare_mutation(
        client.post(
            f"/api/v1/change-items/{change_item_id}/ai-review-draft/generate",
            json={"force_regenerate": True},
            headers=auth_headers,
        )
    )
    _assert_stale_compare_mutation(
        client.post(f"/api/v1/change-items/{change_item_id}/suggest-links", headers=auth_headers)
    )
    _assert_stale_compare_mutation(
        client.post(
            f"/api/v1/change-items/{change_item_id}/requirement-links",
            json={"requirement_id": manual_requirement_id},
            headers=auth_headers,
        )
    )
    _assert_stale_compare_mutation(
        client.post(
            f"/api/v1/change-items/{change_item_id}/requirement-links/ai-suggested",
            json={
                "requirement_id": ai_requirement_id,
                "suggestion_token": build_suggestion_token(change_item_id, ai_requirement_id),
            },
            headers=auth_headers,
        )
    )
    _assert_stale_compare_mutation(
        client.delete(
            f"/api/v1/change-items/{change_item_id}/requirement-links/{existing_link_requirement_id}",
            headers=auth_headers,
        )
    )


def test_superseded_compare_run_rejects_change_item_review_mutation(
    client,
    auth_headers,
    session_factory,
):
    change_item_id = _create_change_item(client, auth_headers, session_factory)
    _supersede_compare_run_for_change_item(client, auth_headers, session_factory, change_item_id)

    _assert_superseded_compare_mutation(
        client.patch(
            f"/api/v1/change-items/{change_item_id}",
            json={"review_status": "resolved"},
            headers=auth_headers,
        )
    )


def test_change_item_detail_includes_provider_and_fallback_metadata(
    client,
    auth_headers,
    session_factory,
):
    change_item_id = _create_compare_run(client, auth_headers)

    with session_factory() as session:
        session.add(
            AIReviewDraft(
                change_item_id=change_item_id,
                suggested_assignee_user_id=1,
                recommended_review_status="in_review",
                explanation="AI-generated explanation",
                risk_level="medium",
                draft_comment="Review the secure login impact.",
                suggested_checks="Run authentication regression tests.",
                confidence=0.8,
                generation_status="generated",
                provider_used="openai",
                fallback_used=True,
                error_message=None,
            )
        )
        session.commit()

    response = client.get(f"/api/v1/change-items/{change_item_id}", headers=auth_headers)

    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["ai_review_draft"]["provider_used"] == "openai"
    assert payload["ai_review_draft"]["fallback_used"] is True
    assert payload["ai_review_draft"]["error_message"] is None


def test_change_item_detail_returns_requirement_specific_test_mappings(
    client,
    auth_headers,
    session_factory,
):
    change_item_id = _create_compare_run(client, auth_headers)

    with session_factory() as session:
        change_item = session.get(ChangeItem, change_item_id)
        assert change_item is not None

        requirement_login = Requirement(
            document_id=change_item.source_version.document_id,
            requirement_code="REQ-LOGIN-001",
            title="Secure login",
            description="The system shall support secure login.",
            source_section=change_item.section_title,
            status="active",
        )
        requirement_mfa = Requirement(
            document_id=change_item.source_version.document_id,
            requirement_code="REQ-MFA-002",
            title="Admin MFA",
            description="The system shall enforce MFA for admin users.",
            source_section=change_item.section_title,
            status="active",
        )
        test_login = CaseModel(
            project_id=change_item.source_version.document.project_id,
            test_case_code="TC-LOGIN-001",
            title="Verify secure login",
            description="Regression coverage for secure login.",
            priority="high",
            status="ready",
        )
        test_mfa = CaseModel(
            project_id=change_item.source_version.document.project_id,
            test_case_code="TC-MFA-002",
            title="Verify admin MFA",
            description="Regression coverage for MFA.",
            priority="high",
            status="ready",
        )
        session.add_all([requirement_login, requirement_mfa, test_login, test_mfa])
        session.flush()

        session.add_all(
            [
                RequirementTestCaseMapping(
                    requirement_id=requirement_login.id,
                    test_case_id=test_login.id,
                    notes="Login traceability",
                ),
                RequirementTestCaseMapping(
                    requirement_id=requirement_mfa.id,
                    test_case_id=test_mfa.id,
                    notes="MFA traceability",
                ),
                ChangeItemRequirementLink(
                    change_item_id=change_item.id,
                    requirement_id=requirement_login.id,
                    notes="Login requirement link",
                ),
                ChangeItemRequirementLink(
                    change_item_id=change_item.id,
                    requirement_id=requirement_mfa.id,
                    notes="MFA requirement link",
                ),
            ]
        )
        session.commit()

    response = client.get(f"/api/v1/change-items/{change_item_id}", headers=auth_headers)

    assert response.status_code == 200
    payload = response.json()["data"]
    linked_requirements = {item["requirement_code"]: item for item in payload["linked_requirements"]}
    assert [item["test_case_code"] for item in linked_requirements["REQ-LOGIN-001"]["mapped_test_cases"]] == [
        "TC-LOGIN-001"
    ]
    assert [item["test_case_code"] for item in linked_requirements["REQ-MFA-002"]["mapped_test_cases"]] == [
        "TC-MFA-002"
    ]
    assert sorted(item["test_case_code"] for item in payload["impacted_tests"]) == [
        "TC-LOGIN-001",
        "TC-MFA-002",
    ]


def test_manual_requirement_link_ignores_client_supplied_ai_link_type(
    client,
    auth_headers,
    session_factory,
):
    change_item_id = _create_compare_run(client, auth_headers)
    requirement_id = _seed_active_requirement(session_factory, change_item_id)

    response = client.post(
        f"/api/v1/change-items/{change_item_id}/requirement-links",
        json={
            "requirement_id": requirement_id,
            "notes": "Manual traceability link",
            "link_type": "ai_suggested",
        },
        headers=auth_headers,
    )

    assert response.status_code == 201
    payload = response.json()["data"]
    assert payload["linked_requirements"][0]["link_type"] == "manual"


def test_requirement_link_with_requirement_from_inaccessible_project_returns_404(
    client,
    auth_headers,
    register_user,
):
    change_item_id = _create_compare_run(client, auth_headers)
    outsider = register_user(email="traceability-outsider@example.com", display_name="Traceability Outsider")

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Outsider Traceability Project", "description": "Different tenant"},
        headers=outsider["headers"],
    )
    assert project_response.status_code == 201
    outsider_project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{outsider_project_id}/documents",
        json={"title": "Outsider requirements", "document_type": "SPEC"},
        headers=outsider["headers"],
    )
    assert document_response.status_code == 201
    outsider_document_id = document_response.json()["data"]["id"]
    requirement_response = client.post(
        f"/api/v1/projects/{outsider_project_id}/requirements",
        json={
            "document_id": outsider_document_id,
            "requirement_code": "REQ-OUTSIDER-001",
            "title": "Outsider-only requirement",
        },
        headers=outsider["headers"],
    )
    assert requirement_response.status_code == 201
    outsider_requirement_id = requirement_response.json()["data"]["id"]

    response = client.post(
        f"/api/v1/change-items/{change_item_id}/requirement-links",
        json={"requirement_id": outsider_requirement_id},
        headers=auth_headers,
    )

    assert response.status_code == 404


def test_ai_traceability_suggestion_acceptance_requires_server_token(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from app.services import ai_traceability as ai_traceability_service

    change_item_id = _create_compare_run(client, auth_headers)
    requirement_id = _seed_active_requirement(session_factory, change_item_id)

    class FakeTraceabilityAdapter:
        def generate_traceability_suggestions(self, payload):
            return NormalizedTraceabilitySuggestionResult(
                suggestions=[
                    NormalizedTraceabilitySuggestion(
                        requirement_code="REQ-LOGIN-001",
                        title="Secure login",
                        confidence=0.86,
                        rationale="The change strengthens login security.",
                        relevance_type="directly_affected",
                    ),
                    NormalizedTraceabilitySuggestion(
                        requirement_code="REQ-HALLUCINATED-999",
                        title="Hallucinated obligation",
                        confidence=0.99,
                        rationale="Should be discarded because it was not in the prompt.",
                        relevance_type="related",
                    ),
                ],
                provider_used="test-provider",
                fallback_used=False,
                error_message=None,
            )

    monkeypatch.setattr(ai_traceability_service, "get_llm_adapter", lambda: FakeTraceabilityAdapter())

    suggest_response = client.post(
        f"/api/v1/change-items/{change_item_id}/suggest-links",
        headers=auth_headers,
    )

    assert suggest_response.status_code == 200
    suggestion_payload = suggest_response.json()["data"]
    assert suggestion_payload["provider_used"] == "test-provider"
    assert [item["requirement_id"] for item in suggestion_payload["suggestions"]] == [requirement_id]
    suggestion_token = suggestion_payload["suggestions"][0]["suggestion_token"]
    assert suggestion_token

    spoof_response = client.post(
        f"/api/v1/change-items/{change_item_id}/requirement-links/ai-suggested",
        json={"requirement_id": requirement_id, "suggestion_token": "0" * 64},
        headers=auth_headers,
    )
    assert spoof_response.status_code == 400

    accept_response = client.post(
        f"/api/v1/change-items/{change_item_id}/requirement-links/ai-suggested",
        json={"requirement_id": requirement_id, "suggestion_token": suggestion_token},
        headers=auth_headers,
    )

    assert accept_response.status_code == 201
    payload = accept_response.json()["data"]
    assert payload["linked_requirements"][0]["link_type"] == "ai_suggested"


def test_get_change_item_detail_uses_selectinload_without_cartesian_join(
    client,
    auth_headers,
    session_factory,
):
    from sqlalchemy import event

    from app.models import ReviewComment
    from app.services import change_items as change_item_service

    change_item_id = _create_compare_run(client, auth_headers)
    with session_factory() as session:
        change_item = session.get(ChangeItem, change_item_id)
        assert change_item is not None
        document_id = change_item.source_version.document_id
        project_id = change_item.source_version.document.project_id

        for idx in range(5):
            session.add(
                ReviewComment(
                    change_item_id=change_item_id,
                    author_user_id=1,
                    content=f"Comment {idx}",
                )
            )
            req = Requirement(
                document_id=document_id,
                requirement_code=f"REQ-CART-{idx:03d}",
                title=f"Requirement {idx}",
                status="active",
            )
            tc = CaseModel(
                project_id=project_id,
                test_case_code=f"TC-CART-{idx:03d}",
                title=f"Test case {idx}",
                priority="high",
                status="ready",
            )
            session.add_all([req, tc])
            session.flush()
            session.add(
                RequirementTestCaseMapping(
                    requirement_id=req.id,
                    test_case_id=tc.id,
                )
            )
            session.add(
                ChangeItemRequirementLink(
                    change_item_id=change_item_id,
                    requirement_id=req.id,
                    link_type="manual",
                )
            )
        session.commit()

    queries: list[str] = []
    engine = session_factory.kw["bind"]

    def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement)

    with session_factory() as session:
        event.listen(engine, "before_cursor_execute", _before_cursor_execute)
        try:
            detail = change_item_service.get_change_item_detail(session, change_item_id)
        finally:
            event.remove(engine, "before_cursor_execute", _before_cursor_execute)

    assert len(detail["comments"]) == 5
    assert len(detail["linked_requirements"]) == 5
    assert len(detail["impacted_tests"]) == 5
    assert len(queries) <= 6
    assert not any(
        "review_comments" in q and "change_item_requirement_links" in q
        for q in queries
    )


def test_ai_traceability_includes_manual_and_null_status_requirements_and_excludes_inactive(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from app.services import ai_traceability as ai_traceability_service

    change_item_id = _create_compare_run(client, auth_headers)
    with session_factory() as session:
        change_item = session.get(ChangeItem, change_item_id)
        assert change_item is not None
        document_id = change_item.source_version.document_id
        project_id = change_item.source_version.document.project_id

        legacy_null_req = Requirement(
            document_id=document_id,
            requirement_code="REQ-LEGACY-NULL-002",
            title="Legacy obligation with NULL status",
            status=None,
        )
        session.add(legacy_null_req)
        session.commit()
        legacy_null_req_id = legacy_null_req.id

    manual_response = client.post(
        f"/api/v1/projects/{project_id}/requirements",
        json={
            "document_id": document_id,
            "requirement_code": "REQ-MANUAL-001",
            "title": "Manually created obligation",
        },
        headers=auth_headers,
    )
    assert manual_response.status_code == 201
    manual_req_id = manual_response.json()["data"]["id"]
    assert manual_response.json()["data"]["status"] == "active"

    inactive_response = client.post(
        f"/api/v1/projects/{project_id}/requirements",
        json={
            "document_id": document_id,
            "requirement_code": "REQ-INACTIVE-003",
            "title": "Inactive obligation",
            "status": "inactive",
        },
        headers=auth_headers,
    )
    assert inactive_response.status_code == 201

    captured_codes: list[str] = []

    class FakeTraceabilityAdapter:
        def generate_traceability_suggestions(self, payload):
            captured_codes.extend(item["requirement_code"] for item in payload["obligations"])
            return NormalizedTraceabilitySuggestionResult(
                suggestions=[
                    NormalizedTraceabilitySuggestion(
                        requirement_code=item["requirement_code"],
                        title=item["title"],
                        confidence=0.85,
                        rationale="Related to change.",
                        relevance_type="directly_affected",
                    )
                    for item in payload["obligations"]
                ],
                provider_used="test-provider",
                fallback_used=False,
                error_message=None,
            )

    monkeypatch.setattr(ai_traceability_service, "get_llm_adapter", lambda: FakeTraceabilityAdapter())

    suggest_response = client.post(
        f"/api/v1/change-items/{change_item_id}/suggest-links",
        headers=auth_headers,
    )
    assert suggest_response.status_code == 200
    assert sorted(captured_codes) == ["REQ-LEGACY-NULL-002", "REQ-MANUAL-001"]
    returned_ids = {item["requirement_id"] for item in suggest_response.json()["data"]["suggestions"]}
    assert returned_ids == {manual_req_id, legacy_null_req_id}


def test_verify_suggestion_token_rejects_bad_hmac_before_querying_database():
    import pytest
    from fastapi import HTTPException
    from app.services import ai_traceability as ai_traceability_service

    class NoQuerySession:
        def get(self, *args, **kwargs):
            raise AssertionError("Database must not be queried before HMAC verification")

        def execute(self, *args, **kwargs):
            raise AssertionError("Database must not be queried before HMAC verification")

        def scalar(self, *args, **kwargs):
            raise AssertionError("Database must not be queried before HMAC verification")

    with pytest.raises(HTTPException) as exc_info:
        ai_traceability_service.verify_suggestion_token(
            NoQuerySession(),
            change_item_id=123,
            requirement_id=456,
            suggestion_token="0" * 64,
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "Invalid AI suggestion token"

    with pytest.raises(HTTPException) as unicode_exc:
        ai_traceability_service.verify_suggestion_token(
            NoQuerySession(),
            change_item_id=123,
            requirement_id=456,
            suggestion_token="é" * 64,
        )

    assert unicode_exc.value.status_code == 400
    assert unicode_exc.value.detail == "Invalid AI suggestion token"

