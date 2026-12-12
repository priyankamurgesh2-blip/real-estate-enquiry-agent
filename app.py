
import os
import re
import csv
import io
import hmac
import json
import html
import logging
from datetime import date, datetime

import streamlit as st
import streamlit.components.v1 as components

try:
    import psycopg
    from psycopg.rows import dict_row
except Exception:
    psycopg = None
    dict_row = None

try:
    from streamlit_mic_recorder import speech_to_text
except Exception:
    speech_to_text = None


# ============================================================
# ESTATEMATE — Real Estate Enquiry Assistant
# ============================================================

st.set_page_config(
    page_title="EstateMate | Find Your Dream Home",
    st.set_page_config(
    page_title="EstateMate | Find Your Dream Home",
    page_icon="🏡",
    layout="wide",
    initial_sidebar_state="collapsed",
)
    logging.basicConfig(level=logging.INFO)
DATABASE_URL = (os.getenv("DATABASE_URL") or "").strip()
ADMIN_PASSWORD = (os.getenv("ADMIN_PASSWORD") or "").strip()
    layout="wide",
    initial_sidebar_state="collapsed",
)

logging.basicConfig(level=logging.INFO)
DATABASE_URL = (os.getenv("DATABASE_URL") or "").strip()
ADMIN_PASSWORD = (os.getenv("ADMIN_PASSWORD") or "").strip()

PROPERTIES = [
    {
        "id": "GH01",
        "name": "Green Homes",
        "type": "2BHK",
        "location": "Vijayawada",
        "price": 30,
        "tag": "POPULAR CHOICE",
        "description": "Thoughtfully planned family apartments with bright spaces and practical layouts.",
        "details": "2 Bedrooms · 2 Bathrooms · Family-friendly layout",
        "image": "https://images.unsplash.com/photo-1600607687939-ce8a6c25118c?w=1000&q=85",
    },
    {
        "id": "CP02",
        "name": "City Plot",
        "type": "Plot",
        "location": "Vijayawada",
        "price": 18,
        "tag": "BUDGET PICK",
        "description": "A sample residential plot for planning your future home.",
        "details": "Residential plot · Sample listing",
        "image": "https://images.unsplash.com/photo-1500382017468-9049fed747ef?w=1000&q=85",
    },
    {
        "id": "SR03",
        "name": "Sunrise Residency",
        "type": "3BHK",
        "location": "Vijayawada",
        "price": 45,
        "tag": "SPACIOUS LIVING",
        "description": "A spacious sample home designed for growing families.",
        "details": "3 Bedrooms · 2 Bathrooms · Spacious living",
        "image": "https://images.unsplash.com/photo-1600607687920-4e2a09cf159d?w=1000&q=85",
    },
    {
        "id": "BH04",
        "name": "Budget Homes",
        "type": "1BHK",
        "location": "Vijayawada",
        "price": 15,
        "tag": "VALUE HOME",
        "description": "A compact and budget-friendly sample apartment.",
        "details": "1 Bedroom · Smart compact layout",
        "image": "https://images.unsplash.com/photo-1600566753086-00f18fb6b3ea?w=1000&q=85",
    },
    {
        "id": "HV05",
        "name": "Happy Villas",
        "type": "Villa",
        "location": "Guntur",
        "price": 55,
        "tag": "PREMIUM",
        "description": "A sample villa with extra space, comfort and privacy.",
        "details": "Independent villa · Spacious family living",
        "image": "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?w=1000&q=85",
    },
]

# -------------------- SESSION STATE --------------------

defaults = {
    "page": "Find a Home",
    "enquiries_local": [],
    "chat_history": [],
    "admin_logged_in": False,
    "last_assistant_answer": "",
    "voice_language": "en-IN",
    "voice_widget_cycle": 0,
}
for key, value in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value


# -------------------- DATABASE --------------------

DB_ERROR = ""


