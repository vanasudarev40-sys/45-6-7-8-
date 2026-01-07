from __future__ import annotations

from telebot.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from .constants import BANK_OPTIONS, WITHDRAW_OPTIONS_RUB


def main_menu_kb() -> ReplyKeyboardMarkup:
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(KeyboardButton("📋 Задания"))
    kb.row(KeyboardButton("👥 Пригласить друга"))
    kb.row(KeyboardButton("✨ Фарм баллов"))
    kb.row(KeyboardButton("🎮 Мини игры"), KeyboardButton("💼 Профиль"))
    kb.row(KeyboardButton("🛒 Магазин"))
    kb.row(KeyboardButton("❓ Поддержка"))
    kb.row(KeyboardButton("🛠 Админка"))
    return kb


def boosts_kb(*, luck_available: int, insurance_next: bool, insurance_blocked: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="⚡ Ускорить фарм (24ч)", callback_data="boosts:farm"))
    kb.add(InlineKeyboardButton(text=f"🍀 Шанс + (доступно: {max(0, int(luck_available))})", callback_data="boosts:luck"))
    if insurance_blocked:
        kb.add(InlineKeyboardButton(text="🛡 Страховка: недоступна (не подряд)", callback_data="boosts:insurance_info"))
    else:
        txt = "🛡 Страховка: ВКЛ на следующую игру" if insurance_next else "🛡 Страховка: ВЫКЛ"
        kb.add(InlineKeyboardButton(text=txt, callback_data="boosts:insurance_toggle"))
        kb.add(InlineKeyboardButton(text="ℹ Страховка (правила)", callback_data="boosts:insurance_info"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def shop_main_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="👑 VIP-статус", callback_data="shop:vip"))
    kb.add(InlineKeyboardButton(text="⚡ Ускорение фарма", callback_data="shop:farm"))
    kb.add(InlineKeyboardButton(text="🚀 Бусты", callback_data="shop:boosts"))
    kb.add(InlineKeyboardButton(text="🏷 Титулы и ник", callback_data="shop:title"))
    kb.add(InlineKeyboardButton(text="😎 Эмодзи", callback_data="shop:emoji"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="shop:exit"))
    return kb


def shop_vip_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="💎 VIP на 7 дней — 299 ₽", callback_data="shop:vip:plan:7"))
    kb.add(InlineKeyboardButton(text="💎 VIP на 30 дней — 999 ₽", callback_data="shop:vip:plan:30"))
    kb.add(InlineKeyboardButton(text="💎 VIP навсегда — 2499 ₽", callback_data="shop:vip:plan:forever"))
    kb.add(InlineKeyboardButton(text="⬅ Назад в магазин", callback_data="shop:home"))
    return kb


def shop_confirm_kb(*, buy_cb: str, cancel_cb: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="✅ Купить", callback_data=buy_cb))
    kb.add(InlineKeyboardButton(text="❌ Отмена", callback_data=cancel_cb))
    return kb


def shop_vip_extend_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="➕ Продлить VIP", callback_data="shop:vip:extend"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="shop:vip"))
    return kb


def shop_vip_success_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="👤 Перейти в профиль", callback_data="shop:profile"))
    kb.add(InlineKeyboardButton(text="🛒 Вернуться в магазин", callback_data="shop:home"))
    return kb


def shop_farm_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="⚡ x2 на 24 часа — 99 ₽", callback_data="shop:farm:plan:x2_24"))
    kb.add(InlineKeyboardButton(text="🔥 x3 на 24 часа — 199 ₽", callback_data="shop:farm:plan:x3_24"))
    kb.add(InlineKeyboardButton(text="⬅ Назад в магазин", callback_data="shop:home"))
    return kb


def shop_farm_success_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="✨ Перейти к фарму", callback_data="shop:farm:go"))
    kb.add(InlineKeyboardButton(text="🛒 Вернуться в магазин", callback_data="shop:home"))
    return kb


def shop_titles_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="🎖 Выбрать готовый титул", callback_data="shop:title:ready"))
    kb.add(InlineKeyboardButton(text="✏️ Свой титул", callback_data="shop:title:custom"))
    kb.add(InlineKeyboardButton(text="🎨 Цветной ник", callback_data="shop:title:color"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="shop:home"))
    return kb


def shop_titles_ready_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="👑 Король фарма — 49 ₽", callback_data="shop:title:ready:king"))
    kb.add(InlineKeyboardButton(text="🔥 Легенда", callback_data="shop:title:ready:legend"))
    kb.add(InlineKeyboardButton(text="💎 Топ игрок", callback_data="shop:title:ready:top"))
    kb.add(InlineKeyboardButton(text="⚡ Фарм-машина", callback_data="shop:title:ready:farm"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="shop:title"))
    return kb


