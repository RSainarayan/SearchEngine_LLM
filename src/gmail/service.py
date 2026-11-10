"""Send the questions email and read replies, for one business.

How replies are matched: sending returns a Gmail *thread id*, saved on the order.
Customers reply in that same thread, so reading only those threads finds every
reply without searching the inbox. Matched threads get the label "Delivery replies".

TEST MODE (default): every email goes to the business's own mailbox
(name+order1001@...) instead of the customer. Turn it off per business only when
ready:  python -m src.gmail live <slug> on
"""

from datetime import datetime, timezone

from ..db.models import GmailAccount, Order, Reply, Tenant
from ..db.session import tenant_session
from .auth import gmail_service
from .messages import header, message_text, questions_email, raw_message, strip_quoted, test_address

LABEL = "Delivery replies"


def is_live(settings: dict) -> bool:
    return bool((settings or {}).get("gmail_live", False))


def set_live(tenant_id, live: bool) -> None:
    with tenant_session(tenant_id) as s:
        tenant = s.query(Tenant).one()
        tenant.settings = {**(tenant.settings or {}), "gmail_live": live}


def send_questions(tenant_id, order_refs: list[str] | None = None, client=None) -> list[dict]:
    """Emails the questions for orders that haven't had them yet (status 'new').
    Returns one row per order: order, to, status/error."""
    service, mailbox = client or gmail_service(tenant_id)  # client = (service, mailbox) for tests
    results = []
    with tenant_session(tenant_id) as s:
        tenant = s.query(Tenant).one()
        settings = tenant.settings or {}
        live = is_live(settings)
        q = s.query(Order).filter(Order.status == "new", Order.gmail_thread_id.is_(None))
        if order_refs:
            q = q.filter(Order.order_ref.in_(order_refs))
        for order in q.order_by(Order.order_ref):
            to = order.customer.email if live else test_address(mailbox, order.order_ref)
            subject, body = questions_email(order.order_ref, order.customer.name,
                                            settings.get("sender_name", tenant.name),
                                            settings.get("questions_email"))
            try:
                sent = service.users().messages().send(
                    userId="me", body={"raw": raw_message(to, mailbox, subject, body)}).execute()
            except Exception as exc:  # keep going; report this order
                results.append({"order": order.order_ref, "to": to, "result": f"failed: {exc}"})
                continue
            order.gmail_thread_id = sent["threadId"]
            order.gmail_question_message_id = sent["id"]
            order.questions_sent_at = datetime.now(timezone.utc)
            order.status = "questions_sent"
            results.append({"order": order.order_ref, "to": to,
                            "result": "sent" if live else "sent (test mode)"})
    return results


def _label_id(service) -> str:
    labels = service.users().labels().list(userId="me").execute().get("labels", [])
    for label in labels:
        if label["name"] == LABEL:
            return label["id"]
    return service.users().labels().create(
        userId="me", body={"name": LABEL, "labelListVisibility": "labelShow",
                           "messageListVisibility": "show"}).execute()["id"]


def fetch_replies(tenant_id, client=None) -> list[dict]:
    """Reads new customer replies from the saved threads into the replies table."""
    service, _ = client or gmail_service(tenant_id)
    found = []
    with tenant_session(tenant_id) as s:
        live = is_live(s.query(Tenant).one().settings)
        known = {m for (m,) in s.query(Reply.gmail_message_id)
                 .filter(Reply.gmail_message_id.isnot(None))}
        orders = s.query(Order).filter(Order.gmail_thread_id.isnot(None),
                                       Order.status.notin_(("delivered", "cancelled"))).all()
        label_id = _label_id(service) if orders else None
        for order in orders:
            thread = service.users().threads().get(
                userId="me", id=order.gmail_thread_id, format="full").execute()
            new_in_thread = False
            for msg in thread.get("messages", []):
                if msg["id"] in known or msg["id"] == order.gmail_question_message_id:
                    continue
                # Live: messages we sent ourselves (e.g. Jenny following up) are not replies.
                # Test mode: the "customer" is our own mailbox, so accept them.
                if live and "SENT" in msg.get("labelIds", []):
                    continue
                text = strip_quoted(message_text(msg.get("payload", {})))
                if not text:
                    continue
                received = datetime.fromtimestamp(int(msg.get("internalDate", "0")) / 1000,
                                                  tz=timezone.utc)
                s.add(Reply(tenant_id=order.tenant_id, order_id=order.id, body=text,
                            source="gmail", gmail_message_id=msg["id"], received_at=received))
                known.add(msg["id"])
                new_in_thread = True
                found.append({"order": order.order_ref, "from": header(msg, "From"),
                              "received": received.strftime("%Y-%m-%d %H:%M"),
                              "preview": text[:80]})
            if new_in_thread:
                order.status = "replied"
                service.users().threads().modify(
                    userId="me", id=order.gmail_thread_id,
                    body={"addLabelIds": [label_id]}).execute()
        account = s.query(GmailAccount).one_or_none()
        if account:
            account.last_checked_at = datetime.now(timezone.utc)
    return found
