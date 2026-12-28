"""Typed application settings, loaded once per process."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseModel):
    host: str = "localhost"
    port: int = 5432
    user: str = "loka"
    password: SecretStr = SecretStr("loka")
    database: str = "loka"
    pool_size: int = 20
    max_overflow: int = 10
    pool_timeout: int = 5
    pool_recycle: int = 1800
    statement_timeout_ms: int = 15_000
    application_name: str = "loka"

    @property
    def async_dsn(self) -> str:
        return (
            f"postgresql+asyncpg://{self.user}:{self.password.get_secret_value()}"
            f"@{self.host}:{self.port}/{self.database}"
        )

    @property
    def sync_dsn(self) -> str:
        return (
            f"postgresql://{self.user}:{self.password.get_secret_value()}"
            f"@{self.host}:{self.port}/{self.database}"
        )


class BrokerSettings(BaseModel):
    url: SecretStr = SecretStr("amqp://loka:loka@localhost:5672/")
    prefetch: int = 64
    retry_delay_ms: int = 1000
    max_retries: int = 5
    dlq_suffix: str = ".dlq"
    publish_timeout_seconds: float = 5.0


class ObjectStorageSettings(BaseModel):
    endpoint: str = "http://localhost:9000"
    access_key: SecretStr = SecretStr("minioadmin")
    secret_key: SecretStr = SecretStr("minioadmin")
    bucket: str = "loka-media"
    region: str = "us-east-1"
    url_ttl_seconds: int = 300
    presigned_url_ttl_seconds: int = 900


class EncryptionSettings(BaseModel):
    key: SecretStr


class ModelPricing(BaseModel):
    """Per-million-token rates, in USD, for one model.

    Prices live in configuration rather than in the adapter because they change
    without a deploy, and a wrong price in code produces a wrong budget in
    silence.
    """

    input: float = Field(gt=0)
    output: float = Field(gt=0)


class AISettings(BaseModel):
    provider: str = "openrouter"
    base_url: str = "https://openrouter.ai/api/v1"
    api_key: SecretStr = SecretStr("")
    default_model: str = "google/gemini-2.5-flash"
    fallback_model: str = "google/gemini-2.5-pro"
    request_timeout_seconds: float = 12.0
    max_output_tokens: int = 1024
    temperature: float = 0.2
    daily_budget_usd: float = 25.0
    per_user_daily_budget_usd: float = 0.25
    pipeline_enabled: bool = False
    model_pricing_usd_per_million: dict[str, ModelPricing] = Field(default_factory=dict)
    # The decision-model pilot: asked on every turn, in shadow, never shown to
    # the user. Off by default; its cost comes back with each answer.
    decision_shadow_enabled: bool = False
    decision_model: str = "~typesafe/jev-latest"
    decision_timeout_seconds: float = 5.0
    # The backup lane (OmniRoute's free models), asked only when OpenRouter
    # cannot answer — no credit, expired key, outage. Empty URL: no backup.
    # After a failure OpenRouter is skipped for ``backup_cooldown_seconds`` so
    # each message does not first wait on a provider known to be down.
    backup_base_url: str = ""
    backup_api_key: SecretStr = SecretStr("")
    backup_model: str = "auto"
    backup_timeout_seconds: float = 30.0
    backup_cooldown_seconds: float = 120.0
    # The model calls go through the shared CLIProxyAPI (subscription first,
    # OpenRouter behind it). This key only lets the worker watch OpenRouter's
    # credit, and alert ``ALERT_PHONE`` before the backup runs dry. Empty: no watch.
    openrouter_watch_key: SecretStr = SecretStr("")
    openrouter_min_credit_usd: float = 1.0
    # Voice notes written out by Whisper (Groq), then read as text (decision of
    # 28 Dec 2026). Empty key: idia asks the member to write instead.
    transcribe_base_url: str = "https://api.groq.com/openai/v1"
    transcribe_api_key: SecretStr = SecretStr("")
    transcribe_model: str = "whisper-large-v3-turbo"
    # The tenant search led by the Pydantic AI agent (docs/pydantic-ai-prototype.md).
    # Off: the classifier and the form lead it, as before.
    agent_enabled: bool = False
    # One agent for the whole thread, the services as its tools (Food and the
    # tenant search for now); off: the lanes above, one per task.
    idia_agent_enabled: bool = False

    def pricing_for(self, model: str) -> ModelPricing | None:
        return self.model_pricing_usd_per_million.get(model)

    def unpriced_models(self) -> set[str]:
        """Configured models the platform cannot cost.

        Enabling the pipeline without these is refused at boot: an uncosted
        call is an unbounded bill wearing a budget's clothes.
        """
        return {
            model
            for model in (self.default_model, self.fallback_model)
            if model not in self.model_pricing_usd_per_million
        }


class WhatsAppCloudSettings(BaseModel):
    """Meta's official WhatsApp Cloud API, used when ``provider`` is ``cloud``.

    ``verify_token`` answers Meta's webhook check; ``app_secret`` verifies the
    ``X-Hub-Signature-256`` of every delivery.
    """

    graph_url: str = "https://graph.facebook.com"
    api_version: str = "v21.0"
    phone_number_id: str = ""
    access_token: SecretStr = SecretStr("")
    app_secret: SecretStr = SecretStr("")
    verify_token: SecretStr = SecretStr("")


class WhatsAppSettings(BaseModel):
    # ``baileys`` for the tests today; ``cloud`` once the official API is set up
    # (see ``conversation/infrastructure/adapters/whatsapp``).
    provider: Literal["baileys", "cloud"] = "baileys"
    cloud: WhatsAppCloudSettings = Field(default_factory=WhatsAppCloudSettings)
    gateway_url: str = "http://localhost:3000"
    api_key: SecretStr = SecretStr("")
    request_timeout_seconds: float = 10.0
    session_name: str = "loka-main"
    max_outbound_per_minute: int = 120
    # A reply that repeats itself is held back and a person is alerted (see
    # ``interfaces/worker/stuck_guard``). The alert goes to these numbers,
    # comma-separated, in E.164; none means the journal and the logs only.
    stuck_guard_enabled: bool = True
    alert_phones: str = ""
    # idia's own number, the one a referral link opens a chat with.
    public_phone: str = "237671572424"


class PrivacySettings(BaseModel):
    """What the first message and the privacy answer tell the user.

    Both documents are hosted elsewhere, and only linked:
    ``PRIVACY__POLICY_URL`` (privacy policy) and ``PRIVACY__TERMS_URL`` (terms
    of use). Empty, the user is told to write « confidentialité » to read the
    summary on WhatsApp instead.
    """

    contact_email: str = "indrick.kamdem@gmail.com"
    policy_url: str = ""
    terms_url: str = ""


class FapshiSettings(BaseModel):
    """Credentials and endpoints for Fapshi, the mobile-money provider.

    Sandbox and live are two hosts with two separate credential pairs, so the
    base URL is configuration rather than a flag derived from the key: a live
    key aimed at the sandbox host is refused with a 403, which is a loud
    failure instead of a test payment quietly taken for a real one.

    ``webhook_secret`` is not a signing key. Fapshi echoes this exact value in
    the ``x-wh-secret`` header, so it identifies the caller and proves nothing
    about the body — which is why the webhook is confirmed against the status
    endpoint before any payment settles.
    """

    base_url: str = "https://sandbox.fapshi.com"
    api_user: SecretStr = SecretStr("")
    api_key: SecretStr = SecretStr("")
    webhook_secret: SecretStr = SecretStr("")
    request_timeout_seconds: float = 15.0
    # Where the payer lands after the checkout page. Empty on purpose: on
    # WhatsApp the conversation resumes in the thread, not on a web page, and
    # the confirmation the payer should trust is the one idia sends.
    redirect_url: str = ""
    # Fapshi payment links live 24 hours. Kept here rather than in the
    # aggregate because it is the provider's rule, not the platform's.
    link_ttl_seconds: int = 86_400

    def is_configured(self) -> bool:
        return bool(
            self.api_user.get_secret_value()
            and self.api_key.get_secret_value()
            and self.webhook_secret.get_secret_value()
        )


class PaymentSettings(BaseModel):
    # Prices are in ``loka.shared.domain.pricing`` (PRICES__* in the .env).
    webhook_secret: SecretStr = SecretStr("change-me")
    gateway: str = "mock"
    callback_tolerance_seconds: int = 300
    fapshi: FapshiSettings = Field(default_factory=FapshiSettings)
    # A payment that stayed pending longer than this is reconciled against the
    # provider. Fapshi sends one webhook per event and never retries, so a
    # single dropped request is money taken and access never granted.
    reconcile_after_minutes: int = 10


class FraudSettings(BaseModel):
    medium_risk_threshold: int = 40
    high_risk_threshold: int = 70
    critical_risk_threshold: int = 90
    price_anomaly_ratio: float = 0.4
    max_active_properties_per_landlord: int = 25


class ReviewsSettings(BaseModel):
    """The two numbers the Avis et plaintes spec leaves to be set, not designed.

    ``complaint_hide_threshold`` is the N of §6: past this many complaints still
    owed an answer, idia stops putting the provider forward until a human
    decides. It hides, it never bans. Set it too low and three bad-faith
    complaints take an honest landlord out of search; too high and a scammer
    keeps trading while the queue fills.

    ``complaint_response_time_hours`` is the delay the team promises itself. It
    is reported with the queue as a count of overdue complaints, because a human
    queue with no announced delay is a queue that grows in silence.

    Both defaults below are placeholders chosen to be safe rather than right:
    three complaints is more than one angry person can file alone, and 48 hours
    is two working days. The product owner still owes the real values.
    """

    complaint_hide_threshold: int = Field(default=3, ge=1)
    complaint_response_time_hours: int = Field(default=48, ge=1)


class ObservabilitySettings(BaseModel):
    log_level: str = "INFO"
    log_json: bool = True
    metrics_enabled: bool = True
    metrics_port: int = 9100
    tracing_enabled: bool = False
    otlp_endpoint: str = ""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="ignore",
    )

    environment: str = "development"
    service_name: str = "loka"

    redis_url: str = "redis://localhost:6379/0"
    redis_max_connections: int = 100

    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    broker: BrokerSettings = Field(default_factory=BrokerSettings)
    object_storage: ObjectStorageSettings = Field(default_factory=ObjectStorageSettings)
    ai: AISettings = Field(default_factory=AISettings)
    whatsapp: WhatsAppSettings = Field(default_factory=WhatsAppSettings)
    privacy: PrivacySettings = Field(default_factory=PrivacySettings)
    payment: PaymentSettings = Field(default_factory=PaymentSettings)
    fraud: FraudSettings = Field(default_factory=FraudSettings)
    reviews: ReviewsSettings = Field(default_factory=ReviewsSettings)
    observability: ObservabilitySettings = Field(default_factory=ObservabilitySettings)

    encryption_key: SecretStr = Field(
        default=SecretStr("Zm9yLWRldi1vbmx5LTMyLWJ5dGVzLWtleS0zMmJ5dGVzLWtleSE=")
    )
    outbound_webhook_signing_secret: SecretStr = SecretStr("change-me")
    # DEMO ONLY: lets the WhatsApp message "_empty_all_data" forget the test numbers.
    demo_reset_enabled: bool = False
    # Registrations closed for now, by flow name (« PROPERTY_CREATION »): idia
    # says the service comes soon instead of starting it (decision of 26 Nov 2026).
    closed_services: str = ""
    # Test phase: every conversation appended to this JSONL file. Empty: off.
    conversation_log_path: str = ""
    conversation_log_retention_days: int = 30

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()