-- Run in Database Actions > SQL, signed in as ADMIN.

-- 1. Once, before the app starts: an account for the app that can only use its own tables.
--    Choose your own password: 12 to 30 characters, with upper case, lower case and a number.
CREATE USER mediconnect IDENTIFIED BY "CHANGE_ME" QUOTA UNLIMITED ON data;
GRANT CREATE SESSION, CREATE TABLE, CREATE SEQUENCE TO mediconnect;

-- 2. After "init-db": the tables the app made.
SELECT table_name FROM all_tables WHERE owner = 'MEDICONNECT' ORDER BY table_name;

-- 3. While you create, change and delete records in the website, run these again each time.
SELECT id, patient_id, provider_id, starts_at, status, reason
FROM mediconnect.appointments ORDER BY id DESC;

SELECT id, full_name, date_of_birth, phone, medical_history
FROM mediconnect.patient_profiles ORDER BY id DESC;

SELECT p.id, p.full_name, p.specialty, p.languages, c.name AS clinic, p.verified
FROM mediconnect.provider_profiles p
LEFT JOIN mediconnect.clinics c ON c.id = p.clinic_id
ORDER BY p.id DESC;

-- 4. Who has signed in, and with which role.
SELECT id, email, role, created_at FROM mediconnect.users ORDER BY id DESC;
