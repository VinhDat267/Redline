from pgvector.sqlalchemy import HALFVEC
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError

from app.core.database import enable_sqlite_foreign_keys
from app.core.vector_config import EMBEDDING_DIMENSIONS
from app.models import (
    ActivityLog,
    AIBatchJob,
    AIBatchJobItem,
    AIRequirementCandidate,
    AIReviewDraft,
    AITaskJob,
    ChangeItem,
    ChangeItemRequirementLink,
    ChatAttempt,
    ChatMessage,
    ChatSession,
    CompareRun,
    Document,
    DocumentBlock,
    DocumentParseRun,
    DocumentSurface,
    DocumentTable,
    DocumentTableCell,
    DocumentTableColumn,
    DocumentTableRow,
    DocumentVersion,
    Project,
    ProjectInvitation,
    ProjectMember,
    Requirement,
    RequirementTestCaseMapping,
    ReviewComment,
    TestCase as TestCaseModel,
    User,
    UserNotification,
)
from app.models.types import EmbeddingVectorType


def test_full_erd_baseline_tables_exist(session_factory):
    with session_factory() as session:
        inspector = inspect(session.bind)
        table_names = set(inspector.get_table_names())

    assert table_names == {
        "activity_logs",
        "ai_batch_job_items",
        "ai_batch_jobs",
        "ai_requirement_candidates",
        "ai_review_drafts",
        "ai_task_jobs",
        "auth_rate_limit_buckets",
        "chat_attempts",
        "chat_messages",
        "chat_sessions",
        "change_item_requirement_links",
        "change_items",
        "compare_runs",
        "document_parse_runs",
        "document_surfaces",
        "document_table_cells",
        "document_table_columns",
        "document_table_rows",
        "document_tables",
        "document_blocks",
        "document_versions",
        "documents",
        "project_invitations",
        "project_members",
        "projects",
        "requirement_test_case_mappings",
        "requirements",
        "review_comments",
        "test_cases",
        "user_notifications",
        "users",
    }


def test_link_and_mapping_tables_match_erd_timestamps(session_factory):
    with session_factory() as session:
        inspector = inspect(session.bind)
        link_columns = {column["name"] for column in inspector.get_columns("change_item_requirement_links")}
        mapping_columns = {
            column["name"] for column in inspector.get_columns("requirement_test_case_mappings")
        }

    assert link_columns == {"id", "change_item_id", "requirement_id", "link_type", "notes", "created_at"}
    assert mapping_columns == {"id", "requirement_id", "test_case_id", "mapping_type", "notes", "created_at"}


def test_parser_and_compare_core_tables_expose_new_columns(session_factory):
    with session_factory() as session:
        inspector = inspect(session.bind)
        user_columns = {column["name"] for column in inspector.get_columns("users")}
        document_version_columns = {
            column["name"] for column in inspector.get_columns("document_versions")
        }
        document_block_columns = {
            column["name"] for column in inspector.get_columns("document_blocks")
        }
        chat_session_columns = {
            column["name"] for column in inspector.get_columns("chat_sessions")
        }
        chat_message_columns = {
            column["name"] for column in inspector.get_columns("chat_messages")
        }
        chat_attempt_columns = {
            column["name"] for column in inspector.get_columns("chat_attempts")
        }
        rate_limit_bucket_columns = {
            column["name"] for column in inspector.get_columns("auth_rate_limit_buckets")
        }
        compare_run_columns = {column["name"] for column in inspector.get_columns("compare_runs")}
        change_item_columns = {column["name"] for column in inspector.get_columns("change_items")}

    assert {"password_hash", "google_sub", "token_version"} <= user_columns
    assert {
        "bucket_key",
        "window_start_epoch",
        "attempt_count",
        "updated_at_epoch",
    } <= rate_limit_bucket_columns
    assert {"active_parse_run_id", "parse_status", "parsed_snapshot"} <= document_version_columns
    assert {
        "parse_run_id",
        "surface_id",
        "surface_order_index",
        "embedding_provider",
        "embedding_vector",
        "embedding_vector_json",
        "embedding_generated_at",
    } <= document_block_columns
    assert {
        "contract_id",
        "draft_id",
        "compare_run_id",
        "created_by_user_id",
        "title",
        "created_at",
        "updated_at",
    } <= chat_session_columns
    assert {
        "session_id",
        "role",
        "content",
        "citations_json",
        "provider_used",
        "created_at",
        "updated_at",
    } <= chat_message_columns
    assert {
        "session_id",
        "draft_id",
        "user_message_id",
        "supersedes_attempt_id",
        "status",
        "provider_used",
        "client_request_id",
        "error_code",
        "error_detail",
        "cancel_requested_at",
        "created_at",
        "updated_at",
    } <= chat_attempt_columns
    assert {
        "source_parse_run_id",
        "target_parse_run_id",
        "compare_version",
        "error_message",
        "warning_count",
        "summary_json",
    } <= compare_run_columns
    assert {
        "surface_type",
        "surface_key",
        "container_type",
        "container_key",
        "table_key",
        "row_key",
        "change_context_json",
        "structured_diff_json",
    } <= change_item_columns


