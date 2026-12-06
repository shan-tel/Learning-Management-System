from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security.oauth2 import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from database import get_db
from users import models
from users.utils import verify_password
from users.models import User, LoginEvent
from . import schemas
import jwt
from authentication.oauth2 import create_access_token, create_refresh_token, SECRET_KEY, ALGORITHM


router = APIRouter(tags=["Login"])


@router.post("/login", response_model=schemas.TokenResponse)
def login(user_credentials: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == user_credentials.username).first()

    if not user or not verify_password(user_credentials.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Credentials"
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated. Please contact support."
        )

    # record the login (used by the admin overview)
    user.last_login = datetime.now(timezone.utc)
    db.add(LoginEvent(user_id=user.id))
    db.commit()

    token_payload = {"user_id": user.id, "role": user.role}
    real_token = create_access_token(data=token_payload)
    refresh_token = create_refresh_token(data=token_payload)

    return {
        "access_token": real_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "user_id": user.id,
        "role": user.role
    }


@router.post("/refresh")
def refresh_access_token(request: schemas.TokenRefreshRequest, db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(request.refresh_token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")

    user = db.query(User).filter(User.id == payload.get("user_id")).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account unavailable")

    # use the role stored NOW in the database, not the one from the old token
    new_access_token = create_access_token(data={"user_id": user.id, "role": user.role})
    return {"access_token": new_access_token, "token_type": "bearer"}