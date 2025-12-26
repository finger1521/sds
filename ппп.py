import asyncio
import random
import json
import os
from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.exceptions import TelegramBadRequest
from apscheduler.schedulers.asyncio import AsyncIOScheduler

# ================= НАСТРОЙКИ =================
TOKEN = "8273723382:AAGCoN8iiJ21Aj2ErBToOmqqE0UIx0c1Rws"
SAVE_FILE = "tree_event_data.json"

COOLDOWN_MINUTES = 30
GOAL_MIN = 2500
GOAL_MAX = 3000

TOY_TYPES = {
    "common": {"name": "⚪ Простая игрушка", "points": 5, "chance": 60},
    "rare": {"name": "🔵 Синяя звезда", "points": 15, "chance": 25},
    "epic": {"name": "🟣 Волшебная гирлянда", "points": 40, "chance": 10},
    "legendary": {"name": "🟡 Золотой ангел", "points": 100, "chance": 5},
}

bot = Bot(token=TOKEN)
dp = Dispatcher()
scheduler = AsyncIOScheduler()

# ================= DB =================
db = {
    "global_progress": 0,
    "goal_progress": None,
    "users": {},
    "participants": set(),
    "main_msg_id": None,
    "chat_id": None,
}


# ================= SAVE / LOAD =================
def save_db():
    with open(SAVE_FILE, "w", encoding="utf-8") as f:
        json.dump({
            "global_progress": db["global_progress"],
            "goal_progress": db["goal_progress"],
            "users": {
                str(uid): {
                    "name": u["name"],
                    "inventory": u["inventory"],
                    "contribution": u["contribution"],
                    "last_get": u["last_get"].isoformat() if u["last_get"] else None
                } for uid, u in db["users"].items()
            },
            "participants": list(db["participants"]),
            "main_msg_id": db["main_msg_id"],
            "chat_id": db["chat_id"]
        }, f, ensure_ascii=False, indent=2)


def load_db():
    if not os.path.exists(SAVE_FILE):
        db["goal_progress"] = random.randint(GOAL_MIN, GOAL_MAX)
        save_db()
        return

    with open(SAVE_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    db["global_progress"] = data.get("global_progress", 0)
    db["goal_progress"] = data.get("goal_progress") or random.randint(GOAL_MIN, GOAL_MAX)
    db["users"] = {
        int(uid): {
            "name": u["name"],
            "inventory": u["inventory"],
            "contribution": u["contribution"],
            "last_get": datetime.fromisoformat(u["last_get"]) if u["last_get"] else None
        } for uid, u in data.get("users", {}).items()
    }
    db["participants"] = set(data.get("participants", []))
    db["main_msg_id"] = data.get("main_msg_id")
    db["chat_id"] = data.get("chat_id")


# ================= UI =================
def get_main_text():
    goal = db["goal_progress"]
    progress = min(db["global_progress"] / goal, 1)
    bar = "🔥" * int(progress * 10) + "❄️" * (10 - int(progress * 10))

    return (
        "🎄 **УКРАСЬ ЁЛКУ** 🎄\n\n"
        f"Прогресс: `{db['global_progress']}/{goal}`\n"
        f"[{bar}]"
    )


def main_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="🎁 Взять игрушку", callback_data="get_toy")
    kb.button(text="✨ Украсить", callback_data="decorate")
    kb.button(text="🏆 Лидеры", callback_data="leaderboard")
    kb.button(text="🎒 Инвентарь", callback_data="inventory")
    kb.adjust(2)
    return kb.as_markup()


def decorate_menu_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="🎯 Одну", callback_data="decorate_one")
    kb.button(text="🧺 Все", callback_data="decorate_all")
    kb.adjust(1)
    return kb.as_markup()


def decorate_pick_kb(user):
    kb = InlineKeyboardBuilder()
    used = set()
    for t in user["inventory"]:
        if t in used:
            continue
        used.add(t)
        kb.button(
            text=TOY_TYPES[t]["name"],
            callback_data=f"decorate_pick:{t}"
        )
    kb.adjust(1)
    return kb.as_markup()


async def update_main_message():
    if not db["chat_id"] or not db["main_msg_id"]:
        return
    try:
        await bot.edit_message_text(
            chat_id=db["chat_id"],
            message_id=db["main_msg_id"],
            text=get_main_text(),
            reply_markup=main_kb(),
            parse_mode="Markdown"
        )
    except TelegramBadRequest:
        pass


