import os
import sys
import socket
import threading
import time
import base64
import random
import string
import platform
import urllib.parse
import hashlib
import ast
import shutil
import datetime
import subprocess
import re

import asyncio
import json
import queue
import sqlite3
import secrets

try:
    import requests
    from colorama import Fore, Back, Style, init
    import paho.mqtt.client as mqtt
    from cryptography.fernet import Fernet, InvalidToken
except ImportError:
    print("[!] Установите зависимости: pip install requests colorama paho-mqtt cryptography")
    sys.exit()

try:
    import websockets
    HAS_WEBSOCKETS = True
except ImportError:
    HAS_WEBSOCKETS = False

# Telegram Bridge (см. класс TelegramBridge ниже) — необязательная зависимость,
# ставится через pip install telethon. Без неё всё остальное приложение
# работает как обычно, просто пункт меню "Telegram Bridge" предложит установку.
try:
    from telethon import TelegramClient, events
    from telethon.errors import SessionPasswordNeededError
    HAS_TELETHON = True
except ImportError:
    HAS_TELETHON = False

# SOCKS5/Tor-прокси для Telegram Bridge (обход блокировок) — тоже опционально,
# ставится через pip install pysocks.
try:
    import socks
    HAS_SOCKS = True
except ImportError:
    HAS_SOCKS = False

# Генератор QR-кодов (утилита) — опционально, pip install qrcode[pil]
try:
    import qrcode
    HAS_QRCODE = True
except ImportError:
    HAS_QRCODE = False

init(autoreset=True)

# ==================== ВЕРСИЯ И ФАЙЛЫ БЕЗОПАСНОСТИ/ОБНОВЛЕНИЙ ====================
__version__ = "1.4.0"

# ЗАМЕНИ на свой репозиторий — иначе автообновление просто не будет ничего делать.
UPDATE_CHECK_URL = "https://raw.githubusercontent.com/USERNAME/REPO/main/kiss.py"
UPDATE_CHECK_INTERVAL_SEC = 24 * 3600  # раз в сутки — авто-проверка при старте
NO_AUTO_UPDATE_FILE = ".no_auto_update"
LAST_UPDATE_CHECK_FILE = ".kiseki_last_update_check"

MASTER_PASS_FILE = ".kiseki_pass"
TODO_DB_FILE = "kiseki_todo.db"

# Ключ Fernet, производный от мастер-пароля — создаётся один раз за сеанс,
# после успешной проверки пароля в master_password_gate(). Используется для
# шифрования новых чувствительных локальных данных (задачи планировщика,
# сохранённые секреты Telegram-моста и т.п.). None, пока пароль не введён.
MASTER_KEY = None

# Файлы, которые трогает /wipe — ТОЛЬКО пользовательские данные.
# Файл самой программы (kiss.py) сюда не входит и /wipe его не удаляет.
WIPE_FILES = [
    MASTER_PASS_FILE,
    "kiseki_chat.log",
    "kiseki_notes.enc",
    "kiseki_tg_config.json",
    "kiseki_tg.session",
    TODO_DB_FILE,
    LAST_UPDATE_CHECK_FILE,
]

# ==================== ОФОРМЛЕНИЕ (акцентная палитра интерьера) ====================
# Логотип KISEKI и названия разделов не трогаем — меняем только "интерьер":
# рамки, разделители, приглашения ввода. True-color ANSI, работает в Termux/большинстве терминалов.
class C:
    ACCENT = "\033[38;2;204;120;92m"        # тёплая терракота — акцент интерфейса
    ACCENT_BRIGHT = "\033[38;2;231;158;128m"
    MUTED = "\033[38;2;140;130;122m"        # приглушённый тёплый серый для подписей
    OK = "\033[38;2;140;198;150m"           # мягкий зелёный для успеха
    RESET = Style.RESET_ALL


USER_NICKNAME = "Anonymous"
CHAT_PORT = 9090
LOG_CHAT = False
LOG_FILE = "kiseki_chat.log"
NOTIFY_ON_MESSAGE = True  # вибрация + уведомление при входящем сообщении (нужен Termux:API)

# Публичный MQTT-брокер для глобального чата (не требует своего сервера)
MQTT_BROKER = "broker.hivemq.com"
MQTT_PORT = 1883

# Бесплатный текстовый ИИ-API без ключей и регистрации
AI_URL = "https://text.pollinations.ai/"
AI_MODEL_FAST = "openai-fast"   # ultra-fast модель — для живого чата и ботов в группах
AI_TIMEOUT_FAST = 20

# Одна переиспользуемая сессия на всё приложение — keep-alive соединение
# к ИИ-API работает заметно быстрее, чем новый TCP+TLS хендшейк на каждый запрос.
_AI_SESSION = requests.Session()

# Собственный сервер kiseki (группы / админка / каналы) — см. kiseki_server.py.
# Хозяин тулки поднимает сервер сам (VPS или локально) и прописывает адрес тут,
# либо вводит его при подключении.
SERVER_HOST_DEFAULT = "127.0.0.1"
SERVER_PORT_DEFAULT = 8765

# Глобальная сессия подключения к серверу (заполняется при логине/регистрации)
SESSION = {
    "client": None,      # объект KisekiServerClient
    "username": None,
    "is_owner": False,
    "caste": None,       # 'novice' / 'trusted' / 'elder' / 'owner' — для приглашённых пользователей
}

# Живой экземпляр TelegramBridge (создаётся при первом входе в меню Telegram
# Bridge и живёт до выхода из программы — так сессия и список чатов не
# пересоздаются каждый раз при заходе в меню).
TELEGRAM_BRIDGE = None


def clear_screen():
    os.system('cls' if os.name == 'nt' else 'clear')


def print_logo():
    clear_screen()
    print(f"{Fore.MAGENTA}  _  __ _____  _____ ______ _  __ _____ ")
    print(f"{Fore.MAGENTA} | |/ /|_   _|/ ____|  ____| |/ /|_   _|")
    print(f"{Fore.LIGHTMAGENTA_EX} | ' /   | | | (___ | |__  | ' /   | |  ")
    print(f"{Fore.LIGHTMAGENTA_EX} |  <    | |  \\___ \\|  __| |  <    | |  ")
    print(f"{Fore.BLUE} | . \\  _| |_ ____) | |____| . \\  _| |_ ")
    print(f"{Fore.BLUE} |_|\\_\\|_____|_____/|______|_|\\_\\|_____|")
    status = f"● ACTIVE  │  {USER_NICKNAME.ljust(12)} │  PORT {CHAT_PORT}"
    width = max(44, len(status) + 2)
    print(f"{C.ACCENT} ┌{'─' * width}┐")
    print(f"{C.ACCENT} │ {C.OK}{status.ljust(width - 1)}{C.ACCENT}│")
    print(f"{C.ACCENT} └{'─' * width}┘")


def log_message(text):
    if LOG_CHAT:
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except Exception:
            pass


def pause():
    input(f"\n {Fore.CYAN}Нажмите Enter для продолжения...")


def timestamp():
    return time.strftime("%H:%M")


# ==================== ЛЁГКИЙ MARKDOWN В СООБЩЕНИЯХ ====================
# Простая поддержка **жирного**, *курсива* и `кода` без тяжёлой зависимости —
# рендерится ANSI-стилями через уже используемый в проекте colorama.
_MD_CODE = re.compile(r'`([^`]+?)`')
_MD_BOLD = re.compile(r'\*\*(.+?)\*\*')
_MD_ITALIC = re.compile(r'(?<!\*)\*([^*\n]+?)\*(?!\*)')


def render_markdown(text):
    text = _MD_CODE.sub(lambda m: f"{Fore.YELLOW}{m.group(1)}{Fore.WHITE}", text)
    text = _MD_BOLD.sub(lambda m: f"{Style.BRIGHT}{m.group(1)}{Style.NORMAL}{Fore.WHITE}", text)
    text = _MD_ITALIC.sub(lambda m: f"{Style.DIM}{m.group(1)}{Style.NORMAL}{Fore.WHITE}", text)
    return text


def bubble_out(name, text):
    """Пузырь для своего сообщения — зелёный, стрелка вправо."""
    return f"{Fore.LIGHTBLACK_EX}[{timestamp()}] {Fore.GREEN}➜ {name}{Fore.LIGHTBLACK_EX}: {Fore.WHITE}{render_markdown(text)}"


def bubble_in(name, text):
    """Пузырь для входящего сообщения — циан, стрелка влево."""
    return f"{Fore.LIGHTBLACK_EX}[{timestamp()}] {Fore.CYAN}⬅ {name}{Fore.LIGHTBLACK_EX}: {Fore.WHITE}{render_markdown(text)}"


def chat_header(title, subtitle=""):
    width = 52
    print(f"{C.ACCENT}╔{'═' * width}╗")
    print(f"{C.ACCENT}║ {Fore.WHITE}{Style.BRIGHT}{title.ljust(width - 1)}{C.ACCENT}║")
    if subtitle:
        print(f"{C.ACCENT}║ {C.MUTED}{subtitle.ljust(width - 1)}{C.ACCENT}║")
    print(f"{C.ACCENT}╚{'═' * width}╝")


def spinner_wait(event, label="Подключение"):
    """Показывает крутящийся спиннер, пока event не установлен (максимум ~10 сек)."""
    frames = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
    i = 0
    start = time.time()
    while not event.is_set() and time.time() - start < 10:
        frame = frames[i % len(frames)]
        sys.stdout.write(f"\r {Fore.MAGENTA}{frame} {Fore.LIGHTBLACK_EX}{label}...   ")
        sys.stdout.flush()
        time.sleep(0.08)
        i += 1
    sys.stdout.write("\r" + " " * 40 + "\r")
    sys.stdout.flush()


