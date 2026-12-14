"""PostgreSQL persistence for OfferBot. Requires DATABASE_URL from Railway."""
from contextlib import contextmanager
from typing import Any, Optional, Dict
import os
import psycopg2
from psycopg2.pool import ThreadedConnectionPool
from psycopg2.extras import RealDictCursor


class Database:
    def __init__(self, database_url: str):
        if not database_url:
            raise RuntimeError("DATABASE_URL is required. Add a PostgreSQL service in Railway and reference its DATABASE_URL.")
        self.database_url = database_url
        # Reuse PostgreSQL connections instead of opening a new TCP connection
        # for every database method. Values can be adjusted in Bothost env vars.
        minconn = max(1, int(os.getenv("DB_POOL_MIN", "1")))
        maxconn = max(minconn, int(os.getenv("DB_POOL_MAX", "15")))
        print(f"[DB] Creating connection pool: min={minconn}, max={maxconn}")
        self.pool = ThreadedConnectionPool(
            minconn=minconn,
            maxconn=maxconn,
            dsn=self.database_url,
            cursor_factory=RealDictCursor,
            connect_timeout=10,
        )
        print("[DB] Connection pool created, initializing schema...")
        self.init_schema()
        print("[DB] Database initialized successfully")

    @contextmanager
    def connect(self):
        # psycopg2 is synchronous; this pool reduces connection setup overhead.
        # Every checked-out connection is returned even when a query fails.
        con = self.pool.getconn()
        discard = False
        try:
            yield con
            con.commit()
        except Exception:
            try:
                con.rollback()
            except Exception:
                discard = True
            raise
        finally:
            self.pool.putconn(con, close=discard)

    def close(self):
        """Close all pooled PostgreSQL connections during graceful shutdown."""
        if getattr(self, "pool", None) is not None:
            self.pool.closeall()
            self.pool = None

    def init_schema(self):
        statements = [
        """CREATE TABLE IF NOT EXISTS bot_users (
            user_id BIGINT PRIMARY KEY, username TEXT, first_name TEXT, last_name TEXT,
            is_blocked BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""",
        """CREATE TABLE IF NOT EXISTS offer_business_connections (
            connection_id TEXT PRIMARY KEY, user_id BIGINT NOT NULL, username TEXT, first_name TEXT, last_name TEXT,
            is_enabled BOOLEAN NOT NULL DEFAULT TRUE, is_blocked BOOLEAN NOT NULL DEFAULT FALSE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""",
        "ALTER TABLE bot_users ADD COLUMN IF NOT EXISTS username TEXT",
        "ALTER TABLE bot_users ADD COLUMN IF NOT EXISTS first_name TEXT",
        "ALTER TABLE bot_users ADD COLUMN IF NOT EXISTS last_name TEXT",
        "ALTER TABLE bot_users ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
        "ALTER TABLE offer_business_connections ADD COLUMN IF NOT EXISTS username TEXT",
        "ALTER TABLE offer_business_connections ADD COLUMN IF NOT EXISTS first_name TEXT",
        "ALTER TABLE offer_business_connections ADD COLUMN IF NOT EXISTS last_name TEXT",
        "ALTER TABLE offer_business_connections ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
        "CREATE TABLE IF NOT EXISTS offer_access_users (user_id BIGINT PRIMARY KEY, expires_at TIMESTAMPTZ, reminder_sent_at TIMESTAMPTZ, source TEXT NOT NULL DEFAULT 'admin')",
        "ALTER TABLE offer_access_users ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ",
        "ALTER TABLE offer_access_users ADD COLUMN IF NOT EXISTS reminder_sent_at TIMESTAMPTZ",
        "ALTER TABLE offer_access_users ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'admin'",
        "DELETE FROM offer_access_users WHERE source='trial'",
        "ALTER TABLE offer_access_users ADD COLUMN IF NOT EXISTS expiry_admin_reminder_sent_at TIMESTAMPTZ",
        "ALTER TABLE offer_access_users ADD COLUMN IF NOT EXISTS expired_notified_at TIMESTAMPTZ",
        "CREATE TABLE IF NOT EXISTS offer_blocked_users (user_id BIGINT PRIMARY KEY)",
        "CREATE TABLE IF NOT EXISTS offer_access_links (child_user_id BIGINT PRIMARY KEY, owner_user_id BIGINT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())",
        # Upgrade legacy installations too: CREATE TABLE IF NOT EXISTS does not
        # add columns when the table was created by an older bot version.
        "ALTER TABLE offer_access_links ADD COLUMN IF NOT EXISTS child_user_id BIGINT",
        "ALTER TABLE offer_access_links ADD COLUMN IF NOT EXISTS owner_user_id BIGINT",
        "ALTER TABLE offer_access_links ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
        "CREATE INDEX IF NOT EXISTS idx_offer_access_links_owner ON offer_access_links(owner_user_id)",
        "CREATE TABLE IF NOT EXISTS offer_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
        """CREATE TABLE IF NOT EXISTS offer_keys (
            key_code TEXT PRIMARY KEY,
            seller_id BIGINT NOT NULL,
            gift_name TEXT NOT NULL,
            gift_number BIGINT NOT NULL,
            gift_url TEXT NOT NULL,
            amount DOUBLE PRECISION NOT NULL,
            currency TEXT NOT NULL,
            locale TEXT NOT NULL DEFAULT 'ru',
            bypass_mode INTEGER DEFAULT 0,
            test_level INTEGER DEFAULT 0,
            test_number INTEGER,
            used BOOLEAN DEFAULT FALSE,
            used_by_user_id BIGINT,
            used_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""",
        """CREATE TABLE IF NOT EXISTS offer_user_profiles (
            user_id BIGINT PRIMARY KEY, name TEXT, url TEXT, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""",
        """CREATE TABLE IF NOT EXISTS gift_offers (
            id BIGSERIAL PRIMARY KEY, seller_id BIGINT NOT NULL, seller_username TEXT, buyer_id BIGINT NOT NULL,
            buyer_username TEXT, buyer_url TEXT, gift_name TEXT NOT NULL, gift_number BIGINT NOT NULL,
            gift_url TEXT NOT NULL, amount DOUBLE PRECISION NOT NULL, currency TEXT NOT NULL,
            locale TEXT NOT NULL DEFAULT 'ru', status TEXT NOT NULL DEFAULT 'pending',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), expires_at TIMESTAMPTZ, accepted_at TIMESTAMPTZ,
            message_chat_id BIGINT, message_id BIGINT, business_connection_id TEXT, transfer_url TEXT, bypass_mode INTEGER NOT NULL DEFAULT 0)""",
        "ALTER TABLE gift_offers ADD COLUMN IF NOT EXISTS inline_message_id TEXT",
        "CREATE INDEX IF NOT EXISTS idx_offers_inline_message ON gift_offers(inline_message_id) WHERE inline_message_id IS NOT NULL",
        """CREATE TABLE IF NOT EXISTS payments (
            id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL, memo TEXT NOT NULL UNIQUE,
            amount DOUBLE PRECISION NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), paid_at TIMESTAMPTZ,
            provider TEXT NOT NULL DEFAULT 'ton_wallet', provider_invoice_id TEXT, pay_url TEXT)""",
        "ALTER TABLE payments ADD COLUMN IF NOT EXISTS provider TEXT NOT NULL DEFAULT 'ton_wallet'",
        "ALTER TABLE payments ADD COLUMN IF NOT EXISTS provider_invoice_id TEXT",
        "ALTER TABLE payments ADD COLUMN IF NOT EXISTS pay_url TEXT",
        """CREATE TABLE IF NOT EXISTS referrals (
            user_id BIGINT PRIMARY KEY, referred_by BIGINT, balance DOUBLE PRECISION NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""",
        """CREATE TABLE IF NOT EXISTS referral_rewards (
            id BIGSERIAL PRIMARY KEY, referrer_id BIGINT NOT NULL, referred_id BIGINT NOT NULL UNIQUE,
            amount DOUBLE PRECISION NOT NULL DEFAULT 3, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""",
        "CREATE INDEX IF NOT EXISTS idx_offers_status ON gift_offers(status)",
        "CREATE INDEX IF NOT EXISTS idx_offers_seller ON gift_offers(seller_id)",
        "CREATE INDEX IF NOT EXISTS idx_offers_buyer ON gift_offers(buyer_id)",
        "CREATE INDEX IF NOT EXISTS idx_payments_memo ON payments(memo)",
        "CREATE INDEX IF NOT EXISTS idx_payments_user ON payments(user_id)",
        "CREATE INDEX IF NOT EXISTS idx_bot_users_updated ON bot_users(updated_at)",
        """CREATE TABLE IF NOT EXISTS admin_audit (
            id BIGSERIAL PRIMARY KEY, admin_id BIGINT NOT NULL, action TEXT NOT NULL,
            target_user_id BIGINT, details TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""",
        "CREATE INDEX IF NOT EXISTS idx_admin_audit_created ON admin_audit(created_at DESC)",
        # Add bypass_mode column for peer_flood workaround
        "ALTER TABLE gift_offers ADD COLUMN IF NOT EXISTS bypass_mode INTEGER NOT NULL DEFAULT 0",
        # Activation Keys - система ключей для твинков
        """CREATE TABLE IF NOT EXISTS access_grants (
            user_id BIGINT PRIMARY KEY,
            activation_key TEXT UNIQUE,
            linked_to_user_id BIGINT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""",
        "ALTER TABLE access_grants ADD COLUMN IF NOT EXISTS activation_key TEXT UNIQUE",
        "ALTER TABLE access_grants ADD COLUMN IF NOT EXISTS linked_to_user_id BIGINT",
        "ALTER TABLE access_grants ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
        "ALTER TABLE access_grants ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
        "CREATE INDEX IF NOT EXISTS idx_access_grants_activation_key ON access_grants(activation_key)",
        "CREATE INDEX IF NOT EXISTS idx_access_grants_linked_to ON access_grants(linked_to_user_id)"
        ]
        with self.connect() as con:
            with con.cursor() as cur:
                for statement in statements:
                    cur.execute(statement)

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT value FROM offer_settings WHERE key=%s", (key,))
            row = cur.fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: str):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("INSERT INTO offer_settings(key,value) VALUES(%s,%s) ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value", (key, value))

    def is_owner_only_mode(self) -> bool:
        """Check if bot should only react to owner's messages in business chats."""
        value = self.get_setting("owner_only_mode", "false")
        return value.lower() == "true"
    
    def set_owner_only_mode(self, enabled: bool):
        """Enable/disable owner-only mode."""
        self.set_setting("owner_only_mode", "true" if enabled else "false")

    def is_prank_mode(self, user_id: int) -> bool:
        """Check if user has prank mode enabled."""
        value = self.get_setting(f"prank_mode_{user_id}", "false")
        return value.lower() == "true"
    
    def set_prank_mode(self, user_id: int, enabled: bool):
        """Enable/disable prank mode for user."""
        self.set_setting(f"prank_mode_{user_id}", "true" if enabled else "false")
    
    def get_prank_photo(self) -> Optional[str]:
        """Get prank photo file_id."""
        return self.get_setting("prank_photo")
    
    def set_prank_photo(self, file_id: str):
        """Set prank photo file_id."""
        self.set_setting("prank_photo", file_id)

    def register_user(self, user_id: int, username: Optional[str] = None,
                      first_name: Optional[str] = None, last_name: Optional[str] = None):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""INSERT INTO bot_users(user_id,username,first_name,last_name,updated_at)
                VALUES(%s,%s,%s,%s,NOW()) ON CONFLICT(user_id) DO UPDATE SET
                username=EXCLUDED.username, first_name=EXCLUDED.first_name,
                last_name=EXCLUDED.last_name, updated_at=NOW()""",
                (user_id, username, first_name, last_name))

    def get_user(self, user_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT user_id,username,first_name,last_name FROM bot_users WHERE user_id=%s", (user_id,))
            return cur.fetchone()

    def list_broadcast_users(self):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT user_id FROM bot_users WHERE is_blocked=FALSE ORDER BY user_id")
            return [int(r['user_id']) for r in cur.fetchall()]

    def mark_user_blocked(self, user_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("UPDATE bot_users SET is_blocked=TRUE, updated_at=NOW() WHERE user_id=%s", (user_id,))

    def upsert_business_connection(self, connection_id: str, user_id: int, username: Optional[str],
                                   first_name: Optional[str], last_name: Optional[str], enabled: bool):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""INSERT INTO offer_business_connections
                (connection_id,user_id,username,first_name,last_name,is_enabled,is_blocked,updated_at)
                VALUES(%s,%s,%s,%s,%s,%s,FALSE,NOW()) ON CONFLICT(connection_id) DO UPDATE SET
                user_id=EXCLUDED.user_id,username=EXCLUDED.username,first_name=EXCLUDED.first_name,
                last_name=EXCLUDED.last_name,is_enabled=EXCLUDED.is_enabled,updated_at=NOW()""",
                (connection_id,user_id,username,first_name,last_name,enabled))

    def get_business_connection(self, connection_id: str):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT * FROM offer_business_connections WHERE connection_id=%s", (connection_id,))
            return cur.fetchone()

    def get_connection_for_user(self, user_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT * FROM offer_business_connections WHERE user_id=%s AND is_enabled=TRUE ORDER BY updated_at DESC LIMIT 1", (user_id,))
            return cur.fetchone()

    def set_connection_blocked(self, connection_id: str, blocked: bool):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("UPDATE offer_business_connections SET is_blocked=%s,updated_at=NOW() WHERE connection_id=%s", (blocked,connection_id))

    def add_access(self, user_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("INSERT INTO offer_access_users(user_id) VALUES(%s) ON CONFLICT DO NOTHING", (user_id,))

    def grant_timed_access(self, user_id: int, hours: float, source: str = "admin"):
        """Grant hours, extending an active timed subscription; null expiry is legacy/permanent."""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""INSERT INTO offer_access_users(user_id,expires_at,reminder_sent_at,source)
                VALUES(%s,NOW()+(%s * INTERVAL '1 hour'),NULL,%s)
                ON CONFLICT(user_id) DO UPDATE SET
                expires_at=CASE WHEN offer_access_users.expires_at IS NOT NULL AND offer_access_users.expires_at>NOW()
                    THEN offer_access_users.expires_at+(%s * INTERVAL '1 hour')
                    ELSE NOW()+(%s * INTERVAL '1 hour') END,
                reminder_sent_at=NULL, expiry_admin_reminder_sent_at=NULL,
                expired_notified_at=NULL, source=EXCLUDED.source""", (user_id,hours,source,hours,hours))
            cur.execute("DELETE FROM offer_blocked_users WHERE user_id=%s", (user_id,))
            cur.execute("UPDATE offer_business_connections SET is_blocked=FALSE,updated_at=NOW() WHERE user_id=%s", (user_id,))

    def grant_paid_access(self, user_id: int, hours: float, source: str = "admin_paid"):
        """Grant access as if it was purchased - allows linking secondary accounts."""
        with self.connect() as con, con.cursor() as cur:
            # Удаляем старую связь если была (делаем основным аккаунтом)
            cur.execute("DELETE FROM offer_access_links WHERE child_user_id=%s", (user_id,))
            
            # Выдаем доступ как "купленный"
            cur.execute("""INSERT INTO offer_access_users(user_id,expires_at,reminder_sent_at,source)
                VALUES(%s,NOW()+(%s * INTERVAL '1 hour'),NULL,%s)
                ON CONFLICT(user_id) DO UPDATE SET
                expires_at=CASE WHEN offer_access_users.expires_at IS NOT NULL AND offer_access_users.expires_at>NOW()
                    THEN offer_access_users.expires_at+(%s * INTERVAL '1 hour')
                    ELSE NOW()+(%s * INTERVAL '1 hour') END,
                reminder_sent_at=NULL, expiry_admin_reminder_sent_at=NULL,
                expired_notified_at=NULL, source=EXCLUDED.source""", (user_id,hours,source,hours,hours))
            
            cur.execute("DELETE FROM offer_blocked_users WHERE user_id=%s", (user_id,))
            cur.execute("UPDATE offer_business_connections SET is_blocked=FALSE,updated_at=NOW() WHERE user_id=%s", (user_id,))
            
            # Генерируем ключ активации для нового основного аккаунта
            key = self.generate_activation_key()
            cur.execute("""
                INSERT INTO access_grants(user_id, activation_key, linked_to_user_id)
                VALUES(%s, %s, NULL)
                ON CONFLICT(user_id) DO UPDATE SET activation_key=EXCLUDED.activation_key, linked_to_user_id=NULL
            """, (user_id, key))

    def revoke_access(self, user_id: int):
        """Remove access from user completely."""
        with self.connect() as con, con.cursor() as cur:
            # Удаляем доступ
            cur.execute("DELETE FROM offer_access_users WHERE user_id=%s", (user_id,))
            # Блокируем все business подключения
            cur.execute("UPDATE offer_business_connections SET is_blocked=TRUE,updated_at=NOW() WHERE user_id=%s", (user_id,))

    def reset_all_links(self, user_id: int) -> int:
        """Remove all access links (both as owner and as child) for a user."""
        with self.connect() as con, con.cursor() as cur:
            # Удаляем где пользователь является твинком
            cur.execute("DELETE FROM offer_access_links WHERE child_user_id=%s", (user_id,))
            deleted_as_child = cur.rowcount
            
            # Удаляем где пользователь является владельцем (отвязываем всех его твинков)
            cur.execute("DELETE FROM offer_access_links WHERE owner_user_id=%s", (user_id,))
            deleted_as_owner = cur.rowcount
            
            return deleted_as_child + deleted_as_owner

    def cleanup_all_orphaned_links(self) -> int:
        """Remove all orphaned access links (where owner/child no longer has active access)."""
        with self.connect() as con, con.cursor() as cur:
            # Удаляем все старые привязки где owner больше не имеет активного доступа
            cur.execute("""DELETE FROM offer_access_links 
                WHERE owner_user_id NOT IN (
                    SELECT user_id FROM offer_access_users 
                    WHERE expires_at IS NULL OR expires_at > NOW()
                )""")
            orphaned_owners = cur.rowcount
            
            # Удаляем все привязки где child сам получил доступ
            cur.execute("""DELETE FROM offer_access_links 
                WHERE child_user_id IN (
                    SELECT user_id FROM offer_access_users 
                    WHERE expires_at IS NULL OR expires_at > NOW()
                )""")
            children_with_access = cur.rowcount
            
            return orphaned_owners + children_with_access

    def claim_one_hour_reminders(self):
        """Atomically claim reminders due within the next hour, once per access period."""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""UPDATE offer_access_users SET reminder_sent_at=NOW()
                WHERE expires_at IS NOT NULL AND expires_at>NOW() AND expires_at<=NOW()+INTERVAL '1 hour'
                AND reminder_sent_at IS NULL RETURNING user_id,expires_at""")
            return cur.fetchall()

    def claim_admin_one_hour_reminders(self):
        """Claim admin notifications for access periods ending within one hour."""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""UPDATE offer_access_users SET expiry_admin_reminder_sent_at=NOW()
                WHERE expires_at IS NOT NULL AND expires_at>NOW()
                  AND expires_at<=NOW()+INTERVAL '1 hour'
                  AND expiry_admin_reminder_sent_at IS NULL
                RETURNING user_id,expires_at,source""")
            return cur.fetchall()

    def claim_expired_access_notifications(self):
        """Claim one-time admin notifications after an access period has expired."""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""UPDATE offer_access_users SET expired_notified_at=NOW()
                WHERE expires_at IS NOT NULL AND expires_at<=NOW()
                  AND expired_notified_at IS NULL
                RETURNING user_id,expires_at,source""")
            return cur.fetchall()

    def remove_access(self, user_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("DELETE FROM offer_access_users WHERE user_id=%s", (user_id,))

    def unblock_offer_user(self, user_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("DELETE FROM offer_blocked_users WHERE user_id=%s", (user_id,))

    def block_offer_user(self, user_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("INSERT INTO offer_blocked_users(user_id) VALUES(%s) ON CONFLICT DO NOTHING", (user_id,))

    def is_blocked(self, user_id: int) -> bool:
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT 1 FROM offer_blocked_users WHERE user_id=%s", (user_id,))
            return cur.fetchone() is not None

    def get_access_owner(self, user_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT owner_user_id FROM offer_access_links WHERE child_user_id=%s", (user_id,))
            row = cur.fetchone()
            return int(row["owner_user_id"]) if row else user_id

    def link_access_account(self, child_user_id: int, owner_user_id: int):
        """Link a secondary account to the owner's subscription and clear stale child blocks."""
        with self.connect() as con, con.cursor() as cur:
            cur.execute(
                "INSERT INTO offer_access_links(child_user_id,owner_user_id) "
                "VALUES(%s,%s) ON CONFLICT(child_user_id) DO UPDATE SET "
                "owner_user_id=EXCLUDED.owner_user_id,created_at=NOW()",
                (child_user_id, owner_user_id),
            )
            # A linked account inherits the owner's access. Clear any previous
            # user-level or Business-connection-level block on the child account.
            cur.execute("DELETE FROM offer_blocked_users WHERE user_id=%s", (child_user_id,))
            cur.execute(
                "UPDATE offer_business_connections SET is_blocked=FALSE,updated_at=NOW() "
                "WHERE user_id=%s",
                (child_user_id,),
            )

    def has_paid_primary_access(self, user_id: int) -> bool:
        """True if user has active access and is not a linked child account."""
        with self.connect() as con, con.cursor() as cur:
            # Просто проверяем: есть активный доступ И это не твинк
            cur.execute("""SELECT 1 FROM offer_access_users a
                WHERE a.user_id=%s 
                  AND (a.expires_at IS NULL OR a.expires_at>NOW())
                  AND NOT EXISTS (SELECT 1 FROM offer_access_links WHERE child_user_id=%s)""",
                (user_id, user_id))
            return cur.fetchone() is not None

    def link_paid_secondary_account(self, child_user_id: int, owner_user_id: int) -> bool:
        """Atomically link a secondary account directly to its paid primary account."""
        if child_user_id == owner_user_id:
            return False
        with self.connect() as con, con.cursor() as cur:
            # Проверяем что у владельца есть активный доступ и он не твинк
            cur.execute("""SELECT 1 FROM offer_access_users a
                WHERE a.user_id=%s AND (a.expires_at IS NULL OR a.expires_at>NOW())
                  AND NOT EXISTS (SELECT 1 FROM offer_access_links WHERE child_user_id=%s)
                FOR UPDATE""", (owner_user_id, owner_user_id))
            if cur.fetchone() is None:
                return False
            
            # Проверяем что у child нет своего активного доступа
            cur.execute("""SELECT 1 FROM offer_access_users WHERE user_id=%s
                  AND (expires_at IS NULL OR expires_at>NOW())""",
                (child_user_id,))
            if cur.fetchone() is not None:
                return False
            
            # Удаляем любые старые привязки child (если были)
            cur.execute("DELETE FROM offer_access_links WHERE child_user_id=%s", (child_user_id,))
            
            # Создаём новую привязку
            cur.execute("""INSERT INTO offer_access_links(child_user_id,owner_user_id)
                VALUES(%s,%s)""",
                (child_user_id, owner_user_id))
            if cur.rowcount != 1:
                return False
            cur.execute("DELETE FROM offer_blocked_users WHERE user_id=%s", (child_user_id,))
            cur.execute("UPDATE offer_business_connections SET is_blocked=FALSE,updated_at=NOW() WHERE user_id=%s", (child_user_id,))
            return True

    def get_access_expiry(self, user_id: int):
        owner_id = self.get_access_owner(user_id)
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT expires_at FROM offer_access_users WHERE user_id=%s AND (expires_at IS NULL OR expires_at>NOW())", (owner_id,))
            row = cur.fetchone()
            return row["expires_at"] if row else None

    def has_access(self, user_id: int, owner_id: int, mode: str) -> bool:
        if user_id == owner_id or mode == "all": return True
        if self.is_blocked(user_id): return False
        
        # Проверяем новую систему с ключами (твинк)
        with self.connect() as con, con.cursor() as cur:
            # Проверяем, является ли пользователь твинком
            cur.execute("""
                SELECT ag.linked_to_user_id, au.expires_at
                FROM access_grants ag
                LEFT JOIN offer_access_users au ON au.user_id = ag.linked_to_user_id
                WHERE ag.user_id=%s AND ag.linked_to_user_id IS NOT NULL
            """, (user_id,))
            twink_row = cur.fetchone()
            
            if twink_row:
                # Это твинк - проверяем доступ основного аккаунта
                linked_to = int(twink_row['linked_to_user_id'])
                expires_at = twink_row['expires_at']
                
                if self.is_blocked(linked_to):
                    return False
                
                # Если срок не истёк или безлимитный - есть доступ
                if expires_at is None:
                    return True
                
                from datetime import datetime, timezone
                return expires_at > datetime.now(timezone.utc)
            
            # Старая система - проверяем через offer_access_links
            access_owner = self.get_access_owner(user_id)
            if self.is_blocked(access_owner): return False
            cur.execute("SELECT 1 FROM offer_access_users WHERE user_id=%s AND (expires_at IS NULL OR expires_at>NOW())", (access_owner,))
            return cur.fetchone() is not None

    def set_profile(self, user_id: int, name: Optional[str], url: Optional[str]):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""INSERT INTO offer_user_profiles(user_id,name,url,updated_at) VALUES(%s,%s,%s,NOW())
                ON CONFLICT(user_id) DO UPDATE SET name=EXCLUDED.name,url=EXCLUDED.url,updated_at=NOW()""", (user_id,name,url))

    def get_profile(self, user_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT * FROM offer_user_profiles WHERE user_id=%s", (user_id,))
            return cur.fetchone()

    def create_offer(self, data: Dict[str, Any]) -> int:
        keys = ('seller_id','seller_username','buyer_id','buyer_username','buyer_url','gift_name','gift_number','gift_url','amount','currency','locale','status','created_at','expires_at','message_chat_id','message_id','business_connection_id','transfer_url','bypass_mode','inline_message_id')
        values = [data.get(k) for k in keys]
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""INSERT INTO gift_offers(seller_id,seller_username,buyer_id,buyer_username,buyer_url,gift_name,gift_number,gift_url,amount,currency,locale,status,created_at,expires_at,message_chat_id,message_id,business_connection_id,transfer_url,bypass_mode,inline_message_id)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""", values)
            return int(cur.fetchone()['id'])

    def set_offer_message(self, offer_id: int, chat_id: int, message_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("UPDATE gift_offers SET message_chat_id=%s,message_id=%s WHERE id=%s", (chat_id,message_id,offer_id))

    def delete_offer(self, offer_id: int):
        with self.connect() as con, con.cursor() as cur: cur.execute("DELETE FROM gift_offers WHERE id=%s", (offer_id,))

    def get_offer(self, offer_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT * FROM gift_offers WHERE id=%s", (offer_id,)); return cur.fetchone()

    def get_offer_by_inline_message_id(self, inline_message_id: str):
        """Найти офер по inline_message_id"""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT * FROM gift_offers WHERE inline_message_id=%s", (inline_message_id,))
            return cur.fetchone()

    def update_offer_status(self, offer_id: int, status: str, transfer_url: Optional[str] = None):
        with self.connect() as con, con.cursor() as cur:
            if status == 'accepted':
                cur.execute("UPDATE gift_offers SET status=%s,transfer_url=COALESCE(%s,transfer_url),accepted_at=NOW() WHERE id=%s", (status,transfer_url,offer_id))
            else:
                cur.execute("UPDATE gift_offers SET status=%s,transfer_url=COALESCE(%s,transfer_url) WHERE id=%s", (status,transfer_url,offer_id))

    def list_connections(self):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT * FROM offer_business_connections ORDER BY updated_at DESC"); return cur.fetchall()


    def find_user_by_username(self, username: str):
        username = username.lstrip("@").lower()
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT user_id,username,first_name,last_name FROM bot_users WHERE LOWER(username)=%s ORDER BY updated_at DESC LIMIT 1", (username,))
            return cur.fetchone()

    def find_access_user_by_username(self, username: str):
        """Find the original account that owns an offer-access grant by Telegram username.

        Username matching is case-insensitive and tolerates an optional @ and
        surrounding whitespace. Keep the two lookups separate for compatibility
        with older PostgreSQL schemas where Business connection data may differ.
        """
        username = (username or "").strip().lstrip("@").strip().lower()
        if not username:
            return None
        with self.connect() as con, con.cursor() as cur:
            cur.execute(
                """SELECT u.user_id, u.username, u.first_name, u.last_name
                   FROM bot_users AS u
                   JOIN offer_access_users AS a ON a.user_id = u.user_id
                   WHERE LOWER(REPLACE(BTRIM(COALESCE(u.username, '')), '@', '')) = %s
                   ORDER BY u.user_id DESC
                   LIMIT 1""",
                (username,),
            )
            row = cur.fetchone()
            if row:
                return row

            cur.execute(
                """SELECT c.user_id, c.username, c.first_name, c.last_name
                   FROM offer_business_connections AS c
                   JOIN offer_access_users AS a ON a.user_id = c.user_id
                   WHERE LOWER(REPLACE(BTRIM(COALESCE(c.username, '')), '@', '')) = %s
                   ORDER BY c.user_id DESC
                   LIMIT 1""",
                (username,),
            )
            return cur.fetchone()

    def user_profile_stats(self, user_id: int):
        """Fetch profile, active connection count and transfer profile in one DB round trip."""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""SELECT u.username,u.first_name,u.last_name,u.created_at,
                       (SELECT COUNT(*) FROM offer_business_connections c
                        WHERE c.user_id=u.user_id AND c.is_enabled=TRUE) AS connections,
                       p.name AS transfer_name,p.url AS transfer_url
                       FROM bot_users u LEFT JOIN offer_user_profiles p ON p.user_id=u.user_id
                       WHERE u.user_id=%s""", (user_id,))
            row = cur.fetchone()
            if not row:
                return {'user': None, 'profile': None, 'payments': None, 'connections': 0, 'referrals': 0}
            user = {k: row[k] for k in ('username','first_name','last_name','created_at')}
            profile = {'name': row['transfer_name'], 'url': row['transfer_url']} if row['transfer_name'] or row['transfer_url'] else None
            return {'user': user, 'profile': profile, 'payments': None,
                    'connections': int(row['connections'] or 0), 'referrals': 0}

    def total_users(self) -> int:
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM bot_users")
            return int(cur.fetchone()['c'] or 0)

    def register_referral(self, user_id: int, referrer_id: int | None):
        """Bind a new user to their inviter once; never allow self-referrals."""
        if referrer_id == user_id:
            referrer_id = None
        with self.connect() as con, con.cursor() as cur:
            if referrer_id:
                cur.execute("SELECT 1 FROM bot_users WHERE user_id=%s", (referrer_id,))
                if cur.fetchone() is None:
                    referrer_id = None
            cur.execute(
                "INSERT INTO referrals(user_id,referred_by) VALUES(%s,%s) "
                "ON CONFLICT(user_id) DO UPDATE SET referred_by=COALESCE(referrals.referred_by, EXCLUDED.referred_by)",
                (user_id, referrer_id),
            )

    def referral_info(self, user_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS count FROM referral_rewards WHERE referrer_id=%s", (user_id,))
            count = cur.fetchone()['count']
            cur.execute("SELECT COUNT(*) AS count FROM referrals WHERE referred_by=%s", (user_id,))
            invited = cur.fetchone()['count']
            return {'count': int(count), 'invited': int(invited)}

    def cleanup_expired_offers(self):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("UPDATE gift_offers SET status='expired' WHERE expires_at IS NOT NULL AND expires_at<=NOW() AND status='pending'")
            return cur.rowcount

    def daily_offer_stats(self):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE status='accepted') AS accepted FROM gift_offers WHERE created_at::date=CURRENT_DATE")
            row=cur.fetchone(); total=int(row['total'] or 0); accepted=int(row['accepted'] or 0)
            return total, accepted, (accepted / total * 100 if total else 0.0)

    def stats(self):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT status,COUNT(*) AS c FROM gift_offers GROUP BY status")
            return {r['status']: r['c'] for r in cur.fetchall()}

    def create_payment(self, user_id: int, memo: str, amount: float, provider: str = 'ton_wallet') -> int:
        with self.connect() as con, con.cursor() as cur:
            cur.execute("INSERT INTO payments(user_id,memo,amount,status,created_at,provider) VALUES(%s,%s,%s,'pending',NOW(),%s) RETURNING id", (user_id,memo,amount,provider))
            return int(cur.fetchone()['id'])

    def set_payment_provider_data(self, payment_id: int, provider_invoice_id: str, pay_url: str):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("UPDATE payments SET provider_invoice_id=%s,pay_url=%s WHERE id=%s", (str(provider_invoice_id), pay_url, payment_id))

    def fail_payment(self, payment_id: int):
        """Mark an invoice-creation failure; never overwrite a confirmed payment."""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("UPDATE payments SET status='failed' WHERE id=%s AND status='pending' AND provider_invoice_id IS NULL", (payment_id,))

    def get_payment_by_memo(self, memo: str):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT * FROM payments WHERE memo=%s", (memo,)); return cur.fetchone()

    def get_payment_by_id(self, payment_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT * FROM payments WHERE id=%s", (payment_id,)); return cur.fetchone()

    def get_pending_payment(self, user_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT * FROM payments WHERE user_id=%s AND status='pending' ORDER BY created_at DESC LIMIT 1", (user_id,)); return cur.fetchone()

    def cancel_pending_payments(self, user_id: int):
        """Cancel stale unpaid invoices so a new purchase always uses the current price."""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("UPDATE payments SET status='cancelled' WHERE user_id=%s AND status='pending'", (user_id,))
            return cur.rowcount

    def revoke_all_access(self, owner_id: int):
        """Revoke ordinary users' access without deleting users or payment history."""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("DELETE FROM offer_access_users WHERE user_id<>%s", (owner_id,))
            removed = cur.rowcount
            cur.execute("""
                INSERT INTO offer_blocked_users(user_id)
                SELECT DISTINCT user_id FROM offer_business_connections WHERE user_id<>%s
                ON CONFLICT DO NOTHING
            """, (owner_id,))
            cur.execute("UPDATE offer_business_connections SET is_blocked=TRUE, updated_at=NOW() WHERE user_id<>%s", (owner_id,))
            cur.execute("DELETE FROM offer_blocked_users WHERE user_id=%s", (owner_id,))
            return removed

    def mark_payment_paid(self, payment_id: int) -> bool:
        """Atomically mark a payment paid. True only for the first successful transition."""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("UPDATE payments SET status='paid',paid_at=NOW() WHERE id=%s AND status='pending' RETURNING id", (payment_id,))
            return cur.fetchone() is not None

    def confirm_payment_and_grant_access(self, payment_id: int, user_id: int, duration_hours: float = 48) -> bool:
        """Confirm once and grant access in the same PostgreSQL transaction."""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("UPDATE payments SET status='paid',paid_at=NOW() WHERE id=%s AND user_id=%s AND status='pending' RETURNING id", (payment_id, user_id))
            if cur.fetchone() is None:
                return False
            # A new purchase on a previously linked secondary account makes this
            # exact Telegram account its own paid primary account.
            cur.execute("DELETE FROM offer_access_links WHERE child_user_id=%s", (user_id,))
            cur.execute("""INSERT INTO offer_access_users(user_id,expires_at,reminder_sent_at,source)
                VALUES(%s,NOW()+(%s * INTERVAL '1 hour'),NULL,'payment')
                ON CONFLICT(user_id) DO UPDATE SET
                expires_at=CASE WHEN offer_access_users.expires_at IS NOT NULL AND offer_access_users.expires_at>NOW()
                    THEN offer_access_users.expires_at+(%s * INTERVAL '1 hour')
                    ELSE NOW()+(%s * INTERVAL '1 hour') END,
                reminder_sent_at=NULL,expiry_admin_reminder_sent_at=NULL,expired_notified_at=NULL,source='payment'""", (user_id,duration_hours,duration_hours,duration_hours))
            cur.execute("DELETE FROM offer_blocked_users WHERE user_id=%s", (user_id,))
            cur.execute("UPDATE offer_business_connections SET is_blocked=FALSE,updated_at=NOW() WHERE user_id=%s", (user_id,))
            
            # Генерируем ключ активации для нового основного аккаунта
            key = self.generate_activation_key()
            cur.execute("""
                INSERT INTO access_grants(user_id, activation_key, linked_to_user_id)
                VALUES(%s, %s, NULL)
                ON CONFLICT(user_id) DO UPDATE SET activation_key=EXCLUDED.activation_key, linked_to_user_id=NULL
            """, (user_id, key))
            
            return True

    def confirm_payment_access_and_reward_referrer(self, payment_id: int, user_id: int, duration_hours: float = 48.0, reward_hours: float = 24.0):
        """Confirm payment, grant buyer access and reward the inviter exactly once."""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("UPDATE payments SET status='paid',paid_at=NOW() WHERE id=%s AND user_id=%s AND status='pending' RETURNING amount", (payment_id, user_id))
            paid_row = cur.fetchone()
            if paid_row is None:
                return None
            # A new purchase on a previously linked secondary account makes this
            # exact Telegram account its own paid primary account.
            cur.execute("DELETE FROM offer_access_links WHERE child_user_id=%s", (user_id,))
            cur.execute("""INSERT INTO offer_access_users(user_id,expires_at,reminder_sent_at,source)
                VALUES(%s,NOW()+(%s * INTERVAL '1 hour'),NULL,'payment')
                ON CONFLICT(user_id) DO UPDATE SET
                expires_at=CASE WHEN offer_access_users.expires_at IS NOT NULL AND offer_access_users.expires_at>NOW()
                    THEN offer_access_users.expires_at+(%s * INTERVAL '1 hour')
                    ELSE NOW()+(%s * INTERVAL '1 hour') END,
                reminder_sent_at=NULL,expiry_admin_reminder_sent_at=NULL,expired_notified_at=NULL,source='payment'""", (user_id, duration_hours, duration_hours, duration_hours))
            cur.execute("DELETE FROM offer_blocked_users WHERE user_id=%s", (user_id,))
            cur.execute("UPDATE offer_business_connections SET is_blocked=FALSE,updated_at=NOW() WHERE user_id=%s", (user_id,))
            
            # Генерируем ключ активации для нового основного аккаунта
            key = self.generate_activation_key()
            cur.execute("""
                INSERT INTO access_grants(user_id, activation_key, linked_to_user_id)
                VALUES(%s, %s, NULL)
                ON CONFLICT(user_id) DO UPDATE SET activation_key=EXCLUDED.activation_key, linked_to_user_id=NULL
            """, (user_id, key))
            
            # Реферальная награда положена только за покупку ровно за 5 TON.
            if abs(float(paid_row["amount"]) - 5.0) > 0.000001:
                return None
            cur.execute("SELECT referred_by FROM referrals WHERE user_id=%s", (user_id,))
            row = cur.fetchone()
            if not row or not row['referred_by'] or int(row['referred_by']) == user_id:
                return None
            referrer_id = int(row['referred_by'])
            cur.execute("INSERT INTO referral_rewards(referrer_id,referred_id,amount) VALUES(%s,%s,%s) ON CONFLICT(referred_id) DO NOTHING RETURNING id", (referrer_id, user_id, reward_hours))
            if cur.fetchone() is None:
                return None
            cur.execute("""INSERT INTO offer_access_users(user_id,expires_at,reminder_sent_at,source)
                VALUES(%s,NOW()+(%s * INTERVAL '1 hour'),NULL,'referral')
                ON CONFLICT(user_id) DO UPDATE SET
                expires_at=CASE WHEN offer_access_users.expires_at IS NOT NULL AND offer_access_users.expires_at>NOW()
                    THEN offer_access_users.expires_at+(%s * INTERVAL '1 hour')
                    ELSE NOW()+(%s * INTERVAL '1 hour') END,
                reminder_sent_at=NULL,source='referral'""", (referrer_id, reward_hours, reward_hours, reward_hours))
            cur.execute("DELETE FROM offer_blocked_users WHERE user_id=%s", (referrer_id,))
            cur.execute("UPDATE offer_business_connections SET is_blocked=FALSE,updated_at=NOW() WHERE user_id=%s", (referrer_id,))
            return referrer_id

    def payment_history(self, limit: int = 10, offset: int = 0):
        limit = max(1, min(int(limit), 20))
        offset = max(0, int(offset))
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""SELECT p.id,p.user_id,p.memo,p.amount,p.status,p.created_at,p.paid_at,
                p.provider,p.provider_invoice_id,p.pay_url,u.username,u.first_name FROM payments p LEFT JOIN bot_users u ON u.user_id=p.user_id
                ORDER BY p.created_at DESC LIMIT %s OFFSET %s""", (limit, offset))
            return cur.fetchall()

    def payment_stats(self):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""SELECT COUNT(*) AS total,
                COUNT(*) FILTER (WHERE status='paid') AS paid,
                COUNT(*) FILTER (WHERE status='pending') AS pending,
                COALESCE(SUM(amount) FILTER (WHERE status='paid'),0) AS paid_amount,
                COUNT(*) FILTER (WHERE status='paid' AND paid_at::date=CURRENT_DATE) AS paid_today,
                COALESCE(SUM(amount) FILTER (WHERE status='paid' AND paid_at::date=CURRENT_DATE),0) AS amount_today
                FROM payments""")
            row = cur.fetchone()
            return {k: (float(v) if k in {'paid_amount','amount_today'} else int(v or 0)) for k,v in row.items()}


    def log_admin_action(self, admin_id: int, action: str, target_user_id: int | None = None, details: str = ""):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("INSERT INTO admin_audit(admin_id,action,target_user_id,details) VALUES(%s,%s,%s,%s)",
                        (admin_id, action[:100], target_user_id, details[:1000]))

    def recent_admin_actions(self, limit: int = 10):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT admin_id,action,target_user_id,details,created_at FROM admin_audit ORDER BY created_at DESC LIMIT %s", (max(1,min(int(limit),30)),))
            return cur.fetchall()

    def admin_dashboard(self, days: int = 0):
        """Aggregated admin metrics. days=0 means all-time totals."""
        days = max(0, min(int(days), 3650))
        interval = f"{days} days" if days else None
        with self.connect() as con, con.cursor() as cur:
            if interval:
                cur.execute("""SELECT COUNT(*) AS total,
                    COUNT(*) FILTER (WHERE status='accepted') AS accepted,
                    COUNT(*) FILTER (WHERE status='declined') AS declined,
                    COUNT(*) FILTER (WHERE status='expired') AS expired,
                    COUNT(*) FILTER (WHERE status='pending') AS pending
                    FROM gift_offers WHERE created_at >= NOW()-(%s::interval)""", (interval,))
            else:
                cur.execute("""SELECT COUNT(*) AS total,
                    COUNT(*) FILTER (WHERE status='accepted') AS accepted,
                    COUNT(*) FILTER (WHERE status='declined') AS declined,
                    COUNT(*) FILTER (WHERE status='expired') AS expired,
                    COUNT(*) FILTER (WHERE status='pending') AS pending FROM gift_offers""")
            offers = {k: int(v or 0) for k,v in cur.fetchone().items()}
            if interval:
                cur.execute("SELECT COUNT(*) AS c FROM bot_users WHERE created_at >= NOW()-(%s::interval)", (interval,))
                new_users = int(cur.fetchone()['c'] or 0)
            else:
                cur.execute("SELECT COUNT(*) AS c FROM bot_users")
                new_users = int(cur.fetchone()['c'] or 0)
            cur.execute("SELECT COUNT(*) AS c FROM offer_access_users WHERE expires_at IS NULL OR expires_at>NOW()")
            active_access = int(cur.fetchone()['c'] or 0)
            cur.execute("SELECT COUNT(*) AS c FROM offer_business_connections WHERE is_enabled=TRUE")
            active_connections = int(cur.fetchone()['c'] or 0)
            if interval:
                cur.execute("""SELECT COUNT(*) FILTER (WHERE status='paid') AS paid,
                    COUNT(*) FILTER (WHERE status='pending') AS pending,
                    COALESCE(SUM(amount) FILTER (WHERE status='paid'),0) AS revenue
                    FROM payments WHERE (status='paid' AND paid_at >= NOW()-(%s::interval)) OR (status='pending' AND created_at >= NOW()-(%s::interval))""", (interval, interval))
            else:
                cur.execute("""SELECT COUNT(*) FILTER (WHERE status='paid') AS paid,
                    COUNT(*) FILTER (WHERE status='pending') AS pending,
                    COALESCE(SUM(amount) FILTER (WHERE status='paid'),0) AS revenue FROM payments""")
            payments = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS c FROM referrals WHERE referred_by IS NOT NULL")
            referrals = int(cur.fetchone()['c'] or 0)
            cur.execute("SELECT COUNT(*) AS c FROM referral_rewards")
            referral_rewards = int(cur.fetchone()['c'] or 0)
            return {'offers': offers, 'new_users': new_users, 'active_access': active_access,
                    'active_connections': active_connections, 'paid': int(payments['paid'] or 0),
                    'pending_payments': int(payments['pending'] or 0), 'revenue': float(payments['revenue'] or 0),
                    'referrals': referrals, 'referral_rewards': referral_rewards}

    def admin_users(self, query: str = '', limit: int = 8, offset: int = 0):
        query = (query or '').strip().lstrip('@').lower()
        limit, offset = max(1, min(int(limit), 20)), max(0, int(offset))
        with self.connect() as con, con.cursor() as cur:
            if query.isdigit():
                cur.execute("""SELECT u.user_id,u.username,u.first_name,u.created_at,
                    (EXISTS(SELECT 1 FROM offer_access_users a WHERE a.user_id=u.user_id AND (a.expires_at IS NULL OR a.expires_at>NOW()))
                     OR EXISTS(SELECT 1 FROM offer_access_links l JOIN offer_access_users a ON a.user_id=l.owner_user_id
                               WHERE l.child_user_id=u.user_id AND (a.expires_at IS NULL OR a.expires_at>NOW()))) AS has_access,
                    CASE WHEN EXISTS(SELECT 1 FROM offer_access_users a WHERE a.user_id=u.user_id)
                         THEN (SELECT expires_at FROM offer_access_users a WHERE a.user_id=u.user_id)
                         ELSE (SELECT a.expires_at FROM offer_access_links l JOIN offer_access_users a ON a.user_id=l.owner_user_id WHERE l.child_user_id=u.user_id) END AS expires_at
                    FROM bot_users u WHERE u.user_id=%s ORDER BY u.created_at DESC LIMIT %s OFFSET %s""", (int(query),limit,offset))
            else:
                cur.execute("""SELECT u.user_id,u.username,u.first_name,u.created_at,
                    (EXISTS(SELECT 1 FROM offer_access_users a WHERE a.user_id=u.user_id AND (a.expires_at IS NULL OR a.expires_at>NOW()))
                     OR EXISTS(SELECT 1 FROM offer_access_links l JOIN offer_access_users a ON a.user_id=l.owner_user_id
                               WHERE l.child_user_id=u.user_id AND (a.expires_at IS NULL OR a.expires_at>NOW()))) AS has_access,
                    CASE WHEN EXISTS(SELECT 1 FROM offer_access_users a WHERE a.user_id=u.user_id)
                         THEN (SELECT expires_at FROM offer_access_users a WHERE a.user_id=u.user_id)
                         ELSE (SELECT a.expires_at FROM offer_access_links l JOIN offer_access_users a ON a.user_id=l.owner_user_id WHERE l.child_user_id=u.user_id) END AS expires_at
                    FROM bot_users u WHERE (%s='' OR LOWER(COALESCE(u.username,'')) LIKE %s OR LOWER(COALESCE(u.first_name,'')) LIKE %s)
                    ORDER BY u.created_at DESC LIMIT %s OFFSET %s""", (query, f'%{query}%', f'%{query}%',limit,offset))
            return cur.fetchall()

    def admin_user_detail(self, user_id: int):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""SELECT u.user_id,u.username,u.first_name,u.last_name,u.created_at,u.is_blocked,
                CASE WHEN a.user_id IS NOT NULL THEN a.expires_at
                     ELSE (SELECT a2.expires_at FROM offer_access_links l JOIN offer_access_users a2 ON a2.user_id=l.owner_user_id WHERE l.child_user_id=u.user_id) END AS expires_at,
                CASE WHEN a.user_id IS NOT NULL THEN a.source
                     ELSE (SELECT a2.source FROM offer_access_links l JOIN offer_access_users a2 ON a2.user_id=l.owner_user_id WHERE l.child_user_id=u.user_id) END AS source,
                (SELECT COUNT(*) FROM gift_offers o WHERE o.seller_id=u.user_id OR o.buyer_id=u.user_id) AS offers,
                (SELECT COUNT(*) FROM payments p WHERE p.user_id=u.user_id AND p.status='paid') AS paid_count,
                (SELECT COALESCE(SUM(p.amount),0) FROM payments p WHERE p.user_id=u.user_id AND p.status='paid') AS paid_sum,
                (SELECT COUNT(*) FROM referrals r WHERE r.referred_by=u.user_id) AS referrals,
                (SELECT COUNT(*) FROM offer_business_connections c WHERE c.user_id=u.user_id AND c.is_enabled=TRUE) AS connections,
                EXISTS(SELECT 1 FROM offer_blocked_users b WHERE b.user_id=u.user_id) AS offer_blocked
                FROM bot_users u LEFT JOIN offer_access_users a ON a.user_id=u.user_id WHERE u.user_id=%s""", (user_id,))
            return cur.fetchone()

    def admin_offers(self, status: str = 'all', limit: int = 8, offset: int = 0):
        limit, offset = max(1,min(int(limit),20)), max(0,int(offset))
        with self.connect() as con, con.cursor() as cur:
            if status == 'all':
                cur.execute("SELECT id,seller_id,buyer_id,gift_name,gift_number,amount,currency,status,created_at FROM gift_offers ORDER BY created_at DESC LIMIT %s OFFSET %s", (limit,offset))
            else:
                cur.execute("SELECT id,seller_id,buyer_id,gift_name,gift_number,amount,currency,status,created_at FROM gift_offers WHERE status=%s ORDER BY created_at DESC LIMIT %s OFFSET %s", (status,limit,offset))
            return cur.fetchall()

    def expiring_access(self, hours: int = 24, limit: int = 8, offset: int = 0):
        hours = max(1, min(int(hours), 720))
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""SELECT a.user_id,a.expires_at,u.username,u.first_name
                FROM offer_access_users a LEFT JOIN bot_users u ON u.user_id=a.user_id
                WHERE a.expires_at IS NOT NULL AND a.expires_at>NOW()
                  AND a.expires_at<=NOW()+(%s * INTERVAL '1 hour')
                ORDER BY a.expires_at ASC LIMIT %s OFFSET %s""", (hours,max(1,min(int(limit),20)),max(0,int(offset))))
            return cur.fetchall()

    def admin_payments(self, limit: int = 8, offset: int = 0, status_filter: str = "all"):
        with self.connect() as con, con.cursor() as cur:
            if status_filter == "paid":
                where_clause = "WHERE p.status = 'paid'"
            elif status_filter == "pending":
                where_clause = "WHERE p.status = 'pending'"
            elif status_filter == "cancelled":
                where_clause = "WHERE p.status = 'cancelled'"
            else:
                where_clause = ""
            
            cur.execute(f"""
                SELECT p.id, p.user_id, p.amount, p.status, p.provider, p.created_at, p.paid_at, p.memo,
                       u.username, u.first_name, u.last_name
                FROM payments p
                LEFT JOIN bot_users u ON p.user_id = u.user_id
                {where_clause}
                ORDER BY p.created_at DESC
                LIMIT %s OFFSET %s
            """, (max(1,min(int(limit),20)),max(0,int(offset))))
            return cur.fetchall()

    def admin_referrals(self, limit: int = 8, offset: int = 0):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""SELECT x.referred_by AS referrer_id,COUNT(*) AS invited,
                COUNT(rr.id) AS paid_invites,COALESCE(SUM(rr.amount),0) AS rewards
                FROM referrals x LEFT JOIN referral_rewards rr ON rr.referred_id=x.user_id
                WHERE x.referred_by IS NOT NULL GROUP BY x.referred_by
                ORDER BY paid_invites DESC, invited DESC LIMIT %s OFFSET %s""", (max(1,min(int(limit),20)),max(0,int(offset))))
            return cur.fetchall()

    def admin_system_stats(self):
        with self.connect() as con, con.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS users FROM bot_users")
            users = int(cur.fetchone()['users'] or 0)
            cur.execute("SELECT COUNT(*) AS offers FROM gift_offers")
            offers = int(cur.fetchone()['offers'] or 0)
            cur.execute("SELECT COUNT(*) AS payments FROM payments")
            payments = int(cur.fetchone()['payments'] or 0)
            cur.execute("SELECT COUNT(*) AS pending FROM payments WHERE status='pending'")
            pending = int(cur.fetchone()['pending'] or 0)
            return {'users':users,'offers':offers,'payments':payments,'pending_payments':pending}

    # ============================================================
    # ACTIVATION KEYS - Система ключей для твинков
    # ============================================================

    def generate_activation_key(self) -> str:
        """Генерирует уникальный ключ активации формата KEY-XXXX-XXXX"""
        import secrets
        import string
        chars = string.ascii_uppercase + string.digits
        
        # Пытаемся до 10 раз сгенерировать уникальный ключ
        for _ in range(10):
            part1 = ''.join(secrets.choice(chars) for _ in range(4))
            part2 = ''.join(secrets.choice(chars) for _ in range(4))
            key = f"KEY-{part1}-{part2}"
            
            # Проверяем уникальность
            with self.connect() as con, con.cursor() as cur:
                cur.execute("SELECT 1 FROM access_grants WHERE activation_key=%s", (key,))
                if cur.fetchone() is None:
                    return key
        
        # Если не удалось за 10 попыток, добавляем timestamp
        import time
        return f"KEY-{int(time.time()) % 10000:04d}-{secrets.randbelow(10000):04d}"

    def create_activation_key_for_user(self, user_id: int) -> str:
        """Создаёт или возвращает существующий ключ активации для пользователя"""
        with self.connect() as con, con.cursor() as cur:
            # Проверяем есть ли уже ключ
            cur.execute("""
                SELECT activation_key FROM access_grants 
                WHERE user_id=%s AND linked_to_user_id IS NULL
            """, (user_id,))
            row = cur.fetchone()
            
            if row and row['activation_key']:
                return row['activation_key']
            
            # Генерируем новый ключ
            key = self.generate_activation_key()
            
            # Обновляем или создаём запись
            cur.execute("""
                INSERT INTO access_grants(user_id, activation_key)
                VALUES(%s, %s)
                ON CONFLICT(user_id) DO UPDATE SET activation_key=EXCLUDED.activation_key
            """, (user_id, key))
            
            return key

    def get_activation_key(self, user_id: int) -> Optional[str]:
        """Получает ключ активации пользователя (только для основных аккаунтов)"""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""
                SELECT activation_key FROM access_grants 
                WHERE user_id=%s AND linked_to_user_id IS NULL
            """, (user_id,))
            row = cur.fetchone()
            return row['activation_key'] if row else None

    def get_linked_twink(self, owner_user_id: int) -> Optional[int]:
        """Получает ID привязанного твинка для основного аккаунта"""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""
                SELECT user_id FROM access_grants 
                WHERE linked_to_user_id=%s
                LIMIT 1
            """, (owner_user_id,))
            row = cur.fetchone()
            return int(row['user_id']) if row else None

    def validate_activation_key(self, key: str) -> Optional[Dict[str, Any]]:
        """Проверяет ключ активации и возвращает информацию о владельце"""
        with self.connect() as con, con.cursor() as cur:
            # Находим основной аккаунт по ключу
            cur.execute("""
                SELECT ag.user_id, ag.activation_key, ag.linked_to_user_id,
                       au.expires_at
                FROM access_grants ag
                LEFT JOIN offer_access_users au ON au.user_id = ag.user_id
                WHERE ag.activation_key=%s AND ag.linked_to_user_id IS NULL
            """, (key,))
            row = cur.fetchone()
            
            if not row:
                return None
            
            # Проверяем, есть ли у владельца активный доступ
            owner_id = int(row['user_id'])
            expires_at = row['expires_at']
            
            # Если срок истёк, ключ невалидный
            if expires_at:
                from datetime import datetime, timezone
                if expires_at < datetime.now(timezone.utc):
                    return None
            
            # Проверяем, есть ли уже привязанный твинк
            cur.execute("""
                SELECT user_id FROM access_grants 
                WHERE linked_to_user_id=%s
            """, (owner_id,))
            linked_row = cur.fetchone()
            
            return {
                'owner_user_id': owner_id,
                'activation_key': row['activation_key'],
                'expires_at': expires_at,
                'linked_twink_id': int(linked_row['user_id']) if linked_row else None
            }

    def activate_twink_with_key(self, twink_user_id: int, activation_key: str) -> Dict[str, Any]:
        """Активирует твинк по ключу. Возвращает результат операции."""
        # Валидируем ключ
        key_info = self.validate_activation_key(activation_key)
        
        if not key_info:
            return {
                'success': False,
                'error': 'invalid_key',
                'message': 'Ключ недействителен или срок доступа истёк'
            }
        
        owner_id = key_info['owner_user_id']
        
        # Нельзя активировать ключ на самого себя
        if twink_user_id == owner_id:
            return {
                'success': False,
                'error': 'self_activation',
                'message': 'Нельзя использовать свой же ключ'
            }
        
        with self.connect() as con, con.cursor() as cur:
            # Отключаем старый твинк (если был)
            old_twink_id = key_info.get('linked_twink_id')
            if old_twink_id:
                # Удаляем запись старого твинка
                cur.execute("""
                    DELETE FROM access_grants WHERE user_id=%s
                """, (old_twink_id,))
                
                # Удаляем связь из старой системы (на всякий случай)
                cur.execute("""
                    DELETE FROM offer_access_links WHERE child_user_id=%s
                """, (old_twink_id,))
            
            # Удаляем твинк если он был основным аккаунтом или привязан к кому-то другому
            cur.execute("""
                DELETE FROM access_grants WHERE user_id=%s
            """, (twink_user_id,))
            
            # Удаляем из старой системы привязки
            cur.execute("""
                DELETE FROM offer_access_links WHERE child_user_id=%s OR owner_user_id=%s
            """, (twink_user_id, twink_user_id))
            
            # Создаём новую запись для твинка
            cur.execute("""
                INSERT INTO access_grants(user_id, linked_to_user_id, activation_key)
                VALUES(%s, %s, NULL)
            """, (twink_user_id, owner_id))
            
            # Разблокируем твинка
            cur.execute("""
                DELETE FROM offer_blocked_users WHERE user_id=%s
            """, (twink_user_id,))
            
            cur.execute("""
                UPDATE offer_business_connections 
                SET is_blocked=FALSE, updated_at=NOW() 
                WHERE user_id=%s
            """, (twink_user_id,))
            
            return {
                'success': True,
                'owner_user_id': owner_id,
                'twink_user_id': twink_user_id,
                'old_twink_id': old_twink_id,
                'expires_at': key_info.get('expires_at')
            }

    def deactivate_twink(self, twink_user_id: int) -> bool:
        """Отвязывает твинк от основного аккаунта"""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""
                DELETE FROM access_grants WHERE user_id=%s AND linked_to_user_id IS NOT NULL
            """, (twink_user_id,))
            
            # Удаляем из старой системы
            cur.execute("""
                DELETE FROM offer_access_links WHERE child_user_id=%s
            """, (twink_user_id,))
            
            return cur.rowcount > 0

    def get_twink_info(self, twink_user_id: int) -> Optional[Dict[str, Any]]:
        """Получает информацию о твинке (к кому привязан)"""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""
                SELECT ag.user_id, ag.linked_to_user_id,
                       owner_ag.activation_key,
                       au.expires_at,
                       u.username, u.first_name
                FROM access_grants ag
                LEFT JOIN access_grants owner_ag ON owner_ag.user_id = ag.linked_to_user_id
                LEFT JOIN offer_access_users au ON au.user_id = ag.linked_to_user_id
                LEFT JOIN bot_users u ON u.user_id = ag.linked_to_user_id
                WHERE ag.user_id=%s AND ag.linked_to_user_id IS NOT NULL
            """, (twink_user_id,))
            row = cur.fetchone()
            
            if not row:
                return None
            
            return {
                'twink_user_id': int(row['user_id']),
                'owner_user_id': int(row['linked_to_user_id']),
                'activation_key': row['activation_key'],
                'expires_at': row['expires_at'],
                'owner_username': row['username'],
                'owner_first_name': row['first_name']
            }

    def get_all_linked_twinks(self, owner_user_id: int) -> list:
        """Получает список всех твинков, привязанных к основному аккаунту"""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""
                SELECT ag.user_id, u.username, u.first_name, u.last_name
                FROM access_grants ag
                LEFT JOIN bot_users u ON u.user_id = ag.user_id
                WHERE ag.linked_to_user_id = %s
                ORDER BY ag.created_at DESC
            """, (owner_user_id,))
            rows = cur.fetchall()
            return [dict(row) for row in rows]
    
    def regenerate_activation_key(self, user_id: int) -> str:
        """Пересоздаёт ключ активации для пользователя. Старый ключ становится недействительным."""
        import secrets
        import string
        
        # Генерируем новый ключ формата KEY-XXXX-XXXX
        def generate_key():
            chars = string.ascii_uppercase + string.digits
            part1 = ''.join(secrets.choice(chars) for _ in range(4))
            part2 = ''.join(secrets.choice(chars) for _ in range(4))
            return f"KEY-{part1}-{part2}"
        
        with self.connect() as con, con.cursor() as cur:
            # Генерируем уникальный ключ
            max_attempts = 10
            for _ in range(max_attempts):
                new_key = generate_key()
                # Проверяем уникальность
                cur.execute("SELECT 1 FROM access_grants WHERE activation_key = %s", (new_key,))
                if not cur.fetchone():
                    break
            else:
                raise RuntimeError("Failed to generate unique activation key")
            
            # Обновляем ключ
            cur.execute("""
                UPDATE access_grants
                SET activation_key = %s
                WHERE user_id = %s
            """, (new_key, user_id))
            
            # Если записи нет - создаём
            if cur.rowcount == 0:
                cur.execute("""
                    INSERT INTO access_grants (user_id, activation_key)
                    VALUES (%s, %s)
                    ON CONFLICT (user_id) DO UPDATE SET activation_key = EXCLUDED.activation_key
                """, (user_id, new_key))
            
            return new_key

    def generate_offer_key(self, seller_id: int, parsed_data: dict) -> str:
        """Генерирует уникальный ключ для офера"""
        import secrets
        import string
        
        # Генерируем короткий ключ из 6 символов (только заглавные буквы и цифры, без похожих символов)
        def generate_key():
            # Убираем похожие символы: 0/O, 1/I/L
            chars = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
            return ''.join(secrets.choice(chars) for _ in range(6))
        
        with self.connect() as con, con.cursor() as cur:
            # Генерируем уникальный ключ
            max_attempts = 20
            for _ in range(max_attempts):
                key_code = generate_key()
                # Проверяем уникальность
                cur.execute("SELECT 1 FROM offer_keys WHERE key_code = %s", (key_code,))
                if not cur.fetchone():
                    break
            else:
                raise RuntimeError("Failed to generate unique offer key")
            
            # Сохраняем данные офера с ключом
            cur.execute("""
                INSERT INTO offer_keys (
                    key_code, seller_id, gift_name, gift_number, gift_url,
                    amount, currency, locale, bypass_mode, test_level, test_number
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                key_code,
                seller_id,
                parsed_data.get('gift_name'),
                parsed_data.get('gift_number'),
                parsed_data.get('gift_url'),
                parsed_data.get('amount'),
                parsed_data.get('currency'),
                parsed_data.get('locale', 'ru'),
                parsed_data.get('bypass_mode', 0),
                parsed_data.get('test_level', 0),
                parsed_data.get('test_number')
            ))
            
            return key_code
    
    def get_offer_key(self, key_code: str):
        """Получает данные офера по ключу"""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""
                SELECT key_code, seller_id, gift_name, gift_number, gift_url,
                       amount, currency, locale, bypass_mode, test_level, test_number,
                       used, used_by_user_id, used_at, created_at
                FROM offer_keys
                WHERE key_code = %s
            """, (key_code.upper(),))
            row = cur.fetchone()
            return dict(row) if row else None
    
    def mark_offer_key_used(self, key_code: str, user_id: int) -> bool:
        """Помечает ключ офера использованным"""
        with self.connect() as con, con.cursor() as cur:
            cur.execute("""
                UPDATE offer_keys
                SET used = TRUE, used_by_user_id = %s, used_at = NOW()
                WHERE key_code = %s AND used = FALSE
            """, (user_id, key_code.upper()))
            return cur.rowcount > 0
