import streamlit as st
import anthropic
from dotenv import load_dotenv
import os
import PyPDF2
import io
import ast
import urllib.parse
from datetime import date
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

load_dotenv()

st.set_page_config(
    page_title="AI Energy Audit Report Writer",
    page_icon="",
    layout="wide"
)

# -----------------------------------------------
# LANGUAGE SELECTION
# -----------------------------------------------
lang = st.sidebar.selectbox("Language / Bahasa", ["English", "Bahasa Malaysia"])

def t(en, bm):
    return bm if lang == "Bahasa Malaysia" else en

# -----------------------------------------------
# SIDEBAR NAVIGATION
# -----------------------------------------------
st.sidebar.title(t("Navigation", "Navigasi"))
page = st.sidebar.radio(t("Go to", "Pergi ke"), [
    t("Energy Audit", "Audit Tenaga"),
    t("Multi-Site Comparison", "Perbandingan Pelbagai Tapak"),
    t("Carbon Calculator", "Kalkulator Karbon"),
    t("Invoice Generator", "Penjana Invois"),
    t("Energy Assistant (RAG)", "Pembantu Tenaga (RAG)"),
])

# -----------------------------------------------
# HELPER FUNCTIONS
# -----------------------------------------------
def generate_report(prompt, system_prompt):
    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=8000,
        system=system_prompt,
        messages=[{"role": "user", "content": prompt}]
    )
    return response.content[0].text

# -----------------------------------------------
# AGENTIC TOOLS DEFINITION
# -----------------------------------------------
AUDIT_TOOLS = [
    {
        "name": "calculate_bei",
        "description": "Calculate Building Energy Intensity (BEI) in kWh/m2/year. Always call this first when analysing a building's energy performance.",
        "input_schema": {
            "type": "object",
            "properties": {
                "annual_kwh": {"type": "number", "description": "Annual electricity consumption in kWh"},
                "floor_area": {"type": "number", "description": "Gross floor area in m2"}
            },
            "required": ["annual_kwh", "floor_area"]
        }
    },
    {
        "name": "check_benchmark",
        "description": "Check BEI against Malaysian building benchmarks and calculate savings potential. Call this after calculate_bei.",
        "input_schema": {
            "type": "object",
            "properties": {
                "bei": {"type": "number", "description": "Building Energy Intensity in kWh/m2/year"},
                "building_type": {"type": "string", "description": "Type of building: Office, Retail, Hotel, Hospital, Education"}
            },
            "required": ["bei", "building_type"]
        }
    },
    {
        "name": "calculate_carbon",
        "description": "Calculate annual carbon emissions using Malaysian grid emission factor of 0.585 kgCO2/kWh.",
        "input_schema": {
            "type": "object",
            "properties": {
                "annual_kwh": {"type": "number", "description": "Annual electricity consumption in kWh"}
            },
            "required": ["annual_kwh"]
        }
    },
    {
        "name": "calculate_ecm_savings",
        "description": "Calculate estimated savings and simple payback period for an Energy Conservation Measure (ECM).",
        "input_schema": {
            "type": "object",
            "properties": {
                "measure_name": {"type": "string", "description": "Name of the ECM e.g. LED Retrofit"},
                "current_kwh": {"type": "number", "description": "Current annual consumption in kWh"},
                "savings_percent": {"type": "number", "description": "Estimated savings percentage (0-100)"},
                "investment_rm": {"type": "number", "description": "Estimated investment cost in RM"},
                "tariff_rm_per_kwh": {"type": "number", "description": "Electricity tariff in RM/kWh"}
            },
            "required": ["measure_name", "current_kwh", "savings_percent", "investment_rm", "tariff_rm_per_kwh"]
        }
    }
]

def _tool_calculate_bei(annual_kwh, floor_area):
    bei = round(annual_kwh / floor_area, 1)
    return {"bei": bei, "unit": "kWh/m2/year"}

def _tool_check_benchmark(bei, building_type):
    benchmarks = {
        "Office":    {"excellent": 100, "good": 150, "average": 200, "poor": 250},
        "Retail":    {"excellent": 200, "good": 300, "average": 400, "poor": 500},
        "Hotel":     {"excellent": 200, "good": 300, "average": 400, "poor": 500},
        "Hospital":  {"excellent": 300, "good": 400, "average": 500, "poor": 600},
        "Education": {"excellent": 80,  "good": 120, "average": 160, "poor": 200},
    }
    b = benchmarks.get(building_type, benchmarks["Office"])
    if bei <= b["excellent"]:   rating = "Excellent"
    elif bei <= b["good"]:      rating = "Good"
    elif bei <= b["average"]:   rating = "Average"
    elif bei <= b["poor"]:      rating = "Poor"
    else:                       rating = "Very Poor"
    savings_potential = max(0, round((bei - b["good"]) * 3500 * 0.30, 0))
    return {
        "rating": rating, "bei": bei, "building_type": building_type,
        "benchmark_excellent": b["excellent"], "benchmark_good": b["good"],
        "benchmark_average": b["average"], "savings_potential_rm": savings_potential
    }

def _tool_calculate_carbon(annual_kwh):
    emission_factor = 0.585
    carbon_tonnes = round((annual_kwh * emission_factor) / 1000, 1)
    return {
        "carbon_tonnes_co2": carbon_tonnes,
        "emission_factor_kg_per_kwh": emission_factor,
        "equivalent_trees": round(carbon_tonnes * 45)
    }

def _tool_calculate_ecm_savings(measure_name, current_kwh, savings_percent, investment_rm, tariff_rm_per_kwh):
    saved_kwh = round(current_kwh * savings_percent / 100)
    saved_rm = round(saved_kwh * tariff_rm_per_kwh)
    payback_years = round(investment_rm / saved_rm, 1) if saved_rm > 0 else 0
    carbon_saved = round((saved_kwh * 0.585) / 1000, 1)
    return {
        "measure_name": measure_name,
        "annual_kwh_saved": saved_kwh,
        "annual_rm_saved": saved_rm,
        "simple_payback_years": payback_years,
        "carbon_saved_tonnes": carbon_saved,
        "roi_percent": round((saved_rm / investment_rm) * 100, 1) if investment_rm > 0 else 0
    }

def _process_tool_call(tool_name, tool_input):
    if tool_name == "calculate_bei":
        return _tool_calculate_bei(**tool_input)
    elif tool_name == "check_benchmark":
        return _tool_check_benchmark(**tool_input)
    elif tool_name == "calculate_carbon":
        return _tool_calculate_carbon(**tool_input)
    elif tool_name == "calculate_ecm_savings":
        return _tool_calculate_ecm_savings(**tool_input)
    return {"error": "Unknown tool"}

def generate_report_agentic(prompt, system_prompt):
    """Agentic report generation — Claude calls tools automatically for accurate calculations."""
    import json
    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    messages = [{"role": "user", "content": prompt}]

    while True:
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=8000,
            system=system_prompt,
            tools=AUDIT_TOOLS,
            messages=messages
        )

        if response.stop_reason == "end_turn":
            return next(
                (block.text for block in response.content if hasattr(block, "text")),
                "Report generation failed."
            )

        if response.stop_reason == "tool_use":
            messages.append({"role": "assistant", "content": response.content})
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    result = _process_tool_call(block.name, block.input)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result)
                    })
            messages.append({"role": "user", "content": tool_results})
        else:
            break

    return "Report generation failed."

def generate_pdf(report_text, title, site_name, metrics_dict=None, fig=None):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                     Table, TableStyle, HRFlowable,
                                     PageBreak, KeepTogether, Image as RLImage)
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    import io, re
    from datetime import date as dt

    ST_BLUE   = colors.HexColor("#1B4F8A")
    ST_LIGHT  = colors.HexColor("#2E75B6")
    ST_ACCENT = colors.HexColor("#E8A838")
    GREY_BG   = colors.HexColor("#F2F2F2")
    DARK_TEXT = colors.HexColor("#1A1A1A")
    MID_GREY  = colors.HexColor("#555555")

    buffer = io.BytesIO()
    W = A4[0] - 40*mm

    doc = SimpleDocTemplate(buffer, pagesize=A4,
        rightMargin=20*mm, leftMargin=20*mm,
        topMargin=15*mm, bottomMargin=20*mm,
        title=title, author="AI Energy Audit Report Writer")

    styles = getSampleStyleSheet()

    def ps(name, **kw):
        return ParagraphStyle(name, parent=styles["Normal"], **kw)

    cover_title_s = ps("CT", fontSize=22, textColor=colors.white,
                        alignment=TA_CENTER, spaceAfter=6, leading=28, fontName="Helvetica-Bold")
    cover_sub_s   = ps("CS", fontSize=13, textColor=colors.white,
                        alignment=TA_CENTER, spaceAfter=4, leading=18)
    cover_meta_s  = ps("CM", fontSize=10, textColor=colors.HexColor("#CCDDEE"),
                        alignment=TA_CENTER, spaceAfter=3, leading=14)
    h1_s  = ps("H1", fontSize=13, textColor=colors.white, fontName="Helvetica-Bold",
                spaceAfter=4, leading=18)
    h2_s  = ps("H2", fontSize=11, textColor=ST_BLUE, fontName="Helvetica-Bold",
                spaceBefore=10, spaceAfter=4, leading=15)
    h3_s  = ps("H3", fontSize=10, textColor=ST_LIGHT, fontName="Helvetica-Bold",
                spaceBefore=6, spaceAfter=2, leading=13)
    body_s  = ps("BD", fontSize=9, textColor=DARK_TEXT, spaceAfter=4, leading=13)
    bullet_s = ps("BL", fontSize=9, textColor=DARK_TEXT, leftIndent=12,
                   spaceAfter=2, leading=13, bulletIndent=4, bulletText="\u2022")
    caption_s = ps("CAP", fontSize=8, textColor=MID_GREY, alignment=TA_CENTER,
                    spaceAfter=6, leading=11)
    met_val_s = ps("MV", fontSize=14, textColor=ST_BLUE, alignment=TA_CENTER,
                    fontName="Helvetica-Bold", leading=17)
    met_lab_s = ps("ML", fontSize=8, textColor=MID_GREY, alignment=TA_CENTER)

    def safe_p(text, style):
        text = str(text).replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")
        return Paragraph(text, style)

    def section_heading(text, level=1):
        elems = []
        if level == 1:
            elems.append(Spacer(1, 5*mm))
            tbl = Table([[Paragraph(text, h1_s)]], colWidths=[W])
            tbl.setStyle(TableStyle([
                ("BACKGROUND",(0,0),(-1,-1),ST_BLUE),
                ("LEFTPADDING",(0,0),(-1,-1),8),
                ("RIGHTPADDING",(0,0),(-1,-1),8),
                ("TOPPADDING",(0,0),(-1,-1),5),
                ("BOTTOMPADDING",(0,0),(-1,-1),5),
            ]))
            elems.append(tbl)
            elems.append(Spacer(1, 3*mm))
        elif level == 2:
            elems.append(Spacer(1, 3*mm))
            elems.append(Paragraph(text, h2_s))
            elems.append(HRFlowable(width=W, thickness=1, color=ST_LIGHT, spaceAfter=3))
        else:
            elems.append(Paragraph(text, h3_s))
        return elems

    def parse_report(text):
        elems = []
        for raw in text.split("\n"):
            line = raw.strip()
            if not line:
                elems.append(Spacer(1, 2*mm))
                continue
            clean = re.sub(r"\*\*(.*?)\*\*", r"\1", line)
            clean = re.sub(r"^#+\s*", "", clean)
            if re.match(r"^#{1}\s|^\d+\.\s+[A-Z].{0,60}$", line):
                elems += section_heading(clean, level=1)
            elif re.match(r"^#{2}\s|^\d+\.\d+\s+[A-Z].{0,60}$", line):
                elems += section_heading(clean, level=2)
            elif re.match(r"^#{3}\s|^\d+\.\d+\.\d+\s", line):
                elems += section_heading(clean, level=3)
            elif line.startswith("- ") or line.startswith("* "):
                elems.append(safe_p(re.sub(r"\*\*(.*?)\*\*",r"\1",line[2:]), bullet_s))
            elif re.match(r"^\|", line):
                cells = [c.strip() for c in line.strip("|").split("|")]
                elems.append(safe_p("  |  ".join(cells), body_s))
            else:
                elems.append(safe_p(clean, body_s))
        return elems

    story = []

    # Cover
    cover_rows = [
        [Paragraph(title, cover_title_s)],
        [Paragraph(site_name, cover_sub_s)],
        [Paragraph("Generated: " + dt.today().strftime("%d %B %Y"), cover_meta_s)],
        [Paragraph("AI Energy Audit Report Writer  |  GP/ST/No.49/2024 Compliant  |  Act 861", cover_meta_s)],
    ]
    cover_tbl = Table(cover_rows, colWidths=[W])
    cover_tbl.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,-1),ST_BLUE),
        ("LEFTPADDING",(0,0),(-1,-1),15),
        ("RIGHTPADDING",(0,0),(-1,-1),15),
        ("TOPPADDING",(0,0),(-1,-1),28),
        ("BOTTOMPADDING",(0,0),(-1,-1),28),
    ]))
    story.append(cover_tbl)
    story.append(Spacer(1, 8*mm))

    # Metrics
    if metrics_dict:
        story.append(Paragraph("Key Performance Indicators", h2_s))
        story.append(HRFlowable(width=W, thickness=1, color=ST_LIGHT, spaceAfter=3))
        n = len(metrics_dict)
        col_w = W / n
        top_row = [Paragraph(str(v), met_val_s) for v in metrics_dict.values()]
        bot_row = [Paragraph(k, met_lab_s) for k in metrics_dict.keys()]
        met_tbl = Table([top_row, bot_row], colWidths=[col_w]*n, rowHeights=[22,16])
        met_tbl.setStyle(TableStyle([
            ("BACKGROUND",(0,0),(-1,-1),GREY_BG),
            ("GRID",(0,0),(-1,-1),0.5,colors.white),
            ("TOPPADDING",(0,0),(-1,-1),4),
            ("BOTTOMPADDING",(0,0),(-1,-1),4),
            ("LINEBELOW",(0,0),(-1,0),1,ST_ACCENT),
        ]))
        story.append(met_tbl)
        story.append(Spacer(1, 5*mm))

    # Chart
    if fig is not None:
        img_buf = io.BytesIO()
        fig.savefig(img_buf, format="png", dpi=150, bbox_inches="tight", facecolor="#F2F2F2")
        img_buf.seek(0)
        img = RLImage(img_buf, width=80*mm, height=60*mm)
        story.append(KeepTogether([
            Paragraph("End-Use Load Apportioning", h2_s),
            HRFlowable(width=W, thickness=1, color=ST_LIGHT, spaceAfter=3),
            img,
            safe_p("Figure: Annual electricity consumption by end-use (%)", caption_s),
            Spacer(1, 4*mm),
        ]))

    story.append(PageBreak())
    story += parse_report(report_text)

    story.append(Spacer(1, 8*mm))
    story.append(HRFlowable(width=W, thickness=0.5, color=MID_GREY))
    story.append(Spacer(1, 2*mm))
    story.append(safe_p(
        "Generated by AI Energy Audit Report Writer. Compliant with Suruhanjaya Tenaga "
        "Guidelines on Energy Audit Report [GP/ST/No.49/2024], Energy Efficiency and Conservation Act 2024 [Act 861]. "
        "All recommendations should be verified by a Registered Energy Auditor (REA) before implementation.",
        caption_s))

    doc.build(story)
    buffer.seek(0)
    return buffer.read()


