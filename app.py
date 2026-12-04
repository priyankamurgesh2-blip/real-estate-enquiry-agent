

import os
import re
import io
import csv
import json
import hmac
import html
import logging
from datetime import date, datetime

import streamlit as st
import streamlit.components.v1 as components

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None

try:
    from streamlit_mic_recorder import speech_to_text
except ImportError:
    speech_to_text = None


# ==================================================
# ESTATEMATE - REAL ESTATE ENQUIRY ASSISTANT
# ==================================================

st.set_page_config(
    page_title="EstateMate | Find Your Dream Home",
    page_icon="🏡",
    layout="wide"
)

logging.basicConfig(level=logging.INFO)

DATABASE_URL = (os.getenv("DATABASE_URL") or "").strip()
ADMIN_PASSWORD = (os.getenv("ADMIN_PASSWORD") or "").strip()


# ==================================================
# PROPERTY DEMO DATA
# ==================================================

PROPERTIES = [
    {
        "id": "GH01",
        "name": "Green Homes",
        "type": "2BHK",
        "location": "Vijayawada",
        "price": 30,
        "tag": "POPULAR CHOICE",
        "description": "Comfortable family apartments with practical layouts.",
        "image": "https://images.unsplash.com/photo-1600607687939-ce8a6c25118c?w=1000"
    },
    {
        "id": "CP02",
        "name": "City Plot",
        "type": "Plot",
        "location": "Vijayawada",
        "price": 18,
        "tag": "BUDGET PICK",
        "description": "A sample residential plot for your future home.",
        "image": "https://images.unsplash.com/photo-1500382017468-9049fed747ef?w=1000"
    },
    {
        "id": "SR03",
        "name": "Sunrise Residency",
        "type": "3BHK",
        "location": "Vijayawada",
        "price": 45,
        "tag": "SPACIOUS",
        "description": "Spacious sample home for growing families.",
        "image": "https://images.unsplash.com/photo-1600607687920-4e2a09cf159d?w=1000"
    },
    {
        "id": "BH04",
        "name": "Budget Homes",
        "type": "1BHK",
        "location": "Vijayawada",
        "price": 15,
        "tag": "VALUE HOME",
        "description": "A compact and budget-friendly sample apartment.",
        "image": "https://images.unsplash.com/photo-1600566753086-00f18fb6b3ea?w=1000"
    },
    {
        "id": "HV05",
        "name": "Happy Villas",
        "type": "Villa",
        "location": "Guntur",
        "price": 55,
        "tag": "PREMIUM",
        "description": "A sample villa with extra space and privacy.",
        "image": "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?w=1000"
    }
]


# ==================================================
# SESSION STATE
# ==================================================

defaults = {
    "page": "Find a Home",
    "chat_history": [],
    "enquiries_local": [],
    "admin_logged_in": False,
    "last_answer": "",
    "voice_language": "en-IN"
}

for key, value in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value


# ==================================================
# DATABASE FUNCTIONS
# ==================================================

def db_connect():
    if not DATABASE_URL or psycopg is None:
        return None

    try:
        return psycopg.connect(
            DATABASE_URL,
            connect_timeout=5,
            row_factory=dict_row
        )
    except Exception as exc:
        logging.warning("Database connection unavailable: %s", exc)
        return None


