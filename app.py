

import os
import re
import json
import html
import csv
import io
import hmac
import logging
from datetime import date

import psycopg
from psycopg.rows import dict_row
import streamlit as st
import streamlit.components.v1 as components
from streamlit_mic_recorder import speech_to_text


# ---------------- PAGE CONFIG ----------------

st.set_page_config(
    page_title="EstateMate | Find Your Dream Home",
    page_icon="🏡",
    layout="wide",
    initial_sidebar_state="collapsed",
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("estatemate")

DATABASE_URL = os.getenv("DATABASE_URL")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD")

STATUSES = ["New", "Contacted", "Interested", "Site Visit", "Closed"]


# ---------------- PROPERTY DATA ----------------

PROPERTIES = [
    {
        "name": "Green Homes",
        "type": "2BHK",
        "location": "Vijayawada",
        "price": 30,
        "tag": "Popular choice",
        "description": "Comfortable family living with practical space.",
        "image": "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?w=900",
    },
    {
        "name": "Sunrise Residency",
        "type": "3BHK",
        "location": "Vijayawada",
        "price": 45,
        "tag": "Family favourite",
        "description": "Extra room for growing families and guests.",
        "image": "https://images.unsplash.com/photo-1600607687939-ce8a6c25118c?w=900",
    },
    {
        "name": "Happy Villas",
        "type": "Villa",
        "location": "Guntur",
        "price": 55,
        "tag": "More space",
        "description": "A sample villa with a spacious design.",
        "image": "https://images.unsplash.com/photo-1600047509807-ba8f99d2cdde?w=900",
    },
    {
        "name": "City Plot",
        "type": "Plot",
        "location": "Vijayawada",
        "price": 18,
        "tag": "Build your plan",
        "description": "A sample opportunity to plan your future home.",
        "image": "https://images.unsplash.com/photo-1500382017468-9049fed747ef?w=900",
    },
    {
        "name": "Budget Homes",
        "type": "1BHK",
        "location": "Vijayawada",
        "price": 15,
        "tag": "Budget pick",
        "description": "A compact sample home for simple living.",
        "image": "https://images.unsplash.com/photo-1600566753086-00f18fb6b3ea?w=900",
    },
]

SUPPORTED_LOCATIONS = {
    "vijayawada": "Vijayawada",
    "bezwada": "Vijayawada",
    "bezawada": "Vijayawada",
    "guntur": "Guntur",
}


# ---------------- DATABASE ----------------

def init_db():
    if not DATABASE_URL:
        logger.error("DATABASE_URL is missing.")
        return False

    with psycopg.connect(DATABASE_URL, connect_timeout=10) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS enquiries (
                id BIGSERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                property_type TEXT NOT NULL,
                location TEXT NOT NULL,
                budget TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)

        # Safe migration: adds new columns without deleting old enquiries.
        conn.execute("""
            ALTER TABLE enquiries
            ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'New'
        """)
        conn.execute("""
            ALTER TABLE enquiries
            ADD COLUMN IF NOT EXISTS follow_up_date DATE
        """)
        conn.execute("""
            ALTER TABLE enquiries
            ADD COLUMN IF NOT EXISTS notes TEXT NOT NULL DEFAULT ''
        """)
        conn.execute("""
            ALTER TABLE enquiries
            ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ
            NOT NULL DEFAULT NOW()
        """)

    logger.info("Database connection and migration succeeded.")
    return True


def save_enquiry(name, phone, property_type, location, budget):
    if not DATABASE_URL:
        raise RuntimeError("Database is not configured.")

    with psycopg.connect(DATABASE_URL, connect_timeout=10) as conn:
        conn.execute(
            """
            INSERT INTO enquiries
                (name, phone, property_type, location, budget)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (name, phone, property_type, location, budget),
        )


def get_enquiries():
    if not DATABASE_URL:
        return []

    with psycopg.connect(
        DATABASE_URL,
        connect_timeout=10,
        row_factory=dict_row,
    ) as conn:
        rows = conn.execute("""
            SELECT id, name, phone, property_type, location, budget,
                   created_at, status, follow_up_date, notes
            FROM enquiries
            ORDER BY created_at DESC
        """).fetchall()

    return rows


def update_enquiry(enquiry_id, status, follow_up_date, notes):
    with psycopg.connect(DATABASE_URL, connect_timeout=10) as conn:
        conn.execute(
            """
            UPDATE enquiries
            SET status = %s,
                follow_up_date = %s,
                notes = %s,
                updated_at = NOW()
            WHERE id = %s
            """,
            (status, follow_up_date, notes, enquiry_id),
        )


# ---------------- AI ASSISTANT ----------------

def normalise_question(question):
    q = question.lower().replace("₹", " ").replace(",", " ")
    q = re.sub(r"[!?;:]", " ", q)
    q = re.sub(r"\s+", " ", q).strip()

    replacements = {
        r"\be\s+to\s+bhk\b": "2bhk",
        r"\bto\s+bhk\b": "2bhk",
        r"\bbe\s+hk\b": "2bhk",
        r"\bb\s+hk\b": "2bhk",
        r"\bbe\s+bhk\b": "2bhk",
        r"\bone\s+bhk\b": "1bhk",
        r"\btwo\s+bhk\b": "2bhk",
        r"\bthree\s+bhk\b": "3bhk",
        r"\bone\s+bedroom\b": "1 bedroom",
        r"\btwo\s+bedroom\b": "2 bedroom",
        r"\bthree\s+bedroom\b": "3 bedroom",
    }

    for pattern, replacement in replacements.items():
        q = re.sub(pattern, replacement, q)

    return q


def detect_property_type(q):
    patterns = {
        "1BHK": [r"\b1\s*bhk\b", r"\b1\s*bedroom\b"],
        "2BHK": [r"\b2\s*bhk\b", r"\b2\s*bedroom\b"],
        "3BHK": [r"\b3\s*bhk\b", r"\b3\s*bedroom\b"],
        "Villa": [r"\bvillas?\b", r"\bindependent\s+house\b"],
        "Plot": [r"\bplots?\b", r"\bland\b", r"\bopen\s+plot\b"],
    }

    for property_type, regexes in patterns.items():
        if any(re.search(pattern, q) for pattern in regexes):
            return property_type

    return None


def detect_location(q):
    for alias, canonical in SUPPORTED_LOCATIONS.items():
        if re.search(rf"\b{re.escape(alias)}\b", q):
            return canonical, None

    pattern = (
        r"\b(?:in|at|near|around)\s+"
        r"([a-z][a-z .'-]{1,35}?)"
        r"(?=\s+(?:under|below|within|up to|for|with|"
        r"\d|1bhk|2bhk|3bhk|flat|house|home|property)\b|$)"
    )

    ignored = {
        "a", "an", "the", "my", "any", "this", "that",
        "school", "home", "house", "flat", "property",
        "there", "here",
    }

    found = None

    for match in re.finditer(pattern, q):
        candidate = match.group(1).strip(" .'-")
        if candidate and candidate not in ignored:
            found = candidate.title()

    if found:
        return None, found

    return None, None


def detect_max_budget(q):
    match = re.search(
        r"\b(?:under|below|within|upto|up to|max(?:imum)?|"
        r"not more than|budget(?: of)?)\s*"
        r"(?:rs\.?\s*)?"
        r"(\d+(?:\.\d+)?)\s*"
        r"(crores?|cr|lakhs?|lacs?|lac|l)?\b",
        q,
    )

    if not match:
        match = re.search(
            r"\b(\d+(?:\.\d+)?)\s*"
            r"(crores?|cr|lakhs?|lacs?|lac)\b",
            q,
        )

    if not match:
        return None

    amount = float(match.group(1))
    unit = (match.group(2) or "").lower()

    if unit in {"crore", "crores", "cr"}:
        amount *= 100

    return amount


def answer_property_question(question):
    q = normalise_question(question)

    requested_type = detect_property_type(q)
    requested_location, unknown_location = detect_location(q)
    max_price = detect_max_budget(q)

    if unknown_location:
        return (
            "At the moment, this demo only has sample listings in "
            "Vijayawada and Guntur. I couldn't find listings for "
            f"{unknown_location}. Try asking for Vijayawada or Guntur."
        )

    if re.search(r"\bbhk\b", q) and requested_type is None:
        return (
            "Did you mean 1BHK, 2BHK, or 3BHK? "
            "Please say the number of bedrooms."
        )

    matches = [
        p for p in PROPERTIES
        if (requested_type is None or p["type"] == requested_type)
        and (
            requested_location is None
            or p["location"] == requested_location
        )
        and (max_price is None or p["price"] <= max_price)
    ]

    has_filter = (
        requested_type is not None
        or requested_location is not None
        or max_price is not None
    )

    if not has_filter:
        return (
            "Please mention a property type, location, or budget. "
            "Example: 2BHK in Vijayawada under 40 lakhs."
        )

    if matches:
        lines = [
            f"- {p['name']}: {p['type']} in {p['location']} "
            f"— ₹{p['price']} lakhs"
            for p in matches
        ]

        return (
            "Here are matching fictional demo listings:\n\n"
            + "\n".join(lines)
            + "\n\nThese are demo examples, not verified properties."
        )

    return (
        "I couldn't find a sample listing matching all those requirements. "
        "Try changing the property type, location, or budget. "
        "This demo currently covers Vijayawada and Guntur."
    )


# ---------------- DESIGN ----------------

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&family=Manrope:wght@400;500;600;700;800&display=swap');

:root {
    --ink:#18352d;
    --green:#176b52;
    --deep:#103b30;
    --muted:#728078;
}

html, body, [class*="css"] {
    font-family:'DM Sans',sans-serif;
}

.stApp {
    background:#f8f9f6;
    color:var(--ink);
}

.block-container {
    max-width:1250px;
    padding-top:1.4rem;
    padding-bottom:3rem;
}

h1,h2,h3 {
    font-family:'Manrope',sans-serif !important;
    color:var(--ink) !important;
}

p {
    color:var(--ink);
}

.top-brand {
    display:flex;
    align-items:center;
    gap:12px;
    margin-bottom:1.5rem;
}

.brand-icon {
    width:44px;
    height:44px;
    background:#176b52;
    color:white;
    display:flex;
    align-items:center;
    justify-content:center;
    border-radius:14px;
    font-size:23px;
}

.brand-name {
    font-family:'Manrope',sans-serif;
    font-size:1.3rem;
    font-weight:800;
    color:#18352d;
}

.brand-sub {
    color:#75847c;
    font-size:.75rem;
    letter-spacing:1px;
}

.hero {
    position:relative;
    overflow:hidden;
    padding:3.3rem 3rem;
    border-radius:30px;
    background:
        linear-gradient(90deg,rgba(9,42,32,.96),rgba(13,65,48,.80)),
        url('https://images.unsplash.com/photo-1600607687939-ce8a6c25118c?w=1800');
    background-size:cover;
    background-position:center;
    color:white;
    margin-bottom:1.5rem;
}

.hero h1 {
    color:white !important;
    font-size:clamp(2.2rem,5vw,4rem) !important;
    line-height:1.12 !important;
    margin-top:.7rem;
    margin-bottom:1rem;
}

.hero p {
    color:#e2eee7;
    font-size:1.05rem;
    max-width:600px;
    line-height:1.7;
}

.eyebrow {
    color:#c3e6d2;
    font-weight:800;
    letter-spacing:2px;
    font-size:.75rem;
    text-transform:uppercase;
}

.hero-pills {
    margin-top:1.7rem;
}

.pill {
    display:inline-block;
    padding:.55rem .9rem;
    border:1px solid rgba(255,255,255,.35);
    border-radius:50px;
    color:white;
    margin:0 .4rem .4rem 0;
    font-size:.85rem;
}

.section-kicker {
    color:#258064;
    text-transform:uppercase;
    letter-spacing:1.7px;
    font-size:.73rem;
    font-weight:800;
}

.section-note,.meta {
    color:#718078;
}

.metric {
    background:white;
    border:1px solid #e4ebe5;
    border-radius:19px;
    padding:1.15rem 1.3rem;
    box-shadow:0 7px 22px rgba(20,55,40,.035);
    min-height:112px;
}

.metric-number {
    font-family:'Manrope',sans-serif;
    font-size:1.9rem;
    font-weight:800;
    color:#176b52;
}

.metric-label {
    color:#748078;
    font-size:.85rem;
}

.property {
    display:flex;
    flex-direction:column;
    height:100%;
    min-height:405px;
    overflow:hidden;
    background:white;
    border:1px solid #e5ebe5;
    border-radius:20px;
    box-shadow:0 9px 28px rgba(20,55,40,.055);
    margin-bottom:1rem;
}

.property img {
    width:100%;
    height:185px;
    object-fit:cover;
    display:block;
}

.property-content {
    display:flex;
    flex-direction:column;
    flex:1;
    min-height:215px;
    padding:1.1rem 1.15rem 1.3rem;
}

.property-tag {
    display:inline-block;
    background:#eaf4ed;
    color:#176b52;
    border-radius:30px;
    padding:.35rem .65rem;
    font-size:.72rem;
    font-weight:800;
}

.property h3 {
    margin:.65rem 0 .3rem;
    font-size:1.2rem;
}

.property-meta {
    color:#718078;
    font-size:.85rem;
}

.property-price {
    font-family:'Manrope',sans-serif;
    font-size:1.4rem;
    font-weight:800;
    color:#176b52;
    margin:.7rem 0 .25rem;
}

.property-description {
    color:#6f7d75;
    font-size:.85rem;
    min-height:40px;
    line-height:1.5;
    flex-grow:1;
}

.demo-label {
    color:#89958e;
    font-size:.7rem;
    text-transform:uppercase;
    letter-spacing:1px;
    font-weight:700;
    margin-top:auto;
    padding-top:.8rem;
}

.panel {
    background:white;
    border:1px solid #e3ebe5;
    border-radius:22px;
    padding:1.3rem;
    box-shadow:0 8px 25px rgba(20,55,40,.04);
}

div[data-testid="stForm"] {
    background:white !important;
    border:1px solid #e1eae3 !important;
    padding:1.25rem;
    border-radius:18px;
}

.stButton > button,
div[data-testid="stFormSubmitButton"] button {
    border-radius:12px;
    border:0;
    background:#176b52;
    color:#ffffff !important;
    -webkit-text-fill-color:#ffffff !important;
    font-weight:700;
    padding:.7rem 1rem;
    min-height:44px;
}

.stButton > button:hover,
div[data-testid="stFormSubmitButton"] button:hover {
    background:#104d3c;
    color:#ffffff !important;
}

.stApp label,
.stApp [data-testid="stWidgetLabel"],
.stApp [data-testid="stWidgetLabel"] p {
    color:#18352d !important;
    opacity:1 !important;
    font-weight:700 !important;
}

.stApp input,.stApp textarea {
    color:#18352d !important;
    -webkit-text-fill-color:#18352d !important;
    background:white !important;
    border:1px solid #cbd9ce !important;
    border-radius:10px !important;
}

div[data-testid="stChatMessage"] {
    background:white !important;
    border:1px solid #e1eae3;
    border-radius:16px;
    padding:1rem;
    margin:.5rem 0;
    color:#18352d !important;
}

div[data-testid="stChatMessage"] p,
div[data-testid="stChatMessage"] span {
    color:#18352d !important;
}

.stSelectbox [data-baseweb="select"] > div {
    border-radius:10px;
}

.footer {
    text-align:center;
    color:#7b8981;
    padding:1.7rem .5rem .5rem;
    font-size:.82rem;
    line-height:1.8;
}

.footer strong {
    color:#176b52;
    letter-spacing:1.5px;
}

@media(max-width:700px) {
    .hero {
        padding:2rem 1.3rem;
        border-radius:22px;
    }
    .hero h1 {
        font-size:2.25rem !important;
    }
    .property img {
        height:160px;
    }
}
</style>
""", unsafe_allow_html=True)


# ---------------- DATABASE STATUS ----------------

if "database_ready" not in st.session_state:
    st.session_state["database_ready"] = False

if DATABASE_URL:
    try:
        if init_db():
            st.session_state["database_ready"] = True
    except Exception:
        logger.exception("Database initialisation failed.")
        st.session_state["database_ready"] = False


# ---------------- NAVIGATION ----------------

page = st.radio(
    "Navigation",
    ["Find a Home", "Admin Dashboard"],
    horizontal=True,
    label_visibility="collapsed",
    key="main_navigation",
)


# ---------------- ADMIN DASHBOARD ----------------

if page == "Admin Dashboard":

    st.markdown("""
    <div class="top-brand">
        <div class="brand-icon">⌂</div>
        <div>
            <div class="brand-name">EstateMate</div>
            <div class="brand-sub">ADMINISTRATION PANEL</div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    st.title("Admin Dashboard")
    st.caption("Manage customer enquiries and follow-ups.")

    if not DATABASE_URL:
        st.error("Database is not configured.")
        st.stop()

    if not ADMIN_PASSWORD:
        st.warning(
            "Admin dashboard is locked. Add an ADMIN_PASSWORD "
            "environment variable in Render to activate it."
        )
        st.stop()

    if not st.session_state.get("admin_authenticated", False):
        st.markdown("### Admin login")
        entered_password = st.text_input(
            "Enter admin password",
            type="password",
            placeholder="Your admin password",
        )

        if st.button("Login to Dashboard"):
            if hmac.compare_digest(entered_password, ADMIN_PASSWORD):
                st.session_state["admin_authenticated"] = True
                st.rerun()
            else:
                st.error("Incorrect password. Please try again.")

        st.stop()

    top_left, top_right = st.columns([4, 1])

    with top_left:
        st.success("You are logged in as administrator.")

    with top_right:
        if st.button("Logout"):
            st.session_state["admin_authenticated"] = False
            st.rerun()

    try:
        enquiries = get_enquiries()
    except Exception:
        logger.exception("Could not load enquiries.")
        st.error("Could not load enquiries from the database.")
        st.stop()

    total = len(enquiries)
    new_count = sum(e["status"] == "New" for e in enquiries)
    interested_count = sum(e["status"] == "Interested" for e in enquiries)
    visits_count = sum(e["status"] == "Site Visit" for e in enquiries)
    closed_count = sum(e["status"] == "Closed" for e in enquiries)

    st.markdown("### Business overview")

    c1, c2, c3, c4, c5 = st.columns(5)

    with c1:
        st.metric("Total leads", total)
    with c2:
        st.metric("New", new_count)
    with c3:
        st.metric("Interested", interested_count)
    with c4:
        st.metric("Site visits", visits_count)
    with c5:
        st.metric("Closed", closed_count)

    st.divider()
    st.markdown("### Customer enquiries")

    filter_col, search_col = st.columns([1, 2])

    with filter_col:
        status_filter = st.selectbox(
            "Filter by status",
            ["All statuses"] + STATUSES,
        )

    with search_col:
        search_text = st.text_input(
            "Search customer",
            placeholder="Search name, phone, or location",
        )

    filtered = enquiries

    if status_filter != "All statuses":
        filtered = [
            e for e in filtered if e["status"] == status_filter
        ]

    if search_text.strip():
        term = search_text.strip().lower()
        filtered = [
            e for e in filtered
            if term in str(e["name"]).lower()
            or term in str(e["phone"]).lower()
            or term in str(e["location"]).lower()
        ]

    st.caption(f"Showing {len(filtered)} of {total} enquiries.")

    if filtered:
        table_rows = []

        for e in filtered:
            table_rows.append({
                "ID": e["id"],
                "Customer": e["name"],
                "Phone": e["phone"],
                "Property": e["property_type"],
                "Location": e["location"],
                "Budget": e["budget"],
                "Status": e["status"],
                "Follow-up": (
                    str(e["follow_up_date"])
                    if e["follow_up_date"] else "Not set"
                ),
                "Received": (
                    e["created_at"].strftime("%d %b %Y")
                    if e["created_at"] else ""
                ),
            })

        st.dataframe(
            table_rows,
            use_container_width=True,
            hide_index=True,
        )

        # Download filtered leads as CSV.
        csv_buffer = io.StringIO()
        writer = csv.DictWriter(
            csv_buffer,
            fieldnames=list(table_rows[0].keys()),
        )
        writer.writeheader()
        writer.writerows(table_rows)

        st.download_button(
            "Download enquiries as CSV",
            data=csv_buffer.getvalue(),
            file_name="estatemate_enquiries.csv",
            mime="text/csv",
        )

        st.divider()
        st.markdown("### Update a customer lead")

        lead_options = {
            f"#{e['id']} — {e['name']} ({e['phone']})": e
            for e in filtered
        }

        selected_label = st.selectbox(
            "Select customer",
            list(lead_options.keys()),
        )

        selected_lead = lead_options[selected_label]

        with st.form("update_lead_form"):
            new_status = st.selectbox(
                "Lead status",
                STATUSES,
                index=(
                    STATUSES.index(selected_lead["status"])
                    if selected_lead["status"] in STATUSES
                    else 0
                ),
            )

            no_follow_up = st.checkbox(
                "No follow-up date",
                value=selected_lead["follow_up_date"] is None,
            )

            follow_up = st.date_input(
                "Follow-up date",
                value=(
                    selected_lead["follow_up_date"]
                    or date.today()
                ),
                disabled=no_follow_up,
            )

            notes = st.text_area(
                "Admin notes",
                value=selected_lead["notes"] or "",
                placeholder="Add call details or customer requirements...",
            )

            save_changes = st.form_submit_button(
                "Save lead changes",
                use_container_width=True,
            )

        if save_changes:
            try:
                update_enquiry(
                    selected_lead["id"],
                    new_status,
                    None if no_follow_up else follow_up,
                    notes.strip(),
                )
                st.success("Customer lead updated successfully!")
                st.rerun()
            except Exception:
                logger.exception("Lead update failed.")
                st.error("Could not update this lead. Please try again.")

    else:
        st.info("No enquiries found for this filter.")

    st.stop()


# ---------------- PUBLIC BRAND HEADER ----------------

st.markdown("""
<div class="top-brand">
    <div class="brand-icon">⌂</div>
    <div>
        <div class="brand-name">EstateMate</div>
        <div class="brand-sub">FIND YOUR PLACE. FEEL AT HOME.</div>
    </div>
</div>
""", unsafe_allow_html=True)


# ---------------- HERO ----------------

st.markdown("""
<div class="hero">
    <div class="eyebrow">A better way to find your next home</div>
    <h1>Find a place<br>that feels like home.</h1>
    <p>
        Discover sample properties, share your requirements,
        and let our property assistant help you explore your options.
    </p>
    <div class="hero-pills">
        <span class="pill">🏡 Curated homes</span>
        <span class="pill">📍 Local discovery</span>
        <span class="pill">💬 Smart assistance</span>
    </div>
</div>
""", unsafe_allow_html=True)


# ---------------- OVERVIEW ----------------

m1, m2, m3 = st.columns(3)

with m1:
    st.markdown("""
    <div class="metric">
        <div class="section-kicker">Our collection</div>
        <div class="metric-number">05</div>
        <div class="metric-label">Sample properties</div>
    </div>
    """, unsafe_allow_html=True)

with m2:
    st.markdown("""
    <div class="metric">
        <div class="section-kicker">Explore locally</div>
        <div class="metric-number">02</div>
        <div class="metric-label">Vijayawada and Guntur</div>
    </div>
    """, unsafe_allow_html=True)

with m3:
    st.markdown("""
    <div class="metric">
        <div class="section-kicker">Get started</div>
        <div class="metric-number">01</div>
        <div class="metric-label">Tell us what you need</div>
    </div>
    """, unsafe_allow_html=True)


# ---------------- PROPERTY COLLECTION ----------------

st.write("")
st.markdown(
    '<div class="section-kicker">Explore the collection</div>'
    '<h2>Homes worth discovering</h2>'
    '<div class="section-note">Browse our sample properties and find a style that suits you.</div>',
    unsafe_allow_html=True,
)

f1, f2 = st.columns(2)

with f1:
    filter_location = st.selectbox(
        "Choose a location",
        ["All locations", "Vijayawada", "Guntur"],
    )

with f2:
    filter_type = st.selectbox(
        "Choose property type",
        ["All types", "1BHK", "2BHK", "3BHK", "Villa", "Plot"],
    )

visible = [
    p for p in PROPERTIES
    if (
        filter_location == "All locations"
        or p["location"] == filter_location
    )
    and (
        filter_type == "All types"
        or p["type"] == filter_type
    )
]

cards = st.columns(3)

for i, p in enumerate(visible):
    safe_name = html.escape(p["name"])
    safe_type = html.escape(p["type"])
    safe_location = html.escape(p["location"])
    safe_tag = html.escape(p["tag"])
    safe_description = html.escape(p["description"])
    safe_image = html.escape(p["image"], quote=True)

    with cards[i % 3]:
        st.markdown(f"""
        <div class="property">
            <img src="{safe_image}" alt="{safe_name}">
            <div class="property-content">
                <span class="property-tag">{safe_tag}</span>
                <h3>{safe_name}</h3>
                <div class="property-meta">
                    📍 {safe_location} &nbsp;·&nbsp; {safe_type}
                </div>
                <div class="property-price">₹{p['price']} lakhs</div>
                <div class="property-description">{safe_description}</div>
                <div class="demo-label">Fictional demo listing</div>
            </div>
        </div>
        """, unsafe_allow_html=True)

if not visible:
    st.info("No sample properties match your filters.")


# ---------------- ENQUIRY + ASSISTANT ----------------

st.divider()

left, right = st.columns([1, 1], gap="large")


# ---------------- ENQUIRY FORM ----------------

with left:
    st.markdown(
        '<div class="section-kicker">Your next move</div>'
        '<h2>Let us know what you need</h2>'
        '<div class="section-note">Share your preferences to explore matching sample properties.</div>',
        unsafe_allow_html=True,
    )

    with st.form("enquiry_form", clear_on_submit=False):
        name = st.text_input(
            "Your name",
            placeholder="Enter your full name",
        )

        phone = st.text_input(
            "Phone number",
            max_chars=10,
            placeholder="10-digit mobile number",
        )

        property_type = st.selectbox(
            "Property type",
            ["1BHK", "2BHK", "3BHK", "Villa", "Plot"],
        )

        location = st.text_input(
            "Preferred location",
            placeholder="e.g. Vijayawada",
        )

        budget = st.selectbox(
            "Your budget",
            [
                "Below ₹20 lakhs",
                "₹20–40 lakhs",
                "₹40–60 lakhs",
                "₹60 lakhs–₹1 crore",
                "Above ₹1 crore",
            ],
        )

        submitted = st.form_submit_button(
            "Submit my enquiry →",
            use_container_width=True,
        )

    if submitted:
        clean_name = name.strip()
        clean_phone = phone.strip()
        clean_location = location.strip()

        if not clean_name or not clean_phone or not clean_location:
            st.error("Please fill in all fields.")

        elif not clean_phone.isdigit() or len(clean_phone) != 10:
            st.error("Please enter a valid 10-digit phone number.")

        elif not DATABASE_URL:
            st.error(
                "Database is not configured. Please contact the administrator."
            )

        else:
            try:
                save_enquiry(
                    clean_name,
                    clean_phone,
                    property_type,
                    clean_location,
                    budget,
                )

                st.success(
                    "Thank you! Your enquiry was saved successfully."
                )

                limits = {
                    "Below ₹20 lakhs": (0, 20),
                    "₹20–40 lakhs": (20, 40),
                    "₹40–60 lakhs": (40, 60),
                    "₹60 lakhs–₹1 crore": (60, 100),
                    "Above ₹1 crore": (100, float("inf")),
                }

                low, high = limits[budget]

                matches = [
                    p for p in PROPERTIES
                    if p["type"] == property_type
                    and clean_location.lower() == p["location"].lower()
                    and low <= p["price"] < high
                ]

                st.markdown("#### Matching sample properties")

                if matches:
                    for p in matches:
                        st.write(
                            f"**{p['name']}** — {p['type']} · "
                            f"{p['location']} · ₹{p['price']} lakhs"
                        )
                else:
                    st.info(
                        "No sample property matches all your preferences. "
                        "Try changing your location or budget."
                    )

            except Exception:
                logger.exception("Saving enquiry failed.")
                st.error(
                    "We could not save your enquiry. "
                    "Please try again later."
                )


# ---------------- PROPERTY ASSISTANT ----------------

with right:
    st.markdown(
        '<div class="section-kicker">Smart property help</div>'
        '<h2>Ask EstateMate</h2>'
        '<div class="section-note">Tell us your preferred property type, location, or budget.</div>',
        unsafe_allow_html=True,
    )

    st.markdown("""
    <div class="panel">
        <strong>💬 Your property assistant</strong>
        <p class="meta">
            Try asking: 2BHK in Vijayawada under 40 lakhs.
        </p>
        <small>Fictional demo listings only.</small>
    </div>
    """, unsafe_allow_html=True)

    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []

    for index, message in enumerate(st.session_state.chat_history):
        with st.chat_message(message["role"]):
            st.write(message["content"])

            if message["role"] == "assistant":
                spoken_text = json.dumps(
                    message["content"],
                    ensure_ascii=False,
                )

                voice_locale = (
                    "te-IN"
                    if any(
                        "\u0c00" <= ch <= "\u0c7f"
                        for ch in message["content"]
                    )
                    else "en-IN"
                )

                voice_html = f"""
                <div>
                    <button id="speak-{index}"
                    style="background:#176b52;color:white;border:0;
                    border-radius:10px;padding:9px 13px;cursor:pointer">
                    🔊 Read answer aloud</button>

                    <button id="stop-{index}"
                    style="background:#eaf4ed;color:#18352d;border:0;
                    border-radius:10px;padding:9px 13px;cursor:pointer">
                    ⏹ Stop</button>

                    <span id="status-{index}"></span>
                </div>
                <script>
                const answerText = {spoken_text};
                const lang = "{voice_locale}";

                document.getElementById("speak-{index}").onclick = () => {{
                    if (!("speechSynthesis" in window)) return;

                    window.speechSynthesis.cancel();

                    const utterance = new SpeechSynthesisUtterance(answerText);
                    utterance.lang = lang;
                    utterance.rate = 0.9;
                    utterance.onstart = () =>
                        document.getElementById("status-{index}").textContent = "Speaking...";

                    utterance.onend = () =>
                        document.getElementById("status-{index}").textContent = "";

                    window.speechSynthesis.speak(utterance);
                }};

                document.getElementById("stop-{index}").onclick = () => {{
                    window.speechSynthesis.cancel();
                    document.getElementById("status-{index}").textContent = "";
                }};
                </script>
                """

                components.html(voice_html, height=55)

    voice_language = st.selectbox(
        "Voice language / మాట్లాడే భాష",
        ["English", "Telugu (తెలుగు)"],
    )

    speech_lang = (
        "te-IN" if voice_language.startswith("Telugu") else "en-IN"
    )

    st.caption(
        "🎤 Click Start speaking, allow microphone access, speak, then stop."
    )

    transcript = None

    try:
        transcript = speech_to_text(
            language=speech_lang,
            start_prompt="🎤 Start speaking",
            stop_prompt="⏹️ Stop recording",
            just_once=True,
            use_container_width=True,
            key=f"estate_mate_stt_{speech_lang}",
        )

    except Exception:
        st.warning(
            "Voice input unavailable. Please use Chrome or type your question."
        )

    if isinstance(transcript, str) and transcript.strip():
        st.session_state["voice_transcript"] = transcript.strip()

    with st.form("property_chat_form", clear_on_submit=True):
        question = st.text_input(
            "Ask your property question",
            value=st.session_state.pop("voice_transcript", ""),
            placeholder="e.g. 2BHK in Vijayawada under 40 lakhs",
        )

        send_question = st.form_submit_button(
            "Ask EstateMate →",
            use_container_width=True,
        )

    if send_question and question.strip():
        question = question.strip()

        st.session_state.chat_history.append(
            {"role": "user", "content": question}
        )

        reply = answer_property_question(question)

        st.session_state.chat_history.append(
            {"role": "assistant", "content": reply}
        )
        st.rerun()

    elif send_question:
        st.warning("Please type a question first.")


# ---------------- FOOTER ----------------

st.divider()

st.markdown("""
<div class="footer">
    <strong>ESTATEMATE</strong><br>
    A smarter way to explore property possibilities.<br>
    All property listings and prices are fictional demo examples.
    Enquiries are saved to the configured database;
    they are not automatically sent to a real estate agent.
</div>
""", unsafe_allow_html=True)