def notify_message(sender, text):
    """Вибрация + системное уведомление на новое сообщение.
    Работает только если установлен пакет termux-api (pkg install termux-api)
    и приложение Termux:API из F-Droid/Google Play. Если их нет — просто
    молча ничего не делает, чат при этом работает как обычно."""
    if not NOTIFY_ON_MESSAGE:
        return
    try:
        subprocess.run(
            ["termux-vibrate", "-d", "250"],
            timeout=2, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    except Exception:
        pass
    try:
        preview = text if len(text) <= 100 else text[:97] + "..."
        subprocess.run(
            ["termux-notification",
             "--title", f"kiseki • {sender}",
             "--content", preview],
            timeout=2, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    except Exception:
        pass


def derive_key(passphrase):
    """Превращает пароль в ключ шифрования Fernet (32 байта, base64)."""
    digest = hashlib.sha256(passphrase.encode('utf-8')).digest()
    return base64.urlsafe_b64encode(digest)


# ==================== БЕЗОПАСНОСТЬ: МАСТЕР-ПАРОЛЬ И /wipe ====================

def _hash_password(pw):
    return hashlib.sha256(pw.encode('utf-8')).hexdigest()


def master_password_gate():
    """Первая стена, ещё до входа в чат-сервер. При первом запуске создаёт
    мастер-пароль (хеш SHA-256, сам пароль нигде не хранится в открытом виде).
    При следующих запусках требует его ввести — 3 попытки, иначе выход.
    После успешной проверки создаёт MASTER_KEY (Fernet), которым позже
    шифруются чувствительные локальные данные (задачи, секреты и т.д.)."""
    global MASTER_KEY

    if not os.path.exists(MASTER_PASS_FILE):
        print_logo()
        chat_header("🔒 СОЗДАНИЕ МАСТЕР-ПАРОЛЯ", "Будет запрашиваться при каждом запуске kiseki")
        while True:
            pw1 = input(f" {Fore.YELLOW}Придумайте мастер-пароль: {Fore.WHITE}").strip()
            if not pw1:
                print(f" {Fore.RED}[!] Пароль не может быть пустым.")
                continue
            pw2 = input(f" {Fore.YELLOW}Повторите пароль: {Fore.WHITE}").strip()
            if pw1 != pw2:
                print(f" {Fore.RED}[!] Пароли не совпадают, попробуйте ещё раз.")
                continue
            break
        try:
            with open(MASTER_PASS_FILE, "w", encoding="utf-8") as f:
                f.write(_hash_password(pw1))
            try:
                os.chmod(MASTER_PASS_FILE, 0o600)
            except Exception:
                pass
        except Exception as e:
            print(f" {Fore.RED}[!] Не удалось сохранить пароль: {e}")
        MASTER_KEY = Fernet(derive_key(pw1))
        print(f" {Fore.GREEN}[✓] Мастер-пароль создан.")
        pause()
        return

    try:
        with open(MASTER_PASS_FILE, "r", encoding="utf-8") as f:
            stored_hash = f.read().strip()
    except Exception:
        stored_hash = None

    print_logo()
    chat_header("🔒 KISEKI ЗАБЛОКИРОВАН", "Введите мастер-пароль")
    attempts = 3
    while attempts > 0:
        pw = input(f" {Fore.YELLOW}Мастер-пароль: {Fore.WHITE}").strip()
        if stored_hash and _hash_password(pw) == stored_hash:
            MASTER_KEY = Fernet(derive_key(pw))
            return
        attempts -= 1
        if attempts > 0:
            print(f" {Fore.RED}[!] Неверный пароль. Осталось попыток: {attempts}")
    print(f" {Fore.RED}[!] Слишком много неверных попыток. Выход.")
    clear_screen()
    sys.exit(1)


def wipe_all_data():
    """Команда /wipe: необратимо удаляет ВСЕ локальные пользовательские
    данные (мастер-пароль, заметки, лог чата, Telegram-сессию и её настройки,
    базу задач планировщика) и завершает программу. Файл самой программы
    (kiss.py) не трогает — это не переустановка, а очистка личных данных."""
    print_logo()
    chat_header("⚠️  ПОЛНОЕ УДАЛЕНИЕ ЛОКАЛЬНЫХ ДАННЫХ", "Необратимо. Программа завершится после удаления.")
    print(f" {Fore.YELLOW}Будут удалены: мастер-пароль, заметки, лог чата,")
    print(f" {Fore.YELLOW}Telegram-сессия и её настройки, база задач планировщика.\n")
    confirm = input(f" {Fore.RED}Введите СТЕРЕТЬ заглавными буквами для подтверждения: {Fore.WHITE}").strip()
    if confirm != "СТЕРЕТЬ":
        print(f" {Fore.YELLOW}[*] Отменено.")
        pause()
        return
    removed = 0
    for path in WIPE_FILES:
        try:
            if os.path.exists(path):
                os.remove(path)
                removed += 1
        except Exception:
            pass
    print(f" {Fore.GREEN}[✓] Удалено файлов: {removed}. Завершение работы...")
    time.sleep(1.5)
    clear_screen()
    sys.exit()


# ==================== АВТООБНОВЛЕНИЕ (self-update) ====================
# Обновляет ТОЛЬКО файл программы. Ни один файл с личными данными
# (MASTER_PASS_FILE, Telegram-сессия/конфиг, заметки, база задач, логи)
# не удаляется и не перезаписывается процессом обновления — поэтому после
# перезапуска не нужно заново создавать мастер-пароль или заново логиниться
# в Telegram. Придётся только заново войти в чат-сервер (SESSION), но это
# не изменилось бы и без обновления — сервер-логин в этом файле не кешируется
# на диск ни при каких обстоятельствах.

def _parse_version(vstr):
    try:
        return tuple(int(p) for p in vstr.strip().split("."))
    except Exception:
        return (0,)


def _extract_remote_version(source_code):
    m = re.search(r'__version__\s*=\s*[\'"]([\d.]+)[\'"]', source_code)
    return m.group(1) if m else None


def _touch_update_check_time():
    try:
        with open(LAST_UPDATE_CHECK_FILE, "w", encoding="utf-8") as f:
            f.write(str(time.time()))
    except Exception:
        pass


def apply_update(remote_code):
    """Бэкапит текущий файл программы (.bak), записывает новый код и
    перезапускает процесс через os.execv — без переустановки, без
    пересоздания пользовательских данных."""
    this_file = os.path.abspath(sys.argv[0])
    backup_path = this_file + ".bak"
    try:
        shutil.copy2(this_file, backup_path)
        with open(this_file, "w", encoding="utf-8") as f:
            f.write(remote_code)
        print(f" {Fore.GREEN}[✓] Обновлено. Резервная копия прошлой версии: {backup_path}")
        print(f" {Fore.CYAN}[*] Перезапуск (мастер-пароль и Telegram-сессия сохранятся)...")
        time.sleep(1.2)
        os.execv(sys.executable, [sys.executable, this_file] + sys.argv[1:])
    except Exception as e:
        print(f" {Fore.RED}[!] Обновление не удалось: {e}")
        print(f" {Fore.YELLOW}[*] Файл программы не изменён — можно продолжать работу как обычно.")
        pause()


def check_for_updates(silent=False):
    """Проверяет UPDATE_CHECK_URL на предмет новой версии. silent=True —
    тихий режим для автопроверки при старте (ничего не пишет, если версия
    уже последняя или ссылка ещё не настроена)."""
    if os.path.exists(NO_AUTO_UPDATE_FILE) and silent:
        return
    if "USERNAME/REPO" in UPDATE_CHECK_URL:
        if not silent:
            print(f" {Fore.YELLOW}[*] UPDATE_CHECK_URL ещё не настроен в коде — укажи свой репозиторий.")
            pause()
        return
    try:
        resp = _AI_SESSION.get(UPDATE_CHECK_URL, timeout=8)
        resp.raise_for_status()
        remote_code = resp.text
    except Exception as e:
        if not silent:
            print(f" {Fore.YELLOW}[*] Не удалось проверить обновления: {e}")
            pause()
        return

    remote_version = _extract_remote_version(remote_code)
    if not remote_version:
        if not silent:
            print(f" {Fore.YELLOW}[*] Не удалось определить версию по ссылке обновления.")
            pause()
        return

    if _parse_version(remote_version) <= _parse_version(__version__):
        if not silent:
            print(f" {Fore.GREEN}[✓] У вас последняя версия ({__version__}).")
            pause()
        return

    print_logo()
    chat_header("⬆️  ДОСТУПНО ОБНОВЛЕНИЕ", f"{__version__} → {remote_version}")
    print(f" {Fore.LIGHTBLACK_EX}Обновляется только файл программы.")
    print(f" {Fore.LIGHTBLACK_EX}Мастер-пароль, Telegram-сессия, заметки и задачи не тронутся.\n")
    c = input(f" {Fore.YELLOW}[?] Установить обновление сейчас? (y/n): {Fore.WHITE}").strip().lower()
    if c == "y":
        apply_update(remote_code)
    else:
        print(f" {Fore.YELLOW}[*] Обновление отложено — предложу снова при следующей авто-проверке.")
        pause()


def auto_check_updates_if_due():
    """Вызывается один раз при старте. Если с прошлой проверки прошло больше
    суток (UPDATE_CHECK_INTERVAL_SEC) — проверяет тихо, ничего не спрашивая,
    если обновлений нет. Если пользователь создал файл .no_auto_update —
    пропускает эту проверку полностью (можно всё равно проверить вручную
    из меню настроек)."""
    if os.path.exists(NO_AUTO_UPDATE_FILE):
        return
    last = 0.0
    if os.path.exists(LAST_UPDATE_CHECK_FILE):
        try:
            with open(LAST_UPDATE_CHECK_FILE, "r", encoding="utf-8") as f:
                last = float(f.read().strip() or 0)
        except Exception:
            last = 0.0
    if time.time() - last < UPDATE_CHECK_INTERVAL_SEC:
        return
    _touch_update_check_time()
    check_for_updates(silent=True)


def update_settings_menu():
    """Пункт меню настроек: проверить обновления вручную и включить/выключить
    автопроверку при запуске (создаёт/удаляет .no_auto_update)."""
    print_logo()
    chat_header("⬆️  ОБНОВЛЕНИЯ KISEKI", f"Текущая версия: {__version__}")
    auto_disabled = os.path.exists(NO_AUTO_UPDATE_FILE)
    print(f" 1. Проверить обновления сейчас")
    print(f" 2. {'Включить' if auto_disabled else 'Отключить'} автопроверку при запуске")
    print(f" 0. Назад\n")
    c = input(f"{C.ACCENT}{Style.BRIGHT} SELECT >> {Fore.WHITE}").strip()
    if c == "1":
        check_for_updates(silent=False)
    elif c == "2":
        try:
            if auto_disabled:
                os.remove(NO_AUTO_UPDATE_FILE)
                print(f" {Fore.GREEN}[✓] Автопроверка обновлений включена.")
            else:
                with open(NO_AUTO_UPDATE_FILE, "w", encoding="utf-8") as f:
                    f.write("1")
                print(f" {Fore.GREEN}[✓] Автопроверка обновлений отключена.")
        except Exception as e:
            print(f" {Fore.RED}[!] Ошибка: {e}")
        pause()


# ==================== ДОРАБОТКИ ПОД TERMUX ====================

def termux_wake_lock():
    """Не даёт Termux засыпать, пока kiseki работает (нужен termux-api).
    Если пакета нет — просто молча ничего не делает."""
    try:
        subprocess.run(
            ["termux-wake-lock"], timeout=3,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    except Exception:
        pass


def check_termux_environment():
    """Лёгкая ненавязчивая проверка окружения — предлагает поставить
    termux-api, если её ещё нет. Не блокирует запуск программы."""
    if "com.termux" not in os.environ.get("PREFIX", ""):
        return  # не Termux (обычный Linux/десктоп) — эта проверка не нужна
    missing = [t for t in ("termux-notification", "termux-vibrate", "termux-wake-lock") if shutil.which(t) is None]
    if missing:
        print(f" {Fore.YELLOW}[*] Для уведомлений/вибрации/автозапуска поставь: pkg install termux-api termux-services")
        time.sleep(1.5)


def rotate_log_if_large(limit_mb=10):
    """Если kiseki_chat.log вырос больше limit_mb — переносит в архив
    с меткой времени, чтобы лог не разрастался бесконечно."""
    try:
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > limit_mb * 1024 * 1024:
            archive = f"{LOG_FILE}.{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}.old"
            shutil.move(LOG_FILE, archive)
            print(f" {Fore.YELLOW}[*] Лог чата превысил {limit_mb} МБ, перемещён в {archive}")
            time.sleep(1)
    except Exception:
        pass


# ==================== КЛИЕНТ СОБСТВЕННОГО СЕРВЕРА (ГРУППЫ/АДМИНКА/КАНАЛЫ) ====================

class KisekiServerClient:
    """Обёртка вокруг websockets: держит соединение в фоновом потоке со своим
    asyncio-event loop'ом (по аналогии с paho-mqtt loop_start в этом же файле),
    а наружу отдаёт простой синхронный API: request() и события чата."""

    def __init__(self, uri):
        self.uri = uri
        self.ws = None
        self.loop = None
        self.thread = None
        self.connected = threading.Event()
        self.stopped = threading.Event()
        self.resp_queue = queue.Queue()
        self.event_queue = queue.Queue()
        self._req_id = 0
        self._lock = threading.Lock()

    def start(self):
        self.thread = threading.Thread(target=self._run_loop, daemon=True)
        self.thread.start()
        self.connected.wait(timeout=6)
        return self.connected.is_set()

    def _run_loop(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._main())
        except Exception:
            pass

    async def _main(self):
        try:
            async with websockets.connect(self.uri, ping_interval=20, ping_timeout=20) as ws:
                self.ws = ws
                self.connected.set()
                async for raw in ws:
                    try:
                        data = json.loads(raw)
                    except Exception:
                        continue
                    if data.get("type") == "response":
                        self.resp_queue.put(data)
                    else:
                        self.event_queue.put(data)
        except Exception as e:
            self.event_queue.put({"type": "system", "group": None, "text": f"[!] Не удалось подключиться/соединение оборвалось: {e}"})
        finally:
            self.connected.clear()
            self.stopped.set()

    def request(self, action, timeout=8, **kwargs):
        if not self.ws or not self.connected.is_set():
            return {"ok": False, "error": "Нет соединения с сервером."}
        with self._lock:
            self._req_id += 1
            rid = self._req_id
        payload = {"action": action, "request_id": rid, **kwargs}
        try:
            fut = asyncio.run_coroutine_threadsafe(self.ws.send(json.dumps(payload, ensure_ascii=False)), self.loop)
            fut.result(timeout=5)
        except Exception as e:
            return {"ok": False, "error": f"Ошибка отправки: {e}"}

        # ждём ответ именно с нашим request_id (другие кладём обратно в очередь)
        deadline = time.time() + timeout
        pending = []
        result = {"ok": False, "error": "Таймаут ответа от сервера."}
        while time.time() < deadline:
            try:
                data = self.resp_queue.get(timeout=0.3)
            except queue.Empty:
                continue
            if data.get("request_id") == rid:
                result = data
                break
            else:
                pending.append(data)
        for p in pending:
            self.resp_queue.put(p)
        return result

    def close(self):
        if self.loop and self.ws:
            try:
                asyncio.run_coroutine_threadsafe(self.ws.close(), self.loop)
            except Exception:
                pass


def ensure_connected():
    """Проверяет, что есть активная сессия. Если нет — предлагает подключиться."""
    if not HAS_WEBSOCKETS:
        print(f" {Fore.RED}[!] Не установлен пакет websockets: pip install websockets")
        pause()
        return False
    client = SESSION.get("client")
    if client and client.connected.is_set():
        return True
    print(f" {Fore.YELLOW}[*] Вы не подключены к серверу групп/каналов.")
    return server_connect()


def ai_registration_helper():
    """Короткий ИИ-помощник: отвечает на вопросы новичка о том, как устроена
    регистрация (код приглашения, касты), прежде чем человек введёт данные.
    Не обязателен — просто снижает трение для приглашённых людей."""
    print_logo()
    chat_header("🤖 ИИ-ПОМОЩНИК ПО РЕГИСТРАЦИИ", "Спроси что угодно про вход, коды приглашений, касты │ Enter — начать регистрацию")
    context = (
        "Ты — короткий и дружелюбный помощник по регистрации в приватном чат-сервере kiseki. "
        "Объясняешь простыми словами: первый человек на сервере автоматически становится владельцем; "
        "все остальные регистрируются ТОЛЬКО по коду приглашения, который им даёт владелец или доверенный "
        "участник. После регистрации у человека появляется 'каста' — уровень доступа: Новичок (только чат "
        "и базовые инструменты), Доверенный (может выдать 1 приглашение), Старейшина (может создавать группы "
        "и выдавать до 3 приглашений). Повышение касты делает только владелец. Отвечай в 2-4 предложениях."
    )
    while True:
        q = input(f"\n {Fore.GREEN}ВОПРОС » {Fore.WHITE}").strip()
        if not q:
            return
        try:
            query = urllib.parse.quote(f"{context}\n\nВопрос пользователя: {q}")
            res = _AI_SESSION.get(AI_URL + query, params={"model": AI_MODEL_FAST}, timeout=AI_TIMEOUT_FAST)
            if res.status_code == 200:
                print(f" {Fore.CYAN}AI » {Fore.WHITE}{res.text.strip()}")
            else:
                print(f" {Fore.RED}[!] ИИ временно недоступен.")
        except Exception as e:
            print(f" {Fore.RED}[!] Ошибка связи с ИИ: {e}")


def server_connect():
    print_logo()
    chat_header("ПОДКЛЮЧЕНИЕ К СЕРВЕРУ", "Группы, админка и каналы работают через ваш собственный сервер")
    host = input(f" {Fore.YELLOW}[?] Адрес сервера (пусто — {SERVER_HOST_DEFAULT}): {Fore.WHITE}").strip() or SERVER_HOST_DEFAULT
    port_raw = input(f" {Fore.YELLOW}[?] Порт (пусто — {SERVER_PORT_DEFAULT}): {Fore.WHITE}").strip()
    port = int(port_raw) if port_raw.isdigit() else SERVER_PORT_DEFAULT

    uri = f"ws://{host}:{port}"
    client = KisekiServerClient(uri)
    print()
    ok = client.start()
    if not ok:
        print(f" {Fore.RED}[!] Не удалось подключиться к {uri}.")
        print(f" {Fore.LIGHTBLACK_EX}Убедись, что kiseki_server.py запущен на этом адресе/порту.")
        pause()
        return False

    print(f" {Fore.GREEN}[✓] Соединение установлено: {uri}")
    print(f" 1. Войти (уже есть аккаунт)")
    print(f" 2. Зарегистрироваться {C.MUTED}│ первый пользователь — владелец, остальным нужен код приглашения")
    print(f" 3. 🤖 Спросить ИИ-помощника про регистрацию")
    print(f" 0. Отмена\n")
    c = input(f"{C.ACCENT}{Style.BRIGHT} SELECT >> {Fore.WHITE}").strip()
    if c == "3":
        ai_registration_helper()
        print_logo()
        print(f" 1. Войти (уже есть аккаунт)")
        print(f" 2. Зарегистрироваться\n")
        c = input(f"{C.ACCENT}{Style.BRIGHT} SELECT >> {Fore.WHITE}").strip()
    if c not in ("1", "2"):
        client.close()
        return False

    username = input(f" {Fore.YELLOW}[?] Имя пользователя: {Fore.WHITE}").strip()
    password = input(f" {Fore.YELLOW}[?] Пароль: {Fore.WHITE}").strip()
    if not username or not password:
        print(f" {Fore.RED}[!] Имя и пароль обязательны.")
        pause()
        client.close()
        return False

    invite_code = ""
    if c == "2":
        # Простая, лёгкая регистрация для приглашённых: только код + имя + пароль,
        # никакого лишнего функционала на этом шаге не показываем.
        invite_code = input(f" {Fore.YELLOW}[?] Код приглашения (пусто, если вы первый пользователь сервера): {Fore.WHITE}").strip()

    action = "login" if c == "1" else "register"
    kwargs = {"username": username, "password": password}
    if action == "register":
        kwargs["invite_code"] = invite_code
    result = client.request(action, **kwargs)
    if not result.get("ok"):
        print(f" {Fore.RED}[!] {result.get('error', 'Ошибка входа.')}")
        pause()
        client.close()
        return False

    SESSION["client"] = client
    SESSION["username"] = result.get("username")
    SESSION["is_owner"] = result.get("is_owner", False)
    SESSION["caste"] = result.get("caste", "novice")
    print(f" {Fore.GREEN}[✓] Добро пожаловать, {SESSION['username']}!")
    if result.get("note"):
        print(f" {Fore.MAGENTA}[*] {result['note']}")
    if SESSION["is_owner"]:
        print(f" {Fore.MAGENTA}[*] Вы владелец сервера — доступна глобальная админка и управление кастами.")
    else:
        print(f" {Fore.MAGENTA}[*] Ваша каста: {caste_label(SESSION['caste'])}")
    pause()
    return True



# ==================== СЕРВЕР (запуск на этом же телефоне, headless-режим) ====================
#
# Сервер встроен в этот же файл. Для АВТОЗАПУСКА, который работает пока телефон
# включён (даже если Termux свёрнут / телефон перезагрузился), используется
# headless-режим без меню:
#
#     python3 kiss.py --server            # слушает 0.0.0.0:8765
#     python3 kiss.py --server 8765       # свой порт
#
# Инструкция по автозапуску через Termux:Boot — в конце вывода команды ниже
# (пункт меню 16) и в файле TERMUX_AUTOSTART.md.

SRV_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kiseki_server.db")

SRV_SESSIONS = {}       # websocket -> {"user_id":, "username":, "is_owner":, "caste":}
SRV_GROUP_SOCKETS = {}  # group_id -> set(websocket)
SRV_START_TIME = time.time()

# ==================== СИСТЕМА КАСТ (для приглашённых пользователей) ====================
#
# Владелец сервера (первый зарегистрированный) стоит вне каст — у него всегда
# полный доступ. Все остальные попадают на сервер только по коду приглашения
# и получают одну из каст ниже. Каста определяет, что человеку разрешено:
# от "новичка", который может только общаться и пользоваться базовыми
# инструментами, до "старейшины", который вправе создавать группы и выпускать
# приглашения для новых людей. Повышение каст — только руками владельца.

CASTE_ORDER = ["novice", "trusted", "elder"]          # от младшей к старшей
CASTE_RANK = {c: i for i, c in enumerate(CASTE_ORDER)}
CASTE_LABELS = {
    "novice": "🔰 Новичок",
    "trusted": "⭐ Доверенный",
    "elder": "💎 Старейшина",
}
# Сколько одновременно ДЕЙСТВУЮЩИХ (не отозванных, не исчерпанных, не истёкших)
# приглашений может держать открытыми не-владелец каждой касты.
CASTE_INVITE_QUOTA = {"novice": 0, "trusted": 1, "elder": 3}
OWNER_LABEL = "👑 Владелец"


def caste_label(caste, is_owner=False):
    if is_owner:
        return OWNER_LABEL
    return CASTE_LABELS.get(caste, caste)


def caste_rank(caste, is_owner=False):
    if is_owner:
        return 99
    return CASTE_RANK.get(caste, 0)


def srv_log_audit(conn, actor, action, target="", details=""):
    """Пишет запись в журнал аудита — владелец видит, кто и что делал
    с кастами/приглашениями/банами. Ошибка записи никогда не должна ронять
    основное действие, поэтому глушим исключения."""
    try:
        conn.execute(
            "INSERT INTO audit_log (actor, action, target, details, created_at) VALUES (?, ?, ?, ?, ?)",
            (actor, action, target, details, time.time()),
        )
        conn.commit()
    except Exception:
        pass


def srv_db_connect():
    conn = sqlite3.connect(SRV_DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def srv_init_db():
    conn = srv_db_connect()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        salt TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        is_owner INTEGER NOT NULL DEFAULT 0,
        caste TEXT NOT NULL DEFAULT 'novice',
        invited_by INTEGER,
        last_seen REAL NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS groups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL,
        type TEXT NOT NULL DEFAULT 'group',
        owner_id INTEGER NOT NULL,
        created_at REAL NOT NULL,
        FOREIGN KEY(owner_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS memberships (
        group_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        role TEXT NOT NULL DEFAULT 'member',
        joined_at REAL NOT NULL,
        PRIMARY KEY (group_id, user_id),
        FOREIGN KEY(group_id) REFERENCES groups(id),
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS bans (
        group_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        banned_by INTEGER NOT NULL,
        reason TEXT,
        banned_at REAL NOT NULL,
        PRIMARY KEY (group_id, user_id)
    );
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        group_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        username TEXT NOT NULL,
        text TEXT NOT NULL,
        created_at REAL NOT NULL,
        FOREIGN KEY(group_id) REFERENCES groups(id)
    );
    CREATE TABLE IF NOT EXISTS bots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        group_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        system_prompt TEXT NOT NULL,
        created_at REAL NOT NULL,
        UNIQUE(group_id, name),
        FOREIGN KEY(group_id) REFERENCES groups(id)
    );
    CREATE TABLE IF NOT EXISTS invite_codes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT UNIQUE NOT NULL,
        created_by INTEGER NOT NULL,
        caste_grant TEXT NOT NULL DEFAULT 'novice',
        max_uses INTEGER NOT NULL DEFAULT 1,
        uses INTEGER NOT NULL DEFAULT 0,
        expires_at REAL,
        revoked INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        actor TEXT NOT NULL,
        action TEXT NOT NULL,
        target TEXT,
        details TEXT,
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    );
    CREATE TABLE IF NOT EXISTS whitelist (
        username TEXT PRIMARY KEY,
        added_by TEXT,
        added_at REAL NOT NULL
    );
    """)
    conn.commit()
    # Миграция: если база создана ДО появления каст/приглашений, у таблицы
    # users не будет новых колонок — добавляем их на лету. SQLite не умеет
    # "ADD COLUMN IF NOT EXISTS", поэтому просто ловим ошибку "уже есть".
    for ddl in (
        "ALTER TABLE users ADD COLUMN caste TEXT NOT NULL DEFAULT 'novice'",
        "ALTER TABLE users ADD COLUMN invited_by INTEGER",
        "ALTER TABLE users ADD COLUMN last_seen REAL NOT NULL DEFAULT 0",
    ):
        try:
            conn.execute(ddl)
            conn.commit()
        except sqlite3.OperationalError:
            pass
    # Владелец (is_owner=1) всегда считается вне каст, но на всякий случай
    # проставим ему явную метку 'owner', чтобы не путаться в списках.
    try:
        conn.execute("UPDATE users SET caste = 'owner' WHERE is_owner = 1")
        conn.commit()
    except sqlite3.OperationalError:
        pass
    conn.close()


def srv_hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)
    return salt, hashlib.sha256((salt + password).encode("utf-8")).hexdigest()


def srv_resp(ok, request_id=None, **data):
    return json.dumps({"type": "response", "ok": ok, "request_id": request_id, **data}, ensure_ascii=False)


def srv_event(kind, **data):
    return json.dumps({"type": kind, **data}, ensure_ascii=False)


async def srv_send(ws, payload):
    try:
        await ws.send(payload)
    except Exception:
        pass


async def srv_broadcast(group_id, payload, exclude=None):
    for ws in list(SRV_GROUP_SOCKETS.get(group_id, set())):
        if ws is exclude:
            continue
        await srv_send(ws, payload)


def srv_get_user(conn, username):
    return conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def srv_get_group(conn, name):
    return conn.execute("SELECT * FROM groups WHERE name = ?", (name,)).fetchone()


def srv_get_membership(conn, group_id, user_id):
    return conn.execute("SELECT * FROM memberships WHERE group_id = ? AND user_id = ?", (group_id, user_id)).fetchone()


def srv_is_banned(conn, group_id, user_id):
    return conn.execute(
        "SELECT 1 FROM bans WHERE user_id = ? AND (group_id = ? OR group_id = 0)", (user_id, group_id)
    ).fetchone() is not None


def srv_get_setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def srv_set_setting(conn, key, value):
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()


def srv_whitelist_enabled(conn):
    return srv_get_setting(conn, "whitelist_enabled", "0") == "1"


def srv_is_whitelisted(conn, username):
    return conn.execute("SELECT 1 FROM whitelist WHERE username = ?", (username,)).fetchone() is not None


def srv_get_invite(conn, code):
    return conn.execute("SELECT * FROM invite_codes WHERE code = ?", (code,)).fetchone()


def srv_invite_is_valid(inv):
    if inv is None or inv["revoked"]:
        return False
    if inv["uses"] >= inv["max_uses"]:
        return False
    if inv["expires_at"] and time.time() > inv["expires_at"]:
        return False
    return True


async def srv_handle_register(ws, msg):
    conn = srv_db_connect()
    username = (msg.get("username") or "").strip()
    password = msg.get("password") or ""
    invite_code = (msg.get("invite_code") or "").strip()
    if not username or not password:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Укажи имя пользователя и пароль.")); conn.close(); return
    if len(password) < 4:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Пароль слишком короткий (минимум 4 символа).")); conn.close(); return
    if srv_get_user(conn, username):
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Это имя уже занято.")); conn.close(); return

    is_first = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 0

    invited_by = None
    caste = "novice"
    inv_row = None
    if not is_first:
        # Приглашённые пользователи регистрируются ТОЛЬКО по действующему коду —
        # свободной регистрации на сервере нет. Это и есть разделение
        # "владелец / приглашённые" на уровне регистрации.
        if not invite_code:
            await srv_send(ws, srv_resp(False, msg.get("request_id"),
                                         error="Нужен код приглашения. Спроси его у того, кто тебя позвал.")); conn.close(); return
        inv_row = srv_get_invite(conn, invite_code)
        if not srv_invite_is_valid(inv_row):
            await srv_send(ws, srv_resp(False, msg.get("request_id"),
                                         error="Код приглашения недействителен, исчерпан или просрочен.")); conn.close(); return
        invited_by = inv_row["created_by"]
        caste = inv_row["caste_grant"]

    salt, pw_hash = srv_hash_password(password)
    now = time.time()
    cur = conn.execute(
        "INSERT INTO users (username, salt, password_hash, is_owner, caste, invited_by, last_seen, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (username, salt, pw_hash, 1 if is_first else 0, "owner" if is_first else caste, invited_by, now, now),
    )
    user_id = cur.lastrowid

    if inv_row is not None:
        conn.execute("UPDATE invite_codes SET uses = uses + 1 WHERE id = ?", (inv_row["id"],))
        srv_log_audit(conn, username, "register_via_invite", target=invite_code,
                       details=f"caste={caste}, invited_by_id={invited_by}")
    else:
        srv_log_audit(conn, username, "register_owner" if is_first else "register", details="первый пользователь — владелец" if is_first else "")

    conn.commit()
    conn.close()

    SRV_SESSIONS[ws] = {"user_id": user_id, "username": username, "is_owner": is_first,
                         "caste": "owner" if is_first else caste}
    await srv_send(ws, srv_resp(True, msg.get("request_id"), username=username, is_owner=is_first,
                                 caste="owner" if is_first else caste,
                                 note="Вы первый пользователь — назначены владельцем сервера." if is_first
                                 else f"Добро пожаловать! Ваша каста: {caste_label(caste)}."))


async def srv_handle_login(ws, msg):
    conn = srv_db_connect()
    username = (msg.get("username") or "").strip()
    password = msg.get("password") or ""
    user = srv_get_user(conn, username)
    if not user:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Пользователь не найден.")); conn.close(); return
    _, check_hash = srv_hash_password(password, user["salt"])
    if check_hash != user["password_hash"]:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Неверный пароль.")); conn.close(); return
    if srv_is_banned(conn, 0, user["id"]):
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Вы забанены на этом сервере.")); conn.close(); return
    conn.execute("UPDATE users SET last_seen = ? WHERE id = ?", (time.time(), user["id"]))
    conn.commit()
    conn.close()
    caste = "owner" if user["is_owner"] else (user["caste"] or "novice")
    SRV_SESSIONS[ws] = {"user_id": user["id"], "username": user["username"], "is_owner": bool(user["is_owner"]),
                         "caste": caste}
    await srv_send(ws, srv_resp(True, msg.get("request_id"), username=user["username"],
                                 is_owner=bool(user["is_owner"]), caste=caste))


async def srv_handle_create_group(ws, msg):
    session = SRV_SESSIONS.get(ws)
    if not session["is_owner"] and caste_rank(session.get("caste", "novice")) < CASTE_RANK["elder"]:
        await srv_send(ws, srv_resp(False, msg.get("request_id"),
                                     error="Создавать группы/каналы может владелец сервера или каста 💎 Старейшина."))
        return
    conn = srv_db_connect()
    name = (msg.get("name") or "").strip()
    gtype = msg.get("group_type") or "group"
    if gtype not in ("group", "channel"):
        gtype = "group"
    if not name:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Укажи имя группы/канала.")); conn.close(); return
    if srv_get_group(conn, name):
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Такое имя уже занято.")); conn.close(); return
    cur = conn.execute(
        "INSERT INTO groups (name, type, owner_id, created_at) VALUES (?, ?, ?, ?)",
        (name, gtype, session["user_id"], time.time()),
    )
    group_id = cur.lastrowid
    conn.execute(
        "INSERT INTO memberships (group_id, user_id, role, joined_at) VALUES (?, ?, 'owner', ?)",
        (group_id, session["user_id"], time.time()),
    )
    conn.commit()
    conn.close()
    SRV_GROUP_SOCKETS.setdefault(group_id, set()).add(ws)
    await srv_send(ws, srv_resp(True, msg.get("request_id"), group_id=group_id, name=name, group_type=gtype, role="owner"))


async def srv_handle_list_groups(ws, msg):
    conn = srv_db_connect()
    rows = conn.execute("SELECT id, name, type FROM groups ORDER BY name").fetchall()
    conn.close()
    data = [{"group_id": r["id"], "name": r["name"], "group_type": r["type"]} for r in rows]
    await srv_send(ws, srv_resp(True, msg.get("request_id"), groups=data))


async def srv_handle_join_group(ws, msg):
    session = SRV_SESSIONS.get(ws)
    conn = srv_db_connect()
    name = (msg.get("name") or "").strip()
    group = srv_get_group(conn, name)
    if not group:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Группа/канал не найдены.")); conn.close(); return
    if srv_is_banned(conn, group["id"], session["user_id"]):
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Вы забанены в этой группе.")); conn.close(); return
    existing = srv_get_membership(conn, group["id"], session["user_id"])
    if not existing:
        conn.execute(
            "INSERT INTO memberships (group_id, user_id, role, joined_at) VALUES (?, ?, 'member', ?)",
            (group["id"], session["user_id"], time.time()),
        )
        conn.commit()
        role = "member"
    else:
        role = existing["role"]
    history = conn.execute(
        "SELECT username, text, created_at FROM messages WHERE group_id = ? ORDER BY id DESC LIMIT 50", (group["id"],)
    ).fetchall()
    conn.close()
    SRV_GROUP_SOCKETS.setdefault(group["id"], set()).add(ws)
    await srv_send(ws, srv_resp(True, msg.get("request_id"), group_id=group["id"], name=group["name"],
                                 group_type=group["type"], role=role,
                                 history=[{"username": h["username"], "text": h["text"], "time": h["created_at"]}
                                          for h in reversed(history)]))
    await srv_broadcast(group["id"], srv_event("system", group=group["name"], text=f"{session['username']} присоединился(-ась)."), exclude=ws)


async def srv_handle_leave_group(ws, msg):
    session = SRV_SESSIONS.get(ws)
    conn = srv_db_connect()
    group = srv_get_group(conn, (msg.get("name") or "").strip())
    if not group:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Группа не найдена.")); conn.close(); return
    conn.execute("DELETE FROM memberships WHERE group_id = ? AND user_id = ?", (group["id"], session["user_id"]))
    conn.commit()
    conn.close()
    SRV_GROUP_SOCKETS.get(group["id"], set()).discard(ws)
    await srv_send(ws, srv_resp(True, msg.get("request_id")))
    await srv_broadcast(group["id"], srv_event("system", group=group["name"], text=f"{session['username']} покинул(а) группу."))


async def srv_handle_send_message(ws, msg):
    session = SRV_SESSIONS.get(ws)
    conn = srv_db_connect()
    group = srv_get_group(conn, (msg.get("name") or "").strip())
    text = (msg.get("text") or "").strip()
    if not group or not text:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Нет такой группы или пустое сообщение.")); conn.close(); return
    membership = srv_get_membership(conn, group["id"], session["user_id"])
    if not membership:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Вы не состоите в этой группе.")); conn.close(); return
    if srv_is_banned(conn, group["id"], session["user_id"]):
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Вы забанены здесь.")); conn.close(); return
    if group["type"] == "channel" and membership["role"] not in ("owner", "admin") and not session["is_owner"]:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="В канал могут писать только владелец/админы.")); conn.close(); return
    if srv_whitelist_enabled(conn) and not session["is_owner"] and not srv_is_whitelisted(conn, session["username"]):
        await srv_send(ws, srv_resp(False, msg.get("request_id"),
                                     error="Включён белый список — писать в группы/каналы могут только пользователи из него.")); conn.close(); return
    ts = time.time()
    conn.execute(
        "INSERT INTO messages (group_id, user_id, username, text, created_at) VALUES (?, ?, ?, ?, ?)",
        (group["id"], session["user_id"], session["username"], text, ts),
    )
    conn.commit()
    conn.close()
    await srv_send(ws, srv_resp(True, msg.get("request_id")))
    await srv_broadcast(group["id"], srv_event("message", group=group["name"], username=session["username"], text=text, time=ts))
    await srv_trigger_bots(group, text, session["username"])


def srv_call_ai(prompt):
    """Синхронный запрос к бесплатному текстовому ИИ (тот же, что в AI CORE).
    Вызывается в отдельном потоке через run_in_executor, чтобы не блокировать
    сервер, пока ждём ответ ИИ."""
    try:
        query = urllib.parse.quote(prompt)
        res = _AI_SESSION.get(AI_URL + query, params={"model": AI_MODEL_FAST}, timeout=AI_TIMEOUT_FAST)
        if res.status_code == 200:
            return res.text.strip()
    except Exception:
        pass
    return None


async def srv_run_bot(group, bot_row, user_text, sender_name):
    prompt = (
        f"{bot_row['system_prompt']}\n\n"
        f"Ты участник группового чата по имени «{bot_row['name']}». "
        f"Отвечай коротко и по делу, как обычное сообщение в чате, без пометок вроде 'Бот:'.\n\n"
        f"{sender_name}: {user_text}\n{bot_row['name']}:"
    )
    loop = asyncio.get_event_loop()
    answer = await loop.run_in_executor(None, srv_call_ai, prompt)
    if not answer:
        return
    ts = time.time()
    conn = srv_db_connect()
    conn.execute(
        "INSERT INTO messages (group_id, user_id, username, text, created_at) VALUES (?, 0, ?, ?, ?)",
        (group["id"], bot_row["name"], answer, ts),
    )
    conn.commit()
    conn.close()
    await srv_broadcast(group["id"], srv_event("message", group=group["name"], username=bot_row["name"], text=answer, time=ts))


async def srv_trigger_bots(group, user_text, sender_name):
    conn = srv_db_connect()
    bots = conn.execute("SELECT * FROM bots WHERE group_id = ?", (group["id"],)).fetchall()
    conn.close()
    for bot_row in bots:
        asyncio.create_task(srv_run_bot(group, bot_row, user_text, sender_name))


def srv_actor_is_group_admin(session, group_id):
    if session["is_owner"]:
        return True
    conn = srv_db_connect()
    m = srv_get_membership(conn, group_id, session["user_id"])
    conn.close()
    return bool(m and m["role"] in ("owner", "admin"))


async def srv_handle_create_bot(ws, msg):
    session = SRV_SESSIONS.get(ws)
    conn = srv_db_connect()
    group = srv_get_group(conn, (msg.get("name") or "").strip())
    if not group:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Группа не найдена.")); conn.close(); return
    if not srv_actor_is_group_admin(session, group["id"]):
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Добавлять ботов может только владелец/админ.")); conn.close(); return
    bot_name = (msg.get("bot_name") or "").strip()
    system_prompt = (msg.get("prompt") or "Ты дружелюбный, полезный собеседник в чате.").strip()
    if not bot_name:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Укажи имя бота.")); conn.close(); return
    try:
        conn.execute(
            "INSERT INTO bots (group_id, name, system_prompt, created_at) VALUES (?, ?, ?, ?)",
            (group["id"], bot_name, system_prompt, time.time()),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Бот с таким именем уже есть в этой группе.")); conn.close(); return
    conn.close()
    await srv_send(ws, srv_resp(True, msg.get("request_id")))
    await srv_broadcast(group["id"], srv_event("system", group=group["name"], text=f"🤖 Бот «{bot_name}» добавлен в чат (отвечает через встроенный ИИ)."))


async def srv_handle_remove_bot(ws, msg):
    session = SRV_SESSIONS.get(ws)
    conn = srv_db_connect()
    group = srv_get_group(conn, (msg.get("name") or "").strip())
    if not group:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Группа не найдена.")); conn.close(); return
    if not srv_actor_is_group_admin(session, group["id"]):
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Удалять ботов может только владелец/админ.")); conn.close(); return
    bot_name = (msg.get("bot_name") or "").strip()
    conn.execute("DELETE FROM bots WHERE group_id = ? AND name = ?", (group["id"], bot_name))
    conn.commit()
    conn.close()
    await srv_send(ws, srv_resp(True, msg.get("request_id")))
    await srv_broadcast(group["id"], srv_event("system", group=group["name"], text=f"🤖 Бот «{bot_name}» удалён из чата."))


async def srv_handle_list_bots(ws, msg):
    conn = srv_db_connect()
    group = srv_get_group(conn, (msg.get("name") or "").strip())
    if not group:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Группа не найдена.")); conn.close(); return
    rows = conn.execute("SELECT name, system_prompt FROM bots WHERE group_id = ?", (group["id"],)).fetchall()
    conn.close()
    await srv_send(ws, srv_resp(True, msg.get("request_id"),
                                 bots=[{"name": r["name"], "prompt": r["system_prompt"]} for r in rows]))


async def srv_handle_get_history(ws, msg):
    conn = srv_db_connect()
    group = srv_get_group(conn, (msg.get("name") or "").strip())
    if not group:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Группа не найдена.")); conn.close(); return
    limit = min(int(msg.get("limit") or 50), 200)
    rows = conn.execute(
        "SELECT username, text, created_at FROM messages WHERE group_id = ? ORDER BY id DESC LIMIT ?", (group["id"], limit)
    ).fetchall()
    conn.close()
    await srv_send(ws, srv_resp(True, msg.get("request_id"),
                                 history=[{"username": r["username"], "text": r["text"], "time": r["created_at"]}
                                          for r in reversed(rows)]))


async def srv_handle_list_members(ws, msg):
    conn = srv_db_connect()
    group = srv_get_group(conn, (msg.get("name") or "").strip())
    if not group:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Группа не найдена.")); conn.close(); return
    rows = conn.execute(
        """SELECT u.username, m.role FROM memberships m JOIN users u ON u.id = m.user_id
           WHERE m.group_id = ? ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END, u.username""",
        (group["id"],),
    ).fetchall()
    conn.close()
    await srv_send(ws, srv_resp(True, msg.get("request_id"), members=[{"username": r["username"], "role": r["role"]} for r in rows]))


def srv_actor_can_moderate(session, actor_membership, target_row):
    if session["is_owner"]:
        return True, None
    if not actor_membership or actor_membership["role"] not in ("owner", "admin"):
        return False, "У вас нет прав администратора в этой группе."
    if target_row and target_row["role"] == "owner" and actor_membership["role"] != "owner":
        return False, "Админ не может трогать владельца группы."
    if target_row and target_row["role"] == "admin" and actor_membership["role"] == "admin":
        return False, "Админ не может банить/кикать другого админа — только владелец."
    return True, None


async def srv_handle_moderation(ws, msg, action):
    session = SRV_SESSIONS.get(ws)
    conn = srv_db_connect()
    group = srv_get_group(conn, (msg.get("name") or "").strip())
    target_name = (msg.get("target") or "").strip()
    if not group:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Группа не найдена.")); conn.close(); return
    target_user = srv_get_user(conn, target_name)
    if not target_user:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Пользователь не найден.")); conn.close(); return
    target_membership = srv_get_membership(conn, group["id"], target_user["id"])
    actor_membership = srv_get_membership(conn, group["id"], session["user_id"])
    allowed, err = srv_actor_can_moderate(session, actor_membership, target_membership)
    if not allowed:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error=err)); conn.close(); return

    if action == "kick":
        conn.execute("DELETE FROM memberships WHERE group_id = ? AND user_id = ?", (group["id"], target_user["id"]))
        note = f"{target_name} исключён(а) из группы администратором {session['username']}."
    elif action == "ban":
        conn.execute("DELETE FROM memberships WHERE group_id = ? AND user_id = ?", (group["id"], target_user["id"]))
        conn.execute(
            "INSERT OR REPLACE INTO bans (group_id, user_id, banned_by, reason, banned_at) VALUES (?, ?, ?, ?, ?)",
            (group["id"], target_user["id"], session["user_id"], msg.get("reason") or "", time.time()),
        )
        note = f"{target_name} забанен(а) в группе администратором {session['username']}."
    elif action == "unban":
        conn.execute("DELETE FROM bans WHERE group_id = ? AND user_id = ?", (group["id"], target_user["id"]))
        note = f"{target_name} разбанен(а) в группе."
    elif action == "promote":
        role = msg.get("role") or "admin"
        if role not in ("admin", "member"):
            role = "admin"
        if target_membership:
            conn.execute("UPDATE memberships SET role = ? WHERE group_id = ? AND user_id = ?", (role, group["id"], target_user["id"]))
        else:
            conn.execute("INSERT INTO memberships (group_id, user_id, role, joined_at) VALUES (?, ?, ?, ?)",
                         (group["id"], target_user["id"], role, time.time()))
        note = f"{target_name} теперь {role} в группе (назначил {session['username']})."
    else:
        conn.close()
        return

    conn.commit()
    conn.close()
    await srv_send(ws, srv_resp(True, msg.get("request_id")))
    await srv_broadcast(group["id"], srv_event("system", group=group["name"], text=note))

    if action in ("kick", "ban"):
        for other_ws, s in list(SRV_SESSIONS.items()):
            if s["user_id"] == target_user["id"]:
                SRV_GROUP_SOCKETS.get(group["id"], set()).discard(other_ws)
                await srv_send(other_ws, srv_event("system", group=group["name"],
                                text="Вас удалили из группы." if action == "kick" else "Вас забанили в этой группе."))


async def srv_handle_global_ban(ws, msg):
    session = SRV_SESSIONS.get(ws)
    if not session["is_owner"]:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Только владелец сервера может банить глобально."))
        return
    conn = srv_db_connect()
    target = srv_get_user(conn, (msg.get("target") or "").strip())
    if not target:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Пользователь не найден.")); conn.close(); return
    conn.execute(
        "INSERT OR REPLACE INTO bans (group_id, user_id, banned_by, reason, banned_at) VALUES (0, ?, ?, ?, ?)",
        (target["id"], session["user_id"], msg.get("reason") or "", time.time()),
    )
    srv_log_audit(conn, session["username"], "global_ban", target=target["username"], details=msg.get("reason") or "")
    conn.commit()
    conn.close()
    await srv_send(ws, srv_resp(True, msg.get("request_id")))
    for other_ws, s in list(SRV_SESSIONS.items()):
        if s["user_id"] == target["id"]:
            await srv_send(other_ws, srv_event("system", group=None, text="Вы забанены владельцем сервера. Соединение будет закрыто."))
            try:
                await other_ws.close()
            except Exception:
                pass


# ==================== БЕЛЫЙ СПИСОК (кто может писать в группы/каналы) ====================
#
# Отдельный переключатель для владельца: пока выключен — в группах/каналах
# может писать любой участник по обычным правилам (каста/роль). Как только
# включён — писать может ТОЛЬКО владелец и те, кто явно добавлен в список.
# Само состояние группы (участники, история) при этом никуда не девается —
# включение/выключение белого списка ничего не удаляет.

async def srv_handle_toggle_whitelist(ws, msg):
    session = SRV_SESSIONS.get(ws)
    if not session["is_owner"]:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Белым списком управляет только владелец."))
        return
    conn = srv_db_connect()
    enabled = bool(msg.get("enabled"))
    srv_set_setting(conn, "whitelist_enabled", "1" if enabled else "0")
    srv_log_audit(conn, session["username"], "toggle_whitelist", details=f"enabled={enabled}")
    conn.close()
    await srv_send(ws, srv_resp(True, msg.get("request_id"), enabled=enabled))


async def srv_handle_whitelist_add(ws, msg):
    session = SRV_SESSIONS.get(ws)
    if not session["is_owner"]:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Белым списком управляет только владелец."))
        return
    conn = srv_db_connect()
    username = (msg.get("username") or "").strip()
    if not username or not srv_get_user(conn, username):
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Такого пользователя нет на сервере.")); conn.close(); return
    conn.execute(
        "INSERT OR REPLACE INTO whitelist (username, added_by, added_at) VALUES (?, ?, ?)",
        (username, session["username"], time.time()),
    )
    conn.commit()
    srv_log_audit(conn, session["username"], "whitelist_add", target=username)
    conn.close()
    await srv_send(ws, srv_resp(True, msg.get("request_id")))


async def srv_handle_whitelist_remove(ws, msg):
    session = SRV_SESSIONS.get(ws)
    if not session["is_owner"]:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Белым списком управляет только владелец."))
        return
    conn = srv_db_connect()
    username = (msg.get("username") or "").strip()
    conn.execute("DELETE FROM whitelist WHERE username = ?", (username,))
    conn.commit()
    srv_log_audit(conn, session["username"], "whitelist_remove", target=username)
    conn.close()
    await srv_send(ws, srv_resp(True, msg.get("request_id")))


async def srv_handle_whitelist_list(ws, msg):
    conn = srv_db_connect()
    enabled = srv_whitelist_enabled(conn)
    rows = conn.execute("SELECT username, added_by, added_at FROM whitelist ORDER BY username").fetchall()
    conn.close()
    data = [{"username": r["username"], "added_by": r["added_by"], "added_at": r["added_at"]} for r in rows]
    await srv_send(ws, srv_resp(True, msg.get("request_id"), enabled=enabled, whitelist=data))


# ==================== ПРИГЛАШЕНИЯ И КАСТЫ ====================

def srv_gen_invite_code():
    """Короткий человекочитаемый код вида KISEKI-XXXXXX (без похожих символов)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # без 0/O/1/I — не путать при вводе
    return "KISEKI-" + "".join(secrets.choice(alphabet) for _ in range(6))


def srv_count_active_invites(conn, user_id):
    return conn.execute(
        "SELECT COUNT(*) AS c FROM invite_codes WHERE created_by = ? AND revoked = 0 AND uses < max_uses "
        "AND (expires_at IS NULL OR expires_at > ?)",
        (user_id, time.time()),
    ).fetchone()["c"]


async def srv_handle_create_invite(ws, msg):
    """Выпускает код приглашения.
    Владелец — без ограничений, любая каста, любое кол-во использований.
    Приглашённые (trusted/elder) — ограничены квотой и НЕ могут выдать
    касту выше своей (иначе можно было бы обойти иерархию доверия)."""
    session = SRV_SESSIONS.get(ws)
    conn = srv_db_connect()
    caste_grant = (msg.get("caste_grant") or "novice").strip()
    if caste_grant not in CASTE_ORDER:
        caste_grant = "novice"
    max_uses = msg.get("max_uses") or 1
    try:
        max_uses = max(1, min(int(max_uses), 100))
    except (TypeError, ValueError):
        max_uses = 1
    expires_hours = msg.get("expires_hours")
    expires_at = None
    try:
        if expires_hours:
            expires_at = time.time() + float(expires_hours) * 3600
    except (TypeError, ValueError):
        expires_at = None

    if not session["is_owner"]:
        my_caste = session.get("caste", "novice")
        quota = CASTE_INVITE_QUOTA.get(my_caste, 0)
        if quota == 0:
            await srv_send(ws, srv_resp(False, msg.get("request_id"),
                                         error="Ваша каста не может выпускать приглашения. Попросите старейшину или владельца.")); conn.close(); return
        if CASTE_RANK.get(caste_grant, 0) >= CASTE_RANK.get(my_caste, 0):
            await srv_send(ws, srv_resp(False, msg.get("request_id"),
                                         error="Нельзя пригласить человека в касту выше или равную своей.")); conn.close(); return
        if srv_count_active_invites(conn, session["user_id"]) >= quota:
            await srv_send(ws, srv_resp(False, msg.get("request_id"),
                                         error=f"Лимит активных приглашений для вашей касты: {quota}.")); conn.close(); return
        max_uses = 1  # не-владельцам — только одноразовые коды, без исключений

    code = srv_gen_invite_code()
    conn.execute(
        "INSERT INTO invite_codes (code, created_by, caste_grant, max_uses, uses, expires_at, revoked, created_at) "
        "VALUES (?, ?, ?, ?, 0, ?, 0, ?)",
        (code, session["user_id"], caste_grant, max_uses, expires_at, time.time()),
    )
    srv_log_audit(conn, session["username"], "create_invite", target=code,
                   details=f"caste_grant={caste_grant}, max_uses={max_uses}")
    conn.commit()
    conn.close()
    await srv_send(ws, srv_resp(True, msg.get("request_id"), code=code, caste_grant=caste_grant,
                                 max_uses=max_uses, expires_at=expires_at))


async def srv_handle_list_invites(ws, msg):
    session = SRV_SESSIONS.get(ws)
    conn = srv_db_connect()
    if session["is_owner"]:
        rows = conn.execute(
            "SELECT ic.*, u.username AS creator FROM invite_codes ic JOIN users u ON u.id = ic.created_by "
            "ORDER BY ic.created_at DESC"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT ic.*, u.username AS creator FROM invite_codes ic JOIN users u ON u.id = ic.created_by "
            "WHERE ic.created_by = ? ORDER BY ic.created_at DESC", (session["user_id"],)
        ).fetchall()
    conn.close()
    data = [{
        "code": r["code"], "creator": r["creator"], "caste_grant": r["caste_grant"],
        "uses": r["uses"], "max_uses": r["max_uses"], "revoked": bool(r["revoked"]),
        "expires_at": r["expires_at"],
        "active": srv_invite_is_valid(r),
    } for r in rows]
    await srv_send(ws, srv_resp(True, msg.get("request_id"), invites=data))


async def srv_handle_revoke_invite(ws, msg):
    session = SRV_SESSIONS.get(ws)
    conn = srv_db_connect()
    code = (msg.get("code") or "").strip()
    inv = srv_get_invite(conn, code)
    if not inv:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Код не найден.")); conn.close(); return
    if not session["is_owner"] and inv["created_by"] != session["user_id"]:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Можно отозвать только свой код.")); conn.close(); return
    conn.execute("UPDATE invite_codes SET revoked = 1 WHERE code = ?", (code,))
    srv_log_audit(conn, session["username"], "revoke_invite", target=code)
    conn.commit()
    conn.close()
    await srv_send(ws, srv_resp(True, msg.get("request_id")))


async def srv_handle_list_users(ws, msg):
    """Полный список всех зарегистрированных: каста + онлайн/офлайн + когда
    видели в последний раз. Владелец видит всё; обычный пользователь —
    урезанный вид (без последнего входа чужих аккаунтов)."""
    session = SRV_SESSIONS.get(ws)
    conn = srv_db_connect()
    rows = conn.execute("SELECT id, username, is_owner, caste, last_seen, created_at FROM users ORDER BY created_at").fetchall()
    conn.close()
    online_ids = {s["user_id"] for s in SRV_SESSIONS.values()}
    data = []
    for r in rows:
        entry = {
            "username": r["username"],
            "is_owner": bool(r["is_owner"]),
            "caste": "owner" if r["is_owner"] else r["caste"],
            "online": r["id"] in online_ids,
        }
        if session["is_owner"]:
            entry["last_seen"] = r["last_seen"]
            entry["created_at"] = r["created_at"]
        data.append(entry)
    await srv_send(ws, srv_resp(True, msg.get("request_id"), users=data))


async def srv_handle_set_caste(ws, msg):
    session = SRV_SESSIONS.get(ws)
    if not session["is_owner"]:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Менять касты может только владелец сервера."))
        return
    conn = srv_db_connect()
    target_name = (msg.get("target") or "").strip()
    new_caste = (msg.get("caste") or "").strip()
    target = srv_get_user(conn, target_name)
    if not target:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Пользователь не найден.")); conn.close(); return
    if target["is_owner"]:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="У владельца сервера каста не меняется.")); conn.close(); return
    if new_caste not in CASTE_ORDER:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error=f"Каста должна быть одной из: {', '.join(CASTE_ORDER)}")); conn.close(); return
    conn.execute("UPDATE users SET caste = ? WHERE id = ?", (new_caste, target["id"]))
    srv_log_audit(conn, session["username"], "set_caste", target=target_name, details=f"-> {new_caste}")
    conn.commit()
    conn.close()
    for other_ws, s in list(SRV_SESSIONS.items()):
        if s["user_id"] == target["id"]:
            s["caste"] = new_caste
            await srv_send(other_ws, srv_event("system", group=None,
                            text=f"Владелец изменил вашу касту: теперь вы {caste_label(new_caste)}."))
    await srv_send(ws, srv_resp(True, msg.get("request_id")))


