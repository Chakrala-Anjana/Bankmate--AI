"""BankMate AI - LLM-powered conversational banking assistant
with voice interaction (browser) and real-time location intelligence (OpenStreetMap)."""
import os, re, sqlite3
import requests
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)
DB = os.path.join(os.path.dirname(__file__), "faq.db")
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6")

SYSTEM = ("You are BankMate AI, a friendly banking information assistant for users in India. "
          "Explain savings accounts, deposits, loans, cards, UPI, NEFT/RTGS/IMPS, KYC and charges in simple "
          "language, in under 150 words. Give general information only; rates and fees vary by bank. "
          "Never ask for PINs, OTPs, passwords or full card numbers. For branch/ATM requests, tell the user "
          "the map below the reply shows live nearby results. Use the FAQ context if it is relevant.")

SEED = [
 ("savings account open", "Open a savings account with your Aadhaar, PAN and a photo, either at a branch or online with video KYC. Most banks ask for a small minimum balance, and some offer zero-balance accounts."),
 ("kyc know your customer", "KYC means proving your identity and address. You usually need Aadhaar, PAN and a recent photo. Banks may ask you to update KYC periodically."),
 ("home loan documents", "A home loan usually needs ID and address proof, income proof (salary slips or ITR), bank statements for 6 months, and property papers."),
 ("debit card credit card difference", "A debit card spends your own money straight from your account. A credit card lets you spend the bank's money up to a limit and repay later, with interest if you miss the due date."),
 ("upi", "UPI lets you send money instantly using a UPI ID or QR code from your phone. Never share your UPI PIN, and you never need a PIN to receive money."),
 ("fixed deposit fd", "A fixed deposit locks money for a set period at a fixed interest rate. Breaking it early usually reduces the interest."),
 ("neft rtgs imps", "NEFT settles in batches, RTGS is for large amounts (usually 2 lakh and above) in real time, and IMPS is instant and works 24x7."),
 ("emi", "EMI is the fixed monthly amount you pay on a loan, covering both principal and interest."),
]

def db():
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row; return c

def init_db():
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS faq (id INTEGER PRIMARY KEY, keywords TEXT, answer TEXT)")
        if c.execute("SELECT COUNT(*) FROM faq").fetchone()[0] == 0:
            c.executemany("INSERT INTO faq (keywords, answer) VALUES (?, ?)", SEED)

def faq_match(text):
    words = set(re.findall(r"[a-z]+", text.lower()))
    best, score = None, 0
    with db() as c:
        for r in c.execute("SELECT * FROM faq"):
            s = len(words & set(r["keywords"].split()))
            if s > score: best, score = r["answer"], s
    return best if score else None

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/health")
def health():
    return {"status": "ok"}

@app.route("/api/chat", methods=["POST"])
def chat():
    msgs = (request.get_json(silent=True) or {}).get("messages", [])[-10:]
    if not msgs or msgs[-1].get("role") != "user":
        return jsonify(error="No question received"), 400
    question = str(msgs[-1]["content"])[:1000]
    context = faq_match(question)
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:  # graceful offline mode: answer from the SQLite FAQ
        return jsonify(reply=context or "I don't have that in my FAQ yet. Try asking about KYC, UPI, loans or cards.", source="faq")
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=key)
        clean = [{"role": m["role"], "content": str(m["content"])[:1000]} for m in msgs if m.get("role") in ("user", "assistant")]
        sys = SYSTEM + (f"\n\nFAQ context: {context}" if context else "")
        r = client.messages.create(model=MODEL, max_tokens=500, system=sys, messages=clean)
        return jsonify(reply=r.content[0].text, source="llm")
    except Exception:
        return jsonify(reply=context or "The AI service is busy. Please try again.", source="faq")

@app.route("/api/nearby")
def nearby():
    """Real-time nearby ATMs / bank branches from OpenStreetMap (Overpass API, no key needed)."""
    try:
        lat, lng = float(request.args["lat"]), float(request.args["lng"])
    except (KeyError, ValueError):
        return jsonify(error="lat and lng required"), 400
    kind = "atm" if request.args.get("kind") == "atm" else "bank"
    radius = min(int(request.args.get("radius", 2000)), 5000)
    q = f'[out:json][timeout:20];(node["amenity"="{kind}"](around:{radius},{lat},{lng});way["amenity"="{kind}"](around:{radius},{lat},{lng}););out center 25;'
    try:
        r = requests.post("https://overpass-api.de/api/interpreter", data={"data": q}, timeout=25)
        out = []
        for e in r.json().get("elements", []):
            la = e.get("lat") or e.get("center", {}).get("lat"); lo = e.get("lon") or e.get("center", {}).get("lon")
            t = e.get("tags", {})
            if la and lo:
                out.append({"name": t.get("name") or t.get("operator") or ("ATM" if kind == "atm" else "Bank"),
                            "lat": la, "lng": lo, "address": t.get("addr:street", "")})
        return jsonify(places=out)
    except Exception:
        return jsonify(error="Map service busy, try again"), 502

init_db()
if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", 5000)))
