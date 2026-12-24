import { describe, expect, it } from 'vitest';

import type { SettingsForm } from './settings-patch';
import { hasChanges, labelOnlyFields, settingsPatch, stripFieldLabel } from './settings-patch';

/**
 * The regression these hold: a save used to post every field from a BLANK-seeded form, so a
 * field the GET never returned was written as empty. Since the API began reading an explicit
 * null as "clear this", that stopped being cosmetic and became data loss.
 */
const form = (over: Partial<SettingsForm> = {}): SettingsForm => ({
  pharmacy_name: 'صيدلية النور',
  pharmacy_logo: null,
  license_number: 'PH-114-2024',
  address: 'شارع الجيش، المنصورة',
  phone: '01001234567',
  tax_registration_no: '512-345-678',
  eta_enrolled: true,
  eta_branch_code: '0',
  eta_activity_code: '4620',
  eta_address_country: 'EG',
  eta_address_governate: 'DK',
  eta_address_region_city: 'المنصورة',
  eta_address_street: 'شارع الجيش',
  eta_address_building_number: '14',
  eda_location_code: '6285555000009',
  return_policy: 'المرتجع خلال 14 يومًا',
  thank_you_message: 'شكرًا لزيارتكم',
  paper_size: '80mm',
  show_pharmacist_signature: true,
  show_qr_code: false,
  max_discount_percent: '10',
  ...over,
});

describe('settingsPatch', () => {
  it('sends nothing when nothing changed', () => {
    expect(settingsPatch(form(), form())).toEqual({});
    expect(hasChanges(form(), form())).toBe(false);
  });

  it('sends only the field the person changed', () => {
    const patch = settingsPatch(form({ phone: '01009999999' }), form());
    expect(patch).toEqual({ phone: '01009999999' });
  });

  it('never sends a field the answer did not carry', () => {
    // The state that lost data: the form was seeded from BLANK, so an absent field held ''
    // while the row held a value. Untouched, it must not travel at all.
    const seededFromShortAnswer = form({ eta_address_street: '', thank_you_message: '' });
    const patch = settingsPatch(
      { ...seededFromShortAnswer, address: 'شارع جديد' },
      seededFromShortAnswer,
    );
    expect(patch).toEqual({ address: 'شارع جديد' });
    expect('eta_address_street' in patch).toBe(false);
    expect('thank_you_message' in patch).toBe(false);
  });

  it('sends null when the person empties a field that had a value', () => {
    expect(settingsPatch(form({ license_number: '' }), form())).toEqual({ license_number: null });
  });

  it('does not call it a change when an already-empty field is emptied', () => {
    const empty = form({ license_number: null });
    expect(settingsPatch({ ...empty, license_number: '' }, empty)).toEqual({});
  });

  it('sends the typed value for a field that was empty', () => {
    const empty = form({ return_policy: null });
    expect(settingsPatch({ ...empty, return_policy: 'لا استرجاع' }, empty)).toEqual({
      return_policy: 'لا استرجاع',
    });
  });

  it('never sends null for a column that cannot hold one', () => {
    const patch = settingsPatch(form({ pharmacy_name: '' }), form());
    expect(patch).toEqual({ pharmacy_name: '' });
  });

  it('reads an emptied discount as 0, not as a clear', () => {
    expect(settingsPatch(form({ max_discount_percent: '' }), form())).toEqual({
      max_discount_percent: 0,
    });
  });

  it('treats 10 and 10.0 as the same rate', () => {
    expect(settingsPatch(form({ max_discount_percent: '10.0' }), form())).toEqual({});
  });

  it('sends a changed rate as the text the person typed', () => {
    expect(settingsPatch(form({ max_discount_percent: '12.5' }), form())).toEqual({
      max_discount_percent: '12.5',
    });
  });

  it('sends a ticked box as a boolean, and only when it moved', () => {
    expect(settingsPatch(form({ eta_enrolled: false }), form())).toEqual({ eta_enrolled: false });
  });
});

describe('a field that was saved holding its own label', () => {
  it('strips the label before the value is sent', () => {
    expect(stripFieldLabel('pharmacy_name', 'اسم الصيدلية PharmaOS')).toBe('PharmaOS');
    expect(stripFieldLabel('address', 'العنوان PharmaOS EGP')).toBe('PharmaOS EGP');
    expect(stripFieldLabel('pharmacy_name', 'Pharmacy name PharmaOS')).toBe('PharmaOS');
  });

  it('keeps a name that only shares the labels letters', () => {
    expect(stripFieldLabel('pharmacy_name', 'اسم الصيدليةالحديثة')).toBe('اسم الصيدليةالحديثة');
    expect(stripFieldLabel('pharmacy_name', 'صيدلية النور')).toBe('صيدلية النور');
    expect(stripFieldLabel('pharmacy_name', 'صيدلية النور اسم الصيدلية')).toBe(
      'صيدلية النور اسم الصيدلية',
    );
  });

  it('reports a field holding nothing but its label, so the save can refuse', () => {
    expect(labelOnlyFields(form({ pharmacy_name: 'اسم الصيدلية' }))).toEqual(['pharmacy_name']);
    expect(labelOnlyFields(form({ pharmacy_name: 'اسم الصيدلية PharmaOS' }))).toEqual([]);
    expect(labelOnlyFields(form({ pharmacy_name: 'صيدلية النور' }))).toEqual([]);
  });

  it('sends the cleaned value even when the person changed nothing else', () => {
    expect(
      settingsPatch(
        form({ pharmacy_name: 'اسم الصيدلية PharmaOS' }),
        form({ pharmacy_name: 'اسم الصيدلية PharmaOS' }),
      ),
    ).toEqual({ pharmacy_name: 'PharmaOS' });
  });
});
