from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_FLOOR
import random
import math
import datetime as dt
import os
import sys
import socket
import threading
import time

try:
    import msvcrt  # type: ignore
except Exception:
    msvcrt = None  # type: ignore

try:
    import fcntl  # type: ignore
except Exception:
    fcntl = None  # type: ignore

try:
    import ctypes
    from ctypes import wintypes
except Exception:
    ctypes = None  # type: ignore
    wintypes = None  # type: ignore

import telebot
from telebot.types import CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton

from .config import Settings
from .constants import (
    BANK_OPTIONS,
    MIN_WITHDRAW_POINTS,
    POINTS_PER_RUB,
    REFERRAL_BONUS_POINTS,
    WITHDRAW_OPTIONS_RUB,
)
from .db import Database
from . import keyboards as kb_module
from .keyboards import (
    admin_add_task_type_kb,
    admin_menu_kb,
    admin_review_submission_kb,
    admin_review_withdraw_kb,
    back_inline_kb,
    banks_kb,
    confirm_withdraw_kb,
    invite_kb,
    main_menu_kb,
    profile_kb,
    minigames_menu_kb,
    mines_params_kb,
    mines_size_kb,
    mines_mines_kb,
    mines_confirm_kb,
    mines_field_kb,
    farm_points_kb,
    wheel_kb,
    dice_kb,
    support_kb,
    tasks_menu_kb,
    channel_task_kb,
    repeat_offer_kb,
    tiktok_task_kb,
    withdraw_menu_kb,
    boosts_kb,
    shop_main_kb,
    shop_vip_kb,
    shop_confirm_kb,
    shop_vip_extend_kb,
    shop_vip_success_kb,
    shop_farm_kb,
    shop_farm_success_kb,
    shop_titles_kb,
    shop_titles_ready_kb,
    shop_nick_colors_kb,
    shop_emoji_kb,
    shop_emoji_pack_kb,
    shop_emoji_success_kb,
    rating_main_kb,
    rating_back_kb,
    duels_main_kb,
    duel_stake_kb,
    duel_type_kb,
    duel_rps_kb,
    duel_rematch_offer_kb,
    duel_rematch_answer_kb,
    duel_rematch_stake_kb,
    duel_rematch_opponent_choice_kb,
)


@dataclass
class Session:
    awaiting_proof_task_id: int | None = None
    awaiting_proof_task_code: str | None = None
    withdraw_amount_rub: int | None = None
    withdraw_bank: str | None = None
    withdraw_requisites: str | None = None
    admin_expect_user_lookup: bool = False
    admin_add_task_step: str | None = None
    admin_add_task_code: str | None = None
    admin_add_task_title: str | None = None
    admin_add_task_desc: str | None = None
    admin_add_task_reward: int | None = None
    admin_add_task_limits: str | None = None
    admin_add_task_comment_text: str | None = None
    last_channel_task_chat_id: int | None = None
    last_channel_task_message_id: int | None = None
    warned_channel_check_unavailable: bool = False

    # shop flows
    shop_vip_plan: str | None = None
    shop_farm_plan: str | None = None
    shop_expect_custom_title: bool = False
    shop_custom_title_pending: str | None = None

    # mini games: mines 3.0
    mines_state: str = "none"  # none|setup|confirm|active
    mines_size: int | None = None
    mines_mines: int | None = None
    mines_bet: int | None = None
    mines_opened: set[int] = field(default_factory=set)
    mines_mine_cells: set[int] = field(default_factory=set)
    mines_started_at: float | None = None

    mines_insurance: bool = False
    mines_luck_boost_active: bool = False

    # farm

    # dice vs bot (Telegram 🎲)
    dice_active: bool = False
    dice_bet: int | None = None
    dice_bot_value: int | None = None

    # wheel (Telegram 🎲)
    wheel_active: bool = False
    wheel_bet: int | None = None

    # duels creation
    duel_stake: int | None = None
    duel_game_type: str | None = None

    # rematch (KNB) state
    rematch_with_user: int | None = None
    rematch_base_duel_id: int | None = None
    rematch_pending_stake: int | None = None
    rematch_role: str | None = None  # 'initiator' or 'opponent'


def _parse_start_ref(text: str) -> int | None:
    # expected: "/start 123456789" (inviter user_id)
    parts = (text or "").split(maxsplit=1)
    if len(parts) < 2:
        return None
    payload = parts[1].strip()
    if payload.isdigit():
        try:
            return int(payload)
        except ValueError:
            return None
    return None


def _is_admin(user_id: int, settings: Settings) -> bool:
    return user_id == settings.admin_id


def _acquire_single_instance_lock(lock_path: str) -> object | None:
    os.makedirs(os.path.dirname(lock_path) or ".", exist_ok=True)
    f = open(lock_path, "a+", encoding="utf-8")
    try:
        f.seek(0)
        if f.read(1) != "1":
            f.seek(0)
            f.write("1")
            f.flush()
        f.seek(0)
        if os.name == "nt" and msvcrt is not None:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
        elif fcntl is not None:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)  # type: ignore[attr-defined]
        else:
            # No locking backend available; best-effort single instance.
            pass
    except OSError:
        try:
            f.close()
        except Exception:
            pass
        return None
    return f


def _acquire_single_instance_port(port: int) -> socket.socket | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind(("127.0.0.1", int(port)))
        s.listen(1)
    except OSError:
        try:
            s.close()
        except Exception:
            pass
        return None
    return s


def _acquire_windows_mutex(name: str) -> int | None:
    if os.name != "nt" or ctypes is None or wintypes is None:
        return 1
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_mutex = kernel32.CreateMutexW
    create_mutex.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    create_mutex.restype = wintypes.HANDLE

    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL

    handle = create_mutex(None, True, name)
    if not handle:
        return None
    # 183 = ERROR_ALREADY_EXISTS
    if ctypes.get_last_error() == 183:
        close_handle(handle)
        return None
    return int(handle)


