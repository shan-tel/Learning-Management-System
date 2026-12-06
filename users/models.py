
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, func
from database import Base


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    full_name = Column(String, nullable=False)
    hashed_password = Column(String, nullable=False)
    role = Column(String, default="student", nullable=False)
    profile_picture = Column(String, nullable=True)
    official_title = Column(String, nullable=True)  # e.g., "Senior Frontend Engineer"
    bio = Column(String, nullable=True)

    # --- new for the admin portal ---
    last_login = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    is_active = Column(Boolean, default=True, server_default="true", nullable=False)


class LoginEvent(Base):
    """One row per successful login. The admin overview counts these."""
    __tablename__ = "login_events"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    logged_in_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)