def db_connect():
    """Connect only to the persistent PostgreSQL database; never fake persistence."""
    if not DATABASE_URL:
        return None
    if psycopg is None:
        return None
    try:
        return psycopg.connect(
            DATABASE_URL,
            connect_timeout=8,
            sslmode="require",
            row_factory=dict_row,
        )
    except Exception as exc:
        logging.warning("Database connection unavailable: %s", exc)
        return None


def init_db():
    global DB_ERROR
    if not DATABASE_URL:
        DB_ERROR = "DATABASE_URL is missing in Render Environment."
        return False
    if psycopg is None:
        DB_ERROR = "psycopg is not installed. Check requirements.txt and redeploy."
        return False

    conn = db_connect()
    if conn is None:
        DB_ERROR = "Could not connect to PostgreSQL. Check DATABASE_URL and Render logs."
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS enquiries (
                        id BIGSERIAL PRIMARY KEY,
                        name TEXT,
                        phone TEXT,
                        property_type TEXT,
                        location TEXT,
                        budget TEXT,
                        message TEXT DEFAULT '',
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        status TEXT DEFAULT 'New',
                        follow_up_date DATE,
                        notes TEXT DEFAULT ''
                    )
                """)
                # Safely add columns if an older enquiries table already exists.
                cur.execute("ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS id BIGSERIAL")
                cur.execute("ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS name TEXT")
                cur.execute("ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS phone TEXT")
                cur.execute("ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS property_type TEXT")
                cur.execute("ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS location TEXT")
                cur.execute("ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS budget TEXT")
                cur.execute("ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS message TEXT DEFAULT ''")
                cur.execute("ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP")
                cur.execute("ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'New'")
                cur.execute("ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS follow_up_date DATE")
                cur.execute("ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS notes TEXT DEFAULT ''")
        DB_ERROR = ""
        return True
    except Exception as exc:
        DB_ERROR = f"Database setup failed: {exc}"
        logging.exception("Database setup issue")
        return False
    finally:
        conn.close()


DB_READY = init_db()


def save_enquiry(data):
    """Save enquiries permanently. Return False rather than session-only storage."""
    conn = db_connect()
    if conn is None:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO enquiries
                    (name, phone, property_type, location, budget, message)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (
                    data["name"], data["phone"], data["property_type"],
                    data["location"], data["budget"], data.get("message", "")
                ))
        return True
    except Exception as exc:
        logging.exception("Could not save enquiry to database")
        return False
    finally:
        conn.close()


def get_enquiries():
    conn = db_connect()
    if conn is None:
        return [], "database unavailable"
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM enquiries ORDER BY created_at DESC, id DESC")
            return list(cur.fetchall()), "Neon PostgreSQL"
    except Exception as exc:
        logging.exception("Could not read enquiries from database")
        return [], "database read failed"
    finally:
        conn.close()


def update_enquiry(enquiry_id, status, follow_up_date, notes):
    conn = db_connect()
    if conn is None:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE enquiries
                    SET status=%s, follow_up_date=%s, notes=%s
                    WHERE id=%s
                """, (status, follow_up_date or None, notes, int(enquiry_id)))
                return cur.rowcount > 0
    except Exception as exc:
        logging.exception("Could not update enquiry")
        return False
    finally:
        conn.close()


# -------------------- PROPERTY MATCHING --------------------

