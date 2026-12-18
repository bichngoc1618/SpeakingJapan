import os
import sys
import re
import json
import sqlite3

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from app.services.timeline_aligner import align_lesson_folder, natural_sort_key

def run_alignment_and_update_db():
    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    lessons_base = os.path.join(backend_dir, "uploads", "lessons")
    db_path = os.path.join(backend_dir, "data", "learn_speak.db")

    folders = sorted(
        [d for d in os.listdir(lessons_base) if os.path.isdir(os.path.join(lessons_base, d))],
        key=natural_sort_key
    )

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    total_sentences = 0
    aligned_count = 0
    needs_review_count = 0

    print("================================================================================")
    print(" KOTOHA VIDEO & SCRIPT TIMELINE ACOUSTIC ALIGNMENT PIPELINE")
    print("================================================================================")

    for folder_name in folders:
        folder_path = os.path.join(lessons_base, folder_name)
        print(f"\nAligning {folder_name}...")
        meta = align_lesson_folder(folder_path)
        
        # Get folder index (e.g. video_1 -> 1, video_6 -> 6)
        folder_idx_match = re.search(r'\d+', folder_name)
        lesson_id = int(folder_idx_match.group(0)) if folder_idx_match else 1
        duration_sec = meta.get("duration_seconds", 15)

        # Update video_lessons duration
        cursor.execute(
            "UPDATE video_lessons SET duration_seconds = ? WHERE id = ?",
            (duration_sec, lesson_id)
        )

        cursor.execute("SELECT node_id FROM video_lessons WHERE id = ?", (lesson_id,))
        row = cursor.fetchone()
        node_id = row[0] if row else lesson_id

        sentences = meta.get("sentences", [])
        print(f"  Lesson ID: {lesson_id} (Node: {node_id}, Video Duration: {duration_sec}s, Sentences: {len(sentences)})")

        for s in sentences:
            order_idx = s.get("order_index")
            start_t = s.get("start_time", 0.0)
            end_t = s.get("end_time", 1.0)
            conf = s.get("alignment_confidence", 1.0)
            status = s.get("alignment_status", "ALIGNED")
            orig_audio = s.get("original_filename", "")
            notes = s.get("review_notes", "")
            ja_text = s.get("japanese_text", "")
            speaker = s.get("speaker", "")

            total_sentences += 1
            if status == "ALIGNED":
                aligned_count += 1
            else:
                needs_review_count += 1

            # Update or insert into subtitle_sentences
            cursor.execute(
                """
                UPDATE subtitle_sentences
                SET start_time = ?, end_time = ?, alignment_confidence = ?, alignment_status = ?,
                    original_audio_name = ?, review_notes = ?
                WHERE lesson_id = ? AND order_index = ?
                """,
                (start_t, end_t, conf, status, orig_audio, notes, lesson_id, order_idx)
            )

            status_icon = "✓" if status == "ALIGNED" else "⚠"
            print(f"    {status_icon} [{order_idx}] {start_t:5.2f}s - {end_t:5.2f}s (conf: {conf:.2f}, {status:12s}) | {speaker}: {ja_text}")

    conn.commit()
    conn.close()

    print("\n================================================================================")
    print(f" ALIGNMENT SUMMARY:")
    print(f" Total Sentences: {total_sentences}")
    print(f" Successfully Aligned (ALIGNED): {aligned_count} ({aligned_count/max(1,total_sentences)*100:.1f}%)")
    print(f" Needs Review (NEEDS_REVIEW): {needs_review_count} ({needs_review_count/max(1,total_sentences)*100:.1f}%)")
    print(" Database updated successfully at backend/data/learn_speak.db!")
    print("================================================================================")

if __name__ == "__main__":
    run_alignment_and_update_db()
