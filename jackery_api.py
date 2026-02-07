"""Jackery Cloud API client.

Based on https://github.com/theak/jackery-homeassistant by theak.
Stripped of Home Assistant dependencies for standalone use.
"""

import base64
import hashlib
import json
import logging
import uuid
from typing import Optional

import requests
from Cryptodome.Cipher import AES, PKCS1_v1_5
from Cryptodome.PublicKey import RSA
from Cryptodome.Util.Padding import pad

log = logging.getLogger(__name__)

PUBLIC_KEY_B64 = (
    "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQCVmzgJy/4XolxPnkfu32YtJqYG"
    "FLYqf9/rnVgURJED+8J9J3Pccd6+9L97/+7COZE5OkejsgOkqeLNC9C3r5mhpE4z"
    "k/HStss7Q8/5DqkGD1annQ+eoICo3oi0dITZ0Qll56Dowb8lXi6WHViVDdih/oeU"
    "wVJY89uJNtTWrz7t7QIDAQAB"
)
AES_KEY = b"1234567890123456"
BASE_URL = "https://iot.jackeryapp.com"

HEADERS = {
    "app_version": "1.0.5",
    "sys_version": "17.2",
    "platform": "1",
    "accept": "*/*",
    "accept-language": "en-US",
    "accept-encoding": "br;q=1.0, gzip;q=0.9, deflate;q=0.8",
    "User-Agent": "DxPowerProject/1.0.5 (com.hb.jackery; build:2; iOS 17.2.0) Alamofire/5.8.0",
    "model": "iPad Pro (12.9-inch) (3rd generation)",
}

# Sensor key -> (display name, unit, divisor)
SENSOR_MAP = {
    "rb": ("battery_percent", "%", 1),
    "bt": ("battery_temp_c", "C", 10),
    "op": ("output_watts", "W", 1),
    "ip": ("input_watts", "W", 1),
    "acip": ("ac_input_watts", "W", 1),
    "it": ("time_to_full_hrs", "hrs", 10),
    "ot": ("remaining_output_hrs", "hrs", 10),
    "acov": ("ac_output_volts", "V", 10),
}

BINARY_KEYS = {
    "oac": "ac_output_on",
    "odc": "dc_output_on",
    "odcc": "dc_car_output_on",
    "odcu": "usb_output_on",
}


class JackeryAuthError(Exception):
    pass


class JackeryAPI:
    def __init__(self, account: str, password: str):
        self.account = account
        self.password = password
        self._token: Optional[str] = None

    @staticmethod
    def _md5_uuid(data: bytes) -> str:
        digest = hashlib.md5(data).digest()
        return str(uuid.UUID(bytes=digest, version=3)).replace("-", "")

    def _generate_udid(self) -> str:
        android_id = "abcd1234567890ef"
        return "2" + self._md5_uuid(android_id.encode("utf-8"))

    @staticmethod
    def _encrypt_aes(plain: str, key: bytes) -> str:
        cipher = AES.new(key, AES.MODE_ECB)
        encrypted = cipher.encrypt(pad(plain.encode("utf-8"), AES.block_size))
        return base64.b64encode(encrypted).decode("utf-8")

    @staticmethod
    def _encrypt_rsa(data: bytes, pub_key_b64: str) -> str:
        pem = f"-----BEGIN PUBLIC KEY-----\n{pub_key_b64}\n-----END PUBLIC KEY-----"
        key = RSA.importKey(pem)
        cipher = PKCS1_v1_5.new(key)
        return base64.b64encode(cipher.encrypt(data)).decode("utf-8")

    def login(self) -> None:
        login_bean = {
            "account": self.account,
            "loginType": 2,
            "macId": self._generate_udid(),
            "password": self.password,
            "phone": "",
            "registerAppId": "com.hbxn.jackery",
            "verificationCode": "",
        }
        body_json = json.dumps(login_bean, ensure_ascii=False)
        params = {
            "aesEncryptData": self._encrypt_aes(body_json, AES_KEY),
            "rsaForAesKey": self._encrypt_rsa(AES_KEY, PUBLIC_KEY_B64),
        }

        resp = requests.post(
            f"{BASE_URL}/v1/auth/login",
            params=params,
            headers=HEADERS,
            files={"file": ("", b"", "")},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()

        if data.get("code") == 0 and "token" in data:
            self._token = data["token"]
            log.info("Logged in successfully")
        else:
            raise JackeryAuthError(data.get("msg", "Login failed"))

    def _get(self, path: str, params: Optional[dict] = None) -> dict:
        if not self._token:
            self.login()

        headers = {**HEADERS, "content-type": "application/json", "token": self._token}
        resp = requests.get(f"{BASE_URL}{path}", headers=headers, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        # Handle expired token
        if data.get("code") == 10402:
            log.info("Token expired, re-authenticating")
            self.login()
            headers["token"] = self._token
            resp = requests.get(f"{BASE_URL}{path}", headers=headers, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()

        if data.get("code") != 0:
            raise Exception(f"API error: {data.get('msg')} (code {data.get('code')})")
        return data

    def get_devices(self) -> list[dict]:
        """Return list of devices on the account."""
        result = self._get("/v1/device/bind/list")
        return result.get("data", [])

    def get_device_properties(self, device_id: str) -> dict:
        """Return raw properties dict for a device."""
        result = self._get("/v1/device/property", params={"deviceId": device_id})
        return result.get("data", {}).get("properties", {})

    def get_device_metrics(self, device_id: str) -> dict:
        """Return cleaned metrics dict ready for InfluxDB."""
        props = self.get_device_properties(device_id)
        metrics = {}

        for key, (name, _unit, divisor) in SENSOR_MAP.items():
            if key in props:
                val = props[key]
                if val is not None:
                    metrics[name] = float(val) / divisor

        for key, name in BINARY_KEYS.items():
            if key in props:
                metrics[name] = bool(props[key])

        return metrics
