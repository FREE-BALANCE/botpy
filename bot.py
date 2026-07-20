#!/usr/bin/env python3

import asyncio
import logging
import os
import re
import sqlite3
import subprocess
import sys
import time
import signal
import hashlib
import json
import base64
import zlib
import hmac
import secrets
import struct
import tempfile
import shutil
import socket
import platform
import traceback
import importlib
import ast
import tokenize
import io
import gc
import resource as sys_resource
import gzip
import pickle
import copy
import threading
import weakref
import functools
import inspect
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Set, Any, Union, Callable
from collections import defaultdict, deque, OrderedDict
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field, asdict
from enum import Enum, auto
from functools import wraps, lru_cache
from io import BytesIO, StringIO
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor

import aiofiles
import aiohttp
import psutil

from aiogram import Bot, Dispatcher, F, Router, types, BaseMiddleware
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
    Message, BufferedInputFile, Update,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.enums import ParseMode
from aiogram.types import ChatMember

try:
    from ollamafreeapi import OllamaFreeAPI
    OLLAMA_AVAILABLE = True
except ImportError:
    OLLAMA_AVAILABLE = False

TOKEN = "8903744227:AAFWMN7rAKQusxDOwAUCus_lNdSx_oxE1Gs"
OWNER_USERNAME = "xx_8k"
OWNER_ID = 8552540563
VERSION = "1.0"
BUILD = "premium"

DATA_DIR = Path("wolf_data")
USER_FILES_DIR = DATA_DIR / "files"
LOGS_DIR = DATA_DIR / "logs"
BACKUPS_DIR = DATA_DIR / "backups"
TEMP_DIR = DATA_DIR / "tmp"
KEYS_DIR = DATA_DIR / ".keys"
QUARANTINE_DIR = DATA_DIR / "quarantine"
METRICS_DIR = DATA_DIR / "metrics"
DB_PATH = DATA_DIR / "wolf.db"
MASTER_KEY_FILE = KEYS_DIR / ".master"
ENCRYPTION_SALT_FILE = KEYS_DIR / ".salt"

MAX_FILE_SIZE = 50 * 1024 * 1024
MAX_FILES_FREE = 5
MAX_FILES_PREMIUM = 20
MAX_LOG_SIZE = 2 * 1024 * 1024
PROCESS_CHECK_INTERVAL = 8
AUTO_RESTART_MAX = 5
AUTO_RESTART_WINDOW = 600
RATE_LIMIT_MESSAGES = 35
RATE_LIMIT_WINDOW = 60
BROADCAST_DELAY = 0.035
MAX_CONCURRENT = 50
LOG_ROTATION = 5000
PIP_TIMEOUT = 180
STOP_TIMEOUT = 15
KILL_TIMEOUT = 5
HEALTH_INTERVAL = 25
SESSION_TTL = 3600
METRIC_FLUSH = 300
MAX_UPLOAD_PER_DAY = 10
QUARANTINE_DAYS = 7
BACKUP_KEEP = 10
MAX_LOG_FILES = 100
FLOOD_THRESHOLD = 50
FLOOD_BAN_DURATION = 3600
CPU_ALERT = 90
RAM_ALERT = 90
DISK_ALERT = 90
MAX_ERRORS_BEFORE_DISABLE = 10
WATCHDOG_INTERVAL = 5

MANDATORY_CHANNELS = [
    {"username": "@iashrof", "id": "iashrof"},
    {"username": "@iashrof", "id": "iashrof"},
    {"username": "@iashrof", "id": "iashrof"},
    {"username": "@iashrof", "id": "iashrof"},
    {"username": "@iashrof", "id": "iashrof"},
    {"username": "@iashrof", "id": "iashrof"},
    {"username": "@iashrof", "id": "iashrof"},
    {"username": "@iashrof", "id": "iashrof"},
]

for d in [DATA_DIR, USER_FILES_DIR, LOGS_DIR, BACKUPS_DIR, TEMP_DIR, KEYS_DIR, QUARANTINE_DIR, METRICS_DIR]:
    d.mkdir(parents=True, exist_ok=True)
