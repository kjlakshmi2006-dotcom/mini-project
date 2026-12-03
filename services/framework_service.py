import json
import os
import config
from database.db import get_db

QUESTIONS_PATH = os.path.join(config.BASE_DIR, "data", "questions.json")
NOTES_PATH = os.path.join(config.BASE_DIR, "data", "notes.json")

SUBJECT_META = [
    {
        "code": "python",
        "name": "Python",
        "tagline": "Core syntax, loops, functions, OOP & file/exception handling",
        "icon": "fa-brands fa-python",
        "accent": "blue",
        "topics": [
            {"slug": "basics", "name": "Basics", "order": 1},
            {"slug": "loops", "name": "Loops", "order": 2},
            {"slug": "functions", "name": "Functions", "order": 3},
            {"slug": "oop", "name": "OOP", "order": 4},
            {"slug": "file_handling_exception", "name": "File Handling & Exception", "order": 5},
        ],
    },
    {
        "code": "c_programming",
        "name": "C Programming",
        "tagline": "Procedural fundamentals, loops, arrays, pointers, structs & file I/O",
        "icon": "fa-solid fa-code",
        "accent": "indigo",
        "topics": [
            {"slug": "basics", "name": "Basics", "order": 1},
            {"slug": "loops_conditions", "name": "Loops & Conditions", "order": 2},
            {"slug": "functions_arrays", "name": "Functions & Arrays", "order": 3},
            {"slug": "pointers_structures", "name": "Pointers & Structures", "order": 4},
            {"slug": "file_handling", "name": "File Handling", "order": 5},
        ],
    },
    {
        "code": "basic_electronics",
        "name": "Basic Electronics",
        "tagline": "Components, Ohm's law, diodes, transistors, digital logic & op-amps",
        "icon": "fa-solid fa-bolt",
        "accent": "sky",
        "topics": [
            {"slug": "basics_components", "name": "Basics & Components", "order": 1},
            {"slug": "ohms_law_circuits", "name": "Ohm's Law & Circuits", "order": 2},
            {"slug": "diodes_transistors", "name": "Diodes & Transistors", "order": 3},
            {"slug": "digital_electronics", "name": "Digital Electronics", "order": 4},
            {"slug": "opamp_sensors", "name": "Op-Amp & Sensors", "order": 5},
        ],
    },
    {
        "code": "microcontroller_8051",
        "name": "Microcontroller (8051)",
        "tagline": "8051 hardware, memory architecture, assembly/C, timers & interfacing",
        "icon": "fa-solid fa-microchip",
        "accent": "cyan",
        "topics": [
            {"slug": "intro_8051", "name": "Introduction to 8051", "order": 1},
            {"slug": "architecture", "name": "Architecture", "order": 2},
            {"slug": "programming", "name": "Programming", "order": 3},
            {"slug": "timers_interrupts", "name": "Timers & Interrupts", "order": 4},
            {"slug": "interfacing_applications", "name": "Interfacing & Applications", "order": 5},
        ],
    },
]

SUBJECT_MAP = {s["code"]: s for s in SUBJECT_META}


