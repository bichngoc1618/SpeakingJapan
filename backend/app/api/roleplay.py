from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.core.database import get_db
from app.models.models import RoleplayScenario, User
from app.schemas.schemas import (
    RoleplayScenarioOut,
    RoleplayMessageRequest,
    RoleplayMessageResponse,
    AssistantAskRequest,
    AssistantAskResponse,
)
from app.services.ai_roleplay_service import AIRoleplayService
from app.services.gamification_service import GamificationService
import json

router = APIRouter(prefix="/roleplay", tags=["roleplay"])

@router.get("/scenario/by-node/{node_id}", response_model=RoleplayScenarioOut)
async def get_scenario_by_node(node_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(RoleplayScenario).where(RoleplayScenario.node_id == node_id))
    scenario = result.scalars().first()
    if not scenario:
        raise HTTPException(status_code=404, detail="Kịch bản đóng vai không tồn tại cho trạm này")
    
    suggestions = []
    if scenario.suggested_answers_json:
        try:
            suggestions = json.loads(scenario.suggested_answers_json)
        except Exception:
            suggestions = []

    return RoleplayScenarioOut(
        id=scenario.id,
        title=scenario.title,
        topic=scenario.topic,
        user_role=scenario.user_role,
        ai_role=scenario.ai_role,
        context_description=scenario.context_description,
        initial_ai_message=scenario.initial_ai_message,
        initial_ai_translation=scenario.initial_ai_translation,
        suggested_answers=suggestions
    )

@router.post("/chat", response_model=RoleplayMessageResponse)
async def chat_turn(
    req: RoleplayMessageRequest,
    user_id: int = 1,
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(RoleplayScenario).where(RoleplayScenario.id == req.scenario_id))
    scenario = result.scalars().first()
    if not scenario:
        raise HTTPException(status_code=404, detail="Kịch bản không tồn tại")

    response_dict = await AIRoleplayService.generate_roleplay_turn(
        scenario_title=scenario.title,
        topic=scenario.topic,
        user_role=scenario.user_role,
        ai_role=scenario.ai_role,
        context_description=scenario.context_description,
        user_message=req.user_message,
        history=req.history
    )

    # Legacy free-chat endpoint no longer awards unguarded infinite XP or mutates streak.
    return RoleplayMessageResponse(
        ai_reply=response_dict["ai_reply"],
        ai_translation=response_dict["ai_translation"],
        ai_furigana=response_dict.get("ai_furigana"),
        grammar_tip=response_dict.get("grammar_tip"),
        speaking_rating="Tự nhiên & Đúng ngữ cảnh",
        next_suggestions=response_dict.get("next_suggestions", [])
    )


@router.post("/assistant-ask", response_model=AssistantAskResponse)
async def ask_assistant(
    req: AssistantAskRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    Trợ lý ảo Sakura (Siri / Google Assistant Mode).
    Giải đáp mọi thắc mắc của người học về ngữ pháp, từ vựng, văn hóa Nhật.
    """
    answer = await AIRoleplayService.answer_assistant_question(
        question=req.question,
        history=req.history
    )

    # Assistant Q&A no longer awards unguarded infinite XP or mutates streak.
    return AssistantAskResponse(
        japanese_reply=answer.get("japanese_reply", "はい、いつでも聞いてね！"),
        romaji_reply=answer.get("romaji_reply", "Hai, itsu demo kiite ne!"),
        vietnamese_explanation=answer.get("vietnamese_explanation", "Dạ, em có thắc mắc gì cứ hỏi Senpai nhé!"),
        example_sentence=answer.get("example_sentence"),
        cultural_tip=answer.get("cultural_tip"),
        quick_suggestions=answer.get("quick_suggestions", [])
    )
