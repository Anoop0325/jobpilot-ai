from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import User
from ..schemas import LoginIn, UserOut
from ..security import COOKIE_NAME, create_session, current_user, end_session, login_throttle, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    if login_throttle.blocked(body.email):
        raise HTTPException(429, "Too many failed attempts. Try again in 15 minutes.")
    user = db.scalar(select(User).where(User.email == body.email))
    if not verify_password(body.password, user.password_hash if user else None) or not user.is_active:
        login_throttle.fail(body.email)
        raise HTTPException(401, "Incorrect email or password")
    login_throttle.clear(body.email)
    response.set_cookie(COOKIE_NAME, create_session(db, user), max_age=settings.session_hours * 3600,
                        httponly=True, samesite="lax", secure=settings.is_production)
    return user


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    if token := request.cookies.get(COOKIE_NAME):
        end_session(db, token)
    response.delete_cookie(COOKIE_NAME)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user
