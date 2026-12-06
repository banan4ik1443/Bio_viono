"""Iris: Био-войны — абстрактная пошаговая стратегия распространения по игровому миру.
Все коэффициенты ниже — игровые условности, не описание реальных биологических процессов.
"""
import asyncio
import logging
import os
import random
import sqlite3
from datetime import datetime, timedelta, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ParseMode
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.client.default import DefaultBotProperties

import config

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("iris")
TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not TOKEN:
    raise RuntimeError("Укажи новый токен в переменной окружения BOT_TOKEN")
bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

# Условные игровые параметры стран: коэффициент — исключительно баланс игры.
COUNTRIES = [
    ("🇩🇪 Германия", 1.10), ("🇺🇸 США", 1.18), ("🇯🇵 Япония", 1.08),
    ("🇧🇷 Бразилия", 1.06), ("🇮🇳 Индия", 1.20), ("🇫🇷 Франция", 1.05),
    ("🇬🇧 Великобритания", 1.04), ("🇨🇦 Канада", 1.02), ("🇦🇺 Австралия", 1.01),
    ("🇰🇷 Южная Корея", 1.03), ("🇮🇹 Италия", 1.03), ("🇪🇸 Испания", 1.02),
]
UPGRADES = {
    "infectivity": ("Заразность", "Увеличивает результат игровой волны.", "exp", 18, 12),
    "resilience": ("Устойчивость", "Смягчает отрицательные эффекты мировых событий.", "exp", 16, 11),
    "adaptation": ("Адаптация", "Даёт небольшой универсальный игровой бонус.", "exp", 20, 13),
    "research": ("Исследования", "Увеличивает био-опыт за волну.", "exp", 15, 10),
    "economy": ("Экономика", "Увеличивает монеты за волну.", "coins", 100, 60),
}
EVENTS = [
    ("Новая вакцина", "Мировая активность временно замедлена.", 0.78, 0.90),
    ("Закрытие границ", "Игровой мир стал менее связанным.", 0.84, 0.95),
    ("Мировая паника", "Волны получают повышенную награду.", 1.12, 1.20),
    ("Научный прорыв", "Исследования приносят больше опыта.", 1.04, 1.18),
    ("Спокойный период", "Нейтральное мировое событие.", 1.00, 1.00),
]
WORLD_CAP = 8_000_000_000
WAVE_COOLDOWN = 5 * 60
DAILY_COINS, DAILY_EXP = 250, 35


def now():
    return datetime.now(timezone.utc)

def stamp(dt=None):
    return (dt or now()).isoformat()

def parse_dt(value):
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return now() - timedelta(days=1)

