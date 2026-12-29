-- Every existing branch starts outside ETA e-receipt enrollment. Country-level
-- tax profiles describe the system available in the country, not branch filing.
ALTER TABLE settings
    ADD COLUMN eta_enrolled BOOLEAN NOT NULL DEFAULT FALSE;

-- Make the existing-row state explicit: there is no evidence that a branch has
-- enrolled through this product, so do not infer it from the country profile.
UPDATE settings SET eta_enrolled = FALSE;