def test_ai_requirement_candidate_table_preserves_suggestion_boundary(session_factory):
    with session_factory() as session:
        inspector = inspect(session.bind)
        candidate_columns = {
            column["name"] for column in inspector.get_columns("ai_requirement_candidates")
        }

    assert {
        "document_version_id",
        "parse_run_id",
        "document_block_id",
        "accepted_requirement_id",
        "requirement_code",
        "title",
        "description",
        "source_section",
        "source_block_key",
        "confidence",
        "status",
        "provider_used",
        "fallback_used",
        "error_message",
        "raw_ai_payload",
        "generated_at",
        "decided_at",
        "rejection_reason",
    } <= candidate_columns


def test_phase1_security_and_ratelimit_columns_exist(session_factory):
    with session_factory() as session:
        inspector = inspect(session.bind)
        user_cols = {c["name"] for c in inspector.get_columns("users")}
        invite_cols = {c["name"] for c in inspector.get_columns("project_invitations")}
        invite_indexes = {idx["name"] for idx in inspector.get_indexes("project_invitations")}
        bucket_cols = {c["name"] for c in inspector.get_columns("auth_rate_limit_buckets")}
        bucket_indexes = {idx["name"] for idx in inspector.get_indexes("auth_rate_limit_buckets")}
        doc_block_indexes = {idx["name"] for idx in inspector.get_indexes("document_blocks")}

    assert "email_verified" in user_cols
    assert "invite_token_hash" in invite_cols
    assert "ix_project_invitations_invite_token_hash" in invite_indexes
    assert "expires_at_epoch" in bucket_cols
    assert "ix_auth_rate_limit_buckets_expires_at_epoch" in bucket_indexes
    assert "ix_document_blocks_embedding_vector_hnsw" not in doc_block_indexes


def test_document_block_embedding_vector_uses_halfvec_and_hnsw_index():
    vector_type = EmbeddingVectorType(EMBEDDING_DIMENSIONS)
    pg_impl = vector_type.load_dialect_impl(postgresql.dialect())

    assert isinstance(pg_impl, HALFVEC)
    assert pg_impl.dim == EMBEDDING_DIMENSIONS
    assert EmbeddingVectorType.comparator_factory is HALFVEC.comparator_factory

    hnsw_indexes = {
        idx.name: idx
        for idx in DocumentBlock.__table__.indexes
        if idx.name == "ix_document_blocks_embedding_vector_hnsw"
    }
    assert "ix_document_blocks_embedding_vector_hnsw" in hnsw_indexes
    hnsw_index = hnsw_indexes["ix_document_blocks_embedding_vector_hnsw"]
    assert hnsw_index.dialect_options["postgresql"]["using"] == "hnsw"
    assert hnsw_index.dialect_options["postgresql"]["ops"] == {
        "embedding_vector": "halfvec_cosine_ops"
    }


