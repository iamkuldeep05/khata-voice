from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.core.logging import get_logger

logger = get_logger(__name__)


class NotificationChannel(ABC):
    """Abstract external notification channel for HITL owner approvals."""

    @abstractmethod
    async def send_approval_request(self, approval: dict[str, Any]) -> bool:
        """Send an approval notification; returns True if delivered."""


class WhatsAppWebhookNotifier(NotificationChannel):
    """Optional WhatsApp integration driven via Secret Manager / env webhook URL."""

    def __init__(self, webhook_url: str | None) -> None:
        self.webhook_url = (webhook_url or "").strip() or None

    async def send_approval_request(self, approval: dict[str, Any]) -> bool:
        if not self.webhook_url:
            return False
        payload = {
            "channel": "whatsapp",
            "approval_id": approval.get("approval_id"),
            "customer_name": approval.get("customer_name"),
            "requested_credit_paise": approval.get("requested_credit_paise"),
            "reason": approval.get("reason"),
        }
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(self.webhook_url, json=payload)
                return 200 <= resp.status_code < 300
        except Exception as exc:
            logger.warning("Optional WhatsApp notification failed: %s", exc)
            return False
