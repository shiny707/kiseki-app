"""
KISEKI — мобильное приложение (Flet)
=====================================
Базовый каркас. Здесь только структура: навигация, тема, консоль вывода,
асинхронная модель. Логика модулей (утилиты, ИИ/группы, Telegram, VPN)
подключается по частям в отдельных файлах screens/*.py — см. заглушки
build_placeholder() ниже, которые заменяются на реальный контент по мере
переноса функционала из kiss.py.

Запуск в Termux:
    pip install flet
    python main.py            # запуск как desktop/web превью
    flet build apk            # сборка APK (после того как логика будет перенесена)
"""

import asyncio
import base64
import datetime
import hashlib
import itertools
import json
import random
import secrets
import sqlite3
import string
import time

import flet as ft

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

try:
    import qrcode
    HAS_QRCODE = True
except ImportError:
    HAS_QRCODE = False

try:
    from cryptography.fernet import Fernet, InvalidToken
    HAS_CRYPTO = True
except ImportError:
    HAS_CRYPTO = False

try:
    import websockets
    HAS_WEBSOCKETS = True
except ImportError:
    HAS_WEBSOCKETS = False

try:
    from telethon import TelegramClient, events
    from telethon.errors import SessionPasswordNeededError
    HAS_TELETHON = True
except ImportError:
    HAS_TELETHON = False

try:
    import paho.mqtt.client as mqtt
    HAS_MQTT = True
except ImportError:
    HAS_MQTT = False

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    AESGCM = None

# Бесплатный текстовый ИИ (тот же бэкенд, что был в kiss.py: AI CORE и AI-боты в группах)
AI_URL = "https://text.pollinations.ai/"
AI_MODEL_FAST = "openai-fast"


# ==================== ЦВЕТОВАЯ ТЕМА (киберпанк / тёмная) ====================
class Theme:
    BG = "#0a0e14"              # фон приложения — почти чёрный, с синим отливом
    SURFACE = "#12161f"         # фон карточек/панелей
    SURFACE_ALT = "#171c28"     # фон полей ввода
    ACCENT = "#00e5c7"          # неоновая бирюза — основной акцент
    ACCENT_2 = "#ff2e63"        # неоновый розово-красный — второй акцент/опасность
    ACCENT_SOFT = "#0d3b36"     # приглушённый акцент для фонов кнопок
    TEXT = "#e6f1ff"
    TEXT_DIM = "#7d8ba1"
    BORDER = "#232a38"
    SUCCESS = "#3ddc84"
    WARNING = "#ffb84d"
    DANGER = "#ff2e63"
    FONT_MONO = "Consolas, Menlo, monospace"


# ==================== ОБЩАЯ КОНСОЛЬ ВЫВОДА ====================
class OutputConsole:
    """
    Единая "консоль вывода" — аналог логов Termux, на которую подписаны
    все экраны. Любой модуль (утилита, VPN, Telegram-мост, ИИ) пишет сюда
    через console.log(...), а виджет сам обновляется на экране.
    """

    def __init__(self):
        self.lines: list[str] = []
        self._list_view: ft.ListView | None = None
        self._page: ft.Page | None = None

    def bind(self, page: ft.Page, list_view: ft.ListView):
        self._page = page
        self._list_view = list_view

    def log(self, text: str, level: str = "info"):
        color = {
            "info": Theme.TEXT_DIM,
            "ok": Theme.SUCCESS,
            "warn": Theme.WARNING,
            "err": Theme.DANGER,
            "accent": Theme.ACCENT,
        }.get(level, Theme.TEXT_DIM)

        self.lines.append(text)
        # Тумблер "Логи" в настройках управляет только отображением в UI —
        # критические ошибки ("err") всегда показываются, чтобы не потерять
        # сигнал о реальной проблеме (например, обрыв соединения).
        if not APP_SETTINGS.get("logs_enabled", True) and level != "err":
            return
        if self._list_view is not None:
            self._list_view.controls.append(
                ft.Text(text, size=12, font_family=Theme.FONT_MONO, color=color, selectable=True)
            )
            # ограничиваем длину консоли, чтобы не раздувать UI
            if len(self._list_view.controls) > 300:
                self._list_view.controls.pop(0)
            if self._page is not None:
                self._page.update()

    def build_widget(self, height: int = 160) -> ft.Container:
        self._list_view = ft.ListView(expand=True, spacing=2, auto_scroll=True)
        return ft.Container(
            content=self._list_view,
            bgcolor="#05070c",
            border=ft.border.all(1, Theme.BORDER),
            border_radius=10,
            padding=10,
            height=height,
        )


console = OutputConsole()


# ==================== ОБЩИЕ UI-ХЕЛПЕРЫ ====================
def section_title(text: str, icon: str | None = None) -> ft.Row:
    controls = []
    if icon:
        controls.append(ft.Icon(icon, color=Theme.ACCENT, size=18))
    controls.append(ft.Text(text, size=13, weight=ft.FontWeight.BOLD, color=Theme.TEXT_DIM))
    return ft.Row(controls, spacing=8)


def card(*content: ft.Control, padding: int = 16) -> ft.Container:
    return ft.Container(
        content=ft.Column(list(content), spacing=10),
        bgcolor=Theme.SURFACE,
        border=ft.border.all(1, Theme.BORDER),
        border_radius=14,
        padding=padding,
    )


def neon_button(text: str, icon=None, on_click=None, danger: bool = False, expand=False) -> ft.ElevatedButton:
    accent = Theme.DANGER if danger else Theme.ACCENT
    return ft.ElevatedButton(
        text=text,
        icon=icon,
        on_click=on_click,
        expand=expand,
        style=ft.ButtonStyle(
            bgcolor={"": Theme.SURFACE_ALT},
            color={"": accent},
            side={"": ft.BorderSide(1, accent)},
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=14,
        ),
    )


def run_async(page: ft.Page, coro_fn, *args, **kwargs):
    """
    Универсальный запуск асинхронной задачи из синхронного on_click.
    Гарантирует, что UI не подвиснет, пока работает VPN/Telegram/сеть.
    """
    page.run_task(coro_fn, *args, **kwargs)


def need_lib(page: ft.Page, lib_name: str, has_flag: bool) -> bool:
    if not has_flag:
        console.log(f"[!] Библиотека {lib_name} не установлена. Выполните: pip install {lib_name}", "err")
    return has_flag


def build_placeholder(title: str, note: str) -> ft.Column:
    """
    Временная заглушка экрана, которая будет заменена реальным
    перенесённым функционалом на следующем шаге. Не содержит логики —
    только обозначает, что здесь появится.
    """
    return ft.Column(
        [
            card(
                ft.Icon(ft.Icons.CONSTRUCTION, color=Theme.WARNING, size=28),
                ft.Text(title, size=16, weight=ft.FontWeight.BOLD, color=Theme.TEXT),
                ft.Text(note, size=12, color=Theme.TEXT_DIM),
            )
        ],
        spacing=16,
    )


# ==================== ЛОГИКА УТИЛИТ (перенесено из kiss.py) ====================
_TRANSLIT_MAP = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'e',
    'ж': 'zh', 'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm',
    'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u',
    'ф': 'f', 'х': 'kh', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'sch',
    'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya',
}


def translit_text(text: str) -> str:
    out = []
    for ch in text:
        low = ch.lower()
        if low in _TRANSLIT_MAP:
            t = _TRANSLIT_MAP[low]
            out.append(t.capitalize() if ch.isupper() and t else t)
        else:
            out.append(ch)
    return "".join(out)


def generate_password(length: int = 16) -> str:
    chars = string.ascii_letters + string.digits + "!@#$%^&*()_+-="
    return "".join(random.choice(chars) for _ in range(length))


def fetch_currency_rate(amount: float, frm: str, to: str) -> float:
    """Синхронный запрос — вызывается через asyncio.to_thread, чтобы не блокировать UI."""
    res = requests.get(
        "https://api.exchangerate.host/convert",
        params={"from": frm.upper(), "to": to.upper(), "amount": amount},
        timeout=8,
    ).json()
    result = res.get("result")
    if result is None:
        raise ValueError("сервис не вернул результат")
    return round(result, 2)


def fetch_ip_info(ip: str = "") -> dict:
    url = f"http://ip-api.com/json/{ip}" if ip else "http://ip-api.com/json/"
    res = requests.get(url, timeout=5).json()
    if res.get("status") != "success":
        raise ValueError("не удалось получить данные по этому IP")
    return res


def generate_qr(text: str) -> str:
    img = qrcode.make(text)
    fname = f"/mnt/user-data/outputs/kiseki_qr_{int(time.time())}.png"
    img.save(fname)
    return fname


# ==================== ХРАНИЛИЩЕ: ЗАМЕТКИ (Fernet) И ЗАДАЧИ (sqlite) ====================
import os

APP_DATA_DIR = os.path.expanduser("~/.kiseki")
os.makedirs(APP_DATA_DIR, exist_ok=True)
NOTES_FILE = os.path.join(APP_DATA_DIR, "kiseki_notes.enc")
TODO_DB_FILE = os.path.join(APP_DATA_DIR, "kiseki_todo.db")
TG_CONFIG_FILE = os.path.join(APP_DATA_DIR, "kiseki_tg_config.json")
TG_SESSION_PATH = os.path.join(APP_DATA_DIR, "kiseki_tg")  # telethon допишет .session
APP_SETTINGS_FILE = os.path.join(APP_DATA_DIR, "kiseki_settings.json")

_DEFAULT_APP_SETTINGS = {
    "nick": "Anonymous",
    "logs_enabled": True,
    "notifications_enabled": True,
}


def app_settings_load() -> dict:
    if os.path.exists(APP_SETTINGS_FILE):
        try:
            with open(APP_SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            merged = dict(_DEFAULT_APP_SETTINGS)
            merged.update(data)
            return merged
        except Exception:
            return dict(_DEFAULT_APP_SETTINGS)
    return dict(_DEFAULT_APP_SETTINGS)


def app_settings_save(settings: dict):
    with open(APP_SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(settings, f, ensure_ascii=False)


# Глобальное состояние настроек, читается консолью/уведомлениями во время выполнения.
APP_SETTINGS = app_settings_load()


# Глобальное состояние владельца — переживает переключение экранов
# (заполняется при регистрации/входе на собственный сервер kiss.py --server;
# по логике сервера первый зарегистрированный пользователь = владелец).
OWNER_STATE = {"is_owner": False, "username": None, "server": None}


def notify(page: ft.Page, text: str, level: str = "info"):
    """
    Показывает всплывающее уведомление (SnackBar), если уведомления включены
    в настройках. Не зависит от включённости логов — это отдельный тумблер.
    """
    if not APP_SETTINGS.get("notifications_enabled", True):
        return
    color = {
        "info": Theme.ACCENT,
        "ok": Theme.SUCCESS,
        "warn": Theme.WARNING,
        "err": Theme.DANGER,
    }.get(level, Theme.ACCENT)
    page.open(
        ft.SnackBar(
            content=ft.Text(text, color=Theme.TEXT),
            bgcolor=Theme.SURFACE_ALT,
            duration=3500,
        )
    )
    page.update()


def tg_load_config() -> dict:
    if os.path.exists(TG_CONFIG_FILE):
        try:
            with open(TG_CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def tg_save_config(cfg: dict):
    with open(TG_CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f)


def derive_key(passphrase: str) -> bytes:
    digest = hashlib.sha256(passphrase.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def notes_save(passphrase: str, text: str):
    fernet = Fernet(derive_key(passphrase))
    entry = f"[{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}] {text}"
    token = fernet.encrypt(entry.encode("utf-8"))
    with open(NOTES_FILE, "ab") as f:
        f.write(token + b"\n")


def notes_read(passphrase: str) -> list[str]:
    if not os.path.exists(NOTES_FILE):
        return []
    fernet = Fernet(derive_key(passphrase))
    out = []
    with open(NOTES_FILE, "rb") as f:
        lines = [l for l in f.read().splitlines() if l.strip()]
    for line in lines:
        try:
            out.append(fernet.decrypt(line).decode("utf-8"))
        except InvalidToken:
            raise ValueError("неверный пароль — не могу расшифровать заметки")
    return out


def _todo_conn():
    conn = sqlite3.connect(TODO_DB_FILE)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL,
            due TEXT,
            done INTEGER DEFAULT 0,
            created TEXT
        )"""
    )
    conn.commit()
    return conn


def todo_list() -> list[tuple]:
    conn = _todo_conn()
    rows = conn.execute(
        "SELECT id, text, due, done FROM tasks ORDER BY done ASC, (due IS NULL) ASC, due ASC"
    ).fetchall()
    conn.close()
    return rows


def todo_add(text: str, due: str | None):
    conn = _todo_conn()
    conn.execute(
        "INSERT INTO tasks (text, due, done, created) VALUES (?,?,0,?)",
        (text, due, datetime.datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()


def todo_toggle(task_id: int):
    conn = _todo_conn()
    conn.execute("UPDATE tasks SET done = 1 - done WHERE id=?", (task_id,))
    conn.commit()
    conn.close()


def todo_delete(task_id: int):
    conn = _todo_conn()
    conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
    conn.commit()
    conn.close()


# ==================== AI CORE (тот же бэкенд, что в kiss.py) ====================
import urllib.parse


def ai_query(prompt: str, history: str = "") -> str:
    """Синхронный запрос — вызывается через asyncio.to_thread."""
    query = urllib.parse.quote(history + prompt)
    res = requests.get(AI_URL + query, params={"model": AI_MODEL_FAST}, timeout=30)
    if res.status_code == 200:
        return res.text.strip()
    raise ValueError(f"сервер вернул код {res.status_code}")


# ==================== КЛИЕНТ ГРУППОВОГО ЧАТА ====================
# Говорит по тому же JSON/action-протоколу, что и srv_handler в kiss.py.
# Чтобы группы реально работали между устройствами, где-то должен быть
# запущен сервер: `python3 kiss.py --server [порт]` (на ПК/VPS/Termux
# с проброшенным портом). Это тот же сервер, что был в исходном проекте —
# его логику мы не переписывали, только клиент под мобильный интерфейс.
class KisekiClient:
    def __init__(self, on_event):
        self.ws = None
        self.on_event = on_event  # callback(dict) для системных/чат-событий
        self._req_id = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._listen_task: asyncio.Task | None = None

    async def connect(self, uri: str):
        self.ws = await websockets.connect(uri, open_timeout=8)
        self._listen_task = asyncio.create_task(self._listen())

    async def _listen(self):
        try:
            async for raw in self.ws:
                try:
                    data = json.loads(raw)
                except Exception:
                    continue
                if data.get("type") == "response":
                    fut = self._pending.pop(data.get("request_id"), None)
                    if fut and not fut.done():
                        fut.set_result(data)
                else:
                    self.on_event(data)
        except Exception:
            pass

    async def request(self, action: str, timeout: float = 10, **kwargs) -> dict:
        rid = next(self._req_id)
        fut = asyncio.get_event_loop().create_future()
        self._pending[rid] = fut
        payload = {"action": action, "request_id": rid, **kwargs}
        await self.ws.send(json.dumps(payload, ensure_ascii=False))
        return await asyncio.wait_for(fut, timeout=timeout)

    async def close(self):
        if self._listen_task:
            self._listen_task.cancel()
        if self.ws:
            await self.ws.close()


# ==================== VPN-МОДУЛЬ (xray-core) ====================
# ЧЕСТНО: тут нет "магического" бесплатного VPN. Публичные списки бесплатных
# VLESS/SS-ключей из интернета в подавляющем большинстве мертвы или небезопасны
# (чужой узел видит весь нешифрованный трафик за пределами TLS) — автоматически
# гонять через них трафик пользователя без его ведома было бы плохой идеей, и
# я сознательно этого не делаю. Вместо этого модуль честно рабочий:
# пользователь вставляет свой vless://... или ss://... ключ (свой сервер,
# ключ от друга, из платного сервиса — любой), приложение:
#   1. скачивает официальный xray-core (проект XTLS/Xray-core на GitHub)
#      под архитектуру устройства,
#   2. парсит ключ и собирает конфиг xray,
#   3. запускает xray как локальный SOCKS5-прокси и держит процесс в фоне.
import platform as _platform
import re as _re
import zipfile as _zipfile
from urllib.parse import urlparse as _urlparse, parse_qs as _parse_qs, unquote as _unquote

XRAY_DIR = os.path.join(APP_DATA_DIR, "xray")
XRAY_BIN = os.path.join(XRAY_DIR, "xray")
XRAY_CONFIG = os.path.join(XRAY_DIR, "config.json")
os.makedirs(XRAY_DIR, exist_ok=True)

_ARCH_ASSET_HINTS = {
    "aarch64": "arm64-v8a",
    "arm64": "arm64-v8a",
    "armv7l": "arm32-v7a",
    "armv8l": "arm32-v7a",
    "x86_64": "64",
    "amd64": "64",
    "i686": "32",
    "i386": "32",
}


def detect_arch_hint() -> str:
    machine = _platform.machine().lower()
    return _ARCH_ASSET_HINTS.get(machine, machine)


def xray_is_installed() -> bool:
    return os.path.exists(XRAY_BIN) and os.access(XRAY_BIN, os.X_OK)


def download_xray() -> str:
    """Синхронная функция — вызывается через asyncio.to_thread.
    Скачивает официальный релиз xray-core с GitHub под архитектуру устройства."""
    hint = detect_arch_hint()
    api = requests.get("https://api.github.com/repos/XTLS/Xray-core/releases/latest", timeout=15).json()
    assets = api.get("assets", [])
    candidate = None
    for a in assets:
        name = a["name"].lower()
        if "linux" in name and hint in name:
            candidate = a
            break
    if not candidate:
        # запасной вариант — общий линуксовый билд под 64-бит
        for a in assets:
            if "linux-64" in a["name"].lower():
                candidate = a
                break
    if not candidate:
        raise RuntimeError(f"не найден подходящий релиз xray для архитектуры «{hint}»")
    zip_path = os.path.join(XRAY_DIR, "xray.zip")
    with requests.get(candidate["browser_download_url"], stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(zip_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=65536):
                f.write(chunk)
    with _zipfile.ZipFile(zip_path) as z:
        z.extractall(XRAY_DIR)
    os.remove(zip_path)
    if not os.path.exists(XRAY_BIN):
        # некоторые архивы кладут бинарник в подпапку — ищем его
        for root, _, files in os.walk(XRAY_DIR):
            if "xray" in files:
                os.rename(os.path.join(root, "xray"), XRAY_BIN)
                break
    if not os.path.exists(XRAY_BIN):
        raise RuntimeError("бинарник xray не найден внутри архива")
    os.chmod(XRAY_BIN, 0o755)
    return XRAY_BIN


def parse_vless(uri: str) -> dict:
    p = _urlparse(uri)
    if p.scheme != "vless":
        raise ValueError("это не vless:// ссылка")
    q = _parse_qs(p.query)
    return {
        "protocol": "vless",
        "uuid": p.username,
        "address": p.hostname,
        "port": p.port or 443,
        "encryption": q.get("encryption", ["none"])[0],
        "flow": q.get("flow", [""])[0],
        "security": q.get("security", ["none"])[0],
        "sni": q.get("sni", [p.hostname])[0],
        "network": q.get("type", ["tcp"])[0],
        "path": _unquote(q.get("path", ["/"])[0]),
        "host_header": q.get("host", [p.hostname])[0],
        "fp": q.get("fp", ["chrome"])[0],
        "tag": _unquote(p.fragment) if p.fragment else "vless",
    }


def parse_ss(uri: str) -> dict:
    p = _urlparse(uri)
    if p.scheme != "ss":
        raise ValueError("это не ss:// ссылка")
    userinfo = p.username or ""
    # userinfo может быть либо "method:password", либо целиком base64 от этой строки
    if ":" not in userinfo:
        try:
            userinfo = base64.urlsafe_b64decode(userinfo + "=" * (-len(userinfo) % 4)).decode()
        except Exception:
            pass
    method, _, password = userinfo.partition(":")
    return {
        "protocol": "shadowsocks",
        "method": method,
        "password": password,
        "address": p.hostname,
        "port": p.port,
        "tag": _unquote(p.fragment) if p.fragment else "ss",
    }


def parse_proxy_key(uri: str) -> dict:
    uri = uri.strip()
    if uri.startswith("vless://"):
        return parse_vless(uri)
    if uri.startswith("ss://"):
        return parse_ss(uri)
    raise ValueError("поддерживаются только ключи vless:// и ss://")


def build_xray_config(parsed: dict, local_socks_port: int) -> dict:
    inbounds = [{
        "listen": "127.0.0.1", "port": local_socks_port, "protocol": "socks",
        "settings": {"udp": True}, "tag": "socks-in",
    }]
    if parsed["protocol"] == "vless":
        stream = {"network": parsed["network"]}
        if parsed["security"] == "tls":
            stream["security"] = "tls"
            stream["tlsSettings"] = {"serverName": parsed["sni"], "fingerprint": parsed["fp"]}
        if parsed["network"] == "ws":
            stream["wsSettings"] = {"path": parsed["path"], "headers": {"Host": parsed["host_header"]}}
        outbound = {
            "protocol": "vless",
            "settings": {"vnext": [{
                "address": parsed["address"], "port": parsed["port"],
                "users": [{"id": parsed["uuid"], "encryption": parsed["encryption"], "flow": parsed["flow"]}],
            }]},
            "streamSettings": stream,
            "tag": "proxy",
        }
    else:  # shadowsocks
        outbound = {
            "protocol": "shadowsocks",
            "settings": {"servers": [{
                "address": parsed["address"], "port": parsed["port"],
                "method": parsed["method"], "password": parsed["password"],
            }]},
            "tag": "proxy",
        }
    return {"inbounds": inbounds, "outbounds": [outbound, {"protocol": "freedom", "tag": "direct"}]}


class XrayProcess:
    """Держит запущенный процесс xray-core и его SOCKS-порт."""

    def __init__(self):
        self.proc = None
        self.socks_port = None

    async def start(self, key_uri: str, socks_port: int = 10808):
        if not xray_is_installed():
            await asyncio.to_thread(download_xray)
        parsed = parse_proxy_key(key_uri)
        config = build_xray_config(parsed, socks_port)
        with open(XRAY_CONFIG, "w") as f:
            json.dump(config, f)
        self.proc = await asyncio.create_subprocess_exec(
            XRAY_BIN, "-c", XRAY_CONFIG,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        self.socks_port = socks_port
        await asyncio.sleep(1.2)  # даём процессу время подняться перед проверкой
        if self.proc.returncode is not None:
            err = (await self.proc.stderr.read()).decode(errors="ignore")
            raise RuntimeError(f"xray не запустился: {err[:300]}")
        return parsed

    async def stop(self):
        if self.proc and self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), timeout=5)
            except asyncio.TimeoutError:
                self.proc.kill()
        self.proc = None

    def is_running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None


def check_ip_via_socks(socks_port: int) -> dict:
    """Синхронная проверка внешнего IP через локальный SOCKS-прокси xray.
    Требует pysocks (pip install pysocks) — без него requests не умеет SOCKS."""
    proxies = {
        "http": f"socks5h://127.0.0.1:{socks_port}",
        "https": f"socks5h://127.0.0.1:{socks_port}",
    }
    res = requests.get("http://ip-api.com/json/", proxies=proxies, timeout=10).json()
    if res.get("status") != "success":
        raise ValueError("прокси поднят, но проверка IP не удалась")
    return res


# ==================== P2P АНОНИМНЫЙ ЧАТ ====================
# Честно, как и в комментарии к VPN-модулю выше: это не "чистый" P2P без единой
# точки — сообщения ретранслирует публичный MQTT-брокер (broker.hivemq.com).
# Но брокер видит только хэш секретного кода комнаты (имя топика) и нечитаемый
# шифротекст — сам текст, ник и метка устройства шифруются AES-256-GCM прямо на
# телефоне ключом, который никуда не отправляется. Порт 8883 (MQTT/TLS) — обычный
# протокол для IoT и пуш-уведомлений тысяч приложений, поэтому трафик не похож
# на VPN/прокси и обычно не в белых списках/блокировках. Протокол рассчитан на
# нестабильные сети — то, что не ушло при обрыве связи, сохраняется локально и
# досылается само.
#
# РЕГИСТРАЦИИ НЕТ ВООБЩЕ: ни номера телефона, ни email, ни постоянного сервера
# с базой юзеров — «аккаунт» это просто код комнаты у вас в голове плюс
# случайный идентификатор устройства (fingerprint), который не привязан ни к
# каким личным данным и хранится только локально.
#
# ЛОКАЛЬНОЕ ХРАНЕНИЕ: и код каждой сохранённой комнаты, и текст каждого
# сообщения на диске лежат зашифрованными — код комнаты шифруется отдельным
# ключом устройства (device key, файл с правами 0600, никогда никуда не
# передаётся), а сами сообщения — тем же ключом, что и в сети (производным от
# кода комнаты). Значит просто скопировать файл kiseki_p2p.db с телефона
# недостаточно, чтобы прочитать переписку.

P2P_DB_FILE = os.path.join(APP_DATA_DIR, "kiseki_p2p.db")
DEVICE_KEY_FILE = os.path.join(APP_DATA_DIR, ".kiseki_device.key")
DEVICE_ID_FILE = os.path.join(APP_DATA_DIR, ".kiseki_device.id")
MQTT_HOST = "broker.hivemq.com"
MQTT_PORT_TLS = 8883
MQTT_PORT_PLAIN = 1883

TTL_CHOICES = {
    "Никогда": 0,
    "1 час": 3600,
    "1 день": 86400,
    "7 дней": 7 * 86400,
}


def _get_or_create_local_secret(path: str, nbytes: int = 32) -> bytes:
    """Общий паттерн для device-key и device-id: генерируем один раз,
    сохраняем с правами 0600 (владелец-только), дальше просто читаем."""
    if os.path.exists(path):
        with open(path, "rb") as f:
            data = f.read()
        if data:
            return data
    data = secrets.token_bytes(nbytes)
    with open(path, "wb") as f:
        f.write(data)
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass
    return data


def get_device_key() -> bytes:
    """Ключ, которым на ЭТОМ устройстве шифруются сохранённые коды комнат.
    Никогда не покидает устройство и не связан с личностью пользователя."""
    return _get_or_create_local_secret(DEVICE_KEY_FILE, 32)


def get_device_fingerprint() -> str:
    """Короткий случайный ID этого устройства/установки — не телефон, не
    email, не IP. Нужен только чтобы в чате можно было заметить, что под
    одним и тем же ником вдруг пишет другое устройство (возможный подмена)."""
    raw = _get_or_create_local_secret(DEVICE_ID_FILE, 8)
    return raw.hex()


def _aes_seal(key: bytes, plaintext: bytes) -> str:
    aes = AESGCM(key)
    nonce = os.urandom(12)
    ct = aes.encrypt(nonce, plaintext, None)
    return base64.b64encode(nonce + ct).decode()


def _aes_open(key: bytes, blob_b64: str) -> bytes:
    raw = base64.b64decode(blob_b64)
    nonce, ct = raw[:12], raw[12:]
    return AESGCM(key).decrypt(nonce, ct, None)


def p2p_derive_key(room_code: str) -> bytes:
    """Растягиваем секретный код комнаты в 32-байтный ключ AES-256-GCM.
    PBKDF2 с большим числом итераций — подбор ключа по короткому коду дорог
    даже для того, кто пишет весь трафик."""
    salt = b"kiseki-p2p-room-v1"
    return hashlib.pbkdf2_hmac("sha256", room_code.encode("utf-8"), salt, 200_000, dklen=32)


def p2p_topic(room_code: str) -> str:
    """Топик MQTT — хэш кода, а не сам код: подписавшись на всё подряд,
    посторонний не поймёт, какой топик — ваша комната."""
    h = hashlib.sha256(("kiseki-topic-" + room_code).encode("utf-8")).hexdigest()[:24]
    return f"kiseki/p2p/{h}"


def p2p_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(P2P_DB_FILE)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS rooms (
            topic TEXT PRIMARY KEY,
            label TEXT,
            code_enc TEXT NOT NULL,   -- код комнаты, зашифрованный device_key
            ttl_seconds INTEGER NOT NULL DEFAULT 0,
            last_ts TEXT,
            last_preview_enc TEXT,    -- превью последнего сообщения, зашифровано ключом комнаты
            unread INTEGER NOT NULL DEFAULT 0,
            created_ts TEXT
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room TEXT NOT NULL,
            blob TEXT NOT NULL,       -- base64(nonce+ct) шифрует {n, t, fp}
            outgoing INTEGER NOT NULL,
            sent INTEGER NOT NULL DEFAULT 0,
            expire_ts REAL,           -- unix time, NULL = без срока
            ts TEXT
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS known_devices (
            room TEXT NOT NULL,
            nick TEXT NOT NULL,
            fp TEXT NOT NULL,
            PRIMARY KEY (room, nick)
        )"""
    )
    conn.commit()
    return conn


# ---------- комнаты (контакты/чаты) ----------
def room_save(topic: str, code: str, label: str, ttl_seconds: int = 0):
    conn = p2p_conn()
    code_enc = _aes_seal(get_device_key(), code.encode("utf-8"))
    conn.execute(
        """INSERT INTO rooms (topic, label, code_enc, ttl_seconds, last_ts, unread, created_ts)
           VALUES (?,?,?,?,?,0,?)
           ON CONFLICT(topic) DO UPDATE SET label=excluded.label""",
        (topic, label, code_enc, ttl_seconds, None, datetime.datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()


def room_list() -> list[dict]:
    conn = p2p_conn()
    rows = conn.execute(
        "SELECT topic, label, code_enc, ttl_seconds, last_ts, last_preview_enc, unread FROM rooms "
        "ORDER BY (last_ts IS NULL), last_ts DESC"
    ).fetchall()
    conn.close()
    out = []
    for topic, label, code_enc, ttl, last_ts, preview_enc, unread in rows:
        preview = ""
        if preview_enc:
            try:
                code = _aes_open(get_device_key(), code_enc).decode("utf-8")
                key = p2p_derive_key(code)
                data = json.loads(_aes_open(key, preview_enc).decode("utf-8"))
                preview = f"{data.get('n', '?')}: {data.get('t', '')}"
            except Exception:
                preview = "(не удалось расшифровать)"
        out.append({
            "topic": topic, "label": label, "ttl": ttl,
            "last_ts": last_ts, "preview": preview, "unread": unread,
        })
    return out


def room_get_code(topic: str) -> str:
    conn = p2p_conn()
    row = conn.execute("SELECT code_enc FROM rooms WHERE topic=?", (topic,)).fetchone()
    conn.close()
    if not row:
        raise ValueError("комната не найдена")
    return _aes_open(get_device_key(), row[0]).decode("utf-8")


def room_touch(topic: str, key: bytes, nick: str, text: str):
    conn = p2p_conn()
    preview_enc = _aes_seal(key, json.dumps({"n": nick, "t": text}, ensure_ascii=False).encode("utf-8"))
    conn.execute(
        "UPDATE rooms SET last_ts=?, last_preview_enc=? WHERE topic=?",
        (datetime.datetime.now().isoformat(), preview_enc, topic),
    )
    conn.commit()
    conn.close()


def room_mark_read(topic: str):
    conn = p2p_conn()
    conn.execute("UPDATE rooms SET unread=0 WHERE topic=?", (topic,))
    conn.commit()
    conn.close()


def room_bump_unread(topic: str):
    conn = p2p_conn()
    conn.execute("UPDATE rooms SET unread = unread + 1 WHERE topic=?", (topic,))
    conn.commit()
    conn.close()


def room_delete(topic: str):
    conn = p2p_conn()
    conn.execute("DELETE FROM rooms WHERE topic=?", (topic,))
    conn.execute("DELETE FROM messages WHERE room=?", (topic,))
    conn.execute("DELETE FROM known_devices WHERE room=?", (topic,))
    conn.commit()
    conn.close()


def room_set_ttl(topic: str, ttl_seconds: int):
    conn = p2p_conn()
    conn.execute("UPDATE rooms SET ttl_seconds=? WHERE topic=?", (ttl_seconds, topic))
    conn.commit()
    conn.close()


# ---------- сообщения (шифруются ключом комнаты перед записью на диск) ----------
def msg_store(room: str, key: bytes, nick: str, text: str, fp: str, outgoing: bool, sent: bool,
              ttl_seconds: int = 0) -> int:
    blob = _aes_seal(key, json.dumps({"n": nick, "t": text, "fp": fp}, ensure_ascii=False).encode("utf-8"))
    expire_ts = (time.time() + ttl_seconds) if ttl_seconds else None
    conn = p2p_conn()
    conn.execute(
        "INSERT INTO messages (room, blob, outgoing, sent, expire_ts, ts) VALUES (?,?,?,?,?,?)",
        (room, blob, int(outgoing), int(sent), expire_ts, datetime.datetime.now().isoformat()),
    )
    conn.commit()
    row_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.close()
    return row_id


def msg_mark_sent(row_id: int):
    conn = p2p_conn()
    conn.execute("UPDATE messages SET sent=1 WHERE id=?", (row_id,))
    conn.commit()
    conn.close()


def msg_purge_expired(room: str):
    """Удаляет самоуничтожающиеся сообщения, срок которых истёк — вызывается
    при каждом открытии комнаты и периодически, пока она открыта."""
    conn = p2p_conn()
    conn.execute(
        "DELETE FROM messages WHERE room=? AND expire_ts IS NOT NULL AND expire_ts < ?",
        (room, time.time()),
    )
    conn.commit()
    conn.close()


def msg_load_history(room: str, key: bytes, limit: int = 300) -> list[dict]:
    msg_purge_expired(room)
    conn = p2p_conn()
    rows = conn.execute(
        "SELECT id, blob, outgoing, sent, expire_ts FROM messages WHERE room=? ORDER BY id ASC LIMIT ?",
        (room, limit),
    ).fetchall()
    conn.close()
    out = []
    for row_id, blob, outgoing, sent, expire_ts in rows:
        try:
            data = json.loads(_aes_open(key, blob).decode("utf-8"))
        except Exception:
            data = {"n": "??", "t": "(не удалось расшифровать)", "fp": ""}
        out.append({
            "id": row_id, "nick": data.get("n", "??"), "text": data.get("t", ""),
            "fp": data.get("fp", ""), "outgoing": bool(outgoing), "sent": bool(sent),
            "expire_ts": expire_ts,
        })
    return out


def msg_pending_ids(room: str, key: bytes) -> list[tuple]:
    conn = p2p_conn()
    rows = conn.execute(
        "SELECT id, blob FROM messages WHERE room=? AND outgoing=1 AND sent=0", (room,)
    ).fetchall()
    conn.close()
    out = []
    for row_id, blob in rows:
        try:
            data = json.loads(_aes_open(key, blob).decode("utf-8"))
            out.append((row_id, data))
        except Exception:
            continue
    return out


def msg_count_pending(room: str) -> int:
    conn = p2p_conn()
    n = conn.execute(
        "SELECT COUNT(*) FROM messages WHERE room=? AND outgoing=1 AND sent=0", (room,)
    ).fetchone()[0]
    conn.close()
    return n


# ---------- обнаружение "нового устройства" под тем же ником (анти-подмена) ----------
def device_check_and_remember(room: str, nick: str, fp: str) -> bool:
    """Возвращает True, если это ПЕРВОЕ сообщение от нового fp под этим
    ником в этой комнате (т.е. похоже, что кто-то другой начал писать под
    знакомым именем, либо собеседник сменил устройство) — стоит показать
    предупреждение, аналог смены Signal-номера безопасности."""
    if not fp:
        return False
    conn = p2p_conn()
    row = conn.execute(
        "SELECT fp FROM known_devices WHERE room=? AND nick=?", (room, nick)
    ).fetchone()
    is_new = row is not None and row[0] != fp
    conn.execute(
        "INSERT INTO known_devices (room, nick, fp) VALUES (?,?,?) "
        "ON CONFLICT(room, nick) DO UPDATE SET fp=excluded.fp",
        (room, nick, fp),
    )
    conn.commit()
    conn.close()
    return is_new


# ---------- сама сессия комнаты (MQTT) ----------
class P2PChat:
    """Одна активная комната. paho-mqtt работает в своём фоновом потоке
    (loop_start), поэтому колбэки возвращаются во Flet через page.run_task —
    UI никогда не трогается напрямую из чужого потока."""

    def __init__(self, page: ft.Page, on_message, on_impersonation=None):
        self.page = page
        self.on_message = on_message
        self.on_impersonation = on_impersonation
        self.client: "mqtt.Client | None" = None
        self.key: bytes | None = None
        self.topic: str | None = None
        self.nick = "Anonymous"
        self.fp = get_device_fingerprint()
        self.ttl_seconds = 0
        self.connected = False

    def join(self, room_code: str, nick: str, ttl_seconds: int = 0):
        self.key = p2p_derive_key(room_code)
        self.topic = p2p_topic(room_code)
        self.nick = nick or "Anonymous"
        self.ttl_seconds = ttl_seconds

        client = mqtt.Client(client_id=f"kiseki-{secrets.token_hex(4)}",
                              protocol=mqtt.MQTTv311, clean_session=True)
        port = MQTT_PORT_TLS
        try:
            client.tls_set()
        except Exception:
            port = MQTT_PORT_PLAIN

        def _on_connect(c, userdata, flags, rc):
            self.connected = (rc == 0)
            if self.connected:
                c.subscribe(self.topic, qos=1)
                console.log(f"[P2P] в сети, комната подключена", "ok")
            else:
                console.log(f"[P2P] не удалось подключиться (код {rc})", "warn")

        def _on_disconnect(c, userdata, rc):
            self.connected = False

        def _on_message(c, userdata, msg):
            try:
                packet = json.loads(msg.payload.decode("utf-8"))
                data = p2p_packet_decrypt(self.key, packet)
            except Exception:
                return  # чужой топик / не тот ключ / битый пакет — молча игнорируем
            self.page.run_task(self._deliver, data)

        client.on_connect = _on_connect
        client.on_disconnect = _on_disconnect
        client.on_message = _on_message
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        client.connect_async(MQTT_HOST, port, keepalive=45)
        client.loop_start()
        self.client = client

    async def _deliver(self, data: dict):
        nick, text, fp = data.get("n", "??"), data.get("t", ""), data.get("fp", "")
        is_new_device = await asyncio.to_thread(device_check_and_remember, self.topic, nick, fp)
        await asyncio.to_thread(msg_store, self.topic, self.key, nick, text, fp, False, True, self.ttl_seconds)
        await asyncio.to_thread(room_touch, self.topic, self.key, nick, text)
        if is_new_device and self.on_impersonation:
            self.on_impersonation(nick)
        self.on_message(nick, text, fp, is_new_device)

    def send(self, text: str) -> tuple[bool, int]:
        """Синхронный — вызывается через asyncio.to_thread. Пишем в очередь
        на диске (зашифровано) ДО попытки отправки, поэтому при обрыве связи
        ничего не теряется — досошлётся при flush_outbox()."""
        row_id = msg_store(self.topic, self.key, self.nick, text, self.fp, True, False, self.ttl_seconds)
        room_touch(self.topic, self.key, self.nick, text)
        ok = self._publish(text)
        if ok:
            msg_mark_sent(row_id)
        return ok, row_id

    def _publish(self, text: str) -> bool:
        if self.client is None or not self.connected:
            return False
        packet = p2p_packet_encrypt(self.key, self.nick, text, self.fp)
        info = self.client.publish(self.topic, json.dumps(packet), qos=1)
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def flush_outbox(self) -> int:
        """Досылает всё, что накопилось без сети — устойчивость к слабому/
        обрывающемуся интернету: ничего не теряется, просто уходит с задержкой."""
        if self.client is None or not self.connected:
            return 0
        sent_count = 0
        for row_id, data in msg_pending_ids(self.topic, self.key):
            if self._publish(data.get("t", "")):
                msg_mark_sent(row_id)
                sent_count += 1
        return sent_count

    def leave(self):
        if self.client is not None:
            self.client.loop_stop()
            try:
                self.client.disconnect()
            except Exception:
                pass
        self.client = None
        self.connected = False


def p2p_packet_encrypt(key: bytes, nick: str, text: str, fp: str) -> dict:
    aes = AESGCM(key)
    nonce = os.urandom(12)
    payload = json.dumps({"n": nick, "t": text, "fp": fp}, ensure_ascii=False).encode("utf-8")
    ct = aes.encrypt(nonce, payload, None)
    return {"nonce": base64.b64encode(nonce).decode(), "ct": base64.b64encode(ct).decode()}


def p2p_packet_decrypt(key: bytes, packet: dict) -> dict:
    aes = AESGCM(key)
    nonce = base64.b64decode(packet["nonce"])
    ct = base64.b64decode(packet["ct"])
    payload = aes.decrypt(nonce, ct, None)
    return json.loads(payload.decode("utf-8"))


def avatar_color(seed: str) -> str:
    """Стабильный неоновый цвет аватарки, выведенный из темы, а не рандома —
    один и тот же собеседник/комната всегда одного цвета."""
    palette = ["#00e5c7", "#ff2e63", "#7c8cff", "#ffb84d", "#3ddc84", "#c77dff", "#41d6ff"]
    idx = int(hashlib.sha256(seed.encode("utf-8")).hexdigest(), 16) % len(palette)
    return palette[idx]


def avatar(seed: str, label: str, size: int = 42) -> ft.Container:
    initials = (label.strip()[:2] or "??").upper()
    color = avatar_color(seed)
    return ft.Container(
        content=ft.Text(initials, size=size * 0.38, weight=ft.FontWeight.BOLD, color="#05070c"),
        width=size, height=size, border_radius=size // 2,
        bgcolor=color, alignment=ft.alignment.center,
    )


def fmt_time(iso_ts: str | None) -> str:
    if not iso_ts:
        return ""
    try:
        return datetime.datetime.fromisoformat(iso_ts).strftime("%H:%M")
    except Exception:
        return ""


# ==================== ЭКРАН 1: ГЛАВНАЯ & P2P АНОНИМНЫЙ ЧАТ ====================
def build_home_screen(page: ft.Page) -> ft.Column:
    view_state = {"mode": "list", "chat": None, "topic": None, "in_room": False}
    root = ft.Column(spacing=16, scroll=ft.ScrollMode.AUTO, expand=True)

    # ---------- список комнат/контактов ----------
    def render_room_list():
        view_state["mode"] = "list"
        view_state["in_room"] = False
        if view_state["chat"] is not None:
            view_state["chat"].leave()
            view_state["chat"] = None

        rooms = room_list()
        items = []
        for r in rooms:
            badge = (
                ft.Container(
                    content=ft.Text(str(r["unread"]), size=10, color="#05070c", weight=ft.FontWeight.BOLD),
                    width=20, height=20, border_radius=10, bgcolor=Theme.ACCENT,
                    alignment=ft.alignment.center,
                )
                if r["unread"] else ft.Container(width=0)
            )
            items.append(
                ft.Container(
                    content=ft.Row(
                        [
                            avatar(r["topic"], r["label"]),
                            ft.Column(
                                [
                                    ft.Text(r["label"], size=14, weight=ft.FontWeight.BOLD, color=Theme.TEXT),
                                    ft.Text(r["preview"] or "Нет сообщений", size=11, color=Theme.TEXT_DIM,
                                            max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                                ],
                                spacing=2, expand=True,
                            ),
                            ft.Column(
                                [ft.Text(fmt_time(r["last_ts"]), size=10, color=Theme.TEXT_DIM), badge],
                                horizontal_alignment=ft.CrossAxisAlignment.END, spacing=6,
                            ),
                            ft.IconButton(ft.Icons.DELETE_OUTLINE, icon_color=Theme.TEXT_DIM, icon_size=18,
                                          tooltip="Удалить чат",
                                          on_click=lambda e, t=r["topic"]: (room_delete(t), render_room_list())),
                        ],
                        spacing=10,
                    ),
                    padding=12, bgcolor=Theme.SURFACE, border_radius=14,
                    border=ft.border.all(1, Theme.BORDER),
                    on_click=lambda e, t=r["topic"], lbl=r["label"]: run_async(page, open_room, e, t, lbl),
                )
            )

        new_label = _field("Имя контакта/чата", width=170)
        new_code = _field("Секретный код (придумайте свой)", width=170)
        new_ttl = ft.Dropdown(
            label="Самоуничтожение", width=170, value="Никогда",
            options=[ft.dropdown.Option(k) for k in TTL_CHOICES],
            bgcolor=Theme.SURFACE_ALT, border_color=Theme.BORDER, color=Theme.TEXT,
        )

        def create_room(e):
            code = (new_code.value or "").strip()
            label = (new_label.value or "").strip() or "Без имени"
            if not code:
                console.log("[P2P] придумайте секретный код и передайте его собеседнику лично", "err")
                return
            topic = p2p_topic(code)
            room_save(topic, code, label, TTL_CHOICES.get(new_ttl.value, 0))
            new_code.value = ""
            new_label.value = ""
            console.log(f"[P2P] новый чат «{label}» создан", "accent")
            render_room_list()

        root.controls = [
            card(
                section_title("P2P АНОНИМНЫЙ ЧАТ", ft.Icons.LOCK),
                ft.Text(
                    "Ни номера телефона, ни email, ни центрального сервера с базой пользователей — "
                    "«аккаунт» это секретный код у вас в голове плюс случайный ID устройства, который "
                    "нигде не регистрируется. Каждое сообщение шифруется на телефоне (AES-256-GCM) "
                    "перед отправкой и перед сохранением на диск — транспорт (публичный MQTT/TLS, "
                    "порт 8883, обычный протокол для IoT-приложений — не похож на VPN и обычно не в "
                    "белых списках/блокировках) и сам диск видят только нечитаемый шифротекст. "
                    "При обрыве или слабом интернете сообщения не теряются — сохраняются локально и "
                    "досылаются сами при восстановлении связи.",
                    size=11, color=Theme.TEXT_DIM,
                ),
            ),
            card(
                section_title("НОВЫЙ ЧАТ", ft.Icons.ADD_COMMENT),
                ft.Row([new_label, new_code], spacing=8),
                ft.Row([new_ttl, neon_button("Создать / войти", icon=ft.Icons.LOGIN,
                                              on_click=create_room, expand=True)], spacing=8),
            ),
            card(
                section_title(f"ЧАТЫ ({len(rooms)})", ft.Icons.FORUM),
                *(items or [ft.Text("Пока нет ни одного чата — создайте выше.", size=12, color=Theme.TEXT_DIM)]),
            ),
        ]
        page.update()

    # ---------- открытая комната ----------
    async def open_room(e, topic: str, label: str):
        try:
            code = await asyncio.to_thread(room_get_code, topic)
        except Exception as ex:
            console.log(f"[P2P] не удалось открыть чат: {ex}", "err")
            return
        if not need_lib(page, "paho-mqtt", HAS_MQTT):
            return
        if not need_lib(page, "cryptography", HAS_CRYPTO) or AESGCM is None:
            return

        view_state["mode"] = "chat"
        view_state["topic"] = topic
        view_state["in_room"] = True
        room_mark_read(topic)

        messages_view = ft.ListView(height=340, spacing=8, auto_scroll=True)
        nick_field = _field("Ваш ник в этом чате", value=APP_SETTINGS.get("nick", "Anonymous"), width=150)
        msg_input = _field("Сообщение...")
        status_text = ft.Text("ПОДКЛЮЧЕНИЕ...", size=12, weight=ft.FontWeight.BOLD, color=Theme.WARNING)
        queue_text = ft.Text("", size=11, color=Theme.WARNING)
        ttl_current = next((k for k, v in TTL_CHOICES.items()
                             if v == next((r["ttl"] for r in room_list() if r["topic"] == topic), 0)), "Никогда")
        ttl_dd = ft.Dropdown(
            label="Самоуничтожение", value=ttl_current, width=150,
            options=[ft.dropdown.Option(k) for k in TTL_CHOICES],
            bgcolor=Theme.SURFACE_ALT, border_color=Theme.BORDER, color=Theme.TEXT,
        )

        def on_ttl_change(e2):
            room_set_ttl(topic, TTL_CHOICES.get(ttl_dd.value, 0))
            if view_state["chat"] is not None:
                view_state["chat"].ttl_seconds = TTL_CHOICES.get(ttl_dd.value, 0)
            console.log(f"[P2P] самоуничтожение сообщений: {ttl_dd.value}", "info")

        ttl_dd.on_change = on_ttl_change

        def bubble(nick: str, text: str, mine: bool, pending: bool = False, warn: bool = False) -> ft.Container:
            sub = nick + (" · не отправлено" if pending else "")
            children = [ft.Text(sub, size=10, color=Theme.WARNING if pending else Theme.TEXT_DIM),
                        ft.Text(text, size=13, color=Theme.TEXT, selectable=True)]
            if warn:
                children.insert(0, ft.Text("⚠ похоже, пишет новое устройство под этим ником",
                                            size=10, color=Theme.DANGER, weight=ft.FontWeight.BOLD))
            return ft.Container(
                content=ft.Column(children, spacing=2, tight=True),
                bgcolor=Theme.ACCENT_SOFT if mine else Theme.SURFACE_ALT,
                border=ft.border.all(1, Theme.DANGER if warn else (Theme.WARNING if pending else Theme.BORDER)),
                border_radius=10, padding=10,
                alignment=ft.alignment.center_right if mine else ft.alignment.center_left,
            )

        def on_incoming(nick, text, fp, is_new_device):
            messages_view.controls.append(bubble(nick, text, False, warn=is_new_device))
            page.update()
            preview = text if len(text) <= 60 else text[:57] + "..."
            if is_new_device:
                notify(page, f"⚠ {nick}: новое устройство пишет под этим ником", "warn")
            else:
                notify(page, f"{nick}: {preview}", "info")

        chat = P2PChat(page, on_incoming)
        chat.join(code, nick_field.value.strip() or "Anonymous", TTL_CHOICES.get(ttl_dd.value, 0))
        view_state["chat"] = chat

        for m in msg_load_history(topic, chat.key):
            messages_view.controls.append(
                bubble(m["nick"], m["text"], m["outgoing"], pending=(m["outgoing"] and not m["sent"]))
            )

        async def flush_loop(my_chat: P2PChat):
            while view_state["in_room"] and view_state["chat"] is my_chat:
                try:
                    n = await asyncio.to_thread(my_chat.flush_outbox)
                    if n:
                        console.log(f"[P2P] дослано {n} отложенных сообщений", "ok")
                except Exception:
                    pass
                status_text.value = "В СЕТИ" if my_chat.connected else "СЛАБЫЙ ИНТЕРНЕТ — ждём соединения"
                status_text.color = Theme.SUCCESS if my_chat.connected else Theme.WARNING
                pending = await asyncio.to_thread(msg_count_pending, my_chat.topic)
                queue_text.value = f"В очереди: {pending}" if pending else ""
                await asyncio.to_thread(msg_purge_expired, my_chat.topic)
                page.update()
                await asyncio.sleep(4)

        page.run_task(flush_loop, chat)

        async def send_msg(e2):
            text = msg_input.value.strip() if msg_input.value else ""
            if not text:
                return
            msg_input.value = ""
            chat.nick = nick_field.value.strip() or "Anonymous"
            ok, _ = await asyncio.to_thread(chat.send, text)
            messages_view.controls.append(bubble(chat.nick, text, True, pending=not ok))
            if not ok:
                console.log("[P2P] сети сейчас нет — сообщение сохранено и досылается автоматически", "warn")
            page.update()

        root.controls = [
            ft.Row(
                [
                    ft.IconButton(ft.Icons.ARROW_BACK, icon_color=Theme.ACCENT,
                                  on_click=lambda e2: render_room_list()),
                    avatar(topic, label, size=36),
                    ft.Text(label, size=16, weight=ft.FontWeight.BOLD, color=Theme.TEXT, expand=True),
                    status_text,
                ],
                spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            card(
                ft.Row([nick_field, ttl_dd], spacing=8),
                ft.Row([queue_text]),
            ),
            card(messages_view),
            ft.Row(
                [msg_input, ft.IconButton(ft.Icons.SEND, icon_color=Theme.ACCENT,
                                           on_click=lambda e2: run_async(page, send_msg, e2))]
            ),
        ]
        page.update()

    render_room_list()
    return root


# ==================== ЭКРАН 2: ИИ & ГРУППЫ ====================
def build_ai_groups_screen(page: ft.Page) -> ft.Column:
    # ---------- AI CORE ----------
    ai_history_view = ft.ListView(height=220, spacing=8, auto_scroll=True)
    ai_input = _field("Спросите что-нибудь...")
    ai_history_text = {"value": ""}

    def ai_bubble(sender: str, text: str, is_ai: bool):
        return ft.Container(
            content=ft.Text(text, size=13, color=Theme.TEXT, selectable=True),
            bgcolor=Theme.ACCENT_SOFT if is_ai else Theme.SURFACE_ALT,
            border_radius=10,
            padding=10,
            alignment=ft.alignment.center_left if is_ai else ft.alignment.center_right,
        )

    async def ai_send(e):
        prompt = ai_input.value.strip() if ai_input.value else ""
        if not prompt or not need_lib(page, "requests", HAS_REQUESTS):
            return
        ai_input.value = ""
        ai_history_view.controls.append(ai_bubble("Вы", prompt, False))
        page.update()
        try:
            answer = await asyncio.to_thread(ai_query, prompt, ai_history_text["value"])
            ai_history_view.controls.append(ai_bubble("AI", answer, True))
            ai_history_text["value"] += f"{prompt}\n{answer}\n"
            console.log("[AI CORE] ответ получен", "ok")
        except Exception as ex:
            ai_history_view.controls.append(ai_bubble("AI", f"Ошибка: {ex}", True))
            console.log(f"[AI CORE] ошибка: {ex}", "err")
        page.update()

    ai_card = card(
        section_title("AI CORE — ЧАТ", ft.Icons.SMART_TOY),
        ai_history_view,
        ft.Row([ai_input, ft.IconButton(ft.Icons.SEND, icon_color=Theme.ACCENT,
                                         on_click=lambda e: run_async(page, ai_send, e))]),
    )

    # ---------- ГРУППОВОЙ ЧАТ (клиент к kiss.py --server) ----------
    client_state = {"client": None, "logged_in": False, "current_group": None}

    server_field = _field("ws://IP:8765", value="ws://127.0.0.1:8765")
    user_field = _field("Имя пользователя", width=160)
    pass_field = _field("Пароль", width=160)
    pass_field.password = True
    pass_field.can_reveal_password = True
    invite_field = _field("Код приглашения (если не первый)")
    auth_status = ft.Text("Не подключено", size=12, color=Theme.TEXT_DIM)

    groups_list = ft.ListView(height=120, spacing=4)
    group_name_field = _field("Имя группы/канала", width=200)
    chat_messages = ft.ListView(height=220, spacing=6, auto_scroll=True)
    chat_input = _field("Сообщение...")
    chat_title = ft.Text("Не выбрана группа", size=13, weight=ft.FontWeight.BOLD, color=Theme.TEXT_DIM)

    def on_server_event(data: dict):
        kind = data.get("type")
        if kind == "message":
            chat_messages.controls.append(
                ft.Text(f"{data.get('username')}: {data.get('text')}", size=12, color=Theme.TEXT)
            )
        elif kind == "system":
            chat_messages.controls.append(
                ft.Text(f"• {data.get('text')}", size=11, color=Theme.TEXT_DIM, italic=True)
            )
        page.update()

    async def do_connect(e):
        if not need_lib(page, "websockets", HAS_WEBSOCKETS):
            return
        auth_status.value = "Подключение..."
        auth_status.color = Theme.WARNING
        page.update()
        try:
            client_state["client"] = KisekiClient(on_server_event)
            await client_state["client"].connect(server_field.value.strip())
            auth_status.value = "Подключено. Войдите или зарегистрируйтесь."
            auth_status.color = Theme.SUCCESS
            console.log(f"[Группы] подключено к {server_field.value}", "ok")
        except Exception as ex:
            auth_status.value = f"Ошибка подключения: {ex}"
            auth_status.color = Theme.DANGER
            console.log(f"[Группы] ошибка подключения: {ex}", "err")
        page.update()

    async def do_register(e):
        c = client_state["client"]
        if not c or not c.ws:
            console.log("[Группы] сначала подключитесь к серверу", "err")
            return
        try:
            res = await c.request("register", username=user_field.value.strip(),
                                   password=pass_field.value, invite_code=invite_field.value.strip())
            if res.get("ok"):
                client_state["logged_in"] = True
                auth_status.value = f"Вошли как {res.get('username')} ({res.get('caste')})"
                auth_status.color = Theme.SUCCESS
                console.log(res.get("note") or "[Группы] регистрация успешна", "ok")
                OWNER_STATE["is_owner"] = bool(res.get("is_owner"))
                OWNER_STATE["username"] = res.get("username")
                OWNER_STATE["server"] = server_field.value.strip()
                if OWNER_STATE["is_owner"]:
                    notify(page, "👑 Вы первый зарегистрированный на этом сервере — ваш аккаунт стал владельцем", "ok")
                await refresh_groups(None)
            else:
                auth_status.value = res.get("error", "Ошибка регистрации")
                auth_status.color = Theme.DANGER
        except Exception as ex:
            auth_status.value = f"Ошибка: {ex}"
            auth_status.color = Theme.DANGER
        page.update()

    async def do_login(e):
        c = client_state["client"]
        if not c or not c.ws:
            console.log("[Группы] сначала подключитесь к серверу", "err")
            return
        try:
            res = await c.request("login", username=user_field.value.strip(), password=pass_field.value)
            if res.get("ok"):
                client_state["logged_in"] = True
                auth_status.value = f"Вошли как {res.get('username')} ({res.get('caste')})"
                auth_status.color = Theme.SUCCESS
                console.log("[Группы] вход выполнен", "ok")
                OWNER_STATE["is_owner"] = bool(res.get("is_owner"))
                OWNER_STATE["username"] = res.get("username")
                OWNER_STATE["server"] = server_field.value.strip()
                await refresh_groups(None)
            else:
                auth_status.value = res.get("error", "Ошибка входа")
                auth_status.color = Theme.DANGER
        except Exception as ex:
            auth_status.value = f"Ошибка: {ex}"
            auth_status.color = Theme.DANGER
        page.update()

    async def refresh_groups(e):
        c = client_state["client"]
        if not c or not c.ws:
            return
        try:
            res = await c.request("list_groups")
            groups = res.get("groups", []) if res.get("ok") else []
            groups_list.controls = [
                ft.Row(
                    [
                        ft.Text(f"{'#' if g['group_type'] == 'channel' else '👥'} {g['name']}",
                                size=12, color=Theme.TEXT, expand=True),
                        ft.TextButton("Войти", on_click=lambda ev, n=g["name"]: run_async(page, join_group, ev, n)),
                    ]
                )
                for g in groups
            ] or [ft.Text("Групп пока нет.", size=12, color=Theme.TEXT_DIM)]
            page.update()
        except Exception as ex:
            console.log(f"[Группы] ошибка списка групп: {ex}", "err")

    async def create_group(e):
        c = client_state["client"]
        if not c or not group_name_field.value:
            return
        try:
            res = await c.request("create_group", name=group_name_field.value.strip(), group_type="group")
            if res.get("ok"):
                console.log(f"[Группы] группа '{res.get('name')}' создана", "ok")
                await refresh_groups(None)
            else:
                console.log(f"[Группы] {res.get('error')}", "err")
        except Exception as ex:
            console.log(f"[Группы] ошибка: {ex}", "err")

    async def join_group(e, name: str | None = None):
        c = client_state["client"]
        gname = name or group_name_field.value.strip()
        if not c or not gname:
            return
        try:
            res = await c.request("join_group", name=gname)
            if res.get("ok"):
                client_state["current_group"] = gname
                chat_title.value = f"💬 {gname}"
                chat_title.color = Theme.ACCENT
                chat_messages.controls = [
                    ft.Text(f"{h['username']}: {h['text']}", size=12, color=Theme.TEXT)
                    for h in res.get("history", [])
                ]
                console.log(f"[Группы] вошли в '{gname}'", "ok")
            else:
                console.log(f"[Группы] {res.get('error')}", "err")
        except Exception as ex:
            console.log(f"[Группы] ошибка: {ex}", "err")
        page.update()

    async def send_group_message(e):
        c = client_state["client"]
        gname = client_state["current_group"]
        if not c or not gname or not chat_input.value:
            return
        text = chat_input.value
        chat_input.value = ""
        page.update()
        try:
            res = await c.request("send_message", name=gname, text=text)
            if not res.get("ok"):
                console.log(f"[Группы] {res.get('error')}", "err")
        except Exception as ex:
            console.log(f"[Группы] ошибка отправки: {ex}", "err")

    async def show_online(e):
        c = client_state["client"]
        if not c or not c.ws:
            return
        try:
            res = await c.request("list_online")
            names = ", ".join(u["username"] for u in res.get("online", [])) or "никого"
            console.log(f"[Онлайн] {names}", "accent")
        except Exception as ex:
            console.log(f"[Группы] ошибка: {ex}", "err")

    groups_card = card(
        section_title("ГРУППЫ / КАНАЛЫ", ft.Icons.GROUPS),
        ft.Text(
            "Работает вместе с сервером из вашего kiss.py: запустите на ПК/VPS "
            "«python3 kiss.py --server» и укажите его адрес ниже.",
            size=11, color=Theme.TEXT_DIM,
        ),
        server_field,
        neon_button("Подключиться", on_click=lambda e: run_async(page, do_connect, e), expand=True),
        auth_status,
        ft.Row([user_field, pass_field], spacing=8),
        invite_field,
        ft.Row(
            [
                neon_button("Войти", on_click=lambda e: run_async(page, do_login, e), expand=True),
                neon_button("Регистрация", on_click=lambda e: run_async(page, do_register, e), expand=True),
            ],
            spacing=8,
        ),
        ft.Divider(color=Theme.BORDER),
        ft.Row([neon_button("Обновить список", on_click=lambda e: run_async(page, refresh_groups, e), expand=True),
                neon_button("Кто онлайн", on_click=lambda e: run_async(page, show_online, e), expand=True)],
               spacing=8),
        groups_list,
        ft.Row([group_name_field, neon_button("Создать", on_click=lambda e: run_async(page, create_group, e))],
               spacing=8),
    )

    chat_card = card(
        chat_title,
        chat_messages,
        ft.Row([chat_input, ft.IconButton(ft.Icons.SEND, icon_color=Theme.ACCENT,
                                           on_click=lambda e: run_async(page, send_group_message, e))]),
    )

    return ft.Column([ai_card, groups_card, chat_card], spacing=16, scroll=ft.ScrollMode.AUTO)


# ==================== ЭКРАН 3: ФИШКИ & ИНСТРУМЕНТЫ ====================
def _field(label: str, width: int | None = None, value: str = "") -> ft.TextField:
    return ft.TextField(
        label=label,
        value=value,
        width=width,
        bgcolor=Theme.SURFACE_ALT,
        border_color=Theme.BORDER,
        color=Theme.TEXT,
        text_size=13,
        dense=True,
    )


def build_tools_screen(page: ft.Page) -> ft.Column:
    console_widget = console.build_widget(height=180)

    def need(lib_name: str, has_flag: bool) -> bool:
        return need_lib(page, lib_name, has_flag)

    # ---------- Пароль ----------
    pwd_len = _field("Длина", width=90, value="16")

    def on_password(e):
        try:
            length = int(pwd_len.value or 16)
            if length < 1 or length > 256:
                raise ValueError
        except ValueError:
            console.log("[Пароль] длина должна быть числом от 1 до 256", "err")
            return
        pwd = generate_password(length)
        console.log(f"[Пароль] {pwd}", "ok")
        page.set_clipboard(pwd)
        console.log("(скопировано в буфер обмена)", "info")

    # ---------- Base64 ----------
    b64_input = _field("Текст")

    def on_b64_encode(e):
        if not b64_input.value:
            return
        console.log(f"[Base64 →] {base64.b64encode(b64_input.value.encode()).decode()}", "ok")

    def on_b64_decode(e):
        if not b64_input.value:
            return
        try:
            console.log(f"[Base64 ←] {base64.b64decode(b64_input.value.encode()).decode()}", "ok")
        except Exception as ex:
            console.log(f"[Base64] ошибка декодирования: {ex}", "err")

    # ---------- Random ----------
    rnd_a = _field("От", width=90, value="1")
    rnd_b = _field("До", width=90, value="6")

    def on_coin(e):
        console.log(f"[Монетка] {random.choice(['ОРЁЛ', 'РЕШКА'])}", "ok")

    def on_dice(e):
        console.log(f"[Кубик] {random.randint(1, 6)}", "ok")

    def on_range(e):
        try:
            a, b = int(rnd_a.value), int(rnd_b.value)
            console.log(f"[Random {a}-{b}] {random.randint(min(a, b), max(a, b))}", "ok")
        except ValueError:
            console.log("[Random] введите целые числа", "err")

    # ---------- Валюты ----------
    cur_amount = _field("Сумма", width=100, value="100")
    cur_from = _field("Из", width=70, value="USD")
    cur_to = _field("В", width=70, value="RUB")

    async def on_currency(e):
        if not need("requests", HAS_REQUESTS):
            return
        try:
            amount = float(cur_amount.value)
        except ValueError:
            console.log("[Валюты] сумма должна быть числом", "err")
            return
        console.log("[Валюты] запрос курса...", "info")
        try:
            result = await asyncio.to_thread(fetch_currency_rate, amount, cur_from.value, cur_to.value)
            console.log(f"[Валюты] {amount} {cur_from.value.upper()} = {result} {cur_to.value.upper()}", "ok")
        except Exception as ex:
            console.log(f"[Валюты] ошибка: {ex}", "err")

    # ---------- QR ----------
    qr_input = _field("Текст / ссылка для QR")
    qr_image = ft.Image(visible=False, width=180, height=180, border_radius=10)

    async def on_qr(e):
        if not need("qrcode[pil]", HAS_QRCODE):
            return
        if not qr_input.value:
            return
        try:
            path = await asyncio.to_thread(generate_qr, qr_input.value)
            qr_image.src = path
            qr_image.visible = True
            page.update()
            console.log(f"[QR] сохранено: {path}", "ok")
        except Exception as ex:
            console.log(f"[QR] ошибка: {ex}", "err")

    # ---------- Транслит ----------
    tr_input = _field("Текст на кириллице")

    def on_translit(e):
        if not tr_input.value:
            return
        console.log(f"[Транслит] {translit_text(tr_input.value)}", "ok")

    # ---------- IP info ----------
    ip_input = _field("IP (пусто — свой)")

    async def on_ip_info(e):
        if not need("requests", HAS_REQUESTS):
            return
        console.log("[IP INFO] запрос...", "info")
        try:
            res = await asyncio.to_thread(fetch_ip_info, ip_input.value.strip())
            console.log(
                f"[IP INFO] {res.get('query')} — {res.get('country')}, {res.get('city')} — {res.get('isp')}",
                "ok",
            )
        except Exception as ex:
            console.log(f"[IP INFO] ошибка: {ex}", "err")

    # ---------- Quick Notes (зашифрованные заметки) ----------
    def open_notes(e):
        if not need("cryptography", HAS_CRYPTO):
            return
        pass_field = _field("Пароль от заметок")
        pass_field.password = True
        pass_field.can_reveal_password = True
        text_field = _field("Текст новой заметки")
        list_view = ft.ListView(height=160, spacing=6)

        def refresh(ev=None):
            if not pass_field.value:
                console.log("[Заметки] введите пароль", "err")
                return
            try:
                items = notes_read(pass_field.value)
                list_view.controls = [
                    ft.Text(t, size=12, color=Theme.TEXT, selectable=True) for t in items
                ] or [ft.Text("Заметок пока нет.", size=12, color=Theme.TEXT_DIM)]
            except Exception as ex:
                list_view.controls = [ft.Text(str(ex), size=12, color=Theme.DANGER)]
            page.update()

        def save(ev):
            if not pass_field.value or not text_field.value:
                console.log("[Заметки] нужен пароль и текст", "err")
                return
            notes_save(pass_field.value, text_field.value)
            text_field.value = ""
            console.log("[Заметки] сохранено и зашифровано", "ok")
            refresh()

        dlg = ft.AlertDialog(
            modal=True,
            bgcolor=Theme.SURFACE,
            title=ft.Text("🗒 Зашифрованные заметки", color=Theme.TEXT),
            content=ft.Column(
                [pass_field, ft.Row([neon_button("Показать", on_click=refresh, expand=True)]),
                 text_field, neon_button("Сохранить заметку", on_click=save, expand=True), list_view],
                width=320, tight=True, spacing=10,
            ),
            actions=[ft.TextButton("Закрыть", on_click=lambda ev: (setattr(dlg, "open", False), page.update()))],
        )
        page.overlay.append(dlg)
        dlg.open = True
        page.update()

    # ---------- Focus Timer ----------
    def open_timer(e):
        work_f = _field("Мин. работы", width=110, value="25")
        rest_f = _field("Мин. отдыха", width=110, value="5")
        cycles_f = _field("Циклов", width=110, value="1")
        status_text = ft.Text("Остановлен", size=18, color=Theme.TEXT_DIM, weight=ft.FontWeight.BOLD)
        timer_state = {"running": False}

        async def run_timer(ev):
            if timer_state["running"]:
                timer_state["running"] = False
                return
            try:
                work_m, rest_m, cycles = int(work_f.value), int(rest_f.value), int(cycles_f.value)
            except ValueError:
                console.log("[Таймер] введите числа", "err")
                return
            timer_state["running"] = True
            console.log(f"[Таймер] старт: {cycles} цикл(ов), работа {work_m}м / отдых {rest_m}м", "accent")
            for i in range(1, cycles + 1):
                if not timer_state["running"]:
                    break
                for phase, minutes, color in (("Работа", work_m, Theme.ACCENT), ("Отдых", rest_m, Theme.SUCCESS)):
                    if not timer_state["running"]:
                        break
                    remain = minutes * 60
                    while remain > 0 and timer_state["running"]:
                        m, s = divmod(remain, 60)
                        status_text.value = f"[{i}/{cycles}] {phase}: {m:02d}:{s:02d}"
                        status_text.color = color
                        page.update()
                        await asyncio.sleep(1)
                        remain -= 1
                    console.log(f"[Таймер] цикл {i}/{cycles}: {phase} завершена", "info")
            timer_state["running"] = False
            status_text.value = "Готово!" if cycles else "Остановлен"
            status_text.color = Theme.SUCCESS
            page.update()
            console.log("[Таймер] завершено", "ok")

        dlg = ft.AlertDialog(
            modal=True,
            bgcolor=Theme.SURFACE,
            title=ft.Text("⏱ Focus Timer", color=Theme.TEXT),
            content=ft.Column(
                [ft.Row([work_f, rest_f, cycles_f], spacing=8), status_text,
                 neon_button("Старт / Стоп", on_click=lambda ev: run_async(page, run_timer, ev), expand=True)],
                width=320, tight=True, spacing=14,
            ),
            actions=[ft.TextButton("Закрыть", on_click=lambda ev: (setattr(dlg, "open", False), page.update()))],
        )
        page.overlay.append(dlg)
        dlg.open = True
        page.update()

    # ---------- Task Planner ----------
    def open_planner(e):
        text_f = _field("Текст задачи")
        due_f = _field("Срок ГГГГ-ММ-ДД", width=140)
        list_col = ft.Column(spacing=6, scroll=ft.ScrollMode.AUTO, height=220)

        def refresh(ev=None):
            rows = todo_list()
            controls = []
            for tid, text, due, done in rows:
                mark = ft.Icons.CHECK_BOX if done else ft.Icons.CHECK_BOX_OUTLINE_BLANK
                due_s = f"  (до {due})" if due else ""
                controls.append(
                    ft.Row(
                        [
                            ft.IconButton(mark, icon_color=Theme.ACCENT, icon_size=18,
                                          on_click=lambda ev, tid=tid: (todo_toggle(tid), refresh())),
                            ft.Text(f"{text}{due_s}", size=12, color=Theme.TEXT, expand=True,
                                    style=ft.TextStyle(decoration=ft.TextDecoration.LINE_THROUGH) if done else None),
                            ft.IconButton(ft.Icons.DELETE_OUTLINE, icon_color=Theme.DANGER, icon_size=18,
                                          on_click=lambda ev, tid=tid: (todo_delete(tid), refresh())),
                        ]
                    )
                )
            list_col.controls = controls or [ft.Text("Задач пока нет.", size=12, color=Theme.TEXT_DIM)]
            page.update()

        def add(ev):
            if not text_f.value:
                return
            todo_add(text_f.value, due_f.value or None)
            text_f.value = ""
            due_f.value = ""
            console.log("[Планировщик] задача добавлена", "ok")
            refresh()

        dlg = ft.AlertDialog(
            modal=True,
            bgcolor=Theme.SURFACE,
            title=ft.Text("📋 Планировщик задач", color=Theme.TEXT),
            content=ft.Column(
                [list_col, ft.Row([text_f, due_f], spacing=8), neon_button("Добавить", on_click=add, expand=True)],
                width=340, tight=True, spacing=10,
            ),
            actions=[ft.TextButton("Закрыть", on_click=lambda ev: (setattr(dlg, "open", False), page.update()))],
        )
        page.overlay.append(dlg)
        dlg.open = True
        refresh()

    return ft.Column(
        [
            card(
                section_title("ФИШКИ", ft.Icons.BOLT),
                ft.Row(
                    [
                        neon_button("Quick Notes", icon=ft.Icons.NOTE_ALT, on_click=open_notes, expand=True),
                        neon_button("Focus Timer", icon=ft.Icons.TIMER, on_click=open_timer, expand=True),
                    ],
                    spacing=10,
                ),
                neon_button("Task Planner", icon=ft.Icons.CHECKLIST, on_click=open_planner, expand=True),
            ),
            card(
                section_title("ГЕНЕРАТОР ПАРОЛЕЙ", ft.Icons.KEY),
                ft.Row([pwd_len, neon_button("Сгенерировать", on_click=on_password, expand=True)], spacing=10),
            ),
            card(
                section_title("BASE64", ft.Icons.CODE),
                b64_input,
                ft.Row(
                    [
                        neon_button("Encode →", on_click=on_b64_encode, expand=True),
                        neon_button("← Decode", on_click=on_b64_decode, expand=True),
                    ],
                    spacing=10,
                ),
            ),
            card(
                section_title("RANDOM", ft.Icons.CASINO),
                ft.Row(
                    [
                        neon_button("Монетка", on_click=on_coin, expand=True),
                        neon_button("Кубик", on_click=on_dice, expand=True),
                    ],
                    spacing=10,
                ),
                ft.Row([rnd_a, rnd_b, neon_button("Диапазон", on_click=on_range, expand=True)], spacing=10),
            ),
            card(
                section_title("ВАЛЮТЫ", ft.Icons.CURRENCY_EXCHANGE),
                ft.Row([cur_amount, cur_from, cur_to], spacing=10),
                neon_button("Конвертировать", on_click=lambda e: run_async(page, on_currency, e), expand=True),
            ),
            card(
                section_title("QR-КОД", ft.Icons.QR_CODE_2),
                qr_input,
                neon_button("Сгенерировать QR", on_click=lambda e: run_async(page, on_qr, e), expand=True),
                qr_image,
            ),
            card(
                section_title("ТРАНСЛИТЕРАЦИЯ", ft.Icons.TRANSLATE),
                tr_input,
                neon_button("Перевести", on_click=on_translit, expand=True),
            ),
            card(
                section_title("IP INFO", ft.Icons.WIFI_FIND),
                ip_input,
                neon_button("Проверить", on_click=lambda e: run_async(page, on_ip_info, e), expand=True),
            ),
            section_title("КОНСОЛЬ ВЫВОДА", ft.Icons.TERMINAL),
            console_widget,
        ],
        spacing=16,
        scroll=ft.ScrollMode.AUTO,
    )


# ==================== ЭКРАН 4: МЕССЕНДЖЕР (Telegram Bridge) ====================
def build_messenger_screen(page: ft.Page) -> ft.Column:
    cfg = tg_load_config()
    state = {"client": None, "dialogs": [], "current_entity": None, "current_name": None,
              "phone": None, "phone_code_hash": None}

    api_id_field = _field("api_id", value=str(cfg.get("api_id", "")))
    api_hash_field = _field("api_hash", value=cfg.get("api_hash", ""))
    status_text = ft.Text("Не подключено", size=12, color=Theme.TEXT_DIM)

    phone_field = _field("Номер телефона (+7...)")
    code_field = _field("Код из Telegram", width=140)
    twofa_field = _field("Пароль 2FA (если есть)", width=200)
    twofa_field.password = True

    dialogs_list = ft.ListView(height=140, spacing=4)
    chat_title = ft.Text("Чат не выбран", size=13, weight=ft.FontWeight.BOLD, color=Theme.TEXT_DIM)
    chat_messages = ft.ListView(height=220, spacing=6, auto_scroll=True)
    chat_input = _field("Сообщение...")

    async def refresh_dialogs():
        dialogs = await state["client"].get_dialogs(limit=20)
        state["dialogs"] = dialogs
        dialogs_list.controls = [
            ft.TextButton(d.name or "Без названия", on_click=lambda e, i=i: run_async(page, select_dialog, e, i))
            for i, d in enumerate(dialogs)
        ] or [ft.Text("Диалогов нет.", size=12, color=Theme.TEXT_DIM)]
        page.update()

    def on_incoming(event):
        async def handler(ev):
            try:
                current = state["current_entity"]
                if current is not None and ev.chat_id == getattr(current, "id", None):
                    sender = await ev.get_sender()
                    name = getattr(sender, "first_name", None) or getattr(sender, "title", None) or "Telegram"
                    chat_messages.controls.append(
                        ft.Text(f"{name}: {ev.raw_text or '(без текста)'}", size=12, color=Theme.TEXT)
                    )
                    page.update()
                else:
                    console.log(f"[TG] новое сообщение в другом чате", "info")
            except Exception:
                pass
        return handler

    async def do_connect(e):
        if not need_lib(page, "telethon", HAS_TELETHON):
            return
        try:
            api_id = int(api_id_field.value)
            api_hash = api_hash_field.value.strip()
        except ValueError:
            status_text.value = "api_id должен быть числом"
            status_text.color = Theme.DANGER
            page.update()
            return
        tg_save_config({"api_id": api_id, "api_hash": api_hash})
        status_text.value = "Подключение..."
        status_text.color = Theme.WARNING
        page.update()
        try:
            client = TelegramClient(TG_SESSION_PATH, api_id, api_hash)
            await client.connect()
            state["client"] = client
            client.add_event_handler(on_incoming(None), events.NewMessage())
            if await client.is_user_authorized():
                status_text.value = "Авторизовано ✓"
                status_text.color = Theme.SUCCESS
                await refresh_dialogs()
            else:
                status_text.value = "Нужна авторизация — введите телефон и получите код"
                status_text.color = Theme.WARNING
        except Exception as ex:
            status_text.value = f"Ошибка: {ex}"
            status_text.color = Theme.DANGER
        page.update()

    async def do_send_code(e):
        c = state["client"]
        if not c or not phone_field.value:
            return
        try:
            res = await c.send_code_request(phone_field.value.strip())
            state["phone"] = phone_field.value.strip()
            state["phone_code_hash"] = res.phone_code_hash
            status_text.value = "Код отправлен в Telegram — введите его ниже"
            status_text.color = Theme.WARNING
            console.log("[TG] код запрошен", "ok")
        except Exception as ex:
            status_text.value = f"Ошибка: {ex}"
            status_text.color = Theme.DANGER
        page.update()

    async def do_sign_in(e):
        c = state["client"]
        if not c or not code_field.value:
            return
        try:
            await c.sign_in(phone=state["phone"], code=code_field.value.strip(),
                             phone_code_hash=state["phone_code_hash"])
            status_text.value = "Авторизовано ✓"
            status_text.color = Theme.SUCCESS
            await refresh_dialogs()
        except SessionPasswordNeededError:
            status_text.value = "Нужен пароль 2FA — введите его и нажмите ещё раз"
            status_text.color = Theme.WARNING
        except Exception as ex:
            status_text.value = f"Ошибка: {ex}"
            status_text.color = Theme.DANGER
        page.update()

    async def do_sign_in_2fa(e):
        c = state["client"]
        if not c or not twofa_field.value:
            return
        try:
            await c.sign_in(password=twofa_field.value)
            status_text.value = "Авторизовано ✓"
            status_text.color = Theme.SUCCESS
            await refresh_dialogs()
        except Exception as ex:
            status_text.value = f"Ошибка: {ex}"
            status_text.color = Theme.DANGER
        page.update()

    async def select_dialog(e, index: int):
        d = state["dialogs"][index]
        state["current_entity"] = d.entity
        state["current_name"] = d.name or "Без названия"
        chat_title.value = f"📨 {state['current_name']}"
        chat_title.color = Theme.ACCENT
        try:
            msgs = await state["client"].get_messages(d.entity, limit=30)
            chat_messages.controls = [
                ft.Text(f"{(m.sender.first_name if m.sender and getattr(m.sender,'first_name',None) else 'TG')}: {m.text or '(медиа)'}",
                        size=12, color=Theme.TEXT)
                for m in reversed(msgs) if m
            ]
        except Exception as ex:
            console.log(f"[TG] ошибка загрузки сообщений: {ex}", "err")
        page.update()

    async def send_tg_message(e):
        c = state["client"]
        if not c or not state["current_entity"] or not chat_input.value:
            return
        text = chat_input.value
        chat_input.value = ""
        try:
            await c.send_message(state["current_entity"], text)
            chat_messages.controls.append(ft.Text(f"Вы: {text}", size=12, color=Theme.ACCENT))
        except Exception as ex:
            console.log(f"[TG] не отправлено: {ex}", "err")
        page.update()

    return ft.Column(
        [
            card(
                section_title("TELEGRAM BRIDGE", ft.Icons.SEND),
                ft.Text("api_id/api_hash — бесплатно на my.telegram.org → API development tools.",
                        size=11, color=Theme.TEXT_DIM),
                ft.Row([api_id_field, api_hash_field], spacing=8),
                neon_button("Подключиться", on_click=lambda e: run_async(page, do_connect, e), expand=True),
                status_text,
                ft.Divider(color=Theme.BORDER),
                ft.Row([phone_field, neon_button("Код", on_click=lambda e: run_async(page, do_send_code, e))],
                       spacing=8),
                ft.Row([code_field, neon_button("Войти", on_click=lambda e: run_async(page, do_sign_in, e))],
                       spacing=8),
                ft.Row([twofa_field, neon_button("2FA", on_click=lambda e: run_async(page, do_sign_in_2fa, e))],
                       spacing=8),
            ),
            card(
                section_title("ДИАЛОГИ", ft.Icons.FORUM),
                dialogs_list,
            ),
            card(
                chat_title,
                chat_messages,
                ft.Row([chat_input, ft.IconButton(ft.Icons.SEND, icon_color=Theme.ACCENT,
                                                   on_click=lambda e: run_async(page, send_tg_message, e))]),
            ),
        ],
        spacing=16,
        scroll=ft.ScrollMode.AUTO,
    )


# ==================== ЭКРАН 5: НАСТРОЙКИ & ВЛАДЕЛЕЦ ====================
def build_settings_screen(page: ft.Page) -> ft.Column:
    nick_field = ft.TextField(
        label="Ник (Config Identity)",
        value=APP_SETTINGS.get("nick", "Anonymous"),
        bgcolor=Theme.SURFACE_ALT,
        border_color=Theme.BORDER,
        color=Theme.TEXT,
    )

    def on_nick_change(e):
        APP_SETTINGS["nick"] = nick_field.value.strip() or "Anonymous"
        app_settings_save(APP_SETTINGS)
        console.log(f"[SETTINGS] ник по умолчанию сохранён: {APP_SETTINGS['nick']}", "ok")

    nick_field.on_blur = on_nick_change
    nick_field.on_submit = on_nick_change

    def on_logs_toggle(e):
        APP_SETTINGS["logs_enabled"] = e.control.value
        app_settings_save(APP_SETTINGS)
        # Печатаем это сообщение напрямую в list_view, минуя гейт в console.log,
        # чтобы пользователь всегда видел подтверждение своего действия.
        console.log(f"[SETTINGS] логи в интерфейсе {'включены' if e.control.value else 'выключены'}", "accent")

    def on_notif_toggle(e):
        APP_SETTINGS["notifications_enabled"] = e.control.value
        app_settings_save(APP_SETTINGS)
        console.log(f"[SETTINGS] уведомления {'включены' if e.control.value else 'выключены'}", "accent")
        if e.control.value:
            notify(page, "Уведомления включены", "ok")

    def check_updates(e):
        console.log("[UPDATE] проверка обновлений...", "accent")
        notify(page, "Функция проверки обновлений ещё не подключена к реальному источнику версий", "warn")
        console.log("[UPDATE] нет настроенного источника версий (репозитория/URL) — добавьте его в конфиг, чтобы проверка стала реальной", "warn")

    def wipe_confirm(e):
        def do_wipe(e2):
            dlg.open = False
            page.update()
            removed = []
            errors = []
            targets = [
                NOTES_FILE, TODO_DB_FILE, TG_CONFIG_FILE, TG_SESSION_PATH + ".session",
                P2P_DB_FILE, DEVICE_KEY_FILE, DEVICE_ID_FILE, APP_SETTINGS_FILE,
            ]
            for path in targets:
                try:
                    if os.path.exists(path):
                        os.remove(path)
                        removed.append(os.path.basename(path))
                except Exception as ex:
                    errors.append(f"{os.path.basename(path)}: {ex}")
            if os.path.isdir(XRAY_DIR):
                try:
                    import shutil
                    shutil.rmtree(XRAY_DIR)
                    removed.append("xray/")
                except Exception as ex:
                    errors.append(f"xray/: {ex}")

            console.log(f"[WIPE] удалено файлов: {len(removed)} ({', '.join(removed) if removed else '—'})", "err")
            if errors:
                console.log(f"[WIPE] ошибки: {'; '.join(errors)}", "err")

            # Сбрасываем настройки в памяти к дефолтным, т.к. файл настроек тоже удалён
            APP_SETTINGS.clear()
            APP_SETTINGS.update(dict(_DEFAULT_APP_SETTINGS))
            nick_field.value = APP_SETTINGS["nick"]
            page.update()
            notify(page, "Все локальные данные удалены", "err")

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Подтверждение", color=Theme.DANGER),
            content=ft.Text(
                "Удалить ВСЕ локальные данные (заметки, задачи, P2P-чаты, Telegram-сессию, "
                "настройки, VPN-конфиг)? Это необратимо."
            ),
            actions=[
                ft.TextButton("Отмена", on_click=lambda e2: (setattr(dlg, "open", False), page.update())),
                ft.TextButton("Удалить", style=ft.ButtonStyle(color=Theme.DANGER), on_click=do_wipe),
            ],
        )
        page.overlay.append(dlg)
        dlg.open = True
        page.update()

    def owner_panel_open(e):
        if not OWNER_STATE["is_owner"]:
            notify(page, "Сначала зарегистрируйтесь как владелец на своём сервере (см. подсказку выше)", "warn")
            return

        target_field = ft.TextField(label="Ник пользователя", bgcolor=Theme.SURFACE_ALT,
                                     border_color=Theme.BORDER, color=Theme.TEXT)
        pw_field = ft.TextField(label="Ваш пароль владельца (для подтверждения)", password=True,
                                 can_reveal_password=True, bgcolor=Theme.SURFACE_ALT,
                                 border_color=Theme.BORDER, color=Theme.TEXT)
        result_text = ft.Text("", size=12)

        async def run_admin(action: str, **extra):
            if not pw_field.value:
                result_text.value = "Введите пароль владельца"
                result_text.color = Theme.DANGER
                page.update()
                return
            c = None
            try:
                c = KisekiClient(lambda d: None)
                await c.connect(OWNER_STATE["server"])
                login_res = await c.request("login", username=OWNER_STATE["username"], password=pw_field.value)
                if not login_res.get("ok"):
                    result_text.value = f"Ошибка входа: {login_res.get('error', '?')}"
                    result_text.color = Theme.DANGER
                    page.update()
                    return
                res = await c.request(action, **extra)
                result_text.value = "Готово ✓" if res.get("ok") else res.get("error", "Ошибка")
                result_text.color = Theme.SUCCESS if res.get("ok") else Theme.DANGER
            except Exception as ex:
                result_text.value = f"Ошибка соединения: {ex}"
                result_text.color = Theme.DANGER
            finally:
                if c:
                    await c.close()
            page.update()

        dlg2 = ft.AlertDialog(
            modal=True,
            title=ft.Text("👑 Панель владельца", color=Theme.ACCENT),
            content=ft.Column(
                [
                    ft.Text(f"Сервер: {OWNER_STATE['server']} · {OWNER_STATE['username']}",
                            size=11, color=Theme.TEXT_DIM),
                    pw_field,
                    ft.Divider(color=Theme.BORDER),
                    target_field,
                    ft.Row([
                        neon_button("Глобальный бан", danger=True,
                                    on_click=lambda e2: run_async(page, run_admin, "global_ban",
                                                                   target=target_field.value.strip())),
                        neon_button("В whitelist", on_click=lambda e2: run_async(
                            page, run_admin, "whitelist_add", username=target_field.value.strip())),
                    ], wrap=True, spacing=6),
                    ft.Row([
                        neon_button("Whitelist ON", on_click=lambda e2: run_async(
                            page, run_admin, "toggle_whitelist", enabled=True)),
                        neon_button("Whitelist OFF", on_click=lambda e2: run_async(
                            page, run_admin, "toggle_whitelist", enabled=False)),
                    ], wrap=True, spacing=6),
                    result_text,
                ],
                tight=True, spacing=10, width=320,
            ),
            actions=[ft.TextButton("Закрыть", on_click=lambda e2: (setattr(dlg2, "open", False), page.update()))],
        )
        page.overlay.append(dlg2)
        dlg2.open = True
        page.update()

    return ft.Column(
        [
            card(

                section_title("ПРОФИЛЬ", ft.Icons.PERSON),
                nick_field,
                ft.Text("Этот ник подставляется по умолчанию в P2P-чате.", size=11, color=Theme.TEXT_DIM),
            ),
            card(
                section_title("ПАРАМЕТРЫ", ft.Icons.TUNE),
                ft.Row(
                    [ft.Text("Логи", color=Theme.TEXT),
                     ft.Switch(value=APP_SETTINGS.get("logs_enabled", True), active_color=Theme.ACCENT, on_change=on_logs_toggle)],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                ft.Row(
                    [ft.Text("Уведомления", color=Theme.TEXT),
                     ft.Switch(value=APP_SETTINGS.get("notifications_enabled", True), active_color=Theme.ACCENT, on_change=on_notif_toggle)],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                neon_button("Проверить обновления", icon=ft.Icons.SYSTEM_UPDATE, expand=True, on_click=check_updates),
            ),
            card(
                section_title("ВЛАДЕЛЕЦ", ft.Icons.ADMIN_PANEL_SETTINGS),
                ft.Text(
                    f"👑 Вы владелец сервера {OWNER_STATE['server']}" if OWNER_STATE["is_owner"]
                    else "Статус: не владелец. Чтобы стать владельцем — запустите свой сервер "
                         "(python3 kiss.py --server) и зарегистрируйтесь на нём первым в экране «ИИ & Группы».",
                    size=11, color=Theme.SUCCESS if OWNER_STATE["is_owner"] else Theme.TEXT_DIM,
                ),
                neon_button("Панель владельца", icon=ft.Icons.SHIELD, expand=True, on_click=owner_panel_open),
            ),
            card(
                section_title("ОПАСНАЯ ЗОНА", ft.Icons.WARNING_AMBER),
                neon_button("WIPE ALL DATA", icon=ft.Icons.DELETE_FOREVER, danger=True, expand=True, on_click=wipe_confirm),
            ),
        ],
        spacing=16,
        scroll=ft.ScrollMode.AUTO,
    )


# ==================== ГЛАВНОЕ ПРИЛОЖЕНИЕ ====================
def main(page: ft.Page):
    page.title = "KISEKI"
    page.bgcolor = Theme.BG
    page.theme_mode = ft.ThemeMode.DARK
    page.padding = 0
    page.fonts = {}
    page.window.width = 420
    page.window.height = 860

    body = ft.Container(expand=True, padding=16)

    screens = {
        0: lambda: build_home_screen(page),
        1: lambda: build_ai_groups_screen(page),
        2: lambda: build_tools_screen(page),
        3: lambda: build_messenger_screen(page),
        4: lambda: build_settings_screen(page),
    }

    titles = {
        0: "ГЛАВНАЯ & P2P ЧАТ",
        1: "ИИ & ГРУППЫ",
        2: "ФИШКИ & ИНСТРУМЕНТЫ",
        3: "МЕССЕНДЖЕР",
        4: "НАСТРОЙКИ & ВЛАДЕЛЕЦ",
    }

    app_bar = ft.Container(
        content=ft.Row(
            [
                ft.Text("K", size=20, weight=ft.FontWeight.BOLD, color=Theme.ACCENT),
                ft.Text("ISEKI", size=20, weight=ft.FontWeight.BOLD, color=Theme.TEXT),
                ft.Container(expand=True),
                ft.Text(titles[0], size=12, color=Theme.TEXT_DIM, key="app_bar_title"),
            ],
            alignment=ft.MainAxisAlignment.START,
        ),
        bgcolor=Theme.SURFACE,
        padding=ft.padding.symmetric(horizontal=18, vertical=16),
        border=ft.border.only(bottom=ft.BorderSide(1, Theme.BORDER)),
    )

    def switch_screen(index: int):
        body.content = screens[index]()
        app_bar.content.controls[-1].value = titles[index]
        page.update()

    nav = ft.NavigationBar(
        selected_index=0,
        bgcolor=Theme.SURFACE,
        indicator_color=Theme.ACCENT_SOFT,
        destinations=[
            ft.NavigationBarDestination(icon=ft.Icons.HOME_OUTLINED, selected_icon=ft.Icons.HOME, label="Главная"),
            ft.NavigationBarDestination(icon=ft.Icons.SMART_TOY_OUTLINED, selected_icon=ft.Icons.SMART_TOY, label="ИИ/Группы"),
            ft.NavigationBarDestination(icon=ft.Icons.BOLT_OUTLINED, selected_icon=ft.Icons.BOLT, label="Фишки"),
            ft.NavigationBarDestination(icon=ft.Icons.CHAT_OUTLINED, selected_icon=ft.Icons.CHAT, label="Мессенджер"),
            ft.NavigationBarDestination(icon=ft.Icons.SETTINGS_OUTLINED, selected_icon=ft.Icons.SETTINGS, label="Настройки"),
        ],
        on_change=lambda e: switch_screen(e.control.selected_index),
    )

    page.add(
        ft.Column(
            [
                app_bar,
                body,
            ],
            spacing=0,
            expand=True,
        )
    )
    page.navigation_bar = nav

    switch_screen(0)
    console.log("KISEKI запущен. Каркас готов, модули подключаются по частям.", "accent")


if __name__ == "__main__":
    ft.app(target=main)
