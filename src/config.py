import os
from dotenv import load_dotenv

# Load variables from .env file
load_dotenv()

DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "@cf/zhipuai/glm-4.7-flash")
CLOUDFLARE_ACCOUNT_ID = os.getenv("CLOUDFLARE_ACCOUNT_ID")
CLOUDFLARE_API_TOKEN = os.getenv("CLOUDFLARE_API_TOKEN")
CF_TIMEOUT_SECONDS = float(os.getenv("CF_TIMEOUT_SECONDS", "60"))
