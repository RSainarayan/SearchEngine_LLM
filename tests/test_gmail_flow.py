"""Send questions -> customer replies -> fetch replies, with a fake Gmail and the real DB."""

import base64
import uuid

import pytest

from src.db.importer import parse_file, save_import
from src.db.models import Order, Reply, Tenant

try:
    from src.db.session import admin_session, create_tenant, init_db, tenant_session
    init_db()
    DB_OK = True
except Exception:
    DB_OK = False

pytestmark = pytest.mark.skipif(not DB_OK, reason="local PostgreSQL not available")


class Call:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class FakeGmail:
    """Just enough of the Gmail API: send, threads.get/modify, labels.list/create."""

    def __init__(self):
        self.sent, self.thread_store, self.label_list, self.modified = [], {}, [], []

    def users(self):
        return self

    def messages(self):
        return self

    def labels(self):
        return _Labels(self)

    def threads(self):
        return _Threads(self)

    def send(self, userId, body):
        def do():
            n = len(self.sent) + 1
            msg = {"id": f"m{n}", "threadId": f"t{n}", "raw": body["raw"]}
            self.sent.append(msg)
            self.thread_store[msg["threadId"]] = [{"id": msg["id"], "labelIds": ["SENT"]}]
            return msg
        return Call(do)

    def customer_replies(self, thread_id, text, msg_id, from_self=False):
        self.thread_store[thread_id].append({
            "id": msg_id, "internalDate": "1794300000000",
            "labelIds": ["SENT"] if from_self else ["INBOX"],
            "payload": {"mimeType": "text/plain", "headers": [{"name": "From", "value": "c@x.co"}],
                        "body": {"data": base64.urlsafe_b64encode(text.encode()).decode()}}})


class _Threads:
    def __init__(self, g):
        self.g = g

    def get(self, userId, id, format):
        return Call(lambda: {"id": id, "messages": self.g.thread_store[id]})

    def modify(self, userId, id, body):
        return Call(lambda: self.g.modified.append((id, body)))


class _Labels:
    def __init__(self, g):
        self.g = g

    def list(self, userId):
        return Call(lambda: {"labels": self.g.label_list})

    def create(self, userId, body):
        def do():
            label = {"id": "L1", "name": body["name"]}
            self.g.label_list.append(label)
            return label
        return Call(do)


SHEET = b"""order_id,customer_name,email,address
G1,Ann Lee,ann@example.com,1 A St
G2,Bob Ray,bob@example.com,2 B St
"""


@pytest.fixture
def tenant():
    t = create_tenant("Gmail Test", f"gmail-{uuid.uuid4().hex[:8]}")
    with tenant_session(t.id) as s:
        save_import(s, t.id, parse_file(SHEET, "orders.csv"))
    yield t.id
    with admin_session() as s:
        s.query(Tenant).filter(Tenant.id == t.id).delete()


def test_send_then_fetch_replies(tenant):
    from src.gmail.service import fetch_replies, send_questions
    gmail = FakeGmail()
    rows = send_questions(tenant, client=(gmail, "jenny@gmail.com"))
    assert [r["to"] for r in rows] == ["jenny+orderG1@gmail.com", "jenny+orderG2@gmail.com"]
    assert all(r["result"] == "sent (test mode)" for r in rows)

    with tenant_session(tenant) as s:
        g1 = s.query(Order).filter_by(order_ref="G1").one()
        assert g1.status == "questions_sent" and g1.gmail_thread_id
        thread = g1.gmail_thread_id

    assert send_questions(tenant, client=(gmail, "jenny@gmail.com")) == []  # not sent twice

    gmail.customer_replies(thread, "Business. Weekdays 9-5.\n\nOn Tue, Jenny wrote:\n> questions",
                           "r1", from_self=True)  # test mode: you reply to yourself
    found = fetch_replies(tenant, client=(gmail, "jenny@gmail.com"))
    assert [f["order"] for f in found] == ["G1"]
    assert gmail.modified and gmail.modified[0][1] == {"addLabelIds": ["L1"]}

    with tenant_session(tenant) as s:
        g1 = s.query(Order).filter_by(order_ref="G1").one()
        assert g1.status == "replied"
        assert [r.body for r in g1.replies] == ["Business. Weekdays 9-5."]

    assert fetch_replies(tenant, client=(gmail, "jenny@gmail.com")) == []  # no duplicates


def test_live_mode_emails_customer_and_ignores_own_messages(tenant):
    from src.gmail.service import fetch_replies, send_questions, set_live
    set_live(tenant, True)
    gmail = FakeGmail()
    rows = send_questions(tenant, ["G2"], client=(gmail, "jenny@gmail.com"))
    assert rows[0]["to"] == "bob@example.com"
    with tenant_session(tenant) as s:
        thread = s.query(Order).filter_by(order_ref="G2").one().gmail_thread_id
    gmail.customer_replies(thread, "Jenny here, following up", "x1", from_self=True)
    gmail.customer_replies(thread, "Saturdays are best", "x2")
    found = fetch_replies(tenant, client=(gmail, "jenny@gmail.com"))
    assert [f["preview"] for f in found] == ["Saturdays are best"]
    with tenant_session(tenant) as s:
        assert s.query(Reply).count() == 1