def init_db():
    conn = db_connect()

    if conn is None:
        return False

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS enquiries (
                        id BIGSERIAL PRIMARY KEY,
                        name TEXT NOT NULL,
                        phone TEXT NOT NULL,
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
        return True

    except Exception as exc:
        logging.warning("Database setup issue: %s", exc)
        return False

    finally:
        conn.close()


DB_READY = init_db()


def save_enquiry(data):
    conn = db_connect()

    if conn is not None:
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO enquiries
                        (name, phone, property_type, location, budget, message)
                        VALUES (%s, %s, %s, %s, %s, %s)
                    """, (
                        data["name"],
                        data["phone"],
                        data["property_type"],
                        data["location"],
                        data["budget"],
                        data["message"]
                    ))

            return "database"

        except Exception as exc:
            logging.warning("Save error: %s", exc)

        finally:
            conn.close()

    data = dict(data)

    data.update({
        "id": len(st.session_state.enquiries_local) + 1,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": "New",
        "follow_up_date": "",
        "notes": ""
    })

    st.session_state.enquiries_local.append(data)

    return "session"


def get_enquiries():
    conn = db_connect()

    if conn is not None:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM enquiries ORDER BY created_at DESC"
                )
                return list(cur.fetchall()), "database"

        except Exception as exc:
            logging.warning("Read error: %s", exc)

        finally:
            conn.close()

    return list(reversed(st.session_state.enquiries_local)), "browser session only"


def update_enquiry(enquiry_id, status, follow_date, notes):
    conn = db_connect()

    if conn is not None:
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        UPDATE enquiries
                        SET status=%s, follow_up_date=%s, notes=%s
                        WHERE id=%s
                    """, (
                        status,
                        follow_date or None,
                        notes,
                        int(enquiry_id)
                    ))

            return True

        except Exception as exc:
            logging.warning("Update error: %s", exc)

        finally:
            conn.close()

    for row in st.session_state.enquiries_local:
        if str(row.get("id")) == str(enquiry_id):
            row["status"] = status
            row["follow_up_date"] = follow_date
            row["notes"] = notes
            return True

    return False


# ==================================================
# PROPERTY MATCHING ASSISTANT
# ==================================================

def detect_type(question):
    q = question.lower().replace(" ", "")

    for typ in ["1bhk", "2bhk", "3bhk", "villa", "plot"]:
        if typ in q:
            return typ.upper()

    if "one bedroom" in question.lower():
        return "1BHK"

    if "two bedroom" in question.lower():
        return "2BHK"

    if "three bedroom" in question.lower():
        return "3BHK"

    return None


def detect_location(question):
    q = question.lower()

    if "vijayawada" in q or "bezawada" in q:
        return "Vijayawada"

    if "guntur" in q:
        return "Guntur"

    return None


def detect_budget(question):
    q = question.lower().replace(",", "")

    patterns = [
        r"(?:under|below|less than|within|upto|up to)\s*₹?\s*(\d+(?:\.\d+)?)\s*(crores?|cr|lakhs?|l)?",
        r"₹\s*(\d+(?:\.\d+)?)\s*(crores?|cr|lakhs?|l)?",
        r"(\d+(?:\.\d+)?)\s*(crores?|cr|lakhs?|l)"
    ]

    for pattern in patterns:
        match = re.search(pattern, q)

        if match:
            amount = float(match.group(1))
            unit = (match.group(2) or "lakhs").lower()

            if unit.startswith("cr"):
                amount *= 100

            return amount

    return None


def answer_property_question(question):
    question = question.strip()

    if not question:
        return "Please tell me what type of home you are looking for."

    typ = detect_type(question)
    location = detect_location(question)
    budget = detect_budget(question)

    if not any([typ, location, budget]):
        return (
            "Hello! Welcome to EstateMate. 🏡\n\n"
            "I can help you explore our sample properties.\n\n"
            "Try asking:\n"
            "• 2BHK in Vijayawada under 40 lakhs\n"
            "• Villa in Guntur under 60 lakhs\n"
            "• Budget homes below 20 lakhs"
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
            "Sorry, I couldn't find an exact match in our sample listings.\n\n"
            "Try increasing your budget or changing your location.\n"
            "You can also submit an enquiry so the team can follow up."
        )

    answer = "I found these matching sample properties for you:\n\n"

    for prop in matches:
        answer += (
            f"• {prop['name']} — {prop['type']} in "
            f"{prop['location']} — ₹{prop['price']} lakhs\n\n"
        )

    answer += (
        "These are demonstration listings. "
        "Please confirm real availability and pricing."
    )

    return answer