def whatsapp_share(report_text, title):
    summary_lines = report_text.strip().split("\n")
    summary = "\n".join(summary_lines[:10])
    message = title + "\n\n" + summary + "\n\n(Generated by AI Energy Audit App)"
    encoded = urllib.parse.quote(message)
    whatsapp_url = "https://wa.me/?text=" + encoded
    st.markdown("[Share via WhatsApp](" + whatsapp_url + ")", unsafe_allow_html=True)

def plot_monthly_chart(months, kwh_values, cost_values, title):
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4))
    fig.patch.set_facecolor('#0e1117')
    for ax in [ax1, ax2]:
        ax.set_facecolor('#0e1117')
        ax.tick_params(colors='white')
        ax.spines['bottom'].set_color('#444')
        ax.spines['left'].set_color('#444')
        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)
    valid_months = [m[:3] for m, k in zip(months, kwh_values) if k > 0]
    valid_kwh = [k for k in kwh_values if k > 0]
    valid_cost = [c for c, k in zip(cost_values, kwh_values) if k > 0]
    if valid_kwh:
        bars1 = ax1.bar(valid_months, valid_kwh, color='#2E75B6', alpha=0.85)
        ax1.set_title(t("Monthly Consumption (kWh)", "Penggunaan Bulanan (kWh)"), color='white', fontsize=11)
        ax1.set_ylabel("kWh", color='white')
        for bar, val in zip(bars1, valid_kwh):
            ax1.text(bar.get_x() + bar.get_width()/2, bar.get_height() + max(valid_kwh)*0.01,
                    str(val), ha='center', va='bottom', color='white', fontsize=8)
    if valid_cost:
        bars2 = ax2.bar(valid_months, valid_cost, color='#E8A838', alpha=0.85)
        ax2.set_title(t("Monthly Cost (RM)", "Kos Bulanan (RM)"), color='white', fontsize=11)
        ax2.set_ylabel("RM", color='white')
        for bar, val in zip(bars2, valid_cost):
            ax2.text(bar.get_x() + bar.get_width()/2, bar.get_height() + max(valid_cost)*0.01,
                    "RM " + str(round(val)), ha='center', va='bottom', color='white', fontsize=8)
    plt.suptitle(title, color='white', fontsize=13, fontweight='bold')
    plt.tight_layout()
    return fig

def plot_appliance_pie(labels, sizes, title):
    fig, ax = plt.subplots(figsize=(7, 5))
    fig.patch.set_facecolor('#0e1117')
    ax.set_facecolor('#0e1117')
    colors = ['#2E75B6','#E8A838','#4CAF50','#E53935','#9C27B0','#00BCD4','#FF9800','#607D8B']
    wedges, texts, autotexts = ax.pie(sizes, labels=labels, autopct='%1.1f%%',
                                       colors=colors[:len(sizes)], startangle=90,
                                       textprops={'color':'white','fontsize':9})
    for autotext in autotexts:
        autotext.set_color('white')
    ax.set_title(title, color='white', fontsize=12, fontweight='bold')
    plt.tight_layout()
    return fig

def extract_pdf_text(uploaded_file):
    pdf_reader = PyPDF2.PdfReader(io.BytesIO(uploaded_file.read()))
    text = ""
    for page_obj in pdf_reader.pages:
        text += page_obj.extract_text()
    return text

# -----------------------------------------------
# RAG HELPER FUNCTIONS
# -----------------------------------------------
def init_rag():
    import chromadb
    from sentence_transformers import SentenceTransformer
    if "chroma_client" not in st.session_state:
        st.session_state.chroma_client = chromadb.Client()
    if "embedding_model" not in st.session_state:
        st.session_state.embedding_model = SentenceTransformer('all-MiniLM-L6-v2')
    if "rag_collection" not in st.session_state:
        try:
            st.session_state.rag_collection = st.session_state.chroma_client.get_collection("energy_bills")
        except Exception:
            st.session_state.rag_collection = st.session_state.chroma_client.create_collection("energy_bills")
    if "indexed_files" not in st.session_state:
        st.session_state.indexed_files = []
    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []

def chunk_text(text, chunk_size=400, overlap=50):
    words = text.split()
    chunks = []
    i = 0
    while i < len(words):
        chunk = " ".join(words[i:i + chunk_size])
        chunks.append(chunk)
        i += chunk_size - overlap
    return chunks

def index_document(text, filename):
    model = st.session_state.embedding_model
    collection = st.session_state.rag_collection
    chunks = chunk_text(text)
    for i, chunk in enumerate(chunks):
        if len(chunk.strip()) < 20:
            continue
        embedding = model.encode(chunk).tolist()
        doc_id = filename + "_chunk_" + str(i)
        try:
            collection.add(
                documents=[chunk],
                embeddings=[embedding],
                ids=[doc_id],
                metadatas=[{"source": filename, "chunk": i}]
            )
        except Exception:
            pass

def retrieve_context(question, n_results=5):
    model = st.session_state.embedding_model
    collection = st.session_state.rag_collection
    question_embedding = model.encode(question).tolist()
    try:
        results = collection.query(
            query_embeddings=[question_embedding],
            n_results=min(n_results, collection.count())
        )
        if results and results['documents']:
            docs = results['documents'][0]
            sources = [m['source'] for m in results['metadatas'][0]]
            context = ""
            for doc, source in zip(docs, sources):
                context += "[From: " + source + "]\n" + doc + "\n\n"
            return context
    except Exception:
        pass
    return ""

def ask_energy_assistant(question, chat_history):
    context = retrieve_context(question)
    if not context:
        return t(
            "No documents indexed yet. Please upload your TNB bills above first.",
            "Tiada dokumen diindeks lagi. Sila muat naik bil TNB anda dahulu."
        )
    history_text = ""
    for msg in chat_history[-4:]:
        role = "User" if msg["role"] == "user" else "Assistant"
        history_text += role + ": " + msg["content"] + "\n"

    lang_instruction = "Answer in Bahasa Malaysia." if lang == "Bahasa Malaysia" else "Answer in English."

    prompt = (
        lang_instruction + "\n\n"
        "You are an energy bill analyst. Answer the user's question using ONLY "
        "the bill data provided below. Be specific with numbers, dates, and amounts in RM.\n\n"
        "BILL DATA RETRIEVED:\n" + context + "\n\n"
        "CONVERSATION HISTORY:\n" + history_text + "\n\n"
        "USER QUESTION: " + question + "\n\n"
        "If the answer cannot be found in the bill data, say so clearly. "
        "Always cite which bill/month the data comes from."
    )

    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=1500,
        system="You are a helpful Malaysian energy bill analyst. Answer questions accurately and specifically based only on the provided bill data. Always reference specific months, amounts in RM, and kWh figures from the data.",
        messages=[{"role": "user", "content": prompt}]
    )
    return response.content[0].text


