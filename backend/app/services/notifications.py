from abc import ABC, abstractmethod
from typing import Any


class NotificationChannel(ABC):
    """Abstract channel for customer WhatsApp hisaab & owner notifications."""

    @abstractmethod
    def send_customer_hisaab(
        self,
        *,
        customer_name: str,
        balance_paise: int,
        credit_limit_paise: int,
        recipient_phone: str,
        recent_transactions: list[dict[str, Any]],
        store_name: str = "Sharma Kirana & General Store",
    ) -> dict[str, Any]:
        """Format and dispatch a customer hisaab notification."""


class DemoWhatsAppChannel(NotificationChannel):
    """Demo-mode WhatsApp notifier that records formatted hisaab dispatch without an external gateway."""

    def send_customer_hisaab(
        self,
        *,
        customer_name: str,
        balance_paise: int,
        credit_limit_paise: int,
        recipient_phone: str,
        recent_transactions: list[dict[str, Any]],
        store_name: str = "Sharma Kirana & General Store",
    ) -> dict[str, Any]:
        balance_rupees = round(balance_paise / 100, 2)
        return {
            "ok": True,
            "channel": "WHATSAPP_DEMO",
            "sent_to": recipient_phone,
            "customer_name": customer_name,
            "balance_paise": balance_paise,
            "balance_rupees": balance_rupees,
            "credit_limit_paise": credit_limit_paise,
            "recent_tx_count": len(recent_transactions),
            "store_name": store_name,
            "display_message": f"Sent to {customer_name} ({recipient_phone}) on WhatsApp successfully",
        }
