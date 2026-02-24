"""
Minimal helper for emailing the generated CSV via Twilio SendGrid.
"""

from __future__ import annotations

import base64
import logging
from pathlib import Path
from typing import Optional, List, Union

import requests

LOGGER = logging.getLogger(__name__)
# SendGrid Global Endpoint
SENDGRID_ENDPOINT = "https://api.sendgrid.com/v3/mail/send"


def send_csv_email(
    csv_path: Path,
    recipient_emails: Union[str, List[str]],
    sender_email: str,
    api_key: str,
    subject: Optional[str] = None,
) -> bool:
    """
    Send the CSV located at `csv_path` to one or more recipients using SendGrid.

    Args:
        csv_path: Path to the CSV file to send.
        recipient_emails: Email address(es) of the recipient(s). Can be a single string
            or a list of strings. All recipients will receive the email in the same thread.
        sender_email: Email address of the sender.
        api_key: SendGrid API key.
        subject: Optional email subject. Defaults to "Lawsuit CSV: {filename}" if not provided.

    Returns True on HTTP 202 (SendGrid success), otherwise False.
    """
    if not csv_path.exists():
        LOGGER.error("CSV path does not exist: %s", csv_path)
        return False

    # Normalize recipient_emails to a list
    if isinstance(recipient_emails, str):
        recipient_list = [recipient_emails]
    else:
        recipient_list = recipient_emails

    if not recipient_list:
        LOGGER.error("No recipient emails provided")
        return False

    # 1. Prepare Content
    encoded_content = base64.b64encode(csv_path.read_bytes()).decode("utf-8")
    email_subject = subject or f"Lawsuit CSV: {csv_path.name}"

    # 2. Build SendGrid v3 Payload
    # Note: SendGrid requires 'personalizations' for recipient handling
    # All recipients in the 'to' field will receive the email in the same thread
    payload = {
        "personalizations": [
            {
                "to": [{"email": email} for email in recipient_list],
                "subject": email_subject
            }
        ],
        "from": {"email": sender_email, "name": "Lawsuit Intel"},
        "content": [
            {
                "type": "text/plain",
                "value": f"Attached CSV: {csv_path.name}"
            }
        ],
        "attachments": [
            {
                "content": encoded_content,
                "filename": csv_path.name,
                "type": "text/csv",
                "disposition": "attachment",
            }
        ],
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        response = requests.post(SENDGRID_ENDPOINT, headers=headers, json=payload, timeout=30)
    except requests.RequestException as exc:
        LOGGER.error("SendGrid request failed: %s", exc)
        return False

    # SendGrid returns 202 Accepted for successful queuing
    if response.status_code == 202:
        LOGGER.info("Email sent to %s via SendGrid", ", ".join(recipient_list))
        return True

    LOGGER.error("SendGrid error %s: %s", response.status_code, response.text)
    return False