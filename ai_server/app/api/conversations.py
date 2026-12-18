import logging
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from app.database.database import get_db
from app.services.conversation_service import ConversationService

logger = logging.getLogger("ai_server.conversations")
router = APIRouter(prefix="/api/assistant/conversations", tags=["Assistant Conversations"])

@router.get("")
async def get_conversations(
    limit: int = Query(20, ge=1, le=100, description="Số lượng bản ghi tối đa"),
    offset: int = Query(0, ge=0, description="Vị trí bắt đầu"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Lấy danh sách các phiên trò chuyện gần nhất trong SQLite Memory.
    """
    try:
        conversations = ConversationService.list_conversations(
            db=db,
            limit=limit,
            offset=offset
        )
        return {
            "status": "ok",
            "count": len(conversations),
            "limit": limit,
            "offset": offset,
            "conversations": conversations
        }
    except Exception as e:
        logger.error(f"Error fetching conversation list: {e}")
        raise HTTPException(status_code=500, detail=f"Không thể lấy danh sách cuộc trò chuyện: {str(e)}")

@router.get("/{conversation_id}")
async def get_conversation(
    conversation_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Lấy chi tiết một phiên trò chuyện bao gồm toàn bộ lịch sử tin nhắn.
    """
    detail = ConversationService.get_conversation_detail(
        db=db,
        conversation_id=conversation_id
    )
    if not detail:
        raise HTTPException(
            status_code=404,
            detail=f"Không tìm thấy cuộc trò chuyện có ID '{conversation_id}'"
        )
    return {
        "status": "ok",
        "conversation": detail
    }

@router.delete("/{conversation_id}")
async def delete_conversation(
    conversation_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Xóa một phiên trò chuyện và toàn bộ tin nhắn liên quan khỏi SQLite Memory.
    """
    success = ConversationService.delete_conversation(
        db=db,
        conversation_id=conversation_id
    )
    if not success:
        raise HTTPException(
            status_code=404,
            detail=f"Không tìm thấy cuộc trò chuyện có ID '{conversation_id}' để xóa"
        )
    return {
        "status": "ok",
        "deleted": True,
        "conversation_id": conversation_id,
        "message": "Đã xóa cuộc trò chuyện và lịch sử thành công."
    }