# ===============================================
# PAGE 1: ENERGY AUDIT
# ===============================================
if page == t("Energy Audit", "Audit Tenaga"):

    st.title(t("AI Energy Audit Report Writer", "Penulis Laporan Audit Tenaga AI"))
    st.markdown(t("Generate professional energy audit reports in minutes",
                  "Jana laporan audit tenaga profesional dalam beberapa minit"))
    st.divider()

    user_type = st.radio(
        t("Who is this report for?", "Laporan ini untuk siapa?"),
        [t("Commercial / Industrial", "Komersial / Industri"),
         t("Domestic / Residential", "Domestik / Kediaman")],
        horizontal=True
    )

    st.divider()
    st.subheader(t("Auto-Fill from TNB Bill (Optional)", "Isi Automatik dari Bil TNB (Pilihan)"))
    uploaded_bill = st.file_uploader(t("Upload TNB Bill PDF", "Muat Naik PDF Bil TNB"), type="pdf")
    extracted = {}

    if uploaded_bill:
        with st.spinner(t("Reading your TNB bill...", "Membaca bil TNB anda...")):
            try:
                bill_text = extract_pdf_text(uploaded_bill)
                client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
                extract_response = client.messages.create(
                    model="claude-sonnet-4-20250514",
                    max_tokens=1000,
                    system="You are a Malaysian electricity bill data extractor. Extract data from TNB bills and return ONLY a Python dictionary with these exact keys (use 0 if not found): account_number, customer_name, address, current_kwh, current_amount, previous_kwh, max_demand_kw, tariff_category. Return ONLY the dictionary, no explanation, no markdown.",
                    messages=[{"role": "user", "content": "Extract data from this TNB bill:\n\n" + bill_text}]
                )
                raw = extract_response.content[0].text.strip()
                extracted = ast.literal_eval(raw)
                st.success(t("Bill data extracted!", "Data bil berjaya diekstrak!"))
                col_a, col_b, col_c = st.columns(3)
                col_a.metric("Account", str(extracted.get("account_number", "N/A")))
                col_b.metric("kWh", str(extracted.get("current_kwh", 0)))
                col_c.metric("RM", str(extracted.get("current_amount", 0)))
            except Exception as e:
                st.warning(t("Could not extract. Fill manually.", "Tidak dapat ekstrak. Isi secara manual."))

    st.divider()

    if user_type == t("Commercial / Industrial", "Komersial / Industri"):

        # ST Guideline compliance badge
        st.info(t(
            "This audit form follows the Suruhanjaya Tenaga Guidelines on Energy Audit Report [GP/ST/No.49/2024], issued under the Energy Efficiency and Conservation Act 2024 [Act 861]. Reports are prepared in compliance with REA requirements.",
            "Borang audit ini mengikuti Garis Panduan Laporan Audit Tenaga Suruhanjaya Tenaga [GP/ST/No.49/2024], dikeluarkan di bawah Akta Kecekapan dan Pemuliharaan Tenaga 2024 [Akta 861]. Laporan disediakan mematuhi keperluan REA."
        ))

        with st.form("commercial_form"):

            # ---- SECTION 2.1: BUILDING DETAILS ----
            st.subheader(t("2.1  Audited Building Details", "2.1  Butiran Bangunan Diaudit"))
            col1, col2 = st.columns(2)
            with col1:
                site_name = st.text_input(t("Building / Company Name", "Nama Bangunan / Syarikat"), value=extracted.get("customer_name", ""))
                address = st.text_area(t("Address", "Alamat"), value=str(extracted.get("address", "")), height=70)
                building_type = st.selectbox(t("Building Type / Function", "Jenis / Fungsi Bangunan"),
                    ["Office", "Factory/Industrial", "Retail/Shopping", "Hospital", "School/University",
                     "Hotel", "Warehouse", "Mixed Use", "Government Building", "Other"])
                floor_area = st.number_input(t("Gross Floor Area (m2)", "Keluasan Lantai Kasar (m2)"), min_value=0, value=1000)
                ac_percent = st.number_input(t("Air-Conditioned Area (%)", "Kawasan Ber-AC (%)"), min_value=0, max_value=100, value=80)
                building_age = st.number_input(t("Building Age (years)", "Usia Bangunan (tahun)"), min_value=0, value=10)
            with col2:
                account_number = st.text_input(t("TNB Account Number", "Nombor Akaun TNB"), value=str(extracted.get("account_number", "")))
                tariff = st.text_input(t("Electricity Tariff Category", "Kategori Tarif Elektrik"), value=str(extracted.get("tariff_category", "")), placeholder="e.g. Tariff C1, C2, D, E1, E2, E3")
                num_staff = st.number_input(t("Number of Staff / Occupants", "Bilangan Kakitangan / Penghuni"), min_value=0, value=100)
                operating_hours = st.text_input(t("Operating Hours", "Waktu Operasi"), placeholder="e.g. Mon-Fri 8am-6pm, Sat 8am-1pm")
                num_blocks = st.number_input(t("Number of Blocks", "Bilangan Blok"), min_value=1, value=1)
                owner_name = st.text_input(t("Building Owner / Manager", "Pemilik / Pengurus Bangunan"))

            # ---- SECTION 2.2-2.4: AUDIT INFO ----
            st.subheader(t("2.2 – 2.4  Audit Information", "2.2 – 2.4  Maklumat Audit"))
            col3, col4 = st.columns(2)
            with col3:
                auditor_name = st.text_input(t("REA Name (Registered Energy Auditor)", "Nama REA (Juruaudit Tenaga Berdaftar)"))
                reem_number = st.text_input(t("REA Certificate of Registration Number", "Nombor Sijil Pendaftaran REA"), placeholder="e.g. REA/2024/XXXX")
                audit_date = st.date_input(t("Audit Date", "Tarikh Audit"))
                audit_scope = st.multiselect(
                    t("Scope of Audit (systems covered)", "Skop Audit (sistem diliputi)"),
                    ["Main Incoming / Metering", "Lighting System", "Air Conditioning System",
                     "HVAC / Ventilation", "Other Electrical Equipment", "Building Automation System (BAS)",
                     "Power Factor / Capacitor Bank", "Compressed Air System", "Lifts / Escalators"],
                    default=["Main Incoming / Metering", "Lighting System", "Air Conditioning System", "Other Electrical Equipment"]
                )
            with col4:
                st.markdown(t("**Measurement Tools Used (ST Table)**", "**Alat Pengukuran Digunakan (Jadual ST)**"))
                tool_clamp = st.checkbox(t("Clamp Amp Meter", "Meter Penyepit Arus"), value=True)
                tool_lux = st.checkbox(t("Lux Meter", "Meter Lux"), value=True)
                tool_logger = st.checkbox(t("kW / kVA Data Logger", "Data Logger kW / kVA"), value=True)
                tool_thermo = st.checkbox(t("Thermometer", "Termometer"), value=True)
                tool_hygro = st.checkbox(t("Hygrometer (Humidity Meter)", "Higrometer (Meter Kelembapan)"))
                tool_anemo = st.checkbox(t("Anemometer (Air Velocity)", "Anemometer (Halaju Udara)"))
                tool_co2 = st.checkbox(t("CO / CO2 Meter", "Meter CO / CO2"))
                tool_pq = st.checkbox(t("Power Quality Analyser", "Penganalisis Kualiti Kuasa"))

            # ---- SECTION 2.5 + 3: ENERGY & EQUIPMENT DATA ----
            st.subheader(t("2.5  Electricity Background & Energy Consumption", "2.5  Latar Belakang Elektrik & Penggunaan Tenaga"))
            col5, col6 = st.columns(2)
            with col5:
                elec_kwh = st.number_input(t("Annual Electricity (kWh)", "Elektrik Tahunan (kWh)"), min_value=0, value=int(float(extracted.get("current_kwh", 0))) * 12)
                elec_cost = st.number_input(t("Annual Electricity Cost (RM)", "Kos Elektrik Tahunan (RM)"), min_value=0, value=int(float(extracted.get("current_amount", 0))) * 12)
                prev_elec_kwh = st.number_input(t("Previous Year Electricity (kWh)", "Elektrik Tahun Lepas (kWh)"), min_value=0, value=int(float(extracted.get("previous_kwh", 0))) * 12)
                peak_demand = st.number_input(t("Maximum Demand / Peak Demand (kW)", "Permintaan Maksimum (kW)"), min_value=0, value=int(float(extracted.get("max_demand_kw", 0))))
            with col6:
                gas_kwh = st.number_input(t("Annual Gas (kWh)", "Gas Tahunan (kWh)"), min_value=0, value=0)
                gas_cost = st.number_input(t("Annual Gas Cost (RM)", "Kos Gas Tahunan (RM)"), min_value=0, value=0)
                power_factor = st.number_input(t("Power Factor (if known)", "Faktor Kuasa (jika diketahui)"), min_value=0.0, max_value=1.0, value=0.85, step=0.01)
                voltage_level = st.selectbox(t("Voltage Level", "Aras Voltan"), ["415V (Low Voltage)", "11kV (Medium Voltage)", "33kV (High Voltage)", "132kV (Extra High)"])

            # ---- SECTION 3: SYSTEM DESCRIPTIONS ----
            st.subheader(t("3.  Equipment / System Description", "3.  Penerangan Peralatan / Sistem"))
            col7, col8 = st.columns(2)
            with col7:
                st.markdown(t("**3.2 Lighting System**", "**3.2 Sistem Pencahayaan**"))
                lighting_desc = st.text_area(
                    t("Lighting types, quantities, controls", "Jenis, kuantiti, kawalan lampu"),
                    placeholder="e.g. LED T8 40W x 200 nos, manual switch control, some areas with occupancy sensors",
                    height=90
                )
                st.markdown(t("**3.3 Air Conditioning System**", "**3.3 Sistem Penghawa Dingin**"))
                ac_desc = st.text_area(
                    t("Chiller/split units, AHU, cooling towers, controls", "Chiller/split unit, AHU, menara penyejuk, kawalan"),
                    placeholder="e.g. 2x centrifugal chillers 500RT, 10x AHU, COP=5.2, BAS controlled",
                    height=90
                )
            with col8:
                st.markdown(t("**3.1 Main Incoming**", "**3.1 Masukan Utama**"))
                main_incoming_desc = st.text_area(
                    t("Transformer rating, metering, load profile observations", "Rating transformer, meteran, pemerhatian profil beban"),
                    placeholder="e.g. 2x 1000kVA transformers, AMR meter installed, high overnight baseload observed",
                    height=90
                )
                st.markdown(t("**3.4 Other Equipment**", "**3.4 Peralatan Lain**"))
                other_equipment = st.text_area(
                    t("Lifts, compressed air, IT equipment, production machinery", "Lif, udara termampat, peralatan IT, jentera pengeluaran"),
                    placeholder="e.g. 4x lifts, 2x air compressors 75kW, server room 24hrs",
                    height=90
                )

            # ---- SECTION 4: END-USE LOAD APPORTIONING ----
            st.subheader(t("4.1  End-Use Load Apportioning (%)", "4.1  Pengagihan Beban Penggunaan Akhir (%)"))
            st.markdown(t(
                "Estimate the percentage of total electricity used by each system (should total ~100%)",
                "Anggarkan peratusan jumlah elektrik yang digunakan oleh setiap sistem (jumlah ~100%)"
            ))
            col9, col10, col11 = st.columns(3)
            with col9:
                load_hvac = st.number_input(t("HVAC / Chiller (%)", "HVAC / Chiller (%)"), min_value=0, max_value=100, value=45)
                load_lighting = st.number_input(t("Lighting (%)", "Pencahayaan (%)"), min_value=0, max_value=100, value=15)
                load_ahu = st.number_input(t("AHU + FCU (%)", "AHU + FCU (%)"), min_value=0, max_value=100, value=12)
            with col10:
                load_equipment = st.number_input(t("Office / Process Equipment (%)", "Peralatan Pejabat / Proses (%)"), min_value=0, max_value=100, value=15)
                load_lifts = st.number_input(t("Lifts / Escalators (%)", "Lif / Eskalator (%)"), min_value=0, max_value=100, value=3)
                load_pumps = st.number_input(t("Pumps (%)", "Pam (%)"), min_value=0, max_value=100, value=5)
            with col11:
                load_others = st.number_input(t("Others (%)", "Lain-lain (%)"), min_value=0, max_value=100, value=5)
                total_load = load_hvac + load_lighting + load_ahu + load_equipment + load_lifts + load_pumps + load_others
                st.metric(t("Total (%)", "Jumlah (%)"), str(total_load), delta=str(total_load - 100) + "%" if total_load != 100 else "OK")

            # ---- SECTION 4: OBSERVATIONS & FINDINGS ----
            st.subheader(t("4.  Observations & Findings", "4.  Pemerhatian & Penemuan"))
            col12, col13 = st.columns(2)
            with col12:
                st.markdown(t("**4.2 Main Incoming Observations**", "**4.2 Pemerhatian Masukan Utama**"))
                main_findings = st.text_area(
                    t("Load profile pattern, load factor, MD observations, power factor issues",
                      "Corak profil beban, faktor beban, pemerhatian MD, isu faktor kuasa"),
                    height=90
                )
                st.markdown(t("**4.3 Lighting Observations**", "**4.3 Pemerhatian Pencahayaan**"))
                lighting_findings = st.text_area(
                    t("Lux levels vs recommended, over/under lit areas, control issues, human behaviour",
                      "Aras lux vs disyorkan, kawasan terlalu cerah/gelap, isu kawalan, tingkah laku manusia"),
                    height=90
                )
            with col13:
                st.markdown(t("**4.4 Air Conditioning Observations**", "**4.4 Pemerhatian Penghawa Dingin**"))
                ac_findings = st.text_area(
                    t("Temp settings, operation hours, chiller performance, maintenance status, IAQ",
                      "Tetapan suhu, waktu operasi, prestasi chiller, status penyelenggaraan, IAQ"),
                    height=90
                )
                st.markdown(t("**4.5 Other Equipment Observations**", "**4.5 Pemerhatian Peralatan Lain**"))
                other_findings = st.text_area(
                    t("Operation hours, efficiency issues, control systems, maintenance gaps",
                      "Waktu operasi, isu kecekapan, sistem kawalan, jurang penyelenggaraan"),
                    height=90
                )
            anomalies = st.text_area(
                t("Key Anomalies Identified (unusual consumption patterns, equipment issues, etc.)",
                  "Anomali Utama Dikenal Pasti (corak penggunaan luar biasa, isu peralatan, dll.)"),
                height=80
            )

            # ---- SECTION 5: ESMs ----
            st.subheader(t("5.  Energy Saving Measures (ESMs) Identified", "5.  Langkah Penjimatan Tenaga (ESM) Dikenal Pasti"))
            st.markdown(t(
                "List ESMs identified during audit. Classify by cost category per GP/ST/No.49/2024.",
                "Senaraikan ESM yang dikenal pasti semasa audit. Klasifikasikan mengikut kategori kos per GP/ST/No.49/2024."
            ))
            col14, col15 = st.columns(2)
            with col14:
                ecm_no_cost = st.text_area(
                    t("No / Low Cost ESMs (housekeeping, behaviour, scheduling — no disruption)",
                      "ESM Tiada / Kos Rendah (pengemasan, tingkah laku, penjadualan — tiada gangguan)"),
                    placeholder="e.g.\n- Set AC to 24°C (currently 20°C)\n- Switch off lights in unused rooms\n- Stagger equipment startup times to reduce MD",
                    height=110
                )
                ecm_medium_cost = st.text_area(
                    t("Medium Cost ESMs (some investment, minor disruption)",
                      "ESM Kos Sederhana (pelaburan sederhana, gangguan kecil)"),
                    placeholder="e.g.\n- Install occupancy sensors for lighting\n- Variable Speed Drive (VSD) on pumps\n- Upgrade to LED lighting",
                    height=110
                )
            with col15:
                ecm_high_cost = st.text_area(
                    t("High Cost ESMs (capital investment, significant disruption)",
                      "ESM Kos Tinggi (pelaburan modal, gangguan ketara)"),
                    placeholder="e.g.\n- Replace ageing chiller with high-efficiency unit\n- Install Building Automation System (BAS)\n- Solar PV rooftop installation",
                    height=110
                )
                additional_notes = st.text_area(
                    t("Additional Notes / Assumptions used in ESM calculations",
                      "Nota Tambahan / Andaian digunakan dalam pengiraan ESM"),
                    height=110
                )

            st.divider()
            submitted = st.form_submit_button(
                t("Generate ST-Compliant Energy Audit Report", "Jana Laporan Audit Tenaga Patuh ST"),
                use_container_width=True
            )

        if submitted:
            if not site_name:
                st.error(t("Please enter building/site name.", "Sila masukkan nama bangunan/tapak."))
            else:
                # Build load apportioning chart
                load_labels = []
                load_values = []
                load_map = [
                    (t("HVAC/Chiller", "HVAC/Chiller"), load_hvac),
                    (t("Lighting", "Pencahayaan"), load_lighting),
                    ("AHU+FCU", load_ahu),
                    (t("Equipment", "Peralatan"), load_equipment),
                    (t("Lifts", "Lif"), load_lifts),
                    (t("Pumps", "Pam"), load_pumps),
                    (t("Others", "Lain-lain"), load_others),
                ]
                for label, val in load_map:
                    if val > 0:
                        load_labels.append(label)
                        load_values.append(val)

                if load_labels:
                    st.subheader(t("4.1 End-Use Load Apportioning Chart", "4.1 Carta Pengagihan Beban Penggunaan Akhir"))
                    fig_load = plot_appliance_pie(load_labels, load_values,
                        t("Annual Electricity Consumption by End-Use (%)", "Penggunaan Elektrik Tahunan mengikut Penggunaan Akhir (%)"))
                    st.pyplot(fig_load)
                    plt.close()

                with st.spinner(t("Generating ST-compliant report...", "Menjana laporan patuh ST...")):
                    try:
                        total_energy = elec_kwh + gas_kwh
                        total_cost = elec_cost + gas_cost
                        bei = round(elec_kwh / floor_area, 1) if floor_area > 0 else 0
                        carbon = round((elec_kwh * 0.585) / 1000, 1)
                        yoy = round(((elec_kwh - prev_elec_kwh) / prev_elec_kwh * 100), 1) if prev_elec_kwh > 0 else 0

                        tools_used = []
                        if tool_clamp: tools_used.append("Clamp Amp Meter")
                        if tool_lux: tools_used.append("Lux Meter")
                        if tool_logger: tools_used.append("kW/kVA Data Logger")
                        if tool_thermo: tools_used.append("Thermometer")
                        if tool_hygro: tools_used.append("Hygrometer")
                        if tool_anemo: tools_used.append("Anemometer")
                        if tool_co2: tools_used.append("CO/CO2 Meter")
                        if tool_pq: tools_used.append("Power Quality Analyser")

                        # Malaysian BEI benchmarks by building type
                        bei_benchmarks = {
                            "Office": "150-250 kWh/m2/yr",
                            "Factory/Industrial": "100-400 kWh/m2/yr",
                            "Retail/Shopping": "300-500 kWh/m2/yr",
                            "Hospital": "300-500 kWh/m2/yr",
                            "School/University": "80-150 kWh/m2/yr",
                            "Hotel": "250-400 kWh/m2/yr",
                            "Warehouse": "50-150 kWh/m2/yr",
                        }
                        benchmark = bei_benchmarks.get(building_type, "150-300 kWh/m2/yr")

                        lang_instruction = "Write the report in Bahasa Malaysia." if lang == "Bahasa Malaysia" else "Write the report in English."

                        # Convert kWh to GJ for ST GP/ST/No.49/2024 compliance (1 kWh = 0.0036 GJ)
                        elec_gj = round(elec_kwh * 0.0036, 1)
                        prev_elec_gj = round(prev_elec_kwh * 0.0036, 1)
                        gas_gj = round(gas_kwh * 0.0036, 1)
                        total_energy_gj = round(elec_gj + gas_gj, 1)
                        # Energy Intensity Performance (BEI) in GJ/m2 for GP/ST/No.49/2024
                        bei_gj = round(elec_gj / floor_area, 4) if floor_area > 0 else 0

                        prompt = (
                            lang_instruction + "\n\n"
                            "Generate a complete, professional Energy Audit Report strictly following the structure "
                            "and requirements of Suruhanjaya Tenaga Guidelines on Energy Audit Report "
                            "[GP/ST/No.49/2024], issued under the Energy Efficiency and Conservation Act 2024 [Act 861].\n\n"

                            "=== FACILITY DETAILS ===\n"
                            "Facility Name: " + site_name + "\n"
                            "Facility Type / Sector: " + building_type + " (Commercial Sector)\n"
                            "Address: " + address + "\n"
                            "Person in Charge / Owner: " + owner_name + "\n"
                            "Number of Employees: " + str(num_staff) + "\n"
                            "Building Age: " + str(building_age) + " years\n"
                            "Gross Floor Area (GFA): " + str(floor_area) + " m2\n"
                            "Air-Conditioned Area: " + str(ac_percent) + "% of GFA\n"
                            "Number of Blocks: " + str(num_blocks) + "\n"
                            "Operating Hours: " + operating_hours + "\n\n"

                            "=== REGISTERED ENERGY AUDITOR (REA) DETAILS ===\n"
                            "REA Name: " + auditor_name + "\n"
                            "REA Certificate of Registration Number: " + reem_number + "\n"
                            "Audit Date: " + str(audit_date) + "\n"
                            "Scope of Audit (Systems Covered): " + ", ".join(audit_scope) + "\n"
                            "Measurement Tools Used: " + ", ".join(tools_used) + "\n\n"

                            "=== ENERGY / ENERGY RESOURCES CONSUMPTION (BASELINE PERIOD) ===\n"
                            "TNB Account Number: " + account_number + "\n"
                            "Electricity Tariff: " + tariff + " | Voltage Level: " + voltage_level + "\n"
                            "Annual Electricity Consumption: " + str(elec_kwh) + " kWh = " + str(elec_gj) + " GJ\n"
                            "Annual Electricity Cost: RM " + str(elec_cost) + "\n"
                            "Previous Year Electricity: " + str(prev_elec_kwh) + " kWh = " + str(prev_elec_gj) + " GJ\n"
                            "Year-on-Year Change: " + str(yoy) + "%\n"
                            "Maximum Demand: " + str(peak_demand) + " kW | Power Factor: " + str(power_factor) + "\n"
                            "Gas Consumption: " + str(gas_kwh) + " kWh = " + str(gas_gj) + " GJ (RM " + str(gas_cost) + ")\n"
                            "Total Energy Consumption: " + str(total_energy_gj) + " GJ\n"
                            "Total Energy Cost: RM " + str(total_cost) + "\n\n"

                            "=== ENERGY INTENSITY PERFORMANCE (COMMERCIAL SECTOR) ===\n"
                            "BEI (Building Energy Intensity): " + str(bei) + " kWh/m2/yr = " + str(bei_gj) + " GJ/m2/yr\n"
                            "Malaysian Benchmark for " + building_type + ": " + benchmark + "\n"
                            "Carbon Footprint: " + str(carbon) + " tCO2/yr (Malaysian grid emission factor: 0.585 kgCO2/kWh)\n\n"

                            "=== SIGNIFICANT ENERGY USE (SEU) — LOAD APPORTIONING ===\n"
                            "HVAC/Chiller: " + str(load_hvac) + "% | Lighting: " + str(load_lighting) + "% | AHU+FCU: " + str(load_ahu) + "%\n"
                            "Office/Process Equipment: " + str(load_equipment) + "% | Lifts: " + str(load_lifts) + "% | Pumps: " + str(load_pumps) + "% | Others: " + str(load_others) + "%\n\n"

                            "=== DESCRIPTION OF SYSTEMS / EQUIPMENT AUDITED ===\n"
                            "Main Incoming Electricity Supply: " + main_incoming_desc + "\n"
                            "Lighting System (SEU): " + lighting_desc + "\n"
                            "Air Conditioning System (SEU): " + ac_desc + "\n"
                            "Other Electrical Equipment / Systems: " + other_equipment + "\n\n"

                            "=== OBSERVATION AND FINDINGS ===\n"
                            "Main Incoming Findings: " + main_findings + "\n"
                            "Lighting System Findings: " + lighting_findings + "\n"
                            "Air Conditioning System Findings: " + ac_findings + "\n"
                            "Other Equipment Findings: " + other_findings + "\n"
                            "Key Anomalies / Issues Observed: " + anomalies + "\n\n"

                            "=== ENERGY SAVING MEASURES (ESM) IDENTIFIED ===\n"
                            "No-Cost / Low-Cost ESMs: " + ecm_no_cost + "\n"
                            "Medium-Cost ESMs: " + ecm_medium_cost + "\n"
                            "High-Cost ESMs: " + ecm_high_cost + "\n"
                            "Additional Notes / Assumptions: " + additional_notes + "\n\n"

                            "---\n"
                            "GENERATE THE FULL ENERGY AUDIT REPORT USING EXACTLY THESE SECTIONS "
                            "as specified in GP/ST/No.49/2024 Section 4.1:\n\n"

                            "A. COVER PAGE\n"
                            "   Title: 'ENERGY AUDIT REPORT FOR [FACILITY NAME]'\n"
                            "   Include: Facility name, full address, REA name, REA Certificate of Registration Number.\n\n"

                            "B. DECLARATION\n"
                            "   Include the REA declaration statement confirming accuracy, compliance with GP/ST/No.49/2024, "
                            "and confidentiality obligation. Include placeholder for REA signature, date, and Facility Representative acknowledgment.\n\n"

                            "C. EXECUTIVE SUMMARY\n"
                            "   Per clause 4.1.4 of GP/ST/No.49/2024, include:\n"
                            "   - Objectives of the energy audit\n"
                            "   - Scope of the energy audit\n"
                            "   - Summary of systems/equipment audited\n"
                            "   - Baseline period energy summary table (per Table 2 format — commercial sector):\n"
                            "     Columns: Energy Type | Account No. | Amount (kWh) | Amount (GJ)\n"
                            "     Variables row: GFA = " + str(floor_area) + " m2\n"
                            "     Energy Intensity Performance: " + str(bei_gj) + " GJ/m2\n"
                            "   - Load apportioning summary\n"
                            "   - ESM recommendation summary table (per Table 3 format):\n"
                            "     Three sub-tables: No/Low Cost | Medium Cost | High Cost\n"
                            "     Columns: Category | Type | Description | Est. Yearly Savings (GJ) | Est. Yearly Savings Cost (MYR) | Est. Investment Cost (MYR) | Est. Simple Payback Period (Years)\n\n"

                            "D. INTRODUCTION\n"
                            "   Per clause 4.1.7, include:\n"
                            "   - Basic facility information: location, business activities, number of employees, sector (Commercial), subsector (" + building_type + ")\n"
                            "   - Energy management system review (energy matrix if available)\n"
                            "   - Summary from previous energy audit (if any) or state 'First audit'\n"
                            "   - For commercial sector: GFA (" + str(floor_area) + " m2), air-conditioned area (" + str(ac_percent) + "% of GFA), historical energy consumption trend\n"
                            "   - Brief description of all energy/energy resources consumed\n"
                            "   - Constraints faced during the audit\n"
                            "   - Justification of audit scope\n\n"

                            "E. ENERGY AUDIT METHODOLOGY\n"
                            "   Per clause 4.1.8, include:\n"
                            "   - Chronology: initial discussions, data collection dates, data analysis, ESM identification, report writing\n"
                            "   - List of measurement tools used (with note that tools are calibrated every 2 years per ST requirement):\n"
                            "     " + ", ".join(tools_used) + "\n\n"

                            "F. DETAILS OF OPERATION OF THE FACILITY\n"
                            "   Describe facility function, operation hours (" + operating_hours + "), types of equipment/machinery, "
                            "and which equipment/systems are the Significant Energy Uses (SEUs).\n\n"

                            "G. DESCRIPTION OF THE EQUIPMENT OR SYSTEM AUDITED\n"
                            "   Per clause 4.1.9, include:\n"
                            "   G.1 Main Incoming Electricity Supply\n"
                            "       - Voltage level: " + voltage_level + "\n"
                            "       - Tariff: " + tariff + " | TNB Account: " + account_number + "\n"
                            "       - Single line diagram description (describe verbally since this is a text report)\n"
                            "       - Load profile analysis (minimum 7-day basis — describe pattern from data provided)\n"
                            "       - " + main_incoming_desc + "\n"
                            "   G.2 Identification of SEU for Electrical Energy\n"
                            "       - Methodology for identifying SEU (Pareto / load apportioning)\n"
                            "       - Lighting System: " + lighting_desc + "\n"
                            "       - Air Conditioning System: " + ac_desc + "\n"
                            "       - Other Equipment: " + other_equipment + "\n\n"

                            "H. DESCRIPTION OF BASELINE\n"
                            "   Per clause 4.1.11, include:\n"
                            "   - Baseline period: minimum 12 months\n"
                            "   - Historical electricity consumption trend with cost breakdown:\n"
                            "     Annual electricity: " + str(elec_kwh) + " kWh (" + str(elec_gj) + " GJ) at RM " + str(elec_cost) + "\n"
                            "     Previous year: " + str(prev_elec_kwh) + " kWh (" + str(prev_elec_gj) + " GJ) | YoY change: " + str(yoy) + "%\n"
                            "   - Baseline regression analysis: describe relationship between energy consumption and relevant variables (GFA, operating hours)\n"
                            "   - Energy Intensity Performance (commercial sector): BEI = " + str(bei) + " kWh/m2/yr (" + str(bei_gj) + " GJ/m2)\n"
                            "   - Malaysian benchmark for " + building_type + ": " + benchmark + "\n\n"

                            "I. OBSERVATION AND FINDINGS\n"
                            "   Per clause 4.1.14, include:\n"
                            "   I.1 Load Apportioning\n"
                            "       Describe distribution of total electrical energy among SEUs:\n"
                            "       HVAC/Chiller " + str(load_hvac) + "% | Lighting " + str(load_lighting) + "% | AHU+FCU " + str(load_ahu) + "% | "
                            "Equipment " + str(load_equipment) + "% | Lifts " + str(load_lifts) + "% | Pumps " + str(load_pumps) + "% | Others " + str(load_others) + "%\n"
                            "       Compare to typical commercial building benchmarks.\n"
                            "   I.2 Energy Supply and Consumption Analysis\n"
                            "       - Load factor, maximum demand (" + str(peak_demand) + " kW), tariff suitability, power factor (" + str(power_factor) + ")\n"
                            "       - " + main_findings + "\n"
                            "   I.3 Lighting System Findings\n"
                            "       - Lux levels vs MS 1525 recommended levels, operation hours, control system, human behavior\n"
                            "       - " + lighting_findings + "\n"
                            "   I.4 Air Conditioning System Findings\n"
                            "       - Temperature setting, operation hours, control system, maintenance, COP, indoor air quality\n"
                            "       - " + ac_findings + "\n"
                            "   I.5 Other Electrical Equipment Findings\n"
                            "       - " + other_findings + "\n"
                            "   I.6 Key Anomalies Observed\n"
                            "       - " + anomalies + "\n\n"

                            "J. ANALYSIS AND IDENTIFICATION OF ESM\n"
                            "   Per clause 4.1.16 and 4.1.17, present findings and ESM in three cost-tier tables.\n"
                            "   For EACH ESM provide: Category | Type | Description | Method/Assumptions | "
                            "Est. Yearly Savings (GJ) | Est. Yearly Savings Cost (MYR) | Est. Investment Cost (MYR) | Simple Payback (Years) | Carbon Reduction (tCO2/yr)\n"
                            "   Also include: equivalent carbon emission reduction per ESM (grid factor 0.585 kgCO2/kWh).\n\n"
                            "   No-Cost / Low-Cost ESMs (immediate implementation recommended):\n"
                            "   " + ecm_no_cost + "\n\n"
                            "   Medium-Cost ESMs:\n"
                            "   " + ecm_medium_cost + "\n\n"
                            "   High-Cost ESMs:\n"
                            "   " + ecm_high_cost + "\n\n"
                            "   All savings calculations must state assumptions clearly per clause 4.1.17.\n\n"

                            "K. ESM IMPROVEMENT PLAN\n"
                            "   Per clause 4.1.18, include:\n"
                            "   - Prioritise No/Low Cost ESMs for immediate implementation\n"
                            "   - ESM prioritisation strategy (e.g. based on ROI / simple payback)\n"
                            "   - Proposed action plan with estimated timeline for each ESM\n"
                            "   - Available financing options or government incentives (e.g. PEMANDU, GreenTech Malaysia, ST incentives)\n\n"

                            "APPENDICES (list only, do not generate full tables):\n"
                            "   Appendix A: Lighting System Data Collection Form\n"
                            "   Appendix B: Air Conditioning System Data Collection Form\n"
                            "   Appendix C: Measurement Tool Calibration Records\n\n"

                            "---\n"
                            "MANDATORY COMPLIANCE RULES (GP/ST/No.49/2024):\n"
                            "- Use 'ESM' (Energy Saving Measure) — NOT 'ECM'\n"
                            "- Use 'REA' (Registered Energy Auditor) — NOT 'REEM'\n"
                            "- Primary energy unit is GJ; always provide kWh-to-GJ conversion (1 kWh = 0.0036 GJ)\n"
                            "- For commercial sector: use BEI (GJ/m2) as Energy Intensity Performance indicator\n"
                            "- ESM savings must be presented in GJ/year AND MYR/year\n"
                            "- All costs in MYR (Malaysian Ringgit)\n"
                            "- Carbon emission factor: 0.585 kgCO2/kWh (Malaysian national grid)\n"
                            "- Reference Act 861, GP/ST/No.49/2024, MS 1525, and TNB tariff schedule\n"
                            "- Be specific with numbers, percentages, and payback calculations\n"
                            "- Additional notes: " + additional_notes
                        )

                        system = (
                            "You are a senior Registered Energy Auditor (REA) with 20 years of experience conducting "
                            "energy audits across commercial and industrial facilities in Malaysia. You are an expert in "
                            "Suruhanjaya Tenaga (ST) Guidelines on Energy Audit Report [GP/ST/No.49/2024], the Energy "
                            "Efficiency and Conservation Act 2024 [Act 861], TNB tariff schedules (Tariff A through E3), "
                            "MS 1525:2019 Code of Practice for Energy Efficiency and Use of Renewable Energy for "
                            "Non-Residential Buildings, GBI rating, and ISO 50001. "
                            "You produce professional, detailed, submission-ready energy audit reports fully compliant "
                            "with GP/ST/No.49/2024. You always use 'ESM' (not ECM), 'REA' (not REEM), express energy "
                            "in GJ (with kWh conversions), and present ESM recommendations in the three-tier cost "
                            "table format (No/Low Cost, Medium Cost, High Cost) as prescribed in the guideline. "
                            "Your savings calculations are always conservative, clearly stated with assumptions, "
                            "and include carbon emission reduction estimates."
                        )

                        with st.spinner(t("Claude is analysing building data and calling calculation tools...", "Claude sedang menganalisis data bangunan...")):
                            report = generate_report_agentic(prompt, system)

                        st.success(t("ST-Compliant Agentic Report Generated!", "Laporan Patuh ST Agentic Berjaya Dijana!"))
                        st.divider()

                        # Metrics dashboard
                        m1, m2, m3, m4, m5 = st.columns(5)
                        m1.metric(t("Total Energy Cost", "Jumlah Kos Tenaga"), "RM " + str(round(total_cost/1000, 1)) + "k/yr")
                        m2.metric(t("Annual Consumption", "Penggunaan Tahunan"), str(round(elec_kwh/1000, 1)) + " MWh/yr")
                        m3.metric("BEI", str(bei) + " kWh/m2/yr")
                        m4.metric(t("Carbon", "Karbon"), str(carbon) + " tCO2/yr")
                        m5.metric(t("YoY Change", "Perubahan YoY"), str(yoy) + "%",
                                  delta_color="inverse" if yoy > 0 else "normal")

                        st.divider()
                        st.caption(t(
                            "Report generated per Suruhanjaya Tenaga Guidelines on Energy Audit Report [GP/ST/No.49/2024] | Energy Efficiency and Conservation Act 2024 [Act 861] | REA Compliant",
                            "Laporan dijana mengikut Garis Panduan Laporan Audit Tenaga Suruhanjaya Tenaga [GP/ST/No.49/2024] | Akta Kecekapan dan Pemuliharaan Tenaga 2024 [Akta 861] | Patuh REA"
                        ))
                        st.markdown(report)
                        st.divider()

                        col_dl, col_pdf, col_wa = st.columns(3)
                        with col_dl:
                            st.download_button(
                                t("Download TXT Report", "Muat Turun Laporan TXT"),
                                data=report,
                                file_name=site_name.replace(" ", "_") + "_ST_Energy_Audit_Report.txt",
                                mime="text/plain",
                                use_container_width=True
                            )
                        with col_pdf:
                            with st.spinner(t("Building PDF...", "Membina PDF...")):
                                try:
                                    metrics_pdf = {
                                        "Total Cost": "RM " + str(round(total_cost/1000,1)) + "k/yr",
                                        "Consumption": str(round(elec_kwh/1000,1)) + " MWh/yr",
                                        "BEI": str(bei) + " kWh/m2/yr",
                                        "Carbon": str(carbon) + " tCO2/yr",
                                        "YoY": str(yoy) + "%",
                                    }
                                    pdf_bytes = generate_pdf(
                                        report, "Electrical Energy Audit Report", site_name,
                                        metrics_dict=metrics_pdf,
                                        fig=fig_load if load_labels else None
                                    )
                                    st.download_button(
                                        t("Download PDF Report", "Muat Turun Laporan PDF"),
                                        data=pdf_bytes,
                                        file_name=site_name.replace(" ", "_") + "_ST_Energy_Audit_Report.pdf",
                                        mime="application/pdf",
                                        use_container_width=True
                                    )
                                except Exception as pdf_err:
                                    st.error("PDF error: " + str(pdf_err))
                        with col_wa:
                            st.markdown("**" + t("Share via WhatsApp", "Kongsi melalui WhatsApp") + "**")
                            whatsapp_share(report, t("Energy Audit Report: ", "Laporan Audit Tenaga: ") + site_name)

                    except Exception as e:
                        st.error(t("Error: ", "Ralat: ") + str(e))

    else:
        st.subheader(t("Domestic / Residential Energy Analysis", "Analisis Tenaga Domestik / Kediaman"))
        with st.form("domestic_form"):
            col1, col2 = st.columns(2)
            months = ["January","February","March","April","May","June",
                      "July","August","September","October","November","December"]
            with col1:
                st.subheader(t("Home Information", "Maklumat Rumah"))
                owner_name = st.text_input(t("Your Name", "Nama Anda"), value=extracted.get("customer_name", ""))
                address = st.text_input(t("Address", "Alamat"), value=str(extracted.get("address", "")))
                account_number = st.text_input(t("TNB Account Number", "Nombor Akaun TNB"), value=str(extracted.get("account_number", "")))
                home_type = st.selectbox(t("Home Type", "Jenis Rumah"),
                    ["Terrace House","Semi-Detached","Bungalow","Apartment / Condo","Flat"])
                home_size = st.number_input(t("Home Size (m2)", "Saiz Rumah (m2)"), min_value=0, value=100)
                num_occupants = st.number_input(t("Number of Occupants", "Bilangan Penghuni"), min_value=1, value=4)
                state = st.selectbox(t("State", "Negeri"), [
                    "Selangor","Kuala Lumpur","Johor","Penang","Perak",
                    "Kedah","Kelantan","Terengganu","Pahang","Negeri Sembilan",
                    "Melaka","Sabah","Sarawak","Putrajaya","Labuan"])
            with col2:
                st.subheader(t("Monthly Bills (Last 12 Months)", "Bil Bulanan (12 Bulan Lepas)"))
                monthly_bills = []
                monthly_kwh = []
                col_a, col_b = st.columns(2)
                for i, month in enumerate(months):
                    if i < 6:
                        with col_a:
                            bill = st.number_input(month + " RM", min_value=0.0,
                                value=float(extracted.get("current_amount", 0)) if i == 0 else 0.0, key="bill_" + str(i))
                            kwh = st.number_input(month + " kWh", min_value=0,
                                value=int(float(extracted.get("current_kwh", 0))) if i == 0 else 0, key="kwh_" + str(i))
                    else:
                        with col_b:
                            bill = st.number_input(month + " RM", min_value=0.0, value=0.0, key="bill_" + str(i))
                            kwh = st.number_input(month + " kWh", min_value=0, value=0, key="kwh_" + str(i))
                    monthly_bills.append(bill)
                    monthly_kwh.append(kwh)
            st.subheader(t("Appliances", "Peralatan"))
            col5, col6 = st.columns(2)
            with col5:
                num_aircon = st.number_input(t("Number of Air Conditioners", "Bilangan Penghawa Dingin"), min_value=0, value=2)
                aircon_hours = st.number_input(t("Avg AC usage per day (hours)", "Purata penggunaan AC sehari (jam)"), min_value=0, value=8)
                has_water_heater = st.checkbox(t("Electric Water Heater", "Pemanas Air Elektrik"), value=True)
                has_dryer = st.checkbox(t("Clothes Dryer", "Pengering Baju"))
            with col6:
                num_fridge = st.number_input(t("Number of Refrigerators", "Bilangan Peti Sejuk"), min_value=0, value=1)
                has_washing_machine = st.checkbox(t("Washing Machine", "Mesin Basuh"), value=True)
                has_tv = st.checkbox(t("TV and Entertainment", "TV dan Hiburan"), value=True)
                has_ev = st.checkbox(t("EV Charger", "Pengecas EV"))
            interested_solar = st.radio(
                t("Interested in solar?", "Berminat dengan solar?"),
                [t("Yes, show me solar options", "Ya, tunjukkan pilihan solar"),
                 t("No thanks", "Tidak, terima kasih")], horizontal=True)
            current_issues = st.text_area(t("Any concerns about your bill?", "Ada kebimbangan tentang bil anda?"), height=80)
            st.divider()
            submitted_domestic = st.form_submit_button(t("Generate Home Energy Report", "Jana Laporan Tenaga Rumah"), use_container_width=True)

        if submitted_domestic:
            if not owner_name:
                st.error(t("Please enter your name.", "Sila masukkan nama anda."))
            else:
                if any(k > 0 for k in monthly_kwh):
                    st.subheader(t("Your Energy Charts", "Carta Tenaga Anda"))
                    fig = plot_monthly_chart(months, monthly_kwh, monthly_bills, t("Monthly Energy Usage", "Penggunaan Tenaga Bulanan"))
                    st.pyplot(fig)
                    plt.close()
                    appliance_labels = []
                    appliance_kwh = []
                    if num_aircon > 0:
                        appliance_labels.append(t("Air Con", "Penghawa Dingin"))
                        appliance_kwh.append(num_aircon * aircon_hours * 1.5 * 30)
                    if num_fridge > 0:
                        appliance_labels.append(t("Fridge", "Peti Sejuk"))
                        appliance_kwh.append(num_fridge * 100)
                    if has_water_heater:
                        appliance_labels.append(t("Water Heater", "Pemanas Air"))
                        appliance_kwh.append(90)
                    if has_washing_machine:
                        appliance_labels.append(t("Washing Machine", "Mesin Basuh"))
                        appliance_kwh.append(30)
                    if has_tv:
                        appliance_labels.append("TV")
                        appliance_kwh.append(45)
                    if has_dryer:
                        appliance_labels.append(t("Dryer", "Pengering"))
                        appliance_kwh.append(60)
                    if has_ev:
                        appliance_labels.append("EV")
                        appliance_kwh.append(120)
                    avg_monthly = sum(monthly_kwh) / max(1, sum(1 for k in monthly_kwh if k > 0))
                    remaining = max(0, avg_monthly - sum(appliance_kwh))
                    if remaining > 0:
                        appliance_labels.append(t("Others", "Lain-lain"))
                        appliance_kwh.append(remaining)
                    if appliance_labels:
                        fig2 = plot_appliance_pie(appliance_labels, appliance_kwh, t("Estimated Appliance Energy Share", "Anggaran Bahagian Tenaga Peralatan"))
                        st.pyplot(fig2)
                        plt.close()

                with st.spinner(t("Analysing your home energy...", "Menganalisis tenaga rumah anda...")):
                    try:
                        total_annual_kwh = sum(monthly_kwh)
                        total_annual_cost = sum(monthly_bills)
                        avg_monthly_kwh = round(total_annual_kwh / 12, 1)
                        avg_monthly_cost = round(total_annual_cost / 12, 1)
                        max_bill = max(monthly_bills) if any(b > 0 for b in monthly_bills) else 0
                        max_month = months[monthly_bills.index(max_bill)] if max_bill > 0 else "N/A"
                        monthly_data = ""
                        for i, month in enumerate(months):
                            if monthly_kwh[i] > 0:
                                monthly_data += month + ": " + str(monthly_kwh[i]) + " kWh, RM " + str(monthly_bills[i]) + "\n"
                        lang_instruction = "Write the report in Bahasa Malaysia." if lang == "Bahasa Malaysia" else "Write the report in English."
                        prompt = (
                            lang_instruction + "\n\n"
                            "Generate a friendly home energy analysis report.\n\n"
                            "Name: " + owner_name + " | Home: " + home_type + " | Size: " + str(home_size) + "m2 | Occupants: " + str(num_occupants) + " | State: " + state + "\n"
                            "Monthly data:\n" + monthly_data +
                            "Annual: " + str(total_annual_kwh) + " kWh, RM " + str(total_annual_cost) + "\n"
                            "Avg monthly: " + str(avg_monthly_kwh) + " kWh, RM " + str(avg_monthly_cost) + "\n"
                            "Highest: RM " + str(max_bill) + " in " + max_month + "\n"
                            "ACs: " + str(num_aircon) + " (" + str(aircon_hours) + "hrs/day), Fridge: " + str(num_fridge) +
                            ", WaterHeater: " + str(has_water_heater) + ", Washer: " + str(has_washing_machine) +
                            ", Dryer: " + str(has_dryer) + ", TV: " + str(has_tv) + ", EV: " + str(has_ev) + "\n"
                            "Concerns: " + current_issues + "\nSolar: " + interested_solar + "\n\n"
                            "Sections:\n"
                            "1.YOUR ENERGY SUMMARY (vs avg Malaysian 250-350 kWh/month, cost per person)\n"
                            "2.APPLIANCE ENERGY BREAKDOWN (cost and % per appliance)\n"
                            "3.TNB TARIFF A ANALYSIS (tiers, which tier, how to save by dropping a tier)\n"
                            "4.ENERGY SAVING TIPS (8+ tips with RM savings and Easy/Medium/Hard rating)\n"
                            "5.SOLAR RECOMMENDATION (only if interested - kWp, cost, payback, NEM, SEDA)\n"
                            "6.YOUR ACTION PLAN (This week free / This month under RM200 / This year)\n\n"
                            "Friendly language. RM currency. Specific savings amounts."
                        )
                        system = "You are a friendly Malaysian energy advisor helping homeowners reduce electricity bills. Expert in TNB Tariff A and Malaysian household energy patterns."
                        report = generate_report(prompt, system)
                        st.success(t("Your Home Energy Report is Ready!", "Laporan Tenaga Rumah Anda Sedia!"))
                        st.divider()
                        m1, m2, m3, m4 = st.columns(4)
                        m1.metric(t("Annual Cost", "Kos Tahunan"), "RM " + str(round(total_annual_cost)))
                        m2.metric(t("Annual Usage", "Penggunaan Tahunan"), str(total_annual_kwh) + " kWh")
                        m3.metric(t("Monthly Avg", "Purata Bulanan"), "RM " + str(avg_monthly_cost))
                        m4.metric(t("Highest Month", "Bulan Tertinggi"), max_month)
                        st.divider()
                        st.markdown(report)
                        st.divider()
                        col_dl, col_pdf, col_wa = st.columns(3)
                        with col_dl:
                            st.download_button(t("Download TXT Report", "Muat Turun Laporan TXT"), data=report,
                                file_name=owner_name.replace(" ", "_") + "_Home_Energy_Report.txt", mime="text/plain", use_container_width=True)
                        with col_pdf:
                            with st.spinner(t("Building PDF...", "Membina PDF...")):
                                try:
                                    dom_metrics = {
                                        "Annual Cost": "RM " + str(round(total_annual_cost)),
                                        "Annual Usage": str(total_annual_kwh) + " kWh",
                                        "Monthly Avg": "RM " + str(avg_monthly_cost),
                                        "Highest Month": max_month,
                                    }
                                    pdf_bytes = generate_pdf(
                                        report, "Home Energy Analysis Report", owner_name,
                                        metrics_dict=dom_metrics
                                    )
                                    st.download_button(
                                        t("Download PDF Report", "Muat Turun Laporan PDF"),
                                        data=pdf_bytes,
                                        file_name=owner_name.replace(" ", "_") + "_Home_Energy_Report.pdf",
                                        mime="application/pdf",
                                        use_container_width=True
                                    )
                                except Exception as pdf_err:
                                    st.error("PDF error: " + str(pdf_err))
                        with col_wa:
                            st.markdown("**" + t("Share via WhatsApp", "Kongsi melalui WhatsApp") + "**")
                            whatsapp_share(report, t("Home Energy Report: ", "Laporan Tenaga Rumah: ") + owner_name)
                    except Exception as e:
                        st.error(t("Error: ", "Ralat: ") + str(e))


