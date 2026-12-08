import os
import csv
import time
import threading
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
import pytz
import telebot
from telebot import types
import tinytuya

# --- ВАШІ ПІДСТАВЛЕНІ ДАНІ ---
BOT_TOKEN = "9108045385:AAHoD7yBIARXqasC0DqjPPsw4mCpvBXaCC4"
ALLOWED_USER_ID = 1038433121

TUYA_REGION = "eu"
ACCESS_ID = "gwka4uj8wg7edvp9hp7h"
ACCESS_SECRET = "6f17b37ef3e64321840c1f91fb082f3c"
METER_DEVICE_ID = "bfc9fd08682bc1e8fcc9gs"

CHECK_INTERVAL = 30        # Перевірка світла кожні 30 секунд
LOG_METRICS_EVERY = 3600   # Запис показників в історію раз на годину
TIMEZONE = pytz.timezone("Europe/Kyiv")
# ------------------------------

bot = telebot.TeleBot(BOT_TOKEN)
cloud = tinytuya.Cloud(
    apiRegion=TUYA_REGION,
    apiKey=ACCESS_ID,
    apiSecret=ACCESS_SECRET
)

EVENTS_FILE = "events_log.csv"
METRICS_FILE = "metrics_history.csv"

last_online_state = None
state_change_time = None
last_metric_log_time = 0

def now_str():
    return datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")

def init_csv_files():
    if not os.path.exists(EVENTS_FILE):
        with open(EVENTS_FILE, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f, delimiter=";")
            writer.writerow(["Дата і час", "Подія", "Тривалість попереднього стану"])

    if not os.path.exists(METRICS_FILE):
        with open(METRICS_FILE, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f, delimiter=";")
            writer.writerow(["Дата і час", "Напруга (В)", "Струм (А)", "Потужність (Вт)", "Лічильник (кВт*год)", "Температура (°C)"])