def parse_budget(text):
    q = text.lower().replace(",", "")
    patterns = [
        r"(?:under|below|less than|within|upto|up to)\s*₹?\s*(\d+(?:\.\d+)?)\s*(crores?|cr|lakhs?|l)?",
        r"₹\s*(\d+(?:\.\d+)?)\s*(crores?|cr|lakhs?|l)?",
        r"(\d+(?:\.\d+)?)\s*(crores?|cr|lakhs?|l)",
    ]
    for pattern in patterns:
        match = re.search(pattern, q)
        if match:
            amount = float(match.group(1))
            unit = (match.group(2) or "lakhs").lower()
            if unit.startswith("cr"):
                amount *= 100
            return amount
    telugu_q = q.replace(" ", "")
    if any(x in telugu_q for x in ["ఫార్టీలాక్స్", "ఫోర్టీలాక్స్", "నలభైలక్షలు", "నలభైలాక్స్"]):
        return 40
    if any(x in telugu_q for x in ["థర్టీలాక్స్", "ముప్పైలక్షలు"]):
        return 30
    if any(x in telugu_q for x in ["ఫిఫ్టీలాక్స్", "యాభైలక్షలు"]):
        return 50
    return None


def parse_type(text):
    q = text.lower().replace(" ", "")
    for typ in ["1bhk", "2bhk", "3bhk", "villa", "plot"]:
        if typ in q:
            return typ.upper()
    if "one bedroom" in text.lower():
        return "1BHK"
    if "two bedroom" in text.lower():
        return "2BHK"
    if "three bedroom" in text.lower():
        return "3BHK"
    telugu = text.lower().replace(" ", "")
    if any(x in telugu for x in ["రెండుబిహెచ్కె", "టూబిహెచ్కె", "2బిహెచ్కె", "ఫోటోబిహెచ్కె"]):
        return "2BHK"
    if any(x in telugu for x in ["మూడుబిహెచ్కె", "త్రీబిహెచ్కె", "3బిహెచ్కె"]):
        return "3BHK"
    if any(x in telugu for x in ["ఒకటిబిహెచ్కె", "వన్బిహెచ్కె", "1బిహెచ్కె"]):
        return "1BHK"
    return None


def parse_location(text):
    q = text.lower()
    if "vijayawada" in q or "bezawada" in q:
        return "Vijayawada"
    if "guntur" in q or "గుంటూరు" in q:
        return "Guntur"
    if "విజయవాడ" in q:
        return "Vijayawada"
    return None


def answer_property_question(question):
    q = question.strip()
    if not q:
        return "Tell me what you need — for example, 2BHK in Vijayawada under 40 lakhs."

    typ = parse_type(q)
    location = parse_location(q)
    budget = parse_budget(q)

    # Recognise Telugu transliteration prompts as well as English.
    if not any([typ, location, budget]):
        return (
            "I can help you explore our sample homes. Try asking: "
            "'2BHK in Vijayawada under 40 lakhs' or "
            "'Villa in Guntur under 60 lakhs'."
        )

    matches = []
    for prop in PROPERTIES:
        if typ and prop["type"].lower() != typ.lower():
            continue
        if location and prop["location"].lower() != location.lower():
            continue
        if budget is not None and prop["price"] > budget:
            continue
        matches.append(prop)

    if not matches:
        return (
            "I couldn't find an exact match in the current sample listings. "
            "Try increasing your budget or changing the property type or location. "
            "You can also submit an enquiry so the team can follow up."
        )

    lines = ["I found these matching sample properties for you:"]
    for p in matches[:4]:
        lines.append(
            f"• {p['name']} — {p['type']} in {p['location']} — ₹{p['price']} lakhs"
        )
    lines.append("These are demonstration listings; please confirm real availability and pricing.")
    return "\n".join(lines)


# -------------------- SPEECH OUTPUT --------------------

def speak_text(text, language="en-IN"):
    safe_text = json.dumps(text)
    safe_language = json.dumps(language)
    components.html(
        f"""
        <div style="font-family:Arial,sans-serif;color:#43245f;font-size:13px;">
          <button id="speakBtn" style="background:#654080;color:white;border:0;border-radius:22px;padding:10px 18px;cursor:pointer;font-weight:600;">🔊 Listen to answer</button>
          <button id="stopBtn" style="background:#eee8f3;color:#43245f;border:0;border-radius:22px;padding:10px 18px;margin-left:8px;cursor:pointer;font-weight:600;">■ Stop</button>
        </div>
        <script>
          const answer = {safe_text};
          document.getElementById("speakBtn").onclick = () => {{
            window.speechSynthesis.cancel();
            const utterance = new SpeechSynthesisUtterance(answer);
            utterance.lang = {safe_language};
            utterance.rate = 0.94;
            window.speechSynthesis.speak(utterance);
          }};
          document.getElementById("stopBtn").onclick = () => window.speechSynthesis.cancel();
        </script>
        """,
        height=58,
    )