# ===============================================
# PAGE 2: MULTI-SITE COMPARISON
# ===============================================
elif page == t("Multi-Site Comparison", "Perbandingan Pelbagai Tapak"):
    st.title(t("Multi-Site Energy Comparison", "Perbandingan Tenaga Pelbagai Tapak"))
    st.divider()
    num_sites = st.number_input(t("How many sites to compare?", "Berapa tapak untuk dibandingkan?"), min_value=2, max_value=6, value=3)
    sites_data = []
    cols = st.columns(int(num_sites))
    for i, col in enumerate(cols):
        with col:
            st.subheader(t("Site", "Tapak") + " " + str(i + 1))
            name = st.text_input(t("Site Name", "Nama Tapak"), key="site_name_" + str(i), placeholder="e.g. HQ Office")
            area = st.number_input(t("Floor Area (m2)", "Keluasan (m2)"), min_value=1, value=1000, key="area_" + str(i))
            kwh = st.number_input(t("Annual kWh", "kWh Tahunan"), min_value=0, value=100000, key="kwh_" + str(i))
            cost = st.number_input(t("Annual Cost (RM)", "Kos Tahunan (RM)"), min_value=0, value=50000, key="cost_" + str(i))
            building = st.selectbox(t("Type", "Jenis"), ["Office","Factory","Retail","Other"], key="type_" + str(i))
            sites_data.append({"name": name or ("Site " + str(i+1)), "area": area, "kwh": kwh, "cost": cost, "type": building})

    if st.button(t("Compare Sites", "Bandingkan Tapak"), use_container_width=True):
        with st.spinner(t("Comparing sites...", "Membandingkan tapak...")):
            try:
                site_names = [s["name"] for s in sites_data]
                secs = [round(s["kwh"] / s["area"], 1) for s in sites_data]
                costs_per_m2 = [round(s["cost"] / s["area"], 1) for s in sites_data]
                fig, axes = plt.subplots(1, 3, figsize=(14, 4))
                fig.patch.set_facecolor('#0e1117')
                chart_data = [
                    ([s["kwh"]/1000 for s in sites_data], t("Annual Consumption (MWh)", "Penggunaan (MWh)"), '#2E75B6'),
                    (secs, t("BEI / SEC (kWh/m²/yr)", "BEI / SEC (kWh/m²/thn)"), '#E8A838'),
                    (costs_per_m2, t("Cost per m2 (RM)", "Kos per m2 (RM)"), '#4CAF50'),
                ]
                for ax, (data, title, color) in zip(axes, chart_data):
                    ax.set_facecolor('#0e1117')
                    ax.tick_params(colors='white', labelsize=8)
                    ax.spines['bottom'].set_color('#444')
                    ax.spines['left'].set_color('#444')
                    ax.spines['top'].set_visible(False)
                    ax.spines['right'].set_visible(False)
                    bars = ax.bar(site_names, data, color=color, alpha=0.85)
                    ax.set_title(title, color='white', fontsize=10)
                    for bar, val in zip(bars, data):
                        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() * 1.02, str(val), ha='center', color='white', fontsize=8)
                plt.tight_layout()
                st.pyplot(fig)
                plt.close()
                sites_text = ""
                for s in sites_data:
                    bei_sec = round(s["kwh"] / s["area"], 1)
                    gj = round(s["kwh"] * 0.0036, 1)
                    sites_text += (s["name"] + ": " + s["type"] + ", " + str(s["area"]) + " m2, "
                        + str(s["kwh"]) + " kWh/yr (" + str(gj) + " GJ/yr), RM " + str(s["cost"])
                        + "/yr, BEI/SEC=" + str(bei_sec) + " kWh/m2/yr\n")
                lang_instruction = "Write in Bahasa Malaysia." if lang == "Bahasa Malaysia" else "Write in English."
                prompt = (lang_instruction + "\n\nCompare these sites per Suruhanjaya Tenaga GP/ST/No.49/2024 guidelines:\n\n" + sites_text +
                    "\nProvide:\n"
                    "1. RANKING — by BEI (commercial) / SEC (industrial) from best to worst\n"
                    "2. BENCHMARKING — vs Malaysian building benchmarks (MS 1525, ST guidelines)\n"
                    "3. BEST PERFORMER — what they are doing right\n"
                    "4. WORST PERFORMER — specific issues and root causes\n"
                    "5. SITE-SPECIFIC RECOMMENDATIONS — list ESMs (Energy Saving Measures) for each site\n"
                    "6. POTENTIAL SAVINGS — in GJ/year AND MYR/year per site\n"
                    "Use MYR currency. Express energy savings in both kWh and GJ (1 kWh = 0.0036 GJ). "
                    "Use 'ESM' not 'ECM'. Carbon factor: 0.585 kgCO2/kWh.")
                system = "You are a senior Malaysian energy benchmarking expert and Registered Energy Auditor (REA) with expertise in Suruhanjaya Tenaga GP/ST/No.49/2024, MS 1525:2019, and the Energy Efficiency and Conservation Act 2024 [Act 861]. You always use ESM (not ECM), express savings in GJ and MYR, and apply BEI for commercial and SEC for industrial facilities."
                report = generate_report(prompt, system)
                st.divider()
                st.markdown(report)
                st.divider()
                col_dl, col_pdf, col_wa = st.columns(3)
                with col_dl:
                    st.download_button(t("Download TXT Report", "Muat Turun Laporan TXT"), data=report,
                        file_name="Multi_Site_Comparison.txt", mime="text/plain", use_container_width=True)
                with col_pdf:
                    with st.spinner(t("Building PDF...", "Membina PDF...")):
                        try:
                            pdf_bytes = generate_pdf(
                                report, "Multi-Site Energy Comparison Report", "Energy Audit",
                            )
                            st.download_button(
                                t("Download PDF Report", "Muat Turun Laporan PDF"),
                                data=pdf_bytes,
                                file_name="Multi_Site_Comparison.pdf",
                                mime="application/pdf",
                                use_container_width=True
                            )
                        except Exception as pdf_err:
                            st.error("PDF error: " + str(pdf_err))
                with col_wa:
                    st.markdown("**" + t("Share via WhatsApp", "Kongsi melalui WhatsApp") + "**")
                    whatsapp_share(report, t("Multi-Site Energy Comparison", "Perbandingan Tenaga Pelbagai Tapak"))
            except Exception as e:
                st.error(t("Error: ", "Ralat: ") + str(e))


