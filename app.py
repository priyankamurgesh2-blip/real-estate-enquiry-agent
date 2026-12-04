

# ============================================================
# PRIVATE ADMIN DASHBOARD
# ============================================================

else:
    st.markdown(
        '<div class="eyebrow">PRIVATE WORKSPACE</div>',
        unsafe_allow_html=True
    )

    st.title("Admin Dashboard")
    st.caption(
        "Manage customer enquiries, track follow-ups and stay organised."
    )

    if not ADMIN_PASSWORD:
        st.warning(
            "Admin login is not configured. "
            "Add ADMIN_PASSWORD in Render → Environment "
            "to activate secure login."
        )

    elif not st.session_state.admin_logged_in:

        st.subheader("Administrator sign in")

        with st.form("admin_login"):
            entered = st.text_input(
                "Admin password",
                type="password"
            )

            login = st.form_submit_button(
                "Sign in",
                use_container_width=True
            )

            if login:
                if hmac.compare_digest(entered, ADMIN_PASSWORD):
                    st.session_state.admin_logged_in = True
                    st.rerun()
                else:
                    st.error(
                        "Incorrect password. Please try again."
                    )

    else:
        st.success("You are logged in as administrator.")

        enquiries, source = get_enquiries()
        st.caption(f"Enquiry source: {source}")

        total = len(enquiries)

        new_count = sum(
            1 for e in enquiries
            if e.get("status", "New") == "New"
        )

        locations = len(set(
            e.get("location", "")
            for e in enquiries
            if e.get("location")
        ))

        a, b, c = st.columns(3)

        with a:
            st.metric("TOTAL ENQUIRIES", total)

        with b:
            st.metric("NEW ENQUIRIES", new_count)

        with c:
            st.metric("LOCATIONS", locations)

        st.write("")

        if not enquiries:
            st.info(
                "No enquiries yet. Submit a test enquiry "
                "from the Find a Home page."
            )

        else:
            search_term = st.text_input(
                "Search enquiries",
                placeholder="Search by name, phone or location"
            )

            filtered = [
                e for e in enquiries
                if search_term.lower() in " ".join(
                    str(e.get(k, ""))
                    for k in [
                        "name",
                        "phone",
                        "location",
                        "property_type"
                    ]
                ).lower()
            ]

            st.subheader("Customer enquiries")

            for e in filtered:
                with st.expander(
                    f"{e.get('name', 'Customer')} · "
                    f"{e.get('property_type', '')} · "
                    f"{e.get('location', '')}"
                ):
                    st.write(f"**Phone:** {e.get('phone', '')}")
                    st.write(f"**Budget:** {e.get('budget', '')}")
                    st.write(f"**Message:** {e.get('message', '')}")
                    st.write(f"**Received:** {e.get('created_at', '')}")

                    with st.form(f"update_{e.get('id')}"):

                        current_status = e.get("status", "New")

                        statuses = [
                            "New",
                            "Contacted",
                            "Visit scheduled",
                            "Closed",
                            "Not interested"
                        ]

                        status_index = (
                            statuses.index(current_status)
                            if current_status in statuses
                            else 0
                        )

                        new_status = st.selectbox(
                            "Enquiry status",
                            statuses,
                            index=status_index,
                            key=f"status_{e.get('id')}"
                        )

                        old_date = e.get("follow_up_date")

                        if isinstance(old_date, date):
                            old_date = old_date.isoformat()

                        follow_date = st.date_input(
                            "Follow-up date",
                            value=(
                                date.fromisoformat(old_date)
                                if old_date
                                else date.today()
                            ),
                            key=f"follow_{e.get('id')}"
                        )

                        notes = st.text_area(
                            "Admin notes",
                            value=e.get("notes", "") or "",
                            key=f"notes_{e.get('id')}"
                        )

                        update = st.form_submit_button("Save changes")

                        if update:
                            update_enquiry(
                                e.get("id"),
                                new_status,
                                follow_date.isoformat(),
                                notes
                            )

                            st.success("Enquiry updated.")
                            st.rerun()

            # CSV EXPORT
            output = io.StringIO()

            fieldnames = sorted(
                set().union(*(e.keys() for e in enquiries))
            )

            writer = csv.DictWriter(
                output,
                fieldnames=fieldnames,
                extrasaction="ignore"
            )

            writer.writeheader()

            for row in enquiries:
                writer.writerow({
                    k: str(v) if v is not None else ""
                    for k, v in row.items()
                })

            st.download_button(
                "⬇ Download enquiries as CSV",
                data=output.getvalue().encode("utf-8-sig"),
                file_name="estatemate_enquiries.csv",
                mime="text/csv"
            )

        if st.button("Log out"):
            st.session_state.admin_logged_in = False
            st.rerun()

    st.markdown(
        '<div class="footer">EstateMate private workspace · '
        'Keep customer information confidential.</div>',
        unsafe_allow_html=True
    )
