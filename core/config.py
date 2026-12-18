# core/config.py v1.0
# Единый файл конфигурации проекта «Монитор скидок Пятёрочки».
# Все числа, пороги и параметры ТОЛЬКО здесь.

import os
from pathlib import Path

# === БАЗОВЫЕ ПУТИ ===
BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "5ka_data.db"

# === РЕЖИМЫ И ФЛАГИ ===
SANDBOX_MODE = os.getenv("SANDBOX_MODE", "0") == "1"
IS_SIMULATION = False  # Переключается симулятором при запуске

# === РАСПИСАНИЕ И ВОЛНЫ ===
# Строгие часы (никогда не сдвигаются)
WAVE_07_00 = "07:00"
WAVE_08_00 = "08:00"

# Базовое время для остальных волн (рандомизируется ±30 мин при старте дня)
WAVE_BASE_TIMES = [
    "09:30", "11:00", "12:30", "14:00",
    "15:30", "17:30", "19:30", "21:30"
]

# Окно сна парсера
SLEEP_START = "00:00"
SLEEP_END = "00:00"
BACKUP_TIME = "03:30"

# === ПРАВИЛА ПАРСЕРА (Camoufox) ===
BROWSER_RESTART_AFTER_REQUESTS = 65
MIN_PAUSE_SEC = 3.8
MAX_PAUSE_SEC = 6.2
REQUEST_TIMEOUT_SEC = 60

# === ПРАВИЛА АНТИФЕЙКА И ЦЕН ===
BASELINE_STABLE_DAYS = 7
BASELINE_TOLERANCE_PCT = 3.0
HIDDEN_CRASH_PCT = 15.0
HIDDEN_CRASH_ABS_RUB = 10.0

# === ПРАВИЛА ОСТАТКОВ ===
MORNING_WAVE_MIN_STOCK = 5
MORNING_CHECK_MIN_STOCK = 1
LOW_STOCK_WARNING_THRESHOLD = 2
RESTOCK_TRIGGER_ABS = 5
RESTOCK_TRIGGER_GROWTH = 3

# === ПРАВИЛА 🔄 ПРОВЕРКИ АКТУАЛЬНОСТИ ===
FRESH_TTL_MINUTES = 40
REFRESH_COOLDOWN_SEC = 20
REFRESH_WINDOW_START = "00:00"
REFRESH_WINDOW_END = "23:59"

# === ТЕСТИРОВАНИЕ И СТАТУСЫ ===
TSD_ERROR_THRESHOLD_PCT = 20.0

# === БЕЗОПАСНОСТЬ И КОДЫ ===
ACCESS_CODE_TTL_HOURS = 24
MAX_CODE_ATTEMPTS = 5
CODE_BLOCK_DURATION_HOURS = 24

# === ТЕЛЕГРАМ ЛИМИТЫ ===
TG_MAX_MEDIA_GROUP = 10
TG_MAX_MESSAGE_LENGTH = 4096
# ==== КАНОН v3: константы пакетов 1–8 ====
import os
from pathlib import Path
from datetime import timezone, timedelta

BASE_DIR = Path("/opt/5ka_bot")
DB_PATH = BASE_DIR / "5ka_data.db"
MSK = timezone(timedelta(hours=3))

def owner_id() -> int:
    return int(os.getenv("OWNER_ID", "0"))

