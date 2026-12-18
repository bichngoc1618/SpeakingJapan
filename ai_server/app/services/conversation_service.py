import os
import uuid
import logging
from datetime import datetime
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import desc
from app.config import settings
from app.database.models import Conversation, Message

logger = logging.getLogger("ai_server.conversation")

class ConversationService:
    _system_prompt_cache: Optional[str] = None

    @classmethod
    def get_system_prompt(cls) -> str:
        """
        Nạp system prompt từ file prompts/system_prompt.txt (luôn đọc mới nhất).
        """
        prompt_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "prompts",
            "system_prompt.txt"
        )
        if os.path.exists(prompt_path):
            try:
                with open(prompt_path, "r", encoding="utf-8") as f:
                    return f.read().strip()
            except Exception as e:
                logger.warning(f"Failed to read system_prompt.txt: {e}")

        return (
            "Bạn là Mika-chan, trợ lý AI đồng hành luyện nói tiếng Nhật trong ứng dụng BORU. "
            "Hãy trả lời tự nhiên, thân thiện và giải thích bằng tiếng Việt khi cần."
        )

    @classmethod
    def get_or_create_conversation(
        cls,
        db: Session,
        conversation_id: Optional[str] = None,
        language: str = "ja",
        initial_title: Optional[str] = None
    ) -> Conversation:
        """
        Lấy cuộc trò chuyện theo ID hoặc tạo mới nếu chưa tồn tại.
        """
        if conversation_id:
            conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
            if conv:
                return conv

        new_id = conversation_id or str(uuid.uuid4())
        conv = Conversation(
            id=new_id,
            title=initial_title or "Cuộc hội thoại mới",
            language=language
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)
        return conv

    @classmethod
    def list_conversations(
        cls,
        db: Session,
        limit: int = 20,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """
        Liệt kê các cuộc trò chuyện gần nhất.
        """
        conversations = (
            db.query(Conversation)
            .order_by(desc(Conversation.updated_at))
            .limit(limit)
            .offset(offset)
            .all()
        )
        return [c.to_dict() for c in conversations]

    @classmethod
    def get_conversation_detail(
        cls,
        db: Session,
        conversation_id: str
    ) -> Optional[Dict[str, Any]]:
        """
        Lấy thông tin chi tiết một cuộc trò chuyện cùng danh sách tin nhắn.
        """
        conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conv:
            return None

        messages = (
            db.query(Message)
            .filter(Message.conversation_id == conversation_id)
            .order_by(Message.created_at)
            .all()
        )

        detail = conv.to_dict()
        detail["messages"] = [m.to_dict() for m in messages]
        return detail

    @classmethod
    def delete_conversation(
        cls,
        db: Session,
        conversation_id: str
    ) -> bool:
        """
        Xóa một cuộc hội thoại và toàn bộ tin nhắn liên quan.
        """
        conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conv:
            return False

        db.delete(conv)
        db.commit()
        return True

    @classmethod
    def add_message(
        cls,
        db: Session,
        conversation_id: str,
        role: str,
        content: str,
        language: str = "ja",
        model_name: Optional[str] = None
    ) -> Message:
        """
        Lưu một tin nhắn mới vào cuộc hội thoại và cập nhật timestamp updated_at.
        """
        msg = Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            language=language,
            model_name=model_name
        )
        db.add(msg)

        # Cập nhật thời gian sửa đổi của phiên trò chuyện
        conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if conv:
            conv.updated_at = datetime.utcnow()

        db.commit()
        db.refresh(msg)
        return msg

    @classmethod
    def build_context_messages(
        cls,
        db: Session,
        conversation_id: str,
        custom_system_context: Optional[str] = None
    ) -> List[Dict[str, str]]:
        """
        Xây dựng danh sách tin nhắn gửi vào Ollama:
        - Tin nhắn system đầu tiên
        - Giới hạn tối đa MAX_CONTEXT_MESSAGES tin nhắn gần nhất để tối ưu RAM / tốc độ inference
        """
        system_content = cls.get_system_prompt()
        if custom_system_context:
            system_content += f"\n\nNgữ cảnh bổ sung: {custom_system_context}"

        messages: List[Dict[str, str]] = [
            {"role": "system", "content": system_content}
        ]

        # Lấy N tin nhắn gần nhất
        max_msgs = settings.MAX_CONTEXT_MESSAGES
        recent_messages = (
            db.query(Message)
            .filter(Message.conversation_id == conversation_id)
            .order_by(desc(Message.created_at))
            .limit(max_msgs)
            .all()
        )
        # Đảo ngược lại theo thứ tự thời gian tăng dần
        recent_messages.reverse()

        for m in recent_messages:
            raw_content = m.content or ""
            # Loại bỏ các đoạn CoT / suy nghĩ tiếng Anh đã lỡ lưu vào lịch sử DB trước khi đưa lại vào context
            clean_content = raw_content
            for marker in ["Hmm,", "Let me think", "Wait, the user", "In the context of N5", "Rule :", "Rule:"]:
                if marker in clean_content:
                    clean_content = clean_content.split(marker)[0].strip()
            messages.append({
                "role": m.role,
                "content": clean_content
            })

        return messages
