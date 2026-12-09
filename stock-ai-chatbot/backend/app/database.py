from datetime import datetime, timezone
from sqlalchemy import create_engine, inspect, text, String, Integer, Float, DateTime, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from .config import DATABASE_URL

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    risk_tolerance: Mapped[str] = mapped_column(String(16), default="moderate")  # low | moderate | high
    horizon: Mapped[str] = mapped_column(String(16), default="long")  # short | medium | long
    preferred_sectors: Mapped[str] = mapped_column(String(255), default="")  # comma separated
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))

    def as_dict(self):
        return {
            "username": self.username,
            "is_registered": bool(self.password_hash),
            "risk_tolerance": self.risk_tolerance,
            "horizon": self.horizon,
            "preferred_sectors": [s for s in (self.preferred_sectors or "").split(",") if s],
        }


class WatchlistItem(Base):
    __tablename__ = "watchlist"
    __table_args__ = (UniqueConstraint("username", "symbol"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), index=True)
    symbol: Mapped[str] = mapped_column(String(24))
    added_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


class Holding(Base):
    __tablename__ = "holdings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), index=True)
    symbol: Mapped[str] = mapped_column(String(24))
    quantity: Mapped[float] = mapped_column(Float)
    avg_price: Mapped[float] = mapped_column(Float)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(140), default="New chat")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))

    def as_dict(self):
        return {
            "id": self.id,
            "username": self.username,
            "title": self.title,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), index=True)
    session_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True, default=None)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


def init_db():
    Base.metadata.create_all(engine)
    # Safe auto-migration for existing SQLite / MySQL databases
    insp = inspect(engine)
    user_cols = {c["name"] for c in insp.get_columns("users")}
    msg_cols = {c["name"] for c in insp.get_columns("chat_messages")}
    with engine.begin() as conn:
        if "password_hash" not in user_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN password_hash VARCHAR(255)"))
        if "session_id" not in msg_cols:
            conn.execute(text("ALTER TABLE chat_messages ADD COLUMN session_id INTEGER"))

    # Group any pre-existing un-threaded messages into a default session per user
    with SessionLocal() as db:
        orphans = db.query(ChatMessage.username).filter(ChatMessage.session_id.is_(None)).distinct().all()
        for (uname,) in orphans:
            first_q = (
                db.query(ChatMessage)
                .filter(ChatMessage.username == uname, ChatMessage.session_id.is_(None), ChatMessage.role == "user")
                .order_by(ChatMessage.id.asc())
                .first()
            )
            title = (first_q.content[:52].strip() if first_q and first_q.content else "Previous Conversation")
            sess = ChatSession(username=uname, title=title)
            db.add(sess)
            db.flush()
            db.query(ChatMessage).filter(
                ChatMessage.username == uname, ChatMessage.session_id.is_(None)
            ).update({ChatMessage.session_id: sess.id}, synchronize_session=False)
        if orphans:
            db.commit()


def get_user(db, username: str) -> User:
    user = db.query(User).filter_by(username=username).first()
    if not user:
        user = User(username=username)
        db.add(user)
        db.commit()
    return user