def _load_questions():
    with open(QUESTIONS_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _load_notes():
    with open(NOTES_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def classify_level(percentage):
    """
    < 40%     -> Basic
    40% - 70% -> Intermediate
    > 70%     -> Advanced
    """
    pct = float(percentage)
    if pct < 40.0:
        return "Basic"
    elif pct <= 70.0:
        return "Intermediate"
    return "Advanced"


def get_subject_info(subject_code):
    return SUBJECT_MAP.get(subject_code)


def get_topic_info(subject_code, topic_slug):
    subj = SUBJECT_MAP.get(subject_code)
    if not subj:
        return None
    for t in subj["topics"]:
        if t["slug"] == topic_slug:
            return t
    return None


def get_dashboard_subjects(student_id):
    """Returns the 4 subjects with progress bar metrics and latest level for each."""
    conn = get_db()
    cursor = conn.cursor()

    cards = []
    for subj in SUBJECT_META:
        code = subj["code"]
        cursor.execute("""
            SELECT score_percentage, assigned_level, weak_topics, strong_topics, completed_at
            FROM quiz_results
            WHERE student_id = ? AND subject_code = ? AND quiz_type = 'initial'
            ORDER BY id DESC LIMIT 1
        """, (student_id, code))
        init_row = cursor.fetchone()

        cursor.execute("""
            SELECT status, final_score
            FROM progress
            WHERE student_id = ? AND subject_code = ?
        """, (student_id, code))
        prog_rows = cursor.fetchall()

        completed_count = sum(1 for r in prog_rows if r["status"] == "completed")
        total_topics = len(subj["topics"])
        progress_pct = round((completed_count / total_topics) * 100, 1) if total_topics else 0.0

        weak_list = json.loads(init_row["weak_topics"]) if (init_row and init_row["weak_topics"]) else []
        strong_list = json.loads(init_row["strong_topics"]) if (init_row and init_row["strong_topics"]) else []

        cards.append({
            **subj,
            "has_initial_quiz": init_row is not None,
            "initial_score": round(init_row["score_percentage"], 1) if init_row else None,
            "level": init_row["assigned_level"] if init_row else None,
            "completed_topics": completed_count,
            "total_topics": total_topics,
            "progress_pct": progress_pct,
            "is_completed": completed_count == total_topics,
            "weak_topics": weak_list,
            "strong_topics": strong_list,
        })

    conn.close()
    return cards


def ensure_subject_progress_initialized(student_id, subject_code, initial_score, level, weak_topics, strong_topics):
    """Creates/updates the 5 topic rows in `progress` for this student & subject. Topic 1 is unlocked."""
    subj = SUBJECT_MAP.get(subject_code)
    if not subj:
        return

    conn = get_db()
    cursor = conn.cursor()
    weak_json = json.dumps(weak_topics)
    strong_json = json.dumps(strong_topics)

    for topic in subj["topics"]:
        default_status = "unlocked" if topic["order"] == 1 else "locked"
        cursor.execute("""
            INSERT INTO progress (
                student_id, subject_code, topic_slug, topic_name, topic_order,
                initial_score, level, final_score, improvement_pct,
                weak_topics, strong_topics, status, attempts_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0.0, 0.0, ?, ?, ?, 0)
            ON CONFLICT(student_id, subject_code, topic_slug) DO UPDATE SET
                initial_score = excluded.initial_score,
                level = excluded.level,
                weak_topics = CASE
                    WHEN progress.attempts_count = 0 THEN excluded.weak_topics
                    ELSE progress.weak_topics
                END,
                strong_topics = CASE
                    WHEN progress.attempts_count = 0 THEN excluded.strong_topics
                    ELSE progress.strong_topics
                END,
                updated_at = CURRENT_TIMESTAMP
        """, (
            student_id, subject_code, topic["slug"], topic["name"], topic["order"],
            initial_score, level, weak_json, strong_json, default_status
        ))

    conn.commit()
    conn.close()


def get_subject_overview(student_id, subject_code):
    """Returns subject details, latest initial quiz summary, weak/strong topics, and all 5 topics with lock state."""
    subj = SUBJECT_MAP.get(subject_code)
    if not subj:
        return None

    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id, score_percentage, assigned_level, weak_topics, strong_topics, completed_at
        FROM quiz_results
        WHERE student_id = ? AND subject_code = ? AND quiz_type = 'initial'
        ORDER BY id DESC LIMIT 1
    """, (student_id, subject_code))
    init_row = cursor.fetchone()

    cursor.execute("""
        SELECT * FROM progress
        WHERE student_id = ? AND subject_code = ?
        ORDER BY topic_order ASC
    """, (student_id, subject_code))
    prog_rows = {r["topic_slug"]: dict(r) for r in cursor.fetchall()}
    conn.close()

    weak_raw = json.loads(init_row["weak_topics"]) if (init_row and init_row["weak_topics"]) else []
    strong_raw = json.loads(init_row["strong_topics"]) if (init_row and init_row["strong_topics"]) else []

    # Extract weak topic short names for highlighting topic cards
    weak_names = set()
    for w in weak_raw:
        # Format: "You are weak in Loops - Need more practice in Loops"
        if "You are weak in " in w:
            part = w.split("You are weak in ", 1)[1].split(" - ")[0].strip()
            weak_names.add(part)
        else:
            weak_names.add(w)

    topics_list = []
    completed_count = 0
    for t in subj["topics"]:
        p = prog_rows.get(t["slug"])
        status = p["status"] if p else ("unlocked" if t["order"] == 1 else "locked")
        final_score = round(p["final_score"], 1) if p else 0.0
        attempts = p["attempts_count"] if p else 0
        if status == "completed":
            completed_count += 1
        topics_list.append({
            **t,
            "status": status,
            "final_score": final_score,
            "attempts_count": attempts,
            "is_weak": t["name"] in weak_names,
            "is_strong": t["name"] in strong_raw,
        })

    total_topics = len(subj["topics"])
    progress_pct = round((completed_count / total_topics) * 100, 1) if total_topics else 0.0

    return {
        "subject": subj,
        "has_initial_quiz": init_row is not None,
        "initial_score": round(init_row["score_percentage"], 1) if init_row else 0.0,
        "level": init_row["assigned_level"] if init_row else "Basic",
        "weak_topics": weak_raw,
        "strong_topics": strong_raw,
        "topics": topics_list,
        "completed_topics": completed_count,
        "total_topics": total_topics,
        "progress_pct": progress_pct,
        "is_completed": completed_count == total_topics,
    }


def get_initial_quiz_questions(subject_code):
    qbank = _load_questions()
    subj_q = qbank.get(subject_code)
    if not subj_q:
        return []
    questions = subj_q.get("initial_quiz", [])
    return [
        {
            "index": idx + 1,
            "sub_topic": item["sub_topic"],
            "question": item["question"],
            "options": item["options"],
        }
        for idx, item in enumerate(questions)
    ]


def get_final_quiz_questions(subject_code, topic_slug, level):
    qbank = _load_questions()
    subj_q = qbank.get(subject_code, {})
    topic_q = subj_q.get("topics", {}).get(topic_slug, {})
    questions = topic_q.get(level) or topic_q.get("Basic", [])
    return [
        {
            "index": idx + 1,
            "sub_topic": item["sub_topic"],
            "question": item["question"],
            "options": item["options"],
        }
        for idx, item in enumerate(questions)
    ]


def _analyze_subtopics(review_items):
    """
    AI Sub-Topic Weakness Analyzer:
    Groups answers by sub_topic. Any sub-topic with < 100% accuracy (or missed question)
    is flagged as weak; fully mastered sub-topics are strong.
    """
    stats = {}
    for item in review_items:
        st = item["sub_topic"]
        if st not in stats:
            stats[st] = {"total": 0, "correct": 0}
        stats[st]["total"] += 1
        if item["is_correct"]:
            stats[st]["correct"] += 1

    weak_messages = []
    strong_topics = []
    for st, data in stats.items():
        if data["correct"] < data["total"]:
            weak_messages.append(f"You are weak in {st} - Need more practice in {st}")
        else:
            strong_topics.append(st)

    return weak_messages, strong_topics


def evaluate_initial_quiz(student_id, subject_code, submitted_answers):
    qbank = _load_questions()
    subj_q = qbank.get(subject_code)
    if not subj_q:
        return None

    questions = subj_q.get("initial_quiz", [])
    total = len(questions)
    correct_count = 0
    review = []

    for idx, qitem in enumerate(questions):
        q_num = str(idx + 1)
        ans = (submitted_answers.get(q_num) or "").strip().upper()
        is_correct = (ans == qitem["correct"])
        if is_correct:
            correct_count += 1

        review.append({
            "index": idx + 1,
            "sub_topic": qitem["sub_topic"],
            "question": qitem["question"],
            "options": qitem["options"],
            "student_answer": ans if ans in ("A", "B", "C", "D") else "Not Answered",
            "student_answer_text": qitem["options"].get(ans, "Not Answered"),
            "correct_answer": qitem["correct"],
            "correct_answer_text": qitem["options"][qitem["correct"]],
            "is_correct": is_correct,
            "explanation": qitem["explanation"],
        })

    score_pct = round((correct_count / total) * 100.0, 1) if total else 0.0
    assigned_level = classify_level(score_pct)
    weak_topics, strong_topics = _analyze_subtopics(review)

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO quiz_results (
            student_id, subject_code, topic_slug, topic_name, quiz_type,
            assigned_level, total_questions, correct_answers, score_percentage,
            weak_topics, strong_topics, review_json
        ) VALUES (?, ?, NULL, NULL, 'initial', ?, ?, ?, ?, ?, ?, ?)
    """, (
        student_id, subject_code, assigned_level, total, correct_count, score_pct,
        json.dumps(weak_topics), json.dumps(strong_topics), json.dumps(review)
    ))
    result_id = cursor.lastrowid
    conn.commit()
    conn.close()

    ensure_subject_progress_initialized(
        student_id, subject_code, score_pct, assigned_level, weak_topics, strong_topics
    )

    return result_id


def evaluate_final_quiz(student_id, subject_code, topic_slug, submitted_answers):
    subj = SUBJECT_MAP.get(subject_code)
    topic_info = get_topic_info(subject_code, topic_slug)
    if not subj or not topic_info:
        return None

    conn = get_db()
    cursor = conn.cursor()

    # Determine student's level and initial score for this subject
    cursor.execute("""
        SELECT score_percentage, assigned_level
        FROM quiz_results
        WHERE student_id = ? AND subject_code = ? AND quiz_type = 'initial'
        ORDER BY id DESC LIMIT 1
    """, (student_id, subject_code))
    init_row = cursor.fetchone()
    level = init_row["assigned_level"] if init_row else "Basic"
    initial_score = float(init_row["score_percentage"]) if init_row else 0.0

    qbank = _load_questions()
    topic_q = qbank.get(subject_code, {}).get("topics", {}).get(topic_slug, {})
    questions = topic_q.get(level) or topic_q.get("Basic", [])

    total = len(questions)
    correct_count = 0
    review = []

    for idx, qitem in enumerate(questions):
        q_num = str(idx + 1)
        ans = (submitted_answers.get(q_num) or "").strip().upper()
        is_correct = (ans == qitem["correct"])
        if is_correct:
            correct_count += 1

        review.append({
            "index": idx + 1,
            "sub_topic": qitem["sub_topic"],
            "question": qitem["question"],
            "options": qitem["options"],
            "student_answer": ans if ans in ("A", "B", "C", "D") else "Not Answered",
            "student_answer_text": qitem["options"].get(ans, "Not Answered"),
            "correct_answer": qitem["correct"],
            "correct_answer_text": qitem["options"][qitem["correct"]],
            "is_correct": is_correct,
            "explanation": qitem["explanation"],
        })

    score_pct = round((correct_count / total) * 100.0, 1) if total else 0.0
    passed = score_pct >= 70.0

    # Weak/strong topic identification on Final Quiz
    if passed:
        weak_topics = []
        strong_topics = [topic_info["name"]]
    else:
        weak_topics = [f"You are weak in {topic_info['name']} - Need more practice in {topic_info['name']}"]
        strong_topics = []

    # Save into quiz_results
    cursor.execute("""
        INSERT INTO quiz_results (
            student_id, subject_code, topic_slug, topic_name, quiz_type,
            assigned_level, total_questions, correct_answers, score_percentage,
            weak_topics, strong_topics, review_json
        ) VALUES (?, ?, ?, ?, 'final', ?, ?, ?, ?, ?, ?, ?)
    """, (
        student_id, subject_code, topic_slug, topic_info["name"], level,
        total, correct_count, score_pct,
        json.dumps(weak_topics), json.dumps(strong_topics), json.dumps(review)
    ))
    result_id = cursor.lastrowid

    # Ensure progress row exists
    cursor.execute("""
        SELECT status, final_score FROM progress
        WHERE student_id = ? AND subject_code = ? AND topic_slug = ?
    """, (student_id, subject_code, topic_slug))
    existing_prog = cursor.fetchone()

    best_final = max(score_pct, float(existing_prog["final_score"])) if existing_prog else score_pct
    new_status = "completed" if (passed or (existing_prog and existing_prog["status"] == "completed")) else "unlocked"
    improvement = round(best_final - initial_score, 1)

    cursor.execute("""
        INSERT INTO progress (
            student_id, subject_code, topic_slug, topic_name, topic_order,
            initial_score, level, final_score, improvement_pct,
            weak_topics, strong_topics, status, attempts_count, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, CURRENT_TIMESTAMP)
        ON CONFLICT(student_id, subject_code, topic_slug) DO UPDATE SET
            initial_score = excluded.initial_score,
            level = excluded.level,
            final_score = MAX(progress.final_score, excluded.final_score),
            improvement_pct = ROUND(MAX(progress.final_score, excluded.final_score) - excluded.initial_score, 1),
            weak_topics = excluded.weak_topics,
            strong_topics = excluded.strong_topics,
            status = CASE
                WHEN progress.status = 'completed' OR excluded.status = 'completed' THEN 'completed'
                ELSE 'unlocked'
            END,
            attempts_count = progress.attempts_count + 1,
            updated_at = CURRENT_TIMESTAMP
    """, (
        student_id, subject_code, topic_slug, topic_info["name"], topic_info["order"],
        initial_score, level, score_pct, improvement,
        json.dumps(weak_topics), json.dumps(strong_topics), new_status
    ))

    # Next Topic Unlock Logic: ONLY unlock next topic when Final Quiz >= 70%
    if passed:
        next_order = topic_info["order"] + 1
        next_topic = next((t for t in subj["topics"] if t["order"] == next_order), None)
        if next_topic:
            cursor.execute("""
                INSERT INTO progress (
                    student_id, subject_code, topic_slug, topic_name, topic_order,
                    initial_score, level, final_score, improvement_pct,
                    weak_topics, strong_topics, status, attempts_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0.0, 0.0, '[]', '[]', 'unlocked', 0)
                ON CONFLICT(student_id, subject_code, topic_slug) DO UPDATE SET
                    status = CASE
                        WHEN progress.status = 'completed' THEN 'completed'
                        ELSE 'unlocked'
                    END
            """, (
                student_id, subject_code, next_topic["slug"], next_topic["name"],
                next_topic["order"], initial_score, level
            ))

    conn.commit()
    conn.close()
    return result_id


def get_quiz_result_detail(student_id, result_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM quiz_results
        WHERE id = ? AND student_id = ?
    """, (result_id, student_id))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return None

    res = dict(row)
    res["weak_topics"] = json.loads(res["weak_topics"] or "[]")
    res["strong_topics"] = json.loads(res["strong_topics"] or "[]")
    res["review"] = json.loads(res["review_json"] or "[]")

    subj = SUBJECT_MAP.get(res["subject_code"], {})
    res["subject_name"] = subj.get("name", res["subject_code"])

    # Determine next topic or completion status
    next_topic = None
    all_completed = False
    if res["quiz_type"] == "initial":
        next_topic = subj.get("topics", [None])[0]
    else:
        topic_info = get_topic_info(res["subject_code"], res["topic_slug"])
        if topic_info:
            next_order = topic_info["order"] + 1
            next_topic = next((t for t in subj.get("topics", []) if t["order"] == next_order), None)
            if res["score_percentage"] >= 70.0 and next_topic is None:
                cursor.execute("""
                    SELECT COUNT(*) as cnt FROM progress
                    WHERE student_id = ? AND subject_code = ? AND status = 'completed'
                """, (student_id, res["subject_code"]))
                cnt = cursor.fetchone()["cnt"]
                all_completed = (cnt >= len(subj.get("topics", [])))

    conn.close()
    res["next_topic"] = next_topic
    res["all_completed"] = all_completed
    res["passed"] = res["score_percentage"] >= 70.0
    return res


def get_adaptive_notes_and_video(student_id, subject_code, topic_slug):
    subj = SUBJECT_MAP.get(subject_code)
    topic_info = get_topic_info(subject_code, topic_slug)
    if not subj or not topic_info:
        return None

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT assigned_level FROM quiz_results
        WHERE student_id = ? AND subject_code = ? AND quiz_type = 'initial'
        ORDER BY id DESC LIMIT 1
    """, (student_id, subject_code))
    init_row = cursor.fetchone()
    level = init_row["assigned_level"] if init_row else "Basic"

    cursor.execute("""
        SELECT status, final_score, attempts_count
        FROM progress
        WHERE student_id = ? AND subject_code = ? AND topic_slug = ?
    """, (student_id, subject_code, topic_slug))
    prog_row = cursor.fetchone()
    conn.close()

    # Enforce lock rule: Topic 1 is unlocked after initial quiz; others require previous >= 70%
    topic_status = prog_row["status"] if prog_row else ("unlocked" if topic_info["order"] == 1 else "locked")

    notes_bank = _load_notes()
    topic_notes = notes_bank.get(subject_code, {}).get("topics", {}).get(topic_slug, {})
    level_content = topic_notes.get("levels", {}).get(level) or topic_notes.get("levels", {}).get("Basic")

    return {
        "subject": subj,
        "topic": topic_info,
        "level": level,
        "status": topic_status,
        "final_score": round(prog_row["final_score"], 1) if prog_row else 0.0,
        "attempts_count": prog_row["attempts_count"] if prog_row else 0,
        "content": level_content,
    }


def get_full_progress_report(student_id):
    """Aggregates Initial Score, Level, Final Score, Improvement %, Weak/Strong topics & Chart.js data."""
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT * FROM progress
        WHERE student_id = ?
        ORDER BY subject_code ASC, topic_order ASC
    """, (student_id,))
    progress_rows = [dict(r) for r in cursor.fetchall()]

    cursor.execute("""
        SELECT * FROM quiz_results
        WHERE student_id = ?
        ORDER BY completed_at DESC, id DESC
    """, (student_id,))
    history_rows = [dict(r) for r in cursor.fetchall()]
    conn.close()

    # Subject-level summaries
    subject_summaries = []
    chart_labels = []
    chart_initial_scores = []
    chart_final_scores = []

    all_weak = []
    all_strong = []
    seen_weak = set()
    seen_strong = set()

    for subj in SUBJECT_META:
        code = subj["code"]
        init_r = next((h for h in history_rows if h["subject_code"] == code and h["quiz_type"] == "initial"), None)
        subj_prog = [p for p in progress_rows if p["subject_code"] == code]
        completed = sum(1 for p in subj_prog if p["status"] == "completed")

        attempted_finals = [p["final_score"] for p in subj_prog if p["attempts_count"] > 0]
        avg_final = round(sum(attempted_finals) / len(attempted_finals), 1) if attempted_finals else 0.0
        init_score = round(init_r["score_percentage"], 1) if init_r else 0.0
        improvement = round(avg_final - init_score, 1) if (init_r and attempted_finals) else 0.0

        if init_r:
            for w in json.loads(init_r["weak_topics"] or "[]"):
                label = f"[{subj['name']}] {w}"
                if label not in seen_weak:
                    seen_weak.add(label)
                    all_weak.append(label)
            for s in json.loads(init_r["strong_topics"] or "[]"):
                label = f"{subj['name']}: {s}"
                if label not in seen_strong:
                    seen_strong.add(label)
                    all_strong.append(label)

        for p in subj_prog:
            if p["attempts_count"] > 0:
                for w in json.loads(p["weak_topics"] or "[]"):
                    label = f"[{subj['name']}] {w}"
                    if label not in seen_weak:
                        seen_weak.add(label)
                        all_weak.append(label)
                for s in json.loads(p["strong_topics"] or "[]"):
                    label = f"{subj['name']}: {s}"
                    if label not in seen_strong:
                        seen_strong.add(label)
                        all_strong.append(label)

        subject_summaries.append({
            "code": code,
            "name": subj["name"],
            "has_started": init_r is not None,
            "initial_score": init_score,
            "level": init_r["assigned_level"] if init_r else "Not Assessed",
            "avg_final_score": avg_final,
            "improvement_pct": improvement,
            "completed_topics": completed,
            "total_topics": len(subj["topics"]),
            "topics": subj_prog,
        })

        chart_labels.append(subj["name"])
        chart_initial_scores.append(init_score)
        chart_final_scores.append(avg_final)

    total_completed = sum(s["completed_topics"] for s in subject_summaries)
    overall_pct = round((total_completed / 20.0) * 100.0, 1)

    # Enrich topic progress rows with readable subject name
    for p in progress_rows:
        p["subject_name"] = SUBJECT_MAP.get(p["subject_code"], {}).get("name", p["subject_code"])

    # Enrich history rows
    for h in history_rows:
        h["subject_name"] = SUBJECT_MAP.get(h["subject_code"], {}).get("name", h["subject_code"])

    return {
        "subject_summaries": subject_summaries,
        "progress_rows": progress_rows,
        "history_rows": history_rows,
        "weak_topics": all_weak,
        "strong_topics": all_strong,
        "total_completed": total_completed,
        "total_topics": 20,
        "overall_pct": overall_pct,
        "chart": {
            "labels": chart_labels,
            "initial_scores": chart_initial_scores,
            "final_scores": chart_final_scores,
        },
    }