async def srv_handle_server_stats(ws, msg):
    session = SRV_SESSIONS.get(ws)
    if not session["is_owner"]:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Статистика доступна только владельцу."))
        return
    conn = srv_db_connect()
    users_total = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
    groups_total = conn.execute("SELECT COUNT(*) AS c FROM groups").fetchone()["c"]
    messages_total = conn.execute("SELECT COUNT(*) AS c FROM messages").fetchone()["c"]
    invites_active = conn.execute(
        "SELECT COUNT(*) AS c FROM invite_codes WHERE revoked = 0 AND uses < max_uses AND (expires_at IS NULL OR expires_at > ?)",
        (time.time(),)
    ).fetchone()["c"]
    by_caste_rows = conn.execute(
        "SELECT CASE WHEN is_owner = 1 THEN 'owner' ELSE caste END AS c, COUNT(*) AS n FROM users GROUP BY c"
    ).fetchall()
    conn.close()
    await srv_send(ws, srv_resp(
        True, msg.get("request_id"),
        users_total=users_total, groups_total=groups_total, messages_total=messages_total,
        invites_active=invites_active, online_now=len(SRV_SESSIONS),
        uptime_seconds=time.time() - SRV_START_TIME,
        by_caste={r["c"]: r["n"] for r in by_caste_rows},
    ))