# ================= LOGIC =================
async def logic_get_toy(uid, name):
    now = datetime.now()
    user = db["users"].setdefault(uid, {
        "name": name,
        "inventory": [],
        "contribution": 0,
        "last_get": None
    })

    if user["last_get"] and now - user["last_get"] < timedelta(minutes=COOLDOWN_MINUTES):
        mins = int((timedelta(minutes=COOLDOWN_MINUTES) - (now - user["last_get"])).total_seconds() // 60)
        return False, f"⏳ {mins} мин"

    pool = []
    for k, v in TOY_TYPES.items():
        pool.extend([k] * v["chance"])
    toy = random.choice(pool)

    user["inventory"].append(toy)
    user["last_get"] = now
    db["participants"].add(uid)
    save_db()

    return True, f"🎁 {TOY_TYPES[toy]['name']} (+{TOY_TYPES[toy]['points']})"


async def logic_decorate_one(uid, toy_key=None):
    user = db["users"].get(uid)
    if not user or not user["inventory"]:
        return False, "❌ Пусто"

    if toy_key:
        if toy_key not in user["inventory"]:
            return False, "❌ Нет"
        user["inventory"].remove(toy_key)
    else:
        toy_key = user["inventory"].pop()

    toy = TOY_TYPES[toy_key]
    db["global_progress"] = min(db["global_progress"] + toy["points"], db["goal_progress"])
    user["contribution"] += toy["points"]

    save_db()
    await update_main_message()
    return True, f"✨ {toy['name']}"


async def logic_decorate_all(uid):
    user = db["users"].get(uid)
    if not user or not user["inventory"]:
        return False, "❌ Пусто"

    total = sum(TOY_TYPES[t]["points"] for t in user["inventory"])
    count = len(user["inventory"])
    user["inventory"].clear()

    db["global_progress"] = min(db["global_progress"] + total, db["goal_progress"])
    user["contribution"] += total

    save_db()
    await update_main_message()
    return True, f"🧺 Все ({count}) +{total}"


# ================= HANDLERS =================
@dp.message(Command("start"))
async def start(message: types.Message):
    if message.chat.type == "private":
        return
    msg = await message.answer(get_main_text(), reply_markup=main_kb(), parse_mode="Markdown")
    db["main_msg_id"] = msg.message_id
    db["chat_id"] = message.chat.id
    save_db()
    try:
        await bot.pin_chat_message(db["chat_id"], db["main_msg_id"])
    except:
        pass


@dp.message(Command("tree"))
async def cmd_tree(msg: types.Message):
    if db["main_msg_id"] and db["chat_id"]:
        try:
            await msg.bot.edit_message_text(
                chat_id=db["chat_id"],
                message_id=db["main_msg_id"],
                text=get_main_text(),
                reply_markup=main_kb(),
                parse_mode="Markdown"
            )
            return
        except:
            pass
    m = await msg.answer(get_main_text(), reply_markup=main_kb(), parse_mode="Markdown")
    db["main_msg_id"] = m.message_id
    db["chat_id"] = msg.chat.id
    save_db()
    try:
        await msg.bot.pin_chat_message(db["chat_id"], db["main_msg_id"])
    except:
        pass


@dp.message(Command("reset"))
async def cmd_reset(msg: types.Message):
    chat_member = await msg.chat.get_member(msg.from_user.id)
    if not (chat_member.is_chat_admin() or chat_member.is_chat_creator()):
        return await msg.answer("❌ Только для админов!")

    db["global_progress"] = 0
    db["goal_progress"] = random.randint(GOAL_MIN, GOAL_MAX)
    db["users"].clear()
    db["participants"].clear()
    save_db()

    m = await msg.answer(
        f"🎄 **НОВЫЙ ИВЕНТ: УКРАСЬ ЁЛКУ** 🎄\n\nПрогресс: `0/{db['goal_progress']}`\n[{'❄️' * 10}]",
        reply_markup=main_kb(),
        parse_mode="Markdown"
    )
    db["main_msg_id"] = m.message_id
    db["chat_id"] = msg.chat.id
    save_db()
    try:
        await msg.bot.pin_chat_message(db["chat_id"], db["main_msg_id"])
    except:
        pass
    await msg.answer("✅ Ивент успешно перезапущен и закреплен.")


# ================= CALLBACKS =================
@dp.callback_query(F.data == "get_toy")
async def cb_get(cb: types.CallbackQuery):
    ok, text = await logic_get_toy(cb.from_user.id, cb.from_user.full_name)
    await cb.answer(text, show_alert=True)


@dp.message(Command("get_toy"))
async def cmd_get(msg: types.Message):
    ok, text = await logic_get_toy(msg.from_user.id, msg.from_user.full_name)
    await msg.answer(text)


@dp.callback_query(F.data == "decorate")
async def cb_decorate(cb: types.CallbackQuery):
    await cb.message.answer("✨ Как украшаем?", reply_markup=decorate_menu_kb())
    await cb.answer()


@dp.message(Command("decorate"))
async def cmd_decorate(msg: types.Message):
    await msg.answer("✨ Как украшаем?", reply_markup=decorate_menu_kb())


@dp.callback_query(F.data == "decorate_all")
async def cb_all(cb: types.CallbackQuery):
    ok, text = await logic_decorate_all(cb.from_user.id)
    msg = await cb.message.answer(text + f"\n🌟 Прогресс: {db['global_progress']}/{db['goal_progress']}")
    await asyncio.sleep(5)
    await msg.delete()
    await cb.answer()


@dp.callback_query(F.data == "decorate_one")
async def cb_one(cb: types.CallbackQuery):
    user = db["users"].get(cb.from_user.id)
    if not user or not user["inventory"]:
        return await cb.answer("❌ Пусто", show_alert=True)
    await cb.message.answer("🎯 Выберите:", reply_markup=decorate_pick_kb(user))
    await cb.answer()


@dp.callback_query(F.data.startswith("decorate_pick:"))
async def cb_pick(cb: types.CallbackQuery):
    toy = cb.data.split(":")[1]
    ok, text = await logic_decorate_one(cb.from_user.id, toy)

    # Временное сообщение о прогрессе
    msg = await cb.message.answer(text + f"\n🌟 Прогресс: {db['global_progress']}/{db['goal_progress']}")
    await asyncio.sleep(5)
    await msg.delete()

    # Удаляем меню выбора игрушки
    try:
        await cb.message.delete()
    except:
        pass

    await cb.answer()


@dp.callback_query(F.data == "leaderboard")
async def cb_leaderboard(cb: types.CallbackQuery):
    top = sorted(db["users"].items(), key=lambda x: x[1]["contribution"], reverse=True)[:5]
    text = "🏆 ТОП ДЕКОРАТОРОВ:\n" + "\n".join(
        [f"{i + 1}. {d['name']} — {d['contribution']} 🌟" for i, (u, d) in enumerate(top)]
    )
    msg = await cb.message.answer(text)
    await asyncio.sleep(10)
    await msg.delete()
    await cb.answer()


@dp.callback_query(F.data == "inventory")
async def cb_inventory(cb: types.CallbackQuery):
    user = db["users"].get(cb.from_user.id)
    if not user or not user["inventory"]:
        msg = await cb.message.answer("🎒 Твой инвентарь пустой.")
        await asyncio.sleep(10)
        await msg.delete()
        return await cb.answer()
    counts = {}
    for t in user["inventory"]:
        name = TOY_TYPES[t]["name"]
        counts[name] = counts.get(name, 0) + 1
    text = "🎒 В ИНВЕНТАРЕ:\n" + "\n".join([f"• {k}: {v} шт." for k, v in counts.items()])
    msg = await cb.message.answer(text)
    await asyncio.sleep(10)
    await msg.delete()
    await cb.answer()

# ================= MICROSERVER =================
from aiohttp import web

async def health(request):
    return web.Response(text="OK")  # UptimeRobot просто отримує OK

async def run_web():
    app = web.Application()
    app.router.add_get("/", health)  # URL / відповідає OK
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", 8080)  # Replit слухає порт 8080
    await site.start()

# ================= RUN =================
async def main():
    load_db()
    scheduler.add_job(save_db, "interval", minutes=5)
    scheduler.start()

    # запускаємо сервер
    await run_web()

    # запускаємо бота
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
