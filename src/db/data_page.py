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
        tab_up, tab_orders, tab_drivers, tab_history = st.tabs(
            ["Upload spreadsheet", "Orders", "Drivers", "Upload history"])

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
