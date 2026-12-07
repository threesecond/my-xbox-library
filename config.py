"""
My Xbox Library - 路徑、端點、市場 → 語系對照表
"""

from pathlib import Path
from typing import Dict

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
CACHE_DIR = DATA_DIR / "cache" / "catalog"
DB_PATH = BASE_DIR / "library.db"
TEMPLATES_DIR = BASE_DIR / "templates"
TOKEN_FILE = DATA_DIR / "xbox_tokens.json"

for _d in (DATA_DIR, RAW_DIR, CACHE_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# 主語系: 標題優先顯示的語言 (--lang 可覆寫；跟下面的 UI 語言無關)
DEFAULT_LANG = "en-US"
# 帳號預設市場找不到時的最後備援
FALLBACK_MARKET = "US"

# CLI / report.html 介面語言 (--ui-lang 可覆寫；env XLIB_UI_LANG 次之)
SUPPORTED_UI_LANGS = ["en", "zh-TW", "zh-CN", "ja"]
DEFAULT_UI_LANG = "en"
LOCALES_DIR = BASE_DIR / "locales"

# 市場 (ISO 3166-1 alpha-2) -> xbox.com 商店語系
MARKET_LOCALE: Dict[str, str] = {
    "TW": "zh-TW", "HK": "zh-HK", "CN": "zh-CN", "JP": "ja-JP", "KR": "ko-KR",
    "US": "en-US", "GB": "en-GB", "CA": "en-CA", "AU": "en-AU", "NZ": "en-NZ",
    "IE": "en-IE", "SG": "en-SG", "IN": "en-IN", "ZA": "en-ZA",
    "DE": "de-DE", "AT": "de-AT", "CH": "de-CH", "FR": "fr-FR", "BE": "fr-BE",
    "ES": "es-ES", "MX": "es-MX", "AR": "es-AR", "CL": "es-CL", "CO": "es-CO",
    "IT": "it-IT", "NL": "nl-NL", "PT": "pt-PT", "BR": "pt-BR",
    "SE": "sv-SE", "NO": "nb-NO", "DK": "da-DK", "FI": "fi-FI", "PL": "pl-PL",
    "CZ": "cs-CZ", "HU": "hu-HU", "GR": "el-GR", "TR": "tr-TR", "RU": "ru-RU",
    "IL": "he-IL", "SA": "ar-SA", "AE": "ar-AE",
}


def locale_for_market(market: str) -> str:
    """市場代碼 -> 商店語系；未知市場一律 en-US"""
    return MARKET_LOCALE.get((market or "").upper(), "en-US")


# API 端點
CATALOG_URL = "https://displaycatalog.mp.microsoft.com/v7.0/products"
COLLECTIONS_URL = "https://collections.mp.microsoft.com/v7.0/collections/query"
ORDERS_URL = "https://purchase.mp.microsoft.com/v7.0/users/me/orders"
TITLEHUB_URL = "https://titlehub.xboxlive.com/users/xuid({xuid})/titles/titlehistory/decoration/detail"
# xbox.com 商店頁「您擁有此」按鈕的資料源；必須帶 mp.microsoft.com 的 XSTS，帶 xboxlive.com 的會靜默退化成未登入結果
EMERALD_ACTIONS_URL = "https://emerald.xboxservices.com/xboxcomfd/productActions/{pid}"

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
}


def accept_language(lang: str) -> str:
    """--lang -> Accept-Language header value, falling back to English"""
    lang = lang or DEFAULT_LANG
    if lang.lower().startswith("en"):
        return f"{lang},en;q=0.9"
    return f"{lang},{lang.split('-')[0]};q=0.9,en-US;q=0.8,en;q=0.7"

CATALOG_BATCH_SIZE = 20
CATALOG_CACHE_TTL_DAYS = 7
# acquiredDate 與 startDate 相差超過此天數 -> 疑似重新授權 (regrant)，購買日期不可信
DATE_SUSPECT_DAYS = 365
