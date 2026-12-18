import os
import sys
import io
import time
import numpy as np
import soundfile as sf

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from app.services.pronunciation import PronunciationEngine, AudioPreprocessor

def main():
    print("=" * 70, flush=True)
    print("BORU PRONUNCIATION ASSESSMENT ENGINE - BENCHMARK & VERIFICATION", flush=True)
    print("=" * 70, flush=True)

    test_results = []
    audio_path = "frontend/assets/audio/intro/konnichiwa.mp3"

    # TEST 1: Phat am dung chuan
    t0 = time.time()
    res1 = PronunciationEngine.assess(audio_path, "こんにちは")
    dur1 = time.time() - t0
    passed_1 = (
        res1.get("status") == "success" and
        res1.get("overallScore", 0) >= 80 and
        res1.get("completenessScore", 0) == 100
    )
    print(f"[TEST 1] Chuan 'konnichiwa': dur={dur1:.2f}s, overall={res1.get('overallScore')}, accuracy={res1.get('accuracyScore')}, completeness={res1.get('completenessScore')}. Result={'PASSED' if passed_1 else 'FAILED'}", flush=True)
    test_results.append(("1. Chuan 'konnichiwa'", passed_1, dur1))

    # TEST 2: Doc thieu tu
    t0 = time.time()
    res2 = PronunciationEngine.assess(audio_path, "こんにちは。私はアオイです。")
    dur2 = time.time() - t0
    passed_2 = (
        res2.get("status") == "success" and
        res2.get("completenessScore", 100) < 60 and
        res2.get("overallScore", 100) <= 50
    )
    print(f"[TEST 2] Thieu tu: dur={dur2:.2f}s, completeness={res2.get('completenessScore')}, overall={res2.get('overallScore')}, warnings={res2.get('warnings')}. Result={'PASSED' if passed_2 else 'FAILED'}", flush=True)
    test_results.append(("2. Doc thieu tu", passed_2, dur2))

    # TEST 3: Phat am sai mot phan
    t0 = time.time()
    audio_path_3 = "frontend/assets/audio/intro/step5.mp3"
    ref_text_3 = "さあ、タナカと一緒に泳ぎましょう！"
    res3 = PronunciationEngine.assess(audio_path_3, ref_text_3)
    dur3 = time.time() - t0
    passed_3 = (
        res3.get("status") == "success" and
        res3.get("overallScore", 100) < 75
    )
    print(f"[TEST 3] Phat am sai: dur={dur3:.2f}s, overall={res3.get('overallScore')}. Result={'PASSED' if passed_3 else 'FAILED'}", flush=True)
    test_results.append(("3. Phat am sai mot phan", passed_3, dur3))

    # TEST 4: Doc thua tu
    t0 = time.time()
    audio_path_4 = "frontend/assets/audio/intro/step0_amai.mp3"
    ref_text_4 = "こんにちは！"
    res4 = PronunciationEngine.assess(audio_path_4, ref_text_4)
    dur4 = time.time() - t0
    passed_4 = (
        res4.get("status") == "success" and
        any("từ thừa" in w for w in res4.get("warnings", []))
    )
    print(f"[TEST 4] Thua tu: dur={dur4:.2f}s, warnings={res4.get('warnings')}. Result={'PASSED' if passed_4 else 'FAILED'}", flush=True)
    test_results.append(("4. Doc thua tu", passed_4, dur4))

    # TEST 5: Am thanh qua nho
    t0 = time.time()
    pcm_orig, _, _ = AudioPreprocessor.process_audio(audio_path)
    pcm_whisper = (pcm_orig.astype(np.float32) * 0.015).astype(np.int16)
    buf = io.BytesIO()
    sf.write(buf, pcm_whisper, 16000, format='WAV', subtype='PCM_16')
    buf.seek(0)
    res5 = PronunciationEngine.assess(buf, "こんにちは")
    dur5 = time.time() - t0
    passed_5 = (res5.get("status") == "error" and res5.get("error_code") == "AUDIO_TOO_QUIET")
    print(f"[TEST 5] Qua nho: dur={dur5:.2f}s, code={res5.get('error_code')}. Result={'PASSED' if passed_5 else 'FAILED'}", flush=True)
    test_results.append(("5. Am thanh qua nho", passed_5, dur5))

    # TEST 6: Tieng on / Tap am
    t0 = time.time()
    noise = np.random.normal(0, 4000, len(pcm_orig)).astype(np.int16)
    pcm_noisy = np.clip(pcm_orig.astype(np.int32) + noise, -32768, 32767).astype(np.int16)
    buf_noise = io.BytesIO()
    sf.write(buf_noise, pcm_noisy, 16000, format='WAV', subtype='PCM_16')
    buf_noise.seek(0)
    res6 = PronunciationEngine.assess(buf_noise, "こんにちは")
    dur6 = time.time() - t0
    passed_6 = (
        res6.get("status") == "success" and
        any("tạp âm" in w or "tiếng ồn" in w for w in res6.get("warnings", []))
    )
    print(f"[TEST 6] Tieng on: dur={dur6:.2f}s, warnings={res6.get('warnings')}. Result={'PASSED' if passed_6 else 'FAILED'}", flush=True)
    test_results.append(("6. Phat hien tieng on", passed_6, dur6))

    # TEST 7: Am thanh im lang
    t0 = time.time()
    pcm_silence = np.zeros(16000 * 2, dtype=np.int16)
    buf_silence = io.BytesIO()
    sf.write(buf_silence, pcm_silence, 16000, format='WAV', subtype='PCM_16')
    buf_silence.seek(0)
    res7 = PronunciationEngine.assess(buf_silence, "こんにちは")
    dur7 = time.time() - t0
    passed_7 = (res7.get("status") == "error" and res7.get("error_code") == "AUDIO_SILENT")
    print(f"[TEST 7] Im lang: dur={dur7:.2f}s, code={res7.get('error_code')}. Result={'PASSED' if passed_7 else 'FAILED'}", flush=True)
    test_results.append(("7. Am thanh im lang", passed_7, dur7))

    # TEST 8: File khong hop le
    t0 = time.time()
    corrupt_bytes = b"NOT_A_VALID_AUDIO_HEADER_XYZ123456789"
    res8 = PronunciationEngine.assess(corrupt_bytes, "こんにちは")
    dur8 = time.time() - t0
    passed_8 = (res8.get("status") == "error" and res8.get("error_code") == "AUDIO_INVALID_FORMAT")
    print(f"[TEST 8] File loi: dur={dur8:.2f}s, code={res8.get('error_code')}. Result={'PASSED' if passed_8 else 'FAILED'}", flush=True)
    test_results.append(("8. File khong hop le", passed_8, dur8))

    print("\n" + "=" * 70, flush=True)
    print("ALL 8 TESTS COMPLETED", flush=True)
    print("=" * 70, flush=True)
    all_passed = True
    for name, status, dur in test_results:
        symbol = "PASSED" if status else "FAILED"
        if not status:
            all_passed = False
        print(f"  {name:30s} : {symbol:6s} ({dur:.2f}s)", flush=True)
    print("=" * 70, flush=True)
    if all_passed:
        print("CONGRATULATIONS: ALL 8/8 TESTS PASSED SUCCESSFULLY 100%!", flush=True)
    else:
        print("SOME TESTS FAILED", flush=True)
    print("=" * 70, flush=True)

if __name__ == '__main__':
    main()
