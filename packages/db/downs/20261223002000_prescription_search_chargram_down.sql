-- Down for 20261223002000_prescription_search_chargram.sql
-- The character-gram FUNCTIONS are not dropped here: they belong to the migration that owns them.
DROP INDEX IF EXISTS prescriptions.idx_prescriptions_doctor_name_char_vector;
ALTER TABLE prescriptions DROP COLUMN IF EXISTS doctor_name_char_vector;
DROP INDEX IF EXISTS public.idx_data_subjects_name_char_vector;
ALTER TABLE data_subjects DROP COLUMN IF EXISTS full_name_char_vector;
