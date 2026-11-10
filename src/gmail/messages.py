"""Building the questions email and reading reply text. Pure functions (no Gmail calls)."""

import base64
import html
import re
from email.message import EmailMessage

QUESTIONS_SUBJECT = "Delivery questions - Order #{order_ref}"

# The business's template. Tenants can override it in settings["questions_email"].
QUESTIONS_BODY = """Hi {first_name},

Can you please answer the following questions so that we can organise a suitable delivery time for you to the shipping address that you have provided?

1. Is your address Residential or Business?
2. Do you have any preferred days for delivery?
3. Are there any days/times where you cannot accept delivery?
4. Is the driver able to leave the order somewhere on your property if you are not there? If so, can you give instructions of somewhere safe that the order can be left?
5. If delivery can be done after 5 pm, are you available?
6. Are you available on weekends?

We look forward to your response so that we can organise your delivery promptly. If we require further clarification, we will contact you directly. Once confirmed, we'll send an email with your delivery schedule.

Thanks,
{sender_name}
"""


def questions_email(order_ref: str, customer_name: str, sender_name: str,
                    template: str | None = None) -> tuple[str, str]:
    """Returns (subject, body) for one order."""
    first = customer_name.split()[0] if customer_name.strip() else "there"
    body = (template or QUESTIONS_BODY).format(first_name=first, customer_name=customer_name,
                                               sender_name=sender_name, order_ref=order_ref)
    return QUESTIONS_SUBJECT.format(order_ref=order_ref), body


def test_address(mailbox: str, order_ref: str) -> str:
    """Test mode: send to the business's own mailbox, e.g. jenny+order1001@gmail.com.
    Gmail delivers +anything to the same inbox, so tests never reach real customers."""
    local, _, domain = mailbox.partition("@")
    tag = re.sub(r"[^A-Za-z0-9]", "", order_ref)[:30] or "test"
    return f"{local}+order{tag}@{domain}"


def raw_message(to: str, sender: str, subject: str, body: str) -> str:
    """Gmail API wants the whole email base64url-encoded."""
    msg = EmailMessage()
    msg["To"], msg["From"], msg["Subject"] = to, sender, subject
    msg.set_content(body)
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")


def message_text(payload: dict) -> str:
    """Plain text of a Gmail message payload (prefers text/plain, falls back to HTML)."""
    plain, rich = [], []

    def walk(part: dict) -> None:
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and mime == "text/plain":
            plain.append(_decode(data))
        elif data and mime == "text/html":
            rich.append(_decode(data))
        for p in part.get("parts", []) or []:
            walk(p)

    walk(payload)
    if plain:
        return "\n".join(plain)
    if rich:
        text = re.sub(r"(?is)<(script|style).*?</\1>", "", "\n".join(rich))
        text = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", text)
        return html.unescape(re.sub(r"<[^>]+>", "", text)).strip()
    return ""


_QUOTE_HEADERS = [
    re.compile(r"^\s*On .{0,300}?wrote:\s*$", re.M | re.S),  # Gmail / Apple Mail
    re.compile(r"^\s*-{2,}\s*Original Message\s*-{2,}", re.M | re.I),  # Outlook
    re.compile(r"^\s*From: .+$\n^\s*Sent: .+$", re.M),  # Outlook (header block)
]


def strip_quoted(text: str) -> str:
    """Keeps only what the customer wrote: drops the quoted original email below it."""
    cut = len(text)
    for pattern in _QUOTE_HEADERS:
        m = pattern.search(text)
        if m:
            cut = min(cut, m.start())
    lines = [ln for ln in text[:cut].splitlines() if not ln.lstrip().startswith(">")]
    return "\n".join(lines).strip()


def header(msg: dict, name: str) -> str:
    for h in msg.get("payload", {}).get("headers", []):
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""