# -------------------- DESIGN --------------------

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Manrope:wght@500;600;700;800&display=swap');
:root { --forest:#43245f; --forest2:#654080; --cream:#f7f3fa; --gold:#c9a96e; --ink:#342541; }
html, body, [class*="css"] { font-family:'Inter',sans-serif; }
.stApp { background:var(--cream); color:var(--ink); }
.block-container { max-width:1200px; padding-top:1.2rem; padding-bottom:4rem; }
header[data-testid="stHeader"] { background:transparent; }
#MainMenu, footer { visibility:hidden; }
h1,h2,h3 { color:var(--ink); letter-spacing:-.5px; font-family:'Manrope','Inter',sans-serif; }
.brand { font-family:'Manrope',sans-serif; font-size:1.5rem; font-weight:800; letter-spacing:-1px; color:var(--forest); }
.brand small { display:block; font-size:.62rem; letter-spacing:2.5px; color:#9b7b51; margin-top:3px; }
.eyebrow { color:#98734d; font-size:.7rem; font-weight:800; letter-spacing:2.2px; text-transform:uppercase; }
.hero { background:linear-gradient(115deg,rgba(45,25,67,.97),rgba(101,64,128,.91)),url('https://images.unsplash.com/photo-1600607687939-ce8a6c25118c?w=1800&q=85') center/cover; border-radius:26px; padding:4.2rem 3.5rem; color:white; min-height:330px; box-shadow:0 18px 45px rgba(67,36,95,.15); }
.hero h1 { font-family:'Manrope',sans-serif; color:white; font-size:clamp(2.7rem,5vw,4.4rem); line-height:1.06; max-width:720px; margin:.9rem 0 1rem; }
.hero p { color:#f1eaf6; font-size:1.04rem; max-width:650px; }
.metric { background:white; border:1px solid #e9e0ef; padding:1.15rem 1.3rem; border-radius:17px; box-shadow:0 8px 24px rgba(67,36,95,.05); }
.metric strong { display:block; font-size:1.8rem; color:var(--forest); }
.metric span { color:#81758b; font-size:.82rem; }
.property-card { background:white; border:1px solid #e9e0ef; border-radius:19px; overflow:hidden; height:100%; box-shadow:0 10px 28px rgba(67,36,95,.06); }
.property-card img { width:100%; height:190px; object-fit:cover; display:block; }
.property-body { padding:1.2rem 1.25rem 1.35rem; }
.property-tag { font-size:.63rem; font-weight:800; letter-spacing:1.6px; color:#a17b4d; }
.property-body h3 { margin:.55rem 0 .3rem; font-size:1.25rem; }
.property-meta { color:#81758b; font-size:.85rem; }
.price { color:var(--forest); font-size:1.25rem; font-weight:800; margin:.6rem 0; }
.soft-panel { background:white; border:1px solid #e9e0ef; border-radius:20px; padding:1.5rem; box-shadow:0 10px 30px rgba(67,36,95,.04); }
.chat-user { background:#eee6f4; border-radius:16px 16px 4px 16px; padding:12px 15px; margin:9px 0 9px 12%; color:#342541; }
.chat-assistant { background:#fff; border:1px solid #e9e0ef; border-radius:16px 16px 16px 4px; padding:13px 15px; margin:9px 12% 9px 0; color:#342541; }
div.stButton > button, div[data-testid="stFormSubmitButton"] button { background:var(--forest2); color:white; border:0; border-radius:12px; min-height:2.8rem; font-weight:700; }
div.stButton > button:hover, div[data-testid="stFormSubmitButton"] button:hover { background:var(--forest); color:white; border:0; }
/* Bright, readable input fields and dropdowns */
div[data-baseweb="input"] input, div[data-baseweb="textarea"] textarea,
div[data-testid="stTextInput"] input, div[data-testid="stTextArea"] textarea,
input, textarea { background:#fff !important; color:#342541 !important; -webkit-text-fill-color:#342541 !important; border:1px solid #d9cce4 !important; border-radius:10px !important; caret-color:#654080 !important; }
div[data-baseweb="input"] input::placeholder, div[data-baseweb="textarea"] textarea::placeholder,
input::placeholder, textarea::placeholder { color:#93869d !important; -webkit-text-fill-color:#93869d !important; opacity:1 !important; }
div[data-baseweb="select"] > div { background:#fff !important; color:#342541 !important; border:1px solid #d9cce4 !important; border-radius:10px !important; }
div[data-baseweb="select"] * { color:#342541 !important; }
[role="listbox"], [role="option"] { background:#fff !important; color:#342541 !important; }
label, .stMarkdown, p, span { color:inherit; }
[data-testid="stWidgetLabel"] p { color:#51405f !important; font-weight:600; }
div[data-testid="stForm"] { background:white; border:1px solid #e9e0ef; padding:1.3rem; border-radius:18px; }
hr { border-color:#e8dfed; }
.footer { color:#91869a; font-size:.8rem; text-align:center; padding:2rem 0 0; }
@media(max-width:700px) {
 .hero { padding:2.2rem 1.5rem; min-height:0; }
 .hero h1 { font-size:2.5rem; }
 .property-card img { height:165px; }
}
</style>
""", unsafe_allow_html=True)


# -------------------- TOP NAV --------------------

def go_to_home():
    st.session_state.page = "Find a Home"
    st.session_state.admin_logged_in = False

def go_to_admin():
    st.session_state.page = "Admin Dashboard"

nav1, nav2, nav3 = st.columns([2.3, 1, 1])
with nav1:
    st.html('<div class="brand">EstateMate<small>FIND YOUR PLACE. FEEL AT HOME.</small></div>')
with nav2:
    st.button(
        "Find a Home",
        key="nav_home_button",
        use_container_width=True,
        on_click=go_to_home,
    )
with nav3:
    st.button(
        "Admin Dashboard",
        key="nav_admin_button",
        use_container_width=True,
        on_click=go_to_admin,
    )

st.write("")


# ============================================================
# CUSTOMER WEBSITE
# ============================================================

if st.session_state.page == "Find a Home":
    st.html("""
    <section class="hero">
      <div class="eyebrow" style="color:#e4c18a;">A SIMPLER WAY TO FIND YOUR NEXT PLACE</div>
      <h1>Find a place<br>that feels like home.</h1>
      <p>Explore thoughtfully selected properties, share your requirements, and chat with our property assistant to discover a match.</p>
    </section>
    """)

    st.write("")
    m1, m2, m3 = st.columns(3)
    with m1:
        st.html('<div class="metric"><span>CURATED COLLECTION</span><strong>05</strong><span>Sample properties</span></div>')
    with m2:
        st.html('<div class="metric"><span>LOCAL DISCOVERY</span><strong>02</strong><span>Vijayawada & Guntur</span></div>')
    with m3:
        st.html('<div class="metric"><span>PERSONAL SUPPORT</span><strong>01</strong><span>Property assistant</span></div>')

    st.write("")
    st.html('<div class="eyebrow">EXPLORE THE COLLECTION</div>')
    st.header("Find a home that fits your plans")
    f1, f2, f3 = st.columns([1, 1, 1])
    with f1:
        location_filter = st.selectbox("Location", ["All locations", "Vijayawada", "Guntur"])
    with f2:
        type_filter = st.selectbox("Property type", ["All types", "1BHK", "2BHK", "3BHK", "Villa", "Plot"])
    with f3:
        budget_filter = st.selectbox("Maximum budget", ["Any budget", "Below ₹20 lakhs", "Below ₹35 lakhs", "Below ₹50 lakhs", "Below ₹60 lakhs"])

    visible = PROPERTIES[:]
    if location_filter != "All locations":
        visible = [p for p in visible if p["location"] == location_filter]
    if type_filter != "All types":
        visible = [p for p in visible if p["type"] == type_filter]
    limits = {"Below ₹20 lakhs": 20, "Below ₹35 lakhs": 35, "Below ₹50 lakhs": 50, "Below ₹60 lakhs": 60}
    if budget_filter in limits:
        visible = [p for p in visible if p["price"] < limits[budget_filter]]

    if not visible:
        st.info("No sample properties match those filters. Try a different search.")
    else:
        for start in range(0, len(visible), 3):
            cols = st.columns(3, gap="large")
            for col, prop in zip(cols, visible[start:start+3]):
                with col:
                    st.html(f"""
                    <div class="property-card">
                      <img src="{prop['image']}" alt="{prop['name']}">
                      <div class="property-body">
                        <div class="property-tag">{prop['tag']}</div>
                        <h3>{prop['name']}</h3>
                        <div class="property-meta">{prop['type']} &nbsp;·&nbsp; {prop['location']}</div>
                        <div class="price">₹{prop['price']} lakhs</div>
                        <div class="property-meta">{prop['description']}</div>
                      </div>
                    </div>
                    """)

    st.write("")
    st.markdown("---")
    left, right = st.columns([1, 1], gap="large")

    with left:
        st.html('<div class="eyebrow">LET’S FIND YOUR NEXT HOME</div>')
        st.header("Tell us what you're looking for")
        with st.form("enquiry_form", clear_on_submit=True):
            name = st.text_input("Your name", placeholder="Enter your full name")
            phone = st.text_input("Phone number", placeholder="10-digit mobile number")
            property_type = st.selectbox("Preferred property", ["Not sure yet", "1BHK", "2BHK", "3BHK", "Villa", "Plot"])
            preferred_location = st.selectbox("Preferred location", ["Vijayawada", "Guntur", "Either location"])
            budget = st.selectbox("Your budget", ["Below ₹20 lakhs", "₹20–35 lakhs", "₹35–50 lakhs", "₹50–60 lakhs", "Above ₹60 lakhs", "Not decided"])
            message = st.text_area("Anything else? (optional)", placeholder="Share your requirements...")
            submitted = st.form_submit_button("Submit enquiry", use_container_width=True)
            if submitted:
                digits = re.sub(r"\D", "", phone)
                if not name.strip() or len(digits) < 10:
                    st.error("Please enter your name and a valid 10-digit phone number.")
                else:
                    source = save_enquiry({
                        "name": name.strip(),
                        "phone": digits[-10:],
                        "property_type": property_type,
                        "location": preferred_location,
                        "budget": budget,
                        "message": message.strip(),
                    })
                    if source:
                        st.success("Thank you! Your enquiry has been saved to the database.")
                    else:
                        st.error(
                            "Your enquiry was NOT saved. Permanent storage is unavailable. "
                            "Please check the database connection and try again."
                        )

    with right:
        st.html('<div class="eyebrow">YOUR PROPERTY COMPANION</div>')
        st.header("Chat with EstateMate")
        st.caption("Ask in English or Telugu. Example: 2BHK in Vijayawada under 40 lakhs.")
        language_choice = st.selectbox(
            "Voice language",
            ["English", "Telugu"],
            index=0,
            key="assistant_voice_language"
        )
        st.session_state.voice_language = "en-IN" if language_choice == "English" else "te-IN"

        chat_box = st.container(height=340, border=True)
        with chat_box:
            if not st.session_state.chat_history:
                st.html(
                    '<div class="chat-assistant"><b>EstateMate Assistant</b><br>Hello! 👋 Tell me your preferred location, property type or budget. I’ll help you explore matching sample homes.</div>')
            for item in st.session_state.chat_history:
                if item["role"] == "user":
                    st.html(f'<div class="chat-user"><b>You</b><br>{html.escape(item["content"]).replace(chr(10), "<br>")}</div>')
                else:
                    st.html(f'<div class="chat-assistant"><b>EstateMate Assistant</b><br>{html.escape(item["content"]).replace(chr(10), "<br>")}</div>')

        with st.form("assistant_form", clear_on_submit=True):
            user_question = st.text_input("Message EstateMate", placeholder="e.g. I need a 2BHK in Vijayawada under 40 lakhs")
            send = st.form_submit_button("Send message  →", use_container_width=True)
            if send and user_question.strip():
                response = answer_property_question(user_question)
                st.session_state.chat_history.append({"role": "user", "content": user_question.strip()})
                st.session_state.chat_history.append({"role": "assistant", "content": response})
                st.session_state.last_assistant_answer = response
                st.rerun()

        st.markdown("**Speak to EstateMate**")
        if speech_to_text is not None:
            try:
                # Stable key + just_once=True supports repeated recordings across reruns.
                voice_text = speech_to_text(
                    language=st.session_state.voice_language,
                    start_prompt="Start speaking",
                    stop_prompt="Stop recording",
                    use_container_width=True,
                    just_once=True,
                    key="estate_voice_input",
                )
                if isinstance(voice_text, str) and voice_text.strip():
                    clean_voice_text = voice_text.strip()
                    response = answer_property_question(clean_voice_text)
                    # Keep every spoken question in chat history so it is visible
                    # as a customer message, followed by the assistant response.
                    st.session_state.chat_history.append({"role": "user", "content": clean_voice_text})
                    st.session_state.chat_history.append({"role": "assistant", "content": response})
                    st.session_state.last_assistant_answer = response
                    st.rerun()
            except Exception as exc:
                st.caption("Microphone is unavailable in this browser. You can type your message above.")
                logging.info("Speech input issue: %s", exc)
        else:
            st.info("Voice input package is not installed yet. Add streamlit-mic-recorder to requirements.txt and redeploy.")

        if st.session_state.last_assistant_answer:
            speak_text(st.session_state.last_assistant_answer, st.session_state.voice_language)

    st.html("""
<div class="footer">
    <p>EstateMate · Find your place. Feel at home.</p>
    <p>Demonstration listings only. Prices and availability must be independently confirmed.</p>
</div>
""")


# ============================================================
# PRIVATE ADMIN DASHBOARD
# ============================================================

else:
    back_col, heading_col = st.columns([1, 4])
    with back_col:
        st.button(
            "Back to Find a Home",
            key="dashboard_back_button",
            use_container_width=True,
            on_click=go_to_home,
        )
    st.html('<div class="eyebrow">PRIVATE WORKSPACE</div>')
    st.title("Admin Dashboard")
    st.caption("Manage customer enquiries, track follow-ups and stay organised.")

    if not DB_READY:
        st.error(
            "Permanent enquiry storage is NOT connected. " + (DB_ERROR or "Check DATABASE_URL in Render Environment.")
            + " Enquiries cannot be saved or loaded until this is fixed."
        )
    else:
        st.success("Database connection is active. Enquiries are stored permanently.")

    if not ADMIN_PASSWORD:
        st.warning("Admin login is not configured. Add ADMIN_PASSWORD in Render → Environment to activate secure login.")
    elif not st.session_state.admin_logged_in:
        st.html('<div class="soft-panel">')
        st.subheader("Administrator sign in")
        with st.form("admin_login"):
            entered = st.text_input("Admin password", type="password")
            login = st.form_submit_button("Sign in", use_container_width=True)
            if login:
                if hmac.compare_digest(entered, ADMIN_PASSWORD):
                    st.session_state.admin_logged_in = True
                    st.rerun()
                else:
                    st.error("Incorrect password. Please try again.")
        st.html("</div>")
    else:
        st.success("You are logged in as administrator.")
        enquiries, source = get_enquiries()
        st.caption(f"Enquiry source: {source}")
        if source != "Neon PostgreSQL":
            st.error("Could not load saved enquiries from the database. Check the Render logs and DATABASE_URL.")

        total = len(enquiries)
        new_count = sum(1 for e in enquiries if e.get("status", "New") == "New")
        locations = len(set(e.get("location", "") for e in enquiries if e.get("location")))
        a, b, c = st.columns(3)
        with a:
            st.html(f'<div class="metric"><span>TOTAL ENQUIRIES</span><strong>{total}</strong></div>')
        with b:
            st.html(f'<div class="metric"><span>NEW ENQUIRIES</span><strong>{new_count}</strong></div>')
        with c:
            st.html(f'<div class="metric"><span>LOCATIONS</span><strong>{locations}</strong></div>')

        st.write("")
        if not enquiries:
            st.info("No enquiries yet. Submit a test enquiry from the Find a Home page.")
        else:
            search_term = st.text_input("Search enquiries", placeholder="Search by name, phone or location")
            filtered = [
                e for e in enquiries
                if search_term.lower() in " ".join(str(e.get(k, "")) for k in ["name", "phone", "location", "property_type"]).lower()
            ]
            st.subheader("Customer enquiries")
            for e in filtered:
                with st.expander(f"{e.get('name', 'Customer')} · {e.get('property_type', '')} · {e.get('location', '')}"):
                    st.write(f"**Phone:** {e.get('phone', '')}")
                    st.write(f"**Budget:** {e.get('budget', '')}")
                    st.write(f"**Message:** {e.get('message', '')}")
                    st.write(f"**Received:** {e.get('created_at', '')}")
                    with st.form(f"update_{e.get('id')}"):
                        current_status = e.get("status", "New")
                        statuses = ["New", "Contacted", "Visit scheduled", "Closed", "Not interested"]
                        status_index = statuses.index(current_status) if current_status in statuses else 0
                        new_status = st.selectbox("Enquiry status", statuses, index=status_index, key=f"status_{e.get('id')}")
                        old_date = e.get("follow_up_date")
                        if isinstance(old_date, date):
                            old_date = old_date.isoformat()
                        follow_date = st.date_input(
                            "Follow-up date",
                            value=date.fromisoformat(old_date) if old_date else date.today(),
                            key=f"follow_{e.get('id')}"
                        )
                        notes = st.text_area("Admin notes", value=e.get("notes", "") or "", key=f"notes_{e.get('id')}")
                        update = st.form_submit_button("Save changes")
                        if update:
                            update_enquiry(e.get("id"), new_status, follow_date.isoformat(), notes)
                            st.success("Enquiry updated.")
                            st.rerun()

            output = io.StringIO()
            if enquiries:
                fieldnames = sorted(set().union(*(e.keys() for e in enquiries)))
                writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
                writer.writeheader()
                for row in enquiries:
                    writer.writerow({k: str(v) if v is not None else "" for k, v in row.items()})
                st.download_button(
                    "Download enquiries as CSV",
                    data=output.getvalue().encode("utf-8-sig"),
                    file_name="estatemate_enquiries.csv",
                    mime="text/csv",
                )

        if st.button("Log out"):
            st.session_state.admin_logged_in = False
            st.rerun()

    st.html('<div class="footer">EstateMate private workspace · Keep customer information confidential.</div>')
