-- Upgrade a v1 database (the original schema.sql) to v2.   BACK UP FIRST (mysqldump).
-- Run as an administrator, inside the attendance database:  mysql -u root -p attendance_db < migrations/001_v2.sql
--
-- What changes for existing data
--   * Every date that has any saved attendance becomes one class session. Students who have no
--     entry on such a date become Pending, so percentages can drop to their true value.
--   * Maximum marks move to one row per (subject, assessment). If two students had different
--     maximums for the same assessment, the LARGEST is kept: check the report at the end.
--   * Deleting a student, subject or batch with history is now blocked (RESTRICT) instead of cascading.

CREATE TABLE class_sessions (
  id INT AUTO_INCREMENT PRIMARY KEY,
  subject_id INT NOT NULL,
  session_date DATE NOT NULL,
  created_by INT NULL,
  UNIQUE KEY uq_session (subject_id, session_date)
);
INSERT INTO class_sessions (subject_id, session_date, created_by)
  SELECT subject_id, att_date, MIN(marked_by) FROM attendance GROUP BY subject_id, att_date;

RENAME TABLE attendance TO attendance_v1;
CREATE TABLE attendance (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  session_id INT NOT NULL,
  student_id INT NOT NULL,
  status ENUM('present','absent','late') NOT NULL,
  marked_by INT NULL,
  UNIQUE KEY uq_attendance (session_id, student_id),
  KEY idx_student (student_id)
);
INSERT INTO attendance (session_id, student_id, status, marked_by)
  SELECT cs.id, a.student_id, a.status, a.marked_by
  FROM attendance_v1 a JOIN class_sessions cs ON cs.subject_id = a.subject_id AND cs.session_date = a.att_date;

CREATE TABLE assessments (
  id INT AUTO_INCREMENT PRIMARY KEY,
  subject_id INT NOT NULL,
  exam_name VARCHAR(60) NOT NULL,
  max_marks DECIMAL(6,2) NOT NULL,
  UNIQUE KEY uq_assessment (subject_id, exam_name),
  CONSTRAINT chk_max_positive CHECK (max_marks > 0)
);
INSERT INTO assessments (subject_id, exam_name, max_marks)
  SELECT subject_id, exam_name, MAX(max_marks) FROM marks WHERE max_marks > 0 GROUP BY subject_id, exam_name;

RENAME TABLE marks TO marks_v1;
CREATE TABLE marks (
  id INT AUTO_INCREMENT PRIMARY KEY,
  assessment_id INT NOT NULL,
  student_id INT NOT NULL,
  marks_obtained DECIMAL(6,2) NOT NULL,
  UNIQUE KEY uq_marks (assessment_id, student_id),
  CONSTRAINT chk_score_nonneg CHECK (marks_obtained >= 0)
);
INSERT INTO marks (assessment_id, student_id, marks_obtained)
  SELECT a.id, m.student_id, m.marks_obtained
  FROM marks_v1 m JOIN assessments a ON a.subject_id = m.subject_id AND a.exam_name = m.exam_name
  WHERE m.marks_obtained <= a.max_marks;

ALTER TABLE subjects ADD COLUMN archived TINYINT(1) NOT NULL DEFAULT 0;

CREATE TABLE roster_entries (
  id INT AUTO_INCREMENT PRIMARY KEY,
  roll_no VARCHAR(30) NOT NULL UNIQUE,
  email VARCHAR(120) NOT NULL,
  batch_id INT NOT NULL,
  claimed_user_id INT NULL UNIQUE,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- Students who already have accounts are recorded as registered.
INSERT INTO roster_entries (roll_no, email, batch_id, claimed_user_id)
  SELECT st.roll_no, u.email, st.batch_id, u.id FROM students st JOIN users u ON u.id = st.user_id;

CREATE TABLE alert_log (
  id INT AUTO_INCREMENT PRIMARY KEY,
  student_id INT NOT NULL,
  subject_id INT NOT NULL,
  alert_date DATE NOT NULL,
  status ENUM('pending','sent','failed') NOT NULL,
  sent_by INT NULL,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uq_alert (student_id, subject_id, alert_date)
);

-- Foreign keys: history can no longer be deleted by a cascade.
ALTER TABLE students DROP FOREIGN KEY students_ibfk_1, DROP FOREIGN KEY students_ibfk_2;
ALTER TABLE students ADD CONSTRAINT fk_students_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE RESTRICT,
                     ADD CONSTRAINT fk_students_batch FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE RESTRICT;
ALTER TABLE subjects DROP FOREIGN KEY subjects_ibfk_1;
ALTER TABLE subjects ADD CONSTRAINT fk_subjects_batch FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE RESTRICT;
ALTER TABLE class_sessions ADD CONSTRAINT fk_cs_subject FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE RESTRICT,
                           ADD CONSTRAINT fk_cs_user FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE attendance ADD CONSTRAINT fk_att_session FOREIGN KEY (session_id) REFERENCES class_sessions(id) ON DELETE RESTRICT,
                       ADD CONSTRAINT fk_att_student FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE RESTRICT,
                       ADD CONSTRAINT fk_att_user FOREIGN KEY (marked_by) REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE assessments ADD CONSTRAINT fk_as_subject FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE RESTRICT;
ALTER TABLE marks ADD CONSTRAINT fk_marks_as FOREIGN KEY (assessment_id) REFERENCES assessments(id) ON DELETE RESTRICT,
                  ADD CONSTRAINT fk_marks_student FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE RESTRICT;
ALTER TABLE roster_entries ADD CONSTRAINT fk_roster_batch FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE RESTRICT,
                           ADD CONSTRAINT fk_roster_user FOREIGN KEY (claimed_user_id) REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE alert_log ADD CONSTRAINT fk_alert_student FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
                      ADD CONSTRAINT fk_alert_subject FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE,
                      ADD CONSTRAINT fk_alert_user FOREIGN KEY (sent_by) REFERENCES users(id) ON DELETE SET NULL;

-- Check these before dropping the old tables:
SELECT (SELECT COUNT(*) FROM attendance_v1) AS v1_attendance_rows, (SELECT COUNT(*) FROM attendance) AS v2_attendance_rows,
       (SELECT COUNT(*) FROM marks_v1) AS v1_marks_rows, (SELECT COUNT(*) FROM marks) AS v2_marks_rows;
SELECT subject_id, exam_name, COUNT(DISTINCT max_marks) AS different_maximums
  FROM marks_v1 GROUP BY subject_id, exam_name HAVING COUNT(DISTINCT max_marks) > 1;
-- When satisfied:  DROP TABLE attendance_v1, marks_v1;