def db():
    os.makedirs(config.DATA_DIR, exist_ok=True)
    c = sqlite3.connect(config.DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c

def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS world_players(
          user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
          lab_name TEXT NOT NULL DEFAULT 'Новая лаборатория', country TEXT,
          country_bonus REAL NOT NULL DEFAULT 1.0, coins INTEGER NOT NULL DEFAULT 1000,
          bio_exp INTEGER NOT NULL DEFAULT 0, infected INTEGER NOT NULL DEFAULT 0,
          waves INTEGER NOT NULL DEFAULT 0, last_wave TEXT, last_daily TEXT,
          created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS world_upgrades(
          user_id INTEGER NOT NULL, branch TEXT NOT NULL, level INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY(user_id, branch), FOREIGN KEY(user_id) REFERENCES world_players(user_id)
        );
        CREATE TABLE IF NOT EXISTS world_stats(
          id INTEGER PRIMARY KEY CHECK(id=1), infected_total INTEGER NOT NULL DEFAULT 0,
          waves_total INTEGER NOT NULL DEFAULT 0, coins_earned INTEGER NOT NULL DEFAULT 0,
          exp_earned INTEGER NOT NULL DEFAULT 0, research_total INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS world_event(
          id INTEGER PRIMARY KEY CHECK(id=1), title TEXT, description TEXT,
          spread REAL, reward REAL, ends_at TEXT
        );
        INSERT OR IGNORE INTO world_stats(id) VALUES(1);
        """)
        # Безопасная однократная миграция старых балансов и опыта; старые таблицы не удаляются.
        try:
            c.execute("""INSERT OR IGNORE INTO world_players(user_id,username,first_name,lab_name,coins,bio_exp,created_at)
                SELECT p.user_id,p.username,p.first_name,COALESCE(l.lab_name,'Новая лаборатория'),
                       MAX(1000,p.balance),COALESCE(l.bio_exp,0),?
                FROM players p LEFT JOIN labs l ON l.user_id=p.user_id""", (stamp(),))
        except sqlite3.OperationalError:
            pass
        c.commit()
    ensure_event()

def ensure_event():
    with db() as c:
        row = c.execute("SELECT * FROM world_event WHERE id=1").fetchone()
        if row and parse_dt(row["ends_at"]) > now():
            return
        title, desc, spread, reward = random.choice(EVENTS)
        c.execute("INSERT OR REPLACE INTO world_event VALUES(1,?,?,?,?,?)",
                  (title, desc, spread, reward, stamp(now()+timedelta(hours=6))))

def event_data():
    ensure_event()
    with db() as c:
        return c.execute("SELECT * FROM world_event WHERE id=1").fetchone()

def player(user):
    with db() as c:
        row = c.execute("SELECT * FROM world_players WHERE user_id=?", (user.id,)).fetchone()
        if not row:
            c.execute("INSERT INTO world_players(user_id,username,first_name,created_at) VALUES(?,?,?,?)",
                      (user.id, user.username or "", user.first_name or "Игрок", stamp()))
            for key in UPGRADES:
                c.execute("INSERT INTO world_upgrades(user_id,branch,level) VALUES(?,?,0)", (user.id,key))
            row = c.execute("SELECT * FROM world_players WHERE user_id=?", (user.id,)).fetchone()
        else:
            c.execute("UPDATE world_players SET username=?,first_name=? WHERE user_id=?",
                      (user.username or "", user.first_name or "Игрок", user.id))
        # Восстанавливаем отсутствующие строки улучшений для игроков, перенесённых из старой БД.
        for key in UPGRADES:
            c.execute("INSERT OR IGNORE INTO world_upgrades(user_id,branch,level) VALUES(?,?,0)", (user.id,key))
        return row

def upgrades(user_id):
    with db() as c:
        rows = c.execute("SELECT branch,level FROM world_upgrades WHERE user_id=?", (user_id,)).fetchall()
        return {r["branch"]: r["level"] for r in rows}

def kb(rows):
    return InlineKeyboardMarkup(inline_keyboard=rows)

def main_kb():
    return kb([
      [InlineKeyboardButton(text="👤 Профиль", callback_data="profile"), InlineKeyboardButton(text="🌍 Заразить", callback_data="wave")],
      [InlineKeyboardButton(text="🧪 Улучшения", callback_data="upgrades"), InlineKeyboardButton(text="🌐 Статистика мира", callback_data="stats")],
      [InlineKeyboardButton(text="🏆 Рейтинг", callback_data="rating"), InlineKeyboardButton(text="🎁 Ежедневная награда", callback_data="daily")],
    ])

def back(): return [InlineKeyboardButton(text="⬅️ Назад", callback_data="home")]

def profile_text(p):
    name = ("@"+p["username"]) if p["username"] else p["first_name"]
    country = p["country"] or "не выбрана"
    lab_bid = 1 + sum(upgrades(p["user_id"]).values())
    return (f"<blockquote>Профиль: {name}\n\nНазвание лабы: {p['lab_name']}\n"
            f"Страна: {country}\nBid: {lab_bid}\nБаланс: {p['coins']} монет\n"
            f"Опыт: {p['bio_exp']}\nЖертв заражено: {p['infected']:,}</blockquote>\n\nВыберите действие:")

async def show_home(target, user):
    p = player(user)
    if not p["country"]:
        await target("🌍 Сначала выбери стартовую страну. Она закрепится за лабораторией навсегда.", reply_markup=country_kb())
    else:
        await target(profile_text(p), reply_markup=main_kb())

def country_kb():
    rows=[]
    for i in range(0,len(COUNTRIES),2):
        rows.append([InlineKeyboardButton(text=COUNTRIES[j][0],callback_data=f"country:{j}") for j in range(i,min(i+2,len(COUNTRIES)))])
    return kb(rows)

@dp.message()
async def entry(message: Message):
    await show_home(lambda text, reply_markup=None: message.answer(text, reply_markup=reply_markup), message.from_user)

@dp.callback_query(F.data.startswith("country:"))
async def choose_country(call: CallbackQuery):
    player(call.from_user)
    idx=int(call.data.split(":")[1])
    name,bonus=COUNTRIES[idx]
    with db() as c:
        c.execute("UPDATE world_players SET country=?,country_bonus=? WHERE user_id=? AND country IS NULL",(name,bonus,call.from_user.id))
    await call.answer("Страна закреплена")
    p=player(call.from_user)
    await call.message.edit_text(profile_text(p),reply_markup=main_kb())

@dp.callback_query(F.data=="home")
async def home(call):
    p=player(call.from_user); await call.answer()
    if not p["country"]: await call.message.edit_text("🌍 Выбери стартовую страну:",reply_markup=country_kb())
    else: await call.message.edit_text(profile_text(p),reply_markup=main_kb())

@dp.callback_query(F.data=="profile")
async def profile(call):
    p=player(call.from_user); await call.answer()
    await call.message.edit_text(profile_text(p),reply_markup=main_kb())

@dp.callback_query(F.data=="wave")
async def wave(call):
    p=player(call.from_user); await call.answer()
    if not p["country"]:
        await call.message.edit_text("Сначала выбери стартовую страну.",reply_markup=country_kb()); return
    if p["last_wave"]:
        left=WAVE_COOLDOWN-int((now()-parse_dt(p["last_wave"])).total_seconds())
        if left>0:
            await call.message.edit_text(f"⏳ Следующая игровая волна будет доступна через {left//60}:{left%60:02d}.",reply_markup=main_kb()); return
    lv=upgrades(call.from_user.id); ev=event_data()
    base=max(1,int((p["infected"]+100)*0.08))
    mult=(1+lv["infectivity"]*0.12+lv["adaptation"]*0.04)*p["country_bonus"]*ev["spread"]
    new=min(WORLD_CAP-p["infected"],max(1,int(base*mult)))
    if new<0: new=0
    coins=max(1,int((35+new*0.03)*(1+lv["economy"]*0.12)*ev["reward"]))
    exp=max(1,int((8+new*0.01)*(1+lv["research"]*0.15)*ev["reward"]))
    with db() as c:
        c.execute("UPDATE world_players SET infected=MIN(?,infected+?),coins=coins+?,bio_exp=bio_exp+?,waves=waves+1,last_wave=? WHERE user_id=?",
                  (WORLD_CAP,new,coins,exp,stamp(),call.from_user.id))
        c.execute("UPDATE world_stats SET infected_total=MIN(?,infected_total+?),waves_total=waves_total+1,coins_earned=coins_earned+?,exp_earned=exp_earned+? WHERE id=1",
                  (WORLD_CAP,new,coins,exp))
    await call.message.edit_text(f"🌍 <b>Игровая волна завершена!</b>\nНовых заражённых в симуляции: <b>{new:,}</b>\nНаграда: <b>+{coins} монет</b> и <b>+{exp} био-опыта</b>\n\nСобытие: <b>{ev['title']}</b>",reply_markup=main_kb())

@dp.callback_query(F.data=="upgrades")
async def upgrades_menu(call):
    lv=upgrades(call.from_user.id); rows=[]
    for key,(title,desc,currency,base,step) in UPGRADES.items():
        rows.append([InlineKeyboardButton(text=f"{title} · ур. {lv.get(key,0)}",callback_data=f"branch:{key}")])
    rows.append(back()); await call.answer()
    await call.message.edit_text("🧪 <b>Научный центр</b>\nВыбери направление развития лаборатории:",reply_markup=kb(rows))

@dp.callback_query(F.data.startswith("branch:"))
async def branch(call):
    key=call.data.split(":",1)[1]
    if key not in UPGRADES: await call.answer("Неизвестная ветка",show_alert=True); return
    p=player(call.from_user); lv=upgrades(call.from_user.id).get(key,0)
    title,desc,currency,base,step=UPGRADES[key]; cost=base+lv*step
    wallet=p["bio_exp"] if currency=="exp" else p["coins"]
    curr="био-опыта" if currency=="exp" else "монет"
    rows=[[InlineKeyboardButton(text=f"⬆️ Улучшить за {cost} {curr}",callback_data=f"buy:{key}")],back()]
    await call.answer(); await call.message.edit_text(f"🧬 <b>{title}</b>\n{desc}\n\nУровень: <b>{lv}</b>\nСледующий уровень: <b>{lv+1}</b>\nЦена: <b>{cost} {curr}</b>\nНа счету: {wallet} {curr}",reply_markup=kb(rows))

@dp.callback_query(F.data.startswith("buy:"))
async def buy(call):
    key=call.data.split(":",1)[1]
    if key not in UPGRADES: await call.answer("Ошибка",show_alert=True); return
    title,desc,currency,base,step=UPGRADES[key]; lv=upgrades(call.from_user.id).get(key,0); cost=base+lv*step
    col="bio_exp" if currency=="exp" else "coins"
    with db() as c:
        cur=c.execute(f"UPDATE world_players SET {col}={col}-? WHERE user_id=? AND {col}>=?",(cost,call.from_user.id,cost))
        if cur.rowcount:
            c.execute("UPDATE world_upgrades SET level=level+1 WHERE user_id=? AND branch=?",(call.from_user.id,key))
            if key=="research": c.execute("UPDATE world_stats SET research_total=research_total+1 WHERE id=1")
    if not cur.rowcount: await call.answer("Недостаточно средств",show_alert=True); return
    await call.answer("Улучшение приобретено!")
    await branch_refresh(call,key)

async def branch_refresh(call,key):
    p=player(call.from_user); lv=upgrades(call.from_user.id)[key]
    title,desc,currency,base,step=UPGRADES[key]; cost=base+lv*step; curr="био-опыта" if currency=="exp" else "монет"
    await call.message.edit_text(f"🧬 <b>{title}</b>\n{desc}\n\nУровень: <b>{lv}</b>\nСледующий уровень: <b>{lv+1}</b>\nЦена: <b>{cost} {curr}</b>",reply_markup=kb([[InlineKeyboardButton(text=f"⬆️ Улучшить за {cost} {curr}",callback_data=f"buy:{key}")],back()]))

@dp.callback_query(F.data=="stats")
async def stats(call):
    with db() as c:
        s=c.execute("SELECT * FROM world_stats WHERE id=1").fetchone()
        labs=c.execute("SELECT COUNT(*) FROM world_players WHERE country IS NOT NULL").fetchone()[0]
        countries=c.execute("SELECT COUNT(DISTINCT country) FROM world_players WHERE country IS NOT NULL AND infected>0").fetchone()[0]
    ev=event_data(); await call.answer()
    await call.message.edit_text(f"🌐 <b>Мировая статистика</b>\nВсего заражённых: <b>{s['infected_total']:,}</b>\nАктивных лабораторий: <b>{labs:,}</b>\nЗаражённых стран: <b>{countries}</b>\nПроведено волн: <b>{s['waves_total']:,}</b>\nЗаработано монет: <b>{s['coins_earned']:,}</b>\nПолучено био-опыта: <b>{s['exp_earned']:,}</b>\nПроведено исследований: <b>{s['research_total']:,}</b>\n\nТекущее событие: <b>{ev['title']}</b>\n{ev['description']}\nДо смены: {max(0,int((parse_dt(ev['ends_at'])-now()).total_seconds())//60)} мин.",reply_markup=kb([back()]))

@dp.callback_query(F.data=="rating")
async def rating(call):
    await call.answer()
    rows=[[InlineKeyboardButton(text="🌍 По заражённым",callback_data="rank:infected"),InlineKeyboardButton(text="🧬 По био-опыту",callback_data="rank:bio_exp")],
          [InlineKeyboardButton(text="🪙 По монетам",callback_data="rank:coins"),InlineKeyboardButton(text="🏢 По уровню лабы",callback_data="rank:lab")],back()]
    await call.message.edit_text("🏆 <b>Рейтинг игроков</b>\nВыбери категорию:",reply_markup=kb(rows))

@dp.callback_query(F.data.startswith("rank:"))
async def rank(call):
    key=call.data.split(":",1)[1]
    fields={"infected":("infected","заражённым"),"bio_exp":("bio_exp","био-опыту"),"coins":("coins","монетам"),"lab":("lab_level","уровню лаборатории")}
    if key not in fields: await call.answer(); return
    col,label=fields[key]
    with db() as c:
        if col=="lab_level":
            rows=c.execute("SELECT p.user_id,p.username,p.first_name,COALESCE(SUM(u.level),0) score FROM world_players p LEFT JOIN world_upgrades u ON u.user_id=p.user_id GROUP BY p.user_id ORDER BY score DESC,p.user_id LIMIT 10").fetchall()
            mine=c.execute("SELECT COALESCE(SUM(level),0) score FROM world_upgrades WHERE user_id=?",(call.from_user.id,)).fetchone()[0]
        else:
            rows=c.execute(f"SELECT user_id,username,first_name,{col} score FROM world_players ORDER BY score DESC,user_id LIMIT 10").fetchall()
            mine=c.execute(f"SELECT {col} FROM world_players WHERE user_id=?",(call.from_user.id,)).fetchone()[0]
        place=c.execute(f"SELECT COUNT(*)+1 FROM world_players WHERE {col if col!='lab_level' else 'user_id'} > ?",(mine,)).fetchone()[0] if col!='lab_level' else c.execute("SELECT COUNT(*)+1 FROM (SELECT user_id,SUM(level) score FROM world_upgrades GROUP BY user_id HAVING score>?)",(mine,)).fetchone()[0]
    lines=[f"🏆 <b>Топ по {label}</b>"]
    for i,r in enumerate(rows,1):
        nm="@"+r["username"] if r["username"] else r["first_name"]
        lines.append(f"{i}. {nm} — {r['score']:,}")
    if not any(r["user_id"]==call.from_user.id for r in rows): lines.append(f"\nТвоё место: <b>{place}</b> · {mine:,}")
    await call.answer(); await call.message.edit_text("\n".join(lines),reply_markup=kb([back()]))

@dp.callback_query(F.data=="daily")
async def daily(call):
    p=player(call.from_user); last=parse_dt(p["last_daily"])
    if p["last_daily"] and now()-last<timedelta(hours=24):
        left=timedelta(hours=24)-(now()-last); await call.answer(f"Награда уже получена. Осталось {left.seconds//3600} ч. {(left.seconds%3600)//60} мин.",show_alert=True); return
    with db() as c:
        c.execute("UPDATE world_players SET coins=coins+?,bio_exp=bio_exp+?,last_daily=? WHERE user_id=?",(DAILY_COINS,DAILY_EXP,stamp(),call.from_user.id))
        c.execute("UPDATE world_stats SET coins_earned=coins_earned+?,exp_earned=exp_earned+? WHERE id=1",(DAILY_COINS,DAILY_EXP))
    await call.answer("Награда получена!")
    await call.message.edit_text(f"🎁 <b>Ежедневная награда получена!</b>\n+{DAILY_COINS} монет\n+{DAILY_EXP} био-опыта",reply_markup=main_kb())

async def event_rotator():
    while True:
        try: ensure_event()
        except Exception: log.exception("Ошибка обновления мирового события")
        await asyncio.sleep(60)

async def main():
    init_db()
    asyncio.create_task(event_rotator())
    log.info("Iris запущен")
    await dp.start_polling(bot)

if __name__=="__main__":
    asyncio.run(main())
