from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from ..config import Settings
from ..constants import MIN_WITHDRAW_POINTS, POINTS_PER_RUB, REFERRAL_BONUS_POINTS, WITHDRAW_OPTIONS_RUB, BANK_OPTIONS
from ..db import Database
from ..keyboards import (
    back_inline_kb,
    invite_kb,
    main_menu_kb,
    points_kb,
    support_kb,
    task_detail_kb,
    tasks_list_kb,
    withdraw_menu_kb,
    banks_kb,
    confirm_withdraw_kb,
)
from ..states import UserStates, WithdrawStates

user_router = Router()


def _parse_start_ref(payload: str | None) -> int | None:
    if not payload:
        return None
    if payload.startswith("ref_"):
        try:
            return int(payload.split("ref_", 1)[1])
        except ValueError:
            return None
    return None


@user_router.message(CommandStart(deep_link=True))
async def start_with_payload(message: Message, command: CommandStart, state: FSMContext) -> None:
    settings: Settings = message.bot.dispatcher["settings"]  # type: ignore[attr-defined]
    db: Database = message.bot.dispatcher["db"]  # type: ignore[attr-defined]

    inviter = _parse_start_ref(command.args)
    await db.ensure_user(message.from_user.id, message.from_user.username, inviter)

    if await db.is_blocked(message.from_user.id):
        await message.answer("Ваш аккаунт заблокирован.")
        return

    await state.clear()
    await message.answer("Главное меню:", reply_markup=main_menu_kb())


@user_router.message(CommandStart())
async def start(message: Message, state: FSMContext) -> None:
    db: Database = message.bot.dispatcher["db"]  # type: ignore[attr-defined]

    await db.ensure_user(message.from_user.id, message.from_user.username, None)

    if await db.is_blocked(message.from_user.id):
        await message.answer("Ваш аккаунт заблокирован.")
        return

    await state.clear()
    await message.answer("Главное меню:", reply_markup=main_menu_kb())


@user_router.message(F.text == "📋 Задания")
async def tasks(message: Message) -> None:
    db: Database = message.bot.dispatcher["db"]  # type: ignore[attr-defined]
    if await db.is_blocked(message.from_user.id):
        await message.answer("Ваш аккаунт заблокирован.")
        return

    tasks = await db.list_active_tasks()
    data = [{"id": t.id, "title": t.title, "reward": t.reward_points} for t in tasks]
    await message.answer("Доступные задания:", reply_markup=tasks_list_kb(data))


@user_router.callback_query(F.data == "tasks:refresh")
async def tasks_refresh(call: CallbackQuery) -> None:
    db: Database = call.bot.dispatcher["db"]  # type: ignore[attr-defined]
    tasks = await db.list_active_tasks()
    data = [{"id": t.id, "title": t.title, "reward": t.reward_points} for t in tasks]
    await call.message.edit_text("Доступные задания:")
    await call.message.edit_reply_markup(reply_markup=tasks_list_kb(data))
    await call.answer()


@user_router.callback_query(F.data.startswith("task:"))
async def task_open(call: CallbackQuery) -> None:
    db: Database = call.bot.dispatcher["db"]  # type: ignore[attr-defined]
    task_id = int(call.data.split(":", 1)[1])
    task = await db.get_task(task_id)
    if not task:
        await call.answer("Задание не найдено", show_alert=True)
        return

    await call.message.edit_text(task.description)
    await call.message.edit_reply_markup(reply_markup=task_detail_kb(task_id, has_text=bool(task.comment_text)))
    await call.answer()


@user_router.callback_query(F.data.startswith("tasktext:"))
async def task_text(call: CallbackQuery) -> None:
    db: Database = call.bot.dispatcher["db"]  # type: ignore[attr-defined]
    task_id = int(call.data.split(":", 1)[1])
    task = await db.get_task(task_id)
    if not task or not task.comment_text:
        await call.answer("Текст не задан", show_alert=True)
        return
    await call.message.answer(task.comment_text)
    await call.answer()


@user_router.callback_query(F.data.startswith("sendproof:"))
async def send_proof(call: CallbackQuery, state: FSMContext) -> None:
    task_id = int(call.data.split(":", 1)[1])
    await state.set_state(UserStates.waiting_proof_task_id)
    await state.update_data(task_id=task_id)
    await call.message.answer("Отправь скриншот (фото) одним сообщением.")
    await call.answer()


