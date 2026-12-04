
import os
import re
import csv
import io
import hmac
import logging
from datetime import datetime, date

import streamlit as st

try:
    import psycopg
    from psycopg.rows import dict_row
except Exception:
    psycopg = None
    dict_row = None

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("estatemate")

st.set_page_config(
    page_title="EstateMate | Find Your Dream Home",
    page_icon="🏡",
    layout="wide",
    initial_sidebar_state="collapsed",
)

DATABASE_URL = (os.getenv("DATABASE_URL") or "").strip()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")

PROPERTIES = [
    {"id": 1, "name": "Green Homes", "type": "2BHK", "location": "Vijayawada", "price": 30, "description": "Comfortable family apartments with practical layouts.", "tag": "POPULAR CHOICE", "emoji": "🏢"},
    {"id": 2, "name": "City Plot", "type": "Plot", "location": "Vijayawada", "price": 18, "description": "A sample residential plot for your future home.", "tag": "BUDGET PICK", "emoji": "🌳"},
    {"id": 3, "name": "Sunrise Residency", "type": "3BHK", "location": "Vijayawada", "price": 45, "description": "Spacious sample home for growing families.", "tag": "SPACIOUS", "emoji": "🏙️"},
    {"id": 4, "name": "Budget Homes", "type": "1BHK", "location": "Vijayawada", "price": 15, "description": "A compact and budget-friendly sample apartment.", "tag": "VALUE HOME", "emoji": "🏠"},
    {"id": 5, "name": "Happy Villas", "type": "Villa", "location": "Guntur", "price": 55, "description": "A sample villa with extra space and privacy.", "tag": "PREMIUM", "emoji": "🏡"},
]

if "enquiries_local" not in st.session_state:
    st.session_state.enquiries_local = []
if "admin_logged_in" not in st.session_state:
    st.session_state.admin_logged_in = False
if "assistant_answer" not in st.session_state:
    st.session_state.assistant_answer = ""

def db_ready():
    return bool(DATABASE_URL and psycopg)

def db_connect():
    if not db_ready():
        raise RuntimeError("DATABASE_URL is not configured.")
    # A malformed Render secret should never prevent the public website from rendering.
    return psycopg.connect(DATABASE_URL, connect_timeout=8, row_factory=dict_row)

