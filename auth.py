"""
My Xbox Library - Xbox 帳號認證鏈 (Device Code OAuth → XBL → XSTS)

流程詳見 docs/ACCOUNT_SYNC_DESIGN.md。本模組只負責認證，不碰資料庫。
安全: token 只存本機 data/xbox_tokens.json (已 gitignore)；log 不印 token 內容。
"""

import json
import logging
import os
import stat
import time
import uuid
from typing import Any, Dict, Optional, Tuple

import requests

from config import DATA_DIR, DEFAULT_LANG, TOKEN_FILE, accept_language
from i18n import t

logger = logging.getLogger("auth")

# xbox.com 網頁本身的 Azure AD 公開 client (微軟第一方身分 → 商店服務才會回完整 library)
CLIENT_ID = "1f907974-e22b-4810-a9de-d9647380c97e"
SCOPE = "XboxLive.signin offline_access"
DEVICE_CODE_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/devicecode"
TOKEN_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"

XBL_AUTH_URL = "https://user.auth.xboxlive.com/user/authenticate"
XSTS_AUTH_URL = "https://xsts.auth.xboxlive.com/xsts/authorize"

RP_XBOXLIVE = "http://xboxlive.com"      # gamertag / xuid / TitleHub
RP_STORE = "http://mp.microsoft.com/"    # Collections / Orders

XSTS_ERROR_KEYS = {
    2148916233: "auth.xsts_error.no_xbox_account",
    2148916235: "auth.xsts_error.unavailable_region",
    2148916236: "auth.xsts_error.adult_verification_1",
    2148916237: "auth.xsts_error.adult_verification_2",
    2148916238: "auth.xsts_error.minor_needs_family",
}


class XboxAuthError(RuntimeError):
    pass