@user_router.message(UserStates.waiting_proof_task_id, F.photo)
async def proof_received(message: Message, state: FSMContext) -> None:
    settings: Settings = message.bot.dispatcher["settings"]  # type: ignore[attr-defined]
    db: Database = message.bot.dispatcher["db"]  # type: ignore[attr-defined]

    if await db.is_blocked(message.from_user.id):
        await message.answer("Ваш аккаунт заблокирован.")
        return

    data = await state.get_data()
    task_id = int(data.get("task_id"))

    photo = message.photo[-1]
    submission_id = await db.create_submission(message.from_user.id, task_id, photo.file_id)

    await state.clear()

    await message.answer(
        "🕒 Скрин получен.\nОн отправлен на проверку.\nПроверка до 24 часов.",
        reply_markup=main_menu_kb(),
    )

    await message.bot.send_photo(
        chat_id=settings.admin_id,
        photo=photo.file_id,
        caption=f"📩 Проверка задания\n\n👤 @{message.from_user.username or 'без_ника'} (ID {message.from_user.id})\n🎯 Task ID: {task_id}\n🆔 Submission: {submission_id}",
    )


@user_router.message(UserStates.waiting_proof_task_id)
async def proof_wrong(message: Message) -> None:
    await message.answer("Нужно отправить именно фото (скриншот).")


@user_router.message(F.text == "💰 Баллы")
async def points(message: Message) -> None:
    db: Database = message.bot.dispatcher["db"]  # type: ignore[attr-defined]
    if await db.is_blocked(message.from_user.id):
        await message.answer("Ваш аккаунт заблокирован.")
        return

    balance = await db.get_balance(message.from_user.id)
    need = max(0, MIN_WITHDRAW_POINTS - balance)
    await message.answer(
        f"Ваш баланс: {balance} баллов\nДо вывода: {need} баллов",
        reply_markup=points_kb(),
    )


@user_router.message(F.text == "💸 Вывод")
async def withdraw(message: Message, state: FSMContext) -> None:
    db: Database = message.bot.dispatcher["db"]  # type: ignore[attr-defined]
    if await db.is_blocked(message.from_user.id):
        await message.answer("Ваш аккаунт заблокирован.")
        return

    await state.clear()

    balance = await db.get_balance(message.from_user.id)
    can_30 = balance >= WITHDRAW_OPTIONS_RUB[0] * POINTS_PER_RUB
    can_50 = balance >= WITHDRAW_OPTIONS_RUB[1] * POINTS_PER_RUB

    text = "Минимум для вывода: 3000 баллов (30₽)"
    await message.answer(text, reply_markup=withdraw_menu_kb(can_30, can_50))


@user_router.callback_query(F.data.startswith("withdraw:"))
async def withdraw_choose(call: CallbackQuery, state: FSMContext) -> None:
    payload = call.data.split(":", 1)[1]
    if payload == "confirm":
        await call.answer()
        return

    amount_rub = int(payload)
    await state.set_state(WithdrawStates.choosing_bank)
    await state.update_data(amount_rub=amount_rub)
    await call.message.edit_text("Выбор банка:")
    await call.message.edit_reply_markup(reply_markup=banks_kb())
    await call.answer()


@user_router.callback_query(WithdrawStates.choosing_bank, F.data.startswith("bank:"))
async def withdraw_bank(call: CallbackQuery, state: FSMContext) -> None:
    idx = int(call.data.split(":", 1)[1])
    bank = BANK_OPTIONS[idx]
    await state.update_data(bank=bank)
    await state.set_state(WithdrawStates.entering_requisites)
    await call.message.answer("Введи реквизиты (номер карты/телефон):")
    await call.answer()


@user_router.message(WithdrawStates.entering_requisites, F.text)
async def withdraw_requisites(message: Message, state: FSMContext) -> None:
    await state.update_data(requisites=message.text.strip())
    data = await state.get_data()
    amount_rub = int(data["amount_rub"])
    bank = str(data["bank"])

    await state.set_state(WithdrawStates.confirming)
    await message.answer(
        f"Подтверди заявку:\n\n💰 {amount_rub}₽\n🏦 {bank}\n📱 {data['requisites']}",
        reply_markup=confirm_withdraw_kb(),
    )


