"""Model registry.

Importing this module populates ``Base.metadata`` with every table, which is
what Alembic autogeneration and ``create_all`` rely on.
"""

from __future__ import annotations

from loka.bounded_contexts.ai.infrastructure.models import (
    AiUsageLedgerRow,
    DecisionShadowRow,
)
from loka.bounded_contexts.auth.infrastructure.persistence.models import (
    PhoneVerificationChallengeRow,
    RefreshTokenRow,
    UserRow,
)
from loka.bounded_contexts.booking.infrastructure.models import (
    BookingAgencyRow,
    BookingLineRow,
    BookingReservationRow,
)
from loka.bounded_contexts.conversation.infrastructure.persistence.messaging_models import (
    ConversationMetricsRow,
    ConversationSessionRow,
    ConversationTurnRow,
    InboundMessageRow,
    OutboundMessageRow,
)
from loka.bounded_contexts.dating.infrastructure.models import (
    DatingAnswerRow,
    DatingProfileRow,
    DatingTalkRow,
)
from loka.bounded_contexts.food.infrastructure.models import (
    FoodDailyMenuRow,
    FoodRequestRow,
    FoodRestaurantRow,
)
from loka.bounded_contexts.found.infrastructure.models import FoundClaimRow, FoundDeclarationRow
from loka.bounded_contexts.fraud.infrastructure.persistence.models import (
    FraudSignalRow,
    MediaHashRow,
    ReportRow,
    RiskProfileRow,
    TrustProfileRow,
)
from loka.bounded_contexts.housing.infrastructure.persistence.models import (
    AvailabilityCheckRow,
    LandlordProfileRow,
    PropertyDataQualityIssueRow,
    PropertyMediaRow,
    PropertyRow,
    TenantDemandRow,
)
from loka.bounded_contexts.payment.infrastructure.persistence.models import (
    PaymentCallbackRow,
    ServiceAccessGrantRow,
    ServiceFeePaymentRow,
)
from loka.bounded_contexts.payment.infrastructure.unlock_store import ContactUnlockRow
from loka.bounded_contexts.referral.infrastructure.models import (
    ReferralCodeRow,
    ReferralCommissionRow,
    ReferralNudgeRow,
    ReferralRow,
)
from loka.bounded_contexts.reviews_complaints.infrastructure.persistence.models import (
    ComplaintReportRow,
    ProviderComplaintRow,
    ProviderReviewRow,
    ProviderStandingRow,
)
from loka.bounded_contexts.services.infrastructure.models import (
    DesignProposalRow,
    DesignRequestRow,
    ProviderEarningRow,
    ServiceProviderRow,
    ServiceRow,
)
from loka.bounded_contexts.services.infrastructure.place_models import (
    PlaceExperienceRow,
    PlaceRow,
)
from loka.bounded_contexts.services.infrastructure.website_models import WebsiteRequestRow
from loka.shared.infrastructure.db.audit import AuditLog
from loka.shared.infrastructure.db.base import Base
from loka.shared.infrastructure.db.idempotency import IdempotencyKey, WebhookReplayGuard
from loka.shared.infrastructure.db.outbox import OutboxRecord

__all__ = [
    "AiUsageLedgerRow",
    "AuditLog",
    "AvailabilityCheckRow",
    "Base",
    "BookingAgencyRow",
    "BookingLineRow",
    "BookingReservationRow",
    "ComplaintReportRow",
    "ContactUnlockRow",
    "ConversationMetricsRow",
    "ConversationSessionRow",
    "ConversationTurnRow",
    "DatingAnswerRow",
    "DatingProfileRow",
    "DatingTalkRow",
    "DecisionShadowRow",
    "DesignProposalRow",
    "DesignRequestRow",
    "FoodDailyMenuRow",
    "FoodRequestRow",
    "FoodRestaurantRow",
    "FoundClaimRow",
    "FoundDeclarationRow",
    "FraudSignalRow",
    "IdempotencyKey",
    "InboundMessageRow",
    "LandlordProfileRow",
    "MediaHashRow",
    "OutboundMessageRow",
    "OutboxRecord",
    "PaymentCallbackRow",
    "PhoneVerificationChallengeRow",
    "PlaceExperienceRow",
    "PlaceRow",
    "PropertyDataQualityIssueRow",
    "PropertyMediaRow",
    "PropertyRow",
    "ProviderComplaintRow",
    "ProviderEarningRow",
    "ProviderReviewRow",
    "ProviderStandingRow",
    "ReferralCodeRow",
    "ReferralCommissionRow",
    "ReferralNudgeRow",
    "ReferralRow",
    "RefreshTokenRow",
    "ReportRow",
    "RiskProfileRow",
    "ServiceAccessGrantRow",
    "ServiceFeePaymentRow",
    "ServiceProviderRow",
    "ServiceRow",
    "TenantDemandRow",
    "TrustProfileRow",
    "UserRow",
    "WebhookReplayGuard",
    "WebsiteRequestRow",
]