os.chmod(KEYS_DIR, 0o700)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(LOGS_DIR / "bot.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger("WhiteWolf")


def cb_data(data: str) -> str:
    if not isinstance(data, str):
        data = str(data)
    encoded = data.encode('utf-8')
    if len(encoded) > 64:
        return data[:60] + ".."
    return data


class CryptoEngine:
    def __init__(self):
        self._master_key = self._load_or_create_master_key()
        self._salt = self._load_or_create_salt()
        self._derived_keys = {}
        self._cipher_cache = {}

    def _load_or_create_master_key(self) -> bytes:
        if MASTER_KEY_FILE.exists():
            raw = MASTER_KEY_FILE.read_bytes()
            checksum = raw[:32]
            key = raw[32:]
            if hashlib.sha256(key).digest() == checksum:
                return key
            logger.critical("Master key integrity check failed!")
            backup = MASTER_KEY_FILE.with_suffix('.bak')
            shutil.copy2(MASTER_KEY_FILE, backup)
        key = secrets.token_bytes(64)
        checksum = hashlib.sha256(key).digest()
        MASTER_KEY_FILE.write_bytes(checksum + key)
        os.chmod(MASTER_KEY_FILE, 0o600)
        return key

    def _load_or_create_salt(self) -> bytes:
        if ENCRYPTION_SALT_FILE.exists():
            return ENCRYPTION_SALT_FILE.read_bytes()
        salt = secrets.token_bytes(32)
        ENCRYPTION_SALT_FILE.write_bytes(salt)
        os.chmod(ENCRYPTION_SALT_FILE, 0o600)
        return salt

    def derive_key(self, purpose: str, length: int = 32) -> bytes:
        if purpose in self._derived_keys:
            return self._derived_keys[purpose]
        key = hashlib.pbkdf2_hmac('sha256', self._master_key, self._salt + purpose.encode(), 100000, dklen=length)
        self._derived_keys[purpose] = key
        return key

    def encrypt(self, data: bytes, purpose: str = "general") -> bytes:
        key = self.derive_key(purpose)
        iv = secrets.token_bytes(16)
        padded = self._pad(data, 16)
        encrypted = bytearray(len(padded))
        for i in range(0, len(padded), 16):
            block = padded[i:i+16]
            if i == 0:
                xored = bytes(a ^ b for a, b in zip(block, iv))
            else:
                xored = bytes(a ^ b for a, b in zip(block, encrypted[i-16:i]))
            cipher_block = self._aes_like_transform(xored, key)
            encrypted[i:i+16] = cipher_block
        mac = hmac.new(key, iv + bytes(encrypted), hashlib.sha256).digest()
        return iv + bytes(encrypted) + mac

    def decrypt(self, data: bytes, purpose: str = "general") -> bytes:
        if len(data) < 64:
            raise ValueError("Invalid encrypted data")
        key = self.derive_key(purpose)
        iv = data[:16]
        mac = data[-32:]
        encrypted = data[16:-32]
        expected_mac = hmac.new(key, iv + encrypted, hashlib.sha256).digest()
        if not hmac.compare_digest(mac, expected_mac):
            raise ValueError("Data integrity check failed - tampering detected")
        decrypted = bytearray(len(encrypted))
        for i in range(0, len(encrypted), 16):
            block = encrypted[i:i+16]
            deciphered = self._aes_like_inverse(bytes(block), key)
            if i == 0:
                decrypted[i:i+16] = bytes(a ^ b for a, b in zip(deciphered, iv))
            else:
                decrypted[i:i+16] = bytes(a ^ b for a, b in zip(deciphered, encrypted[i-16:i]))
        return self._unpad(bytes(decrypted))

    def _aes_like_transform(self, block: bytes, key: bytes) -> bytes:
        result = bytearray(block)
        for round_num in range(4):
            round_key = hashlib.sha256(key + round_num.to_bytes(4, 'big')).digest()[:16]
            result = bytearray(a ^ b for a, b in zip(result, round_key))
            result = bytearray(self._sbox(b) for b in result)
            result = self._shift_rows(result)
            result = self._mix_columns(result)
        return bytes(result)

    def _aes_like_inverse(self, block: bytes, key: bytes) -> bytes:
        round_keys = []
        for round_num in range(4):
            rk = hashlib.sha256(key + round_num.to_bytes(4, 'big')).digest()[:16]
            round_keys.append(rk)
        result = bytearray(block)
        for round_num in range(3, -1, -1):
            result = self._inv_mix_columns(result)
            result = self._inv_shift_rows(result)
            result = bytearray(self._inv_sbox(b) for b in result)
            result = bytearray(a ^ b for a, b in zip(result, round_keys[round_num]))
        return bytes(result)

    def _sbox(self, b: int) -> int:
        return ((b * 31 + 17) ^ 0xA5) & 0xFF

    def _inv_sbox(self, b: int) -> int:
        for i in range(256):
            if self._sbox(i) == b:
                return i
        return b

    def _shift_rows(self, data: bytearray) -> bytearray:
        result = bytearray(16)
        for i in range(16):
            result[i] = data[(i + (i // 4)) % 16]
        return result

    def _inv_shift_rows(self, data: bytearray) -> bytearray:
        result = bytearray(16)
        for i in range(16):
            result[(i + (i // 4)) % 16] = data[i]
        return result

    def _mix_columns(self, data: bytearray) -> bytearray:
        result = bytearray(16)
        for col in range(4):
            idx = col * 4
            a, b, c, d = data[idx], data[idx+1], data[idx+2], data[idx+3]
            result[idx] = (a ^ b ^ c) & 0xFF
            result[idx+1] = (b ^ c ^ d) & 0xFF
            result[idx+2] = (c ^ d ^ a) & 0xFF
            result[idx+3] = (d ^ a ^ b) & 0xFF
        return result

    def _inv_mix_columns(self, data: bytearray) -> bytearray:
        return self._mix_columns(data)

    def _pad(self, data: bytes, block_size: int) -> bytes:
        pad_len = block_size - (len(data) % block_size)
        return data + bytes([pad_len] * pad_len)

    def _unpad(self, data: bytes) -> bytes:
        pad_len = data[-1]
        if pad_len > 16 or pad_len == 0:
            return data
        if all(b == pad_len for b in data[-pad_len:]):
            return data[:-pad_len]
        return data

    def hash_token(self, token: str) -> str:
        return hashlib.sha256(self._salt + token.encode()).hexdigest()

    def generate_session_token(self) -> str:
        return secrets.token_urlsafe(48)

    def encrypt_setting(self, value: str) -> str:
        encrypted = self.encrypt(value.encode(), "settings")
        return base64.b64encode(encrypted).decode()

    def decrypt_setting(self, value: str) -> str:
        try:
            encrypted = base64.b64decode(value)
            return self.decrypt(encrypted, "settings").decode()
        except Exception:
            return value

    def sign_data(self, data: bytes) -> bytes:
        sig = hmac.new(self._master_key, data, hashlib.sha512).digest()
        return data + sig

    def verify_signature(self, signed_data: bytes) -> Tuple[bool, bytes]:
        if len(signed_data) < 64:
            return False, b""
        data = signed_data[:-64]
        sig = signed_data[-64:]
        expected = hmac.new(self._master_key, data, hashlib.sha512).digest()
        return hmac.compare_digest(sig, expected), data


crypto = CryptoEngine()


STDLIB_MODULES = frozenset({
    "abc", "aifc", "argparse", "array", "ast", "asynchat", "asyncio", "asyncore",
    "atexit", "audioop", "base64", "bdb", "binascii", "binhex", "bisect",
    "builtins", "bz2", "calendar", "cgi", "cgitb", "chunk", "cmath", "cmd",
    "code", "codecs", "codeop", "collections", "colorsys", "compileall",
    "concurrent", "configparser", "contextlib", "contextvars", "copy", "copyreg",
    "cProfile", "crypt", "csv", "ctypes", "curses", "dataclasses", "datetime",
    "dbm", "decimal", "difflib", "dis", "distutils", "doctest", "email",
    "encodings", "enum", "errno", "faulthandler", "fcntl", "filecmp", "fileinput",
    "fnmatch", "formatter", "fractions", "ftplib", "functools", "gc", "getopt",
    "getpass", "gettext", "glob", "grp", "gzip", "hashlib", "heapq", "hmac",
    "html", "http", "idlelib", "imaplib", "imghdr", "imp", "importlib", "inspect",
    "io", "ipaddress", "itertools", "json", "keyword", "lib2to3", "linecache",
    "locale", "logging", "lzma", "mailbox", "mailcap", "marshal", "math",
    "mimetypes", "mmap", "modulefinder", "multiprocessing", "netrc", "nis",
    "nntplib", "numbers", "operator", "optparse", "os", "ossaudiodev",
    "parser", "pathlib", "pdb", "pickle", "pickletools", "pipes", "pkgutil",
    "platform", "plistlib", "poplib", "posix", "posixpath", "pprint",
    "profile", "pstats", "pty", "pwd", "py_compile", "pyclbr", "pydoc",
    "queue", "quopri", "random", "re", "readline", "reprlib", "resource",
    "rlcompleter", "runpy", "sched", "secrets", "select", "selectors",
    "shelve", "shlex", "shutil", "signal", "site", "smtpd", "smtplib",
    "sndhdr", "socket", "socketserver", "spwd", "sqlite3", "sre_compile",
    "sre_constants", "sre_parse", "ssl", "stat", "statistics", "string",
    "stringprep", "struct", "subprocess", "sunau", "symtable", "sys",
    "sysconfig", "syslog", "tabnanny", "tarfile", "telnetlib", "tempfile",
    "termios", "test", "textwrap", "threading", "time", "timeit", "tkinter",
    "token", "tokenize", "trace", "traceback", "tracemalloc", "tty", "turtle",
    "turtledemo", "types", "typing", "unicodedata", "unittest", "urllib",
    "uu", "uuid", "venv", "warnings", "wave", "weakref", "webbrowser",
    "winreg", "winsound", "wsgiref", "xdrlib", "xml", "xmlrpc", "zipapp",
    "zipfile", "zipimport", "zlib", "_thread", "__future__",
})

IMPORT_MAP = {
    "cv2": "opencv-python", "PIL": "Pillow", "sklearn": "scikit-learn",
    "yaml": "PyYAML", "bs4": "beautifulsoup4", "dotenv": "python-dotenv",
    "attr": "attrs", "serial": "pyserial", "usb": "pyusb",
    "Crypto": "pycryptodome", "dns": "dnspython", "magic": "python-magic",
    "jose": "python-jose", "jwt": "PyJWT", "dateutil": "python-dateutil",
    "docx": "python-docx", "pptx": "python-pptx", "openpyxl": "openpyxl",
    "telegram": "python-telegram-bot", "pyrogram": "pyrogram",
    "telethon": "telethon", "aiogram": "aiogram", "flask": "Flask",
    "django": "Django", "fastapi": "fastapi", "uvicorn": "uvicorn",
    "sqlalchemy": "SQLAlchemy", "celery": "celery", "redis": "redis",
    "pymongo": "pymongo", "psycopg2": "psycopg2-binary",
    "mysql": "mysql-connector-python", "aiohttp": "aiohttp",
    "httpx": "httpx", "requests": "requests", "numpy": "numpy",
    "pandas": "pandas", "scipy": "scipy", "matplotlib": "matplotlib",
    "seaborn": "seaborn", "plotly": "plotly", "torch": "torch",
    "tensorflow": "tensorflow", "transformers": "transformers",
    "nltk": "nltk", "spacy": "spacy", "lxml": "lxml",
    "scrapy": "scrapy", "selenium": "selenium", "pygame": "pygame",
    "pydantic": "pydantic", "tqdm": "tqdm", "rich": "rich",
    "click": "click", "typer": "typer", "colorama": "colorama",
    "tabulate": "tabulate", "arrow": "arrow", "pendulum": "pendulum",
    "marshmallow": "marshmallow", "cerberus": "cerberus",
    "jinja2": "Jinja2", "mako": "Mako", "toml": "toml",
    "msgpack": "msgpack", "protobuf": "protobuf", "grpc": "grpcio",
    "websocket": "websocket-client", "websockets": "websockets",
    "paramiko": "paramiko", "fabric": "fabric", "boto3": "boto3",
    "google": "google-api-python-client", "tweepy": "tweepy",
    "discord": "discord.py", "slack_sdk": "slack-sdk",
    "stripe": "stripe", "twilio": "twilio",
    "pycurl": "pycurl", "xmltodict": "xmltodict",
    "feedparser": "feedparser", "newspaper": "newspaper3k",
    "textblob": "textblob", "wordcloud": "wordcloud",
    "pillow_heif": "pillow-heif", "cairosvg": "cairosvg",
    "weasyprint": "weasyprint", "reportlab": "reportlab",
    "fpdf": "fpdf2", "barcode": "python-barcode",
    "qrcode": "qrcode", "pyzbar": "pyzbar",
    "fitz": "PyMuPDF", "img2pdf": "img2pdf",
    "peewee": "peewee", "tortoise": "tortoise-orm",
    "motor": "motor", "elasticsearch": "elasticsearch",
    "psutil": "psutil", "netifaces": "netifaces",
    "scapy": "scapy", "nmap": "python-nmap",
    "cryptography": "cryptography", "nacl": "PyNaCl",
    "bcrypt": "bcrypt", "passlib": "passlib",
    "itsdangerous": "itsdangerous", "fernet": "cryptography",
    "sentry_sdk": "sentry-sdk", "prometheus_client": "prometheus-client",
    "loguru": "loguru", "structlog": "structlog",
    "apscheduler": "APScheduler", "schedule": "schedule",
    "geopy": "geopy", "folium": "folium",
    "pytz": "pytz", "babel": "Babel",
    "phonenumbers": "phonenumbers",
    "pycountry": "pycountry",
    "emoji": "emoji",
    "art": "art",
    "figlet": "pyfiglet",
    "prettytable": "prettytable",
    "blessed": "blessed",
    "prompt_toolkit": "prompt_toolkit",
    "pygments": "Pygments",
    "mistune": "mistune",
    "markdown": "Markdown",
    "bleach": "bleach",
    "w3lib": "w3lib",
    "fake_useragent": "fake-useragent",
    "user_agents": "user-agents",
    "cachetools": "cachetools",
    "diskcache": "diskcache",
    "joblib": "joblib",
    "dill": "dill",
    "cloudpickle": "cloudpickle",
    "orjson": "orjson",
    "ujson": "ujson",
    "rapidjson": "python-rapidjson",
    "simplejson": "simplejson",
    "cbor2": "cbor2",
    "bson": "pymongo",
    "avro": "avro-python3",
    "parquet": "pyarrow",
    "pyarrow": "pyarrow",
    "h5py": "h5py",
    "zarr": "zarr",
    "netCDF4": "netCDF4",
    "xarray": "xarray",
    "dask": "dask",
    "vaex": "vaex",
    "polars": "polars",
    "modin": "modin",
    "cudf": "cudf",
    "numba": "numba",
    "cython": "Cython",
    "cffi": "cffi",
    "swig": "swig",
    "pybind11": "pybind11",
    "nuitka": "Nuitka",
    "mypyc": "mypy",
    "Cython": "Cython",
}

OBFUSCATION_PATTERNS = [
    (r'exec\s*\(\s*(?:compile|bytes|bytearray)\s*\(', "exec with compile/bytes", 8),
    (r'exec\s*\(\s*(?:base64|b64decode|codecs\.decode|zlib\.decompress)', "exec with encoding", 9),
    (r'exec\s*\(\s*["\']\\x[0-9a-fA-F]', "exec with hex escape", 9),
    (r'exec\s*\(\s*"".join\s*\(', "exec with join obfuscation", 8),
    (r'exec\s*\(\s*chr\s*\(', "exec with chr", 8),
    (r'eval\s*\(\s*(?:compile|bytes|bytearray)\s*\(', "eval with compile/bytes", 8),
    (r'eval\s*\(\s*(?:base64|b64decode|codecs\.decode)', "eval with encoding", 9),
    (r'(?:marshal|pickle|shelve)\.loads?\s*\(\s*(?:base64|b64decode|zlib)', "deserialization with encoding", 9),
    (r'__import__\s*\(\s*(?:base64|codecs)', "dynamic import with encoding", 7),
    (r'getattr\s*\(\s*__builtins__', "builtins manipulation", 7),
    (r'globals\s*\(\s*\)\s*\[\s*["\']__', "globals dunder access", 7),
    (r'type\s*\(\s*["\']', "dynamic type creation", 5),
    (r'lambda\s*:\s*(?:exec|eval|__import__)', "lambda with exec/eval", 8),
    (r'(?:^|\n)\s*(?:#.*?)?exec\s*\(', "commented exec trick", 6),
    (r'\\x[0-9a-fA-F]{2}(?:\\x[0-9a-fA-F]{2}){10,}', "long hex string", 6),
    (r'\\u[0-9a-fA-F]{4}(?:\\u[0-9a-fA-F]{4}){10,}', "long unicode escape", 6),
    (r'(?:chr\s*\(\s*\d+\s*\)\s*\+\s*){5,}', "chr concatenation chain", 7),
    (r'base64\.b64decode\s*\([^)]{100,}\)', "large base64 decode", 5),
    (r'zlib\.decompress\s*\(\s*(?:base64|b64decode)', "zlib+base64 chain", 7),
    (r'codecs\.decode\s*\([^)]+,\s*["\']rot', "rot13/codec obfuscation", 6),
    (r'\.encode\s*\(\s*["\']rot', "rot encoding", 5),
    (r'for\s+\w+\s+in\s+range\s*\(\s*\d{6,}\s*\)', "suspicious large loop", 4),
    (r'while\s+True\s*:\s*(?:pass|time\.sleep\s*\(\s*0\s*\))', "infinite tight loop", 5),
    (r'os\.fork\s*\(', "fork bomb potential", 9),
    (r'multiprocessing\.Process.*?(?:target|args).*?(?:os\.|subprocess\.|exec|eval)', "process with dangerous target", 8),
    (r'socket\.socket.*?(?:bind|listen|connect)', "raw socket usage", 4),
    (r'ctypes\.(?:cdll|windll|CDLL)', "ctypes library loading", 6),
    (r'open\s*\([^)]*["\'](?:/etc/passwd|/etc/shadow|/proc/self)', "sensitive file access", 10),
    (r'subprocess\.(?:Popen|call|run)\s*\([^)]*shell\s*=\s*True', "shell=True subprocess", 7),
    (r'os\.(?:system|popen|exec[lv]?[pe]?)\s*\(', "os command execution", 6),
    (r'shutil\.(?:rmtree|move)\s*\(\s*["\']/', "root path manipulation", 8),
    (r'(?:rm\s+-rf|dd\s+if=|mkfs|fdisk)', "dangerous shell command", 10),
    (r'import\s+antigravity', "easter egg import", 1),
    (r'__class__\.__mro__', "MRO traversal", 5),
    (r'__subclasses__\s*\(\s*\)', "subclass enumeration", 6),
    (r'__globals__\s*\[', "globals access via dunder", 7),
    (r'__code__', "code object manipulation", 6),
    (r'sys\._getframe', "frame inspection", 4),
    (r'inspect\.(?:currentframe|stack|getmembers)', "deep inspection", 3),
    (r'gc\.get_(?:objects|referrers)', "gc object enumeration", 5),
]


class MetricsCollector:
    def __init__(self):
        self._counters: Dict[str, int] = defaultdict(int)
        self._gauges: Dict[str, float] = {}
        self._timers: Dict[str, List[float]] = defaultdict(list)
        self._events: deque = deque(maxlen=10000)
        self._start_time = time.time()
        self._lock = threading.Lock()

    def increment(self, name: str, value: int = 1):
        with self._lock:
            self._counters[name] += value

    def gauge(self, name: str, value: float):
        with self._lock:
            self._gauges[name] = value

    def timer(self, name: str, duration: float):
        with self._lock:
            self._timers[name].append(duration)
            if len(self._timers[name]) > 1000:
                self._timers[name] = self._timers[name][-500:]

    def event(self, category: str, action: str, details: str = ""):
        with self._lock:
            self._events.append({
                "time": time.time(),
                "category": category,
                "action": action,
                "details": details[:200],
            })

    def get_summary(self) -> Dict:
        with self._lock:
            timer_stats = {}
            for name, values in self._timers.items():
                if values:
                    timer_stats[name] = {
                        "count": len(values),
                        "avg": sum(values) / len(values),
                        "min": min(values),
                        "max": max(values),
                    }
            return {
                "uptime": time.time() - self._start_time,
                "counters": dict(self._counters),
                "gauges": dict(self._gauges),
                "timers": timer_stats,
                "events_count": len(self._events),
            }

    def flush_to_disk(self):
        try:
            summary = self.get_summary()
            path = METRICS_DIR / f"metrics_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            path.write_text(json.dumps(summary, default=str), encoding="utf-8")
            old = sorted(METRICS_DIR.glob("metrics_*.json"))
            while len(old) > 50:
                old.pop(0).unlink()
        except Exception:
            pass


metrics = MetricsCollector()


class SessionManager:
    def __init__(self):
        self._sessions: Dict[int, Dict] = {}
        self._tokens: Dict[str, int] = {}

    def create_session(self, user_id: int) -> str:
        token = crypto.generate_session_token()
        self._sessions[user_id] = {
            "token": token,
            "created": time.time(),
            "last_active": time.time(),
            "actions": 0,
        }
        self._tokens[token] = user_id
        return token

    def validate(self, user_id: int) -> bool:
        session = self._sessions.get(user_id)
        if not session:
            return True
        if time.time() - session["last_active"] > SESSION_TTL:
            self.destroy(user_id)
            return True
        session["last_active"] = time.time()
        session["actions"] += 1
        return True

    def destroy(self, user_id: int):
        session = self._sessions.pop(user_id, None)
        if session:
            self._tokens.pop(session.get("token", ""), None)

    def cleanup(self):
        now = time.time()
        expired = [uid for uid, s in self._sessions.items() if now - s["last_active"] > SESSION_TTL]
        for uid in expired:
            self.destroy(uid)


sessions = SessionManager()


class FloodProtector:
    def __init__(self):
        self._actions: Dict[int, deque] = defaultdict(lambda: deque(maxlen=100))
        self._bans: Dict[int, float] = {}
        self._warnings: Dict[int, int] = defaultdict(int)

    def check(self, user_id: int) -> Tuple[bool, str]:
        now = time.time()
        if user_id in self._bans:
            if now < self._bans[user_id]:
                remaining = int(self._bans[user_id] - now)
                return False, f"محظور مؤقتاً ({remaining}s)"
            del self._bans[user_id]
            self._warnings[user_id] = 0

        self._actions[user_id].append(now)
        recent = sum(1 for t in self._actions[user_id] if now - t < 10)
        if recent > FLOOD_THRESHOLD:
            self._bans[user_id] = now + FLOOD_BAN_DURATION
            metrics.increment("flood_bans")
            return False, "تم حظرك مؤقتاً بسبب الإغراق"

        if recent > FLOOD_THRESHOLD // 2:
            self._warnings[user_id] += 1
            if self._warnings[user_id] >= 3:
                self._bans[user_id] = now + FLOOD_BAN_DURATION // 2
                return False, "تحذير: إبطاء مطلوب"

        return True, ""

    def cleanup(self):
        now = time.time()
        expired_bans = [uid for uid, t in self._bans.items() if now >= t]
        for uid in expired_bans:
            del self._bans[uid]
        expired_actions = [uid for uid, d in self._actions.items() if not d or now - d[-1] > 300]
        for uid in expired_actions:
            del self._actions[uid]


flood = FloodProtector()


class IntegrityChecker:
    def __init__(self):
        self._file_hashes: Dict[str, str] = {}

    def compute_hash(self, file_path: Path) -> str:
        h = hashlib.sha256()
        try:
            with open(file_path, "rb") as f:
                for chunk in iter(lambda: f.read(8192), b""):
                    h.update(chunk)
        except Exception:
            return ""
        return h.hexdigest()

    def register_file(self, path: str, hash_val: str):
        self._file_hashes[path] = hash_val

    def verify_file(self, path: str) -> bool:
        if path not in self._file_hashes:
            return True
        current = self.compute_hash(Path(path))
        return current == self._file_hashes[path]

    def verify_database(self) -> bool:
        if not DB_PATH.exists():
            return False
        try:
            conn = sqlite3.connect(DB_PATH)
            conn.execute("PRAGMA integrity_check")
            conn.close()
            return True
        except Exception:
            return False


integrity = IntegrityChecker()


class CodeAnalyzer:
    @staticmethod
    def is_obfuscated(content: str) -> Tuple[bool, List[str], int]:
        warnings = []
        risk = 0
        for pattern, name, score in OBFUSCATION_PATTERNS:
            matches = re.findall(pattern, content, re.MULTILINE | re.IGNORECASE)
            if matches:
                count = len(matches)
                warnings.append(f"⚠️ {name} ({count}x) [risk:{score}]")
                risk += score * count

        try:
            tree = ast.parse(content)
        except SyntaxError:
            warnings.append("⚠️ Syntax error in file")
            risk += 3
            return risk >= 15, warnings, risk

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    if node.func.id in ('exec', 'eval', 'compile'):
                        for arg in node.args:
                            if isinstance(arg, ast.Call):
                                if isinstance(arg.func, ast.Attribute):
                                    if arg.func.attr in ('decode', 'decompress', 'b64decode'):
                                        warnings.append(f"🔴 {node.func.id}() with decoding")
                                        risk += 10
                                elif isinstance(arg.func, ast.Name):
                                    if arg.func.id in ('bytes', 'bytearray', 'compile'):
                                        warnings.append(f"🔴 {node.func.id}() with {arg.func.id}()")
                                        risk += 8

            if isinstance(node, ast.Str):
                val = node.s if hasattr(node, 's') else ''
                if isinstance(val, str) and len(val) > 500:
                    entropy = CodeAnalyzer._entropy(val)
                    if entropy > 4.5:
                        warnings.append(f"⚠️ High entropy string (entropy:{entropy:.1f})")
                        risk += 5

        lines = content.splitlines()
        if lines:
            avg_len = sum(len(l) for l in lines) / len(lines)
            if avg_len > 200:
                warnings.append(f"⚠️ Avg line length: {avg_len:.0f}")
                risk += 3
            long_lines = sum(1 for l in lines if len(l) > 1000)
            if long_lines > 3:
                warnings.append(f"⚠️ {long_lines} very long lines")
                risk += 4

        readable_chars = sum(1 for c in content if c.isalnum() or c.isspace() or c in '.:,;()[]{}=+-*/_#@!<>"\'\n\r\t')
        ratio = readable_chars / max(len(content), 1)
        if ratio < 0.7:
            warnings.append(f"⚠️ Low readability ratio: {ratio:.1%}")
            risk += 5

        return risk >= 15, warnings, risk

    @staticmethod
    def _entropy(s: str) -> float:
        if not s:
            return 0
        freq = defaultdict(int)
        for c in s:
            freq[c] += 1
        length = len(s)
        entropy = 0.0
        for count in freq.values():
            p = count / length
            if p > 0:
                import math
                entropy -= p * math.log2(p)
        return entropy

    @staticmethod
    def extract_imports(content: str) -> Set[str]:
        imports = set()
        try:
            tree = ast.parse(content)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.add(alias.name.split('.')[0])
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        imports.add(node.module.split('.')[0])
        except SyntaxError:
            for m in re.finditer(r"^\s*import\s+([\w.]+)", content, re.MULTILINE):
                imports.add(m.group(1).split(".")[0])
            for m in re.finditer(r"^\s*from\s+([\w.]+)\s+import", content, re.MULTILINE):
                imports.add(m.group(1).split(".")[0])
        return imports

    @staticmethod
    def validate_syntax(content: str) -> Tuple[bool, str]:
        try:
            ast.parse(content)
            return True, ""
        except SyntaxError as e:
            return False, f"Line {e.lineno}: {e.msg}"

    @staticmethod
    def count_complexity(content: str) -> Dict:
        try:
            tree = ast.parse(content)
        except SyntaxError:
            return {"functions": 0, "classes": 0, "lines": len(content.splitlines()), "complexity": 0}

        funcs = sum(1 for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
        classes = sum(1 for n in ast.walk(tree) if isinstance(n, ast.ClassDef))
        branches = sum(1 for n in ast.walk(tree) if isinstance(n, (ast.If, ast.For, ast.While, ast.Try, ast.ExceptHandler)))
        lines = len(content.splitlines())
        return {
            "functions": funcs,
            "classes": classes,
            "lines": lines,
            "branches": branches,
            "complexity": branches + funcs,
        }


class Database:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._pool_lock = threading.Lock()
        self._init()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA cache_size=-8000")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA mmap_size=268435456")
        return conn

    def _init(self):
        with self._conn() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    first_name TEXT,
                    last_name TEXT,
                    language_code TEXT DEFAULT 'ar',
                    points INTEGER DEFAULT 0,
                    max_files INTEGER DEFAULT 5,
                    referred_by INTEGER,
                    joined_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_active TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    is_banned BOOLEAN DEFAULT 0,
                    ban_reason TEXT,
                    ban_until TIMESTAMP,
                    is_premium BOOLEAN DEFAULT 0,
                    total_uploads INTEGER DEFAULT 0,
                    notification_enabled BOOLEAN DEFAULT 1,
                    daily_uploads INTEGER DEFAULT 0,
                    daily_reset TEXT,
                    trust_score INTEGER DEFAULT 50,
                    role TEXT DEFAULT 'user',
                    warn_count INTEGER DEFAULT 0,
                    last_ip TEXT,
                    notes TEXT
                );
                CREATE TABLE IF NOT EXISTS files (
                    file_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    filename TEXT NOT NULL,
                    original_filename TEXT,
                    file_path TEXT NOT NULL,
                    file_hash TEXT,
                    file_size INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'pending',
                    pid INTEGER,
                    auto_restart BOOLEAN DEFAULT 1,
                    restart_count INTEGER DEFAULT 0,
                    max_restarts INTEGER DEFAULT 10,
                    last_restart TIMESTAMP,
                    error_message TEXT,
                    memory_limit INTEGER DEFAULT 512,
                    cpu_limit INTEGER DEFAULT 80,
                    priority INTEGER DEFAULT 5,
                    tags TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    approved_at TIMESTAMP,
                    stopped_at TIMESTAMP,
                    started_at TIMESTAMP,
                    approved_by INTEGER,
                    total_runtime INTEGER DEFAULT 0,
                    risk_score INTEGER DEFAULT 0,
                    scan_result TEXT,
                    FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS referrals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    referrer_id INTEGER NOT NULL,
                    referred_id INTEGER NOT NULL UNIQUE,
                    points_awarded INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(referrer_id) REFERENCES users(user_id),
                    FOREIGN KEY(referred_id) REFERENCES users(user_id)
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT,
                    encrypted BOOLEAN DEFAULT 0,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS mandatory_channels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id TEXT NOT NULL,
                    channel_username TEXT NOT NULL,
                    channel_title TEXT,
                    channel_url TEXT,
                    added_by INTEGER,
                    is_active BOOLEAN DEFAULT 1,
                    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS activity_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    action TEXT NOT NULL,
                    details TEXT,
                    ip TEXT,
                    severity TEXT DEFAULT 'info',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS banned_hashes (
                    hash TEXT PRIMARY KEY,
                    reason TEXT,
                    banned_by INTEGER,
                    banned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    message TEXT NOT NULL,
                    ntype TEXT DEFAULT 'info',
                    is_read BOOLEAN DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS file_deps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_id INTEGER NOT NULL,
                    package TEXT NOT NULL,
                    version TEXT,
                    status TEXT DEFAULT 'pending',
                    FOREIGN KEY(file_id) REFERENCES files(file_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS quarantine (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    filename TEXT,
                    file_hash TEXT,
                    reason TEXT,
                    risk_score INTEGER,
                    quarantined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS scheduled_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_type TEXT NOT NULL,
                    target_id INTEGER,
                    scheduled_at TIMESTAMP NOT NULL,
                    executed BOOLEAN DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS user_limits (
                    user_id INTEGER PRIMARY KEY,
                    cpu_limit INTEGER DEFAULT 80,
                    memory_limit INTEGER DEFAULT 512,
                    max_files INTEGER DEFAULT 5,
                    max_runtime INTEGER DEFAULT 0,
                    bandwidth_limit INTEGER DEFAULT 0,
                    FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_f_user ON files(user_id);
                CREATE INDEX IF NOT EXISTS idx_f_status ON files(status);
                CREATE INDEX IF NOT EXISTS idx_f_hash ON files(file_hash);
                CREATE INDEX IF NOT EXISTS idx_a_user ON activity_log(user_id);
                CREATE INDEX IF NOT EXISTS idx_a_date ON activity_log(created_at);
                CREATE INDEX IF NOT EXISTS idx_a_sev ON activity_log(severity);
                CREATE INDEX IF NOT EXISTS idx_r_ref ON referrals(referrer_id);
                CREATE INDEX IF NOT EXISTS idx_ch_active ON mandatory_channels(is_active);
                CREATE INDEX IF NOT EXISTS idx_n_user ON notifications(user_id, is_read);
                CREATE INDEX IF NOT EXISTS idx_q_hash ON quarantine(file_hash);
                CREATE INDEX IF NOT EXISTS idx_bh ON banned_hashes(hash);
                CREATE INDEX IF NOT EXISTS idx_st ON scheduled_tasks(scheduled_at, executed);
            """)

    def _q(self, sql: str, params: tuple = (), fetch: str = "all") -> Any:
        with self._conn() as c:
            cur = c.execute(sql, params)
            if fetch == "one":
                row = cur.fetchone()
                return dict(row) if row else None
            elif fetch == "all":
                return [dict(r) for r in cur.fetchall()]
            elif fetch == "val":
                row = cur.fetchone()
                return row[0] if row else None
            elif fetch == "lastid":
                return cur.lastrowid
            return None

    def _x(self, sql: str, params: tuple = ()):
        with self._conn() as c:
            c.execute(sql, params)

    def add_user(self, uid: int, username: str = None, first_name: str = None,
                 last_name: str = None, lang: str = None, ref: int = None) -> bool:
        existing = self._q("SELECT user_id FROM users WHERE user_id=?", (uid,), "one")
        if existing:
            self._x("UPDATE users SET username=?, first_name=?, last_name=?, last_active=CURRENT_TIMESTAMP WHERE user_id=?",
                     (username, first_name, last_name, uid))
            return False
        self._x("INSERT INTO users (user_id, username, first_name, last_name, language_code, referred_by) VALUES (?,?,?,?,?,?)",
                 (uid, username, first_name, last_name, lang or 'ar', ref))
        if ref and ref != uid:
            if self._q("SELECT user_id FROM users WHERE user_id=?", (ref,), "one"):
                self._x("UPDATE users SET points=points+1 WHERE user_id=?", (ref,))
                self._x("INSERT OR IGNORE INTO referrals (referrer_id, referred_id) VALUES (?,?)", (ref, uid))
        self.log(uid, "join", f"ref={ref}", severity="info")
        metrics.increment("new_users")
        return True

    def user(self, uid: int) -> Optional[Dict]:
        return self._q("SELECT * FROM users WHERE user_id=?", (uid,), "one")

    def update_user(self, uid: int, **kw):
        sets = ", ".join(f"{k}=?" for k in kw)
        vals = list(kw.values()) + [uid]
        self._x(f"UPDATE users SET {sets} WHERE user_id=?", tuple(vals))

    def ban(self, uid: int, reason: str = None, duration: int = 0):
        until = (datetime.now() + timedelta(seconds=duration)).isoformat() if duration else None
        self.update_user(uid, is_banned=1, ban_reason=reason, ban_until=until)
        self.log(uid, "ban", reason, severity="warn")
        metrics.increment("bans")

    def unban(self, uid: int):
        self.update_user(uid, is_banned=0, ban_reason=None, ban_until=None, warn_count=0)
        self.log(uid, "unban", severity="info")

    def is_banned(self, uid: int) -> bool:
        u = self.user(uid)
        if not u:
            return False
        if not u.get("is_banned"):
            return False
        if u.get("ban_until"):
            try:
                until = datetime.fromisoformat(u["ban_until"])
                if datetime.now() > until:
                    self.unban(uid)
                    return False
            except Exception:
                pass
        return True

    def add_file(self, uid: int, filename: str, path: str, fhash: str = None,
                 fsize: int = 0, risk: int = 0, scan: str = None) -> int:
        fid = self._q(
            "INSERT INTO files (user_id, filename, original_filename, file_path, file_hash, file_size, risk_score, scan_result) VALUES (?,?,?,?,?,?,?,?)",
            (uid, filename, filename, path, fhash, fsize, risk, scan), "lastid")
        self._x("UPDATE users SET total_uploads=total_uploads+1, daily_uploads=daily_uploads+1 WHERE user_id=?", (uid,))
        self.log(uid, "upload", filename)
        metrics.increment("uploads")
        return fid

    def file(self, fid: int) -> Optional[Dict]:
        return self._q("SELECT * FROM files WHERE file_id=?", (fid,), "one")

    def user_files(self, uid: int, status: str = None) -> List[Dict]:
        if status:
            return self._q("SELECT * FROM files WHERE user_id=? AND status=? ORDER BY created_at DESC", (uid, status))
        return self._q("SELECT * FROM files WHERE user_id=? ORDER BY created_at DESC", (uid,))

    def active_count(self, uid: int) -> int:
        return self._q("SELECT COUNT(*) FROM files WHERE user_id=? AND status NOT IN ('deleted','rejected')", (uid,), "val") or 0

    def update_file(self, fid: int, **kw):
        sets = ", ".join(f"{k}=?" for k in kw)
        vals = list(kw.values()) + [fid]
        self._x(f"UPDATE files SET {sets} WHERE file_id=?", tuple(vals))

    def set_status(self, fid: int, status: str, pid: int = None):
        kw = {"status": status}
        if pid is not None:
            kw["pid"] = pid
        if status == "approved":
            kw["approved_at"] = datetime.now().isoformat()
        elif status == "stopped":
            kw["stopped_at"] = datetime.now().isoformat()
            kw["pid"] = None
        elif status == "running":
            kw["error_message"] = None
            kw["started_at"] = datetime.now().isoformat()
        self.update_file(fid, **kw)

    def pending(self) -> List[Dict]:
        return self._q("SELECT f.*, u.username, u.first_name FROM files f LEFT JOIN users u ON f.user_id=u.user_id WHERE f.status='pending' ORDER BY f.created_at ASC")

    def running(self) -> List[Dict]:
        return self._q("SELECT * FROM files WHERE status='running'")

    def all_files(self, status: str = None) -> List[Dict]:
        if status:
            return self._q("SELECT * FROM files WHERE status=? ORDER BY created_at DESC", (status,))
        return self._q("SELECT * FROM files ORDER BY created_at DESC")

    def del_file(self, fid: int):
        self._x("DELETE FROM files WHERE file_id=?", (fid,))

    def all_users(self) -> List[Dict]:
        return self._q("SELECT * FROM users ORDER BY joined_date DESC")

    def user_ids(self, banned: bool = False) -> List[int]:
        if banned:
            return [r["user_id"] for r in self._q("SELECT user_id FROM users")]
        return [r["user_id"] for r in self._q("SELECT user_id FROM users WHERE is_banned=0")]

    def setting(self, key: str, default: str = None) -> Optional[str]:
        row = self._q("SELECT value, encrypted FROM settings WHERE key=?", (key,), "one")
        if not row:
            return default
        if row.get("encrypted"):
            return crypto.decrypt_setting(row["value"])
        return row["value"]

    def set_setting(self, key: str, value: str, encrypt: bool = False):
        if encrypt:
            value = crypto.encrypt_setting(value)
        self._x("INSERT OR REPLACE INTO settings (key, value, encrypted, updated_at) VALUES (?,?,?,CURRENT_TIMESTAMP)",
                 (key, value, int(encrypt)))

    def add_channel(self, cid: str, cusername: str, ctitle: str = None, curl: str = None, added_by: int = None) -> int:
        existing = self._q("SELECT id FROM mandatory_channels WHERE channel_username=? AND is_active=1", (cusername,), "one")
        if existing:
            return -1
        return self._q("INSERT INTO mandatory_channels (channel_id, channel_username, channel_title, channel_url, added_by) VALUES (?,?,?,?,?)",
                        (cid, cusername, ctitle, curl, added_by), "lastid")

    def rm_channel(self, identifier: str) -> bool:
        with self._conn() as c:
            r = c.execute("UPDATE mandatory_channels SET is_active=0 WHERE (channel_username=? OR channel_id=? OR CAST(id AS TEXT)=?) AND is_active=1",
                          (identifier, identifier, identifier))
            return r.rowcount > 0

    def channels(self) -> List[Dict]:
        return self._q("SELECT * FROM mandatory_channels WHERE is_active=1 ORDER BY added_at")

    def hash_banned(self, h: str) -> bool:
        return self._q("SELECT hash FROM banned_hashes WHERE hash=?", (h,), "one") is not None

    def ban_hash(self, h: str, reason: str = None, by: int = None):
        self._x("INSERT OR IGNORE INTO banned_hashes (hash, reason, banned_by) VALUES (?,?,?)", (h, reason, by))

    def log(self, uid: int, action: str, details: str = None, severity: str = "info"):
        try:
            self._x("INSERT INTO activity_log (user_id, action, details, severity) VALUES (?,?,?,?)",
                     (uid, action, details, severity))
        except Exception:
            pass

    def logs(self, limit: int = 50, uid: int = None, severity: str = None) -> List[Dict]:
        sql = "SELECT * FROM activity_log WHERE 1=1"
        params = []
        if uid:
            sql += " AND user_id=?"
            params.append(uid)
        if severity:
            sql += " AND severity=?"
            params.append(severity)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        return self._q(sql, tuple(params))

    def notify(self, uid: int, msg: str, ntype: str = "info"):
        self._x("INSERT INTO notifications (user_id, message, ntype) VALUES (?,?,?)", (uid, msg, ntype))

    def unread(self, uid: int) -> List[Dict]:
        return self._q("SELECT * FROM notifications WHERE user_id=? AND is_read=0 ORDER BY created_at DESC LIMIT 20", (uid,))

    def read_all(self, uid: int):
        self._x("UPDATE notifications SET is_read=1 WHERE user_id=? AND is_read=0", (uid,))

    def quarantine_file(self, uid: int, filename: str, fhash: str, reason: str, risk: int):
        self._x("INSERT INTO quarantine (user_id, filename, file_hash, reason, risk_score) VALUES (?,?,?,?,?)",
                 (uid, filename, fhash, reason, risk))
        metrics.increment("quarantined_files")

    def ref_stats(self, uid: int) -> Dict:
        count = self._q("SELECT COUNT(*) FROM referrals WHERE referrer_id=?", (uid,), "val") or 0
        u = self.user(uid)
        recent = self._q(
            "SELECT r.*, u.username, u.first_name FROM referrals r LEFT JOIN users u ON r.referred_id=u.user_id WHERE r.referrer_id=? ORDER BY r.created_at DESC LIMIT 10",
            (uid,))
        return {"count": count, "points": u["points"] if u else 0, "recent": recent}

    def stats(self) -> Dict:
        s = {}
        s["total_users"] = self._q("SELECT COUNT(*) FROM users", (), "val")
        s["active_24h"] = self._q("SELECT COUNT(*) FROM users WHERE last_active > datetime('now','-1 day')", (), "val")
        s["active_7d"] = self._q("SELECT COUNT(*) FROM users WHERE last_active > datetime('now','-7 days')", (), "val")
        s["banned"] = self._q("SELECT COUNT(*) FROM users WHERE is_banned=1", (), "val")
        s["points"] = self._q("SELECT COALESCE(SUM(points),0) FROM users", (), "val")
        s["total_files"] = self._q("SELECT COUNT(*) FROM files", (), "val")
        s["pending"] = self._q("SELECT COUNT(*) FROM files WHERE status='pending'", (), "val")
        s["running"] = self._q("SELECT COUNT(*) FROM files WHERE status='running'", (), "val")
        s["stopped"] = self._q("SELECT COUNT(*) FROM files WHERE status='stopped'", (), "val")
        s["error"] = self._q("SELECT COUNT(*) FROM files WHERE status='error'", (), "val")
        s["approved"] = self._q("SELECT COUNT(*) FROM files WHERE status='approved'", (), "val")
        s["referrals"] = self._q("SELECT COUNT(*) FROM referrals", (), "val")
        s["uploads"] = self._q("SELECT COALESCE(SUM(total_uploads),0) FROM users", (), "val")
        s["channels"] = self._q("SELECT COUNT(*) FROM mandatory_channels WHERE is_active=1", (), "val")
        s["new_today"] = self._q("SELECT COUNT(*) FROM users WHERE date(joined_date)=date('now')", (), "val")
        s["new_week"] = self._q("SELECT COUNT(*) FROM users WHERE joined_date > datetime('now','-7 days')", (), "val")
        s["file_size"] = self._q("SELECT COALESCE(SUM(file_size),0) FROM files", (), "val")
        s["quarantined"] = self._q("SELECT COUNT(*) FROM quarantine", (), "val")
        s["top"] = self._q("SELECT user_id, username, first_name, points FROM users ORDER BY points DESC LIMIT 5")
        s["security_events"] = self._q("SELECT COUNT(*) FROM activity_log WHERE severity IN ('warn','critical') AND created_at > datetime('now','-1 day')", (), "val")
        return s

    def cleanup(self, days: int = 30):
        self._x("DELETE FROM activity_log WHERE created_at < datetime('now',?)", (f'-{days} days',))
        self._x("DELETE FROM notifications WHERE created_at < datetime('now',?)", (f'-{days} days',))
        self._x("DELETE FROM quarantine WHERE quarantined_at < datetime('now',?)", (f'-{QUARANTINE_DAYS} days',))
        self._x("DELETE FROM scheduled_tasks WHERE executed=1 AND created_at < datetime('now','-7 days')")

    def reset_daily(self):
        today = datetime.now().strftime("%Y-%m-%d")
        self._x("UPDATE users SET daily_uploads=0, daily_reset=? WHERE daily_reset IS NULL OR daily_reset != ?", (today, today))

    def backup(self) -> Path:
        bp = BACKUPS_DIR / f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        src = self._conn()
        dst = sqlite3.connect(bp)
        src.backup(dst)
        dst.close()
        src.close()
        signed = crypto.sign_data(bp.read_bytes())
        bp.write_bytes(signed)
        old = sorted(BACKUPS_DIR.glob("backup_*.db"))
        while len(old) > BACKUP_KEEP:
            old.pop(0).unlink()
        return bp

    def restore_backup(self, bp: Path) -> bool:
        data = bp.read_bytes()
        valid, db_data = crypto.verify_signature(data)
        if not valid:
            return False
        temp = bp.with_suffix('.tmp')
        temp.write_bytes(db_data)
        try:
            conn = sqlite3.connect(temp)
            conn.execute("PRAGMA integrity_check")
            conn.close()
            shutil.copy2(temp, self.db_path)
            return True
        except Exception:
            return False
        finally:
            temp.unlink(missing_ok=True)

    def optimize(self):
        with self._conn() as c:
            c.execute("VACUUM")
            c.execute("ANALYZE")


class RateLimiter:
    def __init__(self):
        self._req: Dict[int, deque] = defaultdict(lambda: deque(maxlen=200))
        self._blocked: Dict[int, float] = {}
        self._per_action: Dict[str, Dict[int, deque]] = defaultdict(lambda: defaultdict(lambda: deque(maxlen=50)))

    def check(self, uid: int, action: str = "general") -> bool:
        now = time.time()
        if uid in self._blocked and now < self._blocked[uid]:
            return False

        self._req[uid].append(now)
        recent = sum(1 for t in self._req[uid] if now - t < RATE_LIMIT_WINDOW)
        if recent > RATE_LIMIT_MESSAGES:
            self._blocked[uid] = now + RATE_LIMIT_WINDOW
            metrics.increment("rate_limited")
            return False

        self._per_action[action][uid].append(now)
        return True

    def cleanup(self):
        now = time.time()
        for uid in list(self._blocked):
            if now >= self._blocked[uid]:
                del self._blocked[uid]
        for uid in list(self._req):
            if not self._req[uid] or now - self._req[uid][-1] > 300:
                del self._req[uid]


class ProcessManager:
    def __init__(self, db: Database):
        self.db = db
        self.procs: Dict[int, asyncio.subprocess.Process] = {}
        self._logs: Dict[int, Any] = {}
        self._restarts: Dict[int, List[float]] = defaultdict(list)
        self._res_cache: Dict[int, Tuple[float, Dict]] = {}
        self._locks: Dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._error_counts: Dict[int, int] = defaultdict(int)
        self._watchdog_data: Dict[int, Dict] = {}

    async def install_deps(self, fpath: Path, fid: int) -> Tuple[bool, str, List[str]]:
        req = fpath.parent / "requirements.txt"
        pkgs = []
        if req.exists():
            pkgs = [l.strip() for l in req.read_text().splitlines() if l.strip() and not l.startswith("#") and not l.startswith("-")]
        else:
            try:
                content = fpath.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                return True, "", []
            imports = CodeAnalyzer.extract_imports(content)
            for imp in imports:
                if imp in STDLIB_MODULES:
                    continue
                pkgs.append(IMPORT_MAP.get(imp, imp))

        if not pkgs:
            return True, "", []

        installed = []
        log_lines = []
        for pkg in pkgs:
            try:
                proc = await asyncio.create_subprocess_exec(
                    sys.executable, "-m", "pip", "install", "--upgrade", "--quiet", "--no-warn-script-location", pkg,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                )
                _, stderr = await asyncio.wait_for(proc.communicate(), timeout=PIP_TIMEOUT)
                if proc.returncode == 0:
                    installed.append(pkg)
                    log_lines.append(f"✅ {pkg}")
                else:
                    log_lines.append(f"⚠️ {pkg}: {stderr.decode(errors='replace')[:80]}")
            except asyncio.TimeoutError:
                log_lines.append(f"⏰ {pkg}")
            except Exception as e:
                log_lines.append(f"❌ {pkg}: {str(e)[:60]}")

        return True, "\n".join(log_lines), installed

    async def run(self, fid: int, fpath: Path) -> Tuple[bool, str]:
        async with self._locks[fid]:
            if fid in self.procs and self.procs[fid].returncode is None:
                return True, "Already running"
            if len(self.procs) >= MAX_CONCURRENT:
                return False, f"Max processes ({MAX_CONCURRENT})"

            _, ilog, _ = await self.install_deps(fpath, fid)
            logp = LOGS_DIR / f"file_{fid}.log"

            try:
                if fid in self._logs:
                    with suppress(Exception):
                        self._logs[fid].close()

                lh = open(logp, "a", encoding="utf-8")
                lh.write(f"\n{'='*50}\n[WhiteWolf] Start: {datetime.now().isoformat()}\n")
                if ilog:
                    lh.write(f"[WhiteWolf] Deps:\n{ilog}\n")
                lh.write(f"{'='*50}\n\n")
                lh.flush()

                env = os.environ.copy()
                env["PYTHONUNBUFFERED"] = "1"
                env["WOLF_FILE_ID"] = str(fid)
                env["WOLF_HOSTING"] = "1"

                p = await asyncio.create_subprocess_exec(
                    sys.executable, "-u", str(fpath),
                    stdout=lh, stderr=asyncio.subprocess.STDOUT,
                    stdin=asyncio.subprocess.DEVNULL,
                    cwd=str(fpath.parent), start_new_session=True, env=env,
                )

                self.procs[fid] = p
                self._logs[fid] = lh
                self._error_counts[fid] = 0
                self._watchdog_data[fid] = {"start": time.time(), "last_check": time.time()}
                self.db.set_status(fid, "running", pid=p.pid)
                metrics.increment("processes_started")
                integrity.register_file(str(fpath), IntegrityChecker().compute_hash(fpath))
                return True, f"PID: {p.pid}" + (f"\n{ilog}" if ilog else "")

            except Exception as e:
                logger.exception(f"Start failed fid={fid}")
                self.db.set_status(fid, "error")
                self.db.update_file(fid, error_message=str(e)[:500])
                return False, str(e)

    async def stop(self, fid: int) -> bool:
        p = self.procs.get(fid)
        fd = self.db.file(fid)

        if p and p.returncode is None:
            try:
                p.terminate()
                try:
                    await asyncio.wait_for(p.wait(), timeout=STOP_TIMEOUT)
                except asyncio.TimeoutError:
                    p.kill()
                    with suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(p.wait(), timeout=KILL_TIMEOUT)
            except ProcessLookupError:
                pass
            except Exception as e:
                logger.error(f"Stop error fid={fid}: {e}")

        if fd and fd.get("pid"):
            try:
                parent = psutil.Process(fd["pid"])
                children = parent.children(recursive=True)
                for c in children:
                    with suppress(psutil.NoSuchProcess, psutil.AccessDenied):
                        c.terminate()
                with suppress(psutil.NoSuchProcess, psutil.AccessDenied):
                    parent.terminate()
                gone, alive = psutil.wait_procs([parent] + children, timeout=5)
                for s in alive:
                    with suppress(psutil.NoSuchProcess, psutil.AccessDenied):
                        s.kill()
            except psutil.NoSuchProcess:
                pass

        if fid in self._logs:
            with suppress(Exception):
                h = self._logs.pop(fid)
                h.write(f"\n[WhiteWolf] Stop: {datetime.now().isoformat()}\n")
                h.close()

        self.procs.pop(fid, None)
        self._res_cache.pop(fid, None)
        self._watchdog_data.pop(fid, None)

        if fd and fd.get("started_at"):
            try:
                started = datetime.fromisoformat(fd["started_at"])
                runtime = int((datetime.now() - started).total_seconds())
                self.db.update_file(fid, total_runtime=(fd.get("total_runtime") or 0) + runtime)
            except Exception:
                pass

        self.db.set_status(fid, "stopped")
        metrics.increment("processes_stopped")
        return True

    async def restart(self, fid: int) -> Tuple[bool, str]:
        await self.stop(fid)
        await asyncio.sleep(1)
        fd = self.db.file(fid)
        if not fd:
            return False, "Not found"
        fp = Path(fd["file_path"])
        if not fp.exists():
            return False, "Missing"
        return await self.run(fid, fp)

    def _can_restart(self, fid: int) -> bool:
        now = time.time()
        self._restarts[fid] = [t for t in self._restarts[fid] if now - t < AUTO_RESTART_WINDOW]
        fd = self.db.file(fid)
        mx = fd.get("max_restarts", AUTO_RESTART_MAX) if fd else AUTO_RESTART_MAX
        return len(self._restarts[fid]) < mx

    async def check(self) -> List[Dict]:
        events = []
        for fid, p in list(self.procs.items()):
            if p.returncode is not None:
                self.procs.pop(fid)
                if fid in self._logs:
                    with suppress(Exception):
                        h = self._logs.pop(fid)
                        h.write(f"\n[WhiteWolf] Exit: code={p.returncode} time={datetime.now().isoformat()}\n")
                        h.close()

                fd = self.db.file(fid)
                if not fd:
                    continue

                ec = p.returncode
                self._error_counts[fid] = self._error_counts.get(fid, 0) + 1

                if self._error_counts[fid] >= MAX_ERRORS_BEFORE_DISABLE:
                    self.db.set_status(fid, "error")
                    self.db.update_file(fid, auto_restart=0, error_message=f"Disabled: {MAX_ERRORS_BEFORE_DISABLE} consecutive errors")
                    events.append({"type": "disabled", "file_id": fid, "user_id": fd["user_id"], "filename": fd["filename"]})
                    continue

                if fd.get("auto_restart") and self._can_restart(fid):
                    self._restarts[fid].append(time.time())
                    fp = Path(fd["file_path"])
                    if fp.exists():
                        rc = (fd.get("restart_count") or 0) + 1
                        self.db.update_file(fid, restart_count=rc, last_restart=datetime.now().isoformat())
                        delay = min(2 ** len(self._restarts[fid]), 30)
                        await asyncio.sleep(delay)
                        ok, _ = await self.run(fid, fp)
                        events.append({"type": "auto_restart", "file_id": fid, "user_id": fd["user_id"],
                                        "filename": fd["filename"], "success": ok, "exit_code": ec, "count": rc})
                        continue

                self.db.set_status(fid, "stopped")
                self.db.update_file(fid, error_message=f"Exit: {ec}")
                events.append({"type": "stopped", "file_id": fid, "user_id": fd["user_id"],
                                "filename": fd["filename"], "exit_code": ec})

        for f in self.db.running():
            fid = f["file_id"]
            if fid not in self.procs:
                pid = f.get("pid")
                if pid:
                    try:
                        psutil.Process(pid)
                    except psutil.NoSuchProcess:
                        self.db.set_status(fid, "stopped")
                        self.db.update_file(fid, error_message="Orphan lost")
                        events.append({"type": "orphan", "file_id": fid, "user_id": f["user_id"], "filename": f["filename"]})
                else:
                    self.db.set_status(fid, "stopped")

        return events

    async def check_resources(self) -> List[Dict]:
        violations = []
        for fid in list(self.procs.keys()):
            usage = self.resources(fid)
            if not usage:
                continue
            fd = self.db.file(fid)
            if not fd:
                continue
            ml = fd.get("memory_limit", 512)
            if usage["memory_mb"] > ml:
                violations.append({"type": "memory", "file_id": fid, "user_id": fd["user_id"],
                                    "filename": fd["filename"], "current": usage["memory_mb"], "limit": ml})
        return violations

    def resources(self, fid: int) -> Optional[Dict]:
        now = time.time()
        cached = self._res_cache.get(fid)
        if cached and now - cached[0] < 5:
            return cached[1]
        fd = self.db.file(fid)
        if not fd or not fd.get("pid"):
            return None
        try:
            p = psutil.Process(fd["pid"])
            mem = p.memory_info()
            cpu = p.cpu_percent(interval=0.1)
            children = p.children(recursive=True)
            cmem = sum(c.memory_info().rss for c in children if c.is_running())
            r = {
                "cpu": cpu, "memory_mb": round((mem.rss + cmem) / 1048576, 2),
                "vms_mb": round(mem.vms / 1048576, 2), "threads": p.num_threads(),
                "children": len(children), "status": p.status(),
                "uptime": str(timedelta(seconds=int(now - p.create_time()))),
                "open_files": len(p.open_files()), "connections": len(p.connections()),
            }
            self._res_cache[fid] = (now, r)
            return r
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            self._res_cache.pop(fid, None)
            return None

    async def start_all(self):
        started = failed = 0
        for f in self.db.running():
            fp = Path(f["file_path"])
            if fp.exists():
                ok, _ = await self.run(f["file_id"], fp)
                if ok:
                    started += 1
                else:
                    failed += 1
            else:
                self.db.set_status(f["file_id"], "error")
                self.db.update_file(f["file_id"], error_message="Missing")
                failed += 1
        logger.info(f"Restored {started}/{started + failed}")

    def sys_stats(self) -> Dict:
        cpu = psutil.cpu_percent(interval=0.5)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        net = psutil.net_io_counters()
        load = os.getloadavg() if hasattr(os, 'getloadavg') else (0, 0, 0)
        return {
            "cpu": cpu, "cores": psutil.cpu_count(), "load": f"{load[0]:.1f},{load[1]:.1f},{load[2]:.1f}",
            "ram_total": round(mem.total / 1073741824, 1), "ram_used": round(mem.used / 1073741824, 1),
            "ram_pct": mem.percent, "ram_avail": round(mem.available / 1073741824, 1),
            "disk_total": round(disk.total / 1073741824, 1), "disk_used": round(disk.used / 1073741824, 1),
            "disk_pct": disk.percent, "disk_free": round(disk.free / 1073741824, 1),
            "net_up": round(net.bytes_sent / 1073741824, 2), "net_down": round(net.bytes_recv / 1073741824, 2),
            "procs": len(self.procs), "max_procs": MAX_CONCURRENT,
            "uptime": str(timedelta(seconds=int(time.time() - psutil.boot_time()))),
            "py": sys.version.split()[0], "platform": platform.platform(),
        }

    async def stop_all(self):
        for fid in list(self.procs.keys()):
            await self.stop(fid)
            self.db.set_status(fid, "running")


class FileManager:
    def __init__(self, db: Database):
        self.db = db

    async def save(self, bot_inst: Bot, uid: int, doc: types.Document) -> Tuple[str, Path, str, int]:
        udir = USER_FILES_DIR / str(uid)
        udir.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r'[^\w\-.]', '_', doc.file_name)
        if not safe.endswith('.py'):
            safe += '.py'
        fp = udir / safe
        c = 1
        base = fp.stem
        while fp.exists():
            fp = udir / f"{base}_{c}.py"
            c += 1
        f = await bot_inst.download(doc)
        async with aiofiles.open(fp, "wb") as fh:
            await fh.write(f.read())
        fhash = integrity.compute_hash(fp)
        return fp.name, fp, fhash, fp.stat().st_size

    def logs(self, fid: int, lines: int = 100) -> str:
        lf = LOGS_DIR / f"file_{fid}.log"
        if not lf.exists():
            return "📭 لا سجلات."
        try:
            content = lf.read_text(encoding="utf-8", errors="replace")
            ls = content.splitlines()
            return "\n".join(ls[-lines:]) if len(ls) > lines else content
        except Exception:
            return "❌ خطأ."

    def clear_logs(self, fid: int):
        lf = LOGS_DIR / f"file_{fid}.log"
        if lf.exists():
            lf.write_text(f"[WhiteWolf] Cleared: {datetime.now().isoformat()}\n")

    async def delete(self, fid: int):
        fd = self.db.file(fid)
        if fd:
            Path(fd["file_path"]).unlink(missing_ok=True)
            (LOGS_DIR / f"file_{fid}.log").unlink(missing_ok=True)
        self.db.del_file(fid)

    def read(self, fp: Path, max_chars: int = 4000) -> str:
        try:
            c = fp.read_text(encoding="utf-8", errors="replace")
            return c[:max_chars] + f"\n...[+{len(c)-max_chars}]" if len(c) > max_chars else c
        except Exception as e:
            return f"Error: {e}"

    def rotate(self, fid: int):
        lf = LOGS_DIR / f"file_{fid}.log"
        if not lf.exists():
            return
        try:
            lines = lf.read_text(encoding="utf-8", errors="replace").splitlines()
            if len(lines) > LOG_ROTATION:
                keep = lines[-(LOG_ROTATION // 2):]
                lf.write_text(f"[WhiteWolf] Rotated: {datetime.now().isoformat()}\n" + "\n".join(keep) + "\n")
        except Exception:
            pass


class AIAssistant:
    def __init__(self):
        self.client = None
        self._cache: Dict[int, List[Dict]] = defaultdict(list)
        if OLLAMA_AVAILABLE:
            with suppress(Exception):
                self.client = OllamaFreeAPI()

    @property
    def ok(self) -> bool:
        return self.client is not None

    async def chat(self, uid: int, prompt: str) -> str:
        if not self.ok:
            return "🚫 AI غير متوفر."
        self._cache[uid].append({"role": "user", "content": prompt})
        if len(self._cache[uid]) > 10:
            self._cache[uid] = self._cache[uid][-10:]
        ctx = "\n".join([f"{m['role']}: {m['content']}" for m in self._cache[uid][-5:]])
        fp = f"أنت مساعد Python متخصص. أجب بالعربية.\n\n{ctx}\nAssistant:"
        try:
            r = await asyncio.to_thread(self.client.chat, model="llama3.2:3b", prompt=fp, temperature=0.7)
            result = r.strip() if r else "لا رد."
            self._cache[uid].append({"role": "assistant", "content": result})
            metrics.increment("ai_requests")
            return result
        except Exception as e:
            return f"❌ {str(e)[:200]}"

    async def analyze(self, code: str) -> str:
        if not self.ok:
            return "🚫"
        try:
            r = await asyncio.to_thread(self.client.chat, model="llama3.2:3b",
                prompt=f"حلل الكود:\n```python\n{code[:3000]}\n```\n1.وصف 2.أخطاء 3.أمان 4.تحسينات", temperature=0.3)
            return r.strip() if r else "لا تحليل."
        except Exception as e:
            return f"❌ {e}"

    def clear(self, uid: int):
        self._cache.pop(uid, None)


class UploadStates(StatesGroup):
    waiting = State()

class BroadcastStates(StatesGroup):
    waiting = State()
    confirm = State()

class AddChannelStates(StatesGroup):
    waiting = State()

class AIStates(StatesGroup):
    chatting = State()

class AdminUserStates(StatesGroup):
    waiting_id = State()

class AdminBanStates(StatesGroup):
    waiting_reason = State()

class AdminLimitStates(StatesGroup):
    waiting_value = State()


db = Database(DB_PATH)
pm = ProcessManager(db)
fm = FileManager(db)
ai = AIAssistant()
rl = RateLimiter()

bot = Bot(token=TOKEN, parse_mode=ParseMode.HTML)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)
_start_time = time.time()

E = {"pending": "⏳", "approved": "✅", "running": "🟢", "stopped": "🔴", "error": "❌", "rejected": "🚫"}

def se(s): return E.get(s, "❓")
def fs(b):
    if b == 0: return "0B"
    for u in ["B","KB","MB","GB"]:
        if b < 1024: return f"{b:.1f}{u}"
        b /= 1024
    return f"{b:.1f}TB"
def tr(t, m=4000): return t[:m] + "\n...[مقتطع]" if len(t) > m else t
def fd(s):
    if s < 60: return f"{s}ث"
    elif s < 3600: return f"{s//60}د"
    elif s < 86400: return f"{s//3600}س{(s%3600)//60}د"
    return f"{s//86400}ي{(s%86400)//3600}س"
def is_owner(uid): return uid == OWNER_ID

pending_actions: Dict[int, Update] = {}

class SubscriptionMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: Update, data: dict):
        if event.message and event.message.from_user:
            user_id = event.message.from_user.id
        elif event.callback_query and event.callback_query.from_user:
            user_id = event.callback_query.from_user.id
        else:
            return await handler(event, data)

        if user_id == OWNER_ID:
            return await handler(event, data)

        ok, missing = await check_subscription(user_id)
        if ok:
            return await handler(event, data)

        if isinstance(event, types.Update):
            if event.callback_query and event.callback_query.data == "check_sub":
                return await handler(event, data)

            pending_actions[user_id] = event

            if event.message:
                await event.message.answer(
                    f"📢 يرجى الانضمام إلى القنوات التالية لتتمكن من استخدام البوت:\n\n",
                    reply_markup=build_subscription_keyboard(missing)
                )
            elif event.callback_query:
                await event.callback_query.message.edit_text(
                    f"📢 يرجى الانضمام إلى القنوات التالية لتتمكن من استخدام البوت:\n\n",
                    reply_markup=build_subscription_keyboard(missing)
                )
        return

def build_subscription_keyboard(missing: list) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for ch in missing:
        builder.button(text=f"📢 {ch.get('channel_title', ch['channel_username'])}", url=f"https://t.me/{ch['channel_username'].lstrip('@')}")
    builder.button(text="✅ تحقق", callback_data="check_sub")
    builder.adjust(1)
    return builder.as_markup()

async def check_subscription(user_id: int) -> Tuple[bool, list]:
    channels = db.channels()
    if not channels:
        return True, []
    missing = []
    for ch in channels:
        try:
            member = await bot.get_chat_member(ch["channel_id"], user_id)
            if member.status in ["left", "kicked"]:
                missing.append(ch)
        except Exception:
            continue
    return len(missing) == 0, missing

@dp.callback_query(F.data == "check_sub")
async def handle_check_sub(callback: CallbackQuery):
    user_id = callback.from_user.id
    ok, missing = await check_subscription(user_id)
    if ok:
        await callback.answer("✅ تم التحقق!", show_alert=True)
        if user_id in pending_actions:
            update = pending_actions.pop(user_id)
            await dp.process_update(update)
        else:
            await callback.message.edit_text("✅ أنت مشترك الآن!", reply_markup=mkb(user_id))
    else:
        await callback.answer(f"❌ لا زلت غير مشترك في {len(missing)} قناة", show_alert=True)
        await callback.message.edit_text(
            f"📢 يرجى الانضمام إلى القنوات التالية:\n\n",
            reply_markup=build_subscription_keyboard(missing)
        )


def mkb(uid):
    n = len(db.unread(uid))
    nb = f" ({n})" if n else ""
    rows = [
        [InlineKeyboardButton(text="📁 ملفاتي", callback_data=cb_data("my_files")),
         InlineKeyboardButton(text="⬆️ رفع", callback_data=cb_data("upload"))],
        [InlineKeyboardButton(text="⭐️ إحالة", callback_data=cb_data("ref")),
         InlineKeyboardButton(text="📊 إحصائيات", callback_data=cb_data("stats"))],
    ]
    if OLLAMA_AVAILABLE:
        rows.append([InlineKeyboardButton(text="🤖 AI", callback_data=cb_data("ai_chat"))])
    rows.append([
        InlineKeyboardButton(text=f"🔔{nb}", callback_data=cb_data("notif")),
        InlineKeyboardButton(text="ℹ️ حول", callback_data=cb_data("about")),
    ])
    if is_owner(uid):
        rows.append([InlineKeyboardButton(text="🔧 تحكم", callback_data=cb_data("admin"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def bb(cd="back"): return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙", callback_data=cb_data(cd))]])
def yk(y, n): return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅", callback_data=cb_data(y)), InlineKeyboardButton(text="❌", callback_data=cb_data(n))]])

async def se_m(m, text, rk=None, **kw):
    try:
        await m.edit_text(text, reply_markup=rk, **kw)
    except TelegramBadRequest as e:
        if "not modified" not in str(e): raise

async def ss(uid, text, **kw):
    with suppress(TelegramForbiddenError, TelegramBadRequest):
        try:
            await bot.send_message(uid, text, **kw)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            with suppress(Exception):
                await bot.send_message(uid, text, **kw)


@dp.message(CommandStart())
async def h_start(m: Message, s: FSMContext):
    await s.clear()
    u = m.from_user
    args = m.text.split()
    ref = None
    if len(args) > 1 and args[1].startswith("ref_"):
        with suppress(ValueError):
            r = int(args[1][4:])
            if r != u.id: ref = r

    is_new = db.add_user(u.id, u.username, u.first_name, u.last_name, u.language_code, ref)
    if db.is_banned(u.id):
        await m.answer("🚫 محظور.")
        return

    ok, nj = await check_subscription(u.id)
    if not ok:
        await m.answer(f"📢 انضم للقنوات ({len(nj)}):", reply_markup=build_subscription_keyboard(nj))
        return

    if is_new and ref:
        await ss(ref, "🎉 +1 إحالة! ⭐️")

    ud = db.user(u.id)
    sessions.create_session(u.id)
    await m.answer(
        f"👋 <b>{u.first_name}</b>\n🐺 White Wolf v{VERSION}\n"
        f"⭐️ {ud['points']} | 📁 {db.active_count(u.id)}",
        reply_markup=mkb(u.id))


@dp.callback_query(F.data == "back")
async def h_back(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await c.answer()
    ud = db.user(c.from_user.id)
    if not ud: return
    if db.is_banned(c.from_user.id):
        await se_m(c.message, "🚫")
        return
    await se_m(c.message, f"🏠 ⭐️{ud['points']} | 📁{db.active_count(c.from_user.id)}", reply_markup=mkb(c.from_user.id))

@dp.message(Command("cancel"))
async def h_cancel(m: Message, s: FSMContext):
    await s.clear()
    await m.answer("❌", reply_markup=mkb(m.from_user.id))

@dp.callback_query(F.data == "notif")
async def h_notif(c: CallbackQuery):
    await c.answer()
    ns = db.unread(c.from_user.id)
    if not ns:
        await se_m(c.message, "🔔 لا إشعارات.", reply_markup=bb())
        return
    t = f"🔔 ({len(ns)})\n\n"
    for n in ns[:10]:
        t += f"• {n['message']}\n  <i>{n['created_at'][:16]}</i>\n\n"
    db.read_all(c.from_user.id)
    await se_m(c.message, tr(t), reply_markup=bb())

@dp.callback_query(F.data == "my_files")
async def h_files(c: CallbackQuery):
    await c.answer()
    fs_list = db.user_files(c.from_user.id)
    if not fs_list:
        await se_m(c.message, "📭", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬆️ رفع", callback_data=cb_data("upload"))],
            [InlineKeyboardButton(text="🔙", callback_data=cb_data("back"))]]))
        return
    b = InlineKeyboardBuilder()
    t = f"📁 ({len(fs_list)})\n\n"
    for f in fs_list[:20]:
        t += f"{se(f['status'])} <code>{f['filename']}</code>\n"
        b.button(text=f"{se(f['status'])} {f['filename'][:20]}", callback_data=cb_data(f"f_{f['file_id']}"))
    b.button(text="🔙", callback_data=cb_data("back"))
    b.adjust(1)
    await se_m(c.message, t, reply_markup=b.as_markup())

@dp.callback_query(F.data.startswith("f_"))
async def h_manage(c: CallbackQuery):
    await c.answer()
    fid = int(c.data[2:])
    fd_data = db.file(fid)
    if not fd_data:
        await se_m(c.message, "❌", reply_markup=bb("my_files"))
        return
    uid = c.from_user.id
    if fd_data["user_id"] != uid and not is_owner(uid):
        return

    rows = []
    if fd_data["status"] == "running":
        rows.append([InlineKeyboardButton(text="⏹", callback_data=cb_data(f"sf_{fid}")),
                      InlineKeyboardButton(text="🔄", callback_data=cb_data(f"rf_{fid}"))])
        rows.append([InlineKeyboardButton(text="📊", callback_data=cb_data(f"rs_{fid}"))])
    elif fd_data["status"] in ("approved", "stopped", "error"):
        rows.append([InlineKeyboardButton(text="▶️", callback_data=cb_data(f"st_{fid}"))])
    rows.append([InlineKeyboardButton(text="📜 سجل", callback_data=cb_data(f"lf_{fid}")),
                  InlineKeyboardButton(text="📄 كود", callback_data=cb_data(f"cf_{fid}"))])
    rows.append([InlineKeyboardButton(text="🧹", callback_data=cb_data(f"cl_{fid}")),
                  InlineKeyboardButton(text="🔕" if fd_data.get("auto_restart") else "🔔", callback_data=cb_data(f"ar_{fid}"))])
    rows.append([InlineKeyboardButton(text="🗑", callback_data=cb_data(f"df_{fid}")),
                  InlineKeyboardButton(text="🔙", callback_data=cb_data("my_files"))])

    ri = ""
    if fd_data["status"] == "running":
        u = pm.resources(fid)
        if u:
            ri = f"\n📊 CPU:{u['cpu']}% RAM:{u['memory_mb']}MB ⏱{u['uptime']}"

    ei = ""
    if fd_data.get("error_message"):
        ei = f"\n⚠️ <code>{fd_data['error_message'][:120]}</code>"

    rt = fd_data.get("total_runtime") or 0
    t = (f"{se(fd_data['status'])} <b>{fd_data['filename']}</b>\n\n"
         f"📋 {fd_data['status']} | 📦 {fs(fd_data.get('file_size',0))}\n"
         f"📅 {fd_data['created_at'][:16]} | 🔄 {fd_data.get('restart_count',0)}x\n"
         f"⏱ {fd(rt)} | 🔒 Risk:{fd_data.get('risk_score',0)}{ri}{ei}")
    await se_m(c.message, t, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.startswith("st_"))
async def h_start_f(c: CallbackQuery):
    await c.answer("⏳")
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data: return
    uid = c.from_user.id
    if fd_data["user_id"] != uid and not is_owner(uid): return
    fp = Path(fd_data["file_path"])
    if not fp.exists():
        await se_m(c.message, "❌ مفقود.", reply_markup=bb("my_files"))
        return
    ok, msg = await pm.run(fid, fp)
    await se_m(c.message, f"{'✅' if ok else '❌'} {fd_data['filename']}\n{msg}", reply_markup=bb(f"f_{fid}"))

@dp.callback_query(F.data.startswith("sf_"))
async def h_stop_f(c: CallbackQuery):
    await c.answer("⏳")
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data: return
    if fd_data["user_id"] != c.from_user.id and not is_owner(c.from_user.id): return
    await pm.stop(fid)
    await se_m(c.message, f"⏹ {fd_data['filename']}", reply_markup=bb(f"f_{fid}"))

@dp.callback_query(F.data.startswith("rf_"))
async def h_restart_f(c: CallbackQuery):
    await c.answer("⏳")
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data: return
    if fd_data["user_id"] != c.from_user.id and not is_owner(c.from_user.id): return
    ok, msg = await pm.restart(fid)
    await se_m(c.message, f"{'✅' if ok else '❌'} {fd_data['filename']}\n{msg}", reply_markup=bb(f"f_{fid}"))

@dp.callback_query(F.data.startswith("lf_"))
async def h_logs_f(c: CallbackQuery):
    await c.answer()
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data: return
    if fd_data["user_id"] != c.from_user.id and not is_owner(c.from_user.id): return
    logs = fm.logs(fid)
    if len(logs) > 3500:
        await c.message.answer_document(BufferedInputFile(logs.encode(), f"logs_{fid}.txt"))
    else:
        await se_m(c.message, f"📜 <b>{fd_data['filename']}</b>\n<pre>{tr(logs,3500)}</pre>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔄", callback_data=cb_data(f"lf_{fid}"))],
                [InlineKeyboardButton(text="🔙", callback_data=cb_data(f"f_{fid}"))]]))

@dp.callback_query(F.data.startswith("cf_"))
async def h_code_f(c: CallbackQuery):
    await c.answer()
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data: return
    if fd_data["user_id"] != c.from_user.id and not is_owner(c.from_user.id): return
    content = fm.read(Path(fd_data["file_path"]))
    if len(content) > 3500:
        await c.message.answer_document(BufferedInputFile(content.encode(), fd_data["filename"]))
    else:
        await se_m(c.message, f"📄 <pre>{tr(content,3500)}</pre>", reply_markup=bb(f"f_{fid}"))

@dp.callback_query(F.data.startswith("rs_"))
async def h_res(c: CallbackQuery):
    await c.answer()
    fid = int(c.data[3:])
    u = pm.resources(fid)
    if not u:
        await c.answer("📊 لا بيانات.", show_alert=True)
        return
    fd_data = db.file(fid)
    t = (f"📊 <b>{fd_data['filename']}</b>\n\n"
         f"🖥 CPU: {u['cpu']}%\n💾 RAM: {u['memory_mb']}MB (VMS:{u['vms_mb']}MB)\n"
         f"🧵 Threads: {u['threads']} | Children: {u['children']}\n"
         f"📂 Files: {u['open_files']} | 🌐 Conn: {u['connections']}\n"
         f"📡 {u['status']} | ⏱ {u['uptime']}")
    await se_m(c.message, t, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄", callback_data=cb_data(f"rs_{fid}"))],
        [InlineKeyboardButton(text="🔙", callback_data=cb_data(f"f_{fid}"))]]))

@dp.callback_query(F.data.startswith("cl_"))
async def h_clear(c: CallbackQuery):
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data: return
    if fd_data["user_id"] != c.from_user.id and not is_owner(c.from_user.id): return
    fm.clear_logs(fid)
    await c.answer("✅", show_alert=True)

@dp.callback_query(F.data.startswith("ar_"))
async def h_ar(c: CallbackQuery):
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data: return
    if fd_data["user_id"] != c.from_user.id and not is_owner(c.from_user.id): return
    nv = not fd_data.get("auto_restart", True)
    db.update_file(fid, auto_restart=int(nv))
    await c.answer(f"{'✅' if nv else '🔕'}", show_alert=True)

@dp.callback_query(F.data.startswith("df_"))
async def h_del(c: CallbackQuery):
    await c.answer()
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data: return
    if fd_data["user_id"] != c.from_user.id and not is_owner(c.from_user.id): return
    await se_m(c.message, f"🗑 حذف <b>{fd_data['filename']}</b>?", reply_markup=yk(f"dc_{fid}", f"f_{fid}"))

@dp.callback_query(F.data.startswith("dc_"))
async def h_del_c(c: CallbackQuery):
    await c.answer()
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data: return
    if fd_data["user_id"] != c.from_user.id and not is_owner(c.from_user.id): return
    if fd_data["status"] == "running":
        await pm.stop(fid)
    await fm.delete(fid)
    db.log(c.from_user.id, "delete", fd_data["filename"])
    await se_m(c.message, f"🗑 {fd_data['filename']}", reply_markup=bb("my_files"))

@dp.callback_query(F.data == "upload")
async def h_upload(c: CallbackQuery, state: FSMContext):
    await c.answer()
    uid = c.from_user.id
    if db.is_banned(uid): return
    ok_f, reason_f = flood.check(uid)
    if not ok_f:
        await c.answer(reason_f, show_alert=True)
        return
    ok_ch, nj = await check_subscription(uid)
    if not ok_ch:
        await se_m(c.message, f"📢 انضم ({len(nj)}):", reply_markup=build_subscription_keyboard(nj))
        return
    ud = db.user(uid)
    ac = db.active_count(uid)
    mf = ud.get("max_files", MAX_FILES_FREE)
    if ac >= mf:
        await se_m(c.message, f"❌ الحد ({mf}). احذف ملفاً.", reply_markup=bb())
        return
    if ud.get("daily_uploads", 0) >= MAX_UPLOAD_PER_DAY:
        await se_m(c.message, f"❌ الحد اليومي ({MAX_UPLOAD_PER_DAY}).", reply_markup=bb())
        return
    await se_m(c.message, f"📤 أرسل .py\n📏 {fs(MAX_FILE_SIZE)} | متبقي: {mf-ac}\n⚠️ الملفات المشفرة مرفوضة\n/cancel", reply_markup=bb())
    await state.set_state(UploadStates.waiting)

@dp.message(UploadStates.waiting, F.document)
async def h_upload_recv(m: Message, state: FSMContext):
    doc = m.document
    if not doc.file_name.endswith(".py"):
        await m.reply("❌ .py فقط")
        return
    if doc.file_size > MAX_FILE_SIZE:
        await m.reply(f"❌ كبير. الحد: {fs(MAX_FILE_SIZE)}")
        return

    pm_msg = await m.reply("⏳ معالجة...")

    try:
        filename, fp, fhash, fsize = await fm.save(bot, m.from_user.id, doc)
    except Exception as e:
        await pm_msg.edit_text(f"❌ {str(e)[:200]}")
        await state.clear()
        return

    if db.hash_banned(fhash):
        fp.unlink(missing_ok=True)
        await pm_msg.edit_text("🚫 ملف محظور.")
        db.log(m.from_user.id, "blocked_upload", f"hash={fhash[:16]}", severity="warn")
        await state.clear()
        return

    content = fp.read_text(encoding="utf-8", errors="ignore")

    is_obf, obf_warnings, obf_risk = CodeAnalyzer.is_obfuscated(content)
    if is_obf:
        fp.unlink(missing_ok=True)
        db.quarantine_file(m.from_user.id, filename, fhash, "Obfuscated code detected", obf_risk)
        db.log(m.from_user.id, "obfuscated_rejected", f"{filename} risk={obf_risk}", severity="critical")

        ud = db.user(m.from_user.id)
        wc = (ud.get("warn_count") or 0) + 1
        db.update_user(m.from_user.id, warn_count=wc, trust_score=max(0, (ud.get("trust_score") or 50) - 10))
        if wc >= 3:
            db.ban(m.from_user.id, "رفع ملفات مشفرة متكرر", duration=86400)
            await pm_msg.edit_text("🚫 تم حظرك مؤقتاً لرفع ملفات مشفرة.")
        else:
            await pm_msg.edit_text(
                f"🚫 <b>مرفوض: ملف مشفّر/مبهم</b>\n\n"
                f"⚠️ Risk Score: {obf_risk}\n"
                f"تحذيرات:\n" + "\n".join(obf_warnings[:5]) +
                f"\n\n⚠️ تحذير {wc}/3 - الحظر عند 3",
                reply_markup=mkb(m.from_user.id))
        await state.clear()
        return

    syntax_ok, syntax_err = CodeAnalyzer.validate_syntax(content)
    complexity = CodeAnalyzer.count_complexity(content)
    scan_result = json.dumps({"obf_risk": obf_risk, "syntax_ok": syntax_ok, "complexity": complexity}, ensure_ascii=False)

    wt = ""
    if obf_warnings:
        wt = "\n⚠️ " + "\n⚠️ ".join(obf_warnings[:3])
    if not syntax_ok:
        wt += f"\n❌ Syntax: {syntax_err}"

    fid = db.add_file(m.from_user.id, filename, str(fp), fhash, fsize, obf_risk, scan_result)
    metrics.increment("files_uploaded")

    await pm_msg.edit_text(
        f"✅ <code>{filename}</code> | 🔢{fid}\n"
        f"📦 {fs(fsize)} | 🔒 Risk:{obf_risk}\n"
        f"📊 {complexity['lines']}L {complexity['functions']}F {complexity['classes']}C\n"
        f"⏳ بانتظار الموافقة{wt}",
        reply_markup=mkb(m.from_user.id))

    ri = "🟢" if obf_risk < 3 else "🟡" if obf_risk < 7 else "🔴"
    admin_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ موافقة", callback_data=cb_data(f"aa_{fid}")),
         InlineKeyboardButton(text="❌ رفض", callback_data=cb_data(f"aj_{fid}"))],
        [InlineKeyboardButton(text="📄 عرض", callback_data=cb_data(f"av_{fid}")),
         InlineKeyboardButton(text="🔍 AI", callback_data=cb_data(f"az_{fid}"))],
        [InlineKeyboardButton(text="🚫 حظر Hash", callback_data=cb_data(f"ah_{fid}"))]])

    await ss(OWNER_ID,
        f"📁 <b>ملف جديد</b>\n👤 @{m.from_user.username or m.from_user.id}\n"
        f"📄 <code>{filename}</code> | 🔢{fid}\n"
        f"📦 {fs(fsize)} | {ri} Risk:{obf_risk}\n"
        f"📊 {complexity['lines']}L {complexity['functions']}F{wt}",
        reply_markup=admin_kb)
    await state.clear()

@dp.message(UploadStates.waiting)
async def h_upload_inv(m: Message):
    if m.text and m.text.startswith("/"): return
    await m.reply("📎 .py أو /cancel")

@dp.callback_query(F.data == "ref")
async def h_ref(c: CallbackQuery):
    await c.answer()
    uid = c.from_user.id
    rs = db.ref_stats(uid)
    me = await bot.get_me()
    link = f"https://t.me/{me.username}?start=ref_{uid}"
    recent = ""
    if rs["recent"]:
        recent = "\n👥 آخر:\n" + "\n".join(f"  @{r.get('username') or r.get('first_name') or '?'}" for r in rs["recent"][:5])
    await se_m(c.message,
        f"⭐️ <b>إحالة</b>\n\n🔗 <code>{link}</code>\n\n"
        f"👥 {rs['count']} | ⭐️ {rs['points']}{recent}",
        reply_markup=bb())

@dp.callback_query(F.data == "stats")
async def h_stats(c: CallbackQuery):
    await c.answer()
    ud = db.user(c.from_user.id)
    if not ud: return
    rs = db.ref_stats(c.from_user.id)
    files = db.user_files(c.from_user.id)
    running = sum(1 for f in files if f["status"] == "running")
    total_rt = sum(f.get("total_runtime") or 0 for f in files)
    total_sz = sum(f.get("file_size") or 0 for f in files)
    await se_m(c.message,
        f"📊 <b>{ud['first_name']}</b>\n\n"
        f"⭐️ {ud['points']} | 👥 {rs['count']}\n"
        f"📁 {len(files)} (🟢{running})\n"
        f"⏱ {fd(total_rt)} | 📦 {fs(total_sz)}\n"
        f"🔒 Trust: {ud.get('trust_score',50)}/100\n"
        f"📅 {ud['joined_date'][:10]}",
        reply_markup=bb())

@dp.callback_query(F.data == "about")
async def h_about(c: CallbackQuery):
    await c.answer()
    bt = fd(int(time.time() - _start_time))
    await se_m(c.message,
        f"🐺 <b>White Wolf v{VERSION}</b>\n\n"
        f"🔒 تشفير متقدم للبيانات\n🛡 فحص أمني متعدد الطبقات\n"
        f"🚫 رفض تلقائي للملفات المشفرة\n🔄 إعادة تشغيل ذكية\n"
        f"📊 مراقبة موارد فورية\n🤖 AI مدمج\n"
        f"📢 قنوات إجبارية متعددة\n⭐️ نظام إحالة\n"
        f"🔔 إشعارات فورية\n🛡 حماية من الإغراق\n\n"
        f"⏱ Bot: {bt}\n👨‍💻 @{OWNER_USERNAME}\n© White Wolf",
        reply_markup=bb())

@dp.callback_query(F.data == "ai_chat")
async def h_ai(c: CallbackQuery, state: FSMContext):
    await c.answer()
    if not ai.ok:
        await se_m(c.message, "🚫 AI غير متوفر.", reply_markup=bb())
        return
    await se_m(c.message, "🤖 أرسل سؤالك. /cancel للخروج.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🧹 مسح", callback_data=cb_data("ai_cl"))],
            [InlineKeyboardButton(text="🔙", callback_data=cb_data("back"))]]))
    await state.set_state(AIStates.chatting)

@dp.callback_query(F.data == "ai_cl")
async def h_aicl(c: CallbackQuery):
    ai.clear(c.from_user.id)
    await c.answer("✅", show_alert=True)

@dp.message(AIStates.chatting, F.text)
async def h_ai_msg(m: Message, state: FSMContext):
    if m.text.startswith("/"):
        if m.text == "/cancel":
            await state.clear()
            ai.clear(m.from_user.id)
            await m.reply("✅", reply_markup=mkb(m.from_user.id))
        return
    if not rl.check(m.from_user.id, "ai"):
        await m.reply("⏳")
        return
    t = await m.reply("🤔")
    r = await ai.chat(m.from_user.id, m.text)
    await t.edit_text(r)

@dp.callback_query(F.data == "admin")
async def h_admin(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    s = db.stats()
    ss = pm.sys_stats()
    ms = metrics.get_summary()
    t = (f"🔧 <b>التحكم</b>\n\n"
         f"👥 {s['total_users']} (24h:{s['active_24h']}) 🚫{s['banned']}\n"
         f"📁 {s['total_files']} | ⏳{s['pending']} 🟢{s['running']} 🔴{s['stopped']} ❌{s['error']}\n"
         f"⭐️ {s['points']} | 👥 {s['referrals']} | 📢 {s['channels']}\n"
         f"+{s['new_today']}today +{s['new_week']}week | 🛡{s['security_events']}events\n"
         f"🔒 Quarantine: {s['quarantined']}\n\n"
         f"🖥 CPU:{ss['cpu']}% RAM:{ss['ram_pct']}% Disk:{ss['disk_pct']}%\n"
         f"📊 Proc:{ss['procs']}/{ss['max_procs']} | Net:↑{ss['net_up']}G↓{ss['net_down']}G\n"
         f"⏱ Uptime:{fd(int(ms['uptime']))}")

    rows = [
        [InlineKeyboardButton(text=f"⏳ معلقة({s['pending']})", callback_data=cb_data("ap")),
         InlineKeyboardButton(text="📁 ملفات", callback_data=cb_data("af"))],
        [InlineKeyboardButton(text="👥 مستخدمون", callback_data=cb_data("au")),
         InlineKeyboardButton(text="📢 قنوات", callback_data=cb_data("ach"))],
        [InlineKeyboardButton(text="📣 إذاعة", callback_data=cb_data("abc")),
         InlineKeyboardButton(text="📊 تفصيلي", callback_data=cb_data("ads"))],
        [InlineKeyboardButton(text="📋 نشاط", callback_data=cb_data("alog")),
         InlineKeyboardButton(text="🛡 أمان", callback_data=cb_data("asec"))],
        [InlineKeyboardButton(text="💾 نسخة", callback_data=cb_data("abk")),
         InlineKeyboardButton(text="🧹 تنظيف", callback_data=cb_data("acl"))],
        [InlineKeyboardButton(text="⏹ إيقاف الكل", callback_data=cb_data("asa")),
         InlineKeyboardButton(text="📈 مقاييس", callback_data=cb_data("amet"))],
        [InlineKeyboardButton(text="🔧 تحسين DB", callback_data=cb_data("aopt")),
         InlineKeyboardButton(text="🔐 تشفير", callback_data=cb_data("aenc"))],
        [InlineKeyboardButton(text="🔙", callback_data=cb_data("back"))],
    ]
    await se_m(c.message, t, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data == "ach")
async def h_channels(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    chs = db.channels()
    t = f"📢 <b>القنوات ({len(chs)})</b>\n\n"
    for i, ch in enumerate(chs, 1):
        t += f"{i}. {ch.get('channel_title') or ch['channel_username']}\n"
    if not chs:
        t += "لا قنوات.\n"
    rows = [[InlineKeyboardButton(text="➕ إضافة", callback_data=cb_data("ach_add"))]]
    if chs:
        rows.append([InlineKeyboardButton(text="➖ إزالة", callback_data=cb_data("ach_rm"))])
    rows.append([InlineKeyboardButton(text="🔙", callback_data=cb_data("admin"))])
    await se_m(c.message, t, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data == "ach_add")
async def h_ch_add(c: CallbackQuery, state: FSMContext):
    await c.answer()
    if not is_owner(c.from_user.id): return
    await se_m(c.message, "📢 أرسل @username أو ID\n/cancel")
    await state.set_state(AddChannelStates.waiting)

@dp.message(AddChannelStates.waiting)
async def h_ch_add_r(m: Message, state: FSMContext):
    if not is_owner(m.from_user.id): return
    t = m.text.strip()
    if t.startswith("/"):
        if t == "/cancel":
            await state.clear()
            await m.reply("❌", reply_markup=bb("ach"))
        return
    try:
        if not t.startswith("@") and not t.startswith("-"):
            t = "@" + t
        chat = await bot.get_chat(t)
        cid = str(chat.id)
        cu = chat.username or t
        if not cu.startswith("@"):
            cu = "@" + cu
        ct = chat.title or cu
        curl = f"https://t.me/{cu.lstrip('@')}"
        r = db.add_channel(cid, cu, ct, curl, m.from_user.id)
        if r == -1:
            await m.reply(f"⚠️ {cu} موجودة.", reply_markup=bb("ach"))
        else:
            await m.reply(f"✅ {ct} ({cu})", reply_markup=bb("ach"))
            db.log(m.from_user.id, "add_channel", cu)
    except Exception as e:
        await m.reply(f"❌ {str(e)[:200]}")
        return
    await state.clear()

@dp.callback_query(F.data == "ach_rm")
async def h_ch_rm(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    chs = db.channels()
    if not chs:
        await se_m(c.message, "لا قنوات.", reply_markup=bb("ach"))
        return
    b = InlineKeyboardBuilder()
    for ch in chs:
        b.button(text=f"❌ {ch.get('channel_title') or ch['channel_username']}", callback_data=cb_data(f"rch_{ch['id']}"))
    b.button(text="🔙", callback_data=cb_data("ach"))
    b.adjust(1)
    await se_m(c.message, "اختر للإزالة:", reply_markup=b.as_markup())

@dp.callback_query(F.data.startswith("rch_"))
async def h_ch_rm_x(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    ok = db.rm_channel(c.data[4:])
    await se_m(c.message, "✅" if ok else "❌", reply_markup=bb("ach"))
    if ok: db.log(c.from_user.id, "rm_channel", c.data[4:])

@dp.callback_query(F.data == "ap")
async def h_pending(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    ps = db.pending()
    if not ps:
        await se_m(c.message, "✅ لا معلقة.", reply_markup=bb("admin"))
        return
    b = InlineKeyboardBuilder()
    t = f"⏳ ({len(ps)})\n\n"
    for f in ps[:15]:
        un = f.get("username") or f.get("first_name") or str(f["user_id"])
        t += f"• <code>{f['filename']}</code> @{un} Risk:{f.get('risk_score',0)}\n"
        b.button(text=f"📄 {f['filename'][:18]}", callback_data=cb_data(f"rv_{f['file_id']}"))
    if len(ps) > 1:
        b.button(text="✅ موافقة الكل", callback_data=cb_data("aaa"))
    b.button(text="🔙", callback_data=cb_data("admin"))
    b.adjust(1)
    await se_m(c.message, t, reply_markup=b.as_markup())

@dp.callback_query(F.data == "aaa")
async def h_approve_all(c: CallbackQuery):
    await c.answer("⏳")
    if not is_owner(c.from_user.id): return
    ps = db.pending()
    ok = fail = 0
    for f in ps:
        fp = Path(f["file_path"])
        if fp.exists():
            content = fp.read_text(encoding="utf-8", errors="ignore")
            is_obf, _, risk = CodeAnalyzer.is_obfuscated(content)
            if is_obf:
                fail += 1
                continue
            db.set_status(f["file_id"], "approved")
            db.update_file(f["file_id"], approved_by=c.from_user.id)
            s, _ = await pm.run(f["file_id"], fp)
            if s: ok += 1
            else: fail += 1
            await ss(f["user_id"], f"✅ {f['filename']} {'🟢' if s else '❌'}")
            db.notify(f["user_id"], f"تمت الموافقة على {f['filename']}")
        else:
            fail += 1
    await se_m(c.message, f"✅{ok} ❌{fail}", reply_markup=bb("admin"))

@dp.callback_query(F.data.startswith("rv_"))
async def h_review(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data:
        await se_m(c.message, "❌", reply_markup=bb("ap"))
        return
    fp = Path(fd_data["file_path"])
    content = fm.read(fp, 2500) if fp.exists() else "مفقود"
    is_obf, warnings, risk = CodeAnalyzer.is_obfuscated(content) if fp.exists() else (True, ["مفقود"], 10)
    wt = "\n".join(warnings[:5]) if warnings else "لا شيء"
    ri = "🟢" if risk < 3 else "🟡" if risk < 7 else "🔴"
    complexity = CodeAnalyzer.count_complexity(content) if fp.exists() else {}

    rows = [
        [InlineKeyboardButton(text="✅ موافقة", callback_data=cb_data(f"aa_{fid}")),
         InlineKeyboardButton(text="❌ رفض", callback_data=cb_data(f"aj_{fid}"))],
        [InlineKeyboardButton(text="🔍 AI", callback_data=cb_data(f"az_{fid}")),
         InlineKeyboardButton(text="🚫 حظر", callback_data=cb_data(f"ah_{fid}"))],
        [InlineKeyboardButton(text="🔙", callback_data=cb_data("ap"))]]

    await se_m(c.message,
        f"📄 <code>{fd_data['filename']}</code>\n"
        f"👤 {fd_data['user_id']} | 📦 {fs(fd_data.get('file_size',0))}\n"
        f"{ri} Risk:{risk} | {wt}\n"
        f"📊 {complexity.get('lines',0)}L {complexity.get('functions',0)}F\n\n"
        f"<pre>{tr(content, 2500)}</pre>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.startswith("aa_"))
async def h_approve(c: CallbackQuery):
    await c.answer("⏳")
    if not is_owner(c.from_user.id): return
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data: return
    fp = Path(fd_data["file_path"])
    if not fp.exists():
        await se_m(c.message, "❌ مفقود.", reply_markup=bb("admin"))
        return

    content = fp.read_text(encoding="utf-8", errors="ignore")
    is_obf, _, risk = CodeAnalyzer.is_obfuscated(content)
    if is_obf:
        await se_m(c.message, f"🚫 ملف مشفّر (Risk:{risk}). لا يمكن الموافقة.", reply_markup=bb("ap"))
        return

    db.set_status(fid, "approved")
    db.update_file(fid, approved_by=c.from_user.id)
    ok, msg = await pm.run(fid, fp)
    await se_m(c.message, f"{'✅' if ok else '⚠️'} {fd_data['filename']}\n{msg}", reply_markup=bb("ap"))
    await ss(fd_data["user_id"], f"✅ {fd_data['filename']} {'🟢' if ok else '❌'}")
    db.notify(fd_data["user_id"], f"تمت الموافقة على {fd_data['filename']}")
    db.log(c.from_user.id, "approve", f"fid={fid}")
    metrics.increment("files_approved")

@dp.callback_query(F.data.startswith("aj_"))
async def h_reject(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data: return
    await fm.delete(fid)
    await se_m(c.message, f"❌ {fd_data['filename']}", reply_markup=bb("ap"))
    await ss(fd_data["user_id"], f"❌ تم رفض {fd_data['filename']}")
    db.notify(fd_data["user_id"], f"تم رفض {fd_data['filename']}", "warn")
    db.log(c.from_user.id, "reject", f"fid={fid}")

@dp.callback_query(F.data.startswith("av_"))
async def h_view(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data: return
    content = fm.read(Path(fd_data["file_path"]))
    if len(content) > 3500:
        await c.message.answer_document(BufferedInputFile(content.encode(), fd_data["filename"]))
    else:
        await se_m(c.message, f"<pre>{tr(content,3500)}</pre>", reply_markup=bb("ap"))

@dp.callback_query(F.data.startswith("az_"))
async def h_analyze(c: CallbackQuery):
    await c.answer("⏳")
    if not is_owner(c.from_user.id): return
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data: return
    if not ai.ok:
        await c.message.answer("🚫")
        return
    content = fm.read(Path(fd_data["file_path"]), 3000)
    r = await ai.analyze(content)
    await c.message.answer(f"🔍 <b>{fd_data['filename']}</b>\n\n{tr(r,3800)}", reply_markup=bb("ap"))

@dp.callback_query(F.data.startswith("ah_"))
async def h_ban_hash(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    fid = int(c.data[3:])
    fd_data = db.file(fid)
    if not fd_data or not fd_data.get("file_hash"): return
    db.ban_hash(fd_data["file_hash"], f"Admin banned fid={fid}", c.from_user.id)
    await se_m(c.message, f"🚫 Hash banned", reply_markup=bb("ap"))
    db.log(c.from_user.id, "ban_hash", fd_data["file_hash"][:16], severity="warn")

@dp.callback_query(F.data == "af")
async def h_all_files(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    files = db.all_files()
    if not files:
        await se_m(c.message, "📭", reply_markup=bb("admin"))
        return
    b = InlineKeyboardBuilder()
    t = f"📁 ({len(files)})\n\n"
    for f in files[:20]:
        t += f"{se(f['status'])} [{f['file_id']}] <code>{f['filename']}</code>\n"
        b.button(text=f"{se(f['status'])} {f['filename'][:16]}", callback_data=cb_data(f"f_{f['file_id']}"))
    b.button(text="🔙", callback_data=cb_data("admin"))
    b.adjust(1)
    await se_m(c.message, tr(t), reply_markup=b.as_markup())

@dp.callback_query(F.data == "au")
async def h_users(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    users = db.all_users()
    t = f"👥 ({len(users)})\n\n"
    for u in users[:30]:
        b_icon = "🚫" if u.get("is_banned") else ""
        t += f"{b_icon}<code>{u['user_id']}</code> @{u.get('username') or '?'} ⭐{u['points']} 🔒{u.get('trust_score',50)}\n"
    b = InlineKeyboardBuilder()
    b.button(text="🔍 بحث", callback_data=cb_data("aus"))
    b.button(text="🔙", callback_data=cb_data("admin"))
    b.adjust(1)
    await se_m(c.message, tr(t), reply_markup=b.as_markup())

@dp.callback_query(F.data == "aus")
async def h_search(c: CallbackQuery, state: FSMContext):
    await c.answer()
    if not is_owner(c.from_user.id): return
    await se_m(c.message, "🔍 User ID:")
    await state.set_state(AdminUserStates.waiting_id)

@dp.message(AdminUserStates.waiting_id)
async def h_user_lookup(m: Message, state: FSMContext):
    if not is_owner(m.from_user.id): return
    try:
        tid = int(m.text.strip())
    except ValueError:
        await m.reply("❌ رقم.")
        return
    ud = db.user(tid)
    if not ud:
        await m.reply("❌", reply_markup=bb("admin"))
        await state.clear()
        return
    files = db.user_files(tid)
    rs = db.ref_stats(tid)
    running = sum(1 for f in files if f["status"] == "running")
    rows = [
        [InlineKeyboardButton(text="✅ إلغاء حظر" if ud.get("is_banned") else "🚫 حظر",
                               callback_data=cb_data(f"aub_{tid}") if ud.get("is_banned") else cb_data(f"ab_{tid}")),
         InlineKeyboardButton(text="📁 ملفاته", callback_data=cb_data(f"auf_{tid}"))],
        [InlineKeyboardButton(text="📏 حدود", callback_data=cb_data(f"aul_{tid}")),
         InlineKeyboardButton(text="⭐️ +5", callback_data=cb_data(f"aup_{tid}"))],
        [InlineKeyboardButton(text="🔙", callback_data=cb_data("admin"))]]
    await m.reply(
        f"👤 <b>{ud['first_name']}</b>\n"
        f"🆔 <code>{ud['user_id']}</code> @{ud.get('username','?')}\n"
        f"⭐️ {ud['points']} | 📁 {len(files)} (🟢{running})\n"
        f"👥 {rs['count']} | 🔒 Trust:{ud.get('trust_score',50)}\n"
        f"🚫 {'نعم: '+(ud.get('ban_reason') or '') if ud.get('is_banned') else 'لا'}\n"
        f"📏 Max:{ud.get('max_files',MAX_FILES_FREE)} | ⚠️ Warns:{ud.get('warn_count',0)}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await state.clear()

@dp.callback_query(F.data.startswith("ab_"))
async def h_ban(c: CallbackQuery, state: FSMContext):
    await c.answer()
    if not is_owner(c.from_user.id): return
    await state.update_data(ban_target=int(c.data[3:]))
    await se_m(c.message, f"🚫 سبب حظر {c.data[3:]}:\n/cancel")
    await state.set_state(AdminBanStates.waiting_reason)

@dp.message(AdminBanStates.waiting_reason)
async def h_ban_r(m: Message, state: FSMContext):
    if not is_owner(m.from_user.id): return
    data = await state.get_data()
    tid = data.get("ban_target")
    if not tid:
        await state.clear()
        return
    db.ban(tid, m.text.strip())
    for f in db.user_files(tid):
        if f["status"] == "running":
            await pm.stop(f["file_id"])
    await m.reply(f"✅ حظر {tid}")
    await ss(tid, f"🚫 محظور: {m.text.strip()}")
    await state.clear()

@dp.callback_query(F.data.startswith("aub_"))
async def h_unban(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    tid = int(c.data[4:])
    db.unban(tid)
    await se_m(c.message, f"✅ إلغاء حظر {tid}", reply_markup=bb("admin"))
    await ss(tid, "✅ تم إلغاء حظرك.")

@dp.callback_query(F.data.startswith("auf_"))
async def h_ufiles(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    tid = int(c.data[4:])
    files = db.user_files(tid)
    if not files:
        await se_m(c.message, "📭", reply_markup=bb("admin"))
        return
    b = InlineKeyboardBuilder()
    for f in files[:15]:
        b.button(text=f"{se(f['status'])} {f['filename'][:18]}", callback_data=cb_data(f"f_{f['file_id']}"))
    b.button(text="🔙", callback_data=cb_data("admin"))
    b.adjust(1)
    await se_m(c.message, f"📁 {tid}", reply_markup=b.as_markup())

@dp.callback_query(F.data.startswith("aul_"))
async def h_limit(c: CallbackQuery, state: FSMContext):
    await c.answer()
    if not is_owner(c.from_user.id): return
    tid = int(c.data[4:])
    await state.update_data(limit_target=tid)
    ud = db.user(tid)
    await se_m(c.message, f"📏 حالي: {ud.get('max_files',MAX_FILES_FREE)}\nأرسل الجديد (1-100):\n/cancel")
    await state.set_state(AdminLimitStates.waiting_value)

@dp.message(AdminLimitStates.waiting_value)
async def h_limit_r(m: Message, state: FSMContext):
    if not is_owner(m.from_user.id): return
    data = await state.get_data()
    tid = data.get("limit_target")
    if not tid:
        await state.clear()
        return
    try:
        v = int(m.text.strip())
        if not 1 <= v <= 100:
            await m.reply("❌ 1-100")
            return
    except ValueError:
        await m.reply("❌")
        return
    db.update_user(tid, max_files=v)
    await m.reply(f"✅ {tid} → {v}", reply_markup=bb("admin"))
    await state.clear()

@dp.callback_query(F.data.startswith("aup_"))
async def h_addpts(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    tid = int(c.data[4:])
    ud = db.user(tid)
    db.update_user(tid, points=ud["points"] + 5)
    await se_m(c.message, f"✅ +5 → {tid}", reply_markup=bb("admin"))

@dp.callback_query(F.data == "abc")
async def h_bc(c: CallbackQuery, state: FSMContext):
    await c.answer()
    if not is_owner(c.from_user.id): return
    total = len(db.user_ids())
    await se_m(c.message, f"📣 {total} مستخدم.\nأرسل الرسالة.\n/cancel")
    await state.set_state(BroadcastStates.waiting)

@dp.message(BroadcastStates.waiting)
async def h_bc_r(m: Message, state: FSMContext):
    if not is_owner(m.from_user.id): return
    await state.update_data(bc_mid=m.message_id, bc_cid=m.chat.id)
    await m.reply("📣 إرسال؟", reply_markup=yk("bc_y", "bc_n"))
    await state.set_state(BroadcastStates.confirm)

@dp.callback_query(F.data == "bc_y", BroadcastStates.confirm)
async def h_bc_y(c: CallbackQuery, state: FSMContext):
    await c.answer()
    data = await state.get_data()
    mid, cid = data.get("bc_mid"), data.get("bc_cid")
    await state.clear()
    if not mid: return
    users = db.user_ids()
    p = await c.message.edit_text(f"📣 0/{len(users)}")
    ok = fail = blocked = 0
    for i, uid in enumerate(users):
        try:
            await bot.copy_message(uid, cid, mid)
            ok += 1
        except TelegramForbiddenError:
            blocked += 1; fail += 1
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            with suppress(Exception):
                await bot.copy_message(uid, cid, mid)
                ok += 1
        except Exception:
            fail += 1
        if (i+1) % 30 == 0:
            with suppress(Exception):
                await p.edit_text(f"📣 {i+1}/{len(users)} ✅{ok} ❌{fail}")
            await asyncio.sleep(1)
        else:
            await asyncio.sleep(BROADCAST_DELAY)
    await p.edit_text(f"📣 ✅{ok} ❌{fail} 🚫{blocked}", reply_markup=bb("admin"))
    db.log(c.from_user.id, "broadcast", f"ok={ok},fail={fail}")
    metrics.increment("broadcasts")

@dp.callback_query(F.data == "bc_n", BroadcastStates.confirm)
async def h_bc_n(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await c.answer("❌", show_alert=True)
    await se_m(c.message, "❌", reply_markup=bb("admin"))

@dp.callback_query(F.data == "ads")
async def h_detailed(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    s = db.stats()
    ss_data = pm.sys_stats()
    top = "\n".join(f"  {i}. @{u.get('username') or u.get('first_name') or '?'} ⭐{u['points']}" for i, u in enumerate(s["top"], 1))
    await se_m(c.message,
        f"📊 <b>تفصيلي</b>\n\n"
        f"👥 {s['total_users']} | 24h:{s['active_24h']} 7d:{s['active_7d']}\n"
        f"+{s['new_today']}today +{s['new_week']}week | 🚫{s['banned']}\n\n"
        f"📁 {s['total_files']} ({fs(s['file_size'])})\n"
        f"⏳{s['pending']} ✅{s['approved']} 🟢{s['running']} 🔴{s['stopped']} ❌{s['error']}\n\n"
        f"⭐️ {s['points']} | 👥{s['referrals']} | 🔒{s['quarantined']}\n\n"
        f"🏆\n{top}\n\n"
        f"🖥 CPU:{ss_data['cpu']}%({ss_data['cores']}c) Load:{ss_data['load']}\n"
        f"💾 {ss_data['ram_used']}/{ss_data['ram_total']}GB ({ss_data['ram_pct']}%)\n"
        f"💿 {ss_data['disk_used']}/{ss_data['disk_total']}GB ({ss_data['disk_pct']}%)\n"
        f"🐍 {ss_data['py']} | {ss_data['platform'][:30]}",
        reply_markup=bb("admin"))

@dp.callback_query(F.data == "alog")
async def h_activity(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    ls = db.logs(limit=30)
    if not ls:
        await se_m(c.message, "📋 فارغ.", reply_markup=bb("admin"))
        return
    t = "📋 <b>آخر 30</b>\n\n"
    for l in ls:
        sev = {"info": "ℹ️", "warn": "⚠️", "critical": "🚨"}.get(l.get("severity", "info"), "ℹ️")
        t += f"{sev} [{l['created_at'][:16]}] {l['user_id']}: {l['action']}"
        if l.get("details"): t += f" — {l['details'][:30]}"
        t += "\n"
    await se_m(c.message, tr(t), reply_markup=bb("admin"))

@dp.callback_query(F.data == "asec")
async def h_security(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    sec_events = db.logs(limit=20, severity="warn") + db.logs(limit=20, severity="critical")
    sec_events.sort(key=lambda x: x["created_at"], reverse=True)
    db_ok = integrity.verify_database()
    t = (f"🛡 <b>لوحة الأمان</b>\n\n"
         f"🔐 التشفير: ✅ نشط\n"
         f"🗄 قاعدة البيانات: {'✅' if db_ok else '❌'}\n"
         f"🔑 Master Key: ✅\n"
         f"🛡 Flood Protection: ✅\n"
         f"📊 Rate Limiting: ✅\n"
         f"🔍 Code Analysis: ✅\n"
         f"🚫 Obfuscation Detection: ✅\n\n"
         f"🚨 أحداث أمنية أخيرة ({len(sec_events)}):\n")
    for e in sec_events[:10]:
        sev = "🚨" if e.get("severity") == "critical" else "⚠️"
        t += f"{sev} {e['user_id']}: {e['action']} — {(e.get('details') or '')[:40]}\n"
    await se_m(c.message, tr(t), reply_markup=bb("admin"))

@dp.callback_query(F.data == "amet")
async def h_metrics(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    ms = metrics.get_summary()
    t = (f"📈 <b>المقاييس</b>\n\n"
         f"⏱ Uptime: {fd(int(ms['uptime']))}\n\n"
         f"📊 العدادات:\n")
    for k, v in ms["counters"].items():
        t += f"  {k}: {v}\n"
    if ms["timers"]:
        t += f"\n⏱ المؤقتات:\n"
        for k, v in ms["timers"].items():
            t += f"  {k}: avg={v['avg']:.2f}s count={v['count']}\n"
    t += f"\n📝 أحداث: {ms['events_count']}"
    await se_m(c.message, tr(t), reply_markup=bb("admin"))

@dp.callback_query(F.data == "aenc")
async def h_encryption(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    key_exists = MASTER_KEY_FILE.exists()
    salt_exists = ENCRYPTION_SALT_FILE.exists()
    key_perms = oct(os.stat(MASTER_KEY_FILE).st_mode)[-3:] if key_exists else "N/A"
    await se_m(c.message,
        f"🔐 <b>حالة التشفير</b>\n\n"
        f"🔑 Master Key: {'✅' if key_exists else '❌'}\n"
        f"🧂 Salt: {'✅' if salt_exists else '❌'}\n"
        f"🔒 Key Permissions: {key_perms}\n"
        f"🔐 Cipher: CBC+HMAC-SHA256\n"
        f"🔑 Key Derivation: PBKDF2 (100K rounds)\n"
        f"📝 Signature: HMAC-SHA512\n"
        f"🗄 DB Encryption: Settings encrypted\n"
        f"💾 Backup Signing: ✅",
        reply_markup=bb("admin"))

@dp.callback_query(F.data == "abk")
async def h_backup(c: CallbackQuery):
    await c.answer("⏳")
    if not is_owner(c.from_user.id): return
    try:
        bp = db.backup()
        await c.message.answer_document(BufferedInputFile(bp.read_bytes(), bp.name), caption="💾 نسخة (موقعة رقمياً)")
        db.log(c.from_user.id, "backup")
        metrics.increment("backups")
    except Exception as e:
        await c.message.answer(f"❌ {e}")

@dp.callback_query(F.data == "acl")
async def h_cleanup(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    await se_m(c.message, "🧹 تنظيف؟", reply_markup=yk("acl_y", "admin"))

@dp.callback_query(F.data == "acl_y")
async def h_cleanup_y(c: CallbackQuery):
    await c.answer("⏳")
    if not is_owner(c.from_user.id): return
    db.cleanup(30)
    db.reset_daily()
    cleaned = 0
    for lf in LOGS_DIR.glob("file_*.log"):
        try:
            fid = int(lf.stem.split("_")[1])
            if not db.file(fid):
                lf.unlink(); cleaned += 1
        except (ValueError, IndexError):
            pass
    for ud in USER_FILES_DIR.iterdir():
        if ud.is_dir():
            for py in ud.glob("*.py"):
                with db._conn() as conn:
                    if not conn.execute("SELECT file_id FROM files WHERE file_path=?", (str(py),)).fetchone():
                        py.unlink(); cleaned += 1
    for fid in list(pm.procs.keys()):
        fm.rotate(fid)
    old = sorted(BACKUPS_DIR.glob("backup_*.db"), key=lambda p: p.stat().st_mtime)
    while len(old) > BACKUP_KEEP:
        old.pop(0).unlink(); cleaned += 1
    sessions.cleanup()
    flood.cleanup()
    rl.cleanup()
    gc.collect()
    await se_m(c.message, f"✅ {cleaned} عنصر", reply_markup=bb("admin"))
    db.log(c.from_user.id, "cleanup", f"{cleaned}")

@dp.callback_query(F.data == "asa")
async def h_stopall(c: CallbackQuery):
    await c.answer()
    if not is_owner(c.from_user.id): return
    n = len(pm.procs)
    await se_m(c.message, f"⏹ إيقاف {n}?", reply_markup=yk("asa_y", "admin"))

@dp.callback_query(F.data == "asa_y")
async def h_stopall_y(c: CallbackQuery):
    await c.answer("⏳")
    if not is_owner(c.from_user.id): return
    n = len(pm.procs)
    for fid in list(pm.procs.keys()):
        await pm.stop(fid)
    await se_m(c.message, f"⏹ {n}", reply_markup=bb("admin"))
    db.log(c.from_user.id, "stop_all", f"{n}")

@dp.callback_query(F.data == "aopt")
async def h_optimize(c: CallbackQuery):
    await c.answer("⏳")
    if not is_owner(c.from_user.id): return
    db.optimize()
    await se_m(c.message, "✅ DB optimized", reply_markup=bb("admin"))
    db.log(c.from_user.id, "optimize_db")

@dp.message(Command("help"))
async def h_help(m: Message):
    await m.answer(
        f"📖 <b>White Wolf v{VERSION}</b>\n\n"
        f"/start /help /cancel /stats /files\n\n"
        f"1. ارفع .py\n2. انتظر الموافقة\n3. يعمل 24/7\n\n"
        f"⚠️ الملفات المشفرة مرفوضة تلقائياً\n"
        f"👨‍💻 @{OWNER_USERNAME}", reply_markup=mkb(m.from_user.id))

@dp.message(Command("stats"))
async def h_cmd_stats(m: Message):
    ud = db.user(m.from_user.id)
    if not ud: await m.answer("/start"); return
    r = db.ref_stats(m.from_user.id)
    files = db.user_files(m.from_user.id)
    running = sum(1 for f in files if f["status"] == "running")
    await m.answer(f"📊 ⭐️{ud['points']} 📁{len(files)}(🟢{running}) 👥{r['count']} 🔒{ud.get('trust_score',50)}")

@dp.message(Command("files"))
async def h_cmd_files(m: Message):
    files = db.user_files(m.from_user.id)
    if not files: await m.answer("📭", reply_markup=mkb(m.from_user.id)); return
    t = "📁\n"
    for f in files:
        t += f"{se(f['status'])} <code>{f['filename']}</code>\n"
    await m.answer(t, reply_markup=mkb(m.from_user.id))

@dp.message(F.text)
async def h_fallback(m: Message, state: FSMContext):
    if await state.get_state(): return
    if not db.user(m.from_user.id):
        db.add_user(m.from_user.id, m.from_user.username, m.from_user.first_name)
    await m.answer("⬇️", reply_markup=mkb(m.from_user.id))


async def task_process_check():
    await asyncio.sleep(5)
    while True:
        try:
            events = await pm.check()
            for ev in events:
                uid, fn = ev.get("user_id"), ev.get("filename", "?")
                if ev["type"] == "auto_restart":
                    msg = f"🔄 {fn} #{ev.get('count',0)}" if ev.get("success") else f"❌ فشل إعادة {fn}"
                    await ss(uid, msg)
                    db.notify(uid, msg)
                elif ev["type"] == "stopped":
                    await ss(uid, f"🔴 {fn} (code:{ev.get('exit_code')})")
                    db.notify(uid, f"توقف {fn}")
                elif ev["type"] == "disabled":
                    await ss(uid, f"⛔️ {fn} تم تعطيله (أخطاء متكررة)")
                    db.notify(uid, f"تم تعطيل {fn}", "warn")

            violations = await pm.check_resources()
            for v in violations:
                await ss(v["user_id"], f"⚠️ {v['filename']} RAM:{v['current']}MB/{v['limit']}MB")
        except Exception as e:
            logger.error(f"Check error: {e}")
        await asyncio.sleep(PROCESS_CHECK_INTERVAL)

async def task_cleanup():
    while True:
        await asyncio.sleep(3600)
        try:
            rl.cleanup()
            flood.cleanup()
            sessions.cleanup()
            db.reset_daily()
            for lf in LOGS_DIR.glob("file_*.log"):
                try:
                    if lf.stat().st_size > MAX_LOG_SIZE:
                        fid = int(lf.stem.split("_")[1])
                        fm.rotate(fid)
                except (ValueError, IndexError):
                    pass
            gc.collect()
        except Exception as e:
            logger.error(f"Cleanup error: {e}")

async def task_health():
    while True:
        await asyncio.sleep(HEALTH_INTERVAL)
        try:
            ss_data = pm.sys_stats()
            metrics.gauge("cpu", ss_data["cpu"])
            metrics.gauge("ram", ss_data["ram_pct"])
            metrics.gauge("disk", ss_data["disk_pct"])
            metrics.gauge("processes", ss_data["procs"])

            if ss_data["ram_pct"] > RAM_ALERT:
                await ss(OWNER_ID, f"🚨 RAM: {ss_data['ram_pct']}%!")
                db.log(0, "alert", f"RAM {ss_data['ram_pct']}%", "critical")
            if ss_data["disk_pct"] > DISK_ALERT:
                await ss(OWNER_ID, f"🚨 Disk: {ss_data['disk_pct']}%!")
                db.log(0, "alert", f"Disk {ss_data['disk_pct']}%", "critical")
            if ss_data["cpu"] > CPU_ALERT:
                await ss(OWNER_ID, f"🚨 CPU: {ss_data['cpu']}%!")
        except Exception:
            pass

async def task_metrics():
    while True:
        await asyncio.sleep(METRIC_FLUSH)
        try:
            metrics.flush_to_disk()
        except Exception:
            pass

async def task_integrity():
    while True:
        await asyncio.sleep(3600)
        try:
            if not integrity.verify_database():
                logger.critical("DB integrity check failed!")
                await ss(OWNER_ID, "🚨 فشل فحص سلامة قاعدة البيانات!")
                db.log(0, "integrity_fail", "database", "critical")
        except Exception:
            pass

async def on_startup():
    global OWNER_ID
    try:
        me = await bot.get_me()
        logger.info(f"Bot: @{me.username}")
    except Exception as e:
        logger.error(f"Bot info: {e}")
        return

    try:
        stored = db.setting("owner_id")
        if stored:
            OWNER_ID = int(stored)
        else:
            chat = await bot.get_chat(f"@{OWNER_USERNAME}")
            OWNER_ID = chat.id
            db.set_setting("owner_id", str(OWNER_ID), encrypt=True)
    except Exception as e:
        logger.warning(f"Owner: {e}")

    for channel in MANDATORY_CHANNELS:
        existing = db._q("SELECT id FROM mandatory_channels WHERE channel_username=? AND is_active=1", (channel["username"],), "one")
        if not existing:
            try:
                chat = await bot.get_chat(channel["username"])
                cid = str(chat.id)
                cu = chat.username or channel["username"]
                if not cu.startswith("@"):
                    cu = "@" + cu
                ct = chat.title or cu
                curl = f"https://t.me/{cu.lstrip('@')}"
                db.add_channel(cid, cu, ct, curl, OWNER_ID)
                logger.info(f"Added mandatory channel: {cu}")
            except Exception as e:
                logger.warning(f"Failed to add channel {channel['username']}: {e}")

    await pm.start_all()
    db.reset_daily()

    if OWNER_ID:
        s = db.stats()
        ss_data = pm.sys_stats()
        chs = db.channels()
        await ss(OWNER_ID,
            f"🚀 <b>White Wolf v{VERSION} [{BUILD}]</b>\n\n"
            f"🤖 @{me.username}\n"
            f"👥 {s['total_users']} | 📁 {s['total_files']} | 🟢 {s['running']}\n"
            f"📢 {len(chs)} channels | 🔒 {s['quarantined']} quarantined\n"
            f"🖥 CPU:{ss_data['cpu']}% RAM:{ss_data['ram_pct']}%\n"
            f"🔐 Encryption: Active | 🛡 Security: Active\n"
            f"👨‍💻 @{OWNER_USERNAME}")

async def on_shutdown():
    logger.info("Shutdown...")
    metrics.flush_to_disk()
    await pm.stop_all()
    logger.info("Done.")

async def main():
    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)
    dp.update.middleware(SubscriptionMiddleware())
    asyncio.create_task(task_process_check())
    asyncio.create_task(task_cleanup())
    asyncio.create_task(task_health())
    asyncio.create_task(task_metrics())
    asyncio.create_task(task_integrity())
    await dp.start_polling(bot, allowed_updates=["message", "callback_query"])

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Stopped.")
    except Exception as e:
        logger.critical(f"Fatal: {e}", exc_info=True)