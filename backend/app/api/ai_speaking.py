from typing import Optional
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import require_authenticated_user_id, enforce_user_ownership
from app.services.ai_speaking_service import AISpeakingService

router = APIRouter(prefix="/ai-speaking", tags=["ai-speaking"])


class StartOrResumeRequest(BaseModel):
    user_id: int = 1
    node_id: int
    companion_id: Optional[str] = None
    user_name: Optional[str] = None


class TurnRequest(BaseModel):
    user_id: int = 1
    user_transcript: str
    asr_confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class HintRequest(BaseModel):
    user_id: int = 1
    level: int = Field(ge=1, le=3)
    target_sentence_id: Optional[int] = None
    last_user_transcript: Optional[str] = None


class SessionActionRequest(BaseModel):
    user_id: int = 1


class SkipTurnRequest(BaseModel):
    user_id: int = 1
    shadowed_transcript: Optional[str] = None


@router.post("/nodes/{node_id}/compile")
async def compile_node_conversation_script(
    node_id: int,
    force_regenerate: bool = False,
    db: AsyncSession = Depends(get_db),
):
    script = await AISpeakingService.compile_node_script(
        node_id=node_id,
        db=db,
        force_regenerate=force_regenerate,
    )
    await db.commit()
    return {
        "node_id": script.node_id,
        "script_id": script.id,
        "script_version": script.script_version,
        "status": script.status,
        "scenario_title": script.scenario_title,
    }


@router.get("/preview")
async def get_ai_speaking_preview(
    node_id: int = Query(...),
    user_id: int = Query(1),
    db: AsyncSession = Depends(get_db),
):
    return await AISpeakingService.get_preview(user_id=user_id, node_id=node_id, db=db)


@router.post("/sessions/start-or-resume")
async def start_or_resume_ai_speaking(
    req: StartOrResumeRequest,
    db: AsyncSession = Depends(get_db),
):
    return await AISpeakingService.start_or_resume_session(
        user_id=req.user_id,
        node_id=req.node_id,
        db=db,
        companion_id=req.companion_id,
        user_name=req.user_name,
    )


@router.post("/sessions/{session_id}/turn")
async def submit_ai_speaking_turn(
    session_id: int,
    req: TurnRequest,
    db: AsyncSession = Depends(get_db),
):
    return await AISpeakingService.process_turn(
        session_id=session_id,
        user_id=req.user_id,
        user_transcript=req.user_transcript,
        asr_confidence=req.asr_confidence,
        db=db,
    )


@router.post("/sessions/{session_id}/hint")
async def request_ai_speaking_hint(
    session_id: int,
    req: HintRequest,
    db: AsyncSession = Depends(get_db),
):
    return await AISpeakingService.get_hint(
        session_id=session_id,
        user_id=req.user_id,
        level=req.level,
        target_sentence_id=req.target_sentence_id,
        db=db,
        last_user_transcript=req.last_user_transcript,
    )


@router.post("/sessions/{session_id}/pause")
async def pause_ai_speaking_session(
    session_id: int,
    req: SessionActionRequest,
    db: AsyncSession = Depends(get_db),
):
    return await AISpeakingService.pause_session(
        session_id=session_id,
        user_id=req.user_id,
        db=db,
    )


@router.post("/sessions/{session_id}/abandon")
async def abandon_ai_speaking_session(
    session_id: int,
    req: SessionActionRequest,
    db: AsyncSession = Depends(get_db),
):
    return await AISpeakingService.abandon_session(
        session_id=session_id,
        user_id=req.user_id,
        db=db,
    )


@router.post("/sessions/{session_id}/skip-turn")
async def skip_ai_speaking_turn(
    session_id: int,
    req: SkipTurnRequest,
    db: AsyncSession = Depends(get_db),
):
    return await AISpeakingService.skip_turn(
        session_id=session_id,
        user_id=req.user_id,
        shadowed_transcript=req.shadowed_transcript,
        db=db,
    )


@router.post("/sessions/{session_id}/complete")
async def complete_ai_speaking_session(
    session_id: int,
    req: SessionActionRequest,
    db: AsyncSession = Depends(get_db),
):
    return await AISpeakingService.complete_session(
        session_id=session_id,
        user_id=req.user_id,
        db=db,
    )


@router.get("/hints/wallet")
async def get_hint_wallet(
    user_id: int = Query(1),
    node_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    wallet = await AISpeakingService.get_or_reset_hint_wallet(user_id=user_id, db=db, node_id=node_id)
    await db.commit()
    return AISpeakingService.serialize_hint_wallet(wallet, node_id=node_id)


class BuyHintRequest(BaseModel):
    user_id: int = 1
    node_id: Optional[int] = None
    idempotency_key: Optional[str] = None


@router.post("/hints/buy")
async def buy_boru_hint(
    req: BuyHintRequest,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    from app.api.gamification import ensure_boru_hint_shop_item, buy_shop_item
    from app.schemas.schemas import ShopBuyRequest

    uid = enforce_user_ownership(auth_user_id, req.user_id)
    item = await ensure_boru_hint_shop_item(db)
    buy_res = await buy_shop_item(
        ShopBuyRequest(
            item_id=item.id,
            user_id=uid,
            idempotency_key=req.idempotency_key,
        ),
        db=db,
        auth_user_id=uid,
    )
    wallet = await AISpeakingService.get_or_reset_hint_wallet(
        user_id=uid,
        db=db,
        node_id=req.node_id,
    )
    await db.commit()
    return {
        "success": buy_res.success,
        "message": buy_res.message,
        "price_paid": buy_res.price_paid,
        "available_xp": buy_res.available_xp,
        "wallet": AISpeakingService.serialize_hint_wallet(wallet, node_id=req.node_id),
    }
