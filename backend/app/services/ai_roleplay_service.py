import json
import logging
from typing import List, Dict, Any, Optional
from app.core.config import settings

logger = logging.getLogger(__name__)

class AIRoleplayService:
    @classmethod
    async def generate_roleplay_turn(
        cls,
        scenario_title: str,
        topic: str,
        user_role: str,
        ai_role: str,
        context_description: str,
        user_message: str,
        history: List[Dict[str, str]]
    ) -> Dict[str, Any]:
        """
        Conduct one turn of situational roleplay using Gemini or intelligent fallback.
        """
        if settings.GEMINI_API_KEY:
            try:
                from google import genai
                client = genai.Client(api_key=settings.GEMINI_API_KEY)
                
                system_instruction = f"""
                Bạn là đối tác luyện hội thoại tiếng Nhật trong ứng dụng LearnSpeak.
                Ngữ cảnh: {context_description}
                Chủ đề: {topic}
                Vai trò của bạn: {ai_role}
                Vai trò người dùng: {user_role}

                Nhiệm vụ của bạn:
                1. Đóng vai tự nhiên, phản hồi câu nói của người dùng bằng tiếng Nhật đời thường, thân thiện, phù hợp ngữ cảnh.
                2. Độ dài câu trả lời từ 1-2 câu tiếng Nhật (dễ nghe, tự nhiên).
                3. Trả về JSON đúng cấu trúc sau (không kèm markdown thừa):
                {{
                    "ai_reply": "Câu tiếng Nhật trả lời",
                    "ai_translation": "Bản dịch tiếng Việt tự nhiên",
                    "grammar_tip": "Gợi ý hoặc nhận xét ngắn về cách dùng từ của người dùng (nếu có)",
                    "next_suggestions": [
                        "Gợi ý câu 1 người dùng có thể nói tiếp",
                        "Gợi ý câu 2 người dùng có thể nói tiếp"
                    ]
                }}
                """

                prompt = f"Lịch sử trò chuyện trước đó:\n{json.dumps(history, ensure_ascii=False)}\n\nCâu người dùng vừa nói: '{user_message}'"
                
                response = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=prompt,
                    config={"system_instruction": system_instruction, "response_mime_type": "application/json"}
                )

                if response.text:
                    parsed = json.loads(response.text)
                    return {
                        "ai_reply": parsed.get("ai_reply", "はい、かしこまりました。"),
                        "ai_translation": parsed.get("ai_translation", "Vâng, tôi đã hiểu rồi ạ."),
                        "ai_furigana": None,
                        "grammar_tip": parsed.get("grammar_tip", "Cách bạn dùng từ rất tự nhiên!"),
                        "next_suggestions": parsed.get("next_suggestions", ["ありがとうございます", "もう一度お願いします"])
                    }
            except Exception as e:
                logger.error(f"Error calling Gemini for roleplay: {e}")

        # Intelligent Contextual Fallback
        return cls._generate_fallback_response(topic, user_message)

    @classmethod
    def _generate_fallback_response(cls, topic: str, user_message: str) -> Dict[str, Any]:
        """Context-aware fallback responses for common situations."""
        msg_lower = user_message.lower()

        if "ramen" in topic.lower() or "nhà hàng" in topic.lower() or "quán" in topic.lower():
            if "メニュー" in user_message or "menu" in msg_lower:
                return {
                    "ai_reply": "はい、どうぞ！こちらが当店のおすすめメニューです。ご注文が決まりましたらお呼びくださいね。",
                    "ai_translation": "Vâng xin mời! Đây là thực đơn các món nổi bật của quán. Khi nào chọn xong bạn gọi tôi nhé.",
                    "ai_furigana": "はい、どうぞ！こちらが当店（とうてん）のおすすめメニューです。",
                    "grammar_tip": "Hỏi 'メニューを見せてください' (Cho tôi xem menu) rất lịch sự và chuẩn người bản xứ!",
                    "next_suggestions": ["ラーメンをひとつお願いします", "おすすめは何ですか？", "水をもらえますか？"]
                }
            elif "おすすめ" in user_message or "suggest" in msg_lower:
                return {
                    "ai_reply": "一番人気は特製豚骨醤油ラーメンです！チャーシューがとても柔らかいですよ。",
                    "ai_translation": "Món được yêu thích nhất là mì Ramen Tonkotsu Shoyu đặc biệt! Thịt xá xíu rất mềm đấy ạ.",
                    "ai_furigana": "一番（いちばん）人気（にんき）は特製（とくせい）豚骨（とんこつ）醤油（しょうゆ）ラーメンです！",
                    "grammar_tip": "Khi hỏi gợi ý, mẫu 'おすすめは何ですか' (O-susume wa nan desu ka) là câu cửa miệng hữu ích nhất.",
                    "next_suggestions": ["じゃあ、それをひとつお願いします", "大盛りにできますか？", "辛いですか？"]
                }
            else:
                return {
                    "ai_reply": "かしこまりました！少々お待ちくださいませ。すぐにご用意いたしますね。",
                    "ai_translation": "Tôi đã nắm được rồi ạ! Xin quý khách vui lòng đợi một chút, món sẽ được mang lên ngay.",
                    "ai_furigana": "かしこまりました！少々（しょうしょう）お待（ま）ちくださいませ。",
                    "grammar_tip": "Bạn nói rất rõ ràng. Trong quán ăn có thể thêm 'お願いします' (Onegai shimasu) ở cuối câu nhé.",
                    "next_suggestions": ["ごちそうさまでした", "お会計をお願いします", "美味しかったです"]
                }
        else:
            # General conversation fallback
            return {
                "ai_reply": "なるほど、そうなんですね！もっと詳しく教えてもらえますか？",
                "ai_translation": "Thì ra là vậy! Bạn có thể chia sẻ chi tiết hơn một chút được không?",
                "ai_furigana": "なるほど、そうなんですね！もっと詳（くわ）しく教（おし）えてもらえますか？",
                "grammar_tip": "Cách diễn đạt của bạn rất tự nhiên và trôi chảy!",
                "next_suggestions": ["はい、実は…", "例えばですね…", "あなたはどう思いますか？"]
            }

    @classmethod
    async def answer_assistant_question(
        cls,
        question: str,
        history: List[Dict[str, str]] = []
    ) -> Dict[str, Any]:
        """
        Trợ lý AI thông minh phong cách Siri / Google Assistant (Sakura-senpai).
        Giải đáp thắc mắc ngữ pháp, từ vựng, văn hóa, đời sống du học Nhật Bản.
        """
        if settings.GEMINI_API_KEY:
            try:
                from google import genai
                client = genai.Client(api_key=settings.GEMINI_API_KEY)

                system_instruction = """
                Bạn là Sakura-senpai, trợ lý học tiếng Nhật 3D thông minh và thân thiện giống như Siri hay Google Assistant trong ứng dụng LearnSpeak.
                Bạn luôn xưng hô là "Senpai" hoặc "chị Sakura" và gọi người dùng là "em" hoặc "Aoi-chan".
                Nhiệm vụ của bạn:
                1. Khi người dùng hỏi bất kỳ câu hỏi nào về tiếng Nhật (ngữ pháp, từ vựng, cách nói, phát âm, dịch câu) hoặc cuộc sống, văn hóa Tokyo, hãy giải thích cặn kẽ, ấm áp, thông minh và dễ hiểu.
                2. Đưa ra câu tiếng Nhật ngắn gọn kèm Romaji và bản dịch/giải thích tiếng Việt.
                3. Đưa ra ví dụ cụ thể và mẹo văn hóa thực tế (nếu có).
                4. Trả về JSON đúng cấu trúc sau (không kèm markdown):
                {
                    "japanese_reply": "Câu tiếng Nhật cô đọng, dễ thương",
                    "romaji_reply": "Phiên âm Romaji của câu tiếng Nhật",
                    "vietnamese_explanation": "Giải thích chi tiết, ân cần bằng tiếng Việt",
                    "example_sentence": "Ví dụ mẫu minh họa (nếu có)",
                    "cultural_tip": "Mẹo văn hóa hoặc lưu ý ngữ pháp người Tokyo (nếu có)",
                    "quick_suggestions": ["Gợi ý câu hỏi 1", "Gợi ý câu hỏi 2"]
                }
                """

                prompt = f"Lịch sử trước đó:\n{json.dumps(history, ensure_ascii=False)}\n\nCâu hỏi của người dùng: '{question}'"

                response = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=prompt,
                    config={"system_instruction": system_instruction, "response_mime_type": "application/json"}
                )

                if response.text:
                    parsed = json.loads(response.text)
                    return {
                        "japanese_reply": parsed.get("japanese_reply", "はい、いつでも聞いてね！"),
                        "romaji_reply": parsed.get("romaji_reply", "Hai, itsu demo kiite ne!"),
                        "vietnamese_explanation": parsed.get("vietnamese_explanation", "Dạ, em có thắc mắc gì cứ hỏi Senpai nhé!"),
                        "example_sentence": parsed.get("example_sentence"),
                        "cultural_tip": parsed.get("cultural_tip"),
                        "quick_suggestions": parsed.get("quick_suggestions", ["Phân biệt は và が", "Cách gọi món ở quán ăn"])
                    }
            except Exception as e:
                logger.error(f"Error calling Gemini assistant: {e}")

        # Intelligent offline assistant response
        return cls._generate_assistant_offline_fallback(question)

    @classmethod
    def _generate_assistant_offline_fallback(cls, question: str) -> Dict[str, Any]:
        q = question.lower()

        # 1. は và が
        if "wa" in q or "ga" in q or "は" in q or "が" in q or "phân biệt wa" in q:
            return {
                "japanese_reply": "「は」は主題を表し、「が」は新しい情報や主語を強調するよ！",
                "romaji_reply": '"Wa" wa shudai o arawashi, "ga" wa atarashii jouhou ya shugo o kyouchou suru yo!',
                "vietnamese_explanation": "Điểm khác biệt cốt lõi: 'は' (Wa) dùng để giới thiệu chủ đề (nhấn mạnh thông tin mới phía sau); còn 'が' (Ga) dùng để nhấn mạnh chính chủ thể hành động hoặc tả hiện tượng trước mắt.",
                "example_sentence": "• 私は学生です (Tôi là học sinh - nhấn mạnh 'học sinh')\n• 私がやります (Chính tôi sẽ làm - nhấn mạnh 'chính tôi')",
                "cultural_tip": "Khi mới làm quen giới thiệu tên mình, luôn dùng '私は〜' em nhé!",
                "quick_suggestions": ["Khi nào dùng ください và お願いします?", "Cách chia thể Te động từ"]
            }

        # 2. ください vs お願いします
        if "kudasai" in q or "onegai" in q or "ください" in q or "お願いします" in q:
            return {
                "japanese_reply": "「お願いします」の方が丁寧で、サービスやお店でよく使うよ！",
                "romaji_reply": '"Onegaishimasu" no hou ga teinei de, saabisu ya omise de yoku tsukau yo!',
                "vietnamese_explanation": "'ください' dùng khi xin vật thể cụ thể hoặc yêu cầu hành động (~てください). 'お願いします' lịch sự hơn, dùng khi nhờ người khác làm dịch vụ (gọi taxi, thanh toán, quầy cafe, nhờ người lạ).",
                "example_sentence": "• 水をください (Cho tôi xin nước - thân mật)\n• お会計をお願いします (Làm phiền tính tiền giúp tôi - lịch sự chuẩn mực)",
                "cultural_tip": "Ở quán ăn hoặc với người mới gặp, dùng 'お願いします' luôn ghi điểm tuyệt đối!",
                "quick_suggestions": ["Cách gọi món tại quán ăn", "Phân biệt は và が"]
            }

        # 3. Tiền tip ở Nhật
        if "tip" in q or "tiền boa" in q or "boa" in q or "tiền tip" in q:
            return {
                "japanese_reply": "日本にはチップの文化がないから、渡さなくて大丈夫だよ！",
                "romaji_reply": "Nihon ni wa chippu no bunka ga nai kara, watasanakute daijoubu da yo!",
                "vietnamese_explanation": "Nhật Bản hoàn toàn KHÔNG có văn hóa tiền tip (tiền boa)! Các nhà hàng, khách sạn và taxi ở Nhật coi phục vụ chu đáo là trách nhiệm. Nếu em để lại tiền thừa trên bàn, nhân viên sẽ chạy theo trả lại em đấy!",
                "example_sentence": "Thay vì tip, em chỉ cần cúi đầu nói: 「ごちそうさまでした、美味しかったです！」(Cảm ơn bữa ăn, rất ngon ạ!)",
                "cultural_tip": "Người Nhật trân trọng lời cảm ơn chân thành hơn là tiền tip nhé!",
                "quick_suggestions": ["Quy tắc đi tàu điện ngầm Tokyo", "Cách cúi chào Ojigi"]
            }

        # 4. Tàu điện ngầm Tokyo
        if "tàu" in q or "ga" in q or "metro" in q or "điện ngầm" in q or "densha" in q:
            return {
                "japanese_reply": "電車の中ではマナーモードにして、通話は控えてね！",
                "romaji_reply": "Densha no naka de wa manaa moodo ni shite, tsuuwa wa hikaete ne!",
                "vietnamese_explanation": "Khi đi tàu điện Tokyo, có 4 quy tắc vàng: 1. Để điện thoại chế độ rung (Manner mode) và không nghe điện thoại; 2. Xếp hàng theo 2 hàng kẻ trên sân ga; 3. Không ăn uống trên tàu; 4. Nhường ghế ưu tiên (Priority Seat).",
                "example_sentence": "すみません、この電車は新宿に行きますか？ (Xin lỗi, tàu này có đi Shinjuku không ạ?)",
                "cultural_tip": "Hãy mua thẻ Suica hoặc Pasmo nạp sẵn tiền vào điện thoại để quẹt qua cửa soát vé chỉ trong 1 giây!",
                "quick_suggestions": ["Văn hóa tiền tip tại Nhật", "Cách nói xin lỗi chuẩn"]
            }

        # 5. Xin lỗi (Sumimasen vs Gomen)
        if "xin lỗi" in q or "sumimasen" in q or "gomen" in q or "cảm ơn" in q:
            return {
                "japanese_reply": "「すみません」は謝るときだけでなく、感謝や声かけにも使えるよ！",
                "romaji_reply": '"Sumimasen" wa ayamaru toki dake de naku, kansha ya koekake ni mo tsukaeru yo!',
                "vietnamese_explanation": "'すみません' (Sumimasen) là từ quyền lực nhất nước Nhật: vừa là 'Xin lỗi vì làm phiền', vừa là 'Cảm ơn nhẹ khi được nhường đường', vừa để 'Gọi nhân viên quán'. 'ごめんなさい' chỉ dùng xin lỗi thân mật với bạn bè.",
                "example_sentence": "• すみません、メニューをお願いします (Xin lỗi cho tôi xem menu)\n• ごめんね、待たせちゃって！(Xin lỗi vì bắt bạn đợi nha!)",
                "cultural_tip": "Trong thang máy hoặc tàu điện vô tình chạm người khác, hãy nói khẽ 'Sumimasen' và gật đầu nhẹ.",
                "quick_suggestions": ["Cách gọi món tại quán ăn", "Phân biệt は và が"]
            }

        # Default smart friendly assistant reply
        return {
            "japanese_reply": "何でもさくら先輩に聞いてね！日本語の勉強、応援してるよ！",
            "romaji_reply": "Nan demo Sakura-senpai ni kiite ne! Nihongo no benkyou, ouen shiteru yo!",
            "vietnamese_explanation": f"Câu hỏi của em về '{question}' rất thú vị! Senpai luôn ở đây sẵn sàng giải đáp mọi thắc mắc ngữ pháp N5-N1, từ vựng hoặc kinh nghiệm sống tại Tokyo. Em có thể hỏi về cách phân biệt trợ từ, cách nói lịch sự, hoặc mẹo thi JLPT nhé!",
            "example_sentence": "日本語について知りたいことがあれば、何でも教えてね！ (Nếu có điều gì muốn biết về tiếng Nhật, hãy nói cho Senpai nhé!)",
            "cultural_tip": "Học tiếng Nhật bằng cách giao tiếp trực tiếp hàng ngày là cách tiến bộ nhanh nhất!",
            "quick_suggestions": ["Phân biệt は và が", "Văn hóa tiền tip ở Nhật", "Cách chia thể Te động từ", "Quy tắc đi tàu điện Tokyo"]
        }
