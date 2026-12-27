"""Testes de backend do sistema de notificações."""

import os
import tempfile
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.session import create_session_factory, create_database_engine
from app.main import create_app
from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.services.notification_service import NotificationService
from app.services.authentication_service import AuthenticatedPrincipal
from app.services.push_delivery import (
    PushDeliveryResult,
    PushDeliveryService,
    generate_vapid_keypair,
    get_vapid_public_key_b64,
    _b64url_decode,
)
from app.db.models import (
    NotificationORM,
    PushSubscriptionORM,
    NotificationOutboxORM,
    UserORM,
    Base,
)
from config.settings import Settings
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
import base64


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
    session.commit()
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


# ---------------------------------------------------------------------------
# A: VAPID — codificação e formato da chave pública
# ---------------------------------------------------------------------------

def test_generate_vapid_keypair_formatos_corretos():
    private_b64, public_b64 = generate_vapid_keypair()

    # Privada: Base64 URL-safe de DER PKCS8 valido (formato aceito por
    # pywebpush via Vapid.from_string()).
    private_der = _b64url_decode(private_b64)
    priv_key = serialization.load_der_private_key(private_der, password=None)
    assert isinstance(priv_key, ec.EllipticCurvePrivateKey)

    # Publica: bytes brutos X962 (ponto nao comprimido, 65 bytes, inicia em 0x04).
    public_raw = _b64url_decode(public_b64)
    assert public_raw[0:1] == b""
    assert len(public_raw) == 65

    # Nao e codificacao dupla: nao equivale ao Base64 do PEM da mesma chave.
    public_pem = priv_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    assert public_b64 != _b64url_encode(public_pem)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def test_get_vapid_public_key_b64_retorna_valor_configurado_sem_dupla_codificacao(monkeypatch):
    private_b64, public_b64 = generate_vapid_keypair()
    monkeypatch.setenv("VAPID_PUBLIC_KEY_PEM", public_b64)
    monkeypatch.setenv(
        "VAPID_PRIVATE_KEY_PEM", private_b64
    )
    # Leitura sob demanda: retorna exatamente o que esta configurado.
    assert get_vapid_public_key_b64() == public_b64
    svc = PushDeliveryService()
    assert svc.is_configured()


def test_vapid_endpoint_configurada(database_engine, client_factory, monkeypatch):
    factory = create_session_factory(database_engine)
    with factory() as session:
        user = _insert_user(session, "vk@example.com")
        session.commit()
        uid = user.id
    _, public_b64 = generate_vapid_keypair()
    monkeypatch.setenv("VAPID_PUBLIC_KEY_PEM", public_b64)
    with factory() as session:
        user = session.get(UserORM, uid)
    client = client_factory(_principal(user))

    resposta = client.get("/me/notifications/vapid-public-key")
    assert resposta.status_code == 200
    assert resposta.json()["public_key"] == public_b64


# ---------------------------------------------------------------------------
# A1: Integração com pywebpush — formato da chave privada e chamada webpush()
# ---------------------------------------------------------------------------

def test_generate_vapid_keypair_private_key_is_der_not_pem():
    """A chave privada gerada deve estar em DER (não PEM) para ser aceita
    por pywebpush via Vapid.from_string()."""
    private_b64, public_b64 = generate_vapid_keypair()

    # Deve ser decodificável como Base64 URL-safe
    private_der = _b64url_decode(private_b64)

    # Deve ser carregável como DER PKCS8 (não como PEM)
    from cryptography.hazmat.primitives import serialization
    priv_key = serialization.load_der_private_key(
        private_der, password=None
    )
    from cryptography.hazmat.primitives.asymmetric import ec
    assert isinstance(priv_key, ec.EllipticCurvePrivateKey)

    # Não deve ser um PEM válido (não começa com -----BEGIN)
    assert not private_b64.strip().startswith("-----BEGIN")


def test_push_delivery_service_passes_correct_key_format(monkeypatch):
    """PushDeliveryService deve passar a chave privada no formato esperado
    por pywebpush (Base64 URL-safe de DER, não PEM)."""
    private_b64, public_b64 = generate_vapid_keypair()
    monkeypatch.setenv("VAPID_PUBLIC_KEY_PEM", public_b64)
    monkeypatch.setenv("VAPID_PRIVATE_KEY_PEM", private_b64)

    svc = PushDeliveryService()
    assert svc.is_configured()

    # A chave privada armazenada deve ser a string Base64 URL-safe de DER,
    # pronta para ser passada a Vapid.from_string() dentro do pywebpush.
    assert svc._private_key_b64 == private_b64


