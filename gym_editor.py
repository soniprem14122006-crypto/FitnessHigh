import hmac
import os

import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from supabase import create_client

load_dotenv()

st.set_page_config(
    page_title="FitnessHigh Gym Management",
    page_icon="🏋️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.title("🏋️ FitnessHigh Gym Management")
st.caption("Manage gym members, memberships, and records.")

# Read settings from local .env/environment variables or Streamlit Cloud Secrets.
def get_setting(name):
    value = os.getenv(name)
    if value:
        return value
    try:
        return st.secrets.get(name)
    except Exception:
        return None


SUPABASE_URL = get_setting("SUPABASE_URL")
SUPABASE_KEY = get_setting("SUPABASE_KEY")
ADMIN_PASSWORD = get_setting("ADMIN_PASSWORD")

if not SUPABASE_URL or not SUPABASE_KEY:
    st.error("Supabase settings are missing. Configure SUPABASE_URL and SUPABASE_KEY.")
    st.stop()

if not ADMIN_PASSWORD:
    st.error("Admin password is not configured. Add ADMIN_PASSWORD to your .env or app secrets.")
    st.stop()

# Simple app-level gate so a public website link does not expose the management screen.
if not st.session_state.get("authenticated", False):
    st.subheader("Administrator login")
    entered_password = st.text_input("Admin password", type="password")
    if st.button("Log in", type="primary", use_container_width=True):
        if hmac.compare_digest(entered_password, ADMIN_PASSWORD):
            st.session_state["authenticated"] = True
            st.rerun()
        else:
            st.error("Incorrect password.")
    st.info("Ask the project administrator for the access password.")
    st.stop()

if st.sidebar.button("Log out", use_container_width=True):
    st.session_state["authenticated"] = False
    st.rerun()

try:
    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

    def load_members():
        result = (
            supabase.table("gym_members")
            .select("id, member_name, membership_active, created_at")
            .order("id")
            .execute()
        )
        return result.data or []

    def member_label(member_id, members):
        member = next((m for m in members if m["id"] == member_id), None)
        if member is None:
            return str(member_id)
        status = "Active" if member.get("membership_active") else "Inactive"
        return f'{member["member_name"]} (ID: {member["id"]}) — {status}'

    members = load_members()
    total = len(members)
    active = sum(1 for m in members if m.get("membership_active") is True)
    inactive = total - active

    metric_cols = st.columns(3)
    metric_cols[0].metric("Total Members", total)
    metric_cols[1].metric("Active Members", active)
    metric_cols[2].metric("Inactive Members", inactive)

    st.divider()

    add_tab, update_tab, remove_tab, list_tab = st.tabs(
        ["➕ Add Member", "✏️ Update Member", "🗑️ Remove Member", "👥 Member List"]
    )

    with add_tab:
        st.subheader("Add a new gym member")
        with st.form("add_member_form", clear_on_submit=True):
            new_name = st.text_input("Member name", placeholder="Enter full name")
            new_active = st.checkbox("Membership active", value=True)
            add_clicked = st.form_submit_button(
                "Add Member", type="primary", use_container_width=True
            )

        if add_clicked:
            clean_name = new_name.strip()
            if not clean_name:
                st.warning("Please enter a member name.")
            else:
                supabase.table("gym_members").insert(
                    {
                        "member_name": clean_name,
                        "membership_active": new_active,
                    }
                ).execute()
                st.success(f"{clean_name} was added successfully.")
                st.rerun()

    with update_tab:
        st.subheader("Update an existing member")
        if not members:
            st.info("There are no members to update yet.")
        else:
            selected_update_id = st.selectbox(
                "Choose member to update",
                options=[m["id"] for m in members],
                format_func=lambda mid: member_label(mid, members),
                key="update_member_select",
            )
            selected_update = next(m for m in members if m["id"] == selected_update_id)

            with st.form("update_member_form"):
                updated_name = st.text_input(
                    "Member name",
                    value=selected_update.get("member_name", ""),
                )
                updated_active = st.checkbox(
                    "Membership active",
                    value=bool(selected_update.get("membership_active", False)),
                )
                update_clicked = st.form_submit_button(
                    "Save Member Update", type="primary", use_container_width=True
                )

            if update_clicked:
                clean_updated_name = updated_name.strip()
                if not clean_updated_name:
                    st.warning("Member name cannot be blank.")
                else:
                    (
                        supabase.table("gym_members")
                        .update(
                            {
                                "member_name": clean_updated_name,
                                "membership_active": updated_active,
                            }
                        )
                        .eq("id", selected_update_id)
                        .execute()
                    )
                    st.success("Member details updated successfully.")
                    st.rerun()

    with remove_tab:
        st.subheader("Remove a gym member")
        if not members:
            st.info("There are no members to remove.")
        else:
            selected_delete_id = st.selectbox(
                "Choose member to remove",
                options=[m["id"] for m in members],
                format_func=lambda mid: member_label(mid, members),
                key="remove_member_select",
            )
            st.warning("Deleting a member permanently removes their row from the database.")
            confirm_delete = st.checkbox(
                "I confirm that I want to permanently delete this member.",
                key="confirm_member_delete",
            )
            if st.button(
                "Delete Member",
                type="primary",
                disabled=not confirm_delete,
                use_container_width=True,
            ):
                (
                    supabase.table("gym_members")
                    .delete()
                    .eq("id", selected_delete_id)
                    .execute()
                )
                st.success("Member removed successfully.")
                st.rerun()

    with list_tab:
        st.subheader("Gym member list")
        search_text = st.text_input(
            "Search by member name",
            placeholder="Type a name to filter the list...",
            key="member_search",
        )
        visible_members = [
            m for m in members
            if search_text.strip().lower() in str(m.get("member_name", "")).lower()
        ]
        if visible_members:
            table_df = pd.DataFrame(visible_members)
            table_df = table_df.rename(
                columns={
                    "id": "ID",
                    "member_name": "Member Name",
                    "membership_active": "Membership Active",
                    "created_at": "Created At",
                }
            )
            st.dataframe(
                table_df,
                hide_index=True,
                use_container_width=True,
            )
        else:
            st.info("No matching members found.")

    st.caption("Changes are saved directly to your Supabase database.")

except Exception as e:
    st.error(
        "Something went wrong while accessing Supabase. Check your connection, "
        "table permissions, and environment settings, then try again."
    )
    st.exception(e)