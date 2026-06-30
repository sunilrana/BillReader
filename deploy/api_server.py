"""
Bill Explainer - Production Flask API
=============================================

LOCAL TESTING:
  Mac/Linux:  export GEMINI_API_KEY="your-key-here"
              python api_server.py
  Windows:    set GEMINI_API_KEY=your-key-here
              python api_server.py

ON RENDER:
  You'll paste your key into Render's dashboard (Environment tab),
  NOT into this file. Render injects it automatically.
"""

from flask import Flask, request, jsonify
from flask_cors import CORS
import google.generativeai as genai
import base64
import math
import os
import io
from PIL import Image

# ── Read API key from environment variable (safe for GitHub) ──────────────────
API_KEY = os.environ.get("GEMINI_API_KEY")
KNOWLEDGE_FILE = "electricity_knowledge.txt"
# ─────────────────────────────────────────────────────────────────────────────

app = Flask(__name__)
CORS(app)

rag_index = []


def load_and_chunk(filepath):
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()
    sections = content.split("--- ")
    return [s.strip() for s in sections if len(s.strip()) > 30]


def embed_text(text):
    result = genai.embed_content(
         model="models/gemini-embedding-2-preview",
        content=text,
        task_type="retrieval_document"
    )
    return result["embedding"]


def cosine_similarity(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    mag_a = math.sqrt(sum(x * x for x in a))
    mag_b = math.sqrt(sum(x * x for x in b))
    return dot / (mag_a * mag_b) if mag_a and mag_b else 0


def retrieve(question, top_k=3):
    q_embed = embed_text(question)
    scored = sorted(rag_index, key=lambda x: cosine_similarity(q_embed, x["embedding"]), reverse=True)
    return [item["chunk"] for item in scored[:top_k]]


def build_index():
    global rag_index
    print("Building RAG index...")
    chunks = load_and_chunk(KNOWLEDGE_FILE)
    rag_index = [{"chunk": c, "embedding": embed_text(c)} for c in chunks]
    print(f"Index ready — {len(rag_index)} chunks.\n")


# ENDPOINT: POST /read-bill

@app.route("/read-bill", methods=["POST"])
def read_bill():
    try:
        data = request.get_json()

        if not data or "image_base64" not in data:
            return jsonify({"success": False, "error": "Missing image_base64 field"}), 400

        image_bytes = base64.b64decode(data["image_base64"])
        image = Image.open(io.BytesIO(image_bytes))

        model = genai.GenerativeModel("gemini-2.5-flash")

        extract_prompt = """
        Read this Indian electricity bill carefully and extract the following fields.
        If a field is not visible, write "Not found".

        Return in this EXACT format, one per line:
        CONSUMER NAME: <value>
        CONSUMER NUMBER: <value>
        BILL MONTH: <value>
        DUE DATE: <value>
        TOTAL AMOUNT DUE: <value>
        UNITS CONSUMED: <value>
        PREVIOUS READING: <value>
        CURRENT READING: <value>
        FIXED CHARGES: <value>
        ENERGY CHARGES: <value>
        TAXES AND SURCHARGES: <value>
        ARREARS: <value>
        DISCOM NAME: <value>

        Then add a blank line and write:
        SUMMARY: Write 2-3 simple sentences explaining this bill to someone unfamiliar with electricity bills.
        """

        response = model.generate_content([extract_prompt, image])
        full_text = response.text

        parts = full_text.split("SUMMARY:")
        fields_text = parts[0].strip()
        summary_text = parts[1].strip() if len(parts) > 1 else "Bill read successfully."

        return jsonify({
            "success": True,
            "fields": fields_text,
            "summary": summary_text
        })

    except Exception as e:
        print(f"Error in /read-bill: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


# ENDPOINT 2: POST /ask

@app.route("/ask", methods=["POST"])
def ask():
    try:
        data = request.get_json()

        if not data or "question" not in data:
            return jsonify({"success": False, "error": "Missing question field"}), 400

        question = data["question"]
        bill_context = data.get("bill_context", "")
        history = data.get("history", [])

        relevant_chunks = retrieve(question, top_k=3)
        knowledge_context = "\n\n---\n\n".join(relevant_chunks)

        history_text = ""
        if history:
            lines = []
            for msg in history[-6:]:
                prefix = "User" if msg["role"] == "user" else "Assistant"
                lines.append(f"{prefix}: {msg['content']}")
            history_text = "\n".join(lines)

        prompt = f"""You are a friendly assistant who explains Indian electricity 
bills in simple language to regular household consumers.

RULES:
- Keep answers short and clear (3-5 sentences max for simple questions)
- Use simple English
- Give a number example if it helps
- If the user writes in Hindi, reply in Hindi
- Do not make up charges or rates

REFERENCE KNOWLEDGE:
{knowledge_context}

{f"THIS USER'S BILL DETAILS:{chr(10)}{bill_context}{chr(10)}" if bill_context else ""}
{f"CONVERSATION SO FAR:{chr(10)}{history_text}{chr(10)}" if history_text else ""}
User's question: {question}

Answer:"""

        model = genai.GenerativeModel("gemini-2.5-flash")
        response = model.generate_content(prompt)

        return jsonify({
            "success": True,
            "answer": response.text.strip()
        })

    except Exception as e:
        print(f"Error in /ask: {e}")
        return jsonify({"success": False, "error": str(e)}), 500

# ENDPOINT 3: GET /health

@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "rag_chunks": len(rag_index)})


@app.route("/", methods=["GET"])
def home():
    """Simple landing route so visiting the URL in a browser shows something useful."""
    return jsonify({
        "message": "Bill Explainer API is running",
        "endpoints": ["/health", "/read-bill (POST)", "/ask (POST)"]
    })


# STARTUP — runs once when gunicorn starts the app

if not API_KEY:
    print("WARNING: GEMINI_API_KEY environment variable not set!")
else:
    genai.configure(api_key=API_KEY)
    if os.path.exists(KNOWLEDGE_FILE):
        build_index()
    else:
        print(f"WARNING: '{KNOWLEDGE_FILE}' not found.")


# This block only runs for local testing (python api_server.py)
# On Render, gunicorn imports this file directly and never hits this block
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)