def init_db():
    if not db_ready():
        return False
    try:
        with db_connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS enquiries (
                    id BIGSERIAL PRIMARY KEY,
                    name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    property_type TEXT,
                    location TEXT,
                    budget TEXT,
                    created_at TIMESTAMPTZ DEFAULT NOW(),
                    status TEXT DEFAULT 'New',
                    follow_up_date DATE,
                    notes TEXT
                )
            """)
            conn.commit()
        return True
    except Exception:
        logger.exception("Database initialisation failed; website will continue in demo mode.")
        return False

DB_AVAILABLE = init_db()

def save_enquiry(data):
    if DB_AVAILABLE:
        try:
            with db_connect() as conn:
                conn.execute(
                    """INSERT INTO enquiries
                    (name, phone, property_type, location, budget, status)
                    VALUES (%s, %s, %s, %s, %s, 'New')""",
                    (data["name"], data["phone"], data["property_type"], data["location"], data["budget"]),
                )
                conn.commit()
            return "saved"
        except Exception:
            logger.exception("Could not save enquiry to database.")
    st.session_state.enquiries_local.append({
        **data, "id": len(st.session_state.enquiries_local) + 1,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": "New", "follow_up_date": "", "notes": "",
    })
    return "local"

def get_enquiries():
    if DB_AVAILABLE:
        with db_connect() as conn:
            rows = conn.execute(
                """SELECT id, name, phone, property_type, location, budget,
                created_at, status, follow_up_date, notes
                FROM enquiries ORDER BY created_at DESC"""
            ).fetchall()
        return [dict(r) for r in rows], "database"
    return list(reversed(st.session_state.enquiries_local)), "this browser session only"

def update_enquiry(enquiry_id, status, follow_up, notes):
    if DB_AVAILABLE:
        try:
            with db_connect() as conn:
                conn.execute(
                    "UPDATE enquiries SET status=%s, follow_up_date=%s, notes=%s WHERE id=%s",
                    (status, follow_up or None, notes, enquiry_id),
                )
                conn.commit()
            return True
        except Exception:
            logger.exception("Could not update enquiry.")
    for row in st.session_state.enquiries_local:
        if row["id"] == enquiry_id:
            row.update(status=status, follow_up_date=follow_up, notes=notes)
            return True
    return False

def normalise_question(q):
    return re.sub(r"\s+", " ", (q or "").lower().strip())

def detect_property_type(q):
    if re.search(r"\b(1\s*bhk|one\s*bhk|1\s*bedroom)\b", q): return "1BHK"
    if re.search(r"\b(2\s*bhk|two\s*bhk|2\s*bedroom)\b", q): return "2BHK"
    if re.search(r"\b(3\s*bhk|three\s*bhk|3\s*bedroom)\b", q): return "3BHK"
    if "villa" in q: return "Villa"
    if "plot" in q or "land" in q: return "Plot"
    if "flat" in q or "apartment" in q: return None
    return None

def detect_location(q):
    if "vijayawada" in q or "vja" in q: return "Vijayawada", None
    if "guntur" in q: return "Guntur", None
    known = ("vijayawada", "guntur")
    match = re.search(r"\bin\s+([a-z][a-z ]{1,30})", q)
    if match:
        place = match.group(1).strip()
        if not any(k in place for k in known) and not any(x in place for x in ("under", "below", "within", "around", "for")):
            return None, place.title()
    return None, None

def detect_max_budget(q):
    patterns = [
        r"(?:under|below|within|less than|upto|up to)\s*(?:₹\s*)?(\d+(?:\.\d+)?)\s*(?:lakhs?|lakh|l)?",
        r"(\d+(?:\.\d+)?)\s*(?:lakhs?|lakh)\s*(?:budget|max|maximum)",
    ]
    for pattern in patterns:
        m = re.search(pattern, q)
        if m: return float(m.group(1))
    return None

def answer_property_question(question):
    q = normalise_question(question)
    requested_type = detect_property_type(q)
    requested_location, unknown_location = detect_location(q)
    max_price = detect_max_budget(q)

    if unknown_location:
        return f"Our demo currently covers Vijayawada and Guntur. We don't have sample listings in {unknown_location} yet."
    if re.search(r"\bbhk\b", q) and requested_type is None:
        return "Did you mean 1BHK, 2BHK, or 3BHK?"

    matches = []
    for p in PROPERTIES:
        if requested_type and p["type"] != requested_type: continue
        if requested_location and p["location"] != requested_location: continue
        if max_price is not None and p["price"] > max_price: continue
        score, reasons = 0, []
        if requested_type and p["type"] == requested_type:
            score += 40; reasons.append("Property type matches")
        if requested_location and p["location"] == requested_location:
            score += 30; reasons.append("Location matches")
        if max_price is not None and p["price"] <= max_price:
            score += 30; reasons.append("Within your budget")
        matches.append({"property": p, "score": score, "reasons": reasons})

    if not matches and not any([requested_type, requested_location, max_price]):
        return "Tell me your property type, location, or budget. Example: 2BHK in Vijayawada under 40 lakhs."
    matches.sort(key=lambda x: (x["score"], -x["property"]["price"]), reverse=True)
    if not matches:
        return "I couldn't find a sample property matching all those requirements. Try changing the budget, type, or location."
    output = ["Here are your ranked property matches:"]
    for i, item in enumerate(matches, 1):
        p = item["property"]
        why = ", ".join(item["reasons"]) or "Available sample listing"
        label = "BEST MATCH" if i == 1 else "ALSO MATCHES"
        output.append(f"{i}. {p['name']} — {label}\n{p['type']} | {p['location']} | ₹{p['price']} lakhs\nWhy it matches: {why}")
    output.append("These are fictional demo listings, not verified properties.")
    return "\n\n".join(output)

# ---------- STYLE ----------
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&family=Playfair+Display:wght@600;700&display=swap');
:root { --ink:#18352d; --green:#1f5946; --mint:#eaf3ec; --cream:#faf8f1; --gold:#c59b55; }
.stApp { background:var(--cream); color:var(--ink); font-family:'DM Sans',sans-serif; }
[data-testid="stHeader"] { background:rgba(250,248,241,.96); }
.block-container { max-width:1180px; padding-top:1.4rem; padding-bottom:3rem; }
h1,h2,h3 { color:var(--ink)!important; }
p, label, span, div { }
.stMarkdown, .stText, [data-testid="stWidgetLabel"] { color:var(--ink); }
.stApp input, .stApp textarea, [data-baseweb="input"] input, [data-baseweb="textarea"] textarea {
 color:#18352d!important; -webkit-text-fill-color:#18352d!important; background:#fff!important;
 border:1px solid #cbd9ce!important; border-radius:10px!important;
}
[data-baseweb="select"] > div { background:#fff!important; border:1px solid #cbd9ce!important; }
[data-baseweb="select"] *, [role="option"], [role="listbox"], [data-baseweb="menu"] * {
 color:#18352d!important; -webkit-text-fill-color:#18352d!important;
}
[data-baseweb="popover"], [data-baseweb="menu"], [role="listbox"] { background:#fff!important; }
[data-testid="stWidgetLabel"] p, label { color:#18352d!important; }
.stButton > button, .stFormSubmitButton > button {
 background:#1f5946!important; color:white!important; border:0!important; border-radius:10px!important;
 padding:.62rem 1.1rem!important; font-weight:700!important;
}
.stButton > button:hover, .stFormSubmitButton > button:hover { background:#164333!important; color:white!important; }
.hero {
 background:linear-gradient(115deg,#173f34,#28634e); border-radius:24px; padding:42px 42px;
 color:#fff; margin:10px 0 28px 0;
}
.hero h1 { color:#fff!important; font-family:'Playfair Display',serif; font-size:clamp(2.1rem,5vw,3.5rem); line-height:1.08; margin:.4rem 0 1rem; }
.hero p { color:#e8f1eb!important; font-size:1.05rem; max-width:680px; }
.eyebrow { color:#d8bd88; font-size:.78rem; letter-spacing:.18em; font-weight:800; }
.brand { font-weight:800; color:#1f5946; font-size:1.35rem; letter-spacing:.02em; }
.brand small { display:block; color:#71857a; font-size:.68rem; letter-spacing:.16em; }
.property-card { background:#fff; border:1px solid #e2e9e1; border-radius:18px; padding:20px; min-height:225px; box-shadow:0 7px 24px rgba(24,53,45,.05); margin-bottom:12px; }
.property-emoji { font-size:2rem; background:#edf5ee; width:58px; height:58px; display:flex; align-items:center; justify-content:center; border-radius:15px; }
.tag { color:#8a6a35; font-size:.68rem; font-weight:800; letter-spacing:.12em; margin-top:12px; }
.price { color:#1f5946; font-size:1.35rem; font-weight:800; }
.muted { color:#718078; font-size:.9rem; }
.section-kicker { color:#9b7b48; font-size:.75rem; font-weight:800; letter-spacing:.15em; }
hr { border-color:#e4e9e1!important; }
</style>
""", unsafe_allow_html=True)

