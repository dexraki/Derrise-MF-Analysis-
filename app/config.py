import os
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --- Gemini ---
# Set GEMINI_API_KEY in a .env file or as an environment variable — never commit the key.
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
GEMINI_URL = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"

GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
]

# --- Recommendation ---
# "dynamic" = auto-pick best fund in same category
# "manual"  = use curated list in data/recommendation_lists/manual_recommendations.json
RECOMMENDATION_MODE = "dynamic"

# --- Fund cache ---
FUND_CACHE_TTL_HOURS = 24

# --- File upload ---
UPLOAD_FOLDER = os.path.join(BASE_DIR, "app", "static", "uploads")
ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "xlsx", "xls", "csv", "docx", "doc"}
MAX_CONTENT_LENGTH = 20 * 1024 * 1024  # 20 MB

# --- Data paths ---
DATA_DIR = os.path.join(BASE_DIR, "data")
CLIENTS_DIR = os.path.join(DATA_DIR, "clients")
FUND_CACHE_DIR = os.path.join(DATA_DIR, "fund_cache")
RECOMMENDATION_LISTS_DIR = os.path.join(DATA_DIR, "recommendation_lists")
CLIENTS_INDEX_FILE = os.path.join(DATA_DIR, "clients_index.json")

SIP_CLIENTS_DIR = os.path.join(DATA_DIR, "sip_clients")
SIP_CLIENTS_INDEX_FILE = os.path.join(DATA_DIR, "sip_clients_index.json")

# --- Fuzzy match threshold (0-100) ---
# Scores >= this value are auto-accepted; below are flagged for review
FUZZY_MATCH_THRESHOLD = 75

# --- Flask secret ---
SECRET_KEY = "pwrn-derrise-secret-2024"
