from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from ..config import Settings
from ..constants import REFERRAL_BONUS_POINTS
from ..db import Database
from ..keyboards import admin_menu_kb, admin_review_submission_kb, admin_review_withdraw_kb

admin_router = Router()


def _is_admin(message_or_call: Message | CallbackQuery, settings: Settings) -> bool:
    uid = message_or_call.from_user.id
    return uid == settings.admin_id


@admin_router.message(Command("admin"))
async def admin_entry(message: Message) -> None:
    settings: Settings = message.bot.dispatcher["settings"]  # type: ignore[attr-defined]
    if not _is_admin(message, settings):
        return
    await message.answer("Админ-панель:", reply_markup=admin_menu_kb())


@admin_router.message(F.text == "📩 Проверка заданий")
async def review_tasks(message: Message) -> None:
    settings: Settings = message.bot.dispatcher["settings"]  # type: ignore[attr-defined]
    db: Database = message.bot.dispatcher["db"]  # type: ignore[attr-defined]
    if not _is_admin(message, settings):
        return

    item = await db.get_pending_submission()
    if not item:
        await message.answer("Нет заданий на проверку.")
        return

    await message.answer_photo(
        photo=item["photo_file_id"],
        caption=(
            f"👤 @{item['username'] or 'без_ника'} (ID {item['user_id']})\n"
            f"🎯 {item['task_title']}\n"
            f"💰 {item['reward_points']} баллов\n\n"
            f"🆔 Submission: {item['submission_id']}"
        ),
        reply_markup=admin_review_submission_kb(item["submission_id"]),
    )


@admin_router.callback_query(F.data.startswith("sub:"))
async def submission_action(call: CallbackQuery) -> None:
    settings: Settings = call.bot.dispatcher["settings"]  # type: ignore[attr-defined]
    db: Database = call.bot.dispatcher["db"]  # type: ignore[attr-defined]
    if not _is_admin(call, settings):
        await call.answer()
        return

    _, action, sid_raw = call.data.split(":", 2)
    submission_id = int(sid_raw)
    sub = await db.get_submission(submission_id)
    if not sub or sub["status"] != "pending":
        await call.answer("Уже обработано", show_alert=True)
        return

    if action == "ok":
        task = await db.get_task(sub["task_id"])
        reward = task.reward_points if task else 0

        await db.set_submission_status(submission_id, "approved", settings.admin_id)
        await db.add_balance(sub["user_id"], reward)
        await db.inc_completed_tasks(sub["user_id"])

        inviter_id = await db.maybe_reward_referral_on_first_approval(sub["user_id"], REFERRAL_BONUS_POINTS)
        if inviter_id:
            await call.bot.send_message(inviter_id, f"🎁 Начислено {REFERRAL_BONUS_POINTS} баллов за приглашённого друга!")

        await call.bot.send_message(sub["user_id"], f"✅ Задание подтверждено. +{reward} баллов")
        await call.message.edit_caption((call.message.caption or "") + "\n\n✅ Одобрено")

    elif action == "bad":
        await db.set_submission_status(submission_id, "rejected", settings.admin_id)
        await call.bot.send_message(sub["user_id"], "❌ Задание отклонено. Попробуй ещё раз.")
        await call.message.edit_caption((call.message.caption or "") + "\n\n❌ Отклонено")

    elif action == "block":
        await db.set_submission_status(submission_id, "rejected", settings.admin_id)
        await db.set_blocked(sub["user_id"], True)
        await call.bot.send_message(sub["user_id"], "🚫 Ваш аккаунт заблокирован.")
        await call.message.edit_caption((call.message.caption or "") + "\n\n🚫 Пользователь заблокирован")

    await call.answer()


@admin_router.message(F.text == "💸 Заявки на вывод")
async def review_withdrawals(message: Message) -> None:
    settings: Settings = message.bot.dispatcher["settings"]  # type: ignore[attr-defined]
    db: Database = message.bot.dispatcher["db"]  # type: ignore[attr-defined]
    if not _is_admin(message, settings):
        return

    item = await db.get_pending_withdrawal()
    if not item:
        await message.answer("Нет заявок на вывод.")
        return

    await message.answer(
        (
            f"👤 @{item['username'] or 'без_ника'} (ID {item['user_id']})\n"
            f"💰 {item['amount_rub']}₽\n"
            f"🏦 {item['bank']}\n"
            f"📱 {item['requisites']}\n\n"
            f"🆔 Withdrawal: {item['withdrawal_id']}"
        ),
        reply_markup=admin_review_withdraw_kb(item["withdrawal_id"]),
    )


@admin_router.callback_query(F.data.startswith("wd:"))
async def withdrawal_action(call: CallbackQuery) -> None:
    settings: Settings = call.bot.dispatcher["settings"]  # type: ignore[attr-defined]
    db: Database = call.bot.dispatcher["db"]  # type: ignore[attr-defined]
    if not _is_admin(call, settings):
        await call.answer()
        return

    _, action, wid_raw = call.data.split(":", 2)
    withdrawal_id = int(wid_raw)

    wd = await db.get_withdrawal(withdrawal_id)
    if not wd or wd["status"] != "pending":
        await call.answer("Уже обработано", show_alert=True)
        return

    if action == "paid":
        await db.set_withdrawal_status(withdrawal_id, "paid", settings.admin_id)
        await call.bot.send_message(wd["user_id"], "✅ Выплата отмечена как выполненная.")
        await call.message.edit_text((call.message.text or "") + "\n\n✅ Выплачено")

    elif action == "decline":
        await db.set_withdrawal_status(withdrawal_id, "declined", settings.admin_id)
        await db.add_balance(wd["user_id"], wd["points_spent"])  # refund
        await call.bot.send_message(wd["user_id"], "❌ Заявка на вывод отклонена. Баллы возвращены.")
        await call.message.edit_text((call.message.text or "") + "\n\n❌ Отклонено")

    await call.answer()


@admin_router.message(F.text == "👥 Пользователи")
async def users_help(message: Message, state: FSMContext) -> None:
    settings: Settings = message.bot.dispatcher["settings"]  # type: ignore[attr-defined]
    if not _is_admin(message, settings):
        return
    await state.clear()
    await message.answer("Введи ID пользователя для поиска:")


@admin_router.message(F.text.regexp(r"^\d{5,}$"))
async def users_lookup(message: Message) -> None:
    settings: Settings = message.bot.dispatcher["settings"]  # type: ignore[attr-defined]
    db: Database = message.bot.dispatcher["db"]  # type: ignore[attr-defined]
    if not _is_admin(message, settings):
        return

    user_id = int(message.text)
    u = await db.find_user(user_id)
    if not u:
        await message.answer("Пользователь не найден")
        return
    status = "Заблокирован" if u["blocked"] else "Активный"
    await message.answer(
        f"ID: {u['user_id']}\n@{u['username'] or 'без_ника'}\nБаланс: {u['balance_points']}\nСтатус: {status}"
    )


@admin_router.message(F.text == "📊 Статистика")
async def stats(message: Message) -> None:
    settings: Settings = message.bot.dispatcher["settings"]  # type: ignore[attr-defined]
    db: Database = message.bot.dispatcher["db"]  # type: ignore[attr-defined]
    if not _is_admin(message, settings):
        return

    s = await db.list_users_count()
    await message.answer(
        f"Всего пользователей: {s['total']}\nАктивных: {s['active']}\nВыплачено (заявок paid): {s['paid']}"
    )
