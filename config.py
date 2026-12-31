import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

# Override with FINANCE_DATA_DIR later when moving to the encrypted drive
DATA_DIR = Path(os.getenv("FINANCE_DATA_DIR", BASE_DIR / "data")).expanduser()
DB_PATH = DATA_DIR / "finance.db"
IMPORTS_DIR = DATA_DIR / "imports"
DIGESTS_DIR = DATA_DIR / "digests"

SECRETS_DIR = BASE_DIR / "secrets"

# Gmail ingestion settings (Phase 1)
GMAIL_LABEL = "Banking"
CHASE_ALERT_SENDER = "no.reply.alerts@chase.com"

# Local Ollama model name (we'll choose this when wiring advisor/)
OLLAMA_MODEL = None
OLLAMA_NUM_CTX = 4096

# Map account ending characters to accounts.name
# Example: {"1234": "Checking", "5678": "Savings"}
CHASE_ACCOUNT_LAST4: dict[str, str] = {}
