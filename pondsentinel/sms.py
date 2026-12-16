"""
Outgoing SMS.

The only gateway that ships is a dry run: it records the exact message and
sends nothing. No farmer should receive a text from software whose Yoruba and
Pidgin wording the advisory group has not yet approved.

To add a real provider later, subclass SmsGateway, read its credentials from
the environment, and pass an instance to Service(gateway=...). send() must
raise on failure: the outbox then keeps the message with status "failed"
rather than losing it. Nothing else in the package has to change.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


class InvalidPhone(ValueError):
    pass


def normalise_phone(raw: str) -> str:
    """Return +<country><number>. Local Nigerian numbers (080...) are accepted."""
    digits = re.sub(r"[\s().-]", "", raw)
    if re.fullmatch(r"0\d{10}", digits):
        digits = "+234" + digits[1:]
    elif re.fullmatch(r"234\d{10}", digits):
        digits = "+" + digits
    if not re.fullmatch(r"\+\d{8,15}", digits):
        raise InvalidPhone(
            f"{raw!r} is not a phone number. Use 08031234567 or +2348031234567."
        )
    return digits


@dataclass
class SendResult:
    status: str          # "sent", or "dry_run" when nothing left this computer
    detail: str = ""


class SmsGateway:
    name = "abstract"

    def send(self, phone: str, body: str) -> SendResult:
        raise NotImplementedError


class DryRunGateway(SmsGateway):
    """Sends nothing. The outbox table is the record of what would have gone."""

    name = "dry run"

    def send(self, phone: str, body: str) -> SendResult:
        return SendResult("dry_run", "not sent: dry run")