def test_push_delivery_deliver_calls_webpush_with_correct_params(monkeypatch):
    """PushDeliveryService.deliver() deve chamar webpush() com os parâmetros
    corretos, incluindo vapid_private_key no formato aceito pelo pywebpush."""
    private_b64, public_b64 = generate_vapid_keypair()
    monkeypatch.setenv("VAPID_PUBLIC_KEY_PEM", public_b64)
    monkeypatch.setenv("VAPID_PRIVATE_KEY_PEM", private_b64)

    calls = []

    def fake_webpush(subscription_info, data, vapid_private_key,
                     vapid_claims, ttl):
        calls.append({
            "subscription_info": subscription_info,
            "data": data,
            "vapid_private_key": vapid_private_key,
            "vapid_claims": vapid_claims,
            "ttl": ttl,
        })

    import pywebpush
    monkeypatch.setattr(pywebpush, "webpush", fake_webpush)

    svc = PushDeliveryService()
    result = svc.deliver(
        endpoint="https://example.com/push/1",
        p256dh_key="pubkey",
        auth_key="authkey",
        payload={"title": "T", "body": "M"},
    )

    assert result.status == "sent"
    assert len(calls) == 1
    call = calls[0]
    assert call["subscription_info"]["endpoint"] == "https://example.com/push/1"
    assert call["vapid_private_key"] == private_b64
    assert call["vapid_claims"]["sub"] == "mailto:nexus@career-copilot.local"
    assert call["ttl"] == 86400

    # A chave privada passada deve ser decodificável por Vapid.from_string()
    from py_vapid import Vapid
    v = Vapid.from_string(call["vapid_private_key"])
    assert v.private_key is not None


def test_push_delivery_deliver_handles_webpush_exception(monkeypatch):
    """PushDeliveryService.deliver() deve tratar WebPushException corretamente."""
    private_b64, public_b64 = generate_vapid_keypair()
    monkeypatch.setenv("VAPID_PUBLIC_KEY_PEM", public_b64)
    monkeypatch.setenv("VAPID_PRIVATE_KEY_PEM", private_b64)

    class FakeResponse:
        status_code = 410

    def fake_webpush(*args, **kwargs):
        raise pywebpush.WebPushException("push failed", response=FakeResponse())

    import pywebpush
    monkeypatch.setattr(pywebpush, "webpush", fake_webpush)

    svc = PushDeliveryService()
    result = svc.deliver(
        endpoint="https://example.com/push/1",
        p256dh_key="pubkey",
        auth_key="authkey",
        payload={"title": "T", "body": "M"},
    )

    assert result.status == "failed"
    assert result.error_code == "subscription_invalid"
    assert result.http_status == 410


# ---------------------------------------------------------------------------
# B: idempotencia e concorrencia
# ---------------------------------------------------------------------------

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


def test_create_notification_idempotent_under_concurrency():
    tmp = tempfile.mkstemp(suffix=".sqlite3")[1]
    try:
        engine = create_database_engine(f"sqlite:///{tmp}", connect_args={"timeout": 30})
        Base.metadata.create_all(engine)
        factory = create_session_factory(engine)
        with factory() as session:
            user = _insert_user(session, "conc@example.com")
            session.commit()
            uid = user.id

        key = "notif-conc-1"
        results = []
        lock = threading.Lock()

        def worker(_):
            svc = NotificationService(create_session_factory(engine))
            nid = svc.create_notification(
                user_id=uid, category="system", title="T", message="M",
                idempotency_key=key,
            )
            with lock:
                results.append(nid)

        with ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(worker, range(8)))

        assert len(set(results)) == 1, results
        with factory() as session:
            rows = session.execute(
                select(NotificationORM).where(NotificationORM.idempotency_key == key)
            ).scalars().all()
            assert len(rows) == 1
            outbox_rows = session.execute(
                select(NotificationOutboxORM).where(
                    NotificationOutboxORM.notification_id == rows[0].id
                )
            ).scalars().all()
            assert len(outbox_rows) == 1
    finally:
        engine.dispose()
        for _ in range(20):
            try:
                os.unlink(tmp)
                break
            except PermissionError:
                time.sleep(0.1)


# ---------------------------------------------------------------------------
# C: atomicidade / transacao compartilhada e rollback
# ---------------------------------------------------------------------------

def test_create_notification_compartilha_transacao_e_reverte_com_acao_principal(db_session):
    user = _insert_user(db_session, "tx@example.com")
    db_session.commit()
    factory = create_session_factory(db_session.bind)
    service = NotificationService(factory)

    nid = None
    with factory() as session:
        nid = service.create_notification(
            session=session,
            user_id=user.id,
            category="system",
            title="T",
            message="M",
            send_push=True,
        )
        assert session.get(NotificationORM, nid) is not None
        outbox = session.execute(
            select(NotificationOutboxORM).where(
                NotificationOutboxORM.notification_id == nid
            )
        ).scalar_one()
        assert outbox.status == "pending"
        session.rollback()  # reverte a notificacao e a outbox junto com a acao

    with factory() as session2:
        assert session2.get(NotificationORM, nid) is None
        assert session2.execute(select(NotificationOutboxORM)).scalar_one_or_none() is None


# ---------------------------------------------------------------------------
# D: preferencia de push antes de agendar
# ---------------------------------------------------------------------------

