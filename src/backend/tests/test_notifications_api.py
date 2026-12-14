"""Tests for the user notifications API endpoints."""

from app.services import notifications as notification_service


def test_notifications_endpoints_require_authentication(client):
    assert client.get("/api/v1/notifications").status_code == 401
    assert client.patch("/api/v1/notifications/1/read").status_code == 401
    assert client.post("/api/v1/notifications/read-all").status_code == 401


def test_notifications_list_filter_mark_read_and_read_all(
    client,
    register_user,
    session_factory,
):
    alice = register_user(email="notif-alice@example.com", display_name="Alice")
    bob = register_user(email="notif-bob@example.com", display_name="Bob")

    with session_factory() as session:
        n1 = notification_service.create_notification(
            session,
            user_id=alice["user"]["id"],
            notification_type=notification_service.NOTIF_REVIEW_COMMENT,
            title="First comment",
            body="Bob commented on clause 1.",
            project_name="Alpha",
            actor_display_name="Bob",
        )
        n2 = notification_service.create_notification(
            session,
            user_id=alice["user"]["id"],
            notification_type=notification_service.NOTIF_CHANGE_ASSIGNED,
            title="Assigned change",
            body="You were assigned clause 2.",
            project_name="Alpha",
            actor_display_name="Bob",
        )
        n_bob = notification_service.create_notification(
            session,
            user_id=bob["user"]["id"],
            notification_type=notification_service.NOTIF_DOCUMENT_UPLOADED,
            title="Bob document",
            body="New document uploaded.",
            project_name="Beta",
            actor_display_name="Alice",
        )
        session.commit()
        n1_id, n2_id, n_bob_id = n1.id, n2.id, n_bob.id

    # List all notifications for Alice
    list_res = client.get("/api/v1/notifications", headers=alice["headers"])
    assert list_res.status_code == 200
    list_data = list_res.json()["data"]
    assert list_data["unread_count"] == 2
    assert {item["id"] for item in list_data["items"]} == {n1_id, n2_id}
    assert all(item["is_read"] is False for item in list_data["items"])

    # Bob cannot mark Alice's notification as read -> 404
    cross_user_res = client.patch(f"/api/v1/notifications/{n1_id}/read", headers=bob["headers"])
    assert cross_user_res.status_code == 404

    # Non-existent notification -> 404
    missing_res = client.patch("/api/v1/notifications/999999/read", headers=alice["headers"])
    assert missing_res.status_code == 404

    # Alice marks n1 read
    read_one = client.patch(f"/api/v1/notifications/{n1_id}/read", headers=alice["headers"])
    assert read_one.status_code == 200
    read_item = read_one.json()["data"]
    assert read_item["id"] == n1_id
    assert read_item["is_read"] is True
    assert read_item["read_at"] is not None

    # unread_only=true returns only n2
    unread_res = client.get("/api/v1/notifications?unread_only=true", headers=alice["headers"])
    assert unread_res.status_code == 200
    unread_data = unread_res.json()["data"]
    assert unread_data["unread_count"] == 1
    assert [item["id"] for item in unread_data["items"]] == [n2_id]

    # Alice marks all remaining notifications read
    read_all = client.post("/api/v1/notifications/read-all", headers=alice["headers"])
    assert read_all.status_code == 200
    assert read_all.json()["data"] == {"marked_read": 1}

    after_all = client.get("/api/v1/notifications?unread_only=true", headers=alice["headers"])
    assert after_all.status_code == 200
    assert after_all.json()["data"] == {"items": [], "unread_count": 0}

    # Bob's notification remains unread and unaffected
    bob_list = client.get("/api/v1/notifications", headers=bob["headers"])
    assert bob_list.status_code == 200
    bob_data = bob_list.json()["data"]
    assert bob_data["unread_count"] == 1
    assert [item["id"] for item in bob_data["items"]] == [n_bob_id]