class XboxAuth:
    def __init__(self, session: Optional[requests.Session] = None):
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)")

    # ------------------------------------------------------------ token 快取
    @staticmethod
    def _load_tokens() -> Dict[str, Any]:
        if TOKEN_FILE.exists():
            try:
                return json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    @staticmethod
    def _save_tokens(data: Dict[str, Any]):
        DATA_DIR.mkdir(exist_ok=True)
        TOKEN_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(TOKEN_FILE, stat.S_IRUSR | stat.S_IWUSR)
        except Exception:
            pass

    @staticmethod
    def logout():
        if TOKEN_FILE.exists():
            TOKEN_FILE.unlink()
            logger.info(t("auth.token_cache_deleted", path=TOKEN_FILE))
        else:
            logger.info(t("auth.token_cache_none"))

    # ------------------------------------------------------ [1] MSA access token
    def _device_code_login(self) -> Dict[str, Any]:
        r = self.session.post(
            DEVICE_CODE_URL,
            data={"client_id": CLIENT_ID, "scope": SCOPE, "response_type": "device_code"},
            timeout=20,
        )
        if r.status_code != 200:
            raise XboxAuthError(t("auth.device_code_request_failed", status=r.status_code, body=r.text[:200]))
        dc = r.json()
        interval = int(dc.get("interval", 5))
        expires = int(dc.get("expires_in", 900))

        print("\n" + "=" * 60)
        print(t("auth.device_code_open", url=dc.get("verification_uri", "https://www.microsoft.com/link")))
        print(t("auth.device_code_enter", code=dc['user_code']))
        print(t("auth.device_code_signin"))
        print(t("auth.device_code_expiry", minutes=expires // 60, interval=interval))
        print("=" * 60 + "\n")

        deadline = time.time() + expires
        while time.time() < deadline:
            time.sleep(interval)
            tr = self.session.post(
                TOKEN_URL,
                data={
                    "client_id": CLIENT_ID,
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    "device_code": dc["device_code"],
                },
                timeout=20,
            )
            body = tr.json() if tr.headers.get("content-type", "").startswith("application/json") else {}
            if tr.status_code == 200 and body.get("access_token"):
                logger.info(t("auth.login_success"))
                body["obtained_at"] = int(time.time())
                return body
            err = body.get("error")
            if err == "authorization_pending":
                continue
            if err == "slow_down":
                interval += 5
                continue
            raise XboxAuthError(t("auth.device_code_auth_failed", error=err, description=body.get('error_description', '')))
        raise XboxAuthError(t("auth.device_code_timeout"))

    def _refresh(self, refresh_token: str) -> Optional[Dict[str, Any]]:
        r = self.session.post(
            TOKEN_URL,
            data={"client_id": CLIENT_ID, "grant_type": "refresh_token",
                  "refresh_token": refresh_token, "scope": SCOPE},
            timeout=20,
        )
        if r.status_code == 200 and r.json().get("access_token"):
            body = r.json()
            body["obtained_at"] = int(time.time())
            logger.info(t("auth.refresh_success"))
            return body
        logger.info(t("auth.refresh_failed", status=r.status_code))
        return None

    def get_msa_token(self, force_login: bool = False, allow_interactive: bool = True) -> str:
        cache = self._load_tokens()
        key = "msa_xboxcom"
        msa = cache.get(key) or {}
        if not force_login and msa.get("access_token"):
            age = time.time() - msa.get("obtained_at", 0)
            if age < int(msa.get("expires_in", 3600)) - 120:
                return msa["access_token"]
            if msa.get("refresh_token"):
                new = self._refresh(msa["refresh_token"])
                if new:
                    cache[key] = new
                    self._save_tokens(cache)
                    return new["access_token"]
        if not allow_interactive:
            raise XboxAuthError(t("auth.no_token_no_interactive"))
        new = self._device_code_login()
        cache[key] = new
        self._save_tokens(cache)
        return new["access_token"]

    # ------------------------------------------------------ [2] XBL user token
    def get_xbl_token(self, msa_access_token: str) -> Tuple[str, str]:
        """回傳 (xbl_token, uhs)"""
        r = self.session.post(
            XBL_AUTH_URL,
            json={
                "RelyingParty": "http://auth.xboxlive.com",
                "TokenType": "JWT",
                "Properties": {"AuthMethod": "RPS", "SiteName": "user.auth.xboxlive.com",
                               "RpsTicket": f"d={msa_access_token}"},
            },
            headers={"x-xbl-contract-version": "1"},
            timeout=20,
        )
        if r.status_code != 200:
            raise XboxAuthError(t("auth.xbl_token_failed", status=r.status_code, body=r.text[:300]))
        j = r.json()
        return j["Token"], j["DisplayClaims"]["xui"][0]["uhs"]

    # ------------------------------------------------------ [3] XSTS token
    def get_xsts_token(self, xbl_token: str, relying_party: str) -> Dict[str, Any]:
        r = self.session.post(
            XSTS_AUTH_URL,
            json={"RelyingParty": relying_party, "TokenType": "JWT",
                  "Properties": {"UserTokens": [xbl_token], "SandboxId": "RETAIL"}},
            headers={"x-xbl-contract-version": "1"},
            timeout=20,
        )
        if r.status_code != 200:
            try:
                xerr = r.json().get("XErr")
            except Exception:
                xerr = None
            hint = t(XSTS_ERROR_KEYS[xerr]) if xerr in XSTS_ERROR_KEYS else ""
            raise XboxAuthError(t("auth.xsts_failed", rp=relying_party, status=r.status_code, xerr=xerr, hint=hint, body=r.text[:300]))
        return r.json()

    @staticmethod
    def auth_header(uhs: str, xsts_token: str, contract_version: str = "2",
                    lang: str = DEFAULT_LANG) -> Dict[str, str]:
        return {
            "Authorization": f"XBL3.0 x={uhs};{xsts_token}",
            "x-xbl-contract-version": contract_version,
            "MS-CV": f"{uuid.uuid4().hex.upper()}.0",
            "Accept": "application/json",
            "Accept-Language": accept_language(lang),
        }

    # ------------------------------------------------------ 主流程
    def login(self, allow_interactive: bool = True) -> Dict[str, Any]:
        """回傳 {uhs, xuid, gamertag, xsts_live, xsts_store}"""
        msa = self.get_msa_token(allow_interactive=allow_interactive)
        xbl, uhs = self.get_xbl_token(msa)
        live = self.get_xsts_token(xbl, RP_XBOXLIVE)
        xui = live["DisplayClaims"]["xui"][0]
        gamertag, xuid = xui.get("gtg"), xui.get("xid")
        logger.info(t("auth.xbl_login_success", gamertag=gamertag or t("auth.no_gamertag"), xuid=xuid))
        store = self.get_xsts_token(xbl, RP_STORE)
        return {"uhs": uhs, "xuid": xuid, "gamertag": gamertag,
                "xsts_live": live["Token"], "xsts_store": store["Token"]}
