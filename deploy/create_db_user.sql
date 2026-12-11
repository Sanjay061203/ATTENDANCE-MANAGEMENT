-- Run once as a MySQL administrator AFTER loading schema.sql.
-- The web app should connect as this account, never as root.
-- Replace the password, and keep it in your host's secret settings (DB_PASSWORD).
CREATE USER IF NOT EXISTS 'attendance_app'@'%' IDENTIFIED BY 'REPLACE-WITH-A-LONG-RANDOM-PASSWORD';
GRANT SELECT, INSERT, UPDATE, DELETE ON attendance_db.* TO 'attendance_app'@'%';
FLUSH PRIVILEGES;
-- No CREATE/DROP/ALTER/GRANT: schema changes stay a deliberate admin action.
-- Tighten '%' to your app server's host or IP if your provider allows it.