def _seed_full_dependent_graph(session, *, suffix: str) -> dict[str, int]:
    user = User(
        email=f"fk-owner-{suffix}@example.com",
        display_name=f"FK Owner {suffix}",
        password_hash="hash",
    )
    session.add(user)
    session.flush()

    project = Project(name=f"Project {suffix}", description="Cascade test project")
    session.add(project)
    session.flush()

    member = ProjectMember(project_id=project.id, user_id=user.id, role="owner")
    invitation = ProjectInvitation(
        project_id=project.id,
        email=f"invitee-{suffix}@example.com",
        role="reviewer",
        invited_by_user_id=user.id,
    )
    activity_log = ActivityLog(
        project_id=project.id,
        user_id=user.id,
        action="created",
        entity_type="project",
        entity_id=project.id,
        description="Seeded project",
    )
    notification = UserNotification(
        user_id=user.id,
        notification_type="project_invite",
        title=f"Invite {suffix}",
        project_id=project.id,
        project_name=project.name,
        actor_display_name=user.display_name,
    )
    test_case = TestCaseModel(
        project_id=project.id,
        test_case_code=f"TC-{suffix}",
        title="Verify cascade",
    )
    doc = Document(project_id=project.id, title=f"Contract {suffix}")
    session.add_all([member, invitation, activity_log, notification, test_case, doc])
    session.flush()

    v1 = DocumentVersion(
        document_id=doc.id,
        version_label="v1",
        file_name="v1.docx",
        file_path=f"doc-{doc.id}/v1.docx",
        uploaded_by_user_id=user.id,
        parse_status="parsed",
    )
    v2 = DocumentVersion(
        document_id=doc.id,
        version_label="v2",
        file_name="v2.docx",
        file_path=f"doc-{doc.id}/v2.docx",
        uploaded_by_user_id=user.id,
        parse_status="parsed",
    )
    session.add_all([v1, v2])
    session.flush()

    pr1 = DocumentParseRun(document_version_id=v1.id, parser_version="v2", status="parsed")
    pr2 = DocumentParseRun(document_version_id=v2.id, parser_version="v2", status="parsed")
    session.add_all([pr1, pr2])
    session.flush()

    v1.active_parse_run_id = pr1.id
    v2.active_parse_run_id = pr2.id
    session.flush()

    s1 = DocumentSurface(
        parse_run_id=pr1.id,
        surface_type="body",
        surface_key="body-main",
        logical_order_index=0,
    )
    s2 = DocumentSurface(
        parse_run_id=pr2.id,
        surface_type="body",
        surface_key="body-main",
        logical_order_index=0,
    )
    session.add_all([s1, s2])
    session.flush()

    b1 = DocumentBlock(
        document_version_id=v1.id,
        parse_run_id=pr1.id,
        surface_id=s1.id,
        block_key="b-1",
        block_type="paragraph",
        order_index=0,
        surface_order_index=0,
        raw_content="Old text",
        normalized_content="old text",
    )
    b2 = DocumentBlock(
        document_version_id=v2.id,
        parse_run_id=pr2.id,
        surface_id=s2.id,
        block_key="b-1",
        block_type="table_row",
        order_index=0,
        surface_order_index=0,
        raw_content="New text",
        normalized_content="new text",
    )
    session.add_all([b1, b2])
    session.flush()

    tbl = DocumentTable(
        document_version_id=v2.id,
        parse_run_id=pr2.id,
        surface_id=s2.id,
        table_key="tbl-1",
        table_order_index=0,
        header_strategy="first_row",
    )
    session.add(tbl)
    session.flush()

    col = DocumentTableColumn(
        table_id=tbl.id,
        column_key="col-0",
        column_index=0,
        header_text="Clause",
        normalized_header_text="clause",
        source_kind="cell",
    )
    row = DocumentTableRow(
        table_id=tbl.id,
        document_block_id=b2.id,
        row_key="row-0",
        row_index=0,
        structured_row_json="{}",
    )
    session.add_all([col, row])
    session.flush()

    cell = DocumentTableCell(
        row_id=row.id,
        column_id=col.id,
        cell_key="cell-0-0",
        column_index=0,
        raw_content="Value",
        normalized_content="value",
    )
    compare_run = CompareRun(
        source_version_id=v1.id,
        target_version_id=v2.id,
        source_parse_run_id=pr1.id,
        target_parse_run_id=pr2.id,
        triggered_by_user_id=user.id,
        compare_status="completed",
    )
    req = Requirement(
        document_id=doc.id,
        requirement_code=f"REQ-{suffix}",
        title="Must match",
    )
    session.add_all([cell, compare_run, req])
    session.flush()

    change_item = ChangeItem(
        compare_run_id=compare_run.id,
        source_version_id=v1.id,
        target_version_id=v2.id,
        source_block_id=b1.id,
        target_block_id=b2.id,
        change_type="modified",
        surface_type="body",
        surface_key="body-main",
        review_status="open",
        assignee_user_id=user.id,
    )
    session.add(change_item)
    session.flush()

    review_draft = AIReviewDraft(
        change_item_id=change_item.id,
        suggested_assignee_user_id=user.id,
        explanation="Changed",
        generation_status="generated",
    )
    comment = ReviewComment(
        change_item_id=change_item.id,
        author_user_id=user.id,
        content="Looks important",
    )
    link = ChangeItemRequirementLink(change_item_id=change_item.id, requirement_id=req.id)
    rtm = RequirementTestCaseMapping(requirement_id=req.id, test_case_id=test_case.id)
    batch_job = AIBatchJob(
        compare_run_id=compare_run.id,
        requested_by_user_id=user.id,
        status="completed",
    )
    task_job = AITaskJob(
        project_id=project.id,
        task_type="ai_summary",
        target_type="compare_run",
        target_id=compare_run.id,
        status="completed",
        requested_by_user_id=user.id,
    )
    candidate = AIRequirementCandidate(
        document_version_id=v2.id,
        parse_run_id=pr2.id,
        document_block_id=b2.id,
        accepted_requirement_id=req.id,
        requirement_code=f"CAND-{suffix}",
        title="Candidate",
        source_block_key="b-1",
    )
    draft_chat = ChatSession(
        contract_id=doc.id,
        draft_id=v2.id,
        compare_run_id=None,
        created_by_user_id=user.id,
        title="Draft chat",
    )
    compare_chat = ChatSession(
        contract_id=doc.id,
        draft_id=v2.id,
        compare_run_id=compare_run.id,
        created_by_user_id=user.id,
        title="Compare chat",
    )
    session.add_all([review_draft, comment, link, rtm, batch_job, task_job, candidate, draft_chat, compare_chat])
    session.flush()

    batch_item = AIBatchJobItem(job_id=batch_job.id, change_item_id=change_item.id, status="completed")
    msg1 = ChatMessage(session_id=draft_chat.id, role="user", content="Question 1")
    msg2 = ChatMessage(session_id=compare_chat.id, role="user", content="Question 2")
    session.add_all([batch_item, msg1, msg2])
    session.flush()

    att1 = ChatAttempt(
        session_id=draft_chat.id,
        draft_id=v2.id,
        user_message_id=msg1.id,
        status="failed",
        client_request_id=f"req-1-{suffix}",
    )
    session.add(att1)
    session.flush()

    att2 = ChatAttempt(
        session_id=draft_chat.id,
        draft_id=v2.id,
        user_message_id=msg1.id,
        supersedes_attempt_id=att1.id,
        status="completed",
        client_request_id=f"req-2-{suffix}",
    )
    att3 = ChatAttempt(
        session_id=compare_chat.id,
        draft_id=v2.id,
        user_message_id=msg2.id,
        status="completed",
        client_request_id=f"req-3-{suffix}",
    )
    session.add_all([att2, att3])
    session.commit()

    return {
        "user_id": user.id,
        "project_id": project.id,
        "document_id": doc.id,
        "notification_id": notification.id,
        "pr1_id": pr1.id,
        "pr2_id": pr2.id,
        "v1_id": v1.id,
        "v2_id": v2.id,
        "b1_id": b1.id,
        "b2_id": b2.id,
        "col_id": col.id,
        "cell_id": cell.id,
        "att1_id": att1.id,
        "att2_id": att2.id,
        "change_item_id": change_item.id,
    }


