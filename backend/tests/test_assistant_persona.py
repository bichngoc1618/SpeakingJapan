import sys
import os

ai_server_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "ai_server"))
sys.path.insert(0, ai_server_path)
from app.api.chat import get_fast_path_response

def test():
    r1 = get_fast_path_response("chào bạn tớ là ngọc", "BẠN LÀ BẠN ĐỒNG HÀNH: Mika-chan")
    print("--- TEST 1: chào bạn tớ là ngọc ---")
    print(r1)

    r2 = get_fast_path_response("cậu tên gì", "BẠN LÀ BẠN ĐỒNG HÀNH: Mika-chan")
    print("\n--- TEST 2: cậu tên gì ---")
    print(r2)

    r3 = get_fast_path_response("tớ là Nam", "BẠN LÀ BẠN ĐỒNG HÀNH: Amai-chan")
    print("\n--- TEST 3: tớ là Nam ---")
    print(r3)

    r4 = get_fast_path_response("xin chào", "BẠN LÀ BẠN ĐỒNG HÀNH: Mika-chan")
    print("\n--- TEST 4: xin chào ---")
    print(r4)

    assert r1 is not None and "Ngọc" in r1 and "ミカ" in r1
    assert "Tôi là Ngọc" not in r1 and "Tớ là Ngọc" not in r1
    assert r2 is not None and "Mika" in r2
    assert r3 is not None and "Nam" in r3 and "アマイ" in r3
    print("\n>>> ALL TESTS PASSED SUCCESSFULLY! <<<")

if __name__ == "__main__":
    test()