# ==================================================
# VOICE OUTPUT
# ==================================================

def speak_answer(answer, language):
    safe_answer = json.dumps(answer)
    safe_language = json.dumps(language)

    components.html(
        f"""
        <div style="display:flex;gap:10px;align-items:center;">
            <button id="listen"
            style="background:#1e5b49;color:white;border:0;
            padding:11px 18px;border-radius:25px;
            cursor:pointer;font-weight:bold;">
            🔊 Listen to answer
            </button>

            <button id="stop"
            style="background:#e9eee9;color:#173d35;border:0;
            padding:11px 18px;border-radius:25px;
            cursor:pointer;font-weight:bold;">
            ■ Stop
            </button>
        </div>

        <script>
            const answer = {safe_answer};
            const language = {safe_language};

            document.getElementById("listen").onclick = function() {{
                window.speechSynthesis.cancel();

                const speech = new SpeechSynthesisUtterance(answer);
                speech.lang = language;
                speech.rate = 0.94;

                window.speechSynthesis.speak(speech);
            }};

            document.getElementById("stop").onclick = function() {{
                window.speechSynthesis.cancel();
            }};
        </script>
        """,
        height=65
    )


# ==================================================
# PROFESSIONAL WEBSITE DESIGN
# ==================================================

st.markdown("""
<style>

@import url(
'https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&family=Playfair+Display:wght@600;700;800&display=swap'
);

:root {
    --green: #174b3d;
    --green2: #1e5b49;
    --cream: #f7f5ef;
    --gold: #d6ad69;
    --ink: #173d35;
}

html, body, [class*="css"] {
    font-family: 'DM Sans', sans-serif;
}

.stApp,
[data-testid="stAppViewContainer"] {
    background: var(--cream) !important;
    color: var(--ink) !important;
}

.block-container {
    max-width: 1200px;
    padding-top: 1.5rem;
    padding-bottom: 4rem;
}

#MainMenu, footer {
    visibility: hidden;
}

.brand {
    font-size: 1.6rem;
    font-weight: 800;
    color: var(--green);
    letter-spacing: -1px;
}

.brand small {
    display: block;
    font-size: .65rem;
    letter-spacing: 2px;
    color: #9a7844;
    margin-top: 4px;
}

.hero {
    background:
    linear-gradient(115deg,
    rgba(12,54,43,.97),
    rgba(31,91,72,.91)),
    url('https://images.unsplash.com/photo-1600607687939-ce8a6c25118c?w=1800')
    center/cover;

    border-radius: 26px;
    padding: 4rem 3.5rem;
    color: white;
    min-height: 340px;
    box-shadow: 0 18px 45px rgba(17,62,51,.15);
}

.hero h1 {
    font-family: 'Playfair Display', serif;
    color: white !important;
    font-size: clamp(2.7rem,5vw,4.4rem);
    line-height: 1.06;
    margin: 1rem 0;
}

.hero p {
    color: #e8f0eb !important;
    font-size: 1.05rem;
}

.eyebrow {
    color: #a77b3f;
    font-size: .7rem;
    font-weight: 800;
    letter-spacing: 2px;
}

.metric {
    background: white;
    border: 1px solid #e5e8df;
    padding: 1.2rem;
    border-radius: 17px;
    box-shadow: 0 8px 24px rgba(20,55,45,.04);
}

.metric strong {
    display: block;
    font-size: 1.8rem;
    color: var(--green);
}

.metric span {
    color: #718078;
    font-size: .82rem;
}

.property-card {
    background: white;
    border: 1px solid #e6e9e1;
    border-radius: 19px;
    overflow: hidden;
    height: 100%;
    box-shadow: 0 10px 28px rgba(25,55,44,.06);
}

.property-card img {
    width: 100%;
    height: 190px;
    object-fit: cover;
}

.property-body {
    padding: 1.2rem;
}

.property-tag {
    color: #a77b3f;
    font-size: .65rem;
    font-weight: 800;
    letter-spacing: 1.5px;
}

.property-body h3 {
    color: var(--ink);
    font-size: 1.3rem;
}

.property-meta {
    color: #78857e;
    font-size: .88rem;
}

.price {
    color: var(--green);
    font-size: 1.3rem;
    font-weight: 800;
    margin: .6rem 0;
}

div.stButton > button {
    background: var(--green2) !important;
    color: white !important;
    border: 0 !important;
    border-radius: 12px !important;
    min-height: 2.8rem;
    font-weight: 700;
}

div.stButton > button:hover {
    background: var(--green) !important;
    color: white !important;
}

/* IMPORTANT: ALL INPUTS MUST BE WHITE */

.stApp input,
.stApp textarea,
div[data-baseweb="input"] input,
div[data-baseweb="textarea"] textarea,
[data-testid="stTextInput"] input,
[data-testid="stTextArea"] textarea {
    background: #ffffff !important;
    background-color: #ffffff !important;
    color: #173d35 !important;
    -webkit-text-fill-color: #173d35 !important;
    caret-color: #173d35 !important;
    border: 1px solid #cbd8cf !important;
    border-radius: 10px !important;
    opacity: 1 !important;
}

.stApp input::placeholder,
.stApp textarea::placeholder {
    color: #78877f !important;
    -webkit-text-fill-color: #78877f !important;
    opacity: 1 !important;
}

div[data-baseweb="select"] > div,
div[data-baseweb="select"] [role="combobox"] {
    background: #ffffff !important;
    color: #173d35 !important;
    border-color: #cbd8cf !important;
}

div[data-baseweb="select"] * {
    color: #173d35 !important;
}

[data-testid="stWidgetLabel"] p,
.stApp label {
    color: #294c42 !important;
    font-weight: 600 !important;
}

[data-testid="stForm"] {
    background: #ffffff !important;
    color: #173d35 !important;
    border: 1px solid #e6e9e1;
    padding: 1.3rem;
    border-radius: 18px;
}

[data-testid="stForm"] button {
    background: #1e5b49 !important;
    color: #ffffff !important;
}

[data-testid="stVerticalBlockBorderWrapper"] {
    background: #fbfcfa !important;
    border-color: #dce5dd !important;
}

[data-testid="stVerticalBlockBorderWrapper"] * {
    color: #173d35;
}

.footer {
    text-align: center;
    color: #839088;
    font-size: .8rem;
    padding: 2rem 0;
}

@media(max-width:700px) {
    .hero {
        padding: 2rem 1.5rem;
    }

    .hero h1 {
        font-size: 2.5rem;
    }
}

</style>
""", unsafe_allow_html=True)