def test_sqlite_foreign_keys_pragma_enabled_and_document_project_cascade_delete(session_factory):
    custom_engine = enable_sqlite_foreign_keys(create_engine("sqlite:///:memory:"))
    try:
        with custom_engine.connect() as conn:
            assert conn.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
    finally:
        custom_engine.dispose()

    with session_factory() as session:
        assert session.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
        ids = _seed_full_dependent_graph(session, suffix="doc")

        # Raw SQL delete of Document exercises DB-level ON DELETE without ORM helpers.
        session.execute(text("DELETE FROM documents WHERE id = :id"), {"id": ids["document_id"]})
        session.commit()

        for table in (
            "documents",
            "document_versions",
            "document_parse_runs",
            "document_surfaces",
            "document_blocks",
            "document_tables",
            "document_table_columns",
            "document_table_rows",
            "document_table_cells",
            "compare_runs",
            "change_items",
            "ai_review_drafts",
            "review_comments",
            "requirements",
            "change_item_requirement_links",
            "requirement_test_case_mappings",
            "ai_batch_jobs",
            "ai_batch_job_items",
            "ai_requirement_candidates",
            "chat_sessions",
            "chat_messages",
            "chat_attempts",
        ):
            remaining = session.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
            assert remaining == 0, f"Expected 0 rows in {table} after document delete, got {remaining}"

        # Project and project-owned entities remain intact.
        assert session.execute(text("SELECT COUNT(*) FROM projects")).scalar_one() == 1
        assert session.execute(text("SELECT COUNT(*) FROM project_members")).scalar_one() == 1
        assert session.execute(text("SELECT COUNT(*) FROM project_invitations")).scalar_one() == 1
        assert session.execute(text("SELECT COUNT(*) FROM activity_logs")).scalar_one() == 1
        assert session.execute(text("SELECT COUNT(*) FROM test_cases")).scalar_one() == 1
        assert session.execute(text("SELECT COUNT(*) FROM user_notifications")).scalar_one() == 1
        assert session.execute(text("SELECT COUNT(*) FROM ai_task_jobs")).scalar_one() == 1

    # Seed a full project + document graph and verify raw SQL DELETE FROM projects.
    with session_factory() as session:
        proj_ids = _seed_full_dependent_graph(session, suffix="proj")
        session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": proj_ids["project_id"]})
        session.commit()

        for table in (
            "project_members",
            "project_invitations",
            "activity_logs",
            "test_cases",
            "ai_task_jobs",
            "documents",
            "document_versions",
            "document_parse_runs",
            "document_surfaces",
            "document_blocks",
            "document_tables",
            "document_table_columns",
            "document_table_rows",
            "document_table_cells",
            "compare_runs",
            "change_items",
            "ai_review_drafts",
            "review_comments",
            "requirements",
            "change_item_requirement_links",
            "requirement_test_case_mappings",
            "ai_batch_jobs",
            "ai_batch_job_items",
            "ai_requirement_candidates",
            "chat_sessions",
            "chat_messages",
            "chat_attempts",
        ):
            if table in ("project_members", "project_invitations", "activity_logs", "test_cases", "ai_task_jobs"):
                count = session.execute(
                    text(f"SELECT COUNT(*) FROM {table} WHERE project_id = :pid"),
                    {"pid": proj_ids["project_id"]},
                ).scalar_one()
            else:
                count = session.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
            assert count == 0, f"Expected 0 rows in {table} after project delete, got {count}"

        # Notification stays with project_id = NULL via ON DELETE SET NULL.
        notif_project_id = session.execute(
            text("SELECT project_id FROM user_notifications WHERE id = :nid"),
            {"nid": proj_ids["notification_id"]},
        ).scalar_one()
        assert notif_project_id is None


