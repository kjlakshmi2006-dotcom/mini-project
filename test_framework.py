import json
import unittest
from app import app
from database.db import init_db, get_db
from services.framework_service import (
    SUBJECT_META, classify_level, get_initial_quiz_questions,
    get_final_quiz_questions, _load_questions, _load_notes
)


class TestMultiSubjectFramework(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        app.config["TESTING"] = True
        cls.client = app.test_client()

    def test_01_datasets_integrity(self):
        qbank = _load_questions()
        notes = _load_notes()
        self.assertEqual(len(SUBJECT_META), 4)
        total_topics = 0
        for subj in SUBJECT_META:
            code = subj["code"]
            self.assertIn(code, qbank)
            self.assertIn(code, notes)
            self.assertEqual(len(subj["topics"]), 5)
            self.assertEqual(len(qbank[code]["initial_quiz"]), 10)
            init_qs = {x["question"] for x in qbank[code]["initial_quiz"]}

            for t in subj["topics"]:
                slug = t["slug"]
                total_topics += 1
                self.assertIn(slug, notes[code]["topics"])
                topic_video_ids = set()
                for lvl in ("Basic", "Intermediate", "Advanced"):
                    self.assertIn(lvl, notes[code]["topics"][slug]["levels"])
                    lvl_note = notes[code]["topics"][slug]["levels"][lvl]
                    self.assertIn("youtube.com/embed/", lvl_note["video_url"])
                    self.assertIn("end=1200", lvl_note["video_url"])
                    self.assertEqual(lvl_note["duration"], "20 min")
                    self.assertTrue(lvl_note.get("watch_url", "").startswith("https://www.youtube.com/watch?v="))
                    vid = lvl_note["video_url"].split("/embed/")[-1].split("?")[0]
                    topic_video_ids.add(vid)
                    fqs = qbank[code]["topics"][slug][lvl]
                    self.assertEqual(len(fqs), 10)
                    # Ensure final quiz questions differ from initial quiz
                    for fq in fqs:
                        self.assertNotIn(fq["question"], init_qs)
                self.assertEqual(len(topic_video_ids), 1)

            # Verify 10-MCQ mixed mastery_quiz across all 5 topics
            self.assertIn("mastery_quiz", qbank[code])
            m_qs = qbank[code]["mastery_quiz"]
            self.assertEqual(len(m_qs), 10)
            sub_counts = {}
            for mq in m_qs:
                self.assertEqual(len(mq["options"]), 4)
                self.assertNotIn(mq["question"], init_qs)
                sub_counts[mq["sub_topic"]] = sub_counts.get(mq["sub_topic"], 0) + 1
            self.assertEqual(len(sub_counts), 5)
            self.assertTrue(all(v == 2 for v in sub_counts.values()))

        self.assertEqual(total_topics, 20)

    def test_02_level_boundaries(self):
        self.assertEqual(classify_level(30), "Basic")
        self.assertEqual(classify_level(39.9), "Basic")
        self.assertEqual(classify_level(40), "Intermediate")
        self.assertEqual(classify_level(70), "Intermediate")
        self.assertEqual(classify_level(70.1), "Advanced")
        self.assertEqual(classify_level(100), "Advanced")

    def test_03_full_student_flow_and_unlock_logic(self):
        email = "framework_tester@example.com"
        # Clean previous test student if re-run
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT id FROM students WHERE LOWER(email) = ?", (email,))
        row = cur.fetchone()
        if row:
            sid = row["id"]
            cur.execute("DELETE FROM quiz_results WHERE student_id = ?", (sid,))
            cur.execute("DELETE FROM progress WHERE student_id = ?", (sid,))
            cur.execute("DELETE FROM students WHERE id = ?", (sid,))
            conn.commit()
        conn.close()

        # 1. Landing page & Registration -> redirects to dashboard
        r_home = self.client.get("/")
        self.assertEqual(r_home.status_code, 200)

        r_reg = self.client.post("/register", data={
            "name": "Framework Tester",
            "email": email,
            "password": "password123"
        }, follow_redirects=True)
        self.assertEqual(r_reg.status_code, 200)
        body = r_reg.get_data(as_text=True)
        self.assertIn("Python", body)
        self.assertIn("C Programming", body)
        self.assertIn("Basic Electronics", body)
        self.assertIn("Microcontroller (8051)", body)

        # Verify saved in `students` table
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT * FROM students WHERE email = ?", (email,))
        student = cur.fetchone()
        self.assertIsNotNone(student)
        sid = student["id"]
        conn.close()

        # 2. Clicking Python subject before initial quiz redirects to Initial Quiz (10 MCQs, 10m timer)
        r_subj = self.client.get("/subject/python", follow_redirects=True)
        self.assertEqual(r_subj.status_code, 200)
        self.assertIn("Initial Diagnostic Quiz (10 MCQs)", r_subj.get_data(as_text=True))
        self.assertIn("10:00", r_subj.get_data(as_text=True))

        # 3. Submit Initial Quiz with 50% (5 right, 5 wrong -> Intermediate, Loops weak)
        qbank = _load_questions()
        init_qs = qbank["python"]["initial_quiz"]
        form_data = {}
        for idx, item in enumerate(init_qs):
            # Answer Basics (0,1), Functions (4,5), OOP (6) correctly -> 50% -> Intermediate
            # Fail Loops (2,3) -> Loops weak!
            if idx in (0, 1, 4, 5, 6):
                form_data[f"q_{idx+1}"] = item["correct"]
            else:
                wrong = "A" if item["correct"] != "A" else "B"
                form_data[f"q_{idx+1}"] = wrong

        r_init_sub = self.client.post("/quiz/initial/python/submit", data=form_data, follow_redirects=True)
        self.assertEqual(r_init_sub.status_code, 200)
        res_html = r_init_sub.get_data(as_text=True)
        self.assertIn("Assigned Level: Intermediate", res_html)
        self.assertIn("You are weak in Loops - Need more practice in Loops", res_html)
        self.assertIn("Explanation:", res_html)

        # 4. Topic 2 (Loops) must be LOCKED until Topic 1 (Basics) >= 70%
        r_locked = self.client.get("/notes/python/loops", follow_redirects=True)
        self.assertEqual(r_locked.status_code, 200)
        self.assertIn("Complete the previous topic with at least 70%", r_locked.get_data(as_text=True))

        # 5. Open Topic 1 (Basics) notes -> must show Intermediate notes & compulsory 20-min YouTube video
        r_notes = self.client.get("/notes/python/basics")
        self.assertEqual(r_notes.status_code, 200)
        notes_html = r_notes.get_data(as_text=True)
        self.assertIn("Intermediate", notes_html)
        self.assertIn("Compulsory YouTube Video", notes_html)
        self.assertIn("Duration: 20 min", notes_html)
        self.assertIn("https://www.youtube.com/embed/", notes_html)

        # 6. Fail Topic 1 Final Quiz (score 40% < 70%) -> Need More Practice, Topic 2 stays LOCKED
        final_qs = qbank["python"]["topics"]["basics"]["Intermediate"]
        fail_data = {}
        for idx, item in enumerate(final_qs):
            fail_data[f"q_{idx+1}"] = item["correct"] if idx < 4 else ("A" if item["correct"] != "A" else "B")

        r_fail = self.client.post("/quiz/final/python/basics/submit", data=fail_data, follow_redirects=True)
        self.assertEqual(r_fail.status_code, 200)
        fail_html = r_fail.get_data(as_text=True)
        self.assertIn("Need More Practice", fail_html)
        self.assertIn("Read Same Topic Again", fail_html)

        # Verify Topic 2 still locked
        r_still_locked = self.client.get("/notes/python/loops", follow_redirects=True)
        self.assertIn("Complete the previous topic with at least 70%", r_still_locked.get_data(as_text=True))

        # 7. Pass Topic 1 Final Quiz (score 90% >= 70%) -> Great Job! Completed + Unlock Topic 2
        pass_data = {}
        for idx, item in enumerate(final_qs):
            pass_data[f"q_{idx+1}"] = item["correct"] if idx < 9 else ("A" if item["correct"] != "A" else "B")

        r_pass = self.client.post("/quiz/final/python/basics/submit", data=pass_data, follow_redirects=True)
        self.assertEqual(r_pass.status_code, 200)
        pass_html = r_pass.get_data(as_text=True)
        self.assertIn("Great Job! Completed", pass_html)
        self.assertIn("Go to Next Topic: Loops", pass_html)

        # Verify Topic 2 (Loops) is NOW unlocked!
        r_loops_notes = self.client.get("/notes/python/loops")
        self.assertEqual(r_loops_notes.status_code, 200)
        self.assertIn("Intermediate", r_loops_notes.get_data(as_text=True))

        # 8. Check Progress Report page renders cleanly with Improvement % and Chart.js data
        r_prog = self.client.get("/progress")
        self.assertEqual(r_prog.status_code, 200)
        prog_html = r_prog.get_data(as_text=True)
        self.assertIn("Initial vs Final Score Comparison", prog_html)
        self.assertIn("+40.0%", prog_html)  # 90% final - 50% initial = +40.0%

        # 9. Mixed Mastery Quiz must be blocked until all 5 topics are completed
        r_m_locked = self.client.get("/quiz/mastery/python", follow_redirects=True)
        self.assertIn("Complete all 5 topics first", r_m_locked.get_data(as_text=True))

        # 10. Complete remaining topics (loops, functions, oop, file_handling_exception)
        for slug in ("loops", "functions", "oop", "file_handling_exception"):
            t_qs = qbank["python"]["topics"][slug]["Intermediate"]
            t_data = {f"q_{i+1}": item["correct"] for i, item in enumerate(t_qs)}
            r_t = self.client.post(f"/quiz/final/python/{slug}/submit", data=t_data, follow_redirects=True)
            self.assertEqual(r_t.status_code, 200)
            if slug == "file_handling_exception":
                self.assertIn("Take 10-MCQ Mixed Mastery Quiz (All Topics)", r_t.get_data(as_text=True))

        # 11. Now open and submit the 10-MCQ Mixed Mastery Quiz
        r_mastery = self.client.get("/quiz/mastery/python")
        self.assertEqual(r_mastery.status_code, 200)
        m_html = r_mastery.get_data(as_text=True)
        self.assertIn("Final Mixed Mastery Quiz (10 MCQs)", m_html)
        self.assertIn("10:00", m_html)

        m_qs = qbank["python"]["mastery_quiz"]
        m_submit = {}
        for idx, item in enumerate(m_qs):
            # Answer 8 correctly (80%), miss both OOP questions (indices 6,7)
            if idx in (6, 7):
                m_submit[f"q_{idx+1}"] = "A" if item["correct"] != "A" else "B"
            else:
                m_submit[f"q_{idx+1}"] = item["correct"]

        r_m_res = self.client.post("/quiz/mastery/python/submit", data=m_submit, follow_redirects=True)
        self.assertEqual(r_m_res.status_code, 200)
        m_res_html = r_m_res.get_data(as_text=True)
        self.assertIn("Mixed Mastery Assessment: 80.0%", m_res_html)
        self.assertIn("You are weak in OOP - Need more practice in OOP", m_res_html)
        self.assertIn("View Completion Certificate", m_res_html)

        print("[TEST PASS] Full multi-subject framework flow + post-completion 10-MCQ Mixed Mastery Quiz verified!")


if __name__ == "__main__":
    unittest.main()