# ==================================================
# NAVIGATION
# ==================================================

nav1, nav2, nav3 = st.columns([2.3, 1, 1])

with nav1:
    st.markdown(
        '<div class="brand">⌂ EstateMate'
        '<small>FIND YOUR PLACE. FEEL AT HOME.</small></div>',
        unsafe_allow_html=True
    )

with nav2:
    if st.button("⌂ Find a Home", use_container_width=True):
        st.session_state.page = "Find a Home"
        st.rerun()

with nav3:
    if st.button("▦ Admin Dashboard", use_container_width=True):
        st.session_state.page = "Admin Dashboard"
        st.rerun()


# ==================================================
# FIND A HOME PAGE
# ==================================================

if st.session_state.page == "Find a Home":

    st.markdown("""
    <section class="hero">
        <div class="eyebrow" style="color:#e4c18a;">
            A SIMPLER WAY TO FIND YOUR NEXT PLACE
        </div>

        <h1>Find a place<br>that feels like home.</h1>

        <p>
        Explore sample listings, share your requirements,
        and chat with our property assistant to find a match.
        </p>
    </section>
    """, unsafe_allow_html=True)

    st.write("")

    a, b, c = st.columns(3)

    with a:
        st.markdown(
            '<div class="metric"><span>OUR COLLECTION</span>'
            '<strong>05</strong><span>Sample properties</span></div>',
            unsafe_allow_html=True
        )

    with b:
        st.markdown(
            '<div class="metric"><span>LOCAL DISCOVERY</span>'
            '<strong>02</strong><span>Vijayawada and Guntur</span></div>',
            unsafe_allow_html=True
        )

    with c:
        st.markdown(
            '<div class="metric"><span>PERSONAL SUPPORT</span>'
            '<strong>01</strong><span>Property assistant</span></div>',
            unsafe_allow_html=True
        )

    st.write("")

    st.markdown(
        '<div class="eyebrow">EXPLORE THE COLLECTION</div>',
        unsafe_allow_html=True
    )

    st.header("Discover sample properties")

    f1, f2, f3 = st.columns(3)

    with f1:
        location_filter = st.selectbox(
            "Filter by location",
            ["All locations", "Vijayawada", "Guntur"]
        )

    with f2:
        type_filter = st.selectbox(
            "Property type",
            ["All types", "1BHK", "2BHK", "3BHK", "Villa", "Plot"]
        )

    with f3:
        budget_filter = st.selectbox(
            "Maximum budget",
            [
                "Any budget",
                "Below ₹20 lakhs",
                "Below ₹35 lakhs",
                "Below ₹50 lakhs",
                "Below ₹60 lakhs"
            ]
        )

    visible = PROPERTIES[:]

    if location_filter != "All locations":
        visible = [
            p for p in visible
            if p["location"] == location_filter
        ]

    if type_filter != "All types":
        visible = [
            p for p in visible
            if p["type"] == type_filter
        ]

    budget_limits = {
        "Below ₹20 lakhs": 20,
        "Below ₹35 lakhs": 35,
        "Below ₹50 lakhs": 50,
        "Below ₹60 lakhs": 60
    }

    if budget_filter in budget_limits:
        visible = [
            p for p in visible
            if p["price"] < budget_limits[budget_filter]
        ]

    if not visible:
        st.info("No sample property matches these filters.")

    for start in range(0, len(visible), 3):

        cols = st.columns(3, gap="large")

        for col, prop in zip(cols, visible[start:start + 3]):

            with col:
                st.markdown(f"""
                <div class="property-card">
                    <img src="{prop['image']}" alt="{prop['name']}">

                    <div class="property-body">
                        <div class="property-tag">{prop['tag']}</div>

                        <h3>{prop['name']}</h3>

                        <div class="property-meta">
                            {prop['type']} · {prop['location']}
                        </div>

                        <div class="price">
                            ₹{prop['price']} lakhs
                        </div>

                        <div class="property-meta">
                            {prop['description']}
                        </div>
                    </div>
                </div>
                """, unsafe_allow_html=True)

    # ----------------------------------------------
    # ENQUIRY FORM + CHAT ASSISTANT
    # ----------------------------------------------

    st.write("")
    st.markdown("---")

    left, right = st.columns(2, gap="large")

    with left:

        st.markdown(
            '<div class="eyebrow">START YOUR SEARCH</div>',
            unsafe_allow_html=True
        )

        st.header("Tell us what you're looking for")

        with st.form("enquiry_form", clear_on_submit=True):

            name = st.text_input(
                "Your name",
                placeholder="Enter your full name"
            )

            phone = st.text_input(
                "Phone number",
                placeholder="10-digit mobile number"
            )

            property_type = st.selectbox(
                "Preferred property",
                ["Not sure yet", "1BHK", "2BHK", "3BHK", "Villa", "Plot"]
            )

            preferred_location = st.selectbox(
                "Preferred location",
                ["Vijayawada", "Guntur", "Either location"]
            )

            budget = st.selectbox(
                "Your budget",
                [
                    "Below ₹20 lakhs",
                    "₹20–35 lakhs",
                    "₹35–50 lakhs",
                    "₹50–60 lakhs",
                    "Above ₹60 lakhs",
                    "Not decided"
                ]
            )

            message = st.text_area(
                "Anything else?",
                placeholder="Share your requirements..."
            )

            submit = st.form_submit_button(
                "Submit enquiry",
                use_container_width=True
            )

            if submit:

                digits = re.sub(r"\D", "", phone)

                if not name.strip() or len(digits) < 10:
                    st.error("Enter your name and valid phone number.")

                else:
                    source = save_enquiry({
                        "name": name.strip(),
                        "phone": digits[-10:],
                        "property_type": property_type,
                        "location": preferred_location,
                        "budget": budget,
                        "message": message.strip()
                    })

                    if source == "database":
                        st.success("Your enquiry has been saved securely.")
                    else:
                        st.success(
                            "Your enquiry is saved in this browser session."
                        )

    with right:

        st.markdown(
            '<div class="eyebrow">YOUR PROPERTY COMPANION</div>',
            unsafe_allow_html=True
        )

        st.header("Chat with EstateMate")

        st.caption(
            "Ask in English or Telugu. Example: "
            "2BHK in Vijayawada under 40 lakhs."
        )

        language = st.selectbox(
            "Voice language",
            ["English", "Telugu"],
            key="voice_language_choice"
        )

        voice_code = "en-IN" if language == "English" else "te-IN"
        st.session_state.voice_language = voice_code

        chat_box = st.container(height=350, border=True)

        with chat_box:

            if not st.session_state.chat_history:
                st.markdown("""
                <div style="background:white;padding:15px;
                border-radius:14px;border:1px solid #e6e9e1;">
                <b>EstateMate Assistant</b><br><br>
                Hello! 👋 Welcome to EstateMate.<br>
                Tell me your preferred location, property type
                or budget. I'll help you explore matching homes.
                </div>
                """, unsafe_allow_html=True)

            for item in st.session_state.chat_history:

                safe_message = html.escape(item["content"])
                safe_message = safe_message.replace("\n", "<br>")

                if item["role"] == "user":

                    st.markdown(
                        f'<div style="background:#e9f1ec;'
                        f'padding:13px;border-radius:14px;'
                        f'margin:8px 0 8px 10%;color:#173d35;">'
                        f'<b>You</b><br>{safe_message}</div>',
                        unsafe_allow_html=True
                    )

                else:

                    st.markdown(
                        f'<div style="background:#ffffff;'
                        f'border:1px solid #e6e9e1;padding:13px;'
                        f'border-radius:14px;margin:8px 10% 8px 0;'
                        f'color:#173d35;">'
                        f'<b>EstateMate Assistant</b><br>'
                        f'{safe_message}</div>',
                        unsafe_allow_html=True
                    )

        with st.form("chat_form", clear_on_submit=True):

            user_message = st.text_input(
                "Message EstateMate",
                placeholder="I need a 2BHK in Vijayawada under 40 lakhs"
            )

            send = st.form_submit_button(
                "Send message →",
                use_container_width=True
            )

            if send and user_message.strip():

                reply = answer_property_question(user_message)

                st.session_state.chat_history.append({
                    "role": "user",
                    "content": user_message.strip()
                })

                st.session_state.chat_history.append({
                    "role": "assistant",
                    "content": reply
                })

                st.session_state.last_answer = reply

                st.rerun()

        st.markdown("**🎙️ Speak to EstateMate**")

        st.caption(
            "Use the microphone to speak your property requirement."
        )

        if speech_to_text is not None:

            try:
                voice_text = speech_to_text(
                    language=voice_code,
                    use_container_width=True,
                    just_once=True,
                    key="estate_voice_input"
                )

                if voice_text:

                    reply = answer_property_question(voice_text)

                    st.session_state.chat_history.append({
                        "role": "user",
                        "content": voice_text
                    })

                    st.session_state.chat_history.append({
                        "role": "assistant",
                        "content": reply
                    })

                    st.session_state.last_answer = reply

                    st.rerun()

            except Exception as exc:
                st.info(
                    "Microphone unavailable. You can type your message."
                )
                logging.warning("Voice input issue: %s", exc)

        else:
            st.warning(
                "Voice package missing. Check requirements.txt."
            )

        if st.session_state.last_answer:
            speak_answer(
                st.session_state.last_answer,
                st.session_state.voice_language
            )

    st.markdown("""
    <div class="footer">
        EstateMate · Find your place. Feel at home.<br>
        Demonstration listings only. Confirm actual pricing and availability.
    </div>
    """, unsafe_allow_html=True)