def main() -> None:
    # Single-instance guard (Windows mutex): if another copy is running, exit.
    mutex = _acquire_windows_mutex("Local\\BOTZD_TELEGRAM_BOT_LOCK")
    if mutex is None:
        return

    lock_handle = _acquire_single_instance_lock(os.path.join(os.getcwd(), ".bot.lock"))

    settings = Settings.from_env()
    db = Database(settings.database_path)
    db.init()
    db.ensure_default_tasks()

    bot = telebot.TeleBot(settings.bot_token, parse_mode=None)
    sessions: dict[int, Session] = {}
    sessions_lock = threading.Lock()
    warned_admin_channel_access: bool = False

    def session(user_id: int) -> Session:
        with sessions_lock:
            if user_id not in sessions:
                sessions[user_id] = Session()
            return sessions[user_id]

    def reset_user_flow(user_id: int) -> None:
        s = session(user_id)
        s.awaiting_proof_task_id = None
        s.awaiting_proof_task_code = None
        s.withdraw_amount_rub = None
        s.withdraw_bank = None
        s.withdraw_requisites = None

    def reset_admin_flow(user_id: int) -> None:
        s = session(user_id)
        s.admin_expect_user_lookup = False
        s.admin_add_task_step = None
        s.admin_add_task_code = None
        s.admin_add_task_title = None
        s.admin_add_task_desc = None
        s.admin_add_task_reward = None
        s.admin_add_task_limits = None
        s.admin_add_task_comment_text = None

    # --- helpers ---

    FARM_REWARD = 10
    FARM_COOLDOWN_SECONDS = 90
    FARM_DAILY_LIMIT = 300
    FARM_REFERRAL_BONUS_PER_ACTIVE = 2
    FARM_STREAK_BONUSES = {3: 5, 7: 20, 14: 50}
    FARM_BOOSTER_COST = 50
    FARM_BOOSTER_MULTIPLIER = 2
    FARM_BOOSTER_DURATION_SECONDS = 24 * 60 * 60
    WHEEL_PAID_SPIN_COST = 1000

    WHEEL_REWARDS = {
        100: {
            1: ("❌ Ничего", None),
            2: ("💰 +125 баллов", {"points": 125}),
            3: ("💰 +150 баллов", {"points": 150}),
            4: ("🎁 x2 фарм на 10 минут", {"farm": (2, 10)}),
            5: ("💰 +200 баллов", {"points": 200}),
            6: ("🎉 x2 фарм на 20 минут", {"farm": (2, 20)}),
        },
        500: {
            1: ("❌ Ничего", None),
            2: ("💰 +600 баллов", {"points": 600}),
            3: ("💰 +700 баллов", {"points": 700}),
            4: ("🎁 x2 фарм на 15 минут", {"farm": (2, 15)}),
            5: ("💰 +900 баллов", {"points": 900}),
            6: ("🎉 x2 фарм на 30 минут", {"farm": (2, 30)}),
        },
        1000: {
            1: ("❌ Ничего", None),
            2: ("💰 +1200 баллов", {"points": 1200}),
            3: ("💰 +1500 баллов", {"points": 1500}),
            4: ("🎁 x2 фарм на 30 минут", {"farm": (2, 30)}),
            5: ("💰 +1800 баллов", {"points": 1800}),
            6: ("🎉 x3 фарм на 15 минут", {"farm": (3, 15)}),
        },
    }

    WHEEL_BETS = tuple(WHEEL_REWARDS.keys())

    DICE_BETS = (100, 500, 1000)
    DICE_MAX_GAMES_PER_HOUR = 20
    DUEL_COMMISSION_PCT = 10  # комиссия 10% от общего банка

    def _fmt_mmss(seconds: int) -> str:
        seconds = max(0, int(seconds))
        mm = seconds // 60
        ss = seconds % 60
        return f"{mm:02d}:{ss:02d}"

    def _fmt_mss(seconds: int) -> str:
        seconds = max(0, int(seconds))
        mm = seconds // 60
        ss = seconds % 60
        return f"{mm}:{ss:02d}"

    def _fmt_int(n: int | None) -> str:
        try:
            return f"{int(n or 0):,}".replace(",", " ")
        except Exception:
            return "0"

    def _fmt_date_ddmmyyyy(ts: int) -> str:
        try:
            d = dt.datetime.utcfromtimestamp(int(ts))
            return d.strftime("%d.%m.%Y")
        except Exception:
            return "-"

    def _fmt_hhmmss(seconds: int) -> str:
        seconds = max(0, int(seconds))
        h = seconds // 3600
        m = (seconds % 3600) // 60
        s = seconds % 60
        return f"{h:02d}:{m:02d}:{s:02d}"

    def _shop_main_text() -> str:
        return (
            "🛒 МАГАЗИН\n\n"
            "Выберите улучшение:\n\n"
            "👑 VIP-статус\n"
            "⚡ Ускорение фарма\n"
            "🏷 Титулы и ник\n"
            "😎 Эмодзи\n"
            "⬅ Назад"
        )

    def _shop_vip_text() -> str:
        return (
            "👑 VIP-СТАТУС\n\n"
            "VIP даёт максимальные бонусы в боте:\n\n"
            "💰 +20% к наградам за задания\n"
            "⚡ x2 фарм баллов\n"
            "🎮 +5% к выигрышу в мини-играх\n"
            "⏱ Быстрый вывод средств\n"
            "⭐ VIP-иконка в профиле\n\n"
            "Статус активируется сразу после покупки."
        )

    def _vip_cost_rub(plan: str) -> int:
        if plan == "7":
            return 299
        if plan == "30":
            return 999
        if plan == "forever":
            return 2499
        return 0

    def _vip_add_seconds(plan: str) -> int:
        if plan == "7":
            return 7 * 24 * 3600
        if plan == "30":
            return 30 * 24 * 3600
        if plan == "forever":
            # Year 3000-ish
            return 365 * 24 * 3600 * 1000
        return 0

    def _farm_plan_meta(plan: str) -> tuple[int, int, int]:
        # (price_rub, duration_seconds, multiplier)
        if plan == "x2_24":
            return (99, 24 * 3600, 2)
        if plan == "x3_24":
            return (199, 24 * 3600, 3)
        return (0, 0, 1)

    def _rub_to_points(rub: int) -> int:
        return int(max(0, int(rub))) * int(POINTS_PER_RUB)

    def _send_profile(chat_id: int, uid: int) -> None:
        info = db.get_user_level_info(uid)
        if not info:
            prof = db.get_profile(uid)
            level = "Активный" if prof["blocked"] == 0 else "Заблокирован"
            bot.send_message(
                chat_id,
                f"ID: {prof['user_id']}\n"
                f"Уровень: {level}\n"
                f"Выполнено заданий: {prof['completed_tasks']}\n"
                f"Приглашено друзей: {prof['referrals_count']}",
                reply_markup=main_menu_kb(),
            )
            return

        lines = [
            "💼 ПРОФИЛЬ\n",
            f"👤 ID: {info['user_id']}",
            f"💰 Баланс: {_fmt_int(info.get('balance_points'))} баллов",
            f"⭐ Уровень: {info['title']}",
            f"📈 XP: {_fmt_int(info.get('xp'))}",
        ]

        # Rank and position in top by level
        try:
            rank = db.rank_for_level(int(info.get("level") or 0))
            lines.append(f"💎 Ранг: {rank}")
            pos = db.get_user_rank_position_by_level(uid)
            if pos:
                lines.append(f"🏆 Место в топе по уровню: {pos['position']}")
        except Exception:
            pass

        ct = info.get("custom_title")
        if ct:
            lines.append(f"🏷 Титул: {ct}")

        if bool(info.get("vip_active")):
            lines.append("👑 Статус: VIP")
            lines.append(f"⏳ VIP до: {_fmt_date_ddmmyyyy(int(info.get('vip_until') or 0))}")
        else:
            lines.append("👑 Статус: Обычный")

        lines.append(f"👥 Рефералов: {info.get('referrals_count')}")

        bot.send_message(chat_id, "\n".join(lines), reply_markup=profile_kb())


    WHEEL_HOURLY_LIMIT = 20


    def _build_wheel_screen(uid: int) -> tuple[str, telebot.types.InlineKeyboardMarkup]:
        now_ts = int(time.time())
        hour_start = (now_ts // 3600) * 3600
        win_meta = db.get_wheel_window(uid) or {"hour_ts": 0, "games_in_hour": 0}
        if int(win_meta.get("hour_ts") or 0) != hour_start:
            games_in_hour = 0
        else:
            games_in_hour = int(win_meta.get("games_in_hour") or 0)
        left = max(0, int(WHEEL_HOURLY_LIMIT) - int(games_in_hour))

        lines = [
            "🎡 КОЛЕСО ФОРТУНЫ (🎲)\n",
            "Выберите ставку и бросьте кубик 🎲.",
            "Результат зависит от значения кубика.",
            "",
            f"Ограничение: максимум {WHEEL_HOURLY_LIMIT} игр в час.",
            f"Осталось в этом часу: {left}.",
            "",
            "Ставки:",
            "• 100 баллов",
            "• 500 баллов",
            "• 1000 баллов",
        ]
        return "\n".join(lines), wheel_kb()


    def _apply_wheel_spin(uid: int, use_free: bool) -> tuple[str, telebot.types.InlineKeyboardMarkup]:
        now_ts = int(time.time())
        today = dt.datetime.utcfromtimestamp(now_ts).date()
        st = db.get_wheel_state(uid) or {"last_spin_date": None, "free_spins_used": 0, "streak_days": 0, "vip_until": 0}
        last_raw = st.get("last_spin_date")
        last_date = dt.date.fromisoformat(last_raw) if last_raw else None
        streak_days = int(st.get("streak_days") or 0)
        free_used = int(st.get("free_spins_used") or 0)
        vip_until = int(st.get("vip_until") or 0)
        vip_active = vip_until > now_ts

        # recompute daily context
        if last_date is None or last_date != today:
            free_used = 0
            if last_date is None:
                streak_days = 0
            else:
                if last_date == today - dt.timedelta(days=1):
                    streak_days = max(1, streak_days + 1)
                else:
                    streak_days = 1

        base_free = 1 + (1 if vip_active else 0)
        has_free = free_used < base_free
        if use_free and not has_free:
            msg, km = _build_wheel_screen(uid)
            return "❌ Бесплатные спины на сегодня закончились.\n\n" + msg, km

        # paid spin: check balance
        if not use_free:
            bal = db.get_balance(uid)
            if bal < WHEEL_PAID_SPIN_COST:
                msg, km = _build_wheel_screen(uid)
                return "❌ Недостаточно баллов для платного спина.\n\n" + msg, km

        # probabilities
        super_mode = streak_days >= 7
        if use_free:
            # Бесплатный спин всегда даёт пустой результат
            reward_type = "nothing"
        else:
            r = random.random()
            if not super_mode:
                # normal spin
                if r < 0.4:
                    reward_type = "points"
                elif r < 0.6:
                    reward_type = "booster"
                elif r < 0.8:
                    reward_type = "respins"
                elif r < 0.85:
                    reward_type = "vip7"
                else:
                    reward_type = "nothing"
            else:
                # super spin: выше шанс редких наград
                if r < 0.3:
                    reward_type = "points"
                elif r < 0.55:
                    reward_type = "booster"
                elif r < 0.75:
                    reward_type = "respins"
                elif r < 0.9:
                    reward_type = "vip7"
                else:
                    reward_type = "nothing"

        text_lines: list[str] = ["🎡 Результат спина:\n"]
        # consume cost unless reward is respin
        if use_free:
            if reward_type != "respins":
                free_used += 1
        else:
            if reward_type != "respins":
                db.add_balance(uid, -WHEEL_PAID_SPIN_COST)

        # apply reward
        if reward_type == "points":
            amount = random.randint(50, 500)
            db.add_balance(uid, amount)
            text_lines.append(f"💰 Вы выиграли {amount} баллов!")
        elif reward_type == "booster":
            res = db.try_buy_farm_booster(
                uid,
                now_ts=now_ts,
                cost_points=0,
                duration_seconds=FARM_BOOSTER_DURATION_SECONDS,
                multiplier=2,
            )
            if res.get("ok"):
                text_lines.append("⚡ Вы получили x2 фарм на 24 часа!")
            else:
                db.add_balance(uid, 100)
                text_lines.append("⚡ У вас уже есть буст, вместо этого: +100 баллов!")
        elif reward_type == "respins":
            text_lines.append("🎟 Повторный спин! Эта попытка не потрачена — крутите ещё раз.")
        elif reward_type == "vip7":
            new_until = db.extend_vip_until(uid, now_ts=now_ts, add_seconds=7 * 24 * 3600)
            text_lines.append(
                "👑 Вам выпал VIP на 7 дней!\n" f"Действует до: {_fmt_date_ddmmyyyy(new_until)}"
            )
        else:
            text_lines.append("❌ Ничего не выпало в этот раз.")

        new_streak = 0 if super_mode else streak_days
        db.update_wheel_state(uid, last_spin_date=today.isoformat(), free_spins_used=free_used, streak_days=new_streak)

        msg, km = _build_wheel_screen(uid)
        text_lines.append("")
        text_lines.append(msg)
        return "\n".join(text_lines), km


    def _build_dice_screen() -> tuple[str, telebot.types.InlineKeyboardMarkup]:
        text = (
            "🎲 КОСТИ\n\n"
            "Ограничение: максимум 20 игр в час."
        )
        return text, dice_kb()


    def _duels_menu_text() -> str:
        return (
            "⚔ ДУЭЛИ (PvP)\n\n"
            "Сразись с другом за баллы.\n\n"
            "Создай дуэль, выбери ставку и тип игры:\n"
            "• 🎲 Кубики — чей бросок больше\n"
            "• ✊✋✌ КНБ — классический камень-ножницы-бумага\n\n"
            "Ставка заранее списывается с обоих игроков.\n"
            "Победитель получает банк минус комиссия 10%."
        )


    def _duel_commission_payout(stake: int) -> int:
        # Два игрока по stake, комиссия DUEL_COMMISSION_PCT% от банка
        bank = 2 * int(stake)
        payout = int(bank * (100 - DUEL_COMMISSION_PCT) / 100)
        return max(0, payout)


    def _format_level_leaderboard(uid: int) -> tuple[str, telebot.types.InlineKeyboardMarkup]:
        top = db.get_leaderboard_by_level(limit=10)
        me = db.get_user_rank_position_by_level(uid)
        lines: list[str] = ["🏆 Топ по уровню:\n"]
        for row in top:
            uname = ("@" + row["username"]) if row.get("username") else f"ID {row['user_id']}"
            lines.append(
                f"{row['pos']}. {uname} — ур. {row['level']} ({row['rank']}) · {row['experience']} XP"
            )
        if me:
            lines.append("")
            lines.append(
                f"Вы: место <b>{me['position']}</b>, уровень <b>{me['level']}</b>, ранг <b>{me['rank']}</b>"
            )
        return "\n".join(lines), rating_back_kb()


    def _format_balance_leaderboard(uid: int) -> tuple[str, telebot.types.InlineKeyboardMarkup]:
        top = db.get_leaderboard_by_balance(limit=10)
        me = db.get_user_rank_position_by_balance(uid)
        lines: list[str] = ["💰 Топ по балансу:\n"]
        for row in top:
            uname = ("@" + row["username"]) if row.get("username") else f"ID {row['user_id']}"
            lines.append(
                f"{row['pos']}. {uname} — {row['balance_points']} баллов, ур. {row['level']} ({row['rank']})"
            )
        if me:
            lines.append("")
            lines.append(
                f"Вы: место <b>{me['position']}</b>, баланс <b>{me['balance_points']}</b> баллов, ранг <b>{me['rank']}</b>"
            )
        return "\n".join(lines), rating_back_kb()

    def _send_withdraw_menu(chat_id: int, uid: int) -> None:
        reset_user_flow(uid)
        balance = db.get_balance(uid)
        can_30 = balance >= WITHDRAW_OPTIONS_RUB[0] * POINTS_PER_RUB
        can_50 = balance >= WITHDRAW_OPTIONS_RUB[1] * POINTS_PER_RUB
        bot.send_message(
            chat_id,
            "Минимум для вывода: 3000 баллов (30₽)",
            reply_markup=withdraw_menu_kb(can_30, can_50),
        )

    def _farm_build_screen_text(uid: int) -> tuple[str, dict]:
        st = db.get_farm_state(uid) or {}
        now_ts = int(time.time())
        last_farm = int(st.get("last_farm_time") or 0)
        elapsed = now_ts - last_farm
        wait = max(0, FARM_COOLDOWN_SECONDS - elapsed) if last_farm else 0
        can_claim = (last_farm == 0) or (elapsed >= FARM_COOLDOWN_SECONDS)

        booster_until = int(st.get("farm_booster_until") or 0)
        booster_active = booster_until > now_ts

        daily_used = int(st.get("farm_daily_points") or 0)
        daily_date = st.get("farm_daily_date")
        today = str(dt.datetime.utcfromtimestamp(now_ts).date())
        if not daily_date or str(daily_date) != today:
            daily_used = 0
        limit_reached = daily_used >= FARM_DAILY_LIMIT

        streak_days = int(st.get("farm_streak_days") or 0)

        txt = (
            "✨ Фарм баллов\n\n"
            "Нажимай кнопку и получай баллы бесплатно.\n\n"
            f"💰 Награда: +{FARM_REWARD} баллов\n"
            f"⏳ Кулдаун: 1 минута 30 секунд\n\n"
            f"🔥 Серия фарма: {max(0, streak_days)} дней\n"
            f"🏁 Лимит в день: {daily_used}/{FARM_DAILY_LIMIT}\n\n"
            "⬇ Используй кнопку ниже"
        )
        meta = {
            "can_claim": bool(can_claim) and (not limit_reached),
            "wait_seconds": int(wait),
            "limit_reached": bool(limit_reached),
            "booster_active": bool(booster_active),
            "daily_used": int(daily_used),
        }
        return txt, meta

    def _farm_send_or_edit(call: CallbackQuery | None, chat_id: int, message_id: int | None, uid: int) -> None:
        text, meta = _farm_build_screen_text(uid)
        kb = farm_points_kb(
            can_claim=bool(meta["can_claim"]),
            wait_seconds=int(meta["wait_seconds"]),
            limit_reached=bool(meta["limit_reached"]),
            booster_active=bool(meta["booster_active"]),
        )
        if call is not None and message_id is not None:
            bot.edit_message_text(text, chat_id=chat_id, message_id=message_id, reply_markup=kb)
        else:
            bot.send_message(chat_id, text, reply_markup=kb)

    def _notify_admin_once(text: str) -> None:
        nonlocal warned_admin_channel_access
        if warned_admin_channel_access:
            return
        warned_admin_channel_access = True
        try:
            bot.send_message(settings.admin_id, text)
        except Exception:
            pass

    # --- mini games: mines ---

    MINES_TIMEOUT_SECONDS = 5 * 60
    MINES_REVEAL_DELAY_SECONDS = 1.5
    MINES_CLEANUP_DELAY_SECONDS = 7.0
    MINES_MAX_WIN_MULTIPLIER = 10.0

    MINES_MAX_DIAMONDS_BY_SIZE = {3: 5, 6: 8}

    MINES_MULTIPLIERS: dict[tuple[int, int], dict[int, float]] = {
        # recommended tables (RTP-style):
        # 3×3 (9), mines 1–2, up to 5 diamonds
        (3, 1): {1: 1.35, 2: 1.85, 3: 2.50, 4: 3.40, 5: 4.80},
        (3, 2): {1: 1.35, 2: 1.85, 3: 2.50, 4: 3.40, 5: 4.80},
        # 6×6 (36), mines 5, up to 8 diamonds
        (6, 5): {1: 1.15, 2: 1.35, 3: 1.60, 4: 1.95, 5: 2.40, 6: 3.00, 7: 3.80, 8: 5.00},
    }

    def _mines_reset(user_id: int) -> None:
        s = session(user_id)
        s.mines_state = "none"
        s.mines_size = None
        s.mines_mines = None
        s.mines_bet = None
        s.mines_started_at = None
        s.mines_insurance = False
        s.mines_luck_boost_active = False
        s.mines_opened.clear()
        s.mines_mine_cells.clear()

    def _mines_total_cells(size: int) -> int:
        size = int(size)
        return size * size

    def _mines_allowed_size(size: int) -> bool:
        return int(size) in (3, 6)

    def _mines_allowed_mines(size: int, mines: int) -> bool:
        size = int(size)
        mines = int(mines)
        total = _mines_total_cells(size)
        if mines <= 0 or mines >= total:
            return False
        if size == 3:
            return mines in {1, 2, 3, 4, 5}
        if size == 6:
            return mines in {3, 5, 8, 12, 16, 20}
        return False

    def _mines_allowed_bet(bet: int) -> bool:
        return int(bet) in (50, 100, 250, 500)

    def _mines_survival_probability(total: int, mines: int, opened_safe: int) -> float:
        remaining_cells = int(total) - int(opened_safe)
        remaining_mines = int(mines)
        if remaining_cells <= 0:
            return 0.0
        safe_remaining = remaining_cells - remaining_mines
        if safe_remaining <= 0:
            return 0.0
        return safe_remaining / remaining_cells

    def _mines_fair_multiplier(total: int, mines: int, opened_safe: int) -> float:
        """Fair multiplier for cashing out after opened_safe safe cells."""
        total = int(total)
        mines = int(mines)
        opened_safe = int(opened_safe)
        safe_total = total - mines
        if opened_safe <= 0:
            return 1.0
        if opened_safe > safe_total:
            opened_safe = safe_total
        p = math.comb(safe_total, opened_safe) / math.comb(total, opened_safe)
        if p <= 0:
            return 0.0
        return 1.0 / p

    def _mines_cashout_amount(bet: int, multiplier: float) -> int:
        bet = int(bet)
        if multiplier <= 0:
            return 0
        return int(math.floor(bet * float(multiplier)))

    def _mines_multiplier(size: int, mines: int, opened_safe: int) -> float:
        size = int(size)
        mines = int(mines)
        opened_safe = int(opened_safe)
        if opened_safe <= 0:
            return 1.0

        table = MINES_MULTIPLIERS.get((size, mines))
        if table and opened_safe in table:
            mult = float(table[opened_safe])
        else:
            # fallback: fair multiplier
            mult = float(_mines_fair_multiplier(_mines_total_cells(size), mines, opened_safe))

        if mult > MINES_MAX_WIN_MULTIPLIER:
            mult = MINES_MAX_WIN_MULTIPLIER
        return mult

    def _mines_max_diamonds(size: int) -> int:
        return int(MINES_MAX_DIAMONDS_BY_SIZE.get(int(size), 8))

    def _mines_reveal_then_cleanup(
        *,
        chat_id: int,
        message_id: int,
        size: int,
        opened: set[int],
        mine_cells: set[int],
        final_text: str,
    ) -> None:
        def _worker() -> None:
            try:
                time.sleep(MINES_REVEAL_DELAY_SECONDS)
                bot.edit_message_reply_markup(
                    chat_id,
                    message_id,
                    reply_markup=mines_field_kb(
                        size=size,
                        opened_cells=set(opened),
                        mine_cells=set(mine_cells),
                        reveal=True,
                        disabled=True,
                    ),
                )
            except Exception:
                return

            try:
                time.sleep(MINES_CLEANUP_DELAY_SECONDS)
                bot.delete_message(chat_id, message_id)
            except Exception:
                pass

            try:
                bot.send_message(chat_id, final_text)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _mines_masked_grid(size: int, opened: set[int], bomb_cell: int) -> str:
        size = int(size)
        total = _mines_total_cells(size)
        bomb_cell = int(bomb_cell)
        opened = set(int(x) for x in opened)
        lines: list[str] = []
        for r in range(size):
            row: list[str] = []
            for c in range(size):
                idx = r * size + c + 1
                if idx > total:
                    continue
                if idx == bomb_cell:
                    row.append("💣")
                elif idx in opened:
                    row.append("💎")
                else:
                    row.append("⬛")
            lines.append(" ".join(row))
        return "\n".join(lines)

    def _mines_timeout_loop() -> None:
        while True:
            time.sleep(5)
            now = time.time()
            timed_out: list[tuple[int, int]] = []
            with sessions_lock:
                snapshot = list(sessions.items())
            for uid, s in snapshot:
                if s.mines_state != "active":
                    continue
                if not s.mines_started_at or not s.mines_bet:
                    continue
                if (now - float(s.mines_started_at)) >= MINES_TIMEOUT_SECONDS:
                    timed_out.append((uid, int(s.mines_bet)))

            for uid, bet in timed_out:
                # auto-loss; do not reveal the field
                _mines_reset(uid)
                try:
                    bot.send_message(uid, f"⏳ Время вышло (5 минут). Ставка {bet} проиграна.")
                except Exception:
                    pass

    threading.Thread(target=_mines_timeout_loop, daemon=True).start()

    def _handle_channel_unsub(user_id: int, task, st: dict) -> None:
        ok, reward_credited, repeat_used, new_status = db.try_transition_channel_unsub(user_id, task.id)
        if not ok:
            return
        deducted = int(reward_credited or task.reward_points)
        db.add_balance(user_id, -deducted)

        if new_status == "repeat_offer" and repeat_used == 0:
            bot.send_message(
                user_id,
                f"⚠ Вы отписались от канала {settings.channel_display or 'канала'}\n"
                f"С вашего баланса списано {deducted} баллов\n\n"
                "Хотите выполнить задание снова?\nНаграда будет уменьшена на 10%",
                reply_markup=repeat_offer_kb("channel"),
            )
        else:
            bot.send_message(
                user_id,
                f"⚠ Вы отписались от канала {settings.channel_display or 'канала'}\n"
                f"С вашего баланса списано {deducted} баллов",
            )

    def _task_state(user_id: int, task) -> dict:
        if not task:
            return {"status": "new", "repeat_used": 0, "reward_credited": 0}
        db.ensure_user_task(user_id, task.id)
        st = db.get_user_task(user_id, task.id)
        return st or {"status": "new", "repeat_used": 0, "reward_credited": 0}

    def _next_reward_for_task(user_id: int, task) -> int:
        st = _task_state(user_id, task)
        base = int(task.reward_points)
        reward = base
        if st["status"] == "repeat_offer":
            reward = int(base * 0.9)
        elif st["repeat_used"]:
            reward = int(base * 0.9)

        # VIP bonus: +20% to task rewards
        try:
            if db.is_vip_active(user_id, now_ts=int(time.time())):
                reward = int(math.floor(float(reward) * 1.20))
        except Exception:
            pass

        return int(reward)

    def _offer_repeat_tiktok(user_id: int, task_id: int) -> None:
        st = db.get_user_task(user_id, task_id)
        if not st:
            db.ensure_user_task(user_id, task_id)
            st = db.get_user_task(user_id, task_id)
        if st and int(st["repeat_used"]) == 0:
            db.update_user_task(user_id, task_id, status="repeat_offer")
            bot.send_message(
                user_id,
                "❌ Админ отклонил ваше задание.\nВы можете выполнить его повторно, награда −10%",
                reply_markup=repeat_offer_kb("tiktok"),
            )
        else:
            db.update_user_task(user_id, task_id, status="rejected")
            bot.send_message(user_id, "❌ Задание отклонено.")

    def _accept_repeat(user_id: int, task_code: str) -> None:
        if task_code == "tiktok":
            task = db.get_task_by_code("tiktok_comment")
            if not task:
                return
            db.update_user_task(user_id, task.id, status="new", repeat_used=1)
            bot.send_message(user_id, "Ок. Повторное выполнение доступно (награда −10%).")
            return
        if task_code == "channel":
            task = db.get_task_by_code("channel_subscribe")
            if not task:
                return
            db.update_user_task(user_id, task.id, status="new", repeat_used=1)
            bot.send_message(user_id, "Ок. Повторное выполнение доступно (награда −10%).")

    def _decline_repeat(user_id: int, task_code: str) -> None:
        if task_code == "tiktok":
            task = db.get_task_by_code("tiktok_comment")
            if task:
                db.update_user_task(user_id, task.id, status="refused", repeat_used=1)
            return
        if task_code == "channel":
            task = db.get_task_by_code("channel_subscribe")
            if task:
                db.update_user_task(user_id, task.id, status="refused", repeat_used=1)

    def _channel_on_activity(user_id: int, *, chat_id: int | None = None, message_id: int | None = None) -> None:
        task = db.get_task_by_code("channel_subscribe")
        if not task:
            return
        if not settings.channel_chat_id:
            return

        st = _task_state(user_id, task)

        # Store last task message if provided (so we can hide the button later).
        if chat_id is not None and message_id is not None:
            s = session(user_id)
            s.last_channel_task_chat_id = chat_id
            s.last_channel_task_message_id = message_id

        try:
            member = bot.get_chat_member(settings.channel_chat_id, user_id)
            status = getattr(member, "status", None)
            is_subbed = status in ("member", "administrator", "creator")
        except Exception as e:
            _notify_admin_once(
                "⚠ Не могу проверить подписку через getChatMember.\n"
                "Проверь, что бот добавлен админом в канал и что CHANNEL_CHAT_ID верный.\n\n"
                f"Ошибка: {e}"
            )
            if chat_id is not None:
                s = session(user_id)
                if not s.warned_channel_check_unavailable:
                    s.warned_channel_check_unavailable = True
                    bot.send_message(
                        chat_id,
                        "⚠ Сейчас не получается проверить подписку автоматически.\n"
                        "Админ должен добавить бота в канал администратором.",
                    )
            return

        # If already completed, only track unsubscribe.
        if st["status"] == "completed":
            if not is_subbed:
                _handle_channel_unsub(user_id, task, st)
            return

        # If not completed and subscribed -> auto-complete (only from allowed states)
        if is_subbed and st["status"] in ("new", "repeat_offer"):
            reward = _next_reward_for_task(user_id, task)
            repeat_used = int(st["repeat_used"])
            if st["status"] == "repeat_offer":
                repeat_used = 1
            if not db.try_mark_task_completed(user_id, task.id, reward_credited=reward, repeat_used=repeat_used):
                return
            lvl_res = db.add_balance(user_id, reward)
            db.inc_completed_tasks(user_id)

            target_chat = chat_id if chat_id is not None else user_id
            msg = (
                f"✅ Спасибо за подписку!\n"
                f"Вам начислено +{reward} баллов\n"
                f"🎖 Уровень: {lvl_res.get('new_title')}"
            )
            bot.send_message(target_chat, msg)

            if lvl_res.get("leveled_up"):
                bot.send_message(target_chat, "🎉 Поздравляем!\n" f"Вы достигли уровня: {lvl_res.get('new_title')}")

            # Hide the subscribe button if we know which message to edit
            s = session(user_id)
            if s.last_channel_task_chat_id and s.last_channel_task_message_id:
                try:
                    _show_channel_task(
                        s.last_channel_task_chat_id,
                        s.last_channel_task_message_id,
                        user_id,
                        edit=True,
                    )
                except Exception:
                    pass

    def _maybe_check_channel_unsub(user_id: int) -> None:
        task = db.get_task_by_code("channel_subscribe")
        if not task:
            return
        st = _task_state(user_id, task)
        if st["status"] != "completed":
            return
        if not settings.channel_chat_id:
            return
        try:
            member = bot.get_chat_member(settings.channel_chat_id, user_id)
            status = getattr(member, "status", None)
            is_subbed = status in ("member", "administrator", "creator")
        except Exception as e:
            _notify_admin_once(
                "⚠ Не могу проверить подписку через getChatMember.\n"
                "Проверь, что бот добавлен админом в канал и что CHANNEL_CHAT_ID верный.\n\n"
                f"Ошибка: {e}"
            )
            return

        if is_subbed:
            return

        _handle_channel_unsub(user_id, task, st)

    def _show_channel_task(chat_id: int, message_id: int | None, user_id: int, *, edit: bool) -> None:
        task = db.get_task_by_code("channel_subscribe")
        if not task:
            bot.send_message(chat_id, "Задание не найдено")
            return
        st = _task_state(user_id, task)

        channel_text = settings.channel_display or "канал"
        reward = _next_reward_for_task(user_id, task)

        if st["status"] == "completed":
            got = int(st["reward_credited"] or reward)
            text = f"✅ Подписка на канал {channel_text} выполнена\nВам начислено +{got} баллов"
        else:
            text = (
                f"Подпишитесь на канал {channel_text}\n"
                f"Награда: +{reward} баллов\n\n"
                "После подписки просто вернитесь в бота — проверка произойдет автоматически."
            )

        show_subscribe = st["status"] != "completed"

        kb = channel_task_kb(settings.channel_url, show_subscribe=show_subscribe)
        if edit and message_id is not None:
            bot.edit_message_text(text, chat_id, message_id)
            bot.edit_message_reply_markup(chat_id, message_id, reply_markup=kb)
            _channel_on_activity(user_id, chat_id=chat_id, message_id=message_id)
        else:
            msg = bot.send_message(chat_id, text, reply_markup=kb)
            s = session(user_id)
            s.last_channel_task_chat_id = msg.chat.id
            s.last_channel_task_message_id = msg.message_id
            _channel_on_activity(user_id, chat_id=msg.chat.id, message_id=msg.message_id)

    def _show_tiktok_task(chat_id: int, message_id: int | None, user_id: int, *, edit: bool) -> None:
        task = db.get_task_by_code("tiktok_comment")
        if not task:
            bot.send_message(chat_id, "Задание не найдено")
            return
        st = _task_state(user_id, task)
        reward = _next_reward_for_task(user_id, task)

        if st["status"] == "repeat_offer":
            bot.send_message(
                chat_id,
                "❌ Админ отклонил ваше задание.\nВы можете выполнить его повторно, награда −10%",
                reply_markup=repeat_offer_kb("tiktok"),
            )
            return

        text = (
            "Задание: Напишите комментарий в TikTok\n\n"
            "1️⃣ Найдите любое видео с 100 000+ лайков\n"
            "2️⃣ Вставьте комментарий ниже под видео:\n\n"
            "@zadaniya_za_cashBot в этом боте реально можно получить деньги выполняя легкие задания\n\n"
            "3️⃣ Сделайте скрин с вашим комментарием, ником и лайками\n\n"
            f"Награда: +{reward} баллов"
        )

        kb_state = "available"
        if st["status"] == "pending":
            kb_state = "pending"
        if st["status"] == "completed":
            kb_state = "completed"

        kb = tiktok_task_kb(kb_state)
        if edit and message_id is not None:
            bot.edit_message_text(text, chat_id, message_id)
            bot.edit_message_reply_markup(chat_id, message_id, reply_markup=kb)
        else:
            bot.send_message(chat_id, text, reply_markup=kb)

    def _start_tiktok_proof(user_id: int, chat_id: int) -> None:
        task = db.get_task_by_code("tiktok_comment")
        if not task:
            bot.send_message(chat_id, "Задание не найдено")
            return
        st = _task_state(user_id, task)
        if st["status"] == "pending":
            bot.send_message(chat_id, "🕒 Уже в обработке. Дождитесь проверки.")
            return
        if st["status"] == "completed":
            bot.send_message(chat_id, "✅ Задание уже выполнено.")
            return
        s = session(user_id)
        s.awaiting_proof_task_id = task.id
        s.awaiting_proof_task_code = task.code
        bot.send_message(chat_id, "Отправь скриншот (фото) одним сообщением.")

    @bot.message_handler(commands=["start"])
    def handle_start(message: Message) -> None:
        # Deep-link payload (referrals or duels)
        payload = None
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) > 1:
            payload = parts[1].strip()

        # Duel join deep-link: /start duel_CODE
        if payload and payload.lower().startswith("duel_"):
            code = payload[len("duel_") :]
            duel = db.get_duel_by_code(code)
            if not duel:
                bot.send_message(message.chat.id, "❌ Дуэль не найдена или устарела.")
                return
            if duel["status"] != "waiting" or duel["creator_id"] == message.from_user.id:
                bot.send_message(message.chat.id, "❌ Нельзя присоединиться к этой дуэли.")
                return
            stake = int(duel["stake"])
            if db.get_balance(message.from_user.id) < stake:
                bot.send_message(message.chat.id, "❌ Недостаточно баллов для участия в дуэли.")
                return
            # Списываем ставку с оппонента
            db.add_balance(message.from_user.id, -stake)
            db.set_duel_opponent(duel["duel_id"], message.from_user.id)

            game_type = duel["game_type"]
            creator_id = duel["creator_id"]
            payout = _duel_commission_payout(stake)

            if game_type == "dice":
                # Оба бросают кубики сразу
                user_roll = random.randint(1, 6)
                opp_roll = random.randint(1, 6)
                if user_roll > opp_roll:
                    winner = message.from_user.id
                elif user_roll < opp_roll:
                    winner = creator_id
                else:
                    winner = None

                if winner is None:
                    # Ничья: возвращаем ставки
                    db.add_balance(creator_id, stake)
                    db.add_balance(message.from_user.id, stake)
                    txt_creator = (
                        f"⚔ Дуэль (кубики) — ничья!\n\n"
                        f"Вы: {opp_roll}\nПротивник: {user_roll}\nСтавка возвращена."
                    )
                    txt_join = (
                        f"⚔ Дуэль (кубики) — ничья!\n\n"
                        f"Вы: {user_roll}\nПротивник: {opp_roll}\nСтавка возвращена."
                    )
                else:
                    db.add_balance(winner, payout)
                    lose_id = creator_id if winner == message.from_user.id else message.from_user.id
                    txt_creator = (
                        f"⚔ Дуэль (кубики) завершена!\n\n"
                        f"Вы: {opp_roll}\nПротивник: {user_roll}\n\n"
                        + ("🎉 Вы победили и получили {payout} баллов!" if winner == creator_id else "😢 Вы проиграли.")
                    )
                    txt_join = (
                        f"⚔ Дуэль (кубики) завершена!\n\n"
                        f"Вы: {user_roll}\nПротивник: {opp_roll}\n\n"
                        + ("🎉 Вы победили и получили {payout} баллов!" if winner == message.from_user.id else "😢 Вы проиграли.")
                    )

                db.finalize_duel_result(duel["duel_id"], winner_id=winner, creator_roll=opp_roll, opponent_roll=user_roll)
                try:
                    bot.send_message(creator_id, txt_creator)
                except Exception:
                    pass
                bot.send_message(message.chat.id, txt_join)
                return

            # RPS duel: отправляем обоим меню выбора
            try:
                bot.send_message(
                    creator_id,
                    "⚔ Дуэль КНБ началась!\nВыберите: камень, ножницы или бумага.",
                    reply_markup=duel_rps_kb(duel["duel_id"]),
                )
            except Exception:
                pass
            bot.send_message(
                message.chat.id,
                "⚔ Дуэль КНБ началась!\nВыберите: камень, ножницы или бумага.",
                reply_markup=duel_rps_kb(duel["duel_id"]),
            )
            return

        inviter = _parse_start_ref(message.text or "")
        inviter_rewarded = db.register_user_from_start(
            message.from_user.id,
            message.from_user.username,
            inviter,
            bonus_points=REFERRAL_BONUS_POINTS,
        )
        if inviter_rewarded:
            inviter_id = int(inviter_rewarded.get("inviter_id"))
            try:
                bot.send_message(
                    inviter_id,
                    f"🎉 Ваш друг перешёл по вашей ссылке!\n"
                    f"Вам начислено +{REFERRAL_BONUS_POINTS} баллов\n"
                    f"🎖 Уровень: {inviter_rewarded.get('new_title')}",
                )
            except Exception:
                pass

            if inviter_rewarded.get("leveled_up"):
                try:
                    bot.send_message(
                        inviter_id,
                        "🎉 Поздравляем!\n" f"Вы достигли уровня: {inviter_rewarded.get('new_title')}",
                    )
                except Exception:
                    pass
        reset_user_flow(message.from_user.id)
        reset_admin_flow(message.from_user.id)
        # После регистрации пользователя можно безопасно трекать активность по заданию канала
        try:
            _channel_on_activity(message.from_user.id, chat_id=message.chat.id, message_id=message.message_id)
        except Exception:
            pass
        if db.is_blocked(message.from_user.id):
            bot.send_message(message.chat.id, "Ваш аккаунт заблокирован.")
            return
        bot.send_message(
            message.chat.id,
            "👋 Добро пожаловать!\n\nВыполняйте задания и зарабатывайте реальные деньги 💰",
            reply_markup=main_menu_kb(),
        )

    @bot.message_handler(commands=["menu"])
    def handle_menu(message: Message) -> None:
        # Safety: allow users to restore the keyboard/menu anytime
        try:
            db.ensure_user(message.from_user.id, message.from_user.username, None)
        except Exception:
            pass
        _channel_on_activity(message.from_user.id, chat_id=message.chat.id, message_id=message.message_id)
        if db.is_blocked(message.from_user.id):
            bot.send_message(message.chat.id, "Ваш аккаунт заблокирован.")
            return
        bot.send_message(message.chat.id, "Главное меню:", reply_markup=main_menu_kb())

    @bot.message_handler(commands=["admin"])
    def handle_admin_cmd(message: Message) -> None:
        if not _is_admin(message.from_user.id, settings):
            return
        reset_admin_flow(message.from_user.id)
        bot.send_message(message.chat.id, "👑 АДМИН-ПАНЕЛЬ", reply_markup=admin_menu_kb())

    @bot.message_handler(commands=["check_channel"])
    def handle_check_channel_cmd(message: Message) -> None:
        if not _is_admin(message.from_user.id, settings):
            return
        if not settings.channel_chat_id:
            bot.send_message(message.chat.id, "CHANNEL_CHAT_ID не задан в .env")
            return
        try:
            chat = bot.get_chat(settings.channel_chat_id)
            title = getattr(chat, "title", None) or getattr(chat, "username", None) or "(без названия)"
            bot.send_message(
                message.chat.id,
                f"✅ CHANNEL_CHAT_ID = {settings.channel_chat_id}\nДоступ к чату есть: {title}",
            )
        except Exception as e:
            bot.send_message(
                message.chat.id,
                f"❌ Не могу открыть чат по CHANNEL_CHAT_ID = {settings.channel_chat_id}\nОшибка: {e}",
            )

    @bot.message_handler(func=lambda m: m.text == "📋 Задания")
    def handle_tasks(message: Message) -> None:
        if db.is_blocked(message.from_user.id):
            bot.send_message(message.chat.id, "Ваш аккаунт заблокирован.")
            return

        _channel_on_activity(message.from_user.id, chat_id=message.chat.id, message_id=message.message_id)

        sub_task = db.get_task_by_code("channel_subscribe")
        tt_task = db.get_task_by_code("tiktok_comment")
        if not sub_task or not tt_task:
            bot.send_message(message.chat.id, "Задания временно недоступны.")
            return

        sub_reward = _next_reward_for_task(message.from_user.id, sub_task)
        tt_reward = _next_reward_for_task(message.from_user.id, tt_task)

        bot.send_message(
            message.chat.id,
            "📋 Доступные задания:\n\nВыберите задание, чтобы увидеть условия и награду:",
            reply_markup=tasks_menu_kb(sub_reward=sub_reward, tiktok_reward=tt_reward),
        )

    @bot.message_handler(func=lambda m: m.text == "💸 Вывод")
    def handle_withdraw(message: Message) -> None:
        if db.is_blocked(message.from_user.id):
            bot.send_message(message.chat.id, "Ваш аккаунт заблокирован.")
            return
        _channel_on_activity(message.from_user.id, chat_id=message.chat.id, message_id=message.message_id)
        _send_withdraw_menu(message.chat.id, message.from_user.id)

    @bot.message_handler(func=lambda m: m.text == "👥 Пригласить друга")
    def handle_invite(message: Message) -> None:
        if db.is_blocked(message.from_user.id):
            bot.send_message(message.chat.id, "Ваш аккаунт заблокирован.")
            return
        _channel_on_activity(message.from_user.id, chat_id=message.chat.id, message_id=message.message_id)
        if not settings.bot_username:
            bot.send_message(message.chat.id, "Укажи BOT_USERNAME в .env")
            return
        link = f"https://t.me/{settings.bot_username}?start={message.from_user.id}"
        bot.send_message(
            message.chat.id,
            "👥 Пригласить друга\n\n"
            f"Приглашайте друзей и получайте +{REFERRAL_BONUS_POINTS} баллов за каждого!\n\n"
            "Ваша реферальная ссылка:\n\n"
            f"{link}",
            reply_markup=main_menu_kb(),
        )

    @bot.message_handler(func=lambda m: m.text == "🎮 Мини игры")
    def handle_minigames(message: Message) -> None:
        if db.is_blocked(message.from_user.id):
            bot.send_message(message.chat.id, "Ваш аккаунт заблокирован.")
            return
        _channel_on_activity(message.from_user.id, chat_id=message.chat.id, message_id=message.message_id)
        bot.send_message(
            message.chat.id,
            "Выберите игру:",
            reply_markup=minigames_menu_kb(),
        )

    @bot.message_handler(func=lambda m: m.text == "💼 Профиль")
    def handle_profile(message: Message) -> None:
        _channel_on_activity(message.from_user.id, chat_id=message.chat.id, message_id=message.message_id)
        _send_profile(message.chat.id, message.from_user.id)

    @bot.message_handler(func=lambda m: m.text == "✨ Фарм баллов")
    def handle_farm_points(message: Message) -> None:
        uid = message.from_user.id
        if db.is_blocked(uid):
            bot.send_message(message.chat.id, "Ваш аккаунт заблокирован.")
            return
        _channel_on_activity(uid, chat_id=message.chat.id, message_id=message.message_id)
        _farm_send_or_edit(None, message.chat.id, None, uid)

    @bot.message_handler(func=lambda m: m.text == "🛒 Магазин")
    def handle_shop(message: Message) -> None:
        uid = message.from_user.id
        if db.is_blocked(uid):
            bot.send_message(message.chat.id, "Ваш аккаунт заблокирован.")
            return
        _channel_on_activity(uid, chat_id=message.chat.id, message_id=message.message_id)
        bot.send_message(message.chat.id, _shop_main_text(), reply_markup=shop_main_kb())

    @bot.message_handler(func=lambda m: session(m.from_user.id).shop_expect_custom_title)
    def handle_shop_custom_title_input(message: Message) -> None:
        uid = message.from_user.id
        s = session(uid)
        if db.is_blocked(uid):
            bot.send_message(message.chat.id, "Ваш аккаунт заблокирован.")
            s.shop_expect_custom_title = False
            s.shop_custom_title_pending = None
            return

        txt = (message.text or "").strip()
        if not txt:
            bot.send_message(message.chat.id, "Введите текст титула (до 20 символов).")
            return
        if len(txt) > 20:
            bot.send_message(message.chat.id, "Слишком длинно. Максимум 20 символов.")
            return

        lowered = txt.lower()
        banned = ("http", "t.me", "www.", ".ru", ".com", "bit.ly")
        if any(b in lowered for b in banned):
            bot.send_message(message.chat.id, "Запрещены ссылки и реклама. Введите другой титул.")
            return

        s.shop_custom_title_pending = txt
        s.shop_expect_custom_title = False

        bot.send_message(
            message.chat.id,
            "✏️ СВОЙ ТИТУЛ\n\n"
            "Ваш титул:\n"
            f"\"{txt}\"\n\n"
            "Цена: 149 ₽\n\n"
            "Подтвердить?",
            reply_markup=shop_confirm_kb(buy_cb="shop:title:custom:buy", cancel_cb="shop:title"),
        )

    @bot.message_handler(func=lambda m: m.text == "🚀 Бусты")
    def handle_boosts(message: Message) -> None:
        uid = message.from_user.id
        if db.is_blocked(uid):
            bot.send_message(message.chat.id, "Ваш аккаунт заблокирован.")
            return
        _channel_on_activity(uid, chat_id=message.chat.id, message_id=message.message_id)

        luck = db.get_mines_luck_boosts(uid)
        insurance_next = db.get_mines_insurance_next(uid)
        insurance_blocked = db.get_mines_insurance_block(uid)

        bot.send_message(
            message.chat.id,
            "🚀 БУСТЫ\n\n"
            "⚡ Ускорение фарма: активируется на 24 часа\n"
            "🍀 Шанс +: применяется к следующей игре в 💣 Мины\n"
            "🛡 Страховка: включается на следующую игру в 💣 Мины (ставка от 500)\n\n"
            f"Доступно 🍀: {luck}",
            reply_markup=boosts_kb(luck_available=luck, insurance_next=insurance_next, insurance_blocked=insurance_blocked),
        )

    @bot.message_handler(commands=["profile", "level"])
    def handle_profile_cmd(message: Message) -> None:
        handle_profile(message)

    @bot.message_handler(commands=["cancel"])
    def handle_cancel_cmd(message: Message) -> None:
        reset_user_flow(message.from_user.id)
        reset_admin_flow(message.from_user.id)
        bot.send_message(message.chat.id, "Ок. Главное меню:", reply_markup=main_menu_kb())

    @bot.message_handler(func=lambda m: m.text == "🛠 Админка")
    def handle_admin_button(message: Message) -> None:
        if not _is_admin(message.from_user.id, settings):
            bot.send_message(message.chat.id, "⛔ Доступно только админу.")
            return
        reset_admin_flow(message.from_user.id)
        bot.send_message(message.chat.id, "👑 АДМИН-ПАНЕЛЬ", reply_markup=admin_menu_kb())

    @bot.message_handler(commands=["top", "leaderboard"])
    def handle_leaderboard_cmd(message: Message) -> None:
        leaders = db.get_leaderboard(limit=10)
        if not leaders:
            bot.send_message(message.chat.id, "Пока нет данных.")
            return
        lines = ["🏆 Топ по уровню:\n"]
        for u in leaders:
            uname = ("@" + u["username"]) if u.get("username") else f"ID {u['user_id']}"
            lines.append(f"{u['pos']}. {uname} — lvl {u['level']} ({db.get_level_title(u['level'])})")
        bot.send_message(message.chat.id, "\n".join(lines))

    @bot.message_handler(commands=["achievements"])
    def handle_achievements_cmd(message: Message) -> None:
        data = db.get_user_achievements(message.from_user.id)
        unlocked = data.get("unlocked", [])
        total = int(data.get("total", 0))
        lines = [f"🏆 Достижения: {len(unlocked)} из {total}\n"]
        if not unlocked:
            lines.append("Пока нет достижений. Выполняйте задания и играйте!")
            bot.send_message(message.chat.id, "\n".join(lines))
            return
        for a in unlocked[:20]:
            lines.append(f"{a['icon']} {a['title']} — {a['description']}")
        bot.send_message(message.chat.id, "\n".join(lines))

    @bot.message_handler(content_types=["dice"])
    def handle_user_dice(message: Message) -> None:
        uid = message.from_user.id
        s = session(uid)

        # Обрабатываем только если у пользователя активна игра в кости
        if not s.dice_active or s.dice_bet is None or s.dice_bot_value is None:
            return

        # Блокированных можно просто игнорировать в этой игре
        if db.is_blocked(uid):
            s.dice_active = False
            s.dice_bet = None
            s.dice_bot_value = None
            return

        user_val = message.dice.value if message.dice else 0
        bot_val = int(s.dice_bot_value or 0)
        bet = int(s.dice_bet or 0)

        # Делаем небольшую паузу, чтобы анимация кубика докрутилась
        try:
            bot.send_message(uid, "⏳ Кости крутятся...")
        except Exception:
            pass

        time.sleep(3)

        now_ts = int(time.time())
        vip_active = db.is_vip_active(uid, now_ts=now_ts)

        if user_val > bot_val:
            mult = 1.9
            if vip_active:
                mult = 1.95
            win_amount = int(bet * mult)
            db.add_balance(uid, win_amount)
            result_text = (
                f"🎲 Ты бросил: {user_val}\n"
                f"🤖 Бот бросил: {bot_val}\n\n"
                f"🎉 Победа! Ты выиграл {win_amount} баллов."
            )
        elif user_val < bot_val:
            result_text = (
                f"🎲 Ты бросил: {user_val}\n"
                f"🤖 Бот бросил: {bot_val}\n\n"
                f"😢 Ты проиграл ставку {bet} баллов."
            )
        else:
            db.add_balance(uid, bet)
            result_text = (
                f"🎲 Ты бросил: {user_val}\n"
                f"🤖 Бот бросил: {bot_val}\n\n"
                "🤝 Ничья! Ставка возвращена."
            )

        # Обновляем лимит игр в час
        win_meta = db.get_dice_window(uid) or {"hour_ts": 0, "games_in_hour": 0}
        hour_start = (now_ts // 3600) * 3600
        if int(win_meta.get("hour_ts") or 0) != hour_start:
            games_in_hour = 0
        else:
            games_in_hour = int(win_meta.get("games_in_hour") or 0)
        games_in_hour += 1
        db.update_dice_window(uid, hour_ts=hour_start, games_in_hour=games_in_hour)

        # Сбрасываем состояние игры
        s.dice_active = False
        s.dice_bet = None
        s.dice_bot_value = None

        text, km = _build_dice_screen()
        bot.send_message(
            message.chat.id,
            result_text + "\n\n" + text,
            reply_markup=km,
        )

    @bot.message_handler(func=lambda m: m.text == "❓ Поддержка")
    def handle_support(message: Message) -> None:
        _channel_on_activity(message.from_user.id, chat_id=message.chat.id, message_id=message.message_id)
        bot.send_message(message.chat.id, "Поддержка:", reply_markup=support_kb(settings.admin_id))

    @bot.message_handler(func=lambda m: _is_admin(m.from_user.id, settings) and m.text == "📸 Проверка заданий")
    def admin_review_tasks(message: Message) -> None:
        item = db.get_pending_submission()
        if not item:
            bot.send_message(message.chat.id, "Нет заданий на проверку.")
            return
        bot.send_photo(
            message.chat.id,
            photo=item["photo_file_id"],
            caption=(
                f"👤 @{item['username'] or 'без_ника'} (ID {item['user_id']})\n"
                f"🎯 {item['task_title']}\n"
                f"💰 {item['reward_points']} баллов\n\n"
                f"🆔 Submission: {item['submission_id']}"
            ),
            reply_markup=admin_review_submission_kb(item["submission_id"]),
        )

    @bot.message_handler(func=lambda m: _is_admin(m.from_user.id, settings) and m.text == "💸 Выводы")
    def admin_review_withdraw(message: Message) -> None:
        item = db.get_pending_withdrawal()
        if not item:
            bot.send_message(message.chat.id, "Нет заявок на вывод.")
            return
        bot.send_message(
            message.chat.id,
            (
                f"👤 @{item['username'] or 'без_ника'} (ID {item['user_id']})\n"
                f"💰 {item['amount_rub']}₽\n"
                f"🏦 {item['bank']}\n"
                f"📱 {item['requisites']}\n\n"
                f"🆔 Withdrawal: {item['withdrawal_id']}"
            ),
            reply_markup=admin_review_withdraw_kb(item["withdrawal_id"]),
        )

    @bot.message_handler(func=lambda m: _is_admin(m.from_user.id, settings) and m.text == "👥 Пользователи")
    def admin_users(message: Message) -> None:
        s = session(message.from_user.id)
        reset_admin_flow(message.from_user.id)
        s.admin_expect_user_lookup = True
        bot.send_message(message.chat.id, "Введи ID пользователя для поиска:")

    @bot.message_handler(func=lambda m: _is_admin(m.from_user.id, settings) and m.text == "📊 Статистика")
    def admin_stats(message: Message) -> None:
        s = db.list_users_count()
        bot.send_message(
            message.chat.id,
            f"Всего пользователей: {s['total']}\nАктивных: {s['active']}\nВыплачено (заявок paid): {s['paid']}",
        )

    @bot.message_handler(func=lambda m: _is_admin(m.from_user.id, settings) and m.text == "⬅ Выйти из админки")
    def admin_exit_panel(message: Message) -> None:
        reset_admin_flow(message.from_user.id)
        bot.send_message(message.chat.id, "Главное меню:", reply_markup=main_menu_kb())

    @bot.message_handler(func=lambda m: _is_admin(m.from_user.id, settings) and m.text == "➕ Добавить задание")
    def admin_add_task(message: Message) -> None:
        reset_admin_flow(message.from_user.id)
        s = session(message.from_user.id)
        s.admin_add_task_step = "type"
        bot.send_message(message.chat.id, "Выбери тип задания:", reply_markup=admin_add_task_type_kb())

    @bot.message_handler(content_types=["photo"])
    def handle_photo(message: Message) -> None:
        _channel_on_activity(message.from_user.id, chat_id=message.chat.id, message_id=message.message_id)
        s = session(message.from_user.id)
        if not s.awaiting_proof_task_id:
            return
        if db.is_blocked(message.from_user.id):
            bot.send_message(message.chat.id, "Ваш аккаунт заблокирован.")
            return

        task_id = s.awaiting_proof_task_id
        task_code = s.awaiting_proof_task_code or ""
        file_id = message.photo[-1].file_id
        submission_id = db.create_submission(message.from_user.id, task_id, file_id)
        s.awaiting_proof_task_id = None
        s.awaiting_proof_task_code = None

        if task_code == "tiktok_comment":
            db.update_user_task(message.from_user.id, task_id, status="pending")

        bot.send_message(
            message.chat.id,
            "🕒 Ваш скрин отправлен на проверку.\nПроверка займет до 24 часов.\nПосле успешной проверки баллы будут зачислены.",
            reply_markup=main_menu_kb(),
        )

        task = db.get_task(task_id)
        title = task.title if task else f"Task {task_id}"
        reward = _next_reward_for_task(message.from_user.id, task) if task else 0

        bot.send_photo(
            settings.admin_id,
            photo=file_id,
            caption=(
                f"👤 @{message.from_user.username or 'без_ника'} (ID {message.from_user.id})\n"
                f"🎯 {title}\n"
                f"💰 {reward} баллов\n\n"
                f"🆔 Submission: {submission_id}"
            ),
            reply_markup=admin_review_submission_kb(submission_id),
        )

    @bot.message_handler(func=lambda m: True, content_types=["text"])
    def handle_text_fallback(message: Message) -> None:
        # admin user lookup
        if _is_admin(message.from_user.id, settings) and session(message.from_user.id).admin_expect_user_lookup:
            if (message.text or "").strip().isdigit():
                uid = int(message.text.strip())
                u = db.find_user(uid)
                if not u:
                    bot.send_message(message.chat.id, "Пользователь не найден")
                else:
                    status = "Заблокирован" if u["blocked"] else "Активный"
                    bot.send_message(
                        message.chat.id,
                        f"ID: {u['user_id']}\n@{u['username'] or 'без_ника'}\nБаланс: {u['balance_points']}\nСтатус: {status}",
                    )
                session(message.from_user.id).admin_expect_user_lookup = False
                return

        # withdraw requisites
        s = session(message.from_user.id)
        if s.withdraw_amount_rub and s.withdraw_bank and not s.withdraw_requisites:
            s.withdraw_requisites = (message.text or "").strip()
            bot.send_message(
                message.chat.id,
                f"Подтверди заявку:\n\n💰 {s.withdraw_amount_rub}₽\n🏦 {s.withdraw_bank}\n📱 {s.withdraw_requisites}",
                reply_markup=confirm_withdraw_kb(),
            )
            return

        # admin add task wizard
        if _is_admin(message.from_user.id, settings):
            s = session(message.from_user.id)
            if s.admin_add_task_step == "title":
                s.admin_add_task_title = (message.text or "").strip()
                s.admin_add_task_step = "desc"
                bot.send_message(message.chat.id, "Введи текст задания:")
                return
            if s.admin_add_task_step == "desc":
                s.admin_add_task_desc = (message.text or "").strip()
                s.admin_add_task_step = "reward"
                bot.send_message(message.chat.id, "Введи награду (число баллов):")
                return
            if s.admin_add_task_step == "reward":
                raw = (message.text or "").strip()
                if not raw.isdigit():
                    bot.send_message(message.chat.id, "Нужно число. Введи награду (баллы):")
                    return
                s.admin_add_task_reward = int(raw)
                s.admin_add_task_step = "limits"
                bot.send_message(message.chat.id, "Ограничения (текст) или '-' если нет:")
                return
            if s.admin_add_task_step == "limits":
                s.admin_add_task_limits = (message.text or "").strip()
                if s.admin_add_task_code == "tiktok_comment":
                    s.admin_add_task_step = "comment_text"
                    bot.send_message(message.chat.id, "Текст комментария (или '-' если не нужен):")
                else:
                    # finalize
                    _finalize_add_task(message.chat.id, s)
                return
            if s.admin_add_task_step == "comment_text":
                s.admin_add_task_comment_text = (message.text or "").strip()
                _finalize_add_task(message.chat.id, s)
                return

    def _finalize_add_task(chat_id: int, s: Session) -> None:
        title = (s.admin_add_task_title or "").strip()
        desc = (s.admin_add_task_desc or "").strip()
        reward = int(s.admin_add_task_reward or 0)
        limits = (s.admin_add_task_limits or "").strip()
        code = (s.admin_add_task_code or "").strip()

        if limits and limits != "-":
            desc = f"{desc}\n\nОграничения: {limits}"

        comment_text = (s.admin_add_task_comment_text or "").strip()
        if comment_text == "-":
            comment_text = ""

        task_id = db.create_task(
            code=code,
            title=title,
            description=desc,
            reward_points=reward,
            comment_text=(comment_text if comment_text else None),
        )
        reset_admin_flow(settings.admin_id)
        bot.send_message(chat_id, f"✅ Задание добавлено. ID: {task_id}")

    @bot.callback_query_handler(func=lambda c: True)
    def on_callback(call: CallbackQuery) -> None:
        uid = call.from_user.id
        data = call.data or ""

        _channel_on_activity(uid, chat_id=call.message.chat.id, message_id=call.message.message_id)

        if data == "back":
            reset_user_flow(uid)
            reset_admin_flow(uid)
            bot.answer_callback_query(call.id)
            bot.send_message(call.message.chat.id, "Главное меню:", reply_markup=main_menu_kb())
            return

        if data == "noop":
            bot.answer_callback_query(call.id)
            return

        if data == "history":
            bot.answer_callback_query(call.id)
            bot.send_message(call.message.chat.id, "История пока недоступна.", reply_markup=back_inline_kb())
            return

        if data == "profile:withdraw":
            bot.answer_callback_query(call.id)
            _send_withdraw_menu(call.message.chat.id, uid)
            return

        if data == "profile:rating":
            bot.answer_callback_query(call.id)
            bot.edit_message_text(
                "🏆 РЕЙТИНГ ИГРОКОВ\n\nВыберите категорию:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=rating_main_kb(),
            )
            return

        if data == "rating:back":
            bot.answer_callback_query(call.id)
            _send_profile(call.message.chat.id, uid)
            return

        if data == "rating:level":
            bot.answer_callback_query(call.id)
            text, km = _format_level_leaderboard(uid)
            bot.edit_message_text(
                text,
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=km,
                parse_mode="HTML",
            )
            return

        if data == "rating:balance":
            bot.answer_callback_query(call.id)
            text, km = _format_balance_leaderboard(uid)
            bot.edit_message_text(
                text,
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=km,
                parse_mode="HTML",
            )
            return

        if data == "support:rules":
            bot.answer_callback_query(call.id)
            bot.send_message(
                call.message.chat.id,
                "Правила:\n1) Скрин должен быть читаемым.\n2) Обман = блокировка.",
                reply_markup=back_inline_kb(),
            )
            return

        if data == "invite:link":
            bot.answer_callback_query(call.id)
            bot.send_message(call.message.chat.id, "Используйте кнопку 👥 Пригласить друга")
            return

        if data == "minigame:duels":
            bot.answer_callback_query(call.id)
            if db.is_blocked(uid):
                bot.send_message(call.message.chat.id, "Ваш аккаунт заблокирован.")
                return
            bot.edit_message_text(
                _duels_menu_text(),
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=duels_main_kb(),
            )
            return

        if data == "duel:menu":
            bot.answer_callback_query(call.id)
            bot.edit_message_text(
                _duels_menu_text(),
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=duels_main_kb(),
            )
            return

        if data in ("duel:create", "duel:friend"):
            bot.answer_callback_query(call.id)
            s = session(uid)
            s.duel_stake = None
            s.duel_game_type = None
            bot.edit_message_text(
                "Выберите ставку для дуэли:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=duel_stake_kb(),
            )
            return

        if data == "duel:find":
            bot.answer_callback_query(call.id)
            bot.send_message(call.message.chat.id, "Поиск случайных дуэлей будет добавлен позже. Пока используйте режим 'Играть с другом'.")
            return

        if data.startswith("duel:stake:"):
            bot.answer_callback_query(call.id)
            s = session(uid)
            try:
                stake = int(data.split(":", 2)[2])
            except Exception:
                return
            if stake <= 0:
                return
            s.duel_stake = stake
            bot.edit_message_text(
                f"Ставка выбрана: {stake} баллов.\nТеперь выберите тип дуэли:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=duel_type_kb(),
            )
            return

        if data.startswith("duel:type:"):
            bot.answer_callback_query(call.id)
            s = session(uid)
            game_type = data.split(":", 2)[2]
            if game_type not in ("dice", "rps"):
                return
            if not s.duel_stake:
                bot.send_message(call.message.chat.id, "Сначала выберите ставку.")
                return
            stake = int(s.duel_stake)
            if db.get_balance(uid) < stake:
                bot.send_message(call.message.chat.id, "❌ Недостаточно баллов для создания дуэли.")
                return
            # списываем ставку с создателя и создаём запись дуэли
            db.add_balance(uid, -stake)
            duel = db.create_duel(uid, stake=stake, game_type=game_type)
            s.duel_game_type = game_type
            code = duel["code"]
            payload = f"duel_{code}"
            if settings.bot_username:
                link = f"https://t.me/{settings.bot_username}?start={payload}"
            else:
                link = f"/start {payload}"
            text = (
                "⚔ Дуэль создана!\n\n"
                f"Ставка: {stake} баллов\n"
                f"Тип: {'Кубики 🎲' if game_type == 'dice' else 'КНБ ✊✋✌'}\n\n"
                "Отправь эту ссылку другу, чтобы он присоединился к дуэли:\n"
                f"{link}"
            )
            bot.edit_message_text(
                text,
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
            )
            return

        if data.startswith("duel:rps:"):
            bot.answer_callback_query(call.id)
            parts = data.split(":", 3)
            if len(parts) < 4:
                return
            try:
                duel_id = int(parts[2])
            except Exception:
                return
            choice = parts[3]
            if choice not in ("rock", "paper", "scissors"):
                return
            duel = db.get_duel_by_id(duel_id)
            if not duel or duel["status"] != "active":
                bot.send_message(call.message.chat.id, "❌ Дуэль недоступна.")
                return
            if uid not in (duel["creator_id"], duel.get("opponent_id")):
                bot.send_message(call.message.chat.id, "❌ Эта дуэль не для вас.")
                return
            db.update_duel_rps_choice(duel_id, user_id=uid, choice=choice)
            duel = db.get_duel_by_id(duel_id) or duel
            c_choice = duel.get("creator_choice")
            o_choice = duel.get("opponent_choice")
            if not (c_choice and o_choice):
                bot.send_message(call.message.chat.id, "Вы выбрали ход. Ожидаем выбор соперника...")
                return

            # оба сделали выбор — определяем победителя
            stake = int(duel["stake"])
            payout = _duel_commission_payout(stake)
            def _beats(a: str, b: str) -> bool:
                return (a == "rock" and b == "scissors") or (a == "scissors" and b == "paper") or (a == "paper" and b == "rock")

            if c_choice == o_choice:
                # ничья
                db.add_balance(duel["creator_id"], stake)
                if duel.get("opponent_id"):
                    db.add_balance(duel["opponent_id"], stake)
                db.finalize_duel_result(duel_id, winner_id=None)
                txt = "⚔ Дуэль КНБ — ничья!\nСтавка возвращена обоим игрокам."
                try:
                    bot.send_message(
                        duel["creator_id"],
                        txt + "\n\n♻️ Хотите сыграть ещё раз с этим другом?",
                        reply_markup=duel_rematch_offer_kb(duel_id),
                    )
                except Exception:
                    pass
                if duel.get("opponent_id"):
                    bot.send_message(
                        duel["opponent_id"],
                        txt + "\n\n♻️ Хотите сыграть ещё раз с этим другом?",
                        reply_markup=duel_rematch_offer_kb(duel_id),
                    )
                return

            if _beats(c_choice, o_choice):
                winner = duel["creator_id"]
                loser = duel.get("opponent_id")
            else:
                winner = duel.get("opponent_id")
                loser = duel["creator_id"]

            if winner is not None:
                db.add_balance(winner, payout)
            db.finalize_duel_result(duel_id, winner_id=winner)

            choice_map = {"rock": "✊ Камень", "paper": "✋ Бумага", "scissors": "✌ Ножницы"}
            c_txt = choice_map.get(c_choice, c_choice)
            o_txt = choice_map.get(o_choice, o_choice)

            txt_creator = (
                "⚔ Дуэль КНБ завершена!\n\n"
                f"Вы: {c_txt}\nПротивник: {o_txt}\n\n"
                + (f"🎉 Вы победили и получили {payout} баллов!" if winner == duel["creator_id"] else "😢 Вы проиграли.")
            )
            txt_opponent = (
                "⚔ Дуэль КНБ завершена!\n\n"
                f"Вы: {o_txt}\nПротивник: {c_txt}\n\n"
                + (f"🎉 Вы победили и получили {payout} баллов!" if winner == duel.get("opponent_id") else "😢 Вы проиграли.")
            )
            try:
                bot.send_message(
                    duel["creator_id"],
                    txt_creator + "\n\n♻️ Хотите сыграть ещё раз с этим другом?",
                    reply_markup=duel_rematch_offer_kb(duel_id),
                )
            except Exception:
                pass
            if duel.get("opponent_id"):
                bot.send_message(
                    duel["opponent_id"],
                    txt_opponent + "\n\n♻️ Хотите сыграть ещё раз с этим другом?",
                    reply_markup=duel_rematch_offer_kb(duel_id),
                )
            return

        if data.startswith("duel:rematch_offer:"):
            bot.answer_callback_query(call.id)
            try:
                base_duel_id = int(data.split(":", 2)[2])
            except Exception:
                return
            duel = db.get_duel_by_id(base_duel_id)
            if not duel:
                bot.send_message(call.message.chat.id, "❌ Дуэль не найдена.")
                return
            if duel.get("opponent_id") is None:
                bot.send_message(call.message.chat.id, "❌ Нельзя предложить реванш без соперника.")
                return
            if uid not in (duel["creator_id"], duel["opponent_id"]):
                bot.send_message(call.message.chat.id, "❌ Эта дуэль не ваша.")
                return

            # определяем друга
            other_id = duel["opponent_id"] if uid == duel["creator_id"] else duel["creator_id"]

            s_initiator = session(uid)
            s_friend = session(other_id)
            s_initiator.rematch_with_user = other_id
            s_initiator.rematch_base_duel_id = base_duel_id
            s_initiator.rematch_pending_stake = None
            s_initiator.rematch_role = "initiator"

            s_friend.rematch_with_user = uid
            s_friend.rematch_base_duel_id = base_duel_id
            s_friend.rematch_pending_stake = None
            s_friend.rematch_role = "opponent"

            # инициатору: ждём ответа друга
            bot.edit_message_text(
                "Запрос на реванш отправлен другу. Ждём его ответа.",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=back_inline_kb(),
            )

            # другу: предложение сыграть снова
            try:
                bot.send_message(
                    other_id,
                    "Ваш друг предлагает сыграть ещё раз в КНБ.",
                    reply_markup=duel_rematch_answer_kb(base_duel_id),
                )
            except Exception:
                pass
            return

        if data.startswith("duel:rematch_accept:"):
            bot.answer_callback_query(call.id)
            try:
                base_duel_id = int(data.split(":", 2)[2])
            except Exception:
                return
            duel = db.get_duel_by_id(base_duel_id)
            if not duel or duel.get("opponent_id") is None:
                bot.send_message(call.message.chat.id, "❌ Дуэль не найдена.")
                return
            s = session(uid)
            if s.rematch_with_user is None or s.rematch_base_duel_id != base_duel_id:
                bot.send_message(call.message.chat.id, "❌ Реванш уже недоступен.")
                return

            friend_id = s.rematch_with_user

            # другу (инициатору) сообщаем, что вы согласились, и просим выбрать ставку
            try:
                bot.send_message(
                    friend_id,
                    "Друг согласился на реванш! Выберите ставку.",
                    reply_markup=duel_rematch_stake_kb(base_duel_id),
                )
            except Exception:
                pass

            bot.edit_message_text(
                "Вы согласились на реванш. Друг выбирает ставку...",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
            )
            return

        if data.startswith("duel:rematch_decline:"):
            bot.answer_callback_query(call.id)
            try:
                base_duel_id = int(data.split(":", 2)[2])
            except Exception:
                return
            s = session(uid)
            friend_id = s.rematch_with_user
            # очищаем состояние у обоих, если есть
            if friend_id is not None:
                s_friend = session(friend_id)
                s_friend.rematch_with_user = None
                s_friend.rematch_base_duel_id = None
                s_friend.rematch_pending_stake = None
                s_friend.rematch_role = None

            s.rematch_with_user = None
            s.rematch_base_duel_id = None
            s.rematch_pending_stake = None
            s.rematch_role = None

            if friend_id is not None:
                try:
                    bot.send_message(friend_id, "Друг отказался от реванша.")
                except Exception:
                    pass
            bot.edit_message_text(
                "Вы отказались от реванша.",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
            )
            return

        if data.startswith("duel:rematch_stake:"):
            bot.answer_callback_query(call.id)
            parts = data.split(":", 3)
            if len(parts) < 4:
                return
            try:
                base_duel_id = int(parts[2])
                amount = int(parts[3])
            except Exception:
                return
            if amount not in (200, 500, 1000):
                bot.send_message(call.message.chat.id, "❌ Неверная ставка.")
                return
            s = session(uid)
            if s.rematch_with_user is None or s.rematch_base_duel_id != base_duel_id:
                bot.send_message(call.message.chat.id, "❌ Реванш уже недоступен.")
                return
            friend_id = s.rematch_with_user
            s_friend = session(friend_id)

            # запоминаем выбранную ставку
            s.rematch_pending_stake = amount
            s_friend.rematch_pending_stake = amount

            if s.rematch_role == "initiator":
                # первый игрок выбрал ставку -> у него текст ожидания, у друга выбор согласия/изменения
                bot.edit_message_text(
                    f"Ставка выбрана: {amount} баллов. Ждём решение друга.",
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                )
                try:
                    bot.send_message(
                        friend_id,
                        f"Ваш друг поставил ставку {amount} баллов.",
                        reply_markup=duel_rematch_opponent_choice_kb(base_duel_id),
                    )
                except Exception:
                    pass
            else:
                # друг изменяет ставку
                bot.edit_message_text(
                    f"Вы изменили ставку на {amount} баллов. Нажмите 'Согласен', чтобы начать игру.",
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    reply_markup=duel_rematch_opponent_choice_kb(base_duel_id),
                )
                try:
                    bot.send_message(
                        friend_id,
                        f"Вашему другу не понравилась ставка, он изменил её. Новая ставка: {amount} баллов.",
                    )
                except Exception:
                    pass
            return

        if data.startswith("duel:rematch_change:"):
            bot.answer_callback_query(call.id)
            try:
                base_duel_id = int(data.split(":", 2)[2])
            except Exception:
                return
            # другу показываем выбор новой ставки
            bot.edit_message_text(
                "Выберите новую ставку для реванша:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=duel_rematch_stake_kb(base_duel_id),
            )
            return

        if data.startswith("duel:rematch_confirm:"):
            bot.answer_callback_query(call.id)
            try:
                base_duel_id = int(data.split(":", 2)[2])
            except Exception:
                return
            s = session(uid)
            friend_id = s.rematch_with_user
            if friend_id is None or s.rematch_base_duel_id != base_duel_id or not s.rematch_pending_stake:
                bot.send_message(call.message.chat.id, "❌ Реванш уже недоступен.")
                return
            stake = int(s.rematch_pending_stake)
            other_id = friend_id

            # проверяем баланс обоих
            if db.get_balance(uid) < stake or db.get_balance(other_id) < stake:
                bot.send_message(call.message.chat.id, "❌ У одного из игроков недостаточно баллов для этой ставки.")
                return

            # списываем ставки и создаём новую дуэль КНБ сразу с двумя участниками
            db.add_balance(uid, -stake)
            db.add_balance(other_id, -stake)
            new_duel = db.create_duel(uid, stake=stake, game_type="rps")
            db.set_duel_opponent(new_duel["duel_id"], other_id)

            # чистим состояние реванша
            s.rematch_with_user = None
            s.rematch_base_duel_id = None
            s.rematch_pending_stake = None
            s.rematch_role = None
            s_friend = session(other_id)
            s_friend.rematch_with_user = None
            s_friend.rematch_base_duel_id = None
            s_friend.rematch_pending_stake = None
            s_friend.rematch_role = None

            # старт новой дуэли КНБ для обоих
            try:
                bot.send_message(
                    uid,
                    f"⚔ Реванш КНБ! Ставка {stake} баллов. Выберите ход:",
                    reply_markup=duel_rps_kb(new_duel["duel_id"]),
                )
            except Exception:
                pass
            try:
                bot.send_message(
                    other_id,
                    f"⚔ Реванш КНБ! Ставка {stake} баллов. Выберите ход:",
                    reply_markup=duel_rps_kb(new_duel["duel_id"]),
                )
            except Exception:
                pass
            return

        if data.startswith("duel:rematch_stop:"):
            bot.answer_callback_query(call.id)
            try:
                base_duel_id = int(data.split(":", 2)[2])
            except Exception:
                return
            s = session(uid)
            friend_id = s.rematch_with_user
            s.rematch_with_user = None
            s.rematch_base_duel_id = None
            s.rematch_pending_stake = None
            s.rematch_role = None
            if friend_id is not None:
                s_friend = session(friend_id)
                s_friend.rematch_with_user = None
                s_friend.rematch_base_duel_id = None
                s_friend.rematch_pending_stake = None
                s_friend.rematch_role = None
                try:
                    bot.send_message(friend_id, "Друг прекратил попытку реванша.")
                except Exception:
                    pass
            bot.edit_message_text(
                "Вы прекратили попытку реванша.",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
            )
            return

        if data == "minigame:wheel":
            bot.answer_callback_query(call.id)
            if db.is_blocked(uid):
                bot.send_message(call.message.chat.id, "Ваш аккаунт заблокирован.")
                return
            text, km = _build_wheel_screen(uid)
            bot.edit_message_text(
                text,
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=km,
            )
            return

        if data.startswith("wheel:bet:"):
            bot.answer_callback_query(call.id)
            if db.is_blocked(uid):
                bot.send_message(call.message.chat.id, "Ваш аккаунт заблокирован.")
                return
            try:
                bet = int(data.split(":", 2)[2])
            except Exception:
                return
            if bet not in WHEEL_BETS:
                return
            now_ts = int(time.time())
            hour_start = (now_ts // 3600) * 3600
            win_meta = db.get_wheel_window(uid) or {"hour_ts": 0, "games_in_hour": 0}
            if int(win_meta.get("hour_ts") or 0) != hour_start:
                games_in_hour = 0
            else:
                games_in_hour = int(win_meta.get("games_in_hour") or 0)
            if games_in_hour >= WHEEL_HOURLY_LIMIT:
                text, km = _build_wheel_screen(uid)
                bot.send_message(call.message.chat.id, "❌ Лимит игр на этот час исчерпан.\n\n" + text, reply_markup=km)
                return

            if db.get_balance(uid) < bet:
                bot.answer_callback_query(call.id, "❌ Недостаточно баллов")
                return

            s = session(uid)
            s.wheel_active = True
            s.wheel_bet = bet

            rewards = WHEEL_REWARDS.get(bet, {})

            text = (
                "🎡 <b>Колесо фортуны</b>\n\n"
                f"💰 <b>Ставка {bet} баллов принята</b>\n\n"
                "🎁 <b>Награды за бросок 🎲</b>\n"
            )

            for dice_value, (desc, _) in rewards.items():
                text += f"🎲 {dice_value} — {desc}\n"

            text += "\n⬇ Нажмите кнопку ниже, чтобы кинуть кубик"

            kb = InlineKeyboardMarkup()
            kb.add(InlineKeyboardButton("🎲 Кинуть кубик", callback_data="wheel:roll"))
            kb.add(InlineKeyboardButton("⬅ Назад", callback_data="minigame:wheel"))

            bot.edit_message_text(
                text,
                call.message.chat.id,
                call.message.message_id,
                reply_markup=kb,
                parse_mode="HTML",
            )
            return

        if data == "wheel:roll":
            bot.answer_callback_query(call.id)
            if db.is_blocked(uid):
                bot.send_message(call.message.chat.id, "Ваш аккаунт заблокирован.")
                return

            s = session(uid)
            if not s.wheel_active or not s.wheel_bet:
                bot.answer_callback_query(call.id, "❌ Ставка не выбрана")
                return

            bet = int(s.wheel_bet)
            # сбрасываем состояние, чтобы не было повторных бросков
            s.wheel_active = False
            s.wheel_bet = None

            now_ts = int(time.time())
            hour_start = (now_ts // 3600) * 3600
            win_meta = db.get_wheel_window(uid) or {"hour_ts": 0, "games_in_hour": 0}
            if int(win_meta.get("hour_ts") or 0) != hour_start:
                games_in_hour = 0
            else:
                games_in_hour = int(win_meta.get("games_in_hour") or 0)
            if games_in_hour >= WHEEL_HOURLY_LIMIT:
                text, km = _build_wheel_screen(uid)
                bot.send_message(call.message.chat.id, "❌ Лимит игр на этот час исчерпан.\n\n" + text, reply_markup=km)
                return

            if db.get_balance(uid) < bet:
                bot.answer_callback_query(call.id, "❌ Недостаточно баллов")
                return

            # списываем ставку
            db.add_balance(uid, -bet)

            # обновляем окно по колесо-играм
            games_in_hour += 1
            db.update_wheel_window(uid, hour_ts=hour_start, games_in_hour=games_in_hour)

            # бросаем кубик через Telegram 🎲
            dice_msg = bot.send_dice(call.message.chat.id, emoji="🎲")
            value = dice_msg.dice.value if dice_msg.dice else 0

            reward_desc, reward = WHEEL_REWARDS.get(bet, {}).get(value, ("❌ Ничего", None))

            points_won = 0
            if reward:
                if "points" in reward:
                    points_won = int(reward["points"]) or 0
                    db.add_balance(uid, points_won)
                elif "farm" in reward:
                    mult, minutes = reward["farm"]
                    db.grant_or_refresh_farm_booster(
                        uid,
                        now_ts=now_ts,
                        duration_seconds=int(minutes) * 60,
                        multiplier=int(mult),
                    )

            # обновляем статистику колеса (еженедельно + за всё время)
            db.update_wheel_stats(uid, now_ts=now_ts, add_roll=1, points_won=points_won)

            result_text = f"🎲 Выпало: <b>{value}</b>\n{reward_desc}"

            bot.send_message(
                call.message.chat.id,
                result_text,
                parse_mode="HTML",
            )
            return

        if data == "wheel:top":
            bot.answer_callback_query(call.id)
            # по умолчанию показываем топ по выигранным баллам (неделя)
            top = db.get_wheel_top_weekly_total(limit=10)
            lines = ["🏆 ТОП колеса — по выигранным баллам (неделя):\n"]
            if not top:
                lines.append("Пока пусто. Крути колесо и попади в топ!")
            else:
                for row in top:
                    uname = ("@" + row.get("username")) if row.get("username") else f"ID {row['user_id']}"
                    lines.append(f"{row['pos']}. {uname} — {row['value']} баллов")
            from .keyboards import wheel_top_kb
            bot.edit_message_text(
                "\n".join(lines),
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=wheel_top_kb(),
            )
            return

        if data.startswith("wheel:top:"):
            bot.answer_callback_query(call.id)
            kind = data.split(":", 2)[2]
            if kind == "total":
                top = db.get_wheel_top_weekly_total(limit=10)
                title = "🏆 ТОП колеса — по выигранным баллам (неделя):\n"
            elif kind == "rolls":
                top = db.get_wheel_top_weekly_rolls(limit=10)
                title = "🎲 ТОП колеса — по числу спинов (неделя):\n"
            else:
                top = db.get_wheel_top_weekly_best(limit=10)
                title = "💎 ТОП колеса — крупнейший выигрыш (неделя):\n"
            lines = [title]
            if not top:
                lines.append("Пока пусто. Крути колесо и попади в топ!")
            else:
                for row in top:
                    uname = ("@" + row.get("username")) if row.get("username") else f"ID {row['user_id']}"
                    value = int(row.get("value") or 0)
                    suffix = " баллов" if kind in ("total", "best") else " спинов"
                    lines.append(f"{row['pos']}. {uname} — {value}{suffix}")
            from .keyboards import wheel_top_kb
            bot.edit_message_text(
                "\n".join(lines),
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=wheel_top_kb(),
            )
            return

        if data == "minigame:dice":
            bot.answer_callback_query(call.id)
            if db.is_blocked(uid):
                bot.send_message(call.message.chat.id, "Ваш аккаунт заблокирован.")
                return
            text, km = _build_dice_screen()
            bot.edit_message_text(
                text,
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=km,
            )
            return

        if data.startswith("dice:bet:"):
            bot.answer_callback_query(call.id)
            if db.is_blocked(uid):
                bot.send_message(call.message.chat.id, "Ваш аккаунт заблокирован.")
                return
            try:
                bet = int(data.split(":", 2)[2])
            except Exception:
                return
            if bet not in DICE_BETS:
                bot.send_message(call.message.chat.id, "❌ Неверная ставка")
                return
            s = session(uid)
            if s.dice_active:
                bot.send_message(call.message.chat.id, "🎲 У вас уже идёт игра в кости. Сначала докиньте кубик.")
                return
            balance = db.get_balance(uid)
            if balance < bet:
                bot.send_message(call.message.chat.id, "❌ Недостаточно баллов для ставки")
                return

            now_ts = int(time.time())
            win = db.get_dice_window(uid) or {"hour_ts": 0, "games_in_hour": 0}
            hour_start = (now_ts // 3600) * 3600
            if int(win.get("hour_ts") or 0) != hour_start:
                games_in_hour = 0
            else:
                games_in_hour = int(win.get("games_in_hour") or 0)
            if games_in_hour >= DICE_MAX_GAMES_PER_HOUR:
                bot.send_message(call.message.chat.id, "⏳ Лимит 20 игр в час. Попробуйте позже.")
                return

            # списываем ставку и запускаем анимированную дуэль в кости
            db.add_balance(uid, -bet)

            # бот кидает свой кубик первым
            dice_msg = bot.send_dice(call.message.chat.id, emoji="🎲")
            bot_value = dice_msg.dice.value if dice_msg.dice else None

            s.dice_active = True
            s.dice_bet = bet
            s.dice_bot_value = int(bot_value or 0)

            bot.send_message(call.message.chat.id, "Твой ход! Кинь 🎲 в чат.")
            return

        if data.startswith("shop:"):
            bot.answer_callback_query(call.id)
            if db.is_blocked(uid):
                bot.send_message(call.message.chat.id, "Ваш аккаунт заблокирован.")
                return

            s = session(uid)
            chat_id = call.message.chat.id
            message_id = call.message.message_id
            now_ts = int(time.time())

            if data == "shop:home":
                bot.edit_message_text(_shop_main_text(), chat_id=chat_id, message_id=message_id, reply_markup=shop_main_kb())
                return

            if data == "shop:exit":
                reset_user_flow(uid)
                reset_admin_flow(uid)
                bot.send_message(chat_id, "Главное меню:", reply_markup=main_menu_kb())
                return

            if data == "shop:profile":
                _send_profile(chat_id, uid)
                return

            # --- VIP ---

            if data == "shop:vip":
                s.shop_vip_plan = None
                bot.edit_message_text(_shop_vip_text(), chat_id=chat_id, message_id=message_id, reply_markup=shop_vip_kb())
                return

            if data.startswith("shop:vip:plan:"):
                plan = data.split(":")[-1]
                if plan not in ("7", "30", "forever"):
                    bot.send_message(chat_id, "❌ Неизвестный пакет")
                    return
                s.shop_vip_plan = plan
                vip_until = db.get_vip_until(uid)
                if vip_until > now_ts:
                    bot.edit_message_text(
                        "⚠ VIP уже активен\n\n"
                        "Ваш VIP действует до:\n"
                        f"{_fmt_date_ddmmyyyy(vip_until)}\n\n"
                        "Вы можете продлить VIP,\n"
                        "сроки суммируются.",
                        chat_id=chat_id,
                        message_id=message_id,
                        reply_markup=shop_vip_extend_kb(),
                    )
                    return

                cost_rub = _vip_cost_rub(plan)
                bot.edit_message_text(
                    ("💎 VIP на 7 дней" if plan == "7" else "💎 VIP на 30 дней" if plan == "30" else "💎 VIP навсегда")
                    + "\n\n"
                    + f"Цена: {cost_rub} ₽\n\n"
                    + "Вы получите:\n"
                    + "• x2 фарм баллов\n"
                    + "• +20% к заданиям\n"
                    + "• +5% к играм\n"
                    + "• VIP-статус в профиле\n\n"
                    + "Подтвердить покупку?",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=shop_confirm_kb(buy_cb="shop:vip:buy", cancel_cb="shop:vip"),
                )
                return

            if data == "shop:vip:extend":
                plan = s.shop_vip_plan or ""
                if plan not in ("7", "30", "forever"):
                    bot.send_message(chat_id, "❌ Сначала выберите пакет VIP")
                    return
                cost_rub = _vip_cost_rub(plan)
                bot.edit_message_text(
                    ("💎 VIP на 7 дней" if plan == "7" else "💎 VIP на 30 дней" if plan == "30" else "💎 VIP навсегда")
                    + "\n\n"
                    + f"Цена: {cost_rub} ₽\n\n"
                    + "Вы получите:\n"
                    + "• x2 фарм баллов\n"
                    + "• +20% к заданиям\n"
                    + "• +5% к играм\n"
                    + "• VIP-статус в профиле\n\n"
                    + "Подтвердить покупку?",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=shop_confirm_kb(buy_cb="shop:vip:buy", cancel_cb="shop:vip"),
                )
                return

            if data == "shop:vip:buy":
                plan = s.shop_vip_plan or ""
                if plan not in ("7", "30", "forever"):
                    bot.send_message(chat_id, "❌ Сначала выберите пакет VIP")
                    return

                cost_points = _rub_to_points(_vip_cost_rub(plan))
                if db.get_balance(uid) < cost_points:
                    bot.send_message(chat_id, "❌ Недостаточно баллов")
                    return

                db.add_balance(uid, -cost_points)
                new_until = db.extend_vip_until(uid, now_ts=now_ts, add_seconds=_vip_add_seconds(plan))

                bot.edit_message_text(
                    "🎉 Поздравляем!\n\n"
                    + ("👑 VIP-статус активирован на 7 дней\n\n" if plan == "7" else "👑 VIP-статус активирован на 30 дней\n\n" if plan == "30" else "👑 VIP-статус активирован навсегда\n\n")
                    + f"⏳ Действует до: {_fmt_date_ddmmyyyy(new_until)}\n"
                    + "⚡ Фарм теперь x2\n"
                    + "⭐ В профиле появился VIP-значок\n\n"
                    + "Спасибо за поддержку проекта 💙",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=shop_vip_success_kb(),
                )
                return

            # --- Farm boost ---

            if data == "shop:farm":
                s.shop_farm_plan = None
                bot.edit_message_text(
                    "⚡ УСКОРЕНИЕ ФАРМА\n\n"
                    "Увеличьте количество бесплатных баллов:\n\n"
                    "⚡ x2 — в 2 раза больше баллов\n"
                    "🔥 x3 — в 3 раза больше баллов\n\n"
                    "Работает только на кнопку «Фарм баллов».\n"
                    "Не суммируется с другими ускорениями.",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=shop_farm_kb(),
                )
                return

            if data.startswith("shop:farm:plan:"):
                plan = data.split(":")[-1]
                price_rub, duration_seconds, mult = _farm_plan_meta(plan)
                if price_rub <= 0:
                    bot.send_message(chat_id, "❌ Неизвестный буст")
                    return
                s.shop_farm_plan = plan
                bot.edit_message_text(
                    ("⚡ x2 Фарм на 24 часа" if mult == 2 else "🔥 x3 Фарм на 24 часа")
                    + "\n\n"
                    + f"Цена: {price_rub} ₽\n\n"
                    + f"Фарм баллов будет умножаться на {mult}\n"
                    + "в течение 24 часов.\n\n"
                    + "Подтвердить покупку?",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=shop_confirm_kb(buy_cb="shop:farm:buy", cancel_cb="shop:farm"),
                )
                return

            if data == "shop:farm:buy":
                plan = s.shop_farm_plan or ""
                price_rub, duration_seconds, mult = _farm_plan_meta(plan)
                if price_rub <= 0:
                    bot.send_message(chat_id, "❌ Сначала выберите буст")
                    return
                cost_points = _rub_to_points(price_rub)
                res = db.try_buy_farm_booster(uid, now_ts=now_ts, cost_points=cost_points, duration_seconds=duration_seconds, multiplier=mult)
                if not res.get("ok"):
                    if res.get("reason") == "already_active":
                        booster_until = int(res.get("booster_until") or 0)
                        left = max(0, booster_until - now_ts)
                        bot.send_message(chat_id, f"⚠ Ускорение уже активно\n⏳ Осталось: {_fmt_hhmmss(left)}")
                    elif res.get("reason") == "insufficient":
                        bot.send_message(chat_id, "❌ Недостаточно баллов")
                    else:
                        bot.send_message(chat_id, "❌ Не удалось")
                    return

                booster_until = int(res.get("booster_until") or 0)
                left = max(0, booster_until - now_ts)
                bot.edit_message_text(
                    "🚀 Ускорение активировано!\n\n"
                    + ("⚡ Фарм теперь x2\n" if mult == 2 else "🔥 Фарм теперь x3\n")
                    + f"⏳ Осталось: {_fmt_hhmmss(left)}",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=shop_farm_success_kb(),
                )
                return

            if data == "shop:farm:go":
                _farm_send_or_edit(call, chat_id, message_id, uid)
                return

            if data == "shop:boosts":
                if db.is_blocked(uid):
                    bot.send_message(chat_id, "Ваш аккаунт заблокирован.")
                    return
                _channel_on_activity(uid, chat_id=chat_id, message_id=message_id)

                luck = db.get_mines_luck_boosts(uid)
                insurance_next = db.get_mines_insurance_next(uid)
                insurance_blocked = db.get_mines_insurance_block(uid)

                bot.edit_message_text(
                    "🚀 БУСТЫ\n\n"
                    "⚡ Ускорение фарма: активируется на 24 часа\n"
                    "🍀 Шанс +: применяется к следующей игре в 💣 Мины\n"
                    "🛡 Страховка: включается на следующую игру в 💣 Мины (ставка от 500)\n\n"
                    f"Доступно 🍀: {luck}",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=boosts_kb(luck_available=luck, insurance_next=insurance_next, insurance_blocked=insurance_blocked),
                )
                return

            # --- Titles / Nick ---

            if data == "shop:title":
                s.shop_expect_custom_title = False
                s.shop_custom_title_pending = None
                bot.edit_message_text(
                    "🏷 ТИТУЛЫ И НИК\n\n"
                    "Сделайте профиль уникальным.\n"
                    "Титул отображается в профиле,\n"
                    "лидерборде и уведомлениях.",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=shop_titles_kb(),
                )
                return

            if data == "shop:title:ready":
                bot.edit_message_text(
                    "🎖 ГОТОВЫЕ ТИТУЛЫ\n\n"
                    "Выберите титул:",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=shop_titles_ready_kb(),
                )
                return

            if data.startswith("shop:title:ready:"):
                code = data.split(":")[-1]
                titles = {
                    "king": "👑 Король фарма",
                    "legend": "🔥 Легенда",
                    "top": "💎 Топ игрок",
                    "farm": "⚡ Фарм-машина",
                }
                title = titles.get(code)
                if not title:
                    bot.send_message(chat_id, "❌ Неизвестный титул")
                    return
                cost_points = _rub_to_points(49)
                if db.get_balance(uid) < cost_points:
                    bot.send_message(chat_id, "❌ Недостаточно баллов")
                    return
                db.add_balance(uid, -cost_points)
                db.set_custom_title(uid, title)
                bot.edit_message_text(
                    "🎉 Титул активирован!\n\n" + f"🏷 {title}",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=shop_titles_kb(),
                )
                return

            if data == "shop:title:custom":
                s.shop_expect_custom_title = True
                s.shop_custom_title_pending = None
                bot.send_message(
                    chat_id,
                    "✏️ СВОЙ ТИТУЛ\n\n"
                    "Введите текст титула (до 20 символов).\n"
                    "Запрещены ссылки и мат.",
                )
                return

            if data == "shop:title:custom:buy":
                title = (s.shop_custom_title_pending or "").strip()
                if not title:
                    bot.send_message(chat_id, "❌ Сначала введите титул")
                    return
                cost_points = _rub_to_points(149)
                if db.get_balance(uid) < cost_points:
                    bot.send_message(chat_id, "❌ Недостаточно баллов")
                    return
                db.add_balance(uid, -cost_points)
                db.set_custom_title(uid, title)
                s.shop_custom_title_pending = None
                bot.send_message(chat_id, "✅ Титул активирован!", reply_markup=shop_titles_kb())
                return

            if data == "shop:title:color":
                bot.edit_message_text(
                    "🎨 ЦВЕТНОЙ НИК\n\n"
                    "Выберите цвет ника:",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=shop_nick_colors_kb(),
                )
                return

            if data.startswith("shop:title:color:"):
                color = data.split(":")[-1]
                if color not in ("red", "blue", "green", "purple"):
                    bot.send_message(chat_id, "❌ Неизвестный цвет")
                    return
                cost_points = _rub_to_points(99)
                if db.get_balance(uid) < cost_points:
                    bot.send_message(chat_id, "❌ Недостаточно баллов")
                    return
                db.add_balance(uid, -cost_points)
                db.set_nick_color(uid, color)
                bot.edit_message_text(
                    "🎉 Цветной ник активирован!",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=shop_titles_kb(),
                )
                return

            # --- Emoji ---

            if data == "shop:emoji":
                bot.edit_message_text(
                    "😎 УНИКАЛЬНЫЕ ЭМОДЗИ\n\n"
                    "Добавьте стиль в профиль\n"
                    "и сообщения бота.",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=shop_emoji_kb(),
                )
                return

            if data.startswith("shop:emoji:pack:"):
                pack = data.split(":")[-1]
                if pack == "diamond":
                    text = (
                        "💎 DIAMOND PACK\n\n"
                        "В наборе:\n"
                        "💎 ♦️ 🔷 🔹 ✨\n\n"
                        "Эмодзи будут отображаться:\n"
                        "• в профиле\n"
                        "• при выигрыше\n"
                        "• в топе игроков"
                    )
                elif pack == "fire":
                    text = (
                        "🔥 FIRE PACK\n\n"
                        "В наборе:\n"
                        "🔥 🔥‍🧨 ⚡️ ✨\n\n"
                        "Эмодзи будут отображаться:\n"
                        "• в профиле\n"
                        "• при выигрыше\n"
                        "• в топе игроков"
                    )
                elif pack == "royal":
                    text = (
                        "👑 ROYAL PACK\n\n"
                        "В наборе:\n"
                        "👑 🏆 💎 ✨\n\n"
                        "Эмодзи будут отображаться:\n"
                        "• в профиле\n"
                        "• при выигрыше\n"
                        "• в топе игроков"
                    )
                else:
                    bot.send_message(chat_id, "❌ Неизвестный набор")
                    return
                bot.edit_message_text(text, chat_id=chat_id, message_id=message_id, reply_markup=shop_emoji_pack_kb(pack=pack))
                return

            if data.startswith("shop:emoji:buy:"):
                pack = data.split(":")[-1]
                price_rub = 99 if pack in ("diamond", "fire") else 149 if pack == "royal" else 0
                if price_rub <= 0:
                    bot.send_message(chat_id, "❌ Неизвестный набор")
                    return
                cost_points = _rub_to_points(price_rub)
                if db.get_balance(uid) < cost_points:
                    bot.send_message(chat_id, "❌ Недостаточно баллов")
                    return
                db.add_balance(uid, -cost_points)
                db.set_emoji_pack(uid, pack)
                bot.edit_message_text(
                    "🎉 Набор эмодзи активирован!\n\n"
                    "💎 Ваш профиль стал уникальным",
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=shop_emoji_success_kb(),
                )
                return

            bot.send_message(chat_id, "❌ Неизвестное действие")
            return

        if data.startswith("boosts:"):
            bot.answer_callback_query(call.id)
            if db.is_blocked(uid):
                bot.send_message(call.message.chat.id, "Ваш аккаунт заблокирован.")
                return

            action = data.split(":", 1)[1]
            if action == "farm":
                res = db.try_buy_farm_booster(
                    uid,
                    now_ts=int(time.time()),
                    cost_points=FARM_BOOSTER_COST,
                    duration_seconds=FARM_BOOSTER_DURATION_SECONDS,
                )
                if not res.get("ok"):
                    reason = res.get("reason")
                    if reason == "already_active":
                        bot.send_message(call.message.chat.id, "⚡ Ускорение уже активно")
                    elif reason == "insufficient":
                        bot.send_message(call.message.chat.id, "❌ Недостаточно баллов")
                    elif reason == "negative_balance":
                        bot.send_message(call.message.chat.id, "❌ Баланс меньше 0")
                    else:
                        bot.send_message(call.message.chat.id, "❌ Не удалось")
                else:
                    bot.send_message(call.message.chat.id, f"⚡ Ускорение x{FARM_BOOSTER_MULTIPLIER} активировано на 24ч")
                return

            if action == "luck":
                res = db.try_buy_mines_luck_boost(uid, cost_points=30)
                if not res.get("ok"):
                    if res.get("reason") == "insufficient":
                        bot.send_message(call.message.chat.id, "❌ Недостаточно баллов")
                    elif res.get("reason") == "blocked":
                        bot.send_message(call.message.chat.id, "⛔ Аккаунт заблокирован")
                    else:
                        bot.send_message(call.message.chat.id, "❌ Не удалось")
                else:
                    bot.send_message(call.message.chat.id, "✅ Куплено: 🍀 Шанс +\nОн будет применён к следующей игре в 💣 Мины.")

                luck = db.get_mines_luck_boosts(uid)
                insurance_next = db.get_mines_insurance_next(uid)
                insurance_blocked = db.get_mines_insurance_block(uid)
                bot.send_message(
                    call.message.chat.id,
                    f"Доступно 🍀: {luck}",
                    reply_markup=boosts_kb(luck_available=luck, insurance_next=insurance_next, insurance_blocked=insurance_blocked),
                )
                return

            if action == "insurance_toggle":
                if db.get_mines_insurance_block(uid):
                    bot.send_message(call.message.chat.id, "🛡 Нельзя брать страховку подряд. Сыграйте 1 игру без страховки.")
                    return
                new_val = not db.get_mines_insurance_next(uid)
                db.set_mines_insurance_next(uid, new_val)
                luck = db.get_mines_luck_boosts(uid)
                insurance_next = db.get_mines_insurance_next(uid)
                insurance_blocked = db.get_mines_insurance_block(uid)
                bot.send_message(
                    call.message.chat.id,
                    ("🛡 Страховка включена на следующую игру." if insurance_next else "🛡 Страховка выключена."),
                    reply_markup=boosts_kb(luck_available=luck, insurance_next=insurance_next, insurance_blocked=insurance_blocked),
                )
                return

            if action == "insurance_info":
                bot.send_message(
                    call.message.chat.id,
                    "🛡 Страховка (для 💣 Мин)\n\n"
                    "• Доступна при ставке от 500\n"
                    "• Стоимость: 20% от ставки\n"
                    "• Если проиграл — вернём 50% ставки\n"
                    "• Нельзя брать подряд (нужно сыграть 1 игру без страховки)",
                    reply_markup=back_inline_kb(),
                )
                return

            bot.send_message(call.message.chat.id, "❌ Неизвестное действие")
            return

        # --- farm points ---

        if data.startswith("farm:"):
            s = session(uid)

            if data == "farm:limit":
                bot.answer_callback_query(call.id, "🚫 Дневной лимит достигнут", show_alert=False)
                return

            if db.is_blocked(uid):
                bot.answer_callback_query(call.id, "⛔ Аккаунт заблокирован", show_alert=False)
                return

            # Always refresh UI for wait/booster/claim actions
            if data == "farm:wait":
                st = db.get_farm_state(uid) or {}
                last_farm = int(st.get("last_farm_time") or 0)
                if last_farm <= 0:
                    bot.answer_callback_query(call.id, "✅ Можно фармить", show_alert=False)
                    _farm_send_or_edit(call, call.message.chat.id, call.message.message_id, uid)
                    return
                wait = FARM_COOLDOWN_SECONDS - (int(time.time()) - last_farm)
                if wait <= 0:
                    bot.answer_callback_query(call.id, "✅ Можно фармить", show_alert=False)
                    _farm_send_or_edit(call, call.message.chat.id, call.message.message_id, uid)
                    return
                bot.answer_callback_query(call.id, f"⏳ Фарм ещё недоступен\nПопробуй через {_fmt_mmss(wait)}", show_alert=False)
                _farm_send_or_edit(call, call.message.chat.id, call.message.message_id, uid)
                return

            if data == "farm:booster":
                res = db.try_buy_farm_booster(
                    uid,
                    now_ts=int(time.time()),
                    cost_points=FARM_BOOSTER_COST,
                    duration_seconds=FARM_BOOSTER_DURATION_SECONDS,
                )
                if not res.get("ok"):
                    reason = res.get("reason")
                    if reason == "already_active":
                        bot.answer_callback_query(call.id, "⚡ Ускорение уже активно", show_alert=False)
                    elif reason == "insufficient":
                        bot.answer_callback_query(call.id, "❌ Недостаточно баллов", show_alert=False)
                    elif reason == "negative_balance":
                        bot.answer_callback_query(call.id, "❌ Баланс меньше 0", show_alert=False)
                    else:
                        bot.answer_callback_query(call.id, "❌ Не удалось", show_alert=False)
                    _farm_send_or_edit(call, call.message.chat.id, call.message.message_id, uid)
                    return

                bot.answer_callback_query(call.id, f"⚡ Ускорение x{FARM_BOOSTER_MULTIPLIER} активировано на 24ч", show_alert=False)
                _farm_send_or_edit(call, call.message.chat.id, call.message.message_id, uid)
                return

            if data == "farm:claim":
                # hard restrictions: balance must not be negative
                if db.get_balance(uid) < 0:
                    bot.answer_callback_query(call.id, "❌ Баланс меньше 0", show_alert=False)
                    return

                res = db.try_claim_farm_points(
                    uid,
                    now_ts=int(time.time()),
                    cooldown_seconds=FARM_COOLDOWN_SECONDS,
                    base_reward=FARM_REWARD,
                    daily_limit=FARM_DAILY_LIMIT,
                    referral_bonus_per_active=FARM_REFERRAL_BONUS_PER_ACTIVE,
                    streak_bonus_map=FARM_STREAK_BONUSES,
                    booster_multiplier=FARM_BOOSTER_MULTIPLIER,
                )
                if not res.get("ok"):
                    reason = res.get("reason")
                    if reason == "cooldown":
                        wait = int(res.get("wait_seconds") or 0)
                        bot.answer_callback_query(call.id, f"⏳ Фарм ещё недоступен\nПопробуй через {_fmt_mmss(wait)}", show_alert=False)
                        _farm_send_or_edit(call, call.message.chat.id, call.message.message_id, uid)
                        return
                    if reason == "daily_limit":
                        bot.answer_callback_query(call.id, "🚫 Дневной лимит достигнут", show_alert=False)
                        _farm_send_or_edit(call, call.message.chat.id, call.message.message_id, uid)
                        return
                    if reason == "negative_balance":
                        bot.answer_callback_query(call.id, "❌ Баланс меньше 0", show_alert=False)
                        return
                    if reason == "blocked":
                        bot.answer_callback_query(call.id, "⛔ Аккаунт заблокирован", show_alert=False)
                        return
                    bot.answer_callback_query(call.id, "❌ Не удалось", show_alert=False)
                    return

                awarded = int(res.get("awarded") or 0)
                bot.answer_callback_query(call.id, f"🎉 Ты получил {awarded} баллов!", show_alert=False)

                # Update screen to show immediate cooldown text
                kb = farm_points_kb(
                    can_claim=False,
                    wait_seconds=FARM_COOLDOWN_SECONDS,
                    limit_reached=False,
                    booster_active=bool(res.get("booster_active")),
                )
                bot.edit_message_text(
                    "✨ Фарм баллов\n\n"
                    f"💰 Получено: +{awarded} баллов\n"
                    f"⏳ Следующий фарм через: {_fmt_mss(FARM_COOLDOWN_SECONDS)}",
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    reply_markup=kb,
                )

                achievements = res.get("achievements_unlocked") or []
                if achievements:
                    try:
                        bot.send_message(
                            call.message.chat.id,
                            "🏆 Достижения получены:\n" + "\n".join(f"• {a.get('name', 'Достижение')}" for a in achievements),
                        )
                    except Exception:
                        pass

                if res.get("leveled_up"):
                    try:
                        bot.send_message(uid, "🎉 Поздравляем!\n" f"Вы достигли уровня: {res.get('new_title')}")
                    except Exception:
                        pass
                return

            bot.answer_callback_query(call.id)
            return

        if data == "minigame:mines":
            bot.answer_callback_query(call.id)
            s = session(uid)
            if s.mines_state == "active":
                bot.send_message(call.message.chat.id, "⏳ У вас уже есть активная игра в 💣 Мины.")
                return
            if s.mines_state == "none":
                s.mines_state = "setup"
            bot.edit_message_text(
                "💣 МИНЫ 3.1\n\nВыберите параметры игры:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=mines_params_kb(s.mines_size, s.mines_mines, s.mines_bet),
            )
            return

        if data == "mines:params":
            bot.answer_callback_query(call.id)
            s = session(uid)
            bot.edit_message_text(
                "💣 МИНЫ 3.1\n\nВыберите параметры игры:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=mines_params_kb(s.mines_size, s.mines_mines, s.mines_bet),
            )
            return

        if data == "mines:pick_size":
            bot.answer_callback_query(call.id)
            s = session(uid)
            if s.mines_state == "active":
                bot.send_message(call.message.chat.id, "Нельзя менять параметры во время игры.")
                return
            s.mines_state = "setup"
            bot.edit_message_text(
                "📐 Выберите размер поля:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=mines_size_kb(),
            )
            return

        if data.startswith("mines:size:"):
            bot.answer_callback_query(call.id)
            s = session(uid)
            if s.mines_state == "active":
                bot.send_message(call.message.chat.id, "Нельзя менять параметры во время игры.")
                return
            try:
                size = int(data.split(":", 2)[2])
            except Exception:
                return

            if not _mines_allowed_size(size):
                bot.send_message(call.message.chat.id, "Некорректный размер.")
                return
            s.mines_size = size
            if s.mines_mines is not None and not _mines_allowed_mines(size, int(s.mines_mines)):
                s.mines_mines = None
            s.mines_state = "setup"
            bot.edit_message_text(
                "💣 МИНЫ 3.1\n\nВыберите параметры игры:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=mines_params_kb(s.mines_size, s.mines_mines, s.mines_bet),
            )
            return

        if data == "mines:pick_mines":
            bot.answer_callback_query(call.id)
            s = session(uid)
            if s.mines_state == "active":
                bot.send_message(call.message.chat.id, "Нельзя менять параметры во время игры.")
                return
            if not s.mines_size:
                bot.send_message(call.message.chat.id, "Сначала выберите размер поля.")
                return
            s.mines_state = "setup"
            bot.edit_message_text(
                "💣 Выберите количество мин:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=mines_mines_kb(int(s.mines_size)),
            )
            return

        if data.startswith("mines:mines:"):
            bot.answer_callback_query(call.id)
            s = session(uid)
            if s.mines_state == "active":
                bot.send_message(call.message.chat.id, "Нельзя менять параметры во время игры.")
                return
            if not s.mines_size:
                bot.send_message(call.message.chat.id, "Сначала выберите размер поля.")
                return
            try:
                mines_cnt = int(data.split(":", 2)[2])
            except Exception:
                return
            if not _mines_allowed_mines(int(s.mines_size), mines_cnt):
                bot.send_message(call.message.chat.id, "Некорректное число мин.")
                return
            s.mines_mines = mines_cnt
            s.mines_state = "setup"
            bot.edit_message_text(
                "💣 МИНЫ 3.1\n\nВыберите параметры игры:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=mines_params_kb(s.mines_size, s.mines_mines, s.mines_bet),
            )
            return

        if data == "mines:pick_bet":
            bot.answer_callback_query(call.id)
            s = session(uid)
            if s.mines_state == "active":
                bot.send_message(call.message.chat.id, "Нельзя менять параметры во время игры.")
                return
            s.mines_state = "setup"
            bot.edit_message_text(
                "💰 Выберите ставку (только цифры):",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=kb_module.mines_bet_kb(),
            )
            return

        if data.startswith("mines:bet:"):
            bot.answer_callback_query(call.id)
            s = session(uid)
            if s.mines_state == "active":
                bot.send_message(call.message.chat.id, "Нельзя менять параметры во время игры.")
                return
            try:
                bet = int(data.split(":", 2)[2])
            except Exception:
                return
            if not _mines_allowed_bet(bet):
                bot.send_message(call.message.chat.id, "Некорректная ставка.")
                return
            s.mines_bet = bet
            s.mines_state = "setup"
            bot.edit_message_text(
                "💣 МИНЫ 3.1\n\nВыберите параметры игры:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=mines_params_kb(s.mines_size, s.mines_mines, s.mines_bet),
            )
            return

        if data == "mines:confirm":
            bot.answer_callback_query(call.id)
            s = session(uid)
            if s.mines_state == "active":
                bot.send_message(call.message.chat.id, "⏳ У вас уже есть активная игра в 💣 Мины.")
                return
            if not (s.mines_size and s.mines_mines and s.mines_bet):
                bot.send_message(call.message.chat.id, "Сначала выберите размер, мины и ставку.")
                return
            if not _mines_allowed_size(int(s.mines_size)):
                bot.send_message(call.message.chat.id, "Некорректный размер поля.")
                return
            if not _mines_allowed_mines(int(s.mines_size), int(s.mines_mines)):
                bot.send_message(call.message.chat.id, "Некорректное число мин.")
                return
            if not _mines_allowed_bet(int(s.mines_bet)):
                bot.send_message(call.message.chat.id, "Некорректная ставка.")
                return

            total = _mines_total_cells(int(s.mines_size))
            p_first = _mines_survival_probability(total, int(s.mines_mines), 0)
            start_mult = _mines_multiplier(int(s.mines_size), int(s.mines_mines), 1)
            s.mines_state = "confirm"
            bot.edit_message_text(
                "💣 МИНЫ 3.1 — подтверждение\n\n"
                f"Поле: {int(s.mines_size)}×{int(s.mines_size)} ({total} клеток)\n"
                f"Мины: {int(s.mines_mines)}\n"
                f"Ставка: {int(s.mines_bet)}\n\n"
                f"Шанс, что первая клетка безопасна: {p_first*100:.2f}%\n"
                f"Коэффициент (после 1 алмаза): {start_mult:.4f}x\n\n"
                "После старта параметры изменить нельзя.\n"
                "Если не сделаете ход 5 минут — ставка проиграна.",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=mines_confirm_kb(),
            )
            return

        if data == "mines:begin":
            bot.answer_callback_query(call.id)
            if db.is_blocked(uid):
                bot.send_message(call.message.chat.id, "Ваш аккаунт заблокирован.")
                return
            s = session(uid)
            if s.mines_state != "confirm":
                bot.send_message(call.message.chat.id, "Сначала подтвердите параметры.")
                return
            if not (s.mines_size and s.mines_mines and s.mines_bet):
                bot.send_message(call.message.chat.id, "Сначала выберите параметры.")
                return

            size = int(s.mines_size)
            mines_cnt = int(s.mines_mines)
            bet = int(s.mines_bet)
            if not _mines_allowed_size(size) or not _mines_allowed_mines(size, mines_cnt) or not _mines_allowed_bet(bet):
                bot.send_message(call.message.chat.id, "Параметры некорректны.")
                return

            balance = db.get_balance(uid)
            # Insurance: enabled only if user toggled it in 🚀 Бусты
            insurance_cost = 0
            insurance_refund = 0
            insurance_enabled = False
            if db.get_mines_insurance_next(uid):
                if bet < 500:
                    bot.send_message(call.message.chat.id, "🛡 Страховка доступна только при ставке от 500. Выключите её в 🚀 Бусты или поставьте 500+")
                    return
                if db.get_mines_insurance_block(uid):
                    bot.send_message(call.message.chat.id, "🛡 Нельзя брать страховку подряд. Сыграйте 1 игру без страховки.")
                    db.set_mines_insurance_next(uid, False)
                    return
                insurance_enabled = True
                insurance_cost = int(math.ceil(float(bet) * 0.20))
                insurance_refund = int(math.floor(float(bet) * 0.50))

            # Luck boost: auto-consume one for this game if available
            s.mines_luck_boost_active = bool(db.consume_mines_luck_boost(uid))

            total_cost = int(bet + insurance_cost)
            if balance < total_cost:
                bot.send_message(call.message.chat.id, f"❌ Недостаточно баллов. Нужно: {total_cost}. Ваш баланс: {balance}")
                return

            db.add_balance(uid, -total_cost)
            s.mines_insurance = bool(insurance_enabled)
            db.set_mines_insurance_next(uid, False)
            # Clear consecutive block if user plays without insurance
            if not insurance_enabled and db.get_mines_insurance_block(uid):
                db.set_mines_insurance_block(uid, False)
            total = _mines_total_cells(size)
            s.mines_mine_cells = set(random.sample(range(1, total + 1), mines_cnt))
            s.mines_opened.clear()
            s.mines_started_at = time.time()
            s.mines_state = "active"

            next_p = _mines_survival_probability(total, mines_cnt, 0)

            bot.edit_message_text(
                "💣 МИНЫ 3.1\n\n"
                f"Ставка: {bet}\n"
                "Открыто алмазов: 0\n"
                "Коэффициент: 1.0x\n"
                "Текущий выигрыш: 0\n"
                f"Шанс следующего безопасного: {next_p*100:.2f}%\n\n"
                + ("🍀 Буст активен\n" if s.mines_luck_boost_active else "")
                + (f"🛡 Страховка: включена (цена {insurance_cost}, возврат {insurance_refund})\n" if insurance_enabled else "")
                + "\n"
                "Выберите клетку или заберите выигрыш:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=mines_field_kb(size=size, opened_cells=set(), show_cashout=True),
            )
            return

        if data.startswith("mines:cell:"):
            bot.answer_callback_query(call.id)
            s = session(uid)
            if s.mines_state != "active" or not (s.mines_size and s.mines_mines and s.mines_bet and s.mines_started_at):
                bot.send_message(call.message.chat.id, "Игра не активна. Откройте 🎮 Мини игры → 💣 Мины")
                return
            if (time.time() - float(s.mines_started_at)) >= MINES_TIMEOUT_SECONDS:
                bet = int(s.mines_bet)
                _mines_reset(uid)
                bot.edit_message_text(
                    f"⏳ Время вышло (5 минут). Ставка {bet} проиграна.",
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    reply_markup=None,
                )
                return

            try:
                cell = int(data.split(":", 2)[2])
            except Exception:
                return
            size = int(s.mines_size)
            total = _mines_total_cells(size)
            if cell < 1 or cell > total:
                return
            if cell in s.mines_opened:
                return

            if len(s.mines_opened) >= _mines_max_diamonds(size):
                bot.answer_callback_query(call.id, "Достигнут лимит 💎")
                return

            if cell in s.mines_mine_cells:
                bet = int(s.mines_bet)

                # Luck boost: small chance to avoid a mine hit
                if s.mines_luck_boost_active and random.random() < 0.05:
                    s.mines_opened.add(cell)
                    opened_safe = len(s.mines_opened)
                    mines_cnt = int(s.mines_mines)
                    mult = _mines_multiplier(size, mines_cnt, opened_safe)
                    next_p = _mines_survival_probability(total, mines_cnt, opened_safe)
                    cashout = _mines_cashout_amount(bet, mult)
                    bot.edit_message_text(
                        "💣 МИНЫ 3.1\n\n"
                        f"Ставка: {bet}\n"
                        f"Открыто алмазов: {opened_safe}\n"
                        f"Коэффициент: {mult:.4f}x\n"
                        f"Текущий выигрыш: {cashout}\n"
                        f"Шанс следующего безопасного: {next_p*100:.2f}%\n\n"
                        "Выберите клетку или заберите выигрыш:",
                        chat_id=call.message.chat.id,
                        message_id=call.message.message_id,
                        reply_markup=mines_field_kb(size=size, opened_cells=set(s.mines_opened), show_cashout=True),
                    )
                    return

                mine_cells = set(s.mines_mine_cells)
                opened = set(s.mines_opened)

                # Insurance refund on loss
                if s.mines_insurance:
                    refund = int(math.floor(float(bet) * 0.50))
                    if refund > 0:
                        db.add_balance(uid, refund)
                    db.set_mines_insurance_block(uid, True)

                _mines_reset(uid)
                # stage 1: show only clicked bomb, lock inputs
                bot.edit_message_text(
                    "💥 БОМБА! Ставка сгорела.\n\n"
                    "Сейчас покажу всё поле…",
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    reply_markup=mines_field_kb(
                        size=size,
                        opened_cells=opened,
                        mine_cell=cell,
                        show_cashout=False,
                        disabled=True,
                    ),
                )
                _mines_reveal_then_cleanup(
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    size=size,
                    opened=opened,
                    mine_cells=mine_cells,
                    final_text="❌ Вы проиграли. Попробуйте ещё раз.",
                )
                return

            s.mines_opened.add(cell)
            opened_safe = len(s.mines_opened)
            mines_cnt = int(s.mines_mines)
            bet = int(s.mines_bet)
            mult = _mines_multiplier(size, mines_cnt, opened_safe)
            next_p = _mines_survival_probability(total, mines_cnt, opened_safe)
            cashout = _mines_cashout_amount(bet, mult)
            bot.edit_message_text(
                "💣 МИНЫ 3.1\n\n"
                f"Ставка: {bet}\n"
                f"Открыто алмазов: {opened_safe}\n"
                f"Коэффициент: {mult:.4f}x\n"
                f"Текущий выигрыш: {cashout}\n"
                f"Шанс следующего безопасного: {next_p*100:.2f}%\n\n"
                "Выберите клетку или заберите выигрыш:",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=mines_field_kb(size=size, opened_cells=set(s.mines_opened), show_cashout=True),
            )
            return

        if data == "mines:cashout":
            bot.answer_callback_query(call.id)
            s = session(uid)
            if s.mines_state != "active" or not (s.mines_size and s.mines_mines and s.mines_bet and s.mines_started_at):
                bot.send_message(call.message.chat.id, "Игра не активна. Откройте 🎮 Мини игры → 💣 Мины")
                return
            if (time.time() - float(s.mines_started_at)) >= MINES_TIMEOUT_SECONDS:
                bet = int(s.mines_bet)
                _mines_reset(uid)
                bot.edit_message_text(
                    f"⏳ Время вышло (5 минут). Ставка {bet} проиграна.",
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    reply_markup=None,
                )
                return

            opened_safe = len(s.mines_opened)
            if opened_safe <= 0:
                bot.answer_callback_query(call.id, "Сначала откройте хотя бы 1 💎", show_alert=False)
                return

            size = int(s.mines_size)
            mines_cnt = int(s.mines_mines)
            bet = int(s.mines_bet)
            total = _mines_total_cells(size)
            mult = _mines_multiplier(size, mines_cnt, opened_safe)
            win = _mines_cashout_amount(bet, mult)
            try:
                if db.is_vip_active(uid, now_ts=int(time.time())):
                    win = int(math.floor(float(win) * 1.05))
            except Exception:
                pass
            mine_cells = set(s.mines_mine_cells)
            opened = set(s.mines_opened)
            lvl_res = db.add_balance(uid, win)
            if s.mines_insurance:
                # Insurance was used in this game → block next insured game until a non-insured game is played
                db.set_mines_insurance_block(uid, True)
            _mines_reset(uid)

            # stage: lock inputs immediately, then reveal and cleanup
            bot.edit_message_text(
                "💰 Забираем выигрыш…\n\n"
                "Сейчас открою всё поле.",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=mines_field_kb(
                    size=size,
                    opened_cells=opened,
                    show_cashout=False,
                    disabled=True,
                ),
            )
            _mines_reveal_then_cleanup(
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                size=size,
                opened=opened,
                mine_cells=mine_cells,
                final_text=(
                    "🎉 Вы забрали выигрыш!\n"
                    f"Начислено: +{win} баллов\n"
                    f"🎖 Уровень: {lvl_res.get('new_title')}\n\n"
                    "Игра завершена."
                ),
            )

            if lvl_res.get("leveled_up"):
                try:
                    bot.send_message(uid, "🎉 Поздравляем!\n" f"Вы достигли уровня: {lvl_res.get('new_title')}")
                except Exception:
                    pass
            return

        if data == "taskcode:channel":
            bot.answer_callback_query(call.id)
            _show_channel_task(call.message.chat.id, call.message.message_id, uid, edit=True)
            return

        if data == "taskcode:tiktok":
            bot.answer_callback_query(call.id)
            _show_tiktok_task(call.message.chat.id, call.message.message_id, uid, edit=True)
            return

        if data == "tiktok:text":
            bot.answer_callback_query(call.id)
            tt = db.get_task_by_code("tiktok_comment")
            if tt and tt.comment_text:
                bot.send_message(call.message.chat.id, tt.comment_text)
            return

        if data == "tiktok:sendproof":
            bot.answer_callback_query(call.id)
            _start_tiktok_proof(uid, call.message.chat.id)
            return

        if data.startswith("repeat:no:"):
            bot.answer_callback_query(call.id)
            task_code = data.split(":", 2)[2]
            _decline_repeat(uid, task_code)
            bot.send_message(call.message.chat.id, "Ок. Возвращаю в меню.", reply_markup=main_menu_kb())
            return

        if data.startswith("repeat:"):
            bot.answer_callback_query(call.id)
            task_code = data.split(":", 1)[1]
            _accept_repeat(uid, task_code)
            if task_code == "channel":
                _show_channel_task(call.message.chat.id, call.message.message_id, uid, edit=False)
            elif task_code == "tiktok":
                _show_tiktok_task(call.message.chat.id, call.message.message_id, uid, edit=False)
            return

        # IMPORTANT: handle confirm before generic withdraw:* branch
        if data == "withdraw:confirm":
            bot.answer_callback_query(call.id)
            s = session(uid)
            if not (s.withdraw_amount_rub and s.withdraw_bank and s.withdraw_requisites):
                bot.send_message(call.message.chat.id, "Не хватает данных. Начни заново: 💸 Вывод")
                return

            if int(s.withdraw_amount_rub) not in WITHDRAW_OPTIONS_RUB:
                bot.send_message(call.message.chat.id, "❌ Неверная сумма. Начни заново: 💸 Вывод")
                reset_user_flow(uid)
                return
            if str(s.withdraw_bank) not in BANK_OPTIONS:
                bot.send_message(call.message.chat.id, "❌ Неверный банк. Начни заново: 💸 Вывод")
                reset_user_flow(uid)
                return
            points_spent = s.withdraw_amount_rub * POINTS_PER_RUB
            balance = db.get_balance(uid)
            if balance < points_spent:
                bot.send_message(call.message.chat.id, "Недостаточно баллов")
                reset_user_flow(uid)
                return
            db.add_balance(uid, -points_spent)
            wd_id = db.create_withdrawal(uid, s.withdraw_amount_rub, points_spent, s.withdraw_bank, s.withdraw_requisites)
            bot.send_message(call.message.chat.id, "📩 Заявка на вывод отправлена администратору.", reply_markup=main_menu_kb())
            bot.send_message(
                settings.admin_id,
                (
                    f"👤 @{call.from_user.username or 'без_ника'} (ID {uid})\n"
                    f"💰 {s.withdraw_amount_rub}₽\n"
                    f"🏦 {s.withdraw_bank}\n"
                    f"📱 {s.withdraw_requisites}\n\n"
                    f"🆔 Withdrawal: {wd_id}"
                ),
                reply_markup=admin_review_withdraw_kb(wd_id),
            )
            reset_user_flow(uid)
            return

        if data.startswith("withdraw:"):
            payload = data.split(":", 1)[1]
            bot.answer_callback_query(call.id)
            try:
                amount_rub = int(payload)
            except Exception:
                bot.answer_callback_query(call.id, "❌ Неверная сумма", show_alert=False)
                return

            if amount_rub not in WITHDRAW_OPTIONS_RUB:
                bot.answer_callback_query(call.id, "❌ Неверная сумма", show_alert=False)
                return
            s = session(uid)
            reset_user_flow(uid)
            s.withdraw_amount_rub = amount_rub
            bot.edit_message_text("Выбор банка:", call.message.chat.id, call.message.message_id)
            bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=banks_kb())
            return

        if data.startswith("bank:"):
            try:
                idx = int(data.split(":", 1)[1])
            except Exception:
                bot.answer_callback_query(call.id, "❌ Неверный банк", show_alert=False)
                return
            bot.answer_callback_query(call.id)
            s = session(uid)
            if not s.withdraw_amount_rub:
                bot.send_message(call.message.chat.id, "Начни вывод заново: нажми 💸 Вывод")
                return
            if idx < 0 or idx >= len(BANK_OPTIONS):
                bot.send_message(call.message.chat.id, "❌ Неверный банк. Начни вывод заново: нажми 💸 Вывод")
                reset_user_flow(uid)
                return
            s.withdraw_bank = BANK_OPTIONS[idx]
            bot.send_message(call.message.chat.id, "Введи реквизиты (номер карты/телефон):")
            return

        if data.startswith("sub:"):
            if not _is_admin(uid, settings):
                bot.answer_callback_query(call.id)
                return
            _, action, sid_raw = data.split(":", 2)
            submission_id = int(sid_raw)
            sub = db.get_submission(submission_id)
            if not sub or sub["status"] != "pending":
                bot.answer_callback_query(call.id, "Уже обработано")
                return

            task = db.get_task(sub["task_id"])

            if action == "ok":
                reward = task.reward_points if task else 0
                db.set_submission_status(submission_id, "approved", uid)
                if task and task.code == "tiktok_comment":
                    reward = _next_reward_for_task(sub["user_id"], task)
                    lvl_res = db.add_balance(sub["user_id"], reward)
                    db.inc_completed_tasks(sub["user_id"])
                    db.update_user_task(sub["user_id"], task.id, status="completed", reward_credited=reward)
                    msg = f"✅ Задание подтверждено. +{reward} баллов\n🎖 Уровень: {lvl_res.get('new_title')}"
                    bot.send_message(sub["user_id"], msg)

                    if lvl_res.get("leveled_up"):
                        bot.send_message(sub["user_id"], "🎉 Поздравляем!\n" f"Вы достигли уровня: {lvl_res.get('new_title')}")
                else:
                    bot.send_message(sub["user_id"], f"✅ Задание подтверждено. +{reward} баллов")
                bot.edit_message_caption(
                    (call.message.caption or "") + "\n\n✅ Одобрено",
                    call.message.chat.id,
                    call.message.message_id,
                )
                bot.answer_callback_query(call.id)
                return

            if action == "bad":
                db.set_submission_status(submission_id, "rejected", uid)
                if task and task.code == "tiktok_comment":
                    _offer_repeat_tiktok(sub["user_id"], task.id)
                else:
                    bot.send_message(sub["user_id"], "❌ Задание отклонено. Попробуй ещё раз.")
                bot.edit_message_caption(
                    (call.message.caption or "") + "\n\n❌ Отклонено",
                    call.message.chat.id,
                    call.message.message_id,
                )
                bot.answer_callback_query(call.id)
                return

            if action == "block":
                db.set_submission_status(submission_id, "rejected", uid)
                db.set_blocked(sub["user_id"], True)
                bot.send_message(sub["user_id"], "🚫 Ваш аккаунт заблокирован.")
                bot.edit_message_caption(
                    (call.message.caption or "") + "\n\n🚫 Пользователь заблокирован",
                    call.message.chat.id,
                    call.message.message_id,
                )
                bot.answer_callback_query(call.id)
                return

        if data.startswith("wd:"):
            if not _is_admin(uid, settings):
                bot.answer_callback_query(call.id)
                return
            _, action, wid_raw = data.split(":", 2)
            withdrawal_id = int(wid_raw)
            wd = db.get_withdrawal(withdrawal_id)
            if not wd or wd["status"] != "pending":
                bot.answer_callback_query(call.id, "Уже обработано")
                return
            if action == "paid":
                db.set_withdrawal_status(withdrawal_id, "paid", uid)
                bot.send_message(wd["user_id"], "✅ Выплата отмечена как выполненная.")
                bot.edit_message_text((call.message.text or "") + "\n\n✅ Выплачено", call.message.chat.id, call.message.message_id)
                bot.answer_callback_query(call.id)
                return
            if action == "decline":
                db.set_withdrawal_status(withdrawal_id, "declined", uid)
                db.add_balance(wd["user_id"], wd["points_spent"])  # refund
                bot.send_message(wd["user_id"], "❌ Заявка на вывод отклонена. Баллы возвращены.")
                bot.edit_message_text((call.message.text or "") + "\n\n❌ Отклонено", call.message.chat.id, call.message.message_id)
                bot.answer_callback_query(call.id)
                return

        if data.startswith("addtask:type:"):
            if not _is_admin(uid, settings):
                bot.answer_callback_query(call.id)
                return
            code = data.split(":", 2)[2]
            s = session(uid)
            s.admin_add_task_code = code
            s.admin_add_task_step = "title"
            bot.answer_callback_query(call.id)
            bot.send_message(call.message.chat.id, "Введи название задания:")
            return

        bot.answer_callback_query(call.id)

    def _channel_timer_loop() -> None:
        if not settings.channel_chat_id:
            return
        task = db.get_task_by_code("channel_subscribe")
        if not task:
            return
        while True:
            try:
                # Auto-complete
                for uid in db.list_user_ids_for_task_status(task.id, ("new", "repeat_offer"), limit=200):
                    _channel_on_activity(uid)

                # Auto-deduct
                for uid in db.list_user_ids_for_task_status(task.id, ("completed",), limit=200):
                    try:
                        member = bot.get_chat_member(settings.channel_chat_id, uid)
                        status = getattr(member, "status", None)
                        is_subbed = status in ("member", "administrator", "creator")
                    except Exception as e:
                        _notify_admin_once(
                            "⚠ Не могу проверить подписку через getChatMember (таймер).\n"
                            "Проверь, что бот добавлен админом в канал и что CHANNEL_CHAT_ID верный.\n\n"
                            f"Ошибка: {e}"
                        )
                        is_subbed = True
                    if not is_subbed:
                        st = _task_state(uid, task)
                        if st["status"] == "completed":
                            _handle_channel_unsub(uid, task, st)
            except Exception:
                pass
            time.sleep(20)

    # Validate channel access once on startup
    if settings.channel_chat_id:
        try:
            bot.get_chat(settings.channel_chat_id)
        except Exception as e:
            _notify_admin_once(
                "⚠ Бот не имеет доступа к каналу для проверки подписки.\n"
                "Добавь бота администратором в канал и проверь CHANNEL_CHAT_ID.\n\n"
                f"Ошибка: {e}"
            )

    threading.Thread(target=_channel_timer_loop, daemon=True).start()

    # Keep bot alive on transient Telegram/network errors.
    # Without this, `infinity_polling` may exit on repeated timeouts.
    backoff = 5
    while True:
        try:
            bot.infinity_polling(skip_pending=True)
        except Exception as e:
            try:
                bot.logger.error(f"Polling crashed: {e}")
            except Exception:
                pass
            time.sleep(int(backoff))
            backoff = min(60, backoff + 5)


if __name__ == "__main__":
    main()
