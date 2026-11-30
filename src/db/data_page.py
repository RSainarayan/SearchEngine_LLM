"""Streamlit section where a business uploads its orders/drivers spreadsheet."""

import pandas as pd
import streamlit as st

from .importer import TEMPLATES, parse_file, save_import
from .models import Driver, ImportBatch, Order
from .repo import counts
from .session import tenant_session


def render_data_section(tenant_id: str, tenant_name: str) -> None:
    with tenant_session(tenant_id) as s:
        n = counts(s)
    with st.expander(f"Your data: {tenant_name}  ·  {n['orders']} orders, "
                     f"{n['replies']} replies, {n['drivers']} drivers",
                     expanded=n["orders"] == 0):
        tab_up, tab_gmail, tab_orders, tab_drivers, tab_history = st.tabs(
            ["Upload spreadsheet", "Gmail", "Orders", "Drivers", "Upload history"])

        with tab_gmail:
            render_gmail_tab(tenant_id)

        with tab_up:
            kind = st.radio("What are you uploading?", ["orders", "drivers"], horizontal=True,
                            format_func=str.capitalize)
            c1, c2 = st.columns(2)
            c1.download_button(f"Download {kind} template (CSV)", TEMPLATES[kind],
                               f"{kind}_template.csv", mime="text/csv")
            c2.caption("Required: order_id, customer_name, email, address. Optional: phone, "
                       "notes, reply (customer's reply text, until Gmail is connected)."
                       if kind == "orders" else "Required: name, email. Optional: phone.")
            up = st.file_uploader("CSV or Excel file", type=["csv", "xlsx", "xls"],
                                  key=f"upload_{kind}")
            if up is not None:
                try:
                    parsed = parse_file(up.getvalue(), up.name, kind)
                except Exception as exc:
                    st.error(f"Could not read the file: {exc}")
                    return
                if parsed.missing_columns:
                    st.error("Missing required columns: " + ", ".join(parsed.missing_columns))
                    return
                st.write(f"**{parsed.total} rows**: {len(parsed.rows)} ready, "
                         f"{len(parsed.errors)} with problems")
                if parsed.errors:
                    st.dataframe(pd.DataFrame(parsed.errors), hide_index=True)
                if parsed.rows:
                    st.dataframe(pd.DataFrame(parsed.rows).drop(columns=["_row"]).head(20),
                                 hide_index=True, use_container_width=True)
                    if st.button(f"Import {len(parsed.rows)} {kind}", type="primary"):
                        with tenant_session(tenant_id) as s:
                            save_import(s, tenant_id, parsed)
                        st.success(f"Imported {len(parsed.rows)} {kind}. "
                                   "Rows with problems were skipped.")
                        st.rerun()

        with tab_orders, tenant_session(tenant_id) as s:
            rows = [{"order": o.order_ref, "customer": o.customer.name, "email": o.customer.email,
                     "address": o.delivery_address, "status": o.status,
                     "replies": len(o.replies)}
                    for o in s.query(Order).order_by(Order.order_ref)]
            st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True) \
                if rows else st.info("No orders yet.")

        with tab_drivers, tenant_session(tenant_id) as s:
            rows = [{"name": d.name, "email": d.email, "phone": d.phone, "active": d.active}
                    for d in s.query(Driver).order_by(Driver.name)]
            st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True) \
                if rows else st.info("No drivers yet.")

        with tab_history, tenant_session(tenant_id) as s:
            rows = [{"when": b.created_at.strftime("%Y-%m-%d %H:%M"), "file": b.filename,
                     "kind": b.kind, "rows": b.rows_total, "imported": b.rows_ok,
                     "problems": b.rows_failed}
                    for b in s.query(ImportBatch).order_by(ImportBatch.created_at.desc()).limit(20)]
            st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True) \
                if rows else st.info("No uploads yet.")


def render_gmail_tab(tenant_id: str) -> None:
    from ..gmail.auth import CLIENT_SECRET, connect_gmail, connected_email, disconnect_gmail
    from ..gmail.service import fetch_replies, is_live, send_questions, set_live
    from .models import Tenant

    email = connected_email(tenant_id)
    if not email:
        st.write("Connect the Gmail account you send delivery questions from.")
        if not CLIENT_SECRET.exists():
            st.warning("One-time setup missing: save your Google OAuth client file as "
                       "`secrets/gmail_client_secret.json` (README → Gmail).")
        elif st.button("Connect Gmail", type="primary"):
            with st.spinner("Finish signing in to Google in the browser window that opened..."):
                try:
                    st.success(f"Connected {connect_gmail(tenant_id)}")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        return

    with tenant_session(tenant_id) as s:
        live = is_live(s.query(Tenant).one().settings)
        waiting = s.query(Order).filter(Order.status == "new",
                                        Order.gmail_thread_id.is_(None)).count()
        sent = s.query(Order).filter(Order.gmail_thread_id.isnot(None)).count()

    c1, c2 = st.columns([3, 1])
    c1.write(f"Connected: **{email}**")
    if c2.button("Disconnect"):
        disconnect_gmail(tenant_id)
        st.rerun()
    new_live = st.toggle("Live mode: send to real customers", live,
                         help="Off = test mode: every email goes to your own inbox "
                              "(you+order1001@...) so you can try replying yourself.")
    if new_live != live:
        set_live(tenant_id, new_live)
        st.rerun()
    if not live:
        st.info("Test mode: emails go to your own inbox, not to customers.")

    c1, c2 = st.columns(2)
    if c1.button(f"Send questions ({waiting} new orders)", disabled=waiting == 0):
        with st.spinner("Sending..."):
            rows = send_questions(tenant_id)
        st.dataframe(pd.DataFrame(rows), hide_index=True)
    if c2.button(f"Check for replies ({sent} emailed orders)", disabled=sent == 0):
        with st.spinner("Reading replies..."):
            rows = fetch_replies(tenant_id)
        if rows:
            st.success(f"{len(rows)} new replies saved. Click **Plan routes** to use them.")
            st.dataframe(pd.DataFrame(rows), hide_index=True)
        else:
            st.write("No new replies yet.")
