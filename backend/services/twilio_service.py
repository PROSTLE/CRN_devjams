"""
services/twilio_service.py — the ONLY external network call CRN ever
makes, and only on a confirmed, uncancelled crisis event (Section 14).

# TODO(clarify): Section 10 quotes exactly one sentence of the SMS body
# ("state that a distress event was flagged") and one conditional
# addition for suppression co-occurrence ("add the sentence noting
# physiological suppression indicators were also active") but does not
# give the literal wording of either sentence, nor the rest of the
# message (contact name framing, callback info, etc.) — Section 17 names
# "the specific Twilio message copy beyond the one sentence quoted in
# Section 10" as an explicit open gap. The templates below are the most
# conservative literal reading: they say only what Section 10 describes,
# nothing more (no clinical claims, no severity language, no diagnosis).
# This copy should be reviewed with the user/clinical team before any
# real deployment — flagging per Section 17.2.
"""

import logging
from dataclasses import dataclass
from typing import Optional

from config import settings

logger = logging.getLogger("crn.twilio")

try:
    from twilio.rest import Client as TwilioClient
except ImportError:  # pragma: no cover - optional dependency until configured
    TwilioClient = None


@dataclass
class TwilioDispatchResult:
    sid: Optional[str]
    status: Optional[str]
    message_text: str
    sent: bool
    error: Optional[str] = None


def build_alert_message(
    patient_first_name_or_generic: str,
    contact_name: Optional[str],
    suppression_active: bool,
) -> str:
    """
    Builds the outgoing SMS text. Base sentence per Section 10; the
    suppression addendum is appended ONLY if Check C also fired.
    Nothing beyond what the source documents describe is added — no
    diagnosis language, no severity scoring, no clinical claims
    (Section 0.4 / 14).
    """
    greeting = f"Hi {contact_name}, " if contact_name else "Hi, "
    base = (
        f"{greeting}this is an automated alert from CRN: a distress event "
        f"was flagged during {patient_first_name_or_generic}'s check-in session."
    )
    if suppression_active:
        base += " Physiological suppression indicators were also active during this session."
    return base


async def fire_crisis_sms(
    to_phone_e164: str,
    contact_name: Optional[str],
    patient_first_name_or_generic: str,
    suppression_active: bool,
) -> TwilioDispatchResult:
    """
    Fires the crisis SMS. If Twilio credentials are not configured
    (settings.TWILIO_ACCOUNT_SID/AUTH_TOKEN/FROM_NUMBER empty), this
    raises rather than silently pretending to have sent an SMS — a fake
    "sent" result here would be exactly the kind of fabricated success
    Section 0 prohibits, and in a real deployment would mean an
    emergency contact silently never gets alerted.
    """
    message_text = build_alert_message(patient_first_name_or_generic, contact_name, suppression_active)

    if not (settings.TWILIO_ACCOUNT_SID and settings.TWILIO_AUTH_TOKEN and settings.TWILIO_FROM_NUMBER):
        logger.error("Twilio credentials not configured — cannot dispatch crisis SMS.")
        return TwilioDispatchResult(
            sid=None,
            status="not_configured",
            message_text=message_text,
            sent=False,
            error="Twilio credentials missing. Set CRN_TWILIO_ACCOUNT_SID / CRN_TWILIO_AUTH_TOKEN / CRN_TWILIO_FROM_NUMBER.",
        )

    if TwilioClient is None:
        return TwilioDispatchResult(
            sid=None,
            status="sdk_missing",
            message_text=message_text,
            sent=False,
            error="twilio SDK not installed. pip install twilio --break-system-packages",
        )

    client = TwilioClient(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
    try:
        msg = client.messages.create(
            body=message_text,
            from_=settings.TWILIO_FROM_NUMBER,
            to=to_phone_e164,
        )
        return TwilioDispatchResult(sid=msg.sid, status=msg.status, message_text=message_text, sent=True)
    except Exception as e:  # pragma: no cover - network dependent
        logger.exception("Twilio dispatch failed")
        return TwilioDispatchResult(sid=None, status="error", message_text=message_text, sent=False, error=str(e))
