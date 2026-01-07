from __future__ import annotations

import datetime as dt
import math
import sqlite3
import threading
from dataclasses import dataclass


@dataclass
class Task:
    id: int
    code: str
    title: str
    description: str
    reward_points: int
    active: int
    comment_text: str | None


class Database:
    def __init__(self, path: str) -> None:
        self._path = path
        self._lock = threading.Lock()

        # XP/Level system (spec 1.1):
        # XP = all points ever received (lifetime), never decreases.
        # Tiers are derived from XP thresholds.
        self._xp_thresholds: list[tuple[int, str]] = [
            (0, "🥉 Новичок"),
            (1_000, "🥈 Игрок"),
            (5_000, "🥇 Профи"),
            (20_000, "💎 VIP"),
        ]

    def rank_for_level(self, level: int) -> str:
        level = int(level)
        if level <= 0:
            return "🥉 Bronze"
        if 1 <= level <= 5:
            return "🥉 Bronze"
        if 6 <= level <= 10:
            return "🥈 Silver"
        if 11 <= level <= 20:
            return "🥇 Gold"
        return "💎 Diamond"

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute("PRAGMA busy_timeout = 30000")
        except Exception:
            pass
        return conn

    def init(self) -> None:
        with self._lock, self._connect() as db:

            def _has_column(table: str, column: str) -> bool:
                rows = db.execute(f"PRAGMA table_info({table})").fetchall()
                return any(str(r[1]) == column for r in rows)

            def _ensure_column(table: str, column: str, ddl: str) -> None:
                if _has_column(table, column):
                    return
                db.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")

            db.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    balance_points INTEGER NOT NULL DEFAULT 0,
                    completed_tasks INTEGER NOT NULL DEFAULT 0,
                    invited_by INTEGER,
                    referrals_count INTEGER NOT NULL DEFAULT 0,
                    level INTEGER NOT NULL DEFAULT 1,
                    experience INTEGER NOT NULL DEFAULT 0,
                    blocked INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )

            # Migrate existing DBs (created before level system)
            _ensure_column("users", "level", "level INTEGER NOT NULL DEFAULT 1")
            _ensure_column("users", "experience", "experience INTEGER NOT NULL DEFAULT 0")

            # VIP (paid status)
            _ensure_column("users", "vip_until", "vip_until INTEGER NOT NULL DEFAULT 0")

            # Shop cosmetics
            _ensure_column("users", "custom_title", "custom_title TEXT")
            _ensure_column("users", "nick_color", "nick_color TEXT")
            _ensure_column("users", "emoji_pack", "emoji_pack TEXT")

            # Boosters / insurance
            _ensure_column("users", "mines_luck_boosts", "mines_luck_boosts INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "mines_insurance_block", "mines_insurance_block INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "mines_insurance_next", "mines_insurance_next INTEGER NOT NULL DEFAULT 0")

            # Migrate existing DBs (farm points system)
            _ensure_column("users", "last_farm_time", "last_farm_time INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "farm_streak_days", "farm_streak_days INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "farm_streak_last_date", "farm_streak_last_date TEXT")
            _ensure_column("users", "farm_booster_until", "farm_booster_until INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "farm_booster_mult", "farm_booster_mult INTEGER NOT NULL DEFAULT 2")
            _ensure_column("users", "farm_daily_date", "farm_daily_date TEXT")
            _ensure_column("users", "farm_daily_points", "farm_daily_points INTEGER NOT NULL DEFAULT 0")

            # New mini-games: wheel of fortune & dice
            _ensure_column("users", "wheel_last_spin_date", "wheel_last_spin_date TEXT")
            _ensure_column("users", "wheel_free_spins_used", "wheel_free_spins_used INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "wheel_streak_days", "wheel_streak_days INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "wheel_hour_ts", "wheel_hour_ts INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "wheel_games_in_hour", "wheel_games_in_hour INTEGER NOT NULL DEFAULT 0")
            # Wheel stats for leaderboards
            _ensure_column("users", "wheel_total_win", "wheel_total_win INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "wheel_rolls", "wheel_rolls INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "wheel_best_win", "wheel_best_win INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "wheel_week_start_ts", "wheel_week_start_ts INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "wheel_week_win", "wheel_week_win INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "wheel_week_rolls", "wheel_week_rolls INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "wheel_week_best", "wheel_week_best INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "dice_hour_ts", "dice_hour_ts INTEGER NOT NULL DEFAULT 0")
            _ensure_column("users", "dice_games_in_hour", "dice_games_in_hour INTEGER NOT NULL DEFAULT 0")

            db.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    reward_points INTEGER NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    comment_text TEXT
                )
                """
            )

            # Indexes for performance at scale
            db.execute("CREATE INDEX IF NOT EXISTS idx_submissions_status_id ON submissions(status, submission_id)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_withdrawals_status_id ON withdrawals(status, withdrawal_id)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_user_tasks_task_status_updated ON user_tasks(task_id, status, updated_at)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_users_invited_by ON users(invited_by)")

            # tasks.code: prefer uniqueness (safe migration if DB has no duplicates)
            try:
                dup = db.execute(
                    "SELECT code, COUNT(*) c FROM tasks GROUP BY code HAVING c > 1 LIMIT 1"
                ).fetchone()
                if not dup:
                    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_code_unique ON tasks(code)")
                else:
                    db.execute("CREATE INDEX IF NOT EXISTS idx_tasks_code ON tasks(code)")
            except Exception:
                # If something is off (e.g., old sqlite), do not fail startup.
                pass

            db.execute(
                """
                CREATE TABLE IF NOT EXISTS user_tasks (
                    user_id INTEGER NOT NULL,
                    task_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'new',
                    repeat_used INTEGER NOT NULL DEFAULT 0,
                    reward_credited INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(user_id, task_id),
                    FOREIGN KEY(user_id) REFERENCES users(user_id),
                    FOREIGN KEY(task_id) REFERENCES tasks(task_id)
                )
                """
            )

            db.execute(
                """
                CREATE TABLE IF NOT EXISTS submissions (
                    submission_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    task_id INTEGER NOT NULL,
                    photo_file_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    reviewed_at TEXT,
                    reviewer_id INTEGER,
                    FOREIGN KEY(user_id) REFERENCES users(user_id),
                    FOREIGN KEY(task_id) REFERENCES tasks(task_id)
                )
                """
            )

            db.execute(
                """
                CREATE TABLE IF NOT EXISTS withdrawals (
                    withdrawal_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    amount_rub INTEGER NOT NULL,
                    points_spent INTEGER NOT NULL,
                    bank TEXT NOT NULL,
                    requisites TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    reviewed_at TEXT,
                    reviewer_id INTEGER,
                    FOREIGN KEY(user_id) REFERENCES users(user_id)
                )
                """
            )

            db.execute(
                """
                CREATE TABLE IF NOT EXISTS referral_rewards (
                    invitee_id INTEGER PRIMARY KEY,
                    inviter_id INTEGER NOT NULL,
                    rewarded INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )

            # Level system tables
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS level_rewards (
                    user_id INTEGER NOT NULL,
                    level INTEGER NOT NULL,
                    claimed INTEGER NOT NULL DEFAULT 0,
                    claimed_at TEXT,
                    PRIMARY KEY (user_id, level),
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                )
                """
            )

            db.execute(
                """
                CREATE TABLE IF NOT EXISTS experience_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    amount INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    description TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                )
                """
            )

            db.execute(
                """
                CREATE TABLE IF NOT EXISTS achievements (
                    achievement_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    icon TEXT DEFAULT '🏆',
                    reward_points INTEGER DEFAULT 0,
                    reward_experience INTEGER DEFAULT 0,
                    requirement_type TEXT NOT NULL,
                    requirement_value INTEGER NOT NULL,
                    hidden INTEGER DEFAULT 0
                )
                """
            )

            db.execute(
                """
                CREATE TABLE IF NOT EXISTS user_achievements (
                    user_id INTEGER NOT NULL,
                    achievement_id INTEGER NOT NULL,
                    unlocked_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, achievement_id),
                    FOREIGN KEY (user_id) REFERENCES users(user_id),
                    FOREIGN KEY (achievement_id) REFERENCES achievements(achievement_id)
                )
                """
            )

            # Seed base achievements (idempotent)
            base_achievements = [
                ("first_task", "Первые шаги", "Выполните первое задание", "🌟", 50, 100, "tasks_completed", 1, 0),
                ("five_tasks", "Активист", "Выполните 5 заданий", "⭐", 100, 250, "tasks_completed", 5, 0),
                ("ten_tasks", "Трудяга", "Выполните 10 заданий", "💫", 200, 500, "tasks_completed", 10, 0),
                ("first_referral", "Пригласитель", "Пригласите первого друга", "🤝", 100, 200, "referrals_count", 1, 0),
                ("five_referrals", "Популярный", "Пригласите 5 друзей", "👥", 300, 500, "referrals_count", 5, 0),
                ("level_5", "Новичок", "Достигните 5 уровня", "📊", 150, 0, "level", 5, 0),
                ("level_10", "Опытный", "Достигните 10 уровня", "📈", 300, 0, "level", 10, 0),
                ("level_20", "Мастер", "Достигните 20 уровня", "🎯", 500, 0, "level", 20, 0),
                ("points_1000", "Богач", "Накопите 1000 баллов", "💰", 200, 300, "balance_points", 1000, 0),
                ("points_5000", "Магнат", "Накопите 5000 баллов", "💎", 500, 750, "balance_points", 5000, 0),
            ]
            for ach in base_achievements:
                db.execute(
                    """
                    INSERT OR IGNORE INTO achievements
                    (code, title, description, icon, reward_points, reward_experience, requirement_type, requirement_value, hidden)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    ach,
                )

            db.execute(
                """
                CREATE TABLE IF NOT EXISTS duels (
                    duel_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT UNIQUE NOT NULL,
                    creator_id INTEGER NOT NULL,
                    opponent_id INTEGER,
                    stake INTEGER NOT NULL,
                    game_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    creator_choice TEXT,
                    opponent_choice TEXT,
                    creator_roll INTEGER,
                    opponent_roll INTEGER,
                    winner_id INTEGER,
                    created_at TEXT NOT NULL,
                    joined_at TEXT,
                    resolved_at TEXT
                )
                """
            )

    def level_from_xp(self, xp: int) -> int:
        xp = int(xp)
        if xp >= 20_000:
            return 4
        if xp >= 5_000:
            return 3
        if xp >= 1_000:
            return 2
        return 1

    def get_level_title(self, level: int) -> str:
        level = int(level)
        if level <= 1:
            return "🥉 Новичок"
        if level == 2:
            return "🥈 Игрок"
        if level == 3:
            return "🥇 Профи"
        return "💎 VIP"

    def next_xp_threshold(self, level: int) -> int | None:
        level = int(level)
        if level <= 1:
            return 1_000
        if level == 2:
            return 5_000
        if level == 3:
            return 20_000
        return None

    def _award_achievements_in_conn(self, db: sqlite3.Connection, user_id: int, *, now: str) -> list[dict]:
        """Awards achievements that are satisfied.

        Important: XP is derived from points, so we only apply reward_points.
        reward_experience is ignored.
        """

        unlocked: list[dict] = []
        # Allow chaining (an achievement reward can enable another)
        for _ in range(5):
            stats = db.execute(
                "SELECT level, experience, balance_points, completed_tasks, referrals_count FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not stats:
                break

            user_stats = {
                "level": int(stats[0] or 1),
                "experience": int(stats[1] or 0),
                "balance_points": int(stats[2] or 0),
                "tasks_completed": int(stats[3] or 0),
                "referrals_count": int(stats[4] or 0),
            }

            all_ach = db.execute(
                "SELECT achievement_id, code, title, description, icon, reward_points, reward_experience, requirement_type, requirement_value, hidden FROM achievements"
            ).fetchall()
            unlocked_rows = db.execute(
                "SELECT achievement_id FROM user_achievements WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            unlocked_ids = {int(r[0]) for r in unlocked_rows}

            newly: list[dict] = []
            bonus_points_total = 0
            for a in all_ach:
                ach_id = int(a[0])
                if ach_id in unlocked_ids:
                    continue
                req_type = str(a[7])
                req_value = int(a[8])
                current_value = int(user_stats.get(req_type, 0))
                if current_value < req_value:
                    continue

                cur = db.execute(
                    "INSERT OR IGNORE INTO user_achievements(user_id, achievement_id, unlocked_at) VALUES(?, ?, ?)",
                    (user_id, ach_id, now),
                )
                if int(cur.rowcount or 0) != 1:
                    continue

                reward_points = int(a[5] or 0)
                bonus_points_total += reward_points
                newly.append(
                    {
                        "code": str(a[1]),
                        "title": str(a[2]),
                        "description": str(a[3]),
                        "icon": str(a[4] or "🏆"),
                        "reward_points": reward_points,
                    }
                )

            if not newly:
                break

            unlocked.extend(newly)
            if bonus_points_total > 0:
                xp_after = int(user_stats["experience"]) + int(bonus_points_total)
                lvl_after = self.level_from_xp(xp_after)
                db.execute(
                    "UPDATE users SET balance_points = balance_points + ?, experience = experience + ?, level = ? WHERE user_id = ?",
                    (int(bonus_points_total), int(bonus_points_total), int(lvl_after), user_id),
                )
                try:
                    db.execute(
                        "INSERT INTO experience_history(user_id, amount, source, description, created_at) VALUES(?, ?, ?, ?, ?)",
                        (user_id, int(bonus_points_total), "achievement_points", None, now),
                    )
                except Exception:
                    pass

        return unlocked

    # --- Farm points system ---

    def get_farm_state(self, user_id: int) -> dict | None:
        with self._lock, self._connect() as db:
            row = db.execute(
                """
                SELECT
                    balance_points,
                    blocked,
                    level,
                    experience,
                    last_farm_time,
                    farm_streak_days,
                    farm_streak_last_date,
                    farm_booster_until,
                    farm_daily_date,
                    farm_daily_points
                FROM users
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
            return dict(row) if row else None

    def count_active_referrals(self, inviter_id: int) -> int:
        """Active referral = referred user not blocked and has completed at least 1 task."""
        with self._lock, self._connect() as db:
            row = db.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM users
                WHERE invited_by = ?
                  AND blocked = 0
                  AND completed_tasks > 0
                """,
                (inviter_id,),
            ).fetchone()
            return int(row["cnt"] or 0) if row else 0

    def try_claim_farm_points(
        self,
        user_id: int,
        *,
        now_ts: int,
        cooldown_seconds: int,
        base_reward: int,
        daily_limit: int,
        referral_bonus_per_active: int,
        streak_bonus_map: dict[int, int],
        booster_multiplier: int,
    ) -> dict:
        """Atomically attempts to claim farm points.

        Returns dict with keys:
          ok(bool), reason(str), wait_seconds(int), awarded(int), streak_days(int), daily_used(int), daily_left(int), booster_active(bool)
        """

        now_ts = int(now_ts)
        cooldown_seconds = int(cooldown_seconds)
        base_reward = int(base_reward)
        daily_limit = int(daily_limit)
        referral_bonus_per_active = int(referral_bonus_per_active)
        booster_multiplier = int(booster_multiplier)
        today = dt.datetime.utcfromtimestamp(now_ts).date()

        with self._lock, self._connect() as db:
            row = db.execute(
                """
                SELECT
                    balance_points,
                    blocked,
                    last_farm_time,
                    farm_streak_days,
                    farm_streak_last_date,
                    farm_booster_until,
                    farm_booster_mult,
                    vip_until,
                    farm_daily_date,
                    farm_daily_points
                FROM users
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
            if not row:
                return {"ok": False, "reason": "no_user"}

            if int(row["blocked"] or 0) == 1:
                return {"ok": False, "reason": "blocked"}

            old_xp = int(row["experience"] or 0)
            old_level = self.level_from_xp(old_xp)

            balance = int(row["balance_points"] or 0)
            if balance < 0:
                return {"ok": False, "reason": "negative_balance"}

            last_farm = int(row["last_farm_time"] or 0)
            elapsed = now_ts - last_farm
            if last_farm and elapsed < cooldown_seconds:
                return {"ok": False, "reason": "cooldown", "wait_seconds": int(cooldown_seconds - elapsed)}

            # Daily limit reset
            daily_date_raw = row["farm_daily_date"]
            daily_points = int(row["farm_daily_points"] or 0)
            if not daily_date_raw or str(daily_date_raw) != str(today):
                daily_points = 0

            if daily_points >= daily_limit:
                return {"ok": False, "reason": "daily_limit", "daily_used": daily_points, "daily_left": 0}

            # Streak update
            streak_days = int(row["farm_streak_days"] or 0)
            streak_last_raw = row["farm_streak_last_date"]
            streak_last_date: dt.date | None
            if streak_last_raw:
                try:
                    streak_last_date = dt.date.fromisoformat(str(streak_last_raw))
                except Exception:
                    streak_last_date = None
            else:
                streak_last_date = None

            if streak_last_date == today:
                new_streak_days = max(1, streak_days) if streak_days else 1
            elif streak_last_date == (today - dt.timedelta(days=1)):
                new_streak_days = (streak_days or 0) + 1
            else:
                new_streak_days = 1

            streak_bonus = int(streak_bonus_map.get(int(new_streak_days), 0) or 0)

            active_refs = 0
            if referral_bonus_per_active > 0:
                # call through same lock+connection to keep consistent read
                active_refs_row = db.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM users
                    WHERE invited_by = ?
                      AND blocked = 0
                      AND completed_tasks > 0
                    """,
                    (user_id,),
                ).fetchone()
                active_refs = int(active_refs_row["cnt"] or 0) if active_refs_row else 0
            referral_bonus = int(active_refs * referral_bonus_per_active)

            booster_until = int(row["farm_booster_until"] or 0)
            booster_active = booster_until > now_ts

            booster_mult_db = int(row["farm_booster_mult"] or 2)
            booster_mult_db = max(2, booster_mult_db)

            vip_until = int(row["vip_until"] or 0)
            vip_active = vip_until > now_ts
            vip_mult = 2 if vip_active else 1

            # Not stackable: take the strongest active multiplier.
            total_mult = 1
            if vip_active:
                total_mult = max(total_mult, vip_mult)
            if booster_active:
                total_mult = max(total_mult, booster_mult_db)

            reward_before_mult = base_reward + streak_bonus + referral_bonus
            # Keep booster_multiplier arg for backward compatibility, but prefer DB-driven multipliers.
            reward = reward_before_mult * int(total_mult)

            # Cap by daily limit
            daily_left = max(0, daily_limit - daily_points)
            if reward > daily_left:
                reward = daily_left
            if reward <= 0:
                return {"ok": False, "reason": "daily_limit", "daily_used": daily_points, "daily_left": 0}

            daily_points_after = daily_points + reward
            new_xp = old_xp + int(reward)
            new_level = self.level_from_xp(new_xp)
            db.execute(
                """
                UPDATE users
                SET
                    balance_points = balance_points + ?,
                    experience = experience + ?,
                    level = ?,
                    last_farm_time = ?,
                    farm_streak_days = ?,
                    farm_streak_last_date = ?,
                    farm_daily_date = ?,
                    farm_daily_points = ?
                WHERE user_id = ?
                """,
                (
                    int(reward),
                    int(reward),
                    int(new_level),
                    int(now_ts),
                    int(new_streak_days),
                    str(today),
                    str(today),
                    int(daily_points_after),
                    user_id,
                ),
            )

            achievements_unlocked: list[dict] = []
            try:
                achievements_unlocked = self._award_achievements_in_conn(db, user_id, now=dt.datetime.utcnow().isoformat())
            except Exception:
                achievements_unlocked = []

            return {
                "ok": True,
                "reason": "ok",
                "awarded": int(reward),
                "old_level": int(old_level),
                "new_level": int(new_level),
                "leveled_up": bool(new_level > old_level),
                "new_title": self.get_level_title(new_level),
                "achievements_unlocked": achievements_unlocked,
                "streak_days": int(new_streak_days),
                "daily_used": int(daily_points_after),
                "daily_left": int(max(0, daily_limit - daily_points_after)),
                "booster_active": bool(booster_active),
                "active_referrals": int(active_refs),
                "streak_bonus": int(streak_bonus),
                "referral_bonus": int(referral_bonus),
                "multiplier": int(total_mult),
            }

    def try_buy_farm_booster(
        self,
        user_id: int,
        *,
        now_ts: int,
        cost_points: int,
        duration_seconds: int,
        multiplier: int = 2,
    ) -> dict:
        now_ts = int(now_ts)
        cost_points = int(cost_points)
        duration_seconds = int(duration_seconds)
        multiplier = max(2, int(multiplier))
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT balance_points, blocked, farm_booster_until FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not row:
                return {"ok": False, "reason": "no_user"}
            if int(row["blocked"] or 0) == 1:
                return {"ok": False, "reason": "blocked"}
            balance = int(row["balance_points"] or 0)
            if balance < 0:
                return {"ok": False, "reason": "negative_balance"}

            booster_until = int(row["farm_booster_until"] or 0)
            if booster_until > now_ts:
                return {"ok": False, "reason": "already_active", "booster_until": booster_until}
            if balance < cost_points:
                return {"ok": False, "reason": "insufficient", "balance": balance}

            new_until = now_ts + duration_seconds
            db.execute(
                """
                UPDATE users
                SET balance_points = balance_points - ?, farm_booster_until = ?, farm_booster_mult = ?
                WHERE user_id = ?
                """,
                (int(cost_points), int(new_until), int(multiplier), user_id),
            )
            return {"ok": True, "reason": "ok", "booster_until": int(new_until)}

    def grant_or_refresh_farm_booster(
        self,
        user_id: int,
        *,
        now_ts: int,
        duration_seconds: int,
        multiplier: int,
    ) -> dict:
        now_ts = int(now_ts)
        duration_seconds = int(duration_seconds)
        multiplier = max(2, int(multiplier))
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT blocked, farm_booster_until, farm_booster_mult FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not row:
                return {"ok": False, "reason": "no_user"}
            if int(row["blocked"] or 0) == 1:
                return {"ok": False, "reason": "blocked"}

            current_until = int(row["farm_booster_until"] or 0)
            current_mult = int(row["farm_booster_mult"] or 2)

            if current_until > now_ts and current_mult >= multiplier:
                new_until = max(int(current_until), int(now_ts + duration_seconds))
                new_mult = int(current_mult)
            else:
                new_until = int(now_ts + duration_seconds)
                new_mult = max(int(current_mult), int(multiplier))
            db.execute(
                "UPDATE users SET farm_booster_until = ?, farm_booster_mult = ? WHERE user_id = ?",
                (int(new_until), int(new_mult), user_id),
            )
            return {"ok": True, "reason": "ok", "booster_until": int(new_until), "multiplier": int(new_mult)}

    def get_vip_until(self, user_id: int) -> int:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT vip_until FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return int(row[0] or 0) if row else 0

    def is_vip_active(self, user_id: int, *, now_ts: int | None = None) -> bool:
        if now_ts is None:
            now_ts = int(dt.datetime.utcnow().timestamp())
        return self.get_vip_until(user_id) > int(now_ts)

    def extend_vip_until(self, user_id: int, *, now_ts: int, add_seconds: int) -> int:
        now_ts = int(now_ts)
        add_seconds = int(add_seconds)
        with self._lock, self._connect() as db:
            row = db.execute("SELECT vip_until FROM users WHERE user_id = ?", (user_id,)).fetchone()
            current = int(row[0] or 0) if row else 0
            base = max(int(current), int(now_ts))
            new_until = int(base + add_seconds)
            db.execute("UPDATE users SET vip_until = ? WHERE user_id = ?", (int(new_until), user_id))
            return int(new_until)

    def set_custom_title(self, user_id: int, title: str | None) -> None:
        with self._lock, self._connect() as db:
            db.execute("UPDATE users SET custom_title = ? WHERE user_id = ?", (title, user_id))

    def set_nick_color(self, user_id: int, color: str | None) -> None:
        with self._lock, self._connect() as db:
            db.execute("UPDATE users SET nick_color = ? WHERE user_id = ?", (color, user_id))

    def set_emoji_pack(self, user_id: int, pack: str | None) -> None:
        with self._lock, self._connect() as db:
            db.execute("UPDATE users SET emoji_pack = ? WHERE user_id = ?", (pack, user_id))

    def get_user_level_info(self, user_id: int) -> dict | None:
        with self._lock, self._connect() as db:
            r = db.execute(
                "SELECT level, experience, balance_points, completed_tasks, referrals_count, blocked, vip_until, mines_luck_boosts, mines_insurance_block, custom_title, nick_color, emoji_pack FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not r:
                return None

            xp = int(r[1] or 0)
            level = self.level_from_xp(xp)
            balance = int(r[2] or 0)
            tasks = int(r[3] or 0)
            refs = int(r[4] or 0)
            blocked = int(r[5] or 0)
            vip_until = int(r[6] or 0)
            vip_active = vip_until > int(dt.datetime.utcnow().timestamp())
            mines_luck_boosts = int(r[7] or 0)
            mines_insurance_block = int(r[8] or 0)
            custom_title = r[9]
            nick_color = r[10]
            emoji_pack = r[11]

            next_thr = self.next_xp_threshold(level)
            if next_thr is None:
                xp_in_level = xp
                xp_needed_in_level = 1
                xp_for_next = 0
                progress_percent = 100.0
            else:
                start_thr = 0
                if level == 2:
                    start_thr = 1_000
                elif level == 3:
                    start_thr = 5_000
                elif level >= 4:
                    start_thr = 20_000
                xp_in_level = max(0, xp - start_thr)
                xp_needed_in_level = max(1, next_thr - start_thr)
                xp_for_next = max(0, next_thr - xp)
                progress_percent = round((xp_in_level / xp_needed_in_level) * 100, 1)

            filled = int((progress_percent / 100) * 10)
            filled = max(0, min(10, filled))
            progress_bar = "█" * filled + "░" * (10 - filled)

            return {
                "user_id": user_id,
                "level": int(level),
                "title": self.get_level_title(level),
                "xp": int(xp),
                "balance_points": balance,
                "completed_tasks": tasks,
                "referrals_count": refs,
                "blocked": blocked,
                "vip_until": int(vip_until),
                "vip_active": bool(vip_active),
                "custom_title": str(custom_title) if custom_title else None,
                "nick_color": str(nick_color) if nick_color else None,
                "emoji_pack": str(emoji_pack) if emoji_pack else None,
                "mines_luck_boosts": int(mines_luck_boosts),
                "mines_insurance_block": int(mines_insurance_block),
                "xp_in_level": int(xp_in_level),
                "xp_needed_in_level": int(xp_needed_in_level),
                "xp_for_next": int(xp_for_next),
                "progress_bar": progress_bar,
                "progress_percent": float(progress_percent),
            }

    def get_mines_luck_boosts(self, user_id: int) -> int:
        with self._lock, self._connect() as db:
            r = db.execute("SELECT mines_luck_boosts FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return int(r[0] or 0) if r else 0

    def try_buy_mines_luck_boost(self, user_id: int, *, cost_points: int = 30) -> dict:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT balance_points, blocked, mines_luck_boosts FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if not row:
                return {"ok": False, "reason": "no_user"}
            if int(row[1] or 0) == 1:
                return {"ok": False, "reason": "blocked"}
            balance = int(row[0] or 0)
            if balance < int(cost_points):
                return {"ok": False, "reason": "insufficient", "balance": balance}

            db.execute(
                "UPDATE users SET balance_points = balance_points - ?, mines_luck_boosts = mines_luck_boosts + 1 WHERE user_id = ?",
                (int(cost_points), user_id),
            )
            return {"ok": True, "reason": "ok", "cost": int(cost_points)}

    def consume_mines_luck_boost(self, user_id: int) -> bool:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT mines_luck_boosts FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if not row:
                return False
            cnt = int(row[0] or 0)
            if cnt <= 0:
                return False
            db.execute("UPDATE users SET mines_luck_boosts = mines_luck_boosts - 1 WHERE user_id = ?", (user_id,))
            return True

    def get_mines_insurance_block(self, user_id: int) -> bool:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT mines_insurance_block FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return bool(int(row[0] or 0)) if row else False

    def set_mines_insurance_block(self, user_id: int, blocked: bool) -> None:
        with self._lock, self._connect() as db:
            db.execute("UPDATE users SET mines_insurance_block = ? WHERE user_id = ?", (1 if blocked else 0, user_id))

    def get_mines_insurance_next(self, user_id: int) -> bool:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT mines_insurance_next FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return bool(int(row[0] or 0)) if row else False

    def set_mines_insurance_next(self, user_id: int, enabled: bool) -> None:
        with self._lock, self._connect() as db:
            db.execute("UPDATE users SET mines_insurance_next = ? WHERE user_id = ?", (1 if enabled else 0, user_id))

    def add_experience_from_source(self, user_id: int, source: str, *, description: str | None = None, amount: int | None = None) -> dict:
        # XP is now derived from earned points; do not add standalone XP.
        return {
            "success": True,
            "exp_added": 0,
            "leveled_up": False,
            "old_level": None,
            "new_level": None,
            "rewards": [],
            "total_reward_points": 0,
            "achievements_unlocked": [],
        }

    def add_experience(self, user_id: int, amount: int, source: str, *, description: str | None = None) -> dict:
        return self.add_experience_from_source(user_id, source, description=description, amount=amount)

    def get_leaderboard(self, *, limit: int = 10) -> list[dict]:
        """Backward-compatible: top by experience (level)."""
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT user_id, username, experience, balance_points FROM users WHERE blocked = 0 ORDER BY experience DESC, balance_points DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            out: list[dict] = []
            for i, r in enumerate(rows, 1):
                xp = int(r[2] or 0)
                lvl = self.level_from_xp(xp)
                out.append(
                    {
                        "pos": i,
                        "user_id": int(r[0]),
                        "username": r[1],
                        "level": int(lvl),
                        "experience": xp,
                        "balance_points": int(r[3] or 0),
                        "rank": self.rank_for_level(lvl),
                    }
                )
            return out

    def get_leaderboard_by_level(self, *, limit: int = 20) -> list[dict]:
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT user_id, username, experience, balance_points FROM users WHERE blocked = 0 ORDER BY experience DESC, balance_points DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            out: list[dict] = []
            for i, r in enumerate(rows, 1):
                xp = int(r[2] or 0)
                lvl = self.level_from_xp(xp)
                out.append(
                    {
                        "pos": i,
                        "user_id": int(r[0]),
                        "username": r[1],
                        "level": int(lvl),
                        "experience": xp,
                        "balance_points": int(r[3] or 0),
                        "rank": self.rank_for_level(lvl),
                    }
                )
            return out

    def get_leaderboard_by_balance(self, *, limit: int = 20) -> list[dict]:
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT user_id, username, experience, balance_points FROM users WHERE blocked = 0 ORDER BY balance_points DESC, experience DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            out: list[dict] = []
            for i, r in enumerate(rows, 1):
                xp = int(r[2] or 0)
                lvl = self.level_from_xp(xp)
                out.append(
                    {
                        "pos": i,
                        "user_id": int(r[0]),
                        "username": r[1],
                        "level": int(lvl),
                        "experience": xp,
                        "balance_points": int(r[3] or 0),
                        "rank": self.rank_for_level(lvl),
                    }
                )
            return out

    def get_user_rank_position_by_level(self, user_id: int) -> dict | None:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT experience FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if not row:
                return None
            xp = int(row[0] or 0)
            lvl = self.level_from_xp(xp)
            better = db.execute(
                "SELECT COUNT(*) FROM users WHERE blocked = 0 AND (experience > ?)",
                (xp,),
            ).fetchone()
            pos = int(better[0] or 0) + 1
            return {"position": pos, "level": int(lvl), "rank": self.rank_for_level(lvl)}

    def get_user_rank_position_by_balance(self, user_id: int) -> dict | None:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT balance_points, experience FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if not row:
                return None
            bal = int(row[0] or 0)
            xp = int(row[1] or 0)
            better = db.execute(
                "SELECT COUNT(*) FROM users WHERE blocked = 0 AND (balance_points > ?)",
                (bal,),
            ).fetchone()
            pos = int(better[0] or 0) + 1
            lvl = self.level_from_xp(xp)
            return {"position": pos, "balance_points": bal, "level": int(lvl), "rank": self.rank_for_level(lvl)}

    # --- Duels (PvP) ---

    def create_duel(self, creator_id: int, *, stake: int, game_type: str) -> dict:
        stake = int(stake)
        game_type = str(game_type)
        now = dt.datetime.utcnow().isoformat()
        with self._lock, self._connect() as db:
            # generate unique short code
            import random
            import string

            alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
            while True:
                code = "DUEL" + "".join(random.choice(alphabet) for _ in range(5))
                row = db.execute("SELECT duel_id FROM duels WHERE code = ?", (code,)).fetchone()
                if not row:
                    break

            db.execute(
                "INSERT INTO duels(code, creator_id, stake, game_type, status, created_at) VALUES(?, ?, ?, ?, ?, ?)",
                (code, int(creator_id), stake, game_type, "waiting", now),
            )
            duel_id = db.execute("SELECT duel_id FROM duels WHERE code = ?", (code,)).fetchone()[0]
            return {"duel_id": int(duel_id), "code": str(code), "stake": stake, "game_type": game_type}

    def get_duel_by_code(self, code: str) -> dict | None:
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT duel_id, code, creator_id, opponent_id, stake, game_type, status, creator_choice, opponent_choice, creator_roll, opponent_roll, winner_id, created_at, joined_at, resolved_at FROM duels WHERE code = ?",
                (code,),
            ).fetchone()
            if not row:
                return None
            return {
                "duel_id": int(row[0]),
                "code": str(row[1]),
                "creator_id": int(row[2]),
                "opponent_id": int(row[3]) if row[3] is not None else None,
                "stake": int(row[4]),
                "game_type": str(row[5]),
                "status": str(row[6]),
                "creator_choice": row[7],
                "opponent_choice": row[8],
                "creator_roll": int(row[9]) if row[9] is not None else None,
                "opponent_roll": int(row[10]) if row[10] is not None else None,
                "winner_id": int(row[11]) if row[11] is not None else None,
                "created_at": str(row[12]),
                "joined_at": str(row[13]) if row[13] is not None else None,
                "resolved_at": str(row[14]) if row[14] is not None else None,
            }

    def set_duel_opponent(self, duel_id: int, opponent_id: int) -> None:
        now = dt.datetime.utcnow().isoformat()
        with self._lock, self._connect() as db:
            db.execute(
                "UPDATE duels SET opponent_id = ?, status = 'active', joined_at = ? WHERE duel_id = ? AND status = 'waiting'",
                (int(opponent_id), now, int(duel_id)),
            )

    def update_duel_rps_choice(self, duel_id: int, *, user_id: int, choice: str) -> None:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT creator_id, opponent_id FROM duels WHERE duel_id = ?", (int(duel_id),)).fetchone()
            if not row:
                return
            creator_id = int(row[0])
            opponent_id = int(row[1]) if row[1] is not None else None
            if user_id == creator_id:
                db.execute("UPDATE duels SET creator_choice = ? WHERE duel_id = ?", (choice, int(duel_id)))
            elif opponent_id is not None and user_id == opponent_id:
                db.execute("UPDATE duels SET opponent_choice = ? WHERE duel_id = ?", (choice, int(duel_id)))

    def get_duel_by_id(self, duel_id: int) -> dict | None:
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT duel_id, code, creator_id, opponent_id, stake, game_type, status, creator_choice, opponent_choice, creator_roll, opponent_roll, winner_id, created_at, joined_at, resolved_at FROM duels WHERE duel_id = ?",
                (int(duel_id),),
            ).fetchone()
            if not row:
                return None
            return {
                "duel_id": int(row[0]),
                "code": str(row[1]),
                "creator_id": int(row[2]),
                "opponent_id": int(row[3]) if row[3] is not None else None,
                "stake": int(row[4]),
                "game_type": str(row[5]),
                "status": str(row[6]),
                "creator_choice": row[7],
                "opponent_choice": row[8],
                "creator_roll": int(row[9]) if row[9] is not None else None,
                "opponent_roll": int(row[10]) if row[10] is not None else None,
                "winner_id": int(row[11]) if row[11] is not None else None,
                "created_at": str(row[12]),
                "joined_at": str(row[13]) if row[13] is not None else None,
                "resolved_at": str(row[14]) if row[14] is not None else None,
            }

    def finalize_duel_result(self, duel_id: int, *, winner_id: int | None, creator_roll: int | None = None, opponent_roll: int | None = None) -> None:
        now = dt.datetime.utcnow().isoformat()
        with self._lock, self._connect() as db:
            db.execute(
                "UPDATE duels SET status = 'finished', winner_id = ?, creator_roll = COALESCE(?, creator_roll), opponent_roll = COALESCE(?, opponent_roll), resolved_at = ? WHERE duel_id = ?",
                (winner_id, creator_roll, opponent_roll, now, int(duel_id)),
            )

    # --- Wheel of fortune ---

    def get_wheel_state(self, user_id: int) -> dict | None:
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT wheel_last_spin_date, wheel_free_spins_used, wheel_streak_days, vip_until FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not row:
                return None
            return {
                "last_spin_date": row[0],
                "free_spins_used": int(row[1] or 0),
                "streak_days": int(row[2] or 0),
                "vip_until": int(row[3] or 0),
            }

    def update_wheel_state(self, user_id: int, *, last_spin_date: str, free_spins_used: int, streak_days: int) -> None:
        with self._lock, self._connect() as db:
            db.execute(
                "UPDATE users SET wheel_last_spin_date = ?, wheel_free_spins_used = ?, wheel_streak_days = ? WHERE user_id = ?",
                (last_spin_date, int(free_spins_used), int(streak_days), user_id),
            )

    def get_wheel_window(self, user_id: int) -> dict | None:
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT wheel_hour_ts, wheel_games_in_hour FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not row:
                return None
            return {
                "hour_ts": int(row[0] or 0),
                "games_in_hour": int(row[1] or 0),
            }

    def update_wheel_window(self, user_id: int, *, hour_ts: int, games_in_hour: int) -> None:
        with self._lock, self._connect() as db:
            db.execute(
                "UPDATE users SET wheel_hour_ts = ?, wheel_games_in_hour = ? WHERE user_id = ?",
                (int(hour_ts), int(games_in_hour), user_id),
            )

    def _week_start_ts(self, now_ts: int) -> int:
        # Monday 00:00 UTC for the week of now_ts
        dt_now = dt.datetime.utcfromtimestamp(int(now_ts))
        monday = dt_now - dt.timedelta(days=dt_now.weekday())
        monday_midnight = monday.replace(hour=0, minute=0, second=0, microsecond=0)
        return int(monday_midnight.timestamp())

    def update_wheel_stats(self, user_id: int, *, now_ts: int, add_roll: int, points_won: int) -> None:
        now_ts = int(now_ts)
        add_roll = int(add_roll)
        points_won = max(0, int(points_won))
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT wheel_total_win, wheel_rolls, wheel_best_win, wheel_week_start_ts, wheel_week_win, wheel_week_rolls, wheel_week_best FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not row:
                return
            total_win = int(row[0] or 0) + points_won
            rolls = int(row[1] or 0) + add_roll
            best_win = max(int(row[2] or 0), points_won)
            week_start = int(row[3] or 0)
            cur_week = self._week_start_ts(now_ts)
            if week_start != cur_week:
                week_win = 0
                week_rolls = 0
                week_best = 0
                week_start = cur_week
            else:
                week_win = int(row[4] or 0)
                week_rolls = int(row[5] or 0)
                week_best = int(row[6] or 0)
            week_win += points_won
            week_rolls += add_roll
            week_best = max(week_best, points_won)
            db.execute(
                """
                UPDATE users
                SET wheel_total_win = ?, wheel_rolls = ?, wheel_best_win = ?,
                    wheel_week_start_ts = ?, wheel_week_win = ?, wheel_week_rolls = ?, wheel_week_best = ?
                WHERE user_id = ?
                """,
                (total_win, rolls, best_win, week_start, week_win, week_rolls, week_best, user_id),
            )

    def get_wheel_top_weekly_total(self, *, limit: int = 10) -> list[dict]:
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT user_id, username, wheel_week_win FROM users WHERE blocked = 0 ORDER BY wheel_week_win DESC, wheel_week_rolls DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            out: list[dict] = []
            for i, r in enumerate(rows, 1):
                out.append({
                    "pos": i,
                    "user_id": int(r[0]),
                    "username": r[1],
                    "value": int(r[2] or 0),
                })
            return out

    def get_wheel_top_weekly_rolls(self, *, limit: int = 10) -> list[dict]:
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT user_id, username, wheel_week_rolls FROM users WHERE blocked = 0 ORDER BY wheel_week_rolls DESC, wheel_week_win DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            out: list[dict] = []
            for i, r in enumerate(rows, 1):
                out.append({
                    "pos": i,
                    "user_id": int(r[0]),
                    "username": r[1],
                    "value": int(r[2] or 0),
                })
            return out

    def get_wheel_top_weekly_best(self, *, limit: int = 10) -> list[dict]:
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT user_id, username, wheel_week_best FROM users WHERE blocked = 0 ORDER BY wheel_week_best DESC, wheel_week_win DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            out: list[dict] = []
            for i, r in enumerate(rows, 1):
                out.append({
                    "pos": i,
                    "user_id": int(r[0]),
                    "username": r[1],
                    "value": int(r[2] or 0),
                })
            return out

    # --- Dice game ---

    def get_dice_window(self, user_id: int) -> dict | None:
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT dice_hour_ts, dice_games_in_hour FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not row:
                return None
            return {
                "hour_ts": int(row[0] or 0),
                "games_in_hour": int(row[1] or 0),
            }

    def update_dice_window(self, user_id: int, *, hour_ts: int, games_in_hour: int) -> None:
        with self._lock, self._connect() as db:
            db.execute(
                "UPDATE users SET dice_hour_ts = ?, dice_games_in_hour = ? WHERE user_id = ?",
                (int(hour_ts), int(games_in_hour), user_id),
            )

    def get_user_achievements(self, user_id: int) -> dict:
        with self._lock, self._connect() as db:
            total = db.execute("SELECT COUNT(*) FROM achievements WHERE hidden = 0").fetchone()
            total_cnt = int(total[0] or 0) if total else 0

            unlocked = db.execute(
                """
                SELECT a.code, a.title, a.description, a.icon, a.reward_points, a.reward_experience, ua.unlocked_at
                FROM user_achievements ua
                JOIN achievements a ON a.achievement_id = ua.achievement_id
                WHERE ua.user_id = ? AND a.hidden = 0
                ORDER BY ua.unlocked_at ASC
                """,
                (user_id,),
            ).fetchall()
            unlocked_list = [
                {
                    "code": str(r[0]),
                    "title": str(r[1]),
                    "description": str(r[2]),
                    "icon": str(r[3] or "🏆"),
                    "reward_points": int(r[4] or 0),
                    "reward_experience": int(r[5] or 0),
                    "unlocked_at": str(r[6]),
                }
                for r in unlocked
            ]

            return {"total": total_cnt, "unlocked": unlocked_list, "unlocked_count": len(unlocked_list)}

    def ensure_user(self, user_id: int, username: str | None, invited_by: int | None) -> None:
        now = dt.datetime.utcnow().isoformat()
        with self._lock, self._connect() as db:
            row = db.execute("SELECT invited_by FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if row is None:
                db.execute(
                    "INSERT INTO users(user_id, username, invited_by, created_at) VALUES(?, ?, ?, ?)",
                    (user_id, username, invited_by, now),
                )
                if invited_by and invited_by != user_id:
                    db.execute(
                        "INSERT OR IGNORE INTO referral_rewards(invitee_id, inviter_id, rewarded, created_at) VALUES(?, ?, 0, ?)",
                        (user_id, invited_by, now),
                    )
                    db.execute(
                        "UPDATE users SET referrals_count = referrals_count + 1 WHERE user_id = ?",
                        (invited_by,),
                    )
            else:
                db.execute(
                    "UPDATE users SET username = COALESCE(?, username) WHERE user_id = ?",
                    (username, user_id),
                )

    def register_user_from_start(self, user_id: int, username: str | None, inviter_id: int | None, *, bonus_points: int) -> dict | None:
        """Creates user on first /start and immediately rewards inviter if valid.

        Returns dict with inviter reward info if inviter was rewarded, otherwise None.
        Checks:
        - user must be new
        - inviter cannot be the same user
        - only one inviter per user (enforced by 'new user only')
        """
        now = dt.datetime.utcnow().isoformat()
        with self._lock, self._connect() as db:
            exists = db.execute("SELECT 1 FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if exists:
                db.execute(
                    "UPDATE users SET username = COALESCE(?, username) WHERE user_id = ?",
                    (username, user_id),
                )
                return None

            inviter_to_set: int | None = None
            if inviter_id and inviter_id != user_id:
                inviter_to_set = int(inviter_id)

            db.execute(
                "INSERT INTO users(user_id, username, invited_by, created_at) VALUES(?, ?, ?, ?)",
                (user_id, username, inviter_to_set, now),
            )

            if not inviter_to_set:
                return None

            db.execute(
                "INSERT OR IGNORE INTO referral_rewards(invitee_id, inviter_id, rewarded, created_at) VALUES(?, ?, 1, ?)",
                (user_id, inviter_to_set, now),
            )
            inv_row = db.execute("SELECT experience FROM users WHERE user_id = ?", (inviter_to_set,)).fetchone()
            old_xp = int(inv_row[0] or 0) if inv_row else 0
            old_level = self.level_from_xp(old_xp)
            new_xp = old_xp + int(bonus_points)
            new_level = self.level_from_xp(new_xp)

            db.execute(
                "UPDATE users SET referrals_count = referrals_count + 1, balance_points = balance_points + ?, experience = ?, level = ? WHERE user_id = ?",
                (int(bonus_points), int(new_xp), int(new_level), inviter_to_set),
            )

            return {
                "inviter_id": int(inviter_to_set),
                "awarded": int(bonus_points),
                "old_level": int(old_level),
                "new_level": int(new_level),
                "leveled_up": bool(new_level > old_level),
                "new_title": self.get_level_title(new_level),
            }

    def is_blocked(self, user_id: int) -> bool:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT blocked FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return bool(row and row[0])

    def set_blocked(self, user_id: int, blocked: bool) -> None:
        with self._lock, self._connect() as db:
            db.execute("UPDATE users SET blocked = ? WHERE user_id = ?", (1 if blocked else 0, user_id))

    def get_balance(self, user_id: int) -> int:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT balance_points FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return int(row[0]) if row else 0

    def add_balance(self, user_id: int, delta: int) -> dict:
        delta = int(delta)
        now = dt.datetime.utcnow().isoformat()
        with self._lock, self._connect() as db:
            row = db.execute("SELECT experience FROM users WHERE user_id = ?", (user_id,)).fetchone()
            old_xp = int(row[0] or 0) if row else 0
            old_level = self.level_from_xp(old_xp)

            xp_added = int(delta) if delta > 0 else 0
            new_xp = old_xp + xp_added
            new_level = self.level_from_xp(new_xp)

            achievements_unlocked: list[dict] = []
            if delta > 0:
                db.execute(
                    "UPDATE users SET balance_points = balance_points + ?, experience = ?, level = ? WHERE user_id = ?",
                    (int(delta), int(new_xp), int(new_level), user_id),
                )
                try:
                    db.execute(
                        "INSERT INTO experience_history(user_id, amount, source, description, created_at) VALUES(?, ?, ?, ?, ?)",
                        (user_id, int(xp_added), "points", None, now),
                    )
                except Exception:
                    pass

                # Achievements may award extra points (and thus XP)
                try:
                    achievements_unlocked = self._award_achievements_in_conn(db, user_id, now=now)
                except Exception:
                    achievements_unlocked = []
            else:
                db.execute(
                    "UPDATE users SET balance_points = balance_points + ? WHERE user_id = ?",
                    (int(delta), user_id),
                )

            # Re-read final XP/level after potential achievement points
            final_row = db.execute("SELECT experience FROM users WHERE user_id = ?", (user_id,)).fetchone()
            final_xp = int(final_row[0] or new_xp) if final_row else int(new_xp)
            final_level = self.level_from_xp(final_xp)

            # Return dict (callers may ignore)
            return {
                "xp_added": int(xp_added),
                "xp_total": int(final_xp),
                "old_level": int(old_level),
                "new_level": int(final_level),
                "leveled_up": bool(final_level > old_level),
                "new_title": self.get_level_title(final_level),
                "achievements_unlocked": achievements_unlocked,
            }

    def inc_completed_tasks(self, user_id: int) -> None:
        with self._lock, self._connect() as db:
            db.execute(
                "UPDATE users SET completed_tasks = completed_tasks + 1 WHERE user_id = ?",
                (user_id,),
            )

    def get_profile(self, user_id: int) -> dict:
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT user_id, balance_points, completed_tasks, referrals_count, blocked FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not row:
                return {
                    "user_id": user_id,
                    "balance_points": 0,
                    "completed_tasks": 0,
                    "referrals_count": 0,
                    "blocked": 0,
                }
            return {
                "user_id": int(row[0]),
                "balance_points": int(row[1]),
                "completed_tasks": int(row[2]),
                "referrals_count": int(row[3]),
                "blocked": int(row[4]),
            }

    def ensure_default_tasks(self) -> None:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT COUNT(*) FROM tasks").fetchone()
            count = int(row[0]) if row else 0
            if count > 0:
                return

            db.execute(
                "INSERT INTO tasks(code, title, description, reward_points, comment_text, active) VALUES(?, ?, ?, ?, ?, 1)",
                (
                    "channel_subscribe",
                    "📢 Подписка на канал",
                    "Задание: Подпишитесь на канал\n\nНаграда: +200 баллов\n\nНажмите кнопку ниже, чтобы перейти на канал:",
                    200,
                    None,
                ),
            )
            db.execute(
                "INSERT INTO tasks(code, title, description, reward_points, comment_text, active) VALUES(?, ?, ?, ?, ?, 1)",
                (
                    "tiktok_comment",
                    "📝 TikTok — комментарий",
                    "Задание: Напишите комментарий в TikTok\n\n1️⃣ Найдите любое видео с 100 000+ лайков\n2️⃣ Вставьте комментарий ниже под видео:\n\n@zadaniya_za_cashBot в этом боте реально можно получить деньги выполняя легкие задания\n\n3️⃣ Сделайте скрин с вашим комментарием, ником и лайками\n\nНаграда: +200 баллов",
                    200,
                    "@zadaniya_za_cashBot в этом боте реально можно получить деньги выполняя легкие задания",
                ),
            )

    def get_task_by_code(self, code: str) -> Task | None:
        with self._lock, self._connect() as db:
            r = db.execute(
                "SELECT task_id, code, title, description, reward_points, active, comment_text FROM tasks WHERE code = ? LIMIT 1",
                (code,),
            ).fetchone()
            if not r:
                return None
            return Task(
                id=int(r[0]),
                code=str(r[1]),
                title=str(r[2]),
                description=str(r[3]),
                reward_points=int(r[4]),
                active=int(r[5]),
                comment_text=(str(r[6]) if r[6] is not None else None),
            )

    def get_user_task(self, user_id: int, task_id: int) -> dict | None:
        with self._lock, self._connect() as db:
            r = db.execute(
                "SELECT status, repeat_used, reward_credited, updated_at FROM user_tasks WHERE user_id = ? AND task_id = ?",
                (user_id, task_id),
            ).fetchone()
            if not r:
                return None
            return {
                "status": str(r[0]),
                "repeat_used": int(r[1]),
                "reward_credited": int(r[2]),
                "updated_at": str(r[3]),
            }

    def ensure_user_task(self, user_id: int, task_id: int) -> None:
        now = dt.datetime.utcnow().isoformat()
        with self._lock, self._connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO user_tasks(user_id, task_id, status, repeat_used, reward_credited, updated_at) VALUES(?, ?, 'new', 0, 0, ?)",
                (user_id, task_id, now),
            )

    def update_user_task(self, user_id: int, task_id: int, *, status: str, repeat_used: int | None = None, reward_credited: int | None = None) -> None:
        now = dt.datetime.utcnow().isoformat()
        with self._lock, self._connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO user_tasks(user_id, task_id, status, repeat_used, reward_credited, updated_at) VALUES(?, ?, 'new', 0, 0, ?)",
                (user_id, task_id, now),
            )
            if repeat_used is None and reward_credited is None:
                db.execute(
                    "UPDATE user_tasks SET status = ?, updated_at = ? WHERE user_id = ? AND task_id = ?",
                    (status, now, user_id, task_id),
                )
            elif reward_credited is None:
                db.execute(
                    "UPDATE user_tasks SET status = ?, repeat_used = ?, updated_at = ? WHERE user_id = ? AND task_id = ?",
                    (status, int(repeat_used), now, user_id, task_id),
                )
            elif repeat_used is None:
                db.execute(
                    "UPDATE user_tasks SET status = ?, reward_credited = ?, updated_at = ? WHERE user_id = ? AND task_id = ?",
                    (status, int(reward_credited), now, user_id, task_id),
                )
            else:
                db.execute(
                    "UPDATE user_tasks SET status = ?, repeat_used = ?, reward_credited = ?, updated_at = ? WHERE user_id = ? AND task_id = ?",
                    (status, int(repeat_used), int(reward_credited), now, user_id, task_id),
                )

    def list_user_ids_for_task_status(self, task_id: int, statuses: tuple[str, ...], *, limit: int = 200) -> list[int]:
        if not statuses:
            return []
        placeholders = ",".join(["?"] * len(statuses))
        with self._lock, self._connect() as db:
            rows = db.execute(
                f"SELECT user_id FROM user_tasks WHERE task_id = ? AND status IN ({placeholders}) ORDER BY updated_at ASC LIMIT ?",
                (task_id, *statuses, int(limit)),
            ).fetchall()
            return [int(r[0]) for r in rows]

    def try_mark_task_completed(self, user_id: int, task_id: int, *, reward_credited: int, repeat_used: int) -> bool:
        now = dt.datetime.utcnow().isoformat()
        with self._lock, self._connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO user_tasks(user_id, task_id, status, repeat_used, reward_credited, updated_at) VALUES(?, ?, 'new', 0, 0, ?)",
                (user_id, task_id, now),
            )
            cur = db.execute(
                "UPDATE user_tasks SET status = 'completed', repeat_used = ?, reward_credited = ?, updated_at = ? "
                "WHERE user_id = ? AND task_id = ? AND status IN ('new', 'repeat_offer')",
                (int(repeat_used), int(reward_credited), now, user_id, task_id),
            )
            return int(cur.rowcount or 0) == 1

    def try_transition_channel_unsub(self, user_id: int, task_id: int) -> tuple[bool, int, int, str]:
        """If current status is completed, transition to repeat_offer/revoked and return (ok, deducted, repeat_used, new_status)."""
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT status, repeat_used, reward_credited FROM user_tasks WHERE user_id = ? AND task_id = ?",
                (user_id, task_id),
            ).fetchone()
            if not row:
                return (False, 0, 0, "")
            status = str(row[0])
            repeat_used = int(row[1])
            reward_credited = int(row[2])
            if status != "completed":
                return (False, reward_credited, repeat_used, status)

            new_status = "repeat_offer" if repeat_used == 0 else "revoked"
            now = dt.datetime.utcnow().isoformat()
            cur = db.execute(
                "UPDATE user_tasks SET status = ?, updated_at = ? WHERE user_id = ? AND task_id = ? AND status = 'completed'",
                (new_status, now, user_id, task_id),
            )
            if int(cur.rowcount or 0) != 1:
                return (False, reward_credited, repeat_used, status)
            return (True, reward_credited, repeat_used, new_status)

    def create_task(self, code: str, title: str, description: str, reward_points: int, comment_text: str | None) -> int:
        with self._lock, self._connect() as db:
            cur = db.execute(
                "INSERT INTO tasks(code, title, description, reward_points, comment_text, active) VALUES(?, ?, ?, ?, ?, 1)",
                (code, title, description, reward_points, comment_text),
            )
            return int(cur.lastrowid)

    def list_active_tasks(self) -> list[Task]:
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT task_id, code, title, description, reward_points, active, comment_text FROM tasks WHERE active = 1 ORDER BY task_id ASC"
            ).fetchall()
            return [
                Task(
                    id=int(r[0]),
                    code=str(r[1]),
                    title=str(r[2]),
                    description=str(r[3]),
                    reward_points=int(r[4]),
                    active=int(r[5]),
                    comment_text=(str(r[6]) if r[6] is not None else None),
                )
                for r in rows
            ]

    def get_task(self, task_id: int) -> Task | None:
        with self._lock, self._connect() as db:
            r = db.execute(
                "SELECT task_id, code, title, description, reward_points, active, comment_text FROM tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            if not r:
                return None
            return Task(
                id=int(r[0]),
                code=str(r[1]),
                title=str(r[2]),
                description=str(r[3]),
                reward_points=int(r[4]),
                active=int(r[5]),
                comment_text=(str(r[6]) if r[6] is not None else None),
            )

    def create_submission(self, user_id: int, task_id: int, photo_file_id: str) -> int:
        now = dt.datetime.utcnow().isoformat()
        with self._lock, self._connect() as db:
            cur = db.execute(
                "INSERT INTO submissions(user_id, task_id, photo_file_id, status, created_at) VALUES(?, ?, ?, 'pending', ?)",
                (user_id, task_id, photo_file_id, now),
            )
            return int(cur.lastrowid)

    def get_pending_submission(self) -> dict | None:
        with self._lock, self._connect() as db:
            r = db.execute(
                """
                SELECT s.submission_id, s.user_id, u.username, s.task_id, t.title, t.reward_points, s.photo_file_id
                FROM submissions s
                JOIN users u ON u.user_id = s.user_id
                JOIN tasks t ON t.task_id = s.task_id
                WHERE s.status = 'pending'
                ORDER BY s.submission_id ASC
                LIMIT 1
                """
            ).fetchone()
            if not r:
                return None
            return {
                "submission_id": int(r[0]),
                "user_id": int(r[1]),
                "username": r[2],
                "task_id": int(r[3]),
                "task_title": str(r[4]),
                "reward_points": int(r[5]),
                "photo_file_id": str(r[6]),
            }

    def set_submission_status(self, submission_id: int, status: str, reviewer_id: int) -> None:
        now = dt.datetime.utcnow().isoformat()
        with self._lock, self._connect() as db:
            db.execute(
                "UPDATE submissions SET status = ?, reviewed_at = ?, reviewer_id = ? WHERE submission_id = ?",
                (status, now, reviewer_id, submission_id),
            )

    def get_submission(self, submission_id: int) -> dict | None:
        with self._lock, self._connect() as db:
            r = db.execute(
                "SELECT submission_id, user_id, task_id, status FROM submissions WHERE submission_id = ?",
                (submission_id,),
            ).fetchone()
            if not r:
                return None
            return {
                "submission_id": int(r[0]),
                "user_id": int(r[1]),
                "task_id": int(r[2]),
                "status": str(r[3]),
            }

    def create_withdrawal(self, user_id: int, amount_rub: int, points_spent: int, bank: str, requisites: str) -> int:
        now = dt.datetime.utcnow().isoformat()
        with self._lock, self._connect() as db:
            cur = db.execute(
                "INSERT INTO withdrawals(user_id, amount_rub, points_spent, bank, requisites, status, created_at) VALUES(?, ?, ?, ?, ?, 'pending', ?)",
                (user_id, amount_rub, points_spent, bank, requisites, now),
            )
            return int(cur.lastrowid)

    def get_pending_withdrawal(self) -> dict | None:
        with self._lock, self._connect() as db:
            r = db.execute(
                """
                SELECT w.withdrawal_id, w.user_id, u.username, w.amount_rub, w.points_spent, w.bank, w.requisites
                FROM withdrawals w
                JOIN users u ON u.user_id = w.user_id
                WHERE w.status = 'pending'
                ORDER BY w.withdrawal_id ASC
                LIMIT 1
                """
            ).fetchone()
            if not r:
                return None
            return {
                "withdrawal_id": int(r[0]),
                "user_id": int(r[1]),
                "username": r[2],
                "amount_rub": int(r[3]),
                "points_spent": int(r[4]),
                "bank": str(r[5]),
                "requisites": str(r[6]),
            }

    def set_withdrawal_status(self, withdrawal_id: int, status: str, reviewer_id: int) -> None:
        now = dt.datetime.utcnow().isoformat()
        with self._lock, self._connect() as db:
            db.execute(
                "UPDATE withdrawals SET status = ?, reviewed_at = ?, reviewer_id = ? WHERE withdrawal_id = ?",
                (status, now, reviewer_id, withdrawal_id),
            )

    def get_withdrawal(self, withdrawal_id: int) -> dict | None:
        with self._lock, self._connect() as db:
            r = db.execute(
                "SELECT withdrawal_id, user_id, status, points_spent FROM withdrawals WHERE withdrawal_id = ?",
                (withdrawal_id,),
            ).fetchone()
            if not r:
                return None
            return {
                "withdrawal_id": int(r[0]),
                "user_id": int(r[1]),
                "status": str(r[2]),
                "points_spent": int(r[3]),
            }

    def list_users_count(self) -> dict:
        with self._lock, self._connect() as db:
            r = db.execute("SELECT COUNT(*), SUM(CASE WHEN blocked = 0 THEN 1 ELSE 0 END) FROM users").fetchone()
            total = int(r[0]) if r and r[0] is not None else 0
            active = int(r[1]) if r and r[1] is not None else 0
            r2 = db.execute("SELECT COUNT(*) FROM withdrawals WHERE status = 'paid'").fetchone()
            paid_cnt = int(r2[0]) if r2 and r2[0] is not None else 0
            return {"total": total, "active": active, "paid": paid_cnt}

    def find_user(self, user_id: int) -> dict | None:
        with self._lock, self._connect() as db:
            r = db.execute(
                "SELECT user_id, username, balance_points, blocked FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not r:
                return None
            return {"user_id": int(r[0]), "username": r[1], "balance_points": int(r[2]), "blocked": int(r[3])}

    def maybe_reward_referral_on_first_approval(self, invitee_id: int, bonus_points: int) -> int | None:
        """If invitee has inviter and not yet rewarded, reward inviter and return inviter_id."""
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT inviter_id, rewarded FROM referral_rewards WHERE invitee_id = ?",
                (invitee_id,),
            ).fetchone()
            if not row:
                return None
            inviter_id = int(row[0])
            rewarded = int(row[1])
            if rewarded:
                return None
            db.execute("UPDATE referral_rewards SET rewarded = 1 WHERE invitee_id = ?", (invitee_id,))
            db.execute(
                "UPDATE users SET balance_points = balance_points + ? WHERE user_id = ?",
                (bonus_points, inviter_id),
            )
            return inviter_id