# ===============================================
# PAGE 3: CARBON CALCULATOR
# ===============================================
elif page == t("Carbon Calculator", "Kalkulator Karbon"):
    st.title(t("Carbon Footprint Calculator", "Kalkulator Jejak Karbon"))
    st.divider()
    col1, col2 = st.columns(2)
    with col1:
        st.subheader(t("Energy Sources", "Sumber Tenaga"))
        org_name = st.text_input(t("Organisation / Site Name", "Nama Organisasi / Tapak"))
        report_year = st.number_input(t("Reporting Year", "Tahun Laporan"), min_value=2020, max_value=2030, value=2024)
        elec_kwh_carbon = st.number_input(t("Annual Electricity (kWh)", "Elektrik Tahunan (kWh)"), min_value=0, value=100000)
        gas_kwh_carbon = st.number_input(t("Annual Natural Gas (kWh)", "Gas Asli Tahunan (kWh)"), min_value=0, value=0)
        diesel_litres = st.number_input(t("Annual Diesel (litres)", "Diesel Tahunan (liter)"), min_value=0, value=0)
        petrol_litres = st.number_input(t("Annual Petrol (litres)", "Petrol Tahunan (liter)"), min_value=0, value=0)
    with col2:
        st.subheader(t("Transport and Waste", "Pengangkutan dan Sisa"))
        flights_hours = st.number_input(t("Business Flights (hours/year)", "Penerbangan (jam/tahun)"), min_value=0, value=0)
        company_cars_km = st.number_input(t("Company Vehicle Travel (km/year)", "Kenderaan Syarikat (km/tahun)"), min_value=0, value=0)
        waste_tonnes = st.number_input(t("Waste to Landfill (tonnes/year)", "Sisa Pelupusan (tan/tahun)"), min_value=0, value=0)
        water_m3 = st.number_input(t("Water Consumption (m3/year)", "Penggunaan Air (m3/tahun)"), min_value=0, value=0)
        num_employees = st.number_input(t("Number of Employees", "Bilangan Pekerja"), min_value=1, value=50)

    if st.button(t("Calculate Carbon Footprint", "Kira Jejak Karbon"), use_container_width=True):
        with st.spinner(t("Calculating...", "Mengira...")):
            try:
                elec_em = elec_kwh_carbon * 0.000585
                gas_em = gas_kwh_carbon * 0.000184
                diesel_em = diesel_litres * 0.00268
                petrol_em = petrol_litres * 0.00231
                flight_em = flights_hours * 0.255
                car_em = company_cars_km * 0.000171
                waste_em = waste_tonnes * 0.467
                water_em = water_m3 * 0.000344
                total_em = elec_em + gas_em + diesel_em + petrol_em + flight_em + car_em + waste_em + water_em
                per_emp = round(total_em / num_employees, 2)
                st.divider()
                m1, m2, m3, m4 = st.columns(4)
                m1.metric(t("Total Emissions", "Jumlah Pelepasan"), str(round(total_em, 2)) + " tCO2e/yr")
                m2.metric(t("Per Employee", "Per Pekerja"), str(per_emp) + " tCO2e/yr")
                m3.metric(t("Scope 1 (Direct)", "Skop 1"), str(round(gas_em + diesel_em + petrol_em, 2)) + " tCO2e")
                m4.metric(t("Scope 2 (Electricity)", "Skop 2"), str(round(elec_em, 2)) + " tCO2e")
                emission_labels = []
                emission_values = []
                for label, val in [
                    (t("Electricity","Elektrik"), elec_em), (t("Natural Gas","Gas Asli"), gas_em),
                    ("Diesel", diesel_em), (t("Petrol","Petrol"), petrol_em),
                    (t("Flights","Penerbangan"), flight_em), (t("Vehicles","Kenderaan"), car_em),
                    (t("Waste","Sisa"), waste_em), (t("Water","Air"), water_em)]:
                    if val > 0:
                        emission_labels.append(label)
                        emission_values.append(round(val, 2))
                if emission_labels:
                    fig = plot_appliance_pie(emission_labels, emission_values, t("Emissions by Source (tCO2e)", "Pelepasan mengikut Sumber"))
                    st.pyplot(fig)
                    plt.close()
                lang_instruction = "Write in Bahasa Malaysia." if lang == "Bahasa Malaysia" else "Write in English."
                prompt = (
                    lang_instruction + "\n\nGenerate a carbon footprint report:\n"
                    "Organisation: " + (org_name or "Organisation") + " | Year: " + str(report_year) + " | Employees: " + str(num_employees) + "\n"
                    "Electricity: " + str(round(elec_em,2)) + " | Gas: " + str(round(gas_em,2)) + " | Diesel: " + str(round(diesel_em,2)) +
                    " | Petrol: " + str(round(petrol_em,2)) + " | Flights: " + str(round(flight_em,2)) +
                    " | Vehicles: " + str(round(car_em,2)) + " | Waste: " + str(round(waste_em,2)) + " tCO2e\n"
                    "TOTAL: " + str(round(total_em,2)) + " tCO2e/yr | Per employee: " + str(per_emp) + "\n\n"
                    "Sections: 1.EMISSIONS SUMMARY (Scope 1,2,3) 2.KEY HOTSPOTS 3.REDUCTION ROADMAP (RM savings) "
                    "4.NET ZERO PATHWAY 5.REPORTING AND COMPLIANCE (Bursa ESG, GHG Protocol)"
                )
                system = "You are a Malaysian carbon accounting and ESG expert aligned with GHG Protocol and Bursa Malaysia ESG requirements."
                report = generate_report(prompt, system)
                st.divider()
                st.markdown(report)
                st.divider()
                col_dl, col_pdf, col_wa = st.columns(3)
                with col_dl:
                    st.download_button(t("Download TXT Report", "Muat Turun Laporan TXT"), data=report,
                        file_name=(org_name or "Organisation").replace(" ","_") + "_Carbon_Report.txt", mime="text/plain", use_container_width=True)
                with col_wa:
                    st.markdown("**" + t("Share via WhatsApp", "Kongsi melalui WhatsApp") + "**")
                    whatsapp_share(report, t("Carbon Footprint Report", "Laporan Jejak Karbon"))
            except Exception as e:
                st.error(t("Error: ", "Ralat: ") + str(e))


