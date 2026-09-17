"""
My Xbox Library - CLI / report.html 介面訊息目錄 (--ui-lang)

跟 config.DEFAULT_LANG（DisplayCatalog 商品標題語系）無關：那個是逐市場的商品資料語言，
這裡是四選一的介面語言（CLI 訊息、report.html 的 Tab / 欄位 / 同步說明）。
"""

import json
import os
from typing import Any, Dict

from config import DEFAULT_UI_LANG, LOCALES_DIR, SUPPORTED_UI_LANGS

_cache: Dict[str, Dict[str, str]] = {}
_current_lang = DEFAULT_UI_LANG


def _load(lang: str) -> Dict[str, str]:
    if lang not in _cache:
        path = LOCALES_DIR / f"{lang}.json"
        try:
            _cache[lang] = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            _cache[lang] = {}
    return _cache[lang]


def resolve_ui_lang(arg: str = None) -> str:
    """優先序: --ui-lang 參數 > 環境變數 XLIB_UI_LANG > 預設 en；不支援的值一律退回 en"""
    lang = arg or os.environ.get("XLIB_UI_LANG") or DEFAULT_UI_LANG
    return lang if lang in SUPPORTED_UI_LANGS else DEFAULT_UI_LANG


def set_ui_lang(lang: str) -> None:
    global _current_lang
    _current_lang = lang if lang in SUPPORTED_UI_LANGS else DEFAULT_UI_LANG


def get_ui_lang() -> str:
    return _current_lang


def t(key: str, **kwargs: Any) -> str:
    """查目前語言的訊息；缺 key 退回 en；en 也沒有就回傳 key 本身（方便發現漏翻）。"""
    msg = _load(_current_lang).get(key)
    if msg is None:
        msg = _load(DEFAULT_UI_LANG).get(key, key)
    if kwargs:
        try:
            return msg.format(**kwargs)
        except (KeyError, IndexError):
            return msg
    return msg


def all_locales() -> Dict[str, Dict[str, str]]:
    """report.html 內嵌用: 每個支援語言的完整字典，缺的 key 用 en 補齊。"""
    base = _load(DEFAULT_UI_LANG)
    out: Dict[str, Dict[str, str]] = {}
    for lang in SUPPORTED_UI_LANGS:
        merged = dict(base)
        merged.update(_load(lang))
        out[lang] = merged
    return out