# ---------- HEADER ----------
h1, h2 = st.columns([3, 1])
with h1:
    st.markdown('<div class="brand">⌂ EstateMate<small>FIND YOUR PLACE. FEEL AT HOME.</small></div>', unsafe_allow_html=True)
with h2:
    page = st.radio("Navigation", ["Find a Home", "Admin Dashboard"], horizontal=True, label_visibility="collapsed")

if page == "Find a Home":
    st.markdown("""
    <div class="hero">
      <div class="eyebrow">A SIMPLER WAY TO FIND YOUR NEXT PLACE</div>
      <h1>Find a place<br>that feels like home.</h1>
      <p>Explore sample listings, share your requirements, and ask our property assistant to find a match.</p>
    </div>
    """, unsafe_allow_html=True)

    m1, m2, m3 = st.columns(3)
    m1.metric("🏡 Homes", "05", "Sample properties")
    m2.metric("📍 Locations", "02", "Vijayawada and Guntur")
    m3.metric("💬 Quick enquiries", "01", "Tell us what you need")

    st.markdown("### Explore the collection")
    f1, f2 = st.columns(2)
    with f1:
        location_filter = st.selectbox("Filter by location", ["All locations", "Vijayawada", "Guntur"])
    with f2:
        type_filter = st.selectbox("Property type", ["All types", "1BHK", "2BHK", "3BHK", "Villa", "Plot"])
    shown = [p for p in PROPERTIES if (location_filter == "All locations" or p["location"] == location_filter) and (type_filter == "All types" or p["type"] == type_filter)]
    cols = st.columns(3)
    for i, p in enumerate(shown):
        with cols[i % 3]:
            st.markdown(f"""
            <div class="property-card">
              <div class="property-emoji">{p['emoji']}</div>
              <div class="tag">{p['tag']}</div>
              <h3 style="margin:.35rem 0">{p['name']}</h3>
              <div class="muted">{p['type']} · {p['location']}</div>
              <div class="price">₹{p['price']} lakhs</div>
              <div class="muted">{p['description']}</div>
            </div>
            """, unsafe_allow_html=True)
    if not shown:
        st.info("No sample listings in this filter. Try another option.")

    st.divider()
    left, right = st.columns([1, 1], gap="large")
    with left:
        st.markdown('<div class="section-kicker">START YOUR SEARCH</div>', unsafe_allow_html=True)
        st.subheader("Tell us what you're looking for")
        with st.form("enquiry_form", clear_on_submit=True):
            name = st.text_input("Your name")
            phone = st.text_input("Phone number")
            req_type = st.selectbox("Property type", ["2BHK", "1BHK", "3BHK", "Villa", "Plot", "Not sure"])
            req_location = st.selectbox("Preferred location", ["Vijayawada", "Guntur", "Either"])
            budget = st.selectbox("Your budget", ["Below ₹20 lakhs", "₹20–40 lakhs", "₹40–60 lakhs", "Above ₹60 lakhs", "Flexible"])
            submitted = st.form_submit_button("Submit enquiry", use_container_width=True)
            if submitted:
                digits = re.sub(r"\D", "", phone)
                if not name.strip() or len(digits) < 10:
                    st.error("Please enter your name and a valid 10-digit phone number.")
                else:
                    result = save_enquiry({"name": name.strip(), "phone": digits, "property_type": req_type, "location": req_location, "budget": budget})
                    if result == "saved":
                        st.success("Thank you! Your enquiry has been saved.")
                    else:
                        st.success("Thank you! Your enquiry is recorded for this browser session.")
                        st.caption("Database connection is not available yet; this temporary record may not persist after the app restarts.")
    with right:
        st.markdown('<div class="section-kicker">PROPERTY ASSISTANT</div>', unsafe_allow_html=True)
        st.subheader("Find a matching property")
        st.caption("Try: 2BHK in Vijayawada under 40 lakhs")
        question = st.text_area("Describe your requirements", placeholder="I need a 2BHK in Vijayawada under 40 lakhs", height=110, label_visibility="collapsed")
        if st.button("Find my matches", use_container_width=True):
            st.session_state.assistant_answer = answer_property_question(question)
        if st.session_state.assistant_answer:
            st.info(st.session_state.assistant_answer)

    st.divider()
    st.caption("EstateMate demo · Sample listings and prices are fictional and are not verified offers. Enquiries are not automatically sent to a property agent.")