# ===============================================
# PAGE 4: INVOICE GENERATOR
# ===============================================
elif page == t("Invoice Generator", "Penjana Invois"):
    st.title(t("Energy Audit Invoice Generator", "Penjana Invois Audit Tenaga"))
    st.divider()
    col1, col2 = st.columns(2)
    with col1:
        st.subheader(t("Your Company Details", "Maklumat Syarikat Anda"))
        company_name = st.text_input(t("Company Name", "Nama Syarikat"), placeholder="e.g. EnergyPro Consulting Sdn Bhd")
        company_address = st.text_area(t("Company Address", "Alamat Syarikat"), height=80)
        company_reg = st.text_input(t("Registration No.", "No. Pendaftaran"), placeholder="e.g. 123456-X")
        company_phone = st.text_input(t("Phone", "Telefon"))
        company_email = st.text_input(t("Email", "E-mel"))
        bank_name = st.text_input(t("Bank Name", "Nama Bank"))
        bank_account = st.text_input(t("Bank Account Number", "Nombor Akaun Bank"))
    with col2:
        st.subheader(t("Client Details", "Maklumat Klien"))
        client_name = st.text_input(t("Client Name", "Nama Klien"))
        client_address = st.text_area(t("Client Address", "Alamat Klien"), height=80)
        client_attention = st.text_input(t("Attention To", "Kepada"))
        invoice_number = st.text_input(t("Invoice Number", "Nombor Invois"), placeholder="e.g. INV-2024-001")
        invoice_date = st.date_input(t("Invoice Date", "Tarikh Invois"))
        due_date = st.date_input(t("Payment Due Date", "Tarikh Bayaran"))
        site_audited = st.text_input(t("Site Audited", "Tapak Diaudit"))
    st.subheader(t("Services Provided", "Perkhidmatan Diberikan"))
    num_items = st.number_input(t("Number of line items", "Bilangan item"), min_value=1, max_value=10, value=3)
    items = []
    subtotal = 0
    item_cols = st.columns([3,1,1,1])
    item_cols[0].markdown("**" + t("Description","Penerangan") + "**")
    item_cols[1].markdown("**" + t("Qty","Kuantiti") + "**")
    item_cols[2].markdown("**" + t("Unit Price (RM)","Harga (RM)") + "**")
    item_cols[3].markdown("**" + t("Total (RM)","Jumlah (RM)") + "**")
    for i in range(int(num_items)):
        c1,c2,c3,c4 = st.columns([3,1,1,1])
        default_desc = ["Energy Audit Site Visit","Energy Audit Report Writing","Travel and Expenses"][i] if i < 3 else ""
        desc = c1.text_input(t("Description","Penerangan"), value=default_desc, key="desc_"+str(i))
        qty = c2.number_input(t("Qty","Kuantiti"), min_value=0.0, value=1.0, key="qty_"+str(i))
        unit_price = c3.number_input(t("Price","Harga"), min_value=0.0, value=500.0, key="price_"+str(i))
        total = qty * unit_price
        subtotal += total
        c4.text_input(t("Total","Jumlah"), value="RM " + str(round(total,2)), key="total_"+str(i), disabled=True)
        items.append({"desc":desc,"qty":qty,"unit_price":unit_price,"total":total})
    apply_sst = st.checkbox(t("Apply 8% SST","Gunakan SST 8%"))
    sst = subtotal * 0.08 if apply_sst else 0.0
    grand_total = subtotal + sst
    notes = st.text_area(t("Payment Notes","Nota Pembayaran"),
        value=t("Payment due within 30 days.","Pembayaran perlu dibuat dalam 30 hari."))

    if st.button(t("Generate Invoice","Jana Invois"), use_container_width=True):
        with st.spinner(t("Generating invoice...","Menjana invois...")):
            try:
                items_text = ""
                for i,item in enumerate(items):
                    if item["desc"]:
                        items_text += str(i+1)+". "+item["desc"]+" | Qty: "+str(item["qty"])+" | Unit: RM "+str(item["unit_price"])+" | Total: RM "+str(round(item["total"],2))+"\n"
                lang_instruction = "Write the invoice in Bahasa Malaysia." if lang == "Bahasa Malaysia" else "Write the invoice in English."
                prompt = (
                    lang_instruction + "\n\nGenerate a professional energy audit invoice:\n\n"
                    "FROM: " + company_name + "\n" + company_address + "\nReg: " + company_reg + "\nTel: " + company_phone + "\nEmail: " + company_email + "\n\n"
                    "TO: " + client_name + "\n" + client_address + "\nAttn: " + client_attention + "\n\n"
                    "Invoice No: " + invoice_number + " | Date: " + str(invoice_date) + " | Due: " + str(due_date) + " | Site: " + site_audited + "\n\n"
                    "SERVICES:\n" + items_text +
                    "Subtotal: RM " + str(round(subtotal,2)) + "\nSST: RM " + str(round(sst,2)) + "\nGRAND TOTAL: RM " + str(round(grand_total,2)) + "\n\n"
                    "Bank: " + bank_name + " | Account: " + bank_account + "\n\nNotes: " + notes +
                    "\n\nFormat as a clean professional invoice. Include a thank you note."
                )
                system = "You are a professional invoice generator for Malaysian energy consulting companies."
                invoice = generate_report(prompt, system)
                st.success(t("Invoice Generated!","Invois Berjaya Dijana!"))
                st.divider()
                m1,m2,m3 = st.columns(3)
                m1.metric(t("Subtotal","Subtotal"), "RM " + str(round(subtotal,2)))
                m2.metric("SST", "RM " + str(round(sst,2)))
                m3.metric(t("Grand Total","Jumlah Keseluruhan"), "RM " + str(round(grand_total,2)))
                st.divider()
                st.markdown(invoice)
                st.divider()
                col_dl,col_wa = st.columns(2)
                with col_dl:
                    st.download_button(t("Download Invoice","Muat Turun Invois"), data=invoice,
                        file_name=(invoice_number or "Invoice").replace(" ","_")+".txt", mime="text/plain", use_container_width=True)
                with col_wa:
                    st.markdown("**" + t("Share via WhatsApp","Kongsi melalui WhatsApp") + "**")
                    whatsapp_share(invoice, t("Invoice from ","Invois dari ") + (company_name or "Energy Consultant"))
            except Exception as e:
                st.error(t("Error: ","Ralat: ") + str(e))


