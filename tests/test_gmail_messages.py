import base64
import email

from src.gmail.messages import message_text, questions_email, raw_message, strip_quoted
from src.gmail.messages import test_address as own_inbox_address


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_questions_email_uses_template():
    subject, body = questions_email("1001", "Priya Nair", "Jenny")
    assert subject == "Delivery questions - Order #1001"
    assert body.startswith("Hi Priya,")
    assert "Are you available on weekends?" in body and body.rstrip().endswith("Jenny")


def test_test_address_stays_in_own_mailbox():
    assert own_inbox_address("jenny@gmail.com", "1001") == "jenny+order1001@gmail.com"
    assert own_inbox_address("ops@shop.com.au", "A-7/2") == "ops+orderA72@shop.com.au"


def test_raw_message_round_trip():
    raw = raw_message("a@b.co", "me@b.co", "Hi", "Body text")
    msg = email.message_from_bytes(base64.urlsafe_b64decode(raw))
    assert msg["To"] == "a@b.co" and "Body text" in msg.get_payload()


def test_message_text_prefers_plain_then_html():
    plain = {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/plain", "body": {"data": b64("Plain answer")}},
        {"mimeType": "text/html", "body": {"data": b64("<p>HTML answer</p>")}}]}
    assert message_text(plain) == "Plain answer"
    html_only = {"mimeType": "text/html", "body": {"data": b64("<div>Line 1<br>Line &amp; 2</div>")}}
    assert message_text(html_only) == "Line 1\nLine & 2"


def test_strip_quoted_keeps_only_new_text():
    reply = ("Residential, Fridays please.\nLeave it at the back door.\n\n"
             "On Tue, 10 Nov 2026 at 09:00, Jenny <jenny@gmail.com>\nwrote:\n"
             "> Can you please answer the following questions\n> 1. Is your address...")
    assert strip_quoted(reply) == "Residential, Fridays please.\nLeave it at the back door."
    outlook = "Yes weekends ok\n\n-----Original Message-----\nFrom: Jenny"
    assert strip_quoted(outlook) == "Yes weekends ok"