def shop_nick_colors_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="🔴 Красный — 99 ₽", callback_data="shop:title:color:red"))
    kb.add(InlineKeyboardButton(text="🔵 Синий", callback_data="shop:title:color:blue"))
    kb.add(InlineKeyboardButton(text="🟢 Зелёный", callback_data="shop:title:color:green"))
    kb.add(InlineKeyboardButton(text="🟣 Фиолетовый", callback_data="shop:title:color:purple"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="shop:title"))
    return kb


def shop_emoji_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="💎 Diamond Pack — 99 ₽", callback_data="shop:emoji:pack:diamond"))
    kb.add(InlineKeyboardButton(text="🔥 Fire Pack — 99 ₽", callback_data="shop:emoji:pack:fire"))
    kb.add(InlineKeyboardButton(text="👑 Royal Pack — 149 ₽", callback_data="shop:emoji:pack:royal"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="shop:home"))
    return kb


def shop_emoji_pack_kb(*, pack: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="✅ Купить", callback_data=f"shop:emoji:buy:{pack}"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="shop:emoji"))
    return kb


def shop_emoji_success_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="👤 Открыть профиль", callback_data="shop:profile"))
    kb.add(InlineKeyboardButton(text="🛒 Вернуться в магазин", callback_data="shop:home"))
    return kb


def profile_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="💸 Вывести", callback_data="profile:withdraw"))
    kb.add(InlineKeyboardButton(text="🏆 Рейтинг", callback_data="profile:rating"))
    kb.add(InlineKeyboardButton(text="📊 История", callback_data="history"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def rating_main_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.row(
        InlineKeyboardButton(text="⭐ По уровню", callback_data="rating:level"),
        InlineKeyboardButton(text="💰 По балансу", callback_data="rating:balance"),
    )
    kb.row(InlineKeyboardButton(text="⬅ Назад", callback_data="rating:back"))
    return kb


def rating_back_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.row(InlineKeyboardButton(text="⬅ Назад", callback_data="rating:back"))
    return kb


def farm_points_kb(*, can_claim: bool, wait_seconds: int, limit_reached: bool, booster_active: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    if limit_reached:
        kb.add(InlineKeyboardButton(text="🚫 Дневной лимит достигнут", callback_data="farm:limit"))
        return kb

    if can_claim:
        kb.add(InlineKeyboardButton(text="⭐ Фармить баллы", callback_data="farm:claim"))
    else:
        mm = max(0, int(wait_seconds)) // 60
        ss = max(0, int(wait_seconds)) % 60
        kb.add(InlineKeyboardButton(text=f"⏳ Подожди {mm}:{ss:02d}", callback_data="farm:wait"))

    if booster_active:
        kb.add(InlineKeyboardButton(text="⚡ Ускорение активно", callback_data="farm:booster"))
    else:
        kb.add(InlineKeyboardButton(text="⚡ Ускорить фарм", callback_data="farm:booster"))
    return kb


def minigames_menu_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="💣 Мины", callback_data="minigame:mines"))
    kb.add(InlineKeyboardButton(text="🎡 Колесо фортуны", callback_data="minigame:wheel"))
    kb.add(InlineKeyboardButton(text="🎲 Кости", callback_data="minigame:dice"))
    kb.add(InlineKeyboardButton(text="⚔ Дуэли (PvP)", callback_data="minigame:duels"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def wheel_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="100 баллов", callback_data="wheel:bet:100"))
    kb.add(InlineKeyboardButton(text="500 баллов", callback_data="wheel:bet:500"))
    kb.add(InlineKeyboardButton(text="1000 баллов", callback_data="wheel:bet:1000"))
    kb.add(InlineKeyboardButton(text="🏆 Топ колеса", callback_data="wheel:top"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def wheel_top_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.row(
        InlineKeyboardButton(text="🥇 По выигрышам", callback_data="wheel:top:total"),
        InlineKeyboardButton(text="🎲 По спинам", callback_data="wheel:top:rolls"),
    )
    kb.add(InlineKeyboardButton(text="💎 Крупнейший выигрыш", callback_data="wheel:top:best"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="minigame:wheel"))
    return kb


def dice_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="🎲 Ставка 100", callback_data="dice:bet:100"))
    kb.add(InlineKeyboardButton(text="🎲 Ставка 500", callback_data="dice:bet:500"))
    kb.add(InlineKeyboardButton(text="🎲 Ставка 1000", callback_data="dice:bet:1000"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def duels_main_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="⚔ Создать дуэль", callback_data="duel:create"))
    kb.add(InlineKeyboardButton(text="🔍 Найти дуэль", callback_data="duel:find"))
    kb.add(InlineKeyboardButton(text="👥 Играть с другом", callback_data="duel:friend"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def duel_stake_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    for amount in (200, 500, 1000):
        kb.add(InlineKeyboardButton(text=f"Ставка {amount}", callback_data=f"duel:stake:{amount}"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="duel:menu"))
    return kb


def duel_type_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="🎲 Кубики", callback_data="duel:type:dice"))
    kb.add(InlineKeyboardButton(text="✊✋✌ КНБ", callback_data="duel:type:rps"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="duel:menu"))
    return kb


def duel_rps_kb(duel_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="✊ Камень", callback_data=f"duel:rps:{duel_id}:rock"))
    kb.add(InlineKeyboardButton(text="✌ Ножницы", callback_data=f"duel:rps:{duel_id}:scissors"))
    kb.add(InlineKeyboardButton(text="✋ Бумага", callback_data=f"duel:rps:{duel_id}:paper"))
    return kb