async def srv_handle_broadcast(ws, msg):
    session = SRV_SESSIONS.get(ws)
    if not session["is_owner"]:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Рассылку может отправить только владелец."))
        return
    text = (msg.get("text") or "").strip()
    if not text:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Пустой текст рассылки.")); return
    conn = srv_db_connect()
    srv_log_audit(conn, session["username"], "broadcast", details=text[:200])
    conn.close()
    for other_ws in list(SRV_SESSIONS.keys()):
        await srv_send(other_ws, srv_event("system", group=None, text=f"📣 ОБЪЯВЛЕНИЕ ВЛАДЕЛЬЦА: {text}"))
    await srv_send(ws, srv_resp(True, msg.get("request_id"), reached=len(SRV_SESSIONS)))


async def srv_handle_kick_session(ws, msg):
    """Отключить пользователя от сервера прямо сейчас, БЕЗ бана — просто
    разорвать текущее соединение (например, если что-то пошло не так)."""
    session = SRV_SESSIONS.get(ws)
    if not session["is_owner"]:
        await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Отключать сессии может только владелец."))
        return
    target_name = (msg.get("target") or "").strip()
    found = False
    for other_ws, s in list(SRV_SESSIONS.items()):
        if s["username"] == target_name:
            found = True
            await srv_send(other_ws, srv_event("system", group=None, text="Владелец завершил вашу сессию."))
            try:
                await other_ws.close()
            except Exception:
                pass
    await srv_send(ws, srv_resp(True, msg.get("request_id"), disconnected=found))


async def srv_handle_list_online(ws, msg):
    """Быстрый список: кто сейчас в сети. Доступно всем вошедшим — это не
    привилегированная информация, просто присутствие."""
    data = [{"username": s["username"], "caste": s.get("caste", "novice"), "is_owner": s["is_owner"]}
            for s in SRV_SESSIONS.values()]
    await srv_send(ws, srv_resp(True, msg.get("request_id"), online=data))


SRV_ACTIONS = {
    "register": srv_handle_register,
    "login": srv_handle_login,
    "create_group": srv_handle_create_group,
    "list_groups": srv_handle_list_groups,
    "join_group": srv_handle_join_group,
    "leave_group": srv_handle_leave_group,
    "send_message": srv_handle_send_message,
    "get_history": srv_handle_get_history,
    "list_members": srv_handle_list_members,
    "kick": lambda ws, msg: srv_handle_moderation(ws, msg, "kick"),
    "ban": lambda ws, msg: srv_handle_moderation(ws, msg, "ban"),
    "unban": lambda ws, msg: srv_handle_moderation(ws, msg, "unban"),
    "promote": lambda ws, msg: srv_handle_moderation(ws, msg, "promote"),
    "global_ban": srv_handle_global_ban,
    "create_bot": srv_handle_create_bot,
    "remove_bot": srv_handle_remove_bot,
    "list_bots": srv_handle_list_bots,
    "create_invite": srv_handle_create_invite,
    "list_invites": srv_handle_list_invites,
    "revoke_invite": srv_handle_revoke_invite,
    "list_users": srv_handle_list_users,
    "set_caste": srv_handle_set_caste,
    "server_stats": srv_handle_server_stats,
    "broadcast": srv_handle_broadcast,
    "kick_session": srv_handle_kick_session,
    "list_online": srv_handle_list_online,
    "toggle_whitelist": srv_handle_toggle_whitelist,
    "whitelist_add": srv_handle_whitelist_add,
    "whitelist_remove": srv_handle_whitelist_remove,
    "whitelist_list": srv_handle_whitelist_list,
}
SRV_NEEDS_SESSION = set(SRV_ACTIONS.keys()) - {"register", "login", "list_groups", "get_history", "list_bots"}


async def srv_handler(ws, path=None):
    # path нужен только для старых версий websockets (<10), которые вызывают
    # обработчик как handler(ws, path). Новые версии зовут просто handler(ws).
    # Без этого параметра сервер падает сразу при подключении на старых версиях
    # библиотеки — регистрация/вход виснут по таймауту, хотя соединение как бы есть.
    print(f"[+] Новое подключение: {ws.remote_address}")
    try:
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            action = msg.get("action")
            func = SRV_ACTIONS.get(action)
            if not func:
                await srv_send(ws, srv_resp(False, msg.get("request_id"), error=f"Неизвестное действие: {action}"))
                continue
            if action in SRV_NEEDS_SESSION and ws not in SRV_SESSIONS:
                await srv_send(ws, srv_resp(False, msg.get("request_id"), error="Сначала войдите в аккаунт (login/register)."))
                continue
            await func(ws, msg)
    except Exception as e:
        print(f"[!] Ошибка соединения с {ws.remote_address}: {e}")
    finally:
        session = SRV_SESSIONS.pop(ws, None)
        for gid, socks in SRV_GROUP_SOCKETS.items():
            socks.discard(ws)
        if session:
            print(f"[-] Отключился: {session['username']}")


async def srv_main(port, ready_event=None):
    srv_init_db()
    async with websockets.serve(srv_handler, "0.0.0.0", port, max_size=2 ** 20):
        print(f"[*] kiseki server слушает 0.0.0.0:{port}  │  база: {SRV_DB_PATH}")
        if ready_event:
            ready_event.set()
        await asyncio.Future()


SRV_THREAD = None


def ensure_boot_autostart(port):
    """Сама создаёт/обновляет скрипт автозапуска сервера через Termux:Boot —
    больше не нужно вручную идти в TERMUX_AUTOSTART.md и копировать команды.
    После включения телефона сервер поднимется сам в headless-режиме (--server).

    Единственное, что нельзя сделать кодом (это системное разрешение Android):
    приложение Termux:Boot нужно один раз поставить из F-Droid и открыть хотя бы
    один раз — дальше всё работает автоматически."""
    try:
        boot_dir = os.path.join(os.path.expanduser("~"), ".termux", "boot")
        os.makedirs(boot_dir, exist_ok=True)
        script_path = os.path.join(boot_dir, "start-kiseki-server.sh")
        py = sys.executable or "python3"
        log_path = os.path.join(os.path.dirname(FILE_PATH), "kiseki_server_boot.log")
        content = (
            "#!/data/data/com.termux/files/usr/bin/sh\n"
            "# Автосоздано kiseki (AI SELF-EDIT / START LOCAL SERVER) — не редактировать руками,\n"
            "# файл перезаписывается при каждом запуске локального сервера.\n"
            "termux-wake-lock 2>/dev/null\n"
            f'nohup "{py}" "{FILE_PATH}" --server {port} >> "{log_path}" 2>&1 &\n'
        )
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(content)
        os.chmod(script_path, 0o755)
        return script_path
    except Exception:
        return None


def start_local_server():
    """Запускает сервер в фоновом потоке ВНУТРИ этого же процесса — работает,
    пока открыто это меню. Для автозапуска, который живёт даже при закрытом
    меню/перезагрузке телефона, используй headless-режим (см. пункт ниже)."""
    global SRV_THREAD
    if not HAS_WEBSOCKETS:
        print(f" {Fore.RED}[!] Нужен пакет: pip install websockets")
        pause()
        return
    if SRV_THREAD and SRV_THREAD.is_alive():
        print(f" {Fore.YELLOW}[*] Сервер уже запущен в этом процессе.")
        pause()
        return

    print_logo()
    chat_header("ЛОКАЛЬНЫЙ СЕРВЕР", "Группы/каналы/админка — на этом телефоне")
    port_raw = input(f" {Fore.YELLOW}[?] Порт (пусто — {SERVER_PORT_DEFAULT}): {Fore.WHITE}").strip()
    port = int(port_raw) if port_raw.isdigit() else SERVER_PORT_DEFAULT

    ready = threading.Event()

    def runner():
        # Если srv_main упадёт с необработанным исключением (сеть моргнула,
        # редкий баг и т.п.) — не даём серверу умереть насовсем: логируем
        # и поднимаем заново через паузу. Ctrl+C/остановка процесса всё
        # равно всё завершают, т.к. поток daemon.
        while True:
            try:
                asyncio.run(srv_main(port, ready))
                break  # srv_main штатно завершился (такого в норме не бывает)
            except Exception as e:
                print(f"\n {Fore.RED}[!] Сервер упал с ошибкой: {e}")
                print(f" {Fore.YELLOW}[*] Перезапуск через 3 секунды...")
                time.sleep(3)

    SRV_THREAD = threading.Thread(target=runner, daemon=True)
    SRV_THREAD.start()
    ready.wait(timeout=5)

    print(f"\n {Fore.GREEN}[✓] Сервер запущен: 0.0.0.0:{port}")
    print(f" {Fore.LIGHTBLACK_EX}Подключение с этого же телефона: 127.0.0.1:{port} (пункт 13)")
    print(f" {Fore.YELLOW}[!] Это ВРЕМЕННЫЙ запуск — сервер умрёт, если закрыть тулку.")

    autostart_path = ensure_boot_autostart(port)
    if autostart_path:
        print(f" {C.OK}[✓] Автозапуск встроен и настроен автоматически.")
        print(f" {C.MUTED}    Теперь при включении телефона сервер поднимется сам (headless, 0.0.0.0:{port}).")
        print(f" {C.MUTED}    Нужно только один раз поставить приложение Termux:Boot (F-Droid) и открыть его.")
        print(f" {C.MUTED}    Скрипт: {autostart_path}")
    else:
        print(f" {Fore.YELLOW}[!] Не удалось создать автозапуск автоматически.")
        print(f" {Fore.YELLOW}    Запусти вручную: python3 {os.path.basename(FILE_PATH)} --server {port}")
        print(f" {Fore.LIGHTBLACK_EX}    Подробности — в TERMUX_AUTOSTART.md")
    pause()


# ==================== 1. P2P ЧАТ ====================

RECEIVED_FILES_DIR = "kiseki_received_files"
MAX_P2P_FILE_MB = 25  # ограничение размера файла в /sendfile, чтобы не забить память на телефоне


def _send_frame(sock, cipher, obj):
    """Отправляет один JSON-объект как зашифрованный кадр с 4-байтным
    префиксом длины — так получатель всегда читает ровно одно сообщение,
    даже если TCP склеил или разбил пакеты (актуально для файлов)."""
    raw = json.dumps(obj, ensure_ascii=False).encode('utf-8')
    token = cipher.encrypt(raw)
    sock.sendall(len(token).to_bytes(4, 'big') + token)


def _recv_exact(sock, n):
    buf = b''
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


def _recv_frame(sock, cipher):
    header = _recv_exact(sock, 4)
    if header is None:
        return None
    length = int.from_bytes(header, 'big')
    token = _recv_exact(sock, length)
    if token is None:
        return None
    raw = cipher.decrypt(token)
    return json.loads(raw.decode('utf-8'))


def recv_handler(sock, peer_name="Друг", cipher=None):
    """Фоновый приём кадров P2P-чата: текст выводится как обычно, файлы
    расшифровываются и сохраняются в RECEIVED_FILES_DIR/."""
    while True:
        try:
            obj = _recv_frame(sock, cipher)
            if obj is None:
                break
        except InvalidToken:
            print(f"\n {Fore.RED}[!] Получено сообщение, которое не удалось расшифровать "
                  f"(у собеседника другой пароль)\n{Fore.GREEN}➜ {USER_NICKNAME} >> {Fore.WHITE}", end="", flush=True)
            continue
        except Exception:
            break

        kind = obj.get("type")
        if kind == "file":
            name = obj.get("name", "file.bin")
            try:
                raw_bytes = base64.b64decode(obj.get("data", ""))
                os.makedirs(RECEIVED_FILES_DIR, exist_ok=True)
                safe_name = f"{int(time.time())}_{os.path.basename(name)}"
                dest = os.path.join(RECEIVED_FILES_DIR, safe_name)
                with open(dest, "wb") as f:
                    f.write(raw_bytes)
                print(f"\n {Fore.MAGENTA}[📎] Получен файл от {peer_name}: {dest} ({len(raw_bytes)} байт)"
                      f"\n{Fore.GREEN}➜ {USER_NICKNAME} >> {Fore.WHITE}", end="", flush=True)
                log_message(f"[{peer_name}] отправил файл: {safe_name}")
                notify_message(peer_name, f"📎 файл: {name}")
            except Exception as e:
                print(f"\n {Fore.RED}[!] Не удалось сохранить входящий файл: {e}"
                      f"\n{Fore.GREEN}➜ {USER_NICKNAME} >> {Fore.WHITE}", end="", flush=True)
        else:
            text = obj.get("data", "")
            print(f"\n{bubble_in(peer_name, text)}\n{Fore.GREEN}➜ {USER_NICKNAME} >> {Fore.WHITE}", end="", flush=True)
            log_message(f"[{peer_name}]: {text}")
            notify_message(peer_name, text)


def _p2p_send_file(sock, cipher, path):
    """/sendfile путь_к_файлу — шифрует файл тем же паролем, что и текст
    чата (Fernet), и передаёт кадром типа 'file'. Простой и надёжный вариант:
    оба собеседника уже держат общий пароль сессии, поэтому отдельная
    инфраструктура публичных ключей тут не нужна."""
    path = path.strip().strip('"').strip("'")
    if not os.path.isfile(path):
        print(f" {Fore.RED}[!] Файл не найден: {path}")
        return
    size_mb = os.path.getsize(path) / (1024 * 1024)
    if size_mb > MAX_P2P_FILE_MB:
        print(f" {Fore.RED}[!] Файл слишком большой ({size_mb:.1f} МБ). Лимит — {MAX_P2P_FILE_MB} МБ.")
        return
    try:
        with open(path, "rb") as f:
            raw_bytes = f.read()
        payload = {
            "type": "file",
            "name": os.path.basename(path),
            "data": base64.b64encode(raw_bytes).decode('ascii'),
        }
        _send_frame(sock, cipher, payload)
        print(f" {Fore.GREEN}[✓] Файл отправлен и зашифрован: {os.path.basename(path)} ({len(raw_bytes)} байт).")
        log_message(f"[{USER_NICKNAME}] отправил файл: {os.path.basename(path)}")
    except Exception as e:
        print(f" {Fore.RED}[!] Не удалось отправить файл: {e}")


def _p2p_chat_loop(sock, cipher):
    """Общий цикл ввода для обеих ролей P2P-чата (сервер и клиент):
    обычный текст, /sendfile путь_к_файлу — зашифрованная передача файла,
    exit — выход."""
    while True:
        msg = input(f"{Fore.GREEN}➜ {USER_NICKNAME} >> {Fore.WHITE}").strip()
        if msg.lower() == 'exit':
            break
        if not msg:
            continue
        if msg.startswith("/sendfile "):
            _p2p_send_file(sock, cipher, msg[len("/sendfile "):])
            continue
        try:
            _send_frame(sock, cipher, {"type": "text", "data": msg})
            log_message(f"[{USER_NICKNAME}]: {msg}")
        except Exception:
            print(f" {Fore.RED}[!] Не отправлено — соединение потеряно.")