# ===============================================
# PAGE 5: ENERGY ASSISTANT (RAG)
# ===============================================
elif page == t("Energy Assistant (RAG)", "Pembantu Tenaga (RAG)"):

    st.title(t("Energy Assistant", "Pembantu Tenaga"))
    st.markdown(t(
        "Upload your TNB bills and ask any question about your energy data.",
        "Muat naik bil TNB anda dan tanya sebarang soalan tentang data tenaga anda."
    ))
    st.divider()

    # Initialise RAG
    with st.spinner(t("Loading AI assistant...", "Memuatkan pembantu AI...")):
        try:
            init_rag()
            rag_ready = True
        except Exception as e:
            st.error(t("Could not load RAG components: ", "Tidak dapat memuatkan komponen RAG: ") + str(e))
            rag_ready = False

    if rag_ready:

        # Upload section
        st.subheader(t("Step 1 - Upload Your TNB Bills", "Langkah 1 - Muat Naik Bil TNB Anda"))
        st.markdown(t(
            "Upload one or more TNB bill PDFs. The more bills you upload, the smarter the assistant becomes.",
            "Muat naik satu atau lebih PDF bil TNB. Lebih banyak bil dimuat naik, lebih bijak pembantu ini."
        ))

        uploaded_bills = st.file_uploader(
            t("Upload TNB Bills (multiple allowed)", "Muat Naik Bil TNB (boleh lebih dari satu)"),
            type="pdf",
            accept_multiple_files=True
        )

        if uploaded_bills:
            for bill_file in uploaded_bills:
                if bill_file.name not in st.session_state.indexed_files:
                    with st.spinner(t("Indexing: ", "Mengindeks: ") + bill_file.name + "..."):
                        try:
                            text = extract_pdf_text(bill_file)
                            index_document(text, bill_file.name)
                            st.session_state.indexed_files.append(bill_file.name)
                            st.success(t("Indexed: ", "Diindeks: ") + bill_file.name)
                        except Exception as e:
                            st.error(t("Failed to index: ", "Gagal mengindeks: ") + bill_file.name)

        # Show indexed files
        if st.session_state.indexed_files:
            st.markdown(t("**Bills indexed:**", "**Bil diindeks:**") + " " + str(len(st.session_state.indexed_files)))
            for f in st.session_state.indexed_files:
                st.markdown("- " + f)

            if st.button(t("Clear All Bills", "Padam Semua Bil")):
                try:
                    st.session_state.chroma_client.delete_collection("energy_bills")
                    st.session_state.rag_collection = st.session_state.chroma_client.create_collection("energy_bills")
                    st.session_state.indexed_files = []
                    st.session_state.chat_history = []
                    st.success(t("All bills cleared.", "Semua bil dipadam."))
                except Exception:
                    pass

        st.divider()

        # Chat section
        st.subheader(t("Step 2 - Ask Your Energy Assistant", "Langkah 2 - Tanya Pembantu Tenaga Anda"))

        # Suggested questions
        st.markdown(t("**Try asking:**", "**Cuba tanya:**"))
        suggested = [
            t("Which month had my highest electricity consumption?",
              "Bulan manakah penggunaan elektrik saya paling tinggi?"),
            t("What is my average monthly electricity cost?",
              "Berapakah purata kos elektrik bulanan saya?"),
            t("Is my consumption trending up or down?",
              "Adakah penggunaan saya meningkat atau menurun?"),
            t("What was my maximum demand charge?",
              "Berapakah caj permintaan maksimum saya?"),
            t("Compare my consumption across all uploaded bills.",
              "Bandingkan penggunaan saya merentasi semua bil yang dimuat naik."),
            t("How much did I spend on electricity in total?",
              "Berapakah jumlah yang saya belanjakan untuk elektrik?"),
        ]

        col_s1, col_s2 = st.columns(2)
        for i, suggestion in enumerate(suggested):
            if i % 2 == 0:
                if col_s1.button(suggestion, key="sug_" + str(i), use_container_width=True):
                    st.session_state.chat_history.append({"role": "user", "content": suggestion})
                    with st.spinner(t("Thinking...", "Sedang berfikir...")):
                        answer = ask_energy_assistant(suggestion, st.session_state.chat_history)
                    st.session_state.chat_history.append({"role": "assistant", "content": answer})
            else:
                if col_s2.button(suggestion, key="sug_" + str(i), use_container_width=True):
                    st.session_state.chat_history.append({"role": "user", "content": suggestion})
                    with st.spinner(t("Thinking...", "Sedang berfikir...")):
                        answer = ask_energy_assistant(suggestion, st.session_state.chat_history)
                    st.session_state.chat_history.append({"role": "assistant", "content": answer})

        st.divider()

        # Display chat history
        for msg in st.session_state.chat_history:
            if msg["role"] == "user":
                st.markdown("**You:** " + msg["content"])
            else:
                st.markdown("**Assistant:** " + msg["content"])
                st.divider()

        # Chat input
        user_question = st.text_input(
            t("Ask a question about your energy bills...",
              "Tanya soalan tentang bil elektrik anda..."),
            key="chat_input"
        )

        col_ask, col_clear = st.columns([3, 1])
        with col_ask:
            ask_btn = st.button(t("Ask", "Tanya"), use_container_width=True)
        with col_clear:
            clear_btn = st.button(t("Clear Chat", "Padam Sembang"), use_container_width=True)

        if ask_btn and user_question:
            st.session_state.chat_history.append({"role": "user", "content": user_question})
            with st.spinner(t("Searching your bills...", "Mencari dalam bil anda...")):
                try:
                    answer = ask_energy_assistant(user_question, st.session_state.chat_history)
                    st.session_state.chat_history.append({"role": "assistant", "content": answer})
                    st.rerun()
                except Exception as e:
                    st.error(t("Error: ", "Ralat: ") + str(e))

        if clear_btn:
            st.session_state.chat_history = []
            st.rerun()

        # Export chat
        if st.session_state.chat_history:
            chat_text = ""
            for msg in st.session_state.chat_history:
                role = "You" if msg["role"] == "user" else "Assistant"
                chat_text += role + ": " + msg["content"] + "\n\n"
            st.download_button(
                t("Download Chat History", "Muat Turun Sejarah Sembang"),
                data=chat_text,
                file_name="Energy_Assistant_Chat.txt",
                mime="text/plain"
            )