def duel_rematch_offer_kb(duel_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="♻️ Предложить сыграть снова", callback_data=f"duel:rematch_offer:{duel_id}"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="duel:menu"))
    return kb


def duel_rematch_answer_kb(duel_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="✅ Согласиться", callback_data=f"duel:rematch_accept:{duel_id}"))
    kb.add(InlineKeyboardButton(text="❌ Отказаться", callback_data=f"duel:rematch_decline:{duel_id}"))
    return kb


def duel_rematch_stake_kb(duel_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    for amount in (200, 500, 1000):
        kb.add(InlineKeyboardButton(text=f"Ставка {amount}", callback_data=f"duel:rematch_stake:{duel_id}:{amount}"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="duel:menu"))
    return kb


def duel_rematch_opponent_choice_kb(duel_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="🔁 Поменять ставку", callback_data=f"duel:rematch_change:{duel_id}"))
    kb.add(InlineKeyboardButton(text="✅ Согласен", callback_data=f"duel:rematch_confirm:{duel_id}"))
    kb.add(InlineKeyboardButton(text="🚫 Прекратить игру", callback_data=f"duel:rematch_stop:{duel_id}"))
    return kb


def mines_params_kb(size: int | None, mines: int | None, bet: int | None) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    size_txt = f"{size}×{size}" if size else "выбрать"
    mines_txt = str(mines) if mines else "выбрать"
    bet_txt = str(bet) if bet else "выбрать"

    kb.add(InlineKeyboardButton(text=f"📐 Размер поля: {size_txt}", callback_data="mines:pick_size"))
    kb.add(InlineKeyboardButton(text=f"💣 Количество мин: {mines_txt}", callback_data="mines:pick_mines"))
    kb.add(InlineKeyboardButton(text=f"💰 Ставка: {bet_txt}", callback_data="mines:pick_bet"))
    kb.add(InlineKeyboardButton(text="▶️ Начать игру", callback_data="mines:confirm"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def mines_size_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="3×3", callback_data="mines:size:3"))
    kb.add(InlineKeyboardButton(text="6×6", callback_data="mines:size:6"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="mines:params"))
    return kb


def mines_mines_kb(size: int | None) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    if size == 3:
        options = [1, 2, 3, 4, 5]
    elif size == 6:
        options = [3, 5, 8, 12, 16, 20]
    else:
        options = [1, 3, 5]
    for m in options:
        kb.add(InlineKeyboardButton(text=str(m), callback_data=f"mines:mines:{m}"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="mines:params"))
    return kb


def mines_bet_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    for b in [50, 100, 250, 500]:
        kb.add(InlineKeyboardButton(text=str(b), callback_data=f"mines:bet:{b}"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="mines:params"))
    return kb


def mines_confirm_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="▶️ Начать игру", callback_data="mines:begin"))
    kb.add(InlineKeyboardButton(text="⬅ Изменить параметры", callback_data="mines:params"))
    return kb


def mines_field_kb(
    *,
    size: int,
    opened_cells: set[int],
    mine_cell: int | None = None,
    mine_cells: set[int] | None = None,
    show_cashout: bool = False,
    disabled: bool = False,
    reveal: bool = False,
) -> InlineKeyboardMarkup:
    total = int(size) * int(size)
    kb = InlineKeyboardMarkup()
    cols = int(size)
    row: list[InlineKeyboardButton] = []
    for i in range(1, total + 1):
        if reveal:
            if mine_cells and i in mine_cells:
                txt = "💣"
            elif i in opened_cells:
                txt = "💎"
            else:
                txt = "◽"
            cb = "noop"
        else:
            if mine_cell == i:
                txt = "💣"
                cb = "noop"
            elif i in opened_cells:
                txt = "💎"
                cb = "noop"
            else:
                txt = f"{i:02d}"
                cb = "noop" if disabled else f"mines:cell:{i}"
        row.append(InlineKeyboardButton(text=txt, callback_data=cb))
        if len(row) == cols:
            kb.row(*row)
            row = []
    if row:
        kb.row(*row)

    if show_cashout and not reveal:
        kb.add(InlineKeyboardButton(text="💰 Забрать выигрыш", callback_data=("noop" if disabled else "mines:cashout")))
    return kb


def tasks_menu_kb(sub_reward: int, tiktok_reward: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text=f"📢 Подписка на канал – +{sub_reward} баллов", callback_data="taskcode:channel"))
    kb.add(InlineKeyboardButton(text=f"📝 TikTok — комментарий – +{tiktok_reward} баллов", callback_data="taskcode:tiktok"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def channel_task_kb(channel_url: str | None, show_subscribe: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    if show_subscribe and channel_url:
        kb.add(InlineKeyboardButton(text="🔴 Подписаться", url=channel_url))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def repeat_offer_kb(task_code: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.row(
        InlineKeyboardButton(text="🔁 Выполнить повторно", callback_data=f"repeat:{task_code}"),
        InlineKeyboardButton(text="❌ Отказаться", callback_data=f"repeat:no:{task_code}"),
    )
    return kb


def tiktok_task_kb(state: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    if state == "available":
        kb.add(InlineKeyboardButton(text="📝 Получить текст для комментария", callback_data="tiktok:text"))
        kb.add(InlineKeyboardButton(text="📸 Отправить скрин", callback_data="tiktok:sendproof"))
        kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
        return kb

    if state == "pending":
        kb.add(InlineKeyboardButton(text="🕒 В обработке", callback_data="noop"))
        kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
        return kb

    if state == "completed":
        kb.add(InlineKeyboardButton(text="✅ Выполнено", callback_data="noop"))
        kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
        return kb

    # repeat_offer or refused
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def back_inline_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def points_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="📊 История", callback_data="history"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def withdraw_menu_kb(can_withdraw_30: bool, can_withdraw_50: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    if can_withdraw_30:
        kb.add(InlineKeyboardButton(text="💸 Вывести 30₽", callback_data=f"withdraw:{WITHDRAW_OPTIONS_RUB[0]}"))
    if can_withdraw_50:
        kb.add(InlineKeyboardButton(text="💸 Вывести 50₽", callback_data=f"withdraw:{WITHDRAW_OPTIONS_RUB[1]}"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def banks_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    for i, b in enumerate(BANK_OPTIONS):
        kb.add(InlineKeyboardButton(text=b, callback_data=f"bank:{i}"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def confirm_withdraw_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="✅ Подтвердить", callback_data="withdraw:confirm"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def invite_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="🔗 Получить ссылку", callback_data="invite:link"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def support_kb(admin_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="📜 Правила", callback_data="support:rules"))
    kb.add(InlineKeyboardButton(text="✉ Связаться с админом", url=f"tg://user?id={admin_id}"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb


def admin_menu_kb() -> ReplyKeyboardMarkup:
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(KeyboardButton("👤 Пользователи"), KeyboardButton("📸 Проверка заданий"))
    kb.row(KeyboardButton("💸 Выводы"), KeyboardButton("📊 Статистика"))
    kb.row(KeyboardButton("⬅ Выйти из админки"))
    return kb


def admin_review_submission_kb(submission_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.row(
        InlineKeyboardButton(text="✅ Всё ок", callback_data=f"sub:ok:{submission_id}"),
        InlineKeyboardButton(text="❌ Не выполнено", callback_data=f"sub:bad:{submission_id}"),
    )
    kb.add(InlineKeyboardButton(text="🚫 Заблокировать", callback_data=f"sub:block:{submission_id}"))
    return kb


def admin_review_withdraw_kb(withdrawal_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.row(
        InlineKeyboardButton(text="✅ Выплачено", callback_data=f"wd:paid:{withdrawal_id}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"wd:decline:{withdrawal_id}"),
    )
    return kb


def admin_add_task_type_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(text="📱 TikTok — комментарий", callback_data="addtask:type:tiktok_comment"))
    kb.add(InlineKeyboardButton(text="📢 Подписка на канал", callback_data="addtask:type:channel_subscribe"))
    kb.add(InlineKeyboardButton(text="⬅ Назад", callback_data="back"))
    return kb