def start_chat_system():
    print_logo()
    chat_header("⚡ CRYPTO DIRECT CHAT", "P2P мессенджер по локальной сети, с шифрованием паролем")
    print()
    print(f" 1. Режим ожидания (стать сервером)")
    print(f" 2. Подключение по IP (стать клиентом)")
    print(f" 0. Назад\n")
    c = input(f"{C.ACCENT}{Style.BRIGHT} SELECT >> {Fore.WHITE}").strip()
    if c not in ("1", "2"):
        return

    passphrase = input(f" {Fore.YELLOW}[?] Пароль чата (оба вводят одинаковый, передайте лично): {Fore.WHITE}").strip()
    if not passphrase:
        print(f" {Fore.RED}[!] Без пароля шифровать нечем — отмена.")
        pause()
        return
    cipher = Fernet(derive_key(passphrase))

    if c == "1":
        print_logo()
        s_ip = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s_ip.connect(("8.8.8.8", 80))
            local_ip = s_ip.getsockname()[0]
        except Exception:
            local_ip = "127.0.0.1"
        finally:
            s_ip.close()

        print(f" {Fore.YELLOW}[*] Передай этот IP другу: {Fore.GREEN}{local_ip}")
        print(f" {Fore.MAGENTA}[*] Открытие порта {CHAT_PORT}... Ожидание друга.")
        print(f" {Fore.LIGHTBLACK_EX}(Ctrl+C — отменить ожидание и вернуться в меню)\n")

        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        conn = None
        try:
            server.bind(('0.0.0.0', CHAT_PORT))
            server.listen(1)
            conn, addr = server.accept()
            print_logo()
            chat_header("LOCAL DIRECT CHAT  🔒", f"Собеседник: {addr[0]}  │  /sendfile путь — отправить файл  │  exit")
            print()
            threading.Thread(target=recv_handler, args=(conn, "Друг", cipher), daemon=True).start()
            _p2p_chat_loop(conn, cipher)
        except KeyboardInterrupt:
            print(f"\n {Fore.YELLOW}[*] Ожидание отменено пользователем.")
            time.sleep(1)
        except OSError as e:
            if getattr(e, "errno", None) == 98 or "Address already in use" in str(e):
                print(f" {Fore.RED}[!] Порт {CHAT_PORT} уже занят (прошлый сеанс не закрылся до конца).")
                print(f" {Fore.YELLOW}Подожди 10-15 секунд и попробуй снова.")
            else:
                print(f" {Fore.RED}[!] Сетевая ошибка: {e}")
            time.sleep(2)
        except Exception as e:
            print(f" {Fore.RED}[!] Ошибка: {e}")
            time.sleep(2)
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
            try:
                server.close()
            except Exception:
                pass

    elif c == "2":
        print_logo()
        target_ip = input(f"{Fore.YELLOW} [?] Введи IP-адрес друга: {Fore.WHITE}").strip()
        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            client.connect((target_ip, CHAT_PORT))
            print_logo()
            chat_header("LOCAL DIRECT CHAT  🔒", f"Собеседник: {target_ip}  │  /sendfile путь — отправить файл  │  exit")
            print()
            threading.Thread(target=recv_handler, args=(client, "Друг", cipher), daemon=True).start()
            _p2p_chat_loop(client, cipher)
            client.close()
        except Exception as e:
            print(f" {Fore.RED}[!] Сбой соединения: {e}")
            time.sleep(2)


# ==================== 2. ГЛОБАЛЬНЫЙ ЧАТ (через интернет, комната, без IP) ====================

def global_chat():
    print_logo()
    chat_header("GLOBAL CHAT", "Анонимное общение через интернет, без IP")
    print(f" {Fore.LIGHTBLACK_EX}Оба человека вводят ОДИНАКОВОЕ имя комнаты И пароль —")
    print(f" {Fore.LIGHTBLACK_EX}и всё, IP вводить не нужно. Работает через мобильный")
    print(f" {Fore.LIGHTBLACK_EX}интернет (даже минимальный трафик подойдёт).")
    print(f" {Fore.LIGHTBLACK_EX}Ваш обычный ник тут не используется — генерируется")
    print(f" {Fore.LIGHTBLACK_EX}случайный анонимный псевдоним только для этой сессии.")
    print(f" {Fore.GREEN}Сообщения шифруются паролем — сервер видит только")
    print(f" {Fore.GREEN}нечитаемый набор символов, прочитать содержимое может")
    print(f" {Fore.GREEN}только тот, кто знает пароль. Канал приватный на двоих.\n")

    room = input(f" {Fore.YELLOW}[?] Название комнаты (придумайте вместе с собеседником): {Fore.WHITE}").strip()
    if not room:
        print(f" {Fore.RED}[!] Название комнаты не может быть пустым.")
        pause()
        return

    passphrase = input(f" {Fore.YELLOW}[?] Пароль комнаты (передайте лично, не тут): {Fore.WHITE}").strip()
    if not passphrase:
        print(f" {Fore.RED}[!] Пароль не может быть пустым — иначе шифровать нечем.")
        pause()
        return

    cipher = Fernet(derive_key(passphrase))

    # Анонимный псевдоним только для этой сессии — не связан с обычным ником
    anon_name = "Anon" + "".join(random.choices(string.digits, k=4))
    custom = input(f" {Fore.YELLOW}[?] Псевдоним для чата (пусто — {anon_name}): {Fore.WHITE}").strip()
    if custom:
        anon_name = custom

    topic = f"kiseki_room/{room}"
    # Случайный client_id, никак не связанный с личностью
    client_id = "kiseki_" + "".join(random.choices(string.ascii_lowercase + string.digits, k=10))
    client = mqtt.Client(client_id=client_id, clean_session=True)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    connected = threading.Event()
    reconnecting = threading.Event()

    def on_connect(c, userdata, flags, rc):
        if rc == 0:
            c.subscribe(topic, qos=1)
            connected.set()
            if reconnecting.is_set():
                print(f"\n {Fore.GREEN}[✓] Связь восстановлена.")
                reconnecting.clear()
        else:
            print(f"\n {Fore.RED}[!] Не удалось подключиться (код {rc}). Повтор попытки...")

    def on_disconnect(c, userdata, rc):
        connected.clear()
        if rc != 0:
            reconnecting.set()
            print(f"\n {Fore.YELLOW}[*] Связь потеряна, переподключаюсь автоматически...")

    def on_message(c, userdata, msg):
        try:
            raw = msg.payload.decode('utf-8')
            try:
                payload = cipher.decrypt(raw.encode('utf-8')).decode('utf-8')
            except InvalidToken:
                print(f"\n {Fore.RED}[!] Получено сообщение, которое не удалось расшифровать")
                print(f" {Fore.YELLOW}(у собеседника другой пароль комнаты).")
                print(f"{Fore.GREEN}➜ {anon_name} >> {Fore.WHITE}", end="", flush=True)
                return
            if payload.startswith(f"[{anon_name}]:"):
                return
            if payload.startswith("[") and "]: " in payload:
                sender, text = payload[1:].split("]: ", 1)
            else:
                sender, text = "Собеседник", payload
            print(f"\n{bubble_in(sender, text)}\n{Fore.GREEN}➜ {anon_name} >> {Fore.WHITE}", end="", flush=True)
            log_message(payload)
            notify_message(sender, text)
        except Exception:
            pass

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message

    try:
        client.connect(MQTT_BROKER, MQTT_PORT, keepalive=60)
    except Exception as e:
        print(f" {Fore.RED}[!] Не удалось подключиться: {e}")
        print(f" {Fore.YELLOW}Проверь интернет-соединение и попробуй снова.")
        pause()
        return

    client.loop_start()
    spinner_wait(connected, f"Подключение к комнате '{room}'")

    if not connected.is_set():
        print(f" {Fore.RED}[!] Долго нет ответа от сервера. Проверь интернет.")
        print(f" {Fore.YELLOW}Чат всё равно запущен и попробует подключиться в фоне.")
        time.sleep(1.5)

    print_logo()
    chat_header(f"КОМНАТА: {room}  🔒", f"Вы как: {anon_name}  │  выход — 'exit'")
    print()

    try:
        while True:
            msg = input(f"{Fore.GREEN}➜ {anon_name} >> {Fore.WHITE}").strip()
            if msg.lower() == 'exit':
                break
            if msg:
                full = f"[{anon_name}]: {msg}"
                try:
                    encrypted = cipher.encrypt(full.encode('utf-8'))
                    client.publish(topic, encrypted, qos=1)
                except Exception:
                    print(f" {Fore.RED}[!] Не отправлено — нет связи. Сообщение потеряно.")
                log_message(full)
    except KeyboardInterrupt:
        pass
    finally:
        client.loop_stop()
        try:
            client.disconnect()
        except Exception:
            pass


# ==================== 2B. ГРУППЫ / КАНАЛЫ / АДМИНКА (через свой сервер) ====================

def _print_group_line(g):
    icon = "📢" if g["group_type"] == "channel" else "👥"
    print(f"  {icon} {Fore.WHITE}{g['name']}{Fore.LIGHTBLACK_EX}  ({g['group_type']})")


def groups_menu():
    if not ensure_connected():
        return
    client = SESSION["client"]
    while True:
        print_logo()
        chat_header("ГРУППЫ И КАНАЛЫ", f"Вы вошли как {SESSION['username']}")
        result = client.request("list_groups")
        if not result.get("ok"):
            print(f" {Fore.RED}[!] {result.get('error')}")
            pause()
            return
        groups = result.get("groups", [])
        if groups:
            print(f" {Fore.CYAN}Доступные группы/каналы:\n")
            for g in groups:
                _print_group_line(g)
        else:
            print(f" {Fore.LIGHTBLACK_EX}Пока не создано ни одной группы или канала.")
        print()
        can_create = SESSION["is_owner"] or caste_rank(SESSION.get("caste", "novice")) >= CASTE_RANK["elder"]
        print(f" 1. Войти в группу/канал по имени")
        if can_create:
            print(f" 2. Создать группу")
            print(f" 3. Создать канал (пишет только владелец/админы)")
            print(f" 4. 🤖 ИИ сам создаёт группу {Fore.LIGHTBLACK_EX}│ опиши цель — название и создание сделает ИИ")
        else:
            print(f" {Fore.LIGHTBLACK_EX} 2/3/4. Создание групп/каналов — только у владельца и касты 💎 Старейшина")
        print(f" 0. Назад\n")
        c = input(f"{C.ACCENT}{Style.BRIGHT} SELECT >> {Fore.WHITE}").strip()
        if c == "1":
            name = input(f" {Fore.YELLOW}[?] Имя группы/канала: {Fore.WHITE}").strip()
            if name:
                enter_group(name)
        elif c == "2" and can_create:
            create_group(is_channel=False)
        elif c == "3" and can_create:
            create_group(is_channel=True)
        elif c == "4" and can_create:
            ai_create_group()
        elif c == "0":
            return


def create_group(is_channel):
    client = SESSION["client"]
    label = "канала" if is_channel else "группы"
    name = input(f" {Fore.YELLOW}[?] Название {label}: {Fore.WHITE}").strip()
    if not name:
        return
    result = client.request("create_group", name=name, group_type="channel" if is_channel else "group")
    if not result.get("ok"):
        print(f" {Fore.RED}[!] {result.get('error')}")
        pause()
        return
    print(f" {Fore.GREEN}[✓] Создано! Вы владелец.")
    time.sleep(1)
    enter_group(name)


def ai_create_group():
    """ИИ сам придумывает короткое название по описанию цели и сам создаёт группу —
    без ручного ввода имени. Пользователь только описывает, для чего нужна группа."""
    client = SESSION["client"]
    topic = input(f" {Fore.YELLOW}[?] Для чего нужна группа (опиши в двух словах): {Fore.WHITE}").strip()
    if not topic:
        return

    print(f" {C.ACCENT}[*] ИИ подбирает название...")
    ai_prompt = (
        "Придумай короткое название (максимум 3 слова, без кавычек и пояснений) "
        f"для группового чата на тему: {topic}"
    )
    name = ""
    try:
        query = urllib.parse.quote(ai_prompt)
        res = _AI_SESSION.get(AI_URL + query, params={"model": AI_MODEL_FAST}, timeout=AI_TIMEOUT_FAST)
        if res.status_code == 200:
            name = res.text.strip().strip('"').strip("«»").split("\n")[0][:40]
    except Exception:
        pass
    if not name:
        name = topic[:30]

    result = client.request("create_group", name=name, group_type="group")
    if not result.get("ok"):
        # имя могло совпасть с уже существующим — пробуем с уточнением
        name2 = f"{name} {random.randint(2, 999)}"
        result = client.request("create_group", name=name2, group_type="group")
        if result.get("ok"):
            name = name2
    if not result.get("ok"):
        print(f" {Fore.RED}[!] {result.get('error')}")
        pause()
        return

    print(f" {Fore.GREEN}[✓] ИИ создал группу «{name}». Вы владелец.")
    time.sleep(1)
    enter_group(name)


def enter_group(name):
    client = SESSION["client"]
    result = client.request("join_group", name=name)
    if not result.get("ok"):
        print(f" {Fore.RED}[!] {result.get('error')}")
        pause()
        return

    group_type = result.get("group_type", "group")
    role = result.get("role", "member")
    is_channel = group_type == "channel"
    can_post = role in ("owner", "admin") or SESSION["is_owner"]

    print_logo()
    subtitle = f"Вы: {SESSION['username']} ({role})  │  выход — 'exit'"
    if is_channel and not can_post:
        subtitle += "  │  только чтение"
    chat_header(f"{'КАНАЛ' if is_channel else 'ГРУППА'}: {name}", subtitle)
    print()
    for h in result.get("history", []):
        print(bubble_in(h["username"], h["text"]))
    if role in ("owner", "admin") or SESSION["is_owner"]:
        print(f"\n {Fore.LIGHTBLACK_EX}Админ-команды: /ban ник [причина], /kick ник, /unban ник,")
        print(f" {Fore.LIGHTBLACK_EX}/promote ник, /members, /history")
        print(f" {Fore.LIGHTBLACK_EX}/addbot имя_бота промт  — добавить ИИ-бота в чат")
        print(f" {Fore.LIGHTBLACK_EX}/delbot имя_бота        — удалить бота")
        print(f" {Fore.LIGHTBLACK_EX}/bots                   — список ботов в чате")
    print()

    stop_flag = threading.Event()

    def listener():
        while not stop_flag.is_set():
            try:
                ev = client.event_queue.get(timeout=0.3)
            except queue.Empty:
                continue
            if ev.get("group") not in (name, None):
                # событие для другой группы — не наше дело в этом окне
                continue
            if ev.get("type") == "message":
                print(f"\n{bubble_in(ev.get('username', '?'), ev.get('text', ''))}\n{Fore.GREEN}➜ {SESSION['username']} >> {Fore.WHITE}", end="", flush=True)
                notify_message(ev.get("username", "?"), ev.get("text", ""))
            elif ev.get("type") == "system":
                print(f"\n {Fore.MAGENTA}[*] {ev.get('text')}\n{Fore.GREEN}➜ {SESSION['username']} >> {Fore.WHITE}", end="", flush=True)

    t = threading.Thread(target=listener, daemon=True)
    t.start()

    try:
        while True:
            msg = input(f"{Fore.GREEN}➜ {SESSION['username']} >> {Fore.WHITE}").strip()
            if not msg:
                continue
            if msg.lower() == "exit":
                break

            if msg.startswith("/"):
                handle_group_command(name, msg)
                continue

            if is_channel and not can_post:
                print(f" {Fore.RED}[!] В этот канал можно только читать — писать может владелец/админы.")
                continue

            r = client.request("send_message", name=name, text=msg)
            if not r.get("ok"):
                print(f" {Fore.RED}[!] {r.get('error')}")
    finally:
        stop_flag.set()
        client.request("leave_group", name=name, timeout=3)


def handle_group_command(group_name, raw):
    client = SESSION["client"]
    parts = raw.strip().split()
    cmd = parts[0].lower()

    if cmd == "/members":
        r = client.request("list_members", name=group_name)
        if r.get("ok"):
            print(f" {Fore.CYAN}Участники:")
            for m in r.get("members", []):
                print(f"  {Fore.WHITE}{m['username']} {Fore.LIGHTBLACK_EX}— {m['role']}")
        else:
            print(f" {Fore.RED}[!] {r.get('error')}")
        return

    if cmd == "/history":
        r = client.request("get_history", name=group_name, limit=50)
        if r.get("ok"):
            for h in r.get("history", []):
                print(bubble_in(h["username"], h["text"]))
        else:
            print(f" {Fore.RED}[!] {r.get('error')}")
        return

    if cmd == "/bots":
        r = client.request("list_bots", name=group_name)
        if r.get("ok"):
            bots = r.get("bots", [])
            if bots:
                print(f" {Fore.CYAN}Боты в этом чате:")
                for b in bots:
                    print(f"  🤖 {Fore.WHITE}{b['name']} {Fore.LIGHTBLACK_EX}— {b['prompt'][:60]}")
            else:
                print(f" {Fore.LIGHTBLACK_EX}Ботов пока нет. Добавь: /addbot имя промт")
        else:
            print(f" {Fore.RED}[!] {r.get('error')}")
        return

    if cmd == "/addbot":
        if len(parts) < 2:
            print(f" {Fore.YELLOW}Использование: /addbot имя_бота [системный промт]")
            print(f" {Fore.LIGHTBLACK_EX}Пример: /addbot Ассистент Ты помогаешь с домашкой по математике")
            return
        bot_name = parts[1]
        prompt = " ".join(parts[2:]) if len(parts) > 2 else "Ты дружелюбный, полезный собеседник в чате."
        r = client.request("create_bot", name=group_name, bot_name=bot_name, prompt=prompt)
        if r.get("ok"):
            print(f" {Fore.GREEN}[✓] Бот «{bot_name}» добавлен — теперь отвечает на сообщения в чате.")
        else:
            print(f" {Fore.RED}[!] {r.get('error')}")
        return

    if cmd == "/delbot":
        if len(parts) < 2:
            print(f" {Fore.YELLOW}Использование: /delbot имя_бота")
            return
        r = client.request("remove_bot", name=group_name, bot_name=parts[1])
        if r.get("ok"):
            print(f" {Fore.GREEN}[✓] Бот удалён.")
        else:
            print(f" {Fore.RED}[!] {r.get('error')}")
        return

    if cmd in ("/ban", "/kick", "/unban", "/promote") and len(parts) < 2:
        print(f" {Fore.YELLOW}Использование: {cmd} ник [причина]")
        return

    if cmd == "/ban":
        target = parts[1]
        reason = " ".join(parts[2:]) if len(parts) > 2 else ""
        r = client.request("ban", name=group_name, target=target, reason=reason)
    elif cmd == "/kick":
        target = parts[1]
        r = client.request("kick", name=group_name, target=target)
    elif cmd == "/unban":
        target = parts[1]
        r = client.request("unban", name=group_name, target=target)
    elif cmd == "/promote":
        target = parts[1]
        r = client.request("promote", name=group_name, target=target)
    else:
        print(f" {Fore.YELLOW}Неизвестная команда. Доступно: /ban /kick /unban /promote /members /history /addbot /delbot /bots")
        return

    if r.get("ok"):
        print(f" {Fore.GREEN}[✓] Готово.")
    else:
        print(f" {Fore.RED}[!] {r.get('error')}")


def global_admin_ban():
    """Бан по всему серверу — доступен только владельцу сервера (первому зарегистрированному)."""
    if not ensure_connected():
        return
    if not SESSION["is_owner"]:
        print(f" {Fore.RED}[!] Эта функция доступна только владельцу сервера.")
        pause()
        return
    client = SESSION["client"]
    print_logo()
    chat_header("ГЛОБАЛЬНЫЙ БАН", "Забанить пользователя на всём сервере целиком")
    target = input(f" {Fore.YELLOW}[?] Имя пользователя: {Fore.WHITE}").strip()
    if not target:
        return
    reason = input(f" {Fore.YELLOW}[?] Причина (необязательно): {Fore.WHITE}").strip()
    r = client.request("global_ban", target=target, reason=reason)
    if r.get("ok"):
        print(f" {Fore.GREEN}[✓] {target} забанен(а) на всём сервере.")
    else:
        print(f" {Fore.RED}[!] {r.get('error')}")
    pause()


# ==================== ONLINE LIST (кто в сети / кто зарегистрирован) ====================

def online_list():
    if not ensure_connected():
        return
    client = SESSION["client"]
    print_logo()
    chat_header("ONLINE LIST", "Кто зарегистрирован, кто в сети, кто офлайн")

    online_res = client.request("list_online")
    online_names = {}
    if online_res.get("ok"):
        for u in online_res.get("online", []):
            online_names[u["username"]] = u

    users_res = client.request("list_users")
    if not users_res.get("ok"):
        print(f" {Fore.RED}[!] {users_res.get('error')}")
        pause()
        return

    users = users_res.get("users", [])
    users.sort(key=lambda u: (not u["online"], -caste_rank(u["caste"], u["is_owner"]), u["username"].lower()))

    print()
    for u in users:
        dot = f"{C.OK}●{Fore.RESET}" if u["online"] else f"{Fore.LIGHTBLACK_EX}○{Fore.RESET}"
        label = caste_label(u["caste"], u["is_owner"])
        me = f" {C.MUTED}(это вы)" if u["username"] == SESSION["username"] else ""
        status = f"{C.OK}в сети" if u["online"] else f"{Fore.LIGHTBLACK_EX}не в сети"
        print(f"  {dot} {Fore.WHITE}{u['username'].ljust(16)} {C.MUTED}│ {label.ljust(16)} {C.MUTED}│ {status}{me}")
    print(f"\n {C.MUTED}Всего: {len(users)}  │  в сети: {sum(1 for u in users if u['online'])}")
    pause()


# ==================== ПРИГЛАШЕНИЯ (доступны Доверенным/Старейшинам/Владельцу) ====================

