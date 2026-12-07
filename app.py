import os
from functools import wraps
from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, jsonify
)
import config
from database.db import init_db, get_db
from database.seed_data import seed_database
from services.auth_service import (
    register_student, authenticate_student, get_student_by_id,
    get_user_by_id
)
from services.quiz_service import (
    get_diagnostic_questions, get_topic_questions,
    evaluate_diagnostic_quiz, evaluate_topic_quiz
)
from services.adaptive_engine import (
    get_adaptive_material, get_curriculum_status,
    get_next_recommended_topic
)
from services.report_service import get_student_performance_data
from services.framework_service import (
    get_dashboard_subjects, get_subject_overview, get_subject_info,
    get_topic_info, get_initial_quiz_questions, get_final_quiz_questions,
    get_mastery_quiz_questions, evaluate_initial_quiz, evaluate_final_quiz,
    evaluate_mastery_quiz, get_quiz_result_detail,
    get_adaptive_notes_and_video, get_full_progress_report
)

app = Flask(__name__)
app.config.from_object(config)


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "student_id" not in session and "user_id" not in session:
            flash("Please log in to access this page.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated_function


def _current_student_id():
    return session.get("student_id") or session.get("user_id")


@app.context_processor
def inject_user():
    sid = _current_student_id()
    current_user = get_student_by_id(sid) if sid else None
    return dict(current_user=current_user)


# ----------------- LANDING & AUTHENTICATION -----------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if _current_student_id():
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        name = request.form.get("name") or request.form.get("username", "")
        email = request.form.get("email", "")
        password = request.form.get("password", "")

        success, result = register_student(name, email, password)
        if success:
            session["student_id"] = result["id"]
            session["user_id"] = result["id"]
            session["username"] = result["name"]
            flash(f"Welcome to AdaptLearn, {result['name']}! Choose a subject to begin.", "success")
            return redirect(url_for("dashboard"))
        else:
            flash(result, "danger")

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if _current_student_id():
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        identifier = request.form.get("email") or request.form.get("identifier", "")
        password = request.form.get("password", "")

        success, result = authenticate_student(identifier, password)
        if success:
            session["student_id"] = result["id"]
            session["user_id"] = result["id"]
            session["username"] = result["name"]
            flash(f"Welcome back, {result['name']}!", "success")
            return redirect(url_for("dashboard"))
        else:
            flash(result, "danger")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out successfully.", "info")
    return redirect(url_for("index"))


# ----------------- DASHBOARD & 4 SUBJECTS -----------------

@app.route("/dashboard")
@login_required
def dashboard():
    sid = _current_student_id()
    student = get_student_by_id(sid)
    subjects = get_dashboard_subjects(sid)
    total_completed = sum(s["completed_topics"] for s in subjects)
    overall_pct = round((total_completed / 20.0) * 100.0, 1)
    return render_template(
        "dashboard.html",
        student=student,
        subjects=subjects,
        total_completed=total_completed,
        overall_pct=overall_pct
    )


@app.route("/subject/<subject_code>")
@login_required
def subject_view(subject_code):
    sid = _current_student_id()
    overview = get_subject_overview(sid, subject_code)
    if not overview:
        flash("Subject not found.", "danger")
        return redirect(url_for("dashboard"))

    # Requirement 3: On subject click, start Initial Quiz if not yet completed
    if not overview["has_initial_quiz"]:
        return redirect(url_for("initial_quiz", subject_code=subject_code))

    return render_template("subject.html", overview=overview)


# ----------------- INITIAL & FINAL QUIZZES -----------------

@app.route("/quiz/initial/<subject_code>")
@login_required
def initial_quiz(subject_code):
    subj = get_subject_info(subject_code)
    if not subj:
        flash("Subject not found.", "danger")
        return redirect(url_for("dashboard"))

    questions = get_initial_quiz_questions(subject_code)
    return render_template(
        "quiz.html",
        quiz_type="initial",
        subject=subj,
        topic=None,
        level="Basic",
        questions=questions,
        submit_url=url_for("submit_initial_quiz", subject_code=subject_code),
        duration_seconds=600
    )


@app.route("/quiz/initial/<subject_code>/submit", methods=["POST"])
@login_required
def submit_initial_quiz(subject_code):
    sid = _current_student_id()
    answers = {}
    for key, val in request.form.items():
        if key.startswith("q_"):
            answers[key[2:]] = val

    result_id = evaluate_initial_quiz(sid, subject_code, answers)
    if not result_id:
        flash("Unable to evaluate quiz.", "danger")
        return redirect(url_for("dashboard"))

    return redirect(url_for("quiz_result", result_id=result_id))


@app.route("/notes/<subject_code>/<topic_slug>")
@login_required
def notes_view(subject_code, topic_slug):
    sid = _current_student_id()
    data = get_adaptive_notes_and_video(sid, subject_code, topic_slug)
    if not data:
        flash("Topic not found.", "danger")
        return redirect(url_for("dashboard"))

    overview = get_subject_overview(sid, subject_code)
    if not overview["has_initial_quiz"]:
        flash("Please complete the Initial Diagnostic Quiz first.", "warning")
        return redirect(url_for("initial_quiz", subject_code=subject_code))

    if data["status"] == "locked":
        flash("Complete the previous topic with at least 70% to unlock this topic.", "warning")
        return redirect(url_for("subject_view", subject_code=subject_code))

    return render_template("notes.html", data=data)


@app.route("/quiz/final/<subject_code>/<topic_slug>")
@login_required
def final_quiz(subject_code, topic_slug):
    sid = _current_student_id()
    data = get_adaptive_notes_and_video(sid, subject_code, topic_slug)
    if not data:
        flash("Topic not found.", "danger")
        return redirect(url_for("dashboard"))

    if data["status"] == "locked":
        flash("This topic is locked. Score 70% or higher on the previous topic first.", "warning")
        return redirect(url_for("subject_view", subject_code=subject_code))

    questions = get_final_quiz_questions(subject_code, topic_slug, data["level"])
    return render_template(
        "quiz.html",
        quiz_type="final",
        subject=data["subject"],
        topic=data["topic"],
        level=data["level"],
        questions=questions,
        submit_url=url_for("submit_final_quiz", subject_code=subject_code, topic_slug=topic_slug),
        duration_seconds=600
    )


@app.route("/quiz/final/<subject_code>/<topic_slug>/submit", methods=["POST"])
@login_required
def submit_final_quiz(subject_code, topic_slug):
    sid = _current_student_id()
    answers = {}
    for key, val in request.form.items():
        if key.startswith("q_"):
            answers[key[2:]] = val

    result_id = evaluate_final_quiz(sid, subject_code, topic_slug, answers)
    if not result_id:
        flash("Unable to evaluate final quiz.", "danger")
        return redirect(url_for("subject_view", subject_code=subject_code))

    return redirect(url_for("quiz_result", result_id=result_id))


@app.route("/quiz/mastery/<subject_code>")
@login_required
def mastery_quiz(subject_code):
    sid = _current_student_id()
    overview = get_subject_overview(sid, subject_code)
    if not overview:
        flash("Subject not found.", "danger")
        return redirect(url_for("dashboard"))

    if not overview["is_completed"]:
        flash("Complete all 5 topics first to unlock the 10-MCQ Mixed Mastery Quiz.", "warning")
        return redirect(url_for("subject_view", subject_code=subject_code))

    questions = get_mastery_quiz_questions(subject_code)
    return render_template(
        "quiz.html",
        quiz_type="mastery",
        subject=overview["subject"],
        topic=None,
        level="Mixed (Tougher)",
        questions=questions,
        submit_url=url_for("submit_mastery_quiz", subject_code=subject_code),
        duration_seconds=600
    )


@app.route("/quiz/mastery/<subject_code>/submit", methods=["POST"])
@login_required
def submit_mastery_quiz(subject_code):
    sid = _current_student_id()
    overview = get_subject_overview(sid, subject_code)
    if not overview or not overview["is_completed"]:
        flash("Complete all 5 topics before submitting the Mixed Mastery Quiz.", "warning")
        return redirect(url_for("dashboard"))

    answers = {}
    for key, val in request.form.items():
        if key.startswith("q_"):
            answers[key[2:]] = val

    result_id = evaluate_mastery_quiz(sid, subject_code, answers)
    if not result_id:
        flash("Unable to evaluate mixed mastery quiz.", "danger")
        return redirect(url_for("subject_view", subject_code=subject_code))

    return redirect(url_for("quiz_result", result_id=result_id))


# ----------------- RESULT REVIEW & PROGRESS REPORT -----------------

@app.route("/result/<int:result_id>")
@login_required
def quiz_result(result_id):
    sid = _current_student_id()
    result = get_quiz_result_detail(sid, result_id)
    if not result:
        flash("Quiz result not found.", "warning")
        return redirect(url_for("dashboard"))

    return render_template("result.html", result=result)


@app.route("/progress")
@login_required
def progress_report():
    sid = _current_student_id()
    student = get_student_by_id(sid)
    report = get_full_progress_report(sid)
    return render_template("progress.html", student=student, report=report)


@app.route("/completion/<subject_code>")
@login_required
def subject_completion(subject_code):
    sid = _current_student_id()
    student = get_student_by_id(sid)
    overview = get_subject_overview(sid, subject_code)
    if not overview:
        return redirect(url_for("dashboard"))
    return render_template("completion.html", student=student, overview=overview)


# ----------------- LEGACY ROUTES KEPT FOR TEST COMPATIBILITY -----------------

@app.route("/quiz/diagnostic")
@login_required
def diagnostic_quiz():
    user = get_user_by_id(_current_student_id())
    questions = get_diagnostic_questions()
    return render_template("quiz/diagnostic.html", user=user, questions=questions)


@app.route("/api/quiz/diagnostic/submit", methods=["POST"])
@login_required
def submit_diagnostic_quiz():
    data = request.get_json() or {}
    answers = data.get("answers", {})
    evaluation = evaluate_diagnostic_quiz(_current_student_id(), answers)
    session["learning_level"] = evaluation["assigned_level"]
    return jsonify({
        "success": True,
        "evaluation": evaluation,
        "redirect_url": url_for("diagnostic_result", attempt_id=evaluation["attempt_id"])
    })


@app.route("/quiz/diagnostic/result/<int:attempt_id>")
@login_required
def diagnostic_result(attempt_id):
    user = get_user_by_id(_current_student_id())
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT score_percentage, correct_answers, total_questions, assigned_level, completed_at
        FROM quiz_attempts
        WHERE id = ? AND user_id = ?
    """, (attempt_id, user["id"]))
    attempt = cursor.fetchone()

    cursor.execute("""
        SELECT ai_feedback_summary, strengths, weaknesses, recommended_next_topic
        FROM performance_reports
        WHERE attempt_id = ? AND user_id = ?
    """, (attempt_id, user["id"]))
    report = cursor.fetchone()
    conn.close()

    if not attempt:
        flash("Diagnostic attempt record not found.", "warning")
        return redirect(url_for("dashboard"))

    return render_template(
        "quiz/diagnostic_result.html",
        user=user,
        attempt=dict(attempt),
        report=dict(report) if report else None
    )


@app.route("/learn/<int:topic_id>")
@login_required
def learn_material(topic_id):
    user = get_user_by_id(_current_student_id())
    material_data = get_adaptive_material(user["id"], topic_id)
    if not material_data or not material_data["topic"]:
        flash("Topic material not found.", "danger")
        return redirect(url_for("dashboard"))
    return render_template("learning/material_view.html", user=user, data=material_data)


@app.route("/quiz/topic/<int:topic_id>")
@login_required
def topic_quiz(topic_id):
    user = get_user_by_id(_current_student_id())
    material_data = get_adaptive_material(user["id"], topic_id)
    questions = get_topic_questions(topic_id)
    if not questions:
        flash("No questions available for this topic yet.", "info")
        return redirect(url_for("learn_material", topic_id=topic_id))
    return render_template("quiz/topic_quiz.html", user=user, topic=material_data["topic"], questions=questions)


@app.route("/api/quiz/topic/<int:topic_id>/submit", methods=["POST"])
@login_required
def submit_topic_quiz(topic_id):
    data = request.get_json() or {}
    answers = data.get("answers", {})
    evaluation = evaluate_topic_quiz(_current_student_id(), topic_id, answers)
    curriculum = get_curriculum_status(_current_student_id(), subject_id=1)
    is_fully_completed = curriculum["is_curriculum_completed"]
    return jsonify({
        "success": True,
        "evaluation": evaluation,
        "is_course_completed": is_fully_completed,
        "completion_url": url_for("completion_view") if is_fully_completed else None
    })


@app.route("/reports")
@login_required
def reports():
    user = get_user_by_id(_current_student_id())
    perf_data = get_student_performance_data(user["id"])
    return render_template("dashboard/reports.html", perf=perf_data)


@app.route("/completion")
@login_required
def completion_view():
    user = get_user_by_id(_current_student_id())
    curriculum = get_curriculum_status(user["id"], subject_id=1)
    perf_data = get_student_performance_data(user["id"])
    return render_template("learning/completion.html", user=user, curriculum=curriculum, perf=perf_data)


# Ensure DB tables are initialized when imported by Gunicorn on Render
init_db()
seed_database()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"AdaptLearn server starting on http://127.0.0.1:{port} ...")
    app.run(host="0.0.0.0", port=port, debug=config.DEBUG)