def test_sqlite_set_null_and_creator_fk_restrictions(session_factory):
    with session_factory() as session:
        ids = _seed_full_dependent_graph(session, suffix="setnull")

        # Deleting a parse run nulls document_versions.active_parse_run_id (and cascades its own runs/blocks).
        session.execute(text("DELETE FROM document_parse_runs WHERE id = :id"), {"id": ids["pr2_id"]})
        session.commit()
        active_pr = session.execute(
            text("SELECT active_parse_run_id FROM document_versions WHERE id = :vid"),
            {"vid": ids["v2_id"]},
        ).scalar_one()
        assert active_pr is None

        # Re-seed a fresh graph to check column_id SET NULL, supersedes_attempt_id SET NULL, and user RESTRICT.
        ids2 = _seed_full_dependent_graph(session, suffix="setnull2")
        session.execute(text("DELETE FROM document_table_columns WHERE id = :id"), {"id": ids2["col_id"]})
        session.execute(text("DELETE FROM chat_attempts WHERE id = :id"), {"id": ids2["att1_id"]})
        session.commit()

        cell_col_id = session.execute(
            text("SELECT column_id FROM document_table_cells WHERE id = :cid"),
            {"cid": ids2["cell_id"]},
        ).scalar_one()
        assert cell_col_id is None

        superseded = session.execute(
            text("SELECT supersedes_attempt_id FROM chat_attempts WHERE id = :aid"),
            {"aid": ids2["att2_id"]},
        ).scalar_one()
        assert superseded is None

        # Non-nullable creator FKs (activity_logs.user_id / chat_sessions.created_by_user_id / review_comments.author_user_id)
        # must reject deleting a referenced user.
        with pytest.raises(IntegrityError):
            session.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": ids2["user_id"]})
            session.commit()
        session.rollback()