def invites_menu():
    if not ensure_connected():
        return
    my_caste = SESSION.get("caste", "novice")
    if not SESSION["is_owner"] and CASTE_INVITE_QUOTA.get(my_caste, 0) == 0:
        print(f" {Fore.RED}[!] Ваша каста ({caste_label(my_caste)}) не может выпускать приглашения.")
        print(f" {Fore.LIGHTBLACK_EX}Попросите владельца повысить вас до Доверенного или Старейшины.")
        pause()
        return
    client = SESSION["client"]
    while True:
        print_logo()
        chat_header("МОИ ПРИГЛАШЕНИЯ", f"Каста: {caste_label(my_caste, SESSION['is_owner'])}")
        r = client.request("list_invites")
        if r.get("ok"):
            invites = r.get("invites", [])
            if invites:
                print(f" {Fore.CYAN}Код             │ Каста        │ Исп.  │ Статус")
                for inv in invites:
                    status = f"{C.OK}активен" if inv["active"] else f"{Fore.LIGHTBLACK_EX}закрыт"
                    print(f"  {Fore.WHITE}{inv['code'].ljust(15)} {C.MUTED}│ {caste_label(inv['caste_grant']).ljust(12)} {C.MUTED}│ "
                          f"{inv['uses']}/{inv['max_uses']}   │ {status}")
            else:
                print(f" {Fore.LIGHTBLACK_EX}Приглашений пока нет.")
        print()
        print(f" 1. Создать код приглашения")
        print(f" 2. Отозвать код")
        print(f" 0. Назад\n")
        c = input(f"{C.ACCENT}{Style.BRIGHT} SELECT >> {Fore.WHITE}").strip()
        if c == "1":
            allowed_castes = CASTE_ORDER if SESSION["is_owner"] else CASTE_ORDER[:CASTE_RANK.get(my_caste, 0)]
            print(f" {Fore.YELLOW}Доступные касты для выдачи: {', '.join(caste_label(x) for x in allowed_castes) or '—'}")
            grant = input(f" {Fore.YELLOW}[?] Какую касту дать приглашённому (novice/trusted/elder, пусто — novice): {Fore.WHITE}").strip() or "novice"
            kwargs = {"caste_grant": grant}
            if SESSION["is_owner"]:
                mu = input(f" {Fore.YELLOW}[?] Макс. использований (пусто — 1): {Fore.WHITE}").strip()
                if mu.isdigit():
                    kwargs["max_uses"] = int(mu)
                exp = input(f" {Fore.YELLOW}[?] Срок действия в часах (пусто — бессрочно): {Fore.WHITE}").strip()
                if exp.replace('.', '', 1).isdigit():
                    kwargs["expires_hours"] = float(exp)
            r = client.request("create_invite", **kwargs)
            if r.get("ok"):
                print(f"\n {Fore.GREEN}[✓] Код создан: {Fore.WHITE}{Style.BRIGHT}{r.get('code')}")
                print(f" {C.MUTED}Передай его человеку — при регистрации это и есть код приглашения.")
            else:
                print(f" {Fore.RED}[!] {r.get('error')}")
            pause()
        elif c == "2":
            code = input(f" {Fore.YELLOW}[?] Код для отзыва: {Fore.WHITE}").strip()
            if code:
                r = client.request("revoke_invite", code=code)
                if r.get("ok"):
                    print(f" {Fore.GREEN}[✓] Код отозван.")
                else:
                    print(f" {Fore.RED}[!] {r.get('error')}")
                pause()
        elif c == "0":
            return


# ==================== ПАНЕЛЬ ВЛАДЕЛЬЦА: КАСТЫ И СЕРВЕР ====================

def caste_admin_panel():
    """Расширенная админка, доступная только владельцу: смена каст, полный
    список приглашений всех пользователей, статистика сервера, рассылка
    объявлений и экстренное отключение сессии без бана."""
    if not ensure_connected():
        return
    if not SESSION["is_owner"]:
        print(f" {Fore.RED}[!] Панель управления кастами доступна только владельцу сервера.")
        pause()
        return
    client = SESSION["client"]
    while True:
        print_logo()
        chat_header("👑 ПАНЕЛЬ ВЛАДЕЛЬЦА", "Касты, приглашения, статистика, рассылки")
        print(f" 1. Список пользователей и каст")
        print(f" 2. Изменить касту пользователя")
        print(f" 3. Все приглашения (всех пользователей)")
        print(f" 4. Отозвать чужое приглашение")
        print(f" 5. Статистика сервера")
        print(f" 6. Объявление всем в сети (broadcast)")
        print(f" 7. Отключить сессию пользователя (без бана)")
        print(f" 0. Назад\n")
        c = input(f"{C.ACCENT}{Style.BRIGHT} SELECT >> {Fore.WHITE}").strip()

        if c == "1":
            online_list()
        elif c == "2":
            target = input(f" {Fore.YELLOW}[?] Имя пользователя: {Fore.WHITE}").strip()
            print(f" {Fore.YELLOW}Касты: {', '.join(caste_label(x) for x in CASTE_ORDER)}")
            new_caste = input(f" {Fore.YELLOW}[?] Новая каста (novice/trusted/elder): {Fore.WHITE}").strip()
            if target and new_caste:
                r = client.request("set_caste", target=target, caste=new_caste)
                if r.get("ok"):
                    print(f" {Fore.GREEN}[✓] Каста {target} изменена на {caste_label(new_caste)}.")
                else:
                    print(f" {Fore.RED}[!] {r.get('error')}")
                pause()
        elif c == "3":
            r = client.request("list_invites")
            print_logo()
            chat_header("ВСЕ ПРИГЛАШЕНИЯ")
            if r.get("ok"):
                invites = r.get("invites", [])
                if invites:
                    for inv in invites:
                        status = f"{C.OK}активен" if inv["active"] else f"{Fore.LIGHTBLACK_EX}закрыт"
                        print(f"  {Fore.WHITE}{inv['code'].ljust(15)} {C.MUTED}│ создал: {inv['creator'].ljust(12)} │ "
                              f"каста: {caste_label(inv['caste_grant']).ljust(12)} │ {inv['uses']}/{inv['max_uses']} │ {status}")
                else:
                    print(f" {Fore.LIGHTBLACK_EX}Приглашений ещё не выпускали.")
            else:
                print(f" {Fore.RED}[!] {r.get('error')}")
            pause()
        elif c == "4":
            code = input(f" {Fore.YELLOW}[?] Код для отзыва: {Fore.WHITE}").strip()
            if code:
                r = client.request("revoke_invite", code=code)
                print(f" {Fore.GREEN}[✓] Отозван." if r.get("ok") else f" {Fore.RED}[!] {r.get('error')}")
                pause()
        elif c == "5":
            r = client.request("server_stats")
            print_logo()
            chat_header("СТАТИСТИКА СЕРВЕРА")
            if r.get("ok"):
                uptime = datetime.timedelta(seconds=int(r.get("uptime_seconds", 0)))
                print(f" {Fore.GREEN}Пользователей всего: {Fore.WHITE}{r.get('users_total')}")
                print(f" {Fore.GREEN}Сейчас в сети:       {Fore.WHITE}{r.get('online_now')}")
                print(f" {Fore.GREEN}Групп/каналов:       {Fore.WHITE}{r.get('groups_total')}")
                print(f" {Fore.GREEN}Сообщений всего:     {Fore.WHITE}{r.get('messages_total')}")
                print(f" {Fore.GREEN}Активных приглашений:{Fore.WHITE}{r.get('invites_active')}")
                print(f" {Fore.GREEN}Аптайм сервера:      {Fore.WHITE}{uptime}")
                print(f"\n {Fore.CYAN}По кастам:")
                for k, v in (r.get("by_caste") or {}).items():
                    print(f"  {Fore.WHITE}{caste_label(k, k == 'owner')}: {v}")
            else:
                print(f" {Fore.RED}[!] {r.get('error')}")
            pause()
        elif c == "6":
            text = input(f" {Fore.YELLOW}[?] Текст объявления: {Fore.WHITE}").strip()
            if text:
                r = client.request("broadcast", text=text)
                if r.get("ok"):
                    print(f" {Fore.GREEN}[✓] Разослано {r.get('reached')} онлайн-пользователям.")
                else:
                    print(f" {Fore.RED}[!] {r.get('error')}")
                pause()
        elif c == "7":
            target = input(f" {Fore.YELLOW}[?] Имя пользователя для отключения: {Fore.WHITE}").strip()
            if target:
                r = client.request("kick_session", target=target)
                if r.get("ok"):
                    print(f" {Fore.GREEN}[✓] Сессия завершена." if r.get("disconnected") else f" {Fore.YELLOW}[*] Пользователь не в сети.")
                else:
                    print(f" {Fore.RED}[!] {r.get('error')}")
                pause()
        elif c == "0":
            return


# ==================== БЕЛЫЙ СПИСОК (кто может писать в группах/каналах) ====================

def whitelist_panel():
    """Владелец включает режим белого списка для групп/каналов на своём
    сервере и управляет тем, кто в него входит. Если список выключен —
    все пишут по обычным правилам каст/ролей, как и раньше. Общий чат и
    P2P-чат (Стена 1) через этот сервер не идут — на них список не влияет."""
    if not ensure_connected():
        return
    if not SESSION["is_owner"]:
        print(f" {Fore.RED}[!] Белым списком управляет только владелец.")
        pause()
        return
    client = SESSION["client"]
    while True:
        print_logo()
        r = client.request("whitelist_list")
        enabled = r.get("enabled", False) if r.get("ok") else False
        state = f"{C.OK}ВКЛЮЧЁН" if enabled else f"{Fore.LIGHTBLACK_EX}выключен"
        chat_header("🛡 БЕЛЫЙ СПИСОК", f"Режим сейчас: {state}")
        if r.get("ok"):
            entries = r.get("whitelist", [])
            if entries:
                print(f" {Fore.CYAN}В списке:")
                for e in entries:
                    print(f"  {Fore.WHITE}{e['username']}  {C.MUTED}(добавил: {e['added_by']})")
            else:
                print(f" {Fore.LIGHTBLACK_EX}Список пока пуст.")
        print()
        print(f" 1. {'Выключить' if enabled else 'Включить'} белый список")
        print(f" 2. Добавить пользователя")
        print(f" 3. Убрать пользователя")
        print(f" 0. Назад\n")
        c = input(f"{C.ACCENT}{Style.BRIGHT} SELECT >> {Fore.WHITE}").strip()
        if c == "1":
            r2 = client.request("toggle_whitelist", enabled=not enabled)
            if r2.get("ok"):
                print(f" {Fore.GREEN}[✓] Режим {'включён' if r2.get('enabled') else 'выключен'}.")
            else:
                print(f" {Fore.RED}[!] {r2.get('error')}")
            pause()
        elif c == "2":
            username = input(f" {Fore.YELLOW}[?] Имя пользователя: {Fore.WHITE}").strip()
            if username:
                r2 = client.request("whitelist_add", username=username)
                print(f" {Fore.GREEN}[✓] Добавлен." if r2.get("ok") else f" {Fore.RED}[!] {r2.get('error')}")
                pause()
        elif c == "3":
            username = input(f" {Fore.YELLOW}[?] Имя пользователя: {Fore.WHITE}").strip()
            if username:
                r2 = client.request("whitelist_remove", username=username)
                print(f" {Fore.GREEN}[✓] Убран." if r2.get("ok") else f" {Fore.RED}[!] {r2.get('error')}")
                pause()
        elif c == "0":
            return


# ==================== СПРАВОЧНИК ВЛАДЕЛЬЦА (только для тебя, Стена 3) ====================

def owner_reference():
    """Статичная памятка: всё, что доступно владельцу — и на уровне меню,
    и в виде слэш-команд внутри группового чата."""
    print_logo()
    chat_header("📖 СПРАВОЧНИК ВЛАДЕЛЬЦА", "Полный список твоих команд и возможностей")

    print(f"\n {C.ACCENT}{Style.BRIGHT}👑 ПАНЕЛЬ ВЛАДЕЛЬЦА (Стена 3)")
    print(f"  {Fore.WHITE}Касты и админка{C.MUTED} — список пользователей, смена касты, все")
    print(f"  {C.MUTED}приглашения, статистика сервера, рассылка, отключение сессии")
    print(f"  {Fore.WHITE}Глобальный бан{C.MUTED} — бан по всему серверу целиком")
    print(f"  {Fore.WHITE}Белый список{C.MUTED} — вкл/выкл + кто может писать в группы/каналы")
    print(f"  {Fore.WHITE}AI SELF-EDIT{C.MUTED} — ИИ меняет код тулки без подтверждения")
    print(f"  {Fore.WHITE}START LOCAL SERVER{C.MUTED} — поднять сервер 24/7 + автозапуск")
    print(f"  {Fore.WHITE}ONLINE LIST{C.MUTED} — кто в сети / кто зарегистрирован")
    print(f"  {Fore.WHITE}MY INVITES{C.MUTED} — код приглашения любой касты, без ограничений")

    print(f"\n {C.ACCENT}{Style.BRIGHT}🏷 КАСТЫ (кому что можно)")
    print(f"  {Fore.WHITE}🔰 Новичок{C.MUTED}     — только чат и базовые инструменты, 0 приглашений")
    print(f"  {Fore.WHITE}⭐ Доверенный{C.MUTED}  — 1 активное приглашение")
    print(f"  {Fore.WHITE}💎 Старейшина{C.MUTED}  — создаёт группы/каналы, до 3 приглашений")
    print(f"  {Fore.WHITE}👑 Владелец{C.MUTED}    — ты; вне каст, полный доступ всегда")
    print(f"  {C.MUTED}Меняешь касту через: Панель владельца → Изменить касту пользователя")

    print(f"\n {C.ACCENT}{Style.BRIGHT}⌨️  КОМАНДЫ ВНУТРИ ГРУППЫ/КАНАЛА (вводятся прямо в чате)")
    print(f"  {Fore.WHITE}/ban <ник> [причина]{C.MUTED}   — забанить в этой группе")
    print(f"  {Fore.WHITE}/unban <ник>{C.MUTED}           — снять бан")
    print(f"  {Fore.WHITE}/kick <ник>{C.MUTED}            — выгнать (без бана)")
    print(f"  {Fore.WHITE}/promote <ник>{C.MUTED}         — сделать админом группы")
    print(f"  {Fore.WHITE}/members{C.MUTED}               — список участников")
    print(f"  {Fore.WHITE}/history{C.MUTED}               — история сообщений")
    print(f"  {Fore.WHITE}/addbot /delbot /bots{C.MUTED}  — ИИ-боты в группе")

    print(f"\n {C.ACCENT}{Style.BRIGHT}💾 НАДЁЖНОСТЬ")
    print(f"  {C.MUTED}Все пользователи, группы, сообщения, приглашения и баны хранятся")
    print(f"  {C.MUTED}в файле kiseki_server.db — переживают перезапуск и не теряются.")
    print(f"  {C.MUTED}START LOCAL SERVER сам чинит автозапуск и перезапускает сервер")
    print(f"  {C.MUTED}при падении — вручную ничего поднимать не нужно.")
    pause()


# ==================== 3. ИИ-ПОМОЩНИК (облачный, бесплатный, без ключей) ====================

def ai_assistant_core():
    print_logo()
    chat_header("⚡ KISEKI AI CORE", "Отвечает на вопросы, помогает с кодом и текстом  │  выход — 'exit'")
    print()

    history = ""
    while True:
        prompt = input(f" {Fore.GREEN}SYS_INPUT » {Fore.WHITE}").strip()
        if not prompt or prompt.lower() == 'exit':
            break
        try:
            query = urllib.parse.quote(history + prompt)
            res = _AI_SESSION.get(AI_URL + query, params={"model": AI_MODEL_FAST}, timeout=AI_TIMEOUT_FAST)
            if res.status_code == 200:
                answer = res.text.strip()
                print(f" {Fore.LIGHTBLACK_EX}────────────────────────────────────────────────")
                print(f" {Fore.GREEN}AI » {Fore.WHITE}{answer}\n")
                history = f"{prompt}\n{answer}\n"
            else:
                print(f" {Fore.RED}[!] Ошибка сервера. Код: {res.status_code}")
        except Exception as e:
            print(f" {Fore.RED}[!] Ошибка соединения с ИИ: {e}")
            print(f" {Fore.YELLOW}Проверь интернет-подключение.")


# ==================== 4. AI SELF-EDIT (ИИ сам меняет код тулки) ====================

FILE_PATH = os.path.abspath(__file__)


def ai_self_edit():
    print_logo()
    chat_header("AI SELF-EDIT", "ИИ меняет код тулки сам, без подтверждения")
    print(f" {Fore.YELLOW}Как это работает:")
    print(f" {Fore.LIGHTBLACK_EX}1. Опиши, что изменить или добавить в код")
    print(f" {Fore.LIGHTBLACK_EX}2. ИИ перепишет файл и применит изменения сам")
    print(f" {Fore.LIGHTBLACK_EX}3. Перед перезаписью автоматически делается бэкап")
    print(f" {Fore.LIGHTBLACK_EX}4. Если ИИ выдаст нерабочий код — он НЕ применится,")
    print(f" {Fore.LIGHTBLACK_EX}   старая рабочая версия останется как есть")
    print(f" {Fore.RED}Бесплатный ИИ слабый — для больших сложных правок часто")
    print(f" {Fore.RED}не справляется. Для важных изменений лучше проси в чате.\n")

    prompt = input(f" {Fore.YELLOW}[?] Что изменить в коде тулки?: {Fore.WHITE}").strip()
    if not prompt:
        return

    try:
        with open(FILE_PATH, 'r', encoding='utf-8') as f:
            current_code = f.read()
    except Exception as e:
        print(f" {Fore.RED}[!] Не удалось прочитать файл: {e}")
        pause()
        return

    system_instruction = (
        "Ты редактируешь Python-скрипт. Тебе дан полный код и запрос на изменение. "
        "Выдай ПОЛНЫЙ обновлённый код файла целиком, без сокращений и пропусков. "
        "В ответе только валидный код Python, без пояснений, без markdown-разметки типа ```python."
    )

    print(f"\n {Fore.MAGENTA}[*] Отправка запроса в ИИ...")
    try:
        full_prompt = f"{system_instruction}\n\nТекущий код:\n{current_code}\n\nЗапрос: {prompt}"
        query = urllib.parse.quote(full_prompt)
        res = _AI_SESSION.get(AI_URL + query, timeout=90)
    except Exception as e:
        print(f" {Fore.RED}[!] Ошибка соединения с ИИ: {e}")
        pause()
        return

    if res.status_code != 200:
        print(f" {Fore.RED}[!] Ошибка сервера ИИ. Код: {res.status_code}")
        pause()
        return

    new_code = res.text.strip()
    if new_code.startswith("```python"):
        new_code = new_code[len("```python"):]
    if new_code.startswith("```"):
        new_code = new_code[3:]
    if new_code.endswith("```"):
        new_code = new_code[:-3]
    new_code = new_code.strip()

    # Проверка синтаксиса перед применением — не даём сломать файл
    try:
        ast.parse(new_code)
    except SyntaxError as e:
        print(f" {Fore.RED}[!] ИИ выдал нерабочий код (ошибка синтаксиса: {e}).")
        print(f" {Fore.YELLOW}Изменения НЕ применены, старая версия работает как прежде.")
        pause()
        return

    if len(new_code) < len(current_code) * 0.5:
        print(f" {Fore.RED}[!] ИИ выдал подозрительно короткий код (похоже на обрыв).")
        print(f" {Fore.YELLOW}Изменения НЕ применены на всякий случай.")
        pause()
        return

    # Бэкап перед перезаписью
    backup_name = FILE_PATH + f".bak_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}"
    try:
        shutil.copy2(FILE_PATH, backup_name)
    except Exception as e:
        print(f" {Fore.RED}[!] Не удалось сделать бэкап: {e}. Отмена ради безопасности.")
        pause()
        return

    try:
        with open(FILE_PATH, 'w', encoding='utf-8') as f:
            f.write(new_code)
    except Exception as e:
        print(f" {Fore.RED}[!] Ошибка записи: {e}")
        pause()
        return

    print(f" {Fore.GREEN}[✓] Код обновлён! Бэкап сохранён: {os.path.basename(backup_name)}")
    print(f" {Fore.MAGENTA}[*] Перезапуск тулки через 2 секунды...")
    time.sleep(2)

    try:
        os.execv(sys.executable, [sys.executable, FILE_PATH])
    except Exception as e:
        print(f" {Fore.RED}[!] Автоперезапуск не удался: {e}")
        print(f" {Fore.YELLOW}Запусти вручную: lika")
        sys.exit()


# ==================== 5. IP INFO ====================

