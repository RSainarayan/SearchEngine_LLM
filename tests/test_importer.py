import io

import pandas as pd

from src.db.importer import parse_file


def csv(text: str) -> bytes:
    return text.strip().encode()


def test_flexible_headers_and_valid_rows():
    p = parse_file(csv("""
Order Number,Customer Name,E-mail,Delivery Address,Mobile
A1,Priya,PRIYA@Example.com,"1 Main St, Town",0400
"""), "x.csv")
    assert p.ok and not p.errors
    assert p.rows[0]["order_ref"] == "A1"
    assert p.rows[0]["email"] == "priya@example.com"  # lower-cased
    assert p.rows[0]["phone"] == "0400"


def test_missing_required_column():
    p = parse_file(csv("order_id,customer_name,email\n1,A,a@b.co"), "x.csv")
    assert p.missing_columns == ["address"]


def test_row_problems_are_reported_with_sheet_row_numbers():
    p = parse_file(csv("""
order_id,customer_name,email,address
1,A,a@b.co,Addr 1
2,B,not-an-email,Addr 2
3,,c@d.co,Addr 3
1,D,d@e.co,Addr 4

"""), "x.csv")
    assert [r["order_ref"] for r in p.rows] == ["1"]
    msgs = {e["row"]: e["message"] for e in p.errors}
    assert "not a valid email" in msgs[3]
    assert "'customer_name' is empty" in msgs[4]
    assert "duplicate order ref (also on row 2)" in msgs[5]
    assert p.total == 4  # blank line ignored


def test_excel_upload():
    buf = io.BytesIO()
    pd.DataFrame([{"Name": "Alex", "Email": "alex@x.co", "Phone": "1"}]).to_excel(buf, index=False)
    p = parse_file(buf.getvalue(), "drivers.xlsx", kind="drivers")
    assert p.ok and p.rows[0]["name"] == "Alex"
