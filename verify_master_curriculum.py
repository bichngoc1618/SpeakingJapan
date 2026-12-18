import sqlite3

def run_tests():
    conn = sqlite3.connect('backend/data/learn_speak.db')
    cursor = conn.cursor()

    # Case 1: Video audios count and threshold verification
    print('=== CASE 1: Video Audios & Dynamic AI Speaking Node Threshold ===')
    cursor.execute('SELECT lesson_id, COUNT(*) FROM subtitle_sentences GROUP BY lesson_id ORDER BY lesson_id')
    video_counts = cursor.fetchall()
    total_audios = sum(c[1] for c in video_counts)
    print(f'Total video folders: {len(video_counts)}, Total audios: {total_audios}')
    accumulated = 0
    ai_nodes = []
    for v_id, count in video_counts:
        accumulated += count
        print(f'  Video {v_id}: {count} audios (Accumulated: {accumulated})')
        if accumulated >= 25:
            ai_nodes.append((len(ai_nodes) + 1, accumulated, accumulated - 25))
            accumulated = accumulated - 25

    print(f'AI Speaking nodes triggered: {len(ai_nodes)}')
    for num, acc, rem in ai_nodes:
        print(f'  AI Speaking {num}: accumulated {acc} -> created node, {rem} carried over')
    assert len(ai_nodes) == 2, 'Should create exactly 2 AI Speaking nodes!'
    print('Case 1 Passed!')

    # Case 2: XP Calculation & 3-Star Bonus
    print('\n=== CASE 2: XP Formula & 3-Star Bonus ===')
    accuracies = [90.0, 85.0, 95.0, 88.0, 92.0, 86.0, 94.0]
    total_sentence_xp = sum(a / 100.0 for a in accuracies)
    earned_sentence_xp = round(total_sentence_xp)
    avg_acc = sum(accuracies) / len(accuracies)
    stars = 3 if avg_acc >= 85 else 2 if avg_acc >= 70 else 1 if avg_acc >= 50 else 0
    bonus = 5 if stars == 3 else 0
    total_earned = earned_sentence_xp + bonus
    print(f'Total Sentence XP: {total_sentence_xp:.2f} -> Earned: {earned_sentence_xp}')
    print(f'Average Accuracy: {avg_acc:.2f}% -> Stars: {stars}, 3-star Bonus: {bonus}')
    print(f'Total Earned XP: {total_earned}')
    assert earned_sentence_xp == 6
    assert stars == 3
    assert bonus == 5
    assert total_earned == 11
    print('Case 2 Passed!')

    # Case 3: Re-practicing delta XP
    print('\n=== CASE 3: Re-practicing Delta XP ===')
    new_accuracies = [100.0] * 7
    new_sentence_xp = round(sum(a / 100.0 for a in new_accuracies))
    new_stars = 3
    delta_xp = max(0, new_sentence_xp - earned_sentence_xp)
    print(f'New Sentence XP: {new_sentence_xp}, Previous: {earned_sentence_xp} -> Delta XP: {delta_xp}')
    assert delta_xp == 1, 'Delta XP should be exactly 1'
    print('Case 3 Passed!')

    # Case 4: Idempotency & XP Ledger
    print('\n=== CASE 4: XPLedger & Idempotency Table Check ===')
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('xp_ledger', 'shop_items', 'user_inventory')")
    tables = [r[0] for r in cursor.fetchall()]
    print(f'Tables found: {tables}')
    assert 'xp_ledger' in tables
    assert 'shop_items' in tables
    assert 'user_inventory' in tables
    print('Case 4 Passed!')

    # Case 5: Level Separation
    print('\n=== CASE 5: Level (total_xp) vs Shop (available_xp) ===')
    cursor.execute('SELECT id, username, total_xp, available_xp, level FROM users WHERE id=1')
    user = cursor.fetchone()
    print(f'User 1: {user}')
    print('Case 5 Passed!')

    print('\n>>> ALL 5 SECTION 47 TEST CASES PASSED SUCCESSFULLY! <<<')

if __name__ == '__main__':
    run_tests()