def log_event(event_name, duration_text="-"):
    with open(EVENTS_FILE, "a", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow([now_str(), event_name, duration_text])

def log_metrics(status):
    voltage = status.get("cur_voltage", status.get("voltage", 0)) / 10.0
    current = status.get("cur_current", status.get("current", 0)) / 1000.0
    power = status.get("cur_power", status.get("power", 0)) / 10.0
    energy = status.get("add_ele", status.get("energy", 0)) / 1000.0
    temp = status.get("temp_current", status.get("temp", 0))

    with open(METRICS_FILE, "a", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow([now_str(), f"{voltage:.1f}", f"{current:.3f}", f"{power:.1f}", f"{energy:.3f}", temp])

def get_device_info():
    devices = cloud.getdevices()
    is_online = False
    for dev in devices:
        if dev.get("id") == METER_DEVICE_ID:
            is_online = dev.get("online", False)
            break

    response = cloud.getstatus(METER_DEVICE_ID)
    status = {}
    if response and "result" in response:
        status = {item["code"]: item["value"] for item in response["result"]}

    return is_online, status

def format_report(is_online, status):
    net_status = "🟢 В мережі (Світло є)" if is_online else "🔴 Офлайн (Немає світла)"
    voltage = status.get("cur_voltage", status.get("voltage", 0)) / 10.0
    current = status.get("cur_current", status.get("current", 0)) / 1000.0
    power = status.get("cur_power", status.get("power", 0)) / 10.0
    energy = status.get("add_ele", status.get("energy", 0)) / 1000.0
    temp = status.get("temp_current", status.get("temp", 0))
    pf = status.get("power_factor", 0) / 100.0
    freq = status.get("freq", status.get("frequency", 500)) / 10.0

    relay_raw = status.get("switch", status.get("switch_1", None))
    relay = "🟢 Увімкнено" if relay_raw is True else ("🔴 Вимкнено" if relay_raw is False else "⚪ Невідомо")

    return (
        f"⚡ **Показники KWS-302WF_Вхід** ({now_str()})\n\n"
        f"📡 Мережа: {net_status}\n"
        f"🔌 Реле: {relay}\n"
        f"──────────────\n"
        f"• Напруга: **{voltage:.1f} В**\n"
        f"• Струм: **{current:.3f} А**\n"
        f"• Потужність: **{power:.1f} Вт**\n"
        f"• Спожито всього: **{energy:.3f} кВт·год**\n"
        f"• Температура: **{temp} °C**\n"
        f"• Частота: **{freq:.1f} Гц**\n"
        f"• Коеф. потужності: **{pf:.2f}**"
    )

def format_duration(seconds):
    mins, _ = divmod(int(seconds), 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours} год {mins} хв"
    return f"{mins} хв"

def background_monitor():
    global last_online_state, state_change_time, last_metric_log_time
    while True:
        try:
            is_online, status = get_device_info()
            current_ts = time.time()

            if is_online and status and (current_ts - last_metric_log_time >= LOG_METRICS_EVERY):
                log_metrics(status)
                last_metric_log_time = current_ts

            if last_online_state is None:
                last_online_state = is_online
                state_change_time = current_ts
                log_event("Запуск моніторингу: " + ("Світло є" if is_online else "Світла немає"))

            elif is_online != last_online_state:
                duration_text = format_duration(current_ts - state_change_time)
                state_change_time = current_ts
                last_online_state = is_online

                if is_online:
                    log_event("Світло увімкнули", f"Не було: {duration_text}")
                    msg = (
                        f"💡 **СВІТЛО З'ЯВИЛОСЯ!** ({now_str()})\n"
                        f"⏱ Відсутнє було: **{duration_text}**"
                    )
                else:
                    log_event("Світло вимкнули", f"Було: {duration_text}")
                    msg = (
                        f"🚨 **СВІТЛО ЗНИКЛО!** ({now_str()})\n"
                        f"⏱ Працювало: **{duration_text}**"
                    )
                bot.send_message(ALLOWED_USER_ID, msg, parse_mode="Markdown")

        except Exception as e:
            print(f"[{now_str()}] Помилка циклу: {e}")

        time.sleep(CHECK_INTERVAL)

def main_keyboard():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.row(types.KeyboardButton("📊 Поточні показники"))
    markup.row(
        types.KeyboardButton("📜 Останні події світла"),
        types.KeyboardButton("📥 Завантажити всю історію")
    )
    return markup

@bot.message_handler(commands=["start"])
def cmd_start(message):
    if message.from_user.id != ALLOWED_USER_ID:
        return
    bot.send_message(
        message.chat.id,
        "✅ Бот працює!\n• Про вимкнення/увімкнення світла я повідомлю автоматично.\n• Всі показники та архів доступні за кнопками нижче.",
        reply_markup=main_keyboard()
    )

@bot.message_handler(func=lambda m: m.text == "📊 Поточні показники")
def cmd_status(message):
    if message.from_user.id != ALLOWED_USER_ID:
        return
    bot.send_message(message.chat.id, "⏳ Опитую лічильник...")
    is_online, status = get_device_info()
    bot.send_message(message.chat.id, format_report(is_online, status), parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.text == "📜 Останні події світла")
def cmd_recent_events(message):
    if message.from_user.id != ALLOWED_USER_ID:
        return
    if not os.path.exists(EVENTS_FILE):
        bot.send_message(message.chat.id, "Історія подій поки порожня.")
        return

    with open(EVENTS_FILE, "r", encoding="utf-8-sig") as f:
        lines = list(csv.reader(f, delimiter=";"))[1:]

    last_10 = lines[-10:]
    if not last_10:
        bot.send_message(message.chat.id, "Записів ще немає.")
        return

    text = "📜 **Останні 10 подій живлення:**\n\n"
    for row in last_10:
        text += f"• `{row[0]}` — **{row[1]}** ({row[2]})\n"
    bot.send_message(message.chat.id, text, parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.text == "📥 Завантажити всю історію")
def cmd_download_history(message):
    if message.from_user.id != ALLOWED_USER_ID:
        return
    bot.send_message(message.chat.id, "📂 Надсилаю файли історії (відкриваються в Excel)...")
    for filename in [EVENTS_FILE, METRICS_FILE]:
        if os.path.exists(filename):
            with open(filename, "rb") as f:
                bot.send_document(message.chat.id, f)

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is running!")

def run_health_server():
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()

if __name__ == "__main__":
    init_csv_files()
    threading.Thread(target=run_health_server, daemon=True).start()
    threading.Thread(target=background_monitor, daemon=True).start()
    print("Бот із записом історії запущений...")
    bot.infinity_polling(timeout=60, long_polling_timeout=60)