def ip_info():
    print_logo()
    chat_header("⚡ IP INFO LOOKUP")
    ip = input(f" {Fore.YELLOW}[?] Введите IP (пусто — свой): {Fore.WHITE}").strip()
    url = f"http://ip-api.com/json/{ip}" if ip else "http://ip-api.com/json/"
    try:
        res = requests.get(url, timeout=5).json()
        if res.get("status") == "success":
            print(f"\n {Fore.GREEN}IP:       {Fore.WHITE}{res.get('query')}")
            print(f" {Fore.GREEN}Страна:   {Fore.WHITE}{res.get('country')}")
            print(f" {Fore.GREEN}Город:    {Fore.WHITE}{res.get('city')}")
            print(f" {Fore.GREEN}Провайдер:{Fore.WHITE}{res.get('isp')}")
        else:
            print(f" {Fore.RED}[!] Не удалось получить данные.")
    except Exception as e:
        print(f" {Fore.RED}[!] Ошибка связи: {e}")
    pause()


# ==================== КОНВЕРТЕР ВАЛЮТ ====================

def currency_exchange():
    """/exchange 100 USD RUB — бесплатный курс через exchangerate.host,
    без ключей и регистрации."""
    print_logo()
    chat_header("💱 КОНВЕРТЕР ВАЛЮТ", "Формат: 100 USD RUB")
    raw = input(f" {Fore.YELLOW}Сумма и валюты: {Fore.WHITE}").strip()
    parts = raw.split()
    if len(parts) != 3:
        print(f" {Fore.RED}[!] Формат: СУММА ИЗ В, например: 100 USD RUB")
        pause()
        return
    try:
        amount = float(parts[0])
    except ValueError:
        print(f" {Fore.RED}[!] Сумма должна быть числом.")
        pause()
        return
    frm, to = parts[1].upper(), parts[2].upper()
    try:
        res = requests.get(
            "https://api.exchangerate.host/convert",
            params={"from": frm, "to": to, "amount": amount},
            timeout=8,
        ).json()
        result = res.get("result")
        if result is None:
            raise ValueError("сервис не вернул результат")
        print(f"\n {Fore.GREEN}{amount} {frm} = {Fore.WHITE}{round(result, 2)} {to}")
    except Exception as e:
        print(f" {Fore.RED}[!] Не удалось получить курс: {e}")
    pause()


# ==================== ГЕНЕРАТОР QR-КОДОВ ====================

def qr_generator():
    print_logo()
    chat_header("🔲 ГЕНЕРАТОР QR-КОДОВ")
    if not HAS_QRCODE:
        print(f" {Fore.RED}[!] Не установлена библиотека qrcode.")
        c = input(f" {Fore.YELLOW}[?] Установить сейчас? (y/n): {Fore.WHITE}").strip().lower()
        if c == "y":
            print(f" {Fore.CYAN}[*] Устанавливаю qrcode...")
            try:
                subprocess.run([sys.executable, "-m", "pip", "install", "qrcode[pil]"], check=True)
                print(f" {Fore.GREEN}[✓] Готово. Перезапустите kiseki, чтобы применить изменения.")
            except Exception as e:
                print(f" {Fore.RED}[!] Установка не удалась: {e}")
        pause()
        return
    text = input(f" {Fore.YELLOW}Текст или ссылка для QR-кода: {Fore.WHITE}").strip()
    if not text:
        return
    try:
        img = qrcode.make(text)
        fname = f"kiseki_qr_{int(time.time())}.png"
        img.save(fname)
        print(f" {Fore.GREEN}[✓] Сохранено: {fname}")
    except Exception as e:
        print(f" {Fore.RED}[!] Ошибка создания QR-кода: {e}")
    pause()


# ==================== ТРАНСЛИТЕРАЦИЯ ====================

_TRANSLIT_MAP = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'e',
    'ж': 'zh', 'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm',
    'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u',
    'ф': 'f', 'х': 'kh', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'sch',
    'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya',
}


def translit_text(text):
    """/translit "текст" — переводит кириллицу в латиницу по словарю,
    сохраняя регистр первой буквы каждого слога."""
    out = []
    for ch in text:
        low = ch.lower()
        if low in _TRANSLIT_MAP:
            t = _TRANSLIT_MAP[low]
            out.append(t.capitalize() if ch.isupper() and t else t)
        else:
            out.append(ch)
    return "".join(out)


def transliteration_tool():
    print_logo()
    chat_header("🔤 ТРАНСЛИТЕРАЦИЯ", "Кириллица → латиница")
    text = input(f" {Fore.YELLOW}Текст: {Fore.WHITE}").strip()
    if text:
        print(f"\n {Fore.GREEN}Результат: {Fore.WHITE}{translit_text(text)}")
    pause()


# ==================== 6. ГЕНЕРАТОР ПАРОЛЕЙ ====================

def password_generator():
    print_logo()
    chat_header("⚡ PASSWORD GENERATOR")
    try:
        length = int(input(f" {Fore.YELLOW}[?] Длина пароля (по умолчанию 16): {Fore.WHITE}") or 16)
    except ValueError:
        length = 16
    chars = string.ascii_letters + string.digits + "!@#$%^&*()_+-="
    pwd = "".join(random.choice(chars) for _ in range(length))
    print(f"\n {Fore.GREEN}Пароль: {Fore.WHITE}{pwd}")
    pause()


# ==================== 7. BASE64 ENCODER/DECODER ====================

def base64_tool():
    print_logo()
    chat_header("⚡ BASE64 ENCODE / DECODE")
    print(f" 1. Закодировать текст")
    print(f" 2. Раскодировать текст")
    print(f" 0. Назад\n")
    c = input(f"{C.ACCENT}{Style.BRIGHT} SELECT >> {Fore.WHITE}").strip()
    if c == "1":
        text = input(f" {Fore.YELLOW}Текст: {Fore.WHITE}")
        encoded = base64.b64encode(text.encode('utf-8')).decode('utf-8')
        print(f"\n {Fore.GREEN}Результат: {Fore.WHITE}{encoded}")
        pause()
    elif c == "2":
        text = input(f" {Fore.YELLOW}Base64: {Fore.WHITE}")
        try:
            decoded = base64.b64decode(text.encode('utf-8')).decode('utf-8')
            print(f"\n {Fore.GREEN}Результат: {Fore.WHITE}{decoded}")
        except Exception as e:
            print(f"\n {Fore.RED}[!] Ошибка декодирования: {e}")
        pause()


# ==================== 8. СЛУЧАЙНОСТИ (монетка / кубик) ====================

def random_tools():
    print_logo()
    chat_header("⚡ RANDOM TOOLS")
    print(f" 1. Подбросить монетку")
    print(f" 2. Бросить кубик (1-6)")
    print(f" 3. Случайное число в диапазоне")
    print(f" 0. Назад\n")
    c = input(f"{C.ACCENT}{Style.BRIGHT} SELECT >> {Fore.WHITE}").strip()
    if c == "1":
        print(f"\n {Fore.GREEN}Результат: {Fore.WHITE}{random.choice(['ОРЁЛ', 'РЕШКА'])}")
        pause()
    elif c == "2":
        print(f"\n {Fore.GREEN}Результат: {Fore.WHITE}{random.randint(1, 6)}")
        pause()
    elif c == "3":
        try:
            a = int(input(f" {Fore.YELLOW}От: {Fore.WHITE}"))
            b = int(input(f" {Fore.YELLOW}До: {Fore.WHITE}"))
            print(f"\n {Fore.GREEN}Результат: {Fore.WHITE}{random.randint(a, b)}")
        except ValueError:
            print(f" {Fore.RED}[!] Введите числа.")
        pause()


# ==================== 9. SYSTEM INFO ====================

def system_info():
    print_logo()
    chat_header("⚡ SYSTEM INFO")
    print(f" {Fore.GREEN}ОС:        {Fore.WHITE}{platform.system()} {platform.release()}")
    print(f" {Fore.GREEN}Python:    {Fore.WHITE}{platform.python_version()}")
    print(f" {Fore.GREEN}Устройство:{Fore.WHITE}{platform.machine()}")
    print(f" {Fore.GREEN}Ник:       {Fore.WHITE}{USER_NICKNAME}")
    print(f" {Fore.GREEN}Лог чата:  {Fore.WHITE}{'включен' if LOG_CHAT else 'выключен'}")
    print(f" {Fore.GREEN}Уведомления:{Fore.WHITE}{'включены' if NOTIFY_ON_MESSAGE else 'выключены'}")
    pause()


# ==================== 10. СМЕНА НИКА ====================

def change_nick():
    global USER_NICKNAME
    print_logo()
    chat_header("⚡ CONFIG IDENTITY")
    new_n = input(f" NEW_NICKNAME >> {Fore.WHITE}").strip()
    if new_n:
        USER_NICKNAME = new_n


# ==================== 11. ЛОГИРОВАНИЕ ЧАТА ====================

def toggle_logging():
    global LOG_CHAT
    LOG_CHAT = not LOG_CHAT
    print_logo()
    state = "ВКЛЮЧЕНО" if LOG_CHAT else "ВЫКЛЮЧЕНО"
    print(f" {Fore.GREEN}[✓] Логирование чата: {state}")
    if LOG_CHAT:
        print(f" {Fore.LIGHTBLACK_EX}Файл: {LOG_FILE}")
    pause()


# ==================== 12. ВИБРАЦИЯ/УВЕДОМЛЕНИЯ ====================

def toggle_notify():
    global NOTIFY_ON_MESSAGE
    NOTIFY_ON_MESSAGE = not NOTIFY_ON_MESSAGE
    print_logo()
    state = "ВКЛЮЧЕНО" if NOTIFY_ON_MESSAGE else "ВЫКЛЮЧЕНО"
    print(f" {Fore.GREEN}[✓] Вибрация + уведомления на сообщения: {state}")
    if NOTIFY_ON_MESSAGE:
        print(f" {Fore.LIGHTBLACK_EX}Нужен пакет termux-api и приложение Termux:API.")
        print(f" {Fore.LIGHTBLACK_EX}Установка: pkg install termux-api")
    pause()


# ==================== НОВЫЕ ФИШКИ РАБОЧЕГО ПРОСТРАНСТВА ====================

NOTES_FILE = "kiseki_notes.enc"


def _countdown(seconds, label):
    """Общий счётчик обратного отсчёта для фокус-таймера."""
    end = time.time() + seconds
    while time.time() < end:
        remain = int(end - time.time())
        m, s = divmod(remain, 60)
        sys.stdout.write(f"\r {Fore.MAGENTA}{label}: {m:02d}:{s:02d}   ")
        sys.stdout.flush()
        time.sleep(1)
    sys.stdout.write("\r" + " " * 40 + "\r")
    sys.stdout.flush()


def notes_vault():
    """Личный зашифрованный блокнот. Заметки хранятся локально в файле,
    зашифрованные паролем, который вводит сам пользователь (не связан с
    паролем от сервера — так надёжнее)."""
    print_logo()
    chat_header("🗒 ЗАШИФРОВАННЫЕ ЗАМЕТКИ", "Личный блокнот, зашифрован твоим паролем")
    passphrase = input(f" {Fore.YELLOW}Пароль от заметок: {Fore.WHITE}").strip()
    if not passphrase:
        return
    fernet = Fernet(derive_key(passphrase))
    print(f" 1. Написать новую заметку")
    print(f" 2. Прочитать заметки")
    print(f" 0. Назад\n")
    c = input(f"{C.ACCENT}{Style.BRIGHT} SELECT >> {Fore.WHITE}").strip()
    if c == "1":
        text = input(f" {Fore.YELLOW}Текст заметки: {Fore.WHITE}").strip()
        if not text:
            return
        entry = f"[{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}] {text}"
        token = fernet.encrypt(entry.encode('utf-8'))
        try:
            with open(NOTES_FILE, "ab") as f:
                f.write(token + b"\n")
            print(f" {Fore.GREEN}[✓] Заметка сохранена и зашифрована.")
        except Exception as e:
            print(f" {Fore.RED}[!] Ошибка сохранения: {e}")
        pause()
    elif c == "2":
        if not os.path.exists(NOTES_FILE):
            print(f" {Fore.YELLOW}[*] Заметок пока нет.")
            pause()
            return
        print()
        try:
            with open(NOTES_FILE, "rb") as f:
                lines = [l for l in f.read().splitlines() if l.strip()]
            if not lines:
                print(f" {Fore.YELLOW}[*] Заметок пока нет.")
            for line in lines:
                try:
                    plain = fernet.decrypt(line).decode('utf-8')
                    print(f" {Fore.CYAN}• {Fore.WHITE}{plain}")
                except InvalidToken:
                    print(f" {Fore.RED}[!] Неверный пароль — не могу расшифровать заметки.")
                    break
        except Exception as e:
            print(f" {Fore.RED}[!] Ошибка чтения: {e}")
        pause()


def focus_timer():
    """Фокус-таймер (Pomodoro) прямо в терминале — циклы работа/отдых
    с вибро-уведомлением по окончании (если доступен Termux:API)."""
    print_logo()
    chat_header("⏱ ФОКУС-ТАЙМЕР", "Циклы работа/отдых │ Ctrl+C — прервать")
    try:
        work_raw = input(f" {Fore.YELLOW}Минут работы (Enter — 25): {Fore.WHITE}").strip()
        rest_raw = input(f" {Fore.YELLOW}Минут отдыха (Enter — 5): {Fore.WHITE}").strip()
        cycles_raw = input(f" {Fore.YELLOW}Сколько циклов (Enter — 1): {Fore.WHITE}").strip()
        work_m = int(work_raw) if work_raw else 25
        rest_m = int(rest_raw) if rest_raw else 5
        cycles = int(cycles_raw) if cycles_raw else 1
    except ValueError:
        print(f" {Fore.RED}[!] Введите числа.")
        pause()
        return
    try:
        for i in range(1, cycles + 1):
            print(f"\n {Fore.GREEN}[{i}/{cycles}] Работа — {work_m} мин.")
            _countdown(work_m * 60, "Работа")
            notify_message("kiseki", f"Цикл {i}/{cycles}: работа закончена, отдых {rest_m} мин.")
            print(f" {Fore.CYAN}[{i}/{cycles}] Отдых — {rest_m} мин.")
            _countdown(rest_m * 60, "Отдых")
    except KeyboardInterrupt:
        print(f"\n {Fore.YELLOW}[*] Таймер прерван.")
    print(f" {Fore.GREEN}[✓] Готово!")
    pause()


# ==================== ПЛАНИРОВЩИК ЗАДАЧ (To-Do) ====================
# Хранит задачи в локальной sqlite-базе. Текст задачи шифруется MASTER_KEY
# (производным от мастер-пароля), если он уже установлен — так локальные
# задачи нельзя прочитать без пароля даже при прямом доступе к файлу.

def _todo_conn():
    conn = sqlite3.connect(TODO_DB_FILE)
    conn.execute("""CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        text BLOB NOT NULL,
        due TEXT,
        done INTEGER DEFAULT 0,
        created TEXT
    )""")
    conn.commit()
    return conn


def _todo_encrypt(text):
    if MASTER_KEY:
        return MASTER_KEY.encrypt(text.encode('utf-8'))
    return text.encode('utf-8')


def _todo_decrypt(blob):
    if MASTER_KEY:
        try:
            return MASTER_KEY.decrypt(bytes(blob)).decode('utf-8')
        except InvalidToken:
            return "[не удалось расшифровать — другой мастер-пароль]"
    try:
        return bytes(blob).decode('utf-8')
    except Exception:
        return "[повреждённая запись]"


def todo_show_due_on_login():
    """Показывает просроченные и сегодняшние задачи сразу после входа."""
    try:
        conn = _todo_conn()
        rows = conn.execute("SELECT id, text, due FROM tasks WHERE done=0 AND due IS NOT NULL").fetchall()
        conn.close()
    except Exception:
        return
    today = datetime.date.today().isoformat()
    due_now = [(i, _todo_decrypt(t), d) for i, t, d in rows if d and d <= today]
    if due_now:
        print(f"\n {Fore.YELLOW}{Style.BRIGHT}📌 Задачи на сегодня/просроченные:")
        for i, text, d in due_now:
            marker = f"{Fore.RED}[просрочено {d}]" if d < today else f"{Fore.YELLOW}[сегодня]"
            print(f"  {marker} {Fore.WHITE}{text}")
        notify_message("kiseki", f"У вас {len(due_now)} задач(и) на сегодня/просрочены")
        pause()


def task_planner():
    """Планировщик задач: список, добавление, отметка выполненной, удаление.
    Напоминания на сегодня показываются автоматически при входе в kiseki."""
    while True:
        print_logo()
        chat_header("📋 ПЛАНИРОВЩИК ЗАДАЧ", "Задачи хранятся зашифрованными мастер-паролем")
        conn = _todo_conn()
        rows = conn.execute(
            "SELECT id, text, due, done FROM tasks ORDER BY done ASC, (due IS NULL) ASC, due ASC"
        ).fetchall()
        if rows:
            for tid, t, d, done in rows:
                mark = f"{Fore.GREEN}✓" if done else f"{Fore.YELLOW}○"
                due_s = f" {Fore.LIGHTBLACK_EX}(до {d})" if d else ""
                print(f" {mark} {Fore.WHITE}[{tid}] {_todo_decrypt(t)}{due_s}")
        else:
            print(f" {Fore.LIGHTBLACK_EX}Задач пока нет.")
        print(f"\n 1. Добавить задачу")
        print(f" 2. Отметить выполненной")
        print(f" 3. Удалить задачу")
        print(f" 0. Назад\n")
        c = input(f"{C.ACCENT}{Style.BRIGHT} SELECT >> {Fore.WHITE}").strip()
        if c == "1":
            text = input(f" {Fore.YELLOW}Текст задачи: {Fore.WHITE}").strip()
            if text:
                due = input(f" {Fore.YELLOW}Срок ГГГГ-ММ-ДД (Enter — без срока): {Fore.WHITE}").strip() or None
                conn.execute(
                    "INSERT INTO tasks (text, due, done, created) VALUES (?,?,0,?)",
                    (_todo_encrypt(text), due, datetime.datetime.now().isoformat()),
                )
                conn.commit()
        elif c == "2":
            try:
                tid = int(input(f" {Fore.YELLOW}ID задачи: {Fore.WHITE}").strip())
                conn.execute("UPDATE tasks SET done=1 WHERE id=?", (tid,))
                conn.commit()
            except ValueError:
                pass
        elif c == "3":
            try:
                tid = int(input(f" {Fore.YELLOW}ID задачи: {Fore.WHITE}").strip())
                conn.execute("DELETE FROM tasks WHERE id=?", (tid,))
                conn.commit()
            except ValueError:
                pass
        elif c == "0":
            conn.close()
            return
        conn.close()


# ==================== TELEGRAM BRIDGE (встроенный клиент Telegram) ====================
# Позволяет писать и получать сообщения в Telegram прямо из kiseki, без
# отдельного приложения и без VPN (поддерживается SOCKS5/Tor прокси).
# Требует: pip install telethon (и pysocks — только если нужен прокси).

TG_CONFIG_FILE = "kiseki_tg_config.json"
TG_SESSION_NAME = "kiseki_tg"  # telethon сам допишет ".session" -> kiseki_tg.session