def test_all_model_datetime_columns_are_timezone_aware(session_factory):
    from datetime import UTC
    from sqlalchemy import DateTime
    from sqlalchemy.types import TypeDecorator
    from app.models import Base

    pg_dialect = postgresql.dialect()
    naive_columns: list[str] = []
    checked_count = 0

    for table in sorted(Base.metadata.tables.values(), key=lambda t: t.name):
        for column in table.columns:
            pg_type = (
                column.type.load_dialect_impl(pg_dialect)
                if isinstance(column.type, TypeDecorator)
                else column.type.dialect_impl(pg_dialect)
            )
            if isinstance(pg_type, DateTime):
                checked_count += 1
                if not pg_type.timezone:
                    naive_columns.append(f"{table.name}.{column.name}")

    assert checked_count >= 52
    assert naive_columns == []

    # Round-trip a model through the test session to verify aware UTC datetimes on read.
    with session_factory() as session:
        project = Project(name="TZ Aware Check")
        session.add(project)
        session.commit()
        session.refresh(project)
        assert project.created_at.tzinfo == UTC
        assert project.updated_at.tzinfo == UTC


def test_composite_indexes_exist_for_project_and_status_filters(session_factory):
    expected_indexes = {
        "documents": {
            "ix_documents_project_id_document_type",
            "ix_documents_project_id_updated_at",
        },
        "document_versions": {
            "ix_document_versions_document_id_parse_status",
        },
        "compare_runs": {
            "ix_compare_runs_source_target",
            "ix_compare_runs_target_status",
        },
        "change_items": {
            "ix_change_items_compare_run_review_status",
            "ix_change_items_compare_run_change_type",
            "ix_change_items_compare_run_assignee",
        },
        "ai_batch_jobs": {
            "ix_ai_batch_jobs_compare_run_status",
        },
        "ai_requirement_candidates": {
            "ix_ai_req_candidates_version_status",
            "ix_ai_req_candidates_version_parse_id",
        },
        "project_invitations": {
            "ix_project_invitations_project_status",
            "ix_project_invitations_email_status",
        },
        "user_notifications": {
            "ix_user_notifications_user_read_created",
            "ix_user_notifications_user_id_id",
            "ix_user_notifications_user_read_id",
            "ix_user_notifications_project_id",
        },
        "activity_logs": {
            "ix_activity_logs_project_created",
            "ix_activity_logs_project_created_id",
        },
        "requirements": {
            "ix_requirements_document_status",
        },
        "test_cases": {
            "ix_test_cases_project_status",
        },
    }

    with session_factory() as session:
        inspector = inspect(session.bind)
        for table_name, required_names in expected_indexes.items():
            actual_names = {idx["name"] for idx in inspector.get_indexes(table_name)}
            missing = required_names - actual_names
            assert not missing, f"Missing composite indexes on {table_name}: {missing}"

