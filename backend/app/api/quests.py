from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import require_authenticated_user_id, enforce_user_ownership
from app.models.models import User
from app.services.mission_service import MissionService
from app.services.quest_service import QuestService

router = APIRouter(prefix="/quests", tags=["quests"])


class CheckinRequest(BaseModel):
    user_id: int = 1


class StudyHeartbeatRequest(BaseModel):
    user_id: int = 1
    delta_seconds: int = Field(default=15, ge=0, le=60)


class ClaimQuestRequest(BaseModel):
    user_id: int = 1
    period_key: Optional[str] = None


class ClaimPeriodBonusRequest(BaseModel):
    user_id: int = 1
    period_type: str  # daily | weekly | monthly


class MissionEventRequest(BaseModel):
    user_id: int = 1
    event_type: str  # REVIEW_COMPLETED, MINI_GAME_COMPLETED, etc.
    event_reference_id: str
    payload: Optional[Dict[str, Any]] = None


@router.get("/overview")
async def get_missions_overview(
    user_id: int = Query(1),
    db: AsyncSession = Depends(get_db),
):
    return await MissionService.get_overview_payload(user_id=user_id, db=db)


@router.get("/daily")
async def get_daily_quests(
    user_id: int = Query(1),
    db: AsyncSession = Depends(get_db),
):
    return await MissionService.get_missions_by_period(
        user_id=user_id, period_type="daily", db=db
    )


@router.get("/weekly")
async def get_weekly_quests(
    user_id: int = Query(1),
    db: AsyncSession = Depends(get_db),
):
    return await MissionService.get_missions_by_period(
        user_id=user_id, period_type="weekly", db=db
    )


@router.get("/monthly")
async def get_monthly_quests(
    user_id: int = Query(1),
    db: AsyncSession = Depends(get_db),
):
    return await MissionService.get_missions_by_period(
        user_id=user_id, period_type="monthly", db=db
    )


@router.get("/history")
async def get_mission_history(
    user_id: int = Query(1),
    period_type: str = Query("all"),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
):
    return await MissionService.get_mission_history(
        user_id=user_id, period_type=period_type, limit=limit, db=db
    )


@router.post("/checkin")
async def daily_checkin(
    req: CheckinRequest = CheckinRequest(),
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    uid = enforce_user_ownership(auth_user_id, req.user_id)
    return await QuestService.daily_checkin(user_id=uid, db=db)


@router.post("/study-heartbeat")
async def record_study_heartbeat(
    req: StudyHeartbeatRequest,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    uid = enforce_user_ownership(auth_user_id, req.user_id)
    return await QuestService.record_study_heartbeat(
        user_id=uid,
        delta_seconds=req.delta_seconds,
        db=db,
    )


@router.post("/period-bonus/claim")
async def claim_period_bonus(
    req: ClaimPeriodBonusRequest,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    uid = enforce_user_ownership(auth_user_id, req.user_id)
    return await MissionService.claim_period_bonus(
        user_id=uid,
        period_type=req.period_type,
        db=db,
    )


@router.post("/events")
async def record_learning_event(
    req: MissionEventRequest,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    uid = enforce_user_ownership(auth_user_id, req.user_id)
    allowed_events = {"REVIEW_COMPLETED", "MINI_GAME_COMPLETED", "CHAPTER_COMPLETED"}
    if req.event_type not in allowed_events:
        raise HTTPException(status_code=400, detail="Loại sự kiện không được phép gửi trực tiếp")

    user = (await db.execute(select(User).where(User.id == uid))).scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

    # Enforce deterministic daily reference ID so client cannot forge arbitrary ref_ids to farm missions
    from app.services.quest_service import get_user_local_date
    today_str = get_user_local_date(user).strftime("%Y-%m-%d")
    safe_ref_id = f"client_{req.event_type.lower()}_{today_str}"

    res = await MissionService.emit_event(
        user=user,
        event_type=req.event_type,
        ref_id=safe_ref_id,
        db=db,
        payload=req.payload,
    )
    await db.commit()
    return {"status": "ok", **res}


@router.post("/{quest_key}/claim")
async def claim_quest_reward(
    quest_key: str,
    req: ClaimQuestRequest = ClaimQuestRequest(),
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    uid = enforce_user_ownership(auth_user_id, req.user_id)
    return await MissionService.claim_mission_reward(
        user_id=uid,
        template_key=quest_key,
        db=db,
        period_key=req.period_key,
    )
