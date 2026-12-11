-- Roll Call schema (v2). Safe to run on an empty database.
-- Existing v1 databases: run migrations/001_v2.sql instead.
CREATE DATABASE IF NOT EXISTS attendance_db CHARACTER SET utf8mb4;
USE attendance_db;

CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(100) NOT NULL,
  email VARCHAR(120) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  role ENUM('admin','faculty','student') NOT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS batches (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80) NOT NULL UNIQUE,
  year SMALLINT NULL
);

CREATE TABLE IF NOT EXISTS students (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL UNIQUE,
  roll_no VARCHAR(30) NOT NULL UNIQUE,
  batch_id INT NOT NULL,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE RESTRICT,
  FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE RESTRICT
);

-- Admin-approved list of who may self-register, and in which batch.
-- A student can only register with a roll number AND email listed here.
CREATE TABLE IF NOT EXISTS roster_entries (
  id INT AUTO_INCREMENT PRIMARY KEY,
  roll_no VARCHAR(30) NOT NULL UNIQUE,
  email VARCHAR(120) NOT NULL,
  batch_id INT NOT NULL,
  claimed_user_id INT NULL UNIQUE,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE RESTRICT,
  FOREIGN KEY (claimed_user_id) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS subjects (
  id INT AUTO_INCREMENT PRIMARY KEY,
  code VARCHAR(20) NOT NULL,
  name VARCHAR(100) NOT NULL,
  batch_id INT NOT NULL,
  faculty_id INT NULL,
  archived TINYINT(1) NOT NULL DEFAULT 0,
  UNIQUE KEY uq_subject (code, batch_id),
  FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE RESTRICT,
  FOREIGN KEY (faculty_id) REFERENCES users(id) ON DELETE SET NULL
);

-- One row per class actually held. "Classes held" in every percentage is a
-- count of these rows, so a student with no attendance row is Pending, not hidden.
CREATE TABLE IF NOT EXISTS class_sessions (
  id INT AUTO_INCREMENT PRIMARY KEY,
  subject_id INT NOT NULL,
  session_date DATE NOT NULL,
  created_by INT NULL,
  UNIQUE KEY uq_session (subject_id, session_date),
  FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE RESTRICT,
  FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL
);

-- No row = Unmarked (pending). Status is only ever present, late or absent.
CREATE TABLE IF NOT EXISTS attendance (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  session_id INT NOT NULL,
  student_id INT NOT NULL,
  status ENUM('present','absent','late') NOT NULL,
  marked_by INT NULL,
  UNIQUE KEY uq_attendance (session_id, student_id),
  KEY idx_student (student_id),
  FOREIGN KEY (session_id) REFERENCES class_sessions(id) ON DELETE RESTRICT,
  FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE RESTRICT,
  FOREIGN KEY (marked_by) REFERENCES users(id) ON DELETE SET NULL
);

-- Maximum marks live here once per assessment, not on every student's row.
CREATE TABLE IF NOT EXISTS assessments (
  id INT AUTO_INCREMENT PRIMARY KEY,
  subject_id INT NOT NULL,
  exam_name VARCHAR(60) NOT NULL,
  max_marks DECIMAL(6,2) NOT NULL,
  UNIQUE KEY uq_assessment (subject_id, exam_name),
  CONSTRAINT chk_max_positive CHECK (max_marks > 0),
  FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE RESTRICT
);

-- No row = blank (not yet entered). A row with 0 is a real score of zero.
-- The "score <= assessment maximum" rule is enforced in the app (staff.py).
CREATE TABLE IF NOT EXISTS marks (
  id INT AUTO_INCREMENT PRIMARY KEY,
  assessment_id INT NOT NULL,
  student_id INT NOT NULL,
  marks_obtained DECIMAL(6,2) NOT NULL,
  UNIQUE KEY uq_marks (assessment_id, student_id),
  CONSTRAINT chk_score_nonneg CHECK (marks_obtained >= 0),
  FOREIGN KEY (assessment_id) REFERENCES assessments(id) ON DELETE RESTRICT,
  FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE RESTRICT
);

-- One row per (student, subject, day) alert. Claimed before sending, so a retry
-- or a double click can never email the same alert twice.
CREATE TABLE IF NOT EXISTS alert_log (
  id INT AUTO_INCREMENT PRIMARY KEY,
  student_id INT NOT NULL,
  subject_id INT NOT NULL,
  alert_date DATE NOT NULL,
  status ENUM('pending','sent','failed') NOT NULL,
  sent_by INT NULL,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uq_alert (student_id, subject_id, alert_date),
  FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
  FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE,
  FOREIGN KEY (sent_by) REFERENCES users(id) ON DELETE SET NULL
);
