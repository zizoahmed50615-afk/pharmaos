-- THE WINDOW A CORRECTED CLOCK IS GRANTED IS A STATE OF ITS OWN.
--
-- clock_ahead is the verdict that a device's clock disagrees with its own verified history. Its
-- only cure used to be a licence file issued at or after the last activation, which can be a day -
-- a pharmacy dark because a CMOS battery died. The correction window (72 hours, once per rolling
-- 365 days, counted from the chain's own clock_correction grants) is the route back, and while it
-- is open the device is neither `active` (its clock still disagrees) nor `clock_ahead` (it may sell).
-- A status word is how the middleware, the screen and support can all say which of the three it is.
ALTER TABLE license_state
    DROP CONSTRAINT chk_license_state_status;

ALTER TABLE license_state
    ADD CONSTRAINT chk_license_state_status CHECK (status IN (
        'unlicensed', 'active', 'grace', 'read_only', 'revoked', 'clock_error', 'key_lost', 'error', 'tamper', 'clock_key_unavailable', 'clock_ahead', 'clock_correction'));