# ==================================================
# ADMIN DASHBOARD
# ==================================================

else:

    st.markdown(
        '<div class="eyebrow">PRIVATE WORKSPACE</div>',
        unsafe_allow_html=True
    )

    st.title("Admin Dashboard")

    st.caption(
        "Manage enquiries, track follow-ups and organise customer leads."
    )

    if not ADMIN_PASSWORD:

        st.warning(
            "Admin login is not configured. "
            "Add ADMIN_PASSWORD in Render Environment."
        )

    elif not st.session_state.admin_logged_in:

        st.subheader("Administrator sign in")

        with st.form("admin_login"):

            password = st.text_input(
                "Admin password",
                type="password"
            )

            login = st.form_submit_button(
                "Sign in",
                use_container_width=True
            )

            if login:

                if hmac.compare_digest(password, ADMIN_PASSWORD):
                    st.session_state.admin_logged_in = True
                    st.rerun()

                else:
                    st.error("Incorrect password.")

    else:

        st.success("You are logged in as administrator.")

        enquiries, source = get_enquiries()

        st.caption(f"Enquiry source: {source}")

        total = len(enquiries)

        new_count = sum(
            1 for e in enquiries
            if e.get("status", "New") == "New"
        )

        location_count = len(set(
            e.get("location", "")
            for e in enquiries
            if e.get("location")
        ))

        a, b, c = st.columns(3)

        with a:
            st.markdown(
                f'<div class="metric"><span>TOTAL ENQUIRIES</span>'
                f'<strong>{total}</strong></div>',
                unsafe_allow_html=True
            )

        with b:
            st.markdown(
                f'<div class="metric"><span>NEW ENQUIRIES</span>'
                f'<strong>{new_count}</strong></div>',
                unsafe_allow_html=True
            )

        with c:
            st.markdown(
                f'<div class="metric"><span>LOCATIONS</span>'
                f'<strong>{location_count}</strong></div>',
                unsafe_allow_html=True
            )

        st.write("")

        if not enquiries:

            st.info(
                "No enquiries yet. Submit a test enquiry "
                "from the Find a Home page."
            )

        else:

            search = st.text_input(
                "Search enquiries",
                placeholder="Search name, phone or location"
            )

            filtered = [
                e for e in enquiries
                if search.lower() in " ".join(
                    str(e.get(k, ""))
                    for k in ["name", "phone", "location", "property_type"]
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

                        statuses = [
                            "New",
                            "Contacted",
                            "Visit scheduled",
                            "Closed",
                            "Not interested"
                        ]

                        current = e.get("status", "New")

                        index = (
                            statuses.index(current)
                            if current in statuses else 0
                        )

                        new_status = st.selectbox(
                            "Enquiry status",
                            statuses,
                            index=index,
                            key=f"status_{e.get('id')}"
                        )

                        old_date = e.get("follow_up_date")

                        if isinstance(old_date, date):
                            old_date = old_date.isoformat()

                        follow_date = st.date_input(
                            "Follow-up date",
                            value=(
                                date.fromisoformat(old_date)
                                if old_date else date.today()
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
        '<div class="footer">EstateMate Private Workspace</div>',
        unsafe_allow_html=True
    )