def test_create_notification_respeita_preferencia_push_desabilitada(db_session):
    user = _insert_user(db_session, "prefno@example.com")
    service = _make_service(db_session)
    service.set_preference(user_id=user.id, category="jobs", enabled=False)

    nid = service.create_notification(
        user_id=user.id, category="jobs", title="T", message="M", send_push=True,
    )
    # Notificacao interna continua sendo criada.
    assert db_session.get(NotificationORM, nid) is not None
    # Push nao e agendado para categoria desabilitada.
    outbox = db_session.execute(
        select(NotificationOutboxORM).where(
            NotificationOutboxORM.notification_id == nid
        )
    ).scalar_one_or_none()
    assert outbox is None


def test_create_notification_agenda_push_quando_preferencia_habilitada(db_session):
    user = _insert_user(db_session, "prefyes@example.com")
    service = _make_service(db_session)
    # jobs esta habilitado por padrao.
    nid = service.create_notification(
        user_id=user.id, category="jobs", title="T", message="M", send_push=True,
    )
    outbox = db_session.execute(
        select(NotificationOutboxORM).where(
            NotificationOutboxORM.notification_id == nid
        )
    ).scalar_one()
    assert outbox.status == "pending"


# ---------------------------------------------------------------------------
# G: last_used_at apos entrega bem-sucedida
# ---------------------------------------------------------------------------

def test_entrega_push_atualiza_last_used_at(db_session, monkeypatch):
    user = _insert_user(db_session, "lu@example.com")
    service = _make_service(db_session)
    service.create_notification(
        user_id=user.id, category="system", title="T", message="M", send_push=True,
    )
    sub_id = service.register_subscription(
        user_id=user.id, endpoint="https://example.com/push/1",
        p256dh_key="k", auth_key="a",
    )
    monkeypatch.setattr(
        "app.services.push_delivery.PushDeliveryService",
        lambda: _FakeDelivery(PushDeliveryResult(status="sent")),
    )
    service.process_outbox(batch_size=50)

    db_session.expire_all()
    sub = db_session.get(PushSubscriptionORM, sub_id)
    assert sub.last_used_at is not None


# ---------------------------------------------------------------------------
# H: VAPID nao configurado e recuperacao posterior
# ---------------------------------------------------------------------------

def test_process_outbox_vapid_nao_configurado_agenda_retry(db_session):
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
    assert stats["failed"] == 1  # falha temporaria neste ciclo

    db_session.expire_all()
    outbox = db_session.execute(
        select(NotificationOutboxORM).where(
            NotificationOutboxORM.notification_id == nid
        )
    ).scalar_one()
    # Recuperavel: fica pendente para retry, nunca "superseded".
    assert outbox.status == "pending"
    assert outbox.attempt_count == 1
    assert db_session.get(NotificationORM, nid) is not None


def test_outbox_vapid_nao_configurado_entao_configurado(db_session, monkeypatch):
    user = _insert_user(db_session, "vapid2@example.com")
    service = _make_service(db_session)
    nid = service.create_notification(
        user_id=user.id, category="system", title="T", message="M", send_push=True,
    )
    service.register_subscription(
        user_id=user.id, endpoint="https://example.com/push/1",
        p256dh_key="k", auth_key="a",
    )

    monkeypatch.delenv("VAPID_PRIVATE_KEY_PEM", raising=False)
    monkeypatch.delenv("VAPID_PUBLIC_KEY_PEM", raising=False)

    stats = service.process_outbox(batch_size=50)
    assert stats["failed"] == 1

    row = db_session.execute(
        select(NotificationOutboxORM).where(
            NotificationOutboxORM.notification_id == nid
        )
    ).scalar_one()
    assert row.status == "pending"
    assert row.attempt_count == 1
    assert db_session.get(NotificationORM, nid) is not None

    # Vencimento do backoff ja chegou e as chaves VAPID foram configuradas.
    row.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.flush()
    monkeypatch.setattr(
        "app.services.push_delivery.PushDeliveryService",
        lambda: _FakeDelivery(PushDeliveryResult(status="sent")),
    )
    stats2 = service.process_outbox(batch_size=50)
    assert stats2["sent"] == 1

    db_session.expire_all()
    row = db_session.get(NotificationOutboxORM, row.id)
    assert row.status == "sent"
    assert db_session.get(NotificationORM, nid) is not None


# ---------------------------------------------------------------------------
# Demais testes existentes (mantidos/ajustados)
# ---------------------------------------------------------------------------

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


def test_push_subscription_endpoint_tamanho_maximo(database_engine, client_factory):
    factory = create_session_factory(database_engine)
    with factory() as session:
        user = _insert_user(session, "ep@example.com")
        session.commit()
        uid = user.id
    with factory() as session:
        user = session.get(UserORM, uid)
    client = client_factory(_principal(user))

    longo = "https://" + "a" * 4100  # excede 4096
    resposta = client.post(
        "/me/notifications/push-subscriptions",
        json={"endpoint": longo, "p256dh_key": "k", "auth_key": "a"},
    )
    assert resposta.status_code == 422

    resposta = client.post(
        "/me/notifications/push-subscriptions",
        json={
            "endpoint": "https://example.com/push",
            "p256dh_key": "k",
            "auth_key": "a",
        },
    )
    assert resposta.status_code == 201