def tg_load_config():
    """Читает api_id/api_hash/настройки прокси из локального json-файла.
    Если файла ещё нет (первый запуск) — просто возвращает пустой словарь."""
    if os.path.exists(TG_CONFIG_FILE):
        try:
            with open(TG_CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def tg_save_config(cfg):
    try:
        with open(TG_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


class TelegramBridge:
    """Обёртка вокруг telethon.TelegramClient: держит собственный asyncio
    event loop в фоновом потоке (тот же приём, что и у KisekiServerClient
    выше), а наружу отдаёт простые синхронные методы. Так основной
    текстовый интерфейс kiseki не блокируется на сетевых вызовах Telegram."""

    def __init__(self):
        self.client = None
        self.loop = None
        self.thread = None
        self.ready = threading.Event()
        self.stopped = threading.Event()
        self.start_error = None
        self.dialogs_cache = []
        self.current_entity = None
        self.current_name = None
        self._listening = False

    def start(self, api_id, api_hash, proxy=None):
        """Запускает фоновый поток с собственным event loop'ом и подключается
        к Telegram (без авторизации — только TCP/MTProto-соединение)."""
        self.thread = threading.Thread(
            target=self._run_loop, args=(api_id, api_hash, proxy), daemon=True
        )
        self.thread.start()
        self.ready.wait(timeout=20)
        return self.ready.is_set() and not self.start_error

    def _run_loop(self, api_id, api_hash, proxy):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.client = TelegramClient(TG_SESSION_NAME, api_id, api_hash, proxy=proxy)
            self.loop.run_until_complete(self.client.connect())
            self.ready.set()
            self.loop.run_forever()  # держим loop живым для будущих запросов и слушателя событий
        except Exception as e:
            self.start_error = str(e)
            self.ready.set()
        finally:
            self.stopped.set()

    def _run(self, coro, timeout=25):
        """Синхронно выполняет корутину на фоновом loop'е и ждёт результат —
        так вызовы telethon выглядят как обычные синхронные функции."""
        if not self.loop:
            raise RuntimeError("Мост с Telegram ещё не запущен.")
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        return fut.result(timeout=timeout)

    def is_authorized(self):
        return self._run(self.client.is_user_authorized())

    def send_code(self, phone):
        return self._run(self.client.send_code_request(phone))

    def sign_in_code(self, phone, code, phone_code_hash):
        return self._run(self.client.sign_in(phone=phone, code=code, phone_code_hash=phone_code_hash))

    def sign_in_password(self, password):
        return self._run(self.client.sign_in(password=password))

    def list_dialogs(self, limit=15):
        dialogs = self._run(self.client.get_dialogs(limit=limit))
        self.dialogs_cache = dialogs
        return dialogs

    def select_dialog(self, index):
        if 0 <= index < len(self.dialogs_cache):
            d = self.dialogs_cache[index]
            self.current_entity = d.entity
            self.current_name = d.name or "Без названия"
            return True
        return False

    def send_message(self, text):
        if not self.current_entity:
            return False
        self._run(self.client.send_message(self.current_entity, text))
        return True

    def start_listening(self, on_message):
        """Регистрирует обработчик входящих сообщений (один раз на всё время
        жизни моста). on_message(sender_name, text) вызывается из фонового
        потока telethon при получении нового сообщения в текущем чате."""
        if self._listening:
            return

        @self.client.on(events.NewMessage())
        async def _handler(event):
            try:
                current = self.current_entity
                if current is not None and event.chat_id == getattr(current, "id", None):
                    sender = await event.get_sender()
                    name = (
                        getattr(sender, "first_name", None)
                        or getattr(sender, "title", None)
                        or "Telegram"
                    )
                    on_message(name, event.raw_text or "(без текста)")
            except Exception:
                pass

        self._listening = True

    def close(self):
        if self.loop and self.client:
            try:
                asyncio.run_coroutine_threadsafe(self.client.disconnect(), self.loop)
            except Exception:
                pass


def _tg_notify_incoming(name, text):
    """Печатает входящее сообщение из Telegram как системное уведомление
    с пометкой [TG], не мешая уже введённому в строку вводу, плюс
    вибро/push-уведомление через Termux:API (если установлен)."""
    preview = text if len(text) <= 200 else text[:197] + "..."
    print(
        f"\n {Fore.LIGHTBLACK_EX}[{timestamp()}] {Fore.BLUE}[TG] "
        f"{Fore.CYAN}{name}{Fore.LIGHTBLACK_EX}: {Fore.WHITE}{preview}"
    )
    print(f"{Fore.GREEN}➜ TG >> {Fore.WHITE}", end="", flush=True)
    notify_message(f"[TG] {name}", text)


def _telegram_setup_credentials(cfg):
    """Первичная настройка: api_id/api_hash (my.telegram.org) + опциональный
    SOCKS5/Tor прокси для обхода блокировок. Сохраняет в TG_CONFIG_FILE,
    чтобы при следующих запусках повторно не спрашивать."""
    if not cfg.get("api_id") or not cfg.get("api_hash"):
        print(f" {Fore.YELLOW}[*] Первая настройка Telegram Bridge — нужны api_id и api_hash.")
        print(f" {Fore.LIGHTBLACK_EX}Получить бесплатно: my.telegram.org → API development tools.\n")
        try:
            api_id = int(input(f" {Fore.YELLOW}api_id: {Fore.WHITE}").strip())
        except ValueError:
            print(f" {Fore.RED}[!] api_id должен быть числом.")
            return None
        api_hash = input(f" {Fore.YELLOW}api_hash: {Fore.WHITE}").strip()
        if not api_hash:
            print(f" {Fore.RED}[!] api_hash не может быть пустым.")
            return None
        cfg["api_id"], cfg["api_hash"] = api_id, api_hash
        tg_save_config(cfg)
        print(f" {Fore.GREEN}[✓] Сохранено в {TG_CONFIG_FILE}")

    if "proxy" not in cfg:
        c = input(
            f" {Fore.YELLOW}[?] Использовать SOCKS5-прокси/Tor для обхода блокировок? (y/n): {Fore.WHITE}"
        ).strip().lower()
        if c == "y":
            if not HAS_SOCKS:
                print(f" {Fore.RED}[!] Нужен пакет pysocks: pip install pysocks — прокси не будет включён.")
                cfg["proxy"] = None
            else:
                host = input(
                    f" {Fore.YELLOW}Адрес прокси (Enter — 127.0.0.1, это Tor по умолчанию): {Fore.WHITE}"
                ).strip() or "127.0.0.1"
                port_raw = input(f" {Fore.YELLOW}Порт (Enter — 9050, порт Tor): {Fore.WHITE}").strip()
                port = int(port_raw) if port_raw.isdigit() else 9050
                cfg["proxy"] = {"host": host, "port": port}
        else:
            cfg["proxy"] = None
        tg_save_config(cfg)
    return cfg


def _telegram_chat_loop(bridge):
    """Простой цикл отправки сообщений в выбранный чат — по образцу
    остальных чатов kiseki (P2P / глобальный). Входящие сообщения печатаются
    поверх из фонового обработчика telethon (см. start_listening)."""
    print_logo()
    chat_header(f"📨 TG: {bridge.current_name}", "exit — выйти в список чатов")
    try:
        while True:
            msg = input(f"{Fore.GREEN}➜ TG >> {Fore.WHITE}").strip()
            if msg.lower() == "exit":
                break
            if not msg:
                continue
            try:
                bridge.send_message(msg)
                log_message(f"[TG → {bridge.current_name}]: {msg}")
            except Exception as e:
                print(f" {Fore.RED}[!] Не отправлено: {e}")
    except KeyboardInterrupt:
        pass


def telegram_bridge_menu():
    """Пункт меню «Telegram Bridge»: настройка api_id/api_hash при первом
    входе, вход по номеру телефона (+код, +пароль 2FA при необходимости),
    выбор диалога из списка и обмен сообщениями прямо из kiseki."""
    global TELEGRAM_BRIDGE

    print_logo()
    chat_header("📨 TELEGRAM BRIDGE", "Обмен сообщениями с Telegram прямо из kiseki")

    if not HAS_TELETHON:
        print(f" {Fore.RED}[!] Не установлена библиотека telethon.")
        c = input(f" {Fore.YELLOW}[?] Установить сейчас через pip? (y/n): {Fore.WHITE}").strip().lower()
        if c == "y":
            print(f" {Fore.CYAN}[*] Устанавливаю telethon...")
            try:
                subprocess.run([sys.executable, "-m", "pip", "install", "telethon"], check=True)
                print(f" {Fore.GREEN}[✓] Готово. Перезапустите kiseki, чтобы применить изменения.")
            except Exception as e:
                print(f" {Fore.RED}[!] Установка не удалась: {e}")
        pause()
        return

    cfg = tg_load_config()
    cfg = _telegram_setup_credentials(cfg)
    if cfg is None:
        pause()
        return

    proxy_tuple = None
    if cfg.get("proxy") and HAS_SOCKS:
        proxy_tuple = (socks.SOCKS5, cfg["proxy"]["host"], cfg["proxy"]["port"])

    if TELEGRAM_BRIDGE is None:
        candidate = TelegramBridge()
        print(f" {Fore.CYAN}[*] Подключаюсь к Telegram...")
        ok = candidate.start(cfg["api_id"], cfg["api_hash"], proxy=proxy_tuple)
        if not ok:
            print(f" {Fore.RED}[!] Не удалось подключиться: {candidate.start_error or 'таймаут соединения'}")
            pause()
            return
        TELEGRAM_BRIDGE = candidate

    bridge = TELEGRAM_BRIDGE

    try:
        authorized = bridge.is_authorized()
    except Exception as e:
        print(f" {Fore.RED}[!] Ошибка связи с Telegram: {e}")
        pause()
        return

    if not authorized:
        phone = input(
            f" {Fore.YELLOW}Номер телефона (с кодом страны, напр. +79991234567): {Fore.WHITE}"
        ).strip()
        if not phone:
            return
        try:
            sent = bridge.send_code(phone)
        except Exception as e:
            print(f" {Fore.RED}[!] Не удалось отправить код: {e}")
            pause()
            return
        code = input(f" {Fore.YELLOW}Код из Telegram/SMS: {Fore.WHITE}").strip()
        try:
            bridge.sign_in_code(phone, code, sent.phone_code_hash)
        except SessionPasswordNeededError:
            pwd = input(f" {Fore.YELLOW}Включена двухфакторная защита, введите пароль: {Fore.WHITE}").strip()
            try:
                bridge.sign_in_password(pwd)
            except Exception as e:
                print(f" {Fore.RED}[!] Неверный пароль: {e}")
                pause()
                return
        except Exception as e:
            print(f" {Fore.RED}[!] Не удалось войти: {e}")
            pause()
            return
        print(f" {Fore.GREEN}[✓] Вход выполнен, сессия сохранена в {TG_SESSION_NAME}.session")
        pause()

    while True:
        print_logo()
        chat_header("📨 TELEGRAM BRIDGE", "Выберите чат")
        try:
            dialogs = bridge.list_dialogs(limit=15)
        except Exception as e:
            print(f" {Fore.RED}[!] Не удалось получить список чатов: {e}")
            pause()
            return
        if not dialogs:
            print(f" {Fore.YELLOW}[*] Диалогов пока нет.")
            pause()
            return
        for i, d in enumerate(dialogs):
            unread = f" {Fore.RED}({d.unread_count}){Fore.RESET}" if d.unread_count else ""
            print(f" {i + 1}. {Fore.WHITE}{d.name or 'Без названия'}{unread}")
        print(f" 0. Назад\n")
        sel = input(f"{C.ACCENT}{Style.BRIGHT} SELECT >> {Fore.WHITE}").strip()
        if sel == "0" or not sel:
            return
        try:
            idx = int(sel) - 1
        except ValueError:
            continue
        if not bridge.select_dialog(idx):
            continue
        bridge.start_listening(_tg_notify_incoming)
        _telegram_chat_loop(bridge)


# ==================== ВХОД (ОТДЕЛЬНАЯ СТЕНА РЕГИСТРАЦИИ) ====================

def login_gate():
    """Первая стена, которую видит любой человек — только вход/регистрация.
    Пока в SESSION нет username, никакое другое меню недоступно и не
    показывается вообще. Первый, кто зарегистрируется на сервере, станет
    владельцем — сервер хранит это сам в своей базе (users.is_owner)."""
    while not SESSION.get("username"):
        print_logo()
        chat_header("🔐 ВХОД В KISEKI", "Регистрация обязательна │ первый пользователь — владелец")
        ok = server_connect()
        if not ok and not SESSION.get("username"):
            print(f" {Fore.YELLOW}[?] Enter — попробовать снова, 'q' — выход")
            again = input(f" {Fore.WHITE}» ").strip().lower()
            if again == "q":
                clear_screen()
                sys.exit()


# ==================== СТЕНА 1 · ОБЩИЙ ЧАТ (и больше ничего) ====================

def wall_chat():
    is_owner = SESSION.get("is_owner", False)
    print_logo()
    chat_header("🟢 СТЕНА 1 · ОБЩИЙ ЧАТ", f"{SESSION.get('username', '')}")
    print(f" 1. GLOBAL CHAT   {C.MUTED}│ Приватный зашифрованный чат по интернету")
    print(f" 2. CRYPTO DIRECT {C.MUTED}│ P2P чат в локальной сети, с шифрованием паролем")
    print(f"\n {C.ACCENT_BRIGHT}{Style.BRIGHT}── ПЕРЕХОД ──")
    print(f" 3. 🧩 Рабочее пространство")
    if is_owner:
        print(f" 4. 👑 Панель владельца")
    print(f" 0. Выход\n")
    ch = input(f"{C.ACCENT}{Style.BRIGHT} kiseki >> {Fore.WHITE}").strip()
    if ch == "1":
        global_chat()
    elif ch == "2":
        start_chat_system()
    elif ch == "3":
        return 2
    elif ch == "4" and is_owner:
        return 3
    elif ch == "0":
        return "exit"
    return 1


# ==================== СТЕНА 2 · РАБОЧЕЕ ПРОСТРАНСТВО (по умолчанию) ====================

def wall_workspace():
    is_owner = SESSION.get("is_owner", False)
    my_caste = SESSION.get("caste", "novice")
    can_invite = is_owner or CASTE_INVITE_QUOTA.get(my_caste, 0) > 0
    print_logo()
    chat_header("🧩 СТЕНА 2 · РАБОЧЕЕ ПРОСТРАНСТВО",
                f"{SESSION.get('username', '')} ({caste_label(my_caste, is_owner)})")

    def cat(label):
        print(f"\n {C.ACCENT}{Style.BRIGHT}{label}")

    cat("🤖 ИИ")
    print(f"  1. AI CORE             {C.MUTED}│ Облачный ИИ-помощник")

    cat("👥 ГРУППЫ")
    print(f"  2. GROUPS & CHANNELS   {C.MUTED}│ Группы, каналы, /ban /kick /promote")
    print(f"  3. ONLINE LIST         {C.MUTED}│ Кто зарегистрирован и кто сейчас в сети")
    if can_invite:
        print(f"  4. MY INVITES          {C.MUTED}│ Выпустить код приглашения ({caste_label(my_caste, is_owner)})")

    cat("✨ ФИШКИ")
    print(f"  5. QUICK NOTES         {C.MUTED}│ Личные зашифрованные заметки")
    print(f"  6. FOCUS TIMER         {C.MUTED}│ Pomodoro-таймер работа/отдых")
    print(f"  7. TASK PLANNER        {C.MUTED}│ Задачи со сроками, напоминания при входе")

    cat("🛠  ИНСТРУМЕНТЫ")
    print(f"  8. IP INFO             {C.MUTED}│ Инфо по IP-адресу")
    print(f"  9. PASSWORD GEN        {C.MUTED}│ Генератор паролей")
    print(f" 10. BASE64 TOOL         {C.MUTED}│ Кодирование / декодирование")
    print(f" 11. RANDOM TOOLS        {C.MUTED}│ Монетка / кубик / рандом")
    print(f" 12. SYSTEM INFO         {C.MUTED}│ Инфо об устройстве")
    print(f" 13. CURRENCY EXCHANGE   {C.MUTED}│ Конвертер валют")
    print(f" 14. QR GENERATOR        {C.MUTED}│ Текст/ссылка → QR-код (PNG)")
    print(f" 15. TRANSLITERATION     {C.MUTED}│ Кириллица → латиница")

    cat("📨 ВНЕШНИЕ МЕССЕНДЖЕРЫ")
    print(f" 16. TELEGRAM BRIDGE     {C.MUTED}│ Писать/читать Telegram прямо из kiseki (без VPN)")

    cat("⚙️  НАСТРОЙКИ")
    print(f" 17. CONFIG IDENTITY     {C.MUTED}│ Сменить ник")
    print(f" 18. TOGGLE LOGGING      {C.MUTED}│ Вкл/выкл лог чата")
    print(f" 19. TOGGLE NOTIFY       {C.MUTED}│ Вибрация/уведомления на сообщения")
    print(f" 20. UPDATES             {C.MUTED}│ Версия {__version__} │ проверить/настроить автообновление")
    print(f" 21. WIPE ALL DATA       {C.MUTED}│ /wipe — необратимо стереть локальные данные")

    print(f"\n {C.ACCENT_BRIGHT}{Style.BRIGHT}── ПЕРЕХОД ──")
    print(f" 22. 🟢 Общий чат")
    if is_owner:
        print(f" 23. 👑 Панель владельца")
    print(f" 0. Выход\n")
    ch = input(f"{C.ACCENT}{Style.BRIGHT} kiseki >> {Fore.WHITE}").strip()
    if ch == "1":
        ai_assistant_core()
    elif ch == "2":
        groups_menu()
    elif ch == "3":
        online_list()
    elif ch == "4" and can_invite:
        invites_menu()
    elif ch == "5":
        notes_vault()
    elif ch == "6":
        focus_timer()
    elif ch == "7":
        task_planner()
    elif ch == "8":
        ip_info()
    elif ch == "9":
        password_generator()
    elif ch == "10":
        base64_tool()
    elif ch == "11":
        random_tools()
    elif ch == "12":
        system_info()
    elif ch == "13":
        currency_exchange()
    elif ch == "14":
        qr_generator()
    elif ch == "15":
        transliteration_tool()
    elif ch == "16":
        telegram_bridge_menu()
    elif ch == "17":
        change_nick()
    elif ch == "18":
        toggle_logging()
    elif ch == "19":
        toggle_notify()
    elif ch == "20":
        update_settings_menu()
    elif ch == "21":
        wipe_all_data()
    elif ch == "22":
        return 1
    elif ch == "23" and is_owner:
        return 3
    elif ch == "0":
        return "exit"
    return 2


# ==================== СТЕНА 3 · ПАНЕЛЬ ВЛАДЕЛЬЦА (только владелец) ====================

def wall_owner_panel():
    if not SESSION.get("is_owner"):
        # Подстраховка на случай прямого вызова без прав — сюда попасть
        # обычным путём (через меню) невладелец не может.
        return 2
    print_logo()
    chat_header("👑 СТЕНА 3 · ПАНЕЛЬ ВЛАДЕЛЬЦА", f"{SESSION.get('username', '')} │ полный контроль сервера")
    print(f" 1. CASTE & ADMIN PANEL  {C.MUTED}│ Касты участников, статистика, рассылка, kick-сессия")
    print(f" 2. GLOBAL BAN           {C.MUTED}│ Бан по всему серверу")
    print(f" 3. WHITELIST            {C.MUTED}│ Кто может писать в группы/каналы")
    print(f" 4. AI SELF-EDIT         {C.MUTED}│ ИИ сам меняет код тулки")
    print(f" 5. START LOCAL SERVER   {C.MUTED}│ Поднять сервер 24/7 + автозапуск, авто-перезапуск")
    print(f" 6. ONLINE LIST          {C.MUTED}│ Кто сейчас в сети")
    print(f" 7. MY INVITES           {C.MUTED}│ Выпустить приглашение любой касты")
    print(f" 8. 📖 СПРАВОЧНИК         {C.MUTED}│ Все твои команды и возможности одним списком")

    print(f"\n {C.ACCENT_BRIGHT}{Style.BRIGHT}── ПЕРЕХОД ──")
    print(f" 9. 🧩 Рабочее пространство")
    print(f" 10. 🟢 Общий чат")
    print(f" 0. Выход\n")
    ch = input(f"{C.ACCENT}{Style.BRIGHT} kiseki >> {Fore.WHITE}").strip()
    if ch == "1":
        caste_admin_panel()
    elif ch == "2":
        global_admin_ban()
    elif ch == "3":
        whitelist_panel()
    elif ch == "4":
        ai_self_edit()
    elif ch == "5":
        start_local_server()
    elif ch == "6":
        online_list()
    elif ch == "7":
        invites_menu()
    elif ch == "8":
        owner_reference()
    elif ch == "9":
        return 2
    elif ch == "10":
        return 1
    elif ch == "0":
        return "exit"
    return 3


# ==================== ГЛАВНЫЙ ЦИКЛ (НАВИГАЦИЯ МЕЖДУ СТЕНАМИ) ====================

def main():
    # --- подготовка окружения (не блокирует запуск, только удобства/безопасность) ---
    termux_wake_lock()
    check_termux_environment()
    rotate_log_if_large()

    # --- мастер-пароль: первая стена, до всего остального ---
    master_password_gate()

    # --- тихая автопроверка обновлений (раз в сутки, если не отключена) ---
    auto_check_updates_if_due()

    # --- вход в чат-сервер (регистрация/логин), как и раньше ---
    login_gate()

    # --- напоминания по задачам на сегодня ---
    todo_show_due_on_login()

    current_wall = 2  # после регистрации/входа сразу открывается рабочее пространство
    while True:
        if current_wall == 1:
            result = wall_chat()
        elif current_wall == 3 and SESSION.get("is_owner"):
            result = wall_owner_panel()
        else:
            result = wall_workspace()

        if result == "exit":
            clear_screen()
            sys.exit()
        elif result in (1, 2, 3):
            current_wall = result


if __name__ == "__main__":
    # Headless-режим: сервер работает без меню, для автозапуска через
    # Termux:Boot / nohup / termux-services (см. TERMUX_AUTOSTART.md).
    #   python3 kiss.py --server          -> слушает 0.0.0.0:8765
    #   python3 kiss.py --server 9999     -> слушает 0.0.0.0:9999
    if len(sys.argv) > 1 and sys.argv[1] == "--server":
        if not HAS_WEBSOCKETS:
            print("[!] Установите зависимость: pip install websockets")
            sys.exit(1)
        srv_port = SERVER_PORT_DEFAULT
        if len(sys.argv) > 2 and sys.argv[2].isdigit():
            srv_port = int(sys.argv[2])
        print(f"[*] kiseki server (headless) — запуск на 0.0.0.0:{srv_port}")
        while True:
            try:
                asyncio.run(srv_main(srv_port))
                break
            except KeyboardInterrupt:
                print("\n[*] Сервер остановлен.")
                break
            except Exception as e:
                print(f"[!] Сервер упал с ошибкой: {e}. Перезапуск через 3 секунды...")
                time.sleep(3)
        sys.exit(0)

    try:
        main()
    except KeyboardInterrupt:
        clear_screen()
        print(f"{Fore.YELLOW}[*] Завершено пользователем.")
        sys.exit()
    except Exception as e:
        print(f"{Fore.RED}[!] Непредвиденная ошибка: {e}")
        sys.exit(1)
