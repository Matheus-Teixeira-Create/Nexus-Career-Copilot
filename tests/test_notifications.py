"""Testes de backend do sistema de notificações."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.session import create_session_factory
from app.main import create_app
from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.services.note_service import NotificationService
from app.services.authentication_service import AuthenticatedPrincipal
from app.services.push_delivery import PushDeliveryResult
from app.db.models import (
    NotificationORM,
    PushSubscriptionORM,
    NotificationOutboxORM,
    UserORM,
)
from config.settings import Settings


def _make_service(session):
    factory = create_session_factory(session.bind)
    return NotificationService(factory)


def _insert_user(session, email):
    user = UserORM(
        id=uuid4(),
        email=email,
        email_normalized=email.lower(),
        password_hash="hash",
        is_active=True,
        email_verified=True,
    )
    session.add(user)
    session.flush()
    return user


def _principal(user):
    return AuthenticatedPrincipal(user=user, session_id=uuid4())


class _FakeDelivery:
    def __init__(self, result):
        self.result = result

    def is_configured(self):
        return True

    def deliver(self, *, endpoint, p256dh_key, auth_key, payload, ttl=86400):
        return self.result


def _now_utc():
    return datetime.now(timezone.utc)


def _make_client(database_engine, principal):
    factory = create_session_factory(database_engine)

    def build():
        app = create_app(
            Settings(
                app_env="test",
                database_url=None,
                jwt_secret_key="x" * 48,
                auth_cookie_secure=False,
                auth_cookie_samesite="lax",
            )
        )

        def override_db():
            with factory() as session:
                try:
                    yield session
                    session.commit()
                except Exception:
                    session.rollback()
                    raise

        app.dependency_overrides[get_db_session] = override_db
        app.dependency_overrides[get_current_principal] = lambda: principal
        app.dependency_overrides[require_csrf] = lambda: principal
        return TestClient(app)

    return build


@pytest.fixture
def client_factory(database_engine):
    def build(principal):
        return _make_client(database_engine, principal)()
    return build


def test_create_notification_persists_and_schedules_push(db_session):
    user = _insert_user(db_session, "a@example.com")
    service = _make_service(db_session)
    nid = service.create_notification(
        user_id=user.id,
        category="jobs",
        title="Nova vaga",
        message="Surgiu uma oportunidade.",
        link="/vagas/1",
        send_push=True,
    )
    notification = db_session.get(NotificationORM, nid)
    assert notification is not None
    assert notification.category == "jobs"
    assert notification.status == "delivered"
    assert notification.is_read is False

    outbox = db_session.execute(
        select(NotificationOutboxORM).where(
            NotificationOutboxORM.notification_id == nid
        )
    ).scalar_one()
    assert outbox.status == "pending"
    assert outbox.user_id == user.id


def test_create_notification_idempotent(db_session):
    user = _insert_user(db_session, "b@example.com")
    service = _make_service(db_session)
    key = "notif-test-idempotent-1"
    id1 = service.create_notification(
        user_id=user.id, category="system", title="T", message="M",
        idempotency_key=key,
    )
    id2 = service.create_notification(
        user_id=user.id, category="system", title="T2", message="M2",
        idempotency_key=key,
    )
    assert id1 == id2
    assert service.get_unread_count(user_id=user.id) == 1


def test_mark_as_read_and_unread_count(db_session):
    user = _insert_user(db_session, "c@example.com")
    service = _make_service(db_session)
    nid1 = service.create_notification(
        user_id=user.id, category="system", title="T1", message="M1",
    )
    service.create_notification(
        user_id=user.id, category="system", title="T2", message="M2",
    )
    assert service.get_unread_count(user_id=user.id) == 2

    assert service.mark_as_read(user_id=user.id, notification_id=nid1) is True
    assert service.get_unread_count(user_id=user.id) == 1
    assert service.mark_as_read(user_id=user.id, notification_id=nid1) is True
    assert service.get_unread_count(user_id=user.id) == 1

    assert service.mark_all_as_read(user_id=user.id) == 1
    assert service.get_unread_count(user_id=user.id) == 0


def test_user_isolation_service(db_session):
    user_a = _insert_user(db_session, "a@example.com")
    user_b = _insert_user(db_session, "b@example.com")
    service = _make_service(db_session)
    nid_a = service.create_notification(
        user_id=user_a.id, category="system", title="A", message="M",
    )
    service.create_notification(
        user_id=user_b.id, category="system", title="B", message="M",
    )

    items_a, _ = service.get_notifications(user_id=user_a.id)
    assert len(items_a) == 1

    items_b, _ = service.get_notifications(user_id=user_b.id)
    assert len(items_b) == 1
    assert items_b[0]["title"] == "B"

    assert service.mark_as_read(user_id=user_b.id, notification_id=nid_a) is False
    assert service.get_unread_count(user_id=user_a.id) == 1


def test_preferences_defaults_and_update(db_session):
    user = _insert_user(db_session, "d@example.com")
    service = _make_service(db_session)
    prefs = service.get_preferences(user_id=user.id)
    assert set(prefs.keys()) == {
        "jobs", "applications", "interviews", "agent", "automations", "system",
    }
    assert all(prefs.values())

    service.set_preference(user_id=user.id, category="jobs", enabled=False)
    assert service.get_preference(user_id=user.id, category="jobs") is False
    assert service.get_preference(user_id=user.id, category="system") is True


def test_push_subscription_crud(db_session):
    user = _insert_user(db_session, "e@example.com")
    service = _make_service(db_session)
    sub_id = service.register_subscription(
        user_id=user.id,
        endpoint="https://example.com/push/1",
        p256dh_key="key",
        auth_key="auth",
        device_name="Meu celular",
    )
    subs = service.list_subscriptions(user_id=user.id)
    assert len(subs) == 1
    assert subs[0]["is_active"] is True
    assert subs[0]["device_name"] == "Meu celular"

    assert service.deactivate_subscription(user_id=user.id, subscription_id=sub_id) is True
    subs = service.list_subscriptions(user_id=user.id)
    assert subs[0]["is_active"] is False

    assert service.remove_subscription(user_id=user.id, subscription_id=sub_id) is True
    assert service.list_subscriptions(user_id=user.id) == []

    other = _insert_user(db_session, "f@example.com")
    sub_id2 = service.register_subscription(
        user_id=other.id, endpoint="https://example.com/push/2",
        p256dh_key="key", auth_key="auth",
    )
    assert service.remove_subscription(user_id=user.id, subscription_id=sub_id2) is False


def test_process_outbox_entrega_com_sucesso(db_session, monkeypatch):
    user = _insert_user(db_session, "g@example.com")
    service = _make_service(db_session)
    nid = service.create_notification(
        user_id=user.id, category="system", title="T", message="M", send_push=True,
    )
    outbox = db_session.execute(
        select(NotificationOutboxORM).where(
            NotificationOutboxORM.notification_id == nid
        )
    ).scalar_one()
    service.register_subscription(
        user_id=user.id, endpoint="https://example.com/push/1",
        p256dh_key="k", auth_key="a",
    )

    monkeypatch.setattr(
        "app.services.push_delivery.PushDeliveryService",
        lambda: _FakeDelivery(PushDeliveryResult(status="sent")),
    )
    stats = service.process_outbox(batch_size=50)
    assert stats["sent"] == 1
    assert stats["failed"] == 0

    db_session.expire_all()
    outbox = db_session.get(NotificationOutboxORM, outbox.id)
    assert outbox.status == "sent"
    notification = db_session.get(NotificationORM, nid)
    assert notification.status == "delivered"


def test_process_outbox_falha_temporaria_agenda_retry_com_backoff(db_session, monkeypatch):
    user = _insert_user(db_session, "h@example.com")
    service = _make_service(db_session)
    nid = service.create_notification(
        user_id=user.id, category="system", title="T", message="M", send_push=True,
    )
    outbox = db_session.execute(
        select(NotificationOutboxORM).where(
            NotificationOutboxORM.notification_id == nid
        )
    ).scalar_one()
    service.register_subscription(
        user_id=user.id, endpoint="https://example.com/push/1",
        p256dh_key="k", auth_key="a",
    )

    monkeypatch.setattr(
        "app.services.push_delivery.PushDeliveryService",
        lambda: _FakeDelivery(
            PushDeliveryResult(
                status="failed", error_code="push_failed", http_status=500
            )
        ),
    )
    stats = service.process_outbox(batch_size=50)
    assert stats["failed"] == 1

    db_session.expire_all()
    outbox = db_session.get(NotificationOutboxORM, outbox.id)
    assert outbox.status == "pending"
    assert outbox.attempt_count == 1
    assert outbox.next_attempt_at is not None
    assert outbox.next_attempt_at > _now_utc().replace(tzinfo=None)

    notification = db_session.get(NotificationORM, nid)
    assert notification is not None
    assert notification.status == "delivered"


def test_process_outbox_limite_de_tentativas_marca_falho(db_session, monkeypatch):
    user = _insert_user(db_session, "i@example.com")
    service = _make_service(db_session)
    nid = service.create_notification(
        user_id=user.id, category="system", title="T", message="M", send_push=True,
    )
    outbox = db_session.execute(
        select(NotificationOutboxORM).where(
            NotificationOutboxORM.notification_id == nid
        )
    ).scalar_one()
    outbox.attempt_count = outbox.max_attempts - 1
    outbox.next_attempt_at = _now_utc() - timedelta(minutes=5)
    db_session.flush()
    service.register_subscription(
        user_id=user.id, endpoint="https://example.com/push/1",
        p256dh_key="k", auth_key="a",
    )

    monkeypatch.setattr(
        "app.services.push_delivery.PushDeliveryService",
        lambda: _FakeDelivery(
            PushDeliveryResult(
                status="failed", error_code="push_failed", http_status=500
            )
        ),
    )
    service.process_outbox(batch_size=50)

    db_session.expire_all()
    outbox = db_session.get(NotificationOutboxORM, outbox.id)
    assert outbox.status == "failed"
    assert outbox.attempt_count == outbox.max_attempts


def test_process_outbox_404_410_desativa_inscricao(db_session, monkeypatch):
    user = _insert_user(db_session, "j@example.com")
    service = _make_service(db_session)
    nid = service.create_notification(
        user_id=user.id, category="system", title="T", message="M", send_push=True,
    )
    sub_id = service.register_subscription(
        user_id=user.id, endpoint="https://example.com/push/1",
        p256dh_key="k", auth_key="a",
    )

    monkeypatch.setattr(
        "app.services.push_delivery.PushDeliveryService",
        lambda: _FakeDelivery(
            PushDeliveryResult(
                status="failed", error_code="subscription_invalid", http_status=410
            )
        ),
    )
    service.process_outbox(batch_size=50)

    db_session.expire_all()
    sub = db_session.get(PushSubscriptionORM, sub_id)
    assert sub.is_active is False
    assert db_session.get(NotificationORM, nid) is not None


def test_process_outbox_vapid_nao_configurado_nao_apaga_notificacao(db_session):
    user = _insert_user(db_session, "k@example.com")
    service = _make_service(db_session)
    nid = service.create_notification(
        user_id=user.id, category="system", title="T", message="M", send_push=True,
    )
    service.register_subscription(
        user_id=user.id, endpoint="https://example.com/push/1",
        p256dh_key="k", auth_key="a",
    )

    stats = service.process_outbox(batch_size=50)
    assert stats["superseded"] == 1

    db_session.expire_all()
    outbox = db_session.execute(
        select(NotificationOutboxORM).where(
            NotificationOutboxORM.notification_id == nid
        )
    ).scalar_one()
    assert outbox.status == "superseded"
    assert db_session.get(NotificationORM, nid) is not None


def _build_plain_client(database_engine):
    factory = create_session_factory(database_engine)

    def build():
        app = create_app(
            Settings(
                app_env="test",
                database_url=None,
                jwt_secret_key="x" * 48,
                auth_cookie_secure=False,
                auth_cookie_samesite="lax",
            )
        )

        def override_db():
            with factory() as session:
                try:
                    yield session
                    session.commit()
                except Exception:
                    session.rollback()
                    raise

        app.dependency_overrides[get_db_session] = override_db
        return TestClient(app)

    return build


def test_list_notifications_requer_autenticacao(database_engine):
    client = _build_plain_client(database_engine)()
    resposta = client.get("/me/notifications")
    assert resposta.status_code == 401


def test_usuario_nao_ve_notificacoes_de_outro_usuario_via_api(database_engine, client_factory):
    factory = create_session_factory(database_engine)
    with factory() as session:
        user_a = _insert_user(session, "a@example.com")
        user_b = _insert_user(session, "b@example.com")
        n = NotificationORM(
            id=uuid4(), user_id=user_a.id, category="system", title="Só do A",
            message="M", status="delivered",
            created_at=_now_utc(), updated_at=_now_utc(),
        )
        session.add(n)
        session.commit()
        aid, _, nid = user_a.id, user_b.id, n.id

    client_a = client_factory(_principal(user_a))
    client_b = client_factory(_principal(user_b))

    resposta_a = client_a.get("/me/notifications")
    assert resposta_a.status_code == 200
    body_a = resposta_a.json()
    assert body_a["unread_count"] == 1
    assert len(body_a["items"]) == 1
    assert body_a["items"][0]["user_id"] == str(aid)

    resposta_b = client_b.get("/me/notifications")
    assert resposta_b.status_code == 200
    body_b = resposta_b.json()
    assert body_b["unread_count"] == 0
    assert len(body_b["items"]) == 0

    resposta = client_b.post(f"/me/notifications/{nid}/read")
    assert resposta.status_code == 404

    resposta = client_a.post(f"/me/notifications/{nid}/read")
    assert resposta.status_code == 204

    resposta = client_a.get("/me/notifications/unread-count")
    assert resposta.json()["unread_count"] == 0


def test_marcar_todas_como_lida_via_api(database_engine, client_factory):
    factory = create_session_factory(database_engine)
    with factory() as session:
        user = _insert_user(session, "m@example.com")
        service = NotificationService(create_session_factory(session.bind))
        service.create_notification(
            user_id=user.id, category="system", title="T1", message="M1",
        )
        service.create_notification(
            user_id=user.id, category="system", title="T2", message="M2",
        )
        session.commit()

    with factory() as session:
        user = session.get(UserORM, user.id)
    client = client_factory(_principal(user))

    resposta = client.post("/me/notifications/read-all")
    assert resposta.status_code == 200
    assert resposta.json()["marked_count"] == 2

    resposta = client.get("/me/notifications/unread-count")
    assert resposta.json()["unread_count"] == 0


def test_preferencias_via_api(database_engine, client_factory):
    factory = create_session_factory(database_engine)
    with factory() as session:
        user = _insert_user(session, "n@example.com")
        session.commit()
        uid = user.id
    with factory() as session:
        user = session.get(UserORM, uid)
    client = client_factory(_principal(user))

    resposta = client.get("/me/notifications/preferences")
    assert resposta.status_code == 200
    prefs = resposta.json()["preferences"]
    assert set(prefs.keys()) == {
        "jobs", "applications", "interviews", "agent", "automations", "system",
    }
    assert prefs["jobs"] is True

    resposta = client.patch("/me/notifications/preferences/jobs", json={"enabled": False})
    assert resposta.status_code == 200
    assert resposta.json()["enabled"] is False

    resposta = client.get("/me/notifications/preferences")
    assert resposta.json()["preferences"]["jobs"] is False
    assert resposta.json()["preferences"]["system"] is True


def test_chave_publica_vapid(database_engine, client_factory):
    factory = create_session_factory(database_engine)
    with factory() as session:
        user = _insert_user(session, "o@example.com")
        session.commit()
        uid = user.id
    with factory() as session:
        user = session.get(UserORM, uid)
    client = client_factory(_principal(user))

    resposta = client.get("/me/notifications/vapid-public-key")
    assert resposta.status_code == 200
    assert isinstance(resposta.json()["public_key"], str)
    assert len(resposta.json()["public_key"]) > 0


def test_inscricao_push_exige_https(database_engine, client_factory):
    factory = create_session_factory(database_engine)
    with factory() as session:
        user = _insert_user(session, "p@example.com")
        session.commit()
        uid = user.id
    with factory() as session:
        user = session.get(UserORM, uid)
    client = client_factory(_principal(user))

    resposta = client.post(
        "/me/notifications/push-subscriptions",
        json={
            "endpoint": "http://example.com/push",
            "p256dh_key": "k",
            "auth_key": "a",
        },
    )
    assert resposta.status_code == 422

    resposta = client.post(
        "/me/notifications/push-subscriptions",
        json={
            "endpoint": "https://example.com/push",
            "p256dh_key": "k",
            "auth_key": "a",
            "device_name": "Celular",
        },
    )
    assert resposta.status_code == 201
    sub_id = resposta.json()["id"]

    resposta = client.get("/me/notifications/push-subscriptions")
    assert resposta.status_code == 200
    assert len(resposta.json()) == 1

    resposta = client.delete(f"/me/notifications/push-subscriptions/{sub_id}")
    assert resposta.status_code == 204

    resposta = client.get("/me/notifications/push-subscriptions")
    assert len(resposta.json()) == 0