else:
    st.markdown('<div class="section-kicker">PRIVATE WORKSPACE</div>', unsafe_allow_html=True)
    st.title("Admin Dashboard")
    if not ADMIN_PASSWORD:
        st.warning("Admin login is not active. Add ADMIN_PASSWORD in Render → Environment to enable it.")
    elif not st.session_state.admin_logged_in:
        with st.form("admin_login"):
            password = st.text_input("Enter admin password", type="password")
            login = st.form_submit_button("Login", use_container_width=True)
            if login:
                if hmac.compare_digest(password, ADMIN_PASSWORD):
                    st.session_state.admin_logged_in = True
                    st.rerun()
                else:
                    st.error("Incorrect password.")
    else:
        top1, top2 = st.columns([4, 1])
        with top1:
            st.success("You are logged in as administrator.")
        with top2:
            if st.button("Log out"):
                st.session_state.admin_logged_in = False
                st.rerun()
        try:
            rows, source = get_enquiries()
            st.caption(f"Enquiry source: {source}")
            a, b, c = st.columns(3)
            a.metric("Total enquiries", len(rows))
            b.metric("New enquiries", sum(1 for x in rows if x.get("status", "New") == "New"))
            c.metric("Locations", len(set(x.get("location", "") for x in rows)))
            if rows:
                search = st.text_input("Search enquiries", placeholder="Search name, phone, location")
                filtered = [r for r in rows if search.lower() in " ".join(str(r.get(k, "")) for k in ("name", "phone", "location", "property_type")).lower()]
                for row in filtered:
                    with st.expander(f"#{row.get('id')} · {row.get('name')} · {row.get('phone')}"):
                        st.write(f"**Requirement:** {row.get('property_type')} · {row.get('location')} · {row.get('budget')}")
                        st.write(f"**Created:** {row.get('created_at', '')}")
                        current_status = row.get("status") or "New"
                        status = st.selectbox("Lead status", ["New", "Contacted", "Interested", "Site Visit", "Closed"], index=["New", "Contacted", "Interested", "Site Visit", "Closed"].index(current_status) if current_status in ["New", "Contacted", "Interested", "Site Visit", "Closed"] else 0, key=f"status_{row.get('id')}")
                        follow = st.text_input("Follow-up date (YYYY-MM-DD)", value=str(row.get("follow_up_date") or "")[:10], key=f"follow_{row.get('id')}")
                        notes = st.text_area("Notes", value=row.get("notes") or "", key=f"notes_{row.get('id')}")
                        if st.button("Save update", key=f"save_{row.get('id')}"):
                            update_enquiry(row["id"], status, follow, notes)
                            st.success("Update saved.")
                output = io.StringIO()
                writer = csv.DictWriter(output, fieldnames=["id", "name", "phone", "property_type", "location", "budget", "created_at", "status", "follow_up_date", "notes"], extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)
                st.download_button("Download enquiries CSV", output.getvalue(), "estatemate_enquiries.csv", "text/csv")
            else:
                st.info("No enquiries yet. Submit a test enquiry from the Find a Home page.")
        except Exception:
            logger.exception("Could not load admin enquiries.")
            st.error("Enquiries could not be loaded. The public website is still available; check DATABASE_URL in Render Environment.")