# Обходы по кругу: старт 07:00, каждые 3 часа, ночной перерыв 22:00→07:00.
# Старые волны (WAVE_BASE) больше не используются планировщиком.
ROUND_TIMES = ["07:00", "10:00", "13:00", "16:00", "19:00", "22:00"]
WAVE_BASE = ["07:00", "09:30", "11:00", "12:30", "14:00", "15:30", "17:30", "19:30", "21:30"]
POINT_CHECK_TIME = "08:00"
STRICT_WAVES = {"07:00", "08:00"}
WAVE_JITTER_MIN = 30
WAVE_MIN_GAP_MIN = 60
SLEEP_UNTIL = "00:00"
CLEANUP_TIME = "03:00"; CLEANUP_DAYS = 21
BACKUP_TIME = "03:30"
PAGE_LIMIT = 100
PAUSE_MIN, PAUSE_MAX = 1.5, 2.5
RETRIES = 4; RETRY_PAUSE = 5
BROWSER_RESTART_EVERY = 65
REQUEST_TIMEOUT = 60
SEEKER_DEFAULT = 50
RADAR_DEFAULT = 5
DEFAULT_CATS = ["Снеки и чипсы", "Хлеб и выпечка", "Вода и напитки",
                "Сладости", "Замороженные продукты", "Готовая еда"]
ALL_CATS = [
    "Снеки и чипсы",
    "Хлеб и выпечка",
    "Вода и напитки",
    "Сладости",
    "Готовая еда",
    "Замороженные продукты",
    "Молочные продукты, яйца",
    "Овощи, фрукты, орехи",
    "Бакалея",
    "Мясо, птица, колбасы",
    "Рыба и морепродукты",
    "Здоровый выбор",
    "Детские товары",
    "Бытовая химия, уборка",
    "Красота, гигиена, аптека",
    "Для животных",
    "Кухня, дом, дача",
    "Сезонные и прочие",
]

STABLE_DAYS = 7; STABLE_TOL = 0.03; STABLE_MIN_OBS = 3
P80_DAYS = 21
HIDDEN_DROP_PCT = 10
TSD_BREAK_RATIO = 0.20
CHRONIC_COUNT = 3; CHRONIC_DAYS = 30
ACTIVE_NODATA_DAYS = 2; PING_REPEAT_MIN = 5
EXPECTED_PING_DAYS = 5
ALARM_RECHECK_H = (2, 4)
USER_STORES_CHANGE_H = 24
CODE_DIGITS = 7; CODE_TTL_H = 24
CODE_ATTEMPTS = 5; CODE_BAN_H = 24
CODE_GEN_PER_DAY = 10; ADMIN_DELETES_PER_DAY = 5
TICKETS_PER_DAY = 5; ERRORS_PER_DAY = 10; TEXT_MAX = 1000
REFRESH_FROM, REFRESH_TO = "00:00", "23:59"
REFRESH_COOLDOWN_S = 20; FRESH_MIN = 40
RESTOCK_MIN = 5; RESTOCK_DELTA = 3
MORNING_STOCK_MIN = 5
OPEN_STOCK_MIN = 1
ANTIDUP_DROP = 0.03
MASS_SHARE = 0.02; MASS_CRITICAL_PCT = 70
QUIET_FROM, QUIET_TO = "00:00", "00:00"
DIGEST_TIME = "06:00"; SECURITY_DIGEST = "09:00"
CRITICAL_REPEAT_MIN = 5
POST_EDIT_WINDOW_MIN = 10; POSTS_LIST = 15
RATE_PER_SEC = 30; MICRO_PAUSE = 0.06
ALBUM_MAX = 10; RADAR_PAGE_MAX = 10
SIM_RAM_STOP = 85; SIM_DB_QUEUE_STOP = 1.5
CRIT_RAM = 88; CRIT_DISK = 80
WATCHDOG_EMPTY = 3
NPD_RATE = 0.04; NPD_RATE_IP = 0.06
NPD_LIMIT = 2_400_000; NPD_WARN = 0.80; NPD_REMIND_DAY = 12
REFUND_INLINE_MIN = 300
COMP_PER_SHIFT = 3
REF_BONUS_RUB = 30; REF_ACTIVE_DAYS = 7; REF_DISCOUNT = 0.20
SLA_H = 24; NO_TSD_ALERT = 0.30
CALL_WORKERS = (3, 5); CALL_BARRIER_S = 30; CALL_TAIL_S = 10
CALL_EDIT_S = (2, 3)
LOG_DAYS = 7
