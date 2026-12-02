"""
Dashboard API — REST endpoints для веб-кабинета.
"""
import logging
import time
from collections import defaultdict
from typing import Optional
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

# ── Простой in-memory rate limiter ────────────────────────────────────────────
_rate_store: dict = defaultdict(list)
_RATE_WINDOW = 60   # секунд
_RATE_LIMIT = 10    # запросов в окне


def _check_rate_limit(ip: str) -> None:
    now = time.time()
    hits = [t for t in _rate_store[ip] if now - t < _RATE_WINDOW]
    hits.append(now)
    _rate_store[ip] = hits
    if len(hits) > _RATE_LIMIT:
        raise HTTPException(status_code=429, detail="Too many requests")

from app.db.models import (
    PostDraft, PostStatus, Project, Source, SourceStatus, User, UserRole
)
from app.db.session import AsyncSessionFactory
from app.services.subscription_service import PLAN_LIMITS
from app.web.auth import create_token, get_current_telegram_id, verify_telegram_auth

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# HEALTH CHECK (public, no auth)
# ──────────────────────────────────────────────────────────────────────────────

health_router = APIRouter()


@health_router.get("/health")
async def health_check():
    return {
        "status": "ok",
        "bot": "running",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


async def get_db():
    async with AsyncSessionFactory() as session:
        yield session


async def get_current_user(
    telegram_id: int = Depends(get_current_telegram_id),
    session: AsyncSession = Depends(get_db),
) -> User:
    result = await session.execute(select(User).where(User.telegram_id == telegram_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


# ──────────────────────────────────────────────────────────────────────────────
# AUTH
# ──────────────────────────────────────────────────────────────────────────────

@router.post("/auth/telegram")
async def auth_telegram(request: Request, response: Response, session: AsyncSession = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    _check_rate_limit(ip)
    data = await request.json()
    data_copy = dict(data)
    if not verify_telegram_auth(data_copy):
        raise HTTPException(status_code=403, detail="Invalid Telegram auth")
    telegram_id = int(data["id"])

    result = await session.execute(select(User).where(User.telegram_id == telegram_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=403, detail="not_registered")

    token = create_token(telegram_id)
    response.set_cookie(
        "auth_token", token,
        httponly=True,
        max_age=24 * 3600,
        samesite="strict",
        secure=False,
    )
    limits = PLAN_LIMITS[user.subscription_plan]
    return {
        "ok": True,
        "token": token,
        "user": {
            "telegram_id": user.telegram_id,
            "username": user.username,
            "first_name": user.full_name,
            "plan": user.subscription_plan.value,
            "plan_name": limits["name"],
        },
    }


@router.post("/auth/logout")
async def logout(response: Response):
    response.delete_cookie("auth_token")
    return {"ok": True}


@router.get("/auth/me")
async def auth_me(user: User = Depends(get_current_user)):
    limits = PLAN_LIMITS[user.subscription_plan]
    return {
        "telegram_id": user.telegram_id,
        "username": user.username,
        "first_name": user.full_name,
        "plan": user.subscription_plan.value,
        "plan_name": limits["name"],
        "posts_used": user.posts_used_this_month,
        "max_posts": limits["max_posts_per_month"],
        "max_sources": limits["max_sources"],
        "max_channels": limits["max_channels"],
        "expires_at": user.subscription_expires_at.isoformat() if user.subscription_expires_at else None,
        "is_admin": user.role == UserRole.SUPER_ADMIN,
    }


# ──────────────────────────────────────────────────────────────────────────────
# STATS
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/stats")
async def get_stats(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    result = await session.execute(select(Project).where(Project.user_id == user.id))
    project = result.scalar_one_or_none()
    if not project:
        return {"total_posts": 0, "pending": 0, "published": 0, "sources": 0}

    total = await session.scalar(
        select(func.count(PostDraft.id)).where(PostDraft.project_id == project.id)
    )
    pending = await session.scalar(
        select(func.count(PostDraft.id)).where(
            PostDraft.project_id == project.id,
            PostDraft.status == PostStatus.PENDING_APPROVAL,
        )
    )
    published = await session.scalar(
        select(func.count(PostDraft.id)).where(
            PostDraft.project_id == project.id,
            PostDraft.status == PostStatus.PUBLISHED,
        )
    )
    sources = await session.scalar(
        select(func.count(Source.id)).where(Source.project_id == project.id)
    )

    # Для админа — общая статистика
    if user.role == UserRole.SUPER_ADMIN:
        total_users = await session.scalar(select(func.count(User.id)))
        paying_users = await session.scalar(
            select(func.count(User.id)).where(User.subscription_plan != "free")
        )
        return {
            "total_posts": total or 0,
            "pending": pending or 0,
            "published": published or 0,
            "sources": sources or 0,
            "total_users": total_users or 0,
            "paying_users": paying_users or 0,
        }

    return {
        "total_posts": total or 0,
        "pending": pending or 0,
        "published": published or 0,
        "sources": sources or 0,
    }


# ──────────────────────────────────────────────────────────────────────────────
# QUEUE
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/queue")
async def get_queue(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    limit: int = 10,
    offset: int = 0,
):
    limit = max(1, min(limit, 50))
    offset = max(0, offset)
    result = await session.execute(select(Project).where(Project.user_id == user.id))
    project = result.scalar_one_or_none()
    if not project:
        return {"items": [], "total": 0}

    total = await session.scalar(
        select(func.count(PostDraft.id)).where(
            PostDraft.project_id == project.id,
            PostDraft.status == PostStatus.PENDING_APPROVAL,
        )
    )
    drafts_result = await session.execute(
        select(PostDraft)
        .where(PostDraft.project_id == project.id, PostDraft.status == PostStatus.PENDING_APPROVAL)
        .order_by(PostDraft.created_at.asc())
        .limit(limit).offset(offset)
    )
    drafts = drafts_result.scalars().all()

    items = []
    for d in drafts:
        # Получаем имя источника
        source_name = None
        if d.source_id:
            src = await session.get(Source, d.source_id)
            source_name = src.name if src else None
        items.append({
            "id": d.id,
            "text": d.rewritten_text or d.original_text or "",
            "media_url": d.custom_media or d.media_url,
            "media_type": d.media_type,
            "source": source_name,
            "created_at": d.created_at.isoformat(),
        })

    return {"items": items, "total": total or 0}


@router.post("/queue/{draft_id}/approve")
async def approve_post(
    draft_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    result = await session.execute(select(Project).where(Project.user_id == user.id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(404)

    draft = await session.get(PostDraft, draft_id)
    if not draft or draft.project_id != project.id:
        raise HTTPException(404, "Post not found")

    draft.status = PostStatus.APPROVED
    draft.approved_by = user.telegram_id
    from datetime import datetime, timezone as _tz
    draft.approved_at = datetime.now(_tz.utc)
    await session.commit()
    return {"ok": True}


@router.post("/queue/{draft_id}/reject")
async def reject_post(
    draft_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    result = await session.execute(select(Project).where(Project.user_id == user.id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(404)

    draft = await session.get(PostDraft, draft_id)
    if not draft or draft.project_id != project.id:
        raise HTTPException(404, "Post not found")

    draft.status = PostStatus.REJECTED
    await session.commit()
    return {"ok": True}


@router.put("/queue/{draft_id}/edit")
async def edit_post(
    draft_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    result = await session.execute(select(Project).where(Project.user_id == user.id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(404)

    draft = await session.get(PostDraft, draft_id)
    if not draft or draft.project_id != project.id:
        raise HTTPException(404, "Post not found")

    body = await request.json()
    draft.rewritten_text = body.get("text", draft.rewritten_text)
    await session.commit()
    return {"ok": True}


# ──────────────────────────────────────────────────────────────────────────────
# SOURCES
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/sources")
async def get_sources(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    result = await session.execute(select(Project).where(Project.user_id == user.id))
    project = result.scalar_one_or_none()
    if not project:
        return {"items": []}

    sources_result = await session.execute(
        select(Source).where(Source.project_id == project.id).order_by(Source.created_at.desc())
    )
    sources = sources_result.scalars().all()

    return {"items": [
        {
            "id": s.id,
            "name": s.name,
            "url": s.source_url,
            "status": s.status.value,
            "total_collected": s.total_collected or 0,
        }
        for s in sources
    ]}


@router.delete("/sources/{source_id}")
async def delete_source(
    source_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    result = await session.execute(select(Project).where(Project.user_id == user.id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(404)

    source = await session.get(Source, source_id)
    if not source or source.project_id != project.id:
        raise HTTPException(404, "Source not found")

    await session.delete(source)
    await session.commit()
    return {"ok": True}


# ──────────────────────────────────────────────────────────────────────────────
# ADMIN — все пользователи
# ──────────────────────────────────────────────────────────────────────────────

@router.get("/admin/users")
async def admin_users(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(403, "Admin only")

    result = await session.execute(select(User).order_by(User.created_at.desc()).limit(100))
    users = result.scalars().all()

    return {"items": [
        {
            "id": u.id,
            "telegram_id": u.telegram_id,
            "username": u.username,
            "first_name": u.full_name,
            "plan": u.subscription_plan.value,
            "plan_name": PLAN_LIMITS[u.subscription_plan]["name"],
            "expires_at": u.subscription_expires_at.isoformat() if u.subscription_expires_at else None,
            "posts_used": u.posts_used_this_month,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]}


@router.post("/admin/users/{user_id}/set_plan")
async def admin_set_plan(
    user_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(403)

    from app.db.models import SubscriptionPlan
    from app.services.subscription_service import subscription_service

    body = await request.json()
    plan_value = body.get("plan")

    target = await session.get(User, user_id)
    if not target:
        raise HTTPException(404)

    try:
        plan = SubscriptionPlan(plan_value)
    except ValueError:
        raise HTTPException(400, "Invalid plan")

    subscription_service.activate_plan(target, plan, months=1)
    await session.commit()
    return {"ok": True}