@user_router.callback_query(WithdrawStates.confirming, F.data == "withdraw:confirm")
async def withdraw_confirm(call: CallbackQuery, state: FSMContext) -> None:
    settings: Settings = call.bot.dispatcher["settings"]  # type: ignore[attr-defined]
    db: Database = call.bot.dispatcher["db"]  # type: ignore[attr-defined]

    if await db.is_blocked(call.from_user.id):
        await call.message.answer("Ваш аккаунт заблокирован.")
        await call.answer()
        return

    data = await state.get_data()
    amount_rub = int(data["amount_rub"])
    bank = str(data["bank"])
    requisites = str(data["requisites"])
    points_spent = amount_rub * POINTS_PER_RUB

    balance = await db.get_balance(call.from_user.id)
    if balance < points_spent:
        await call.answer("Недостаточно баллов", show_alert=True)
        return

    await db.add_balance(call.from_user.id, -points_spent)
    wd_id = await db.create_withdrawal(call.from_user.id, amount_rub, points_spent, bank, requisites)

    await state.clear()

    await call.message.answer("📩 Заявка на вывод отправлена администратору.", reply_markup=main_menu_kb())

    await call.bot.send_message(
        chat_id=settings.admin_id,
        text=(
            f"💸 Заявка на вывод\n\n"
            f"👤 @{call.from_user.username or 'без_ника'} (ID {call.from_user.id})\n"
            f"💰 {amount_rub}₽\n🏦 {bank}\n📱 {requisites}\n\n🆔 Withdrawal: {wd_id}"
        ),
    )

    await call.answer()


@user_router.message(F.text == "🎁 Пригласить друга")
async def invite(message: Message) -> None:
    if await (message.bot.dispatcher["db"]).is_blocked(message.from_user.id):  # type: ignore[attr-defined]
        await message.answer("Ваш аккаунт заблокирован.")
        return

    await message.answer(
        "Пригласи друга и получи 5₽ (после выполнения условий)",
        reply_markup=invite_kb(),
    )


@user_router.callback_query(F.data == "invite:link")
async def invite_link(call: CallbackQuery) -> None:
    settings: Settings = call.bot.dispatcher["settings"]  # type: ignore[attr-defined]
    bot_username = settings.bot_username
    if not bot_username:
        await call.answer("Укажи BOT_USERNAME в .env", show_alert=True)
        return

    link = f"https://t.me/{bot_username}?start=ref_{call.from_user.id}"
    await call.message.answer(f"Твоя ссылка:\n{link}")
    await call.answer()


@user_router.message(F.text == "👤 Профиль")
async def profile(message: Message) -> None:
    db: Database = message.bot.dispatcher["db"]  # type: ignore[attr-defined]
    prof = await db.get_profile(message.from_user.id)

    level = "Активный" if prof["blocked"] == 0 else "Заблокирован"
    await message.answer(
        f"ID: {prof['user_id']}\n"
        f"Уровень: {level}\n"
        f"Выполнено заданий: {prof['completed_tasks']}\n"
        f"Приглашено друзей: {prof['referrals_count']}",
        reply_markup=main_menu_kb(),
    )


@user_router.message(F.text == "❓ Поддержка")
async def support(message: Message) -> None:
    settings: Settings = message.bot.dispatcher["settings"]  # type: ignore[attr-defined]
    await message.answer("Поддержка:", reply_markup=support_kb(settings.admin_id))


@user_router.callback_query(F.data == "support:rules")
async def rules(call: CallbackQuery) -> None:
    await call.message.answer(
        "Правила:\n1) Не спамить.\n2) Скрин должен быть читаемым.\n3) Обман = блокировка.",
        reply_markup=back_inline_kb(),
    )
    await call.answer()


@user_router.callback_query(F.data.in_({"back", "tasks:back"}))
async def back(call: CallbackQuery) -> None:
    await call.message.answer("Главное меню:", reply_markup=main_menu_kb())
    await call.answer()
