-- The ETA seller block is the pharmacy's own registration data, and three of its required values
-- had nowhere to live: the branch code, the activity code, and the branch address in the parts
-- ETA's Receipt v1.2 asks for. A receipt built without them is refused by name
-- (compliance/eta_adapter.py: _seller_block), which is right, but until now the values could not be
-- entered anywhere, so enrolment would have failed with a message naming a field nobody could set.
--
-- Nullable on purpose: a branch that has not enrolled has no values, and a NULL must read as "not
-- filled in yet" rather than as a default. "0" is a legitimate branch code, so there is no
-- sentinel and no default.
--
-- The address is split into parts rather than reusing settings.address, because ETA requires
-- country, governate, regionCity, street and buildingNumber as separate fields; guessing a split
-- from free text produces a document the authority rejects.
alter table settings
  add column if not exists eta_branch_code text,
  add column if not exists eta_activity_code text,
  add column if not exists eta_address_country text,
  add column if not exists eta_address_governate text,
  add column if not exists eta_address_region_city text,
  add column if not exists eta_address_street text,
  add column if not exists eta_address_building_number text;

comment on column settings.eta_branch_code is
  'ETA seller.branchCode (sdk.invoicing.eta.gov.eg/documents/receipt-v1-2/). Issued with the branch registration; "0" is a real value, NULL means not filled in.';
comment on column settings.eta_activity_code is
  'ETA seller.activityCode (sdk.invoicing.eta.gov.eg/codes/activity-types/). Retail pharmacy is 4772; the code on the branch own registration wins if it differs.';
comment on column settings.eta_address_country is
  'ETA seller.branchAddress.country as an ISO country code. NULL falls back to settings.country_code, which this product already defaults to EG.';
comment on column settings.eta_address_governate is
  'ETA seller.branchAddress.governate (ETA spelling). The governorate name as ETA code list writes it.';
comment on column settings.eta_address_region_city is
  'ETA seller.branchAddress.regionCity: the city or district ETA accepts for this branch.';
comment on column settings.eta_address_street is
  'ETA seller.branchAddress.street: street name only. The building number is its own field and must not be repeated here.';
comment on column settings.eta_address_building_number is
  'ETA seller.branchAddress.buildingNumber: the building number on its own, as a string (ETA accepts 12 and 12A).';
