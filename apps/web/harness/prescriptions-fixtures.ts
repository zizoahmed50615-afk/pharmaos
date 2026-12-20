/**
 * Fixtures for the prescriptions screen — invented, never his data.
 *
 * The screen is two registers in one page: the prescriptions a pharmacist may still
 * dispense against, and the controlled-substance log an inspector reads. So the fixture
 * has to carry both, and it has to carry the shapes the screen is weakest on: a
 * prescription with no customer, one written months ago that is still «قيد الانتظار»,
 * one line half dispensed and one untouched, and a controlled dispense that was never
 * linked to a prescription (the row the register exists for).
 *
 * `satisfies` is the guard, not decoration: a value the domain does not have fails tsc
 * before it reaches a frame. See the note at the top of fixtures.ts.
 */
import type {
  ControlledLogRow,
  CustomerSummary,
  MedOption,
  PrescriptionDetail,
  PrescriptionSummary,
} from '@/lib/api';

export const prescriptionRows = [
  {
    id: 'p1',
    customer_id: 'c1',
    customer_name: 'أحمد سمير',
    doctor_name: 'د. هالة منصور',
    prescription_date: '2026-12-14',
    status: 'partially_fulfilled',
    remaining_lines: 2,
    created_at: '2026-12-14T09:20:00+02:00',
  },
  {
    id: 'p2',
    customer_id: 'c2',
    customer_name: 'منى عبد الحميد',
    doctor_name: 'د. أحمد شوقي',
    prescription_date: '2026-12-18',
    status: 'pending',
    remaining_lines: 1,
    created_at: '2026-12-18T17:05:00+02:00',
  },
  {
    // Written in September and still open. A prescription does not become safer because
    // nobody closed it, and the screen has no way to say so - the row looks exactly like
    // p2's except for the date it prints.
    id: 'p4',
    customer_id: 'c3',
    customer_name: 'سعاد فتحي',
    doctor_name: 'د. هالة منصور',
    prescription_date: '2026-09-02',
    status: 'pending',
    remaining_lines: 1,
    created_at: '2026-09-02T11:40:00+02:00',
  },
  {
    id: 'p3',
    customer_id: null,
    customer_name: null,
    doctor_name: 'د. سمير فؤاد',
    prescription_date: '2026-12-10',
    status: 'fulfilled',
    remaining_lines: 0,
    created_at: '2026-12-10T13:15:00+02:00',
  },
  {
    id: 'p5',
    customer_id: 'c1',
    customer_name: 'أحمد سمير',
    doctor_name: 'د. منى رشدي',
    prescription_date: '2026-12-19',
    status: 'cancelled',
    remaining_lines: 0,
    created_at: '2026-12-19T10:02:00+02:00',
  },
  {
    id: 'p6',
    customer_id: null,
    customer_name: null,
    doctor_name: 'د. أحمد شوقي',
    prescription_date: '2026-12-19',
    status: 'expired',
    remaining_lines: 0,
    created_at: '2026-12-19T12:30:00+02:00',
  },
] satisfies PrescriptionSummary[];

/**
 * p1 with its three lines, which is the composition the detail has to survive:
 *
 * - i1 is dispensed in full (20 of 20 tablets) - the line that must read as done;
 * - i2 is half dispensed (5 of 20) - the line a repeat visit is about;
 * - i3 is untouched and controlled - the line whose remaining quantity is a legal record.
 *
 * `prescribed_qty` is in the prescribed packaging (strips), while `dispensed` and
 * `remaining` are in the smallest unit (tablets). Both are what the API sends; the screen
 * is the only place that can say which unit each number is in.
 */
export const prescriptionDetail = {
  id: 'p1',
  branch_id: 'b1',
  customer_id: 'c1',
  doctor_name: 'د. هالة منصور',
  doctor_license_no: 'EG-118342',
  prescription_date: '2026-12-14',
  notes: 'بعد الأكل. مراجعة بعد أسبوع لو استمرت الحرارة.',
  status: 'partially_fulfilled',
  created_at: '2026-12-14T09:20:00+02:00',
  items: [
    {
      id: 'i1',
      medication_id: 'm1',
      trade_name: 'Amoxicillin 500mg',
      trade_name_ar: 'أموكسيسيلين ٥٠٠ مجم',
      packaging_id: 'pk1',
      packaging_name_ar: 'شريط ١٠ أقراص',
      smallest_unit_name: 'قرص',
      prescribed_qty: '2',
      prescribed_qty_smallest: '20',
      dispensed_qty_smallest: '20',
      remaining_qty_smallest: '0',
    },
    {
      id: 'i2',
      medication_id: 'm2',
      trade_name: 'Paracetamol 500mg',
      trade_name_ar: 'باراسيتامول ٥٠٠ مجم',
      packaging_id: 'pk2',
      packaging_name_ar: 'علبة ٢٠ قرص',
      smallest_unit_name: 'قرص',
      prescribed_qty: '1',
      prescribed_qty_smallest: '20',
      dispensed_qty_smallest: '5',
      remaining_qty_smallest: '15',
    },
    {
      id: 'i3',
      medication_id: 'm3',
      trade_name: 'Tramadol 50mg',
      trade_name_ar: 'ترامادول ٥٠ مجم',
      packaging_id: 'pk3',
      packaging_name_ar: 'شريط ١٠ كبسولات',
      smallest_unit_name: 'كبسولة',
      prescribed_qty: '1',
      prescribed_qty_smallest: '10',
      dispensed_qty_smallest: '0',
      remaining_qty_smallest: '10',
    },
  ],
} satisfies PrescriptionDetail;

/** The controlled-substance register: seven dispenses, one of them never linked to a prescription. */
export const controlledLogRows = [
  {
    id: 'cl1',
    medication_id: 'm3',
    trade_name: 'Tramadol 50mg',
    trade_name_ar: 'ترامادول ٥٠ مجم',
    batch_id: 'bt1',
    batch_number: 'TR-2026-041',
    invoice_id: 'inv1',
    invoice_number: 'INV-20261219-0007',
    prescription_id: 'p1',
    quantity_dispensed: '10',
    unit_name: 'كبسولة',
    customer_name: 'أحمد سمير',
    prescription_doctor_name: 'د. هالة منصور',
    prescription_date: '2026-12-14',
    dispensed_by: 'u1',
    dispensed_by_name: 'سارة إبراهيم',
    created_at: '2026-12-19T18:42:00+02:00',
  },
  {
    // The row the register exists for: a controlled dispense with no prescription behind it.
    id: 'cl2',
    medication_id: 'm3',
    trade_name: 'Tramadol 50mg',
    trade_name_ar: 'ترامادول ٥٠ مجم',
    batch_id: 'bt1',
    batch_number: 'TR-2026-041',
    invoice_id: 'inv2',
    invoice_number: 'INV-20261219-0008',
    prescription_id: null,
    quantity_dispensed: '4',
    unit_name: 'كبسولة',
    customer_name: null,
    prescription_doctor_name: null,
    prescription_date: null,
    dispensed_by: 'u2',
    dispensed_by_name: 'حسن محمود',
    created_at: '2026-12-19T19:10:00+02:00',
  },
  {
    id: 'cl3',
    medication_id: 'm7',
    trade_name: 'Alprazolam 0.5mg',
    trade_name_ar: 'ألبرازولام ٠٫٥ مجم',
    batch_id: 'bt2',
    batch_number: 'AL-2026-113',
    invoice_id: 'inv3',
    invoice_number: 'INV-20261218-0042',
    prescription_id: 'p2',
    quantity_dispensed: '20',
    unit_name: 'قرص',
    customer_name: 'منى عبد الحميد',
    prescription_doctor_name: 'د. أحمد شوقي',
    prescription_date: '2026-12-18',
    dispensed_by: 'u1',
    dispensed_by_name: 'سارة إبراهيم',
    created_at: '2026-12-18T20:05:00+02:00',
  },
  {
    id: 'cl4',
    medication_id: 'm8',
    trade_name: 'Methylphenidate 10mg',
    trade_name_ar: 'ميثيلفينيديت ١٠ مجم',
    batch_id: 'bt3',
    batch_number: 'MP-2026-007',
    invoice_id: 'inv4',
    invoice_number: 'INV-20261218-0043',
    prescription_id: null,
    quantity_dispensed: '30',
    unit_name: 'قرص',
    customer_name: null,
    prescription_doctor_name: null,
    prescription_date: null,
    dispensed_by: 'u2',
    dispensed_by_name: 'حسن محمود',
    created_at: '2026-12-18T20:31:00+02:00',
  },
  {
    id: 'cl5',
    medication_id: 'm3',
    trade_name: 'Tramadol 50mg',
    trade_name_ar: 'ترامادول ٥٠ مجم',
    batch_id: 'bt1',
    batch_number: 'TR-2026-041',
    invoice_id: 'inv5',
    invoice_number: 'INV-20261217-0019',
    prescription_id: 'p4',
    quantity_dispensed: '10',
    unit_name: 'كبسولة',
    customer_name: 'سعاد فتحي',
    prescription_doctor_name: 'د. هالة منصور',
    prescription_date: '2026-09-02',
    dispensed_by: 'u1',
    dispensed_by_name: 'سارة إبراهيم',
    created_at: '2026-12-17T16:20:00+02:00',
  },
] satisfies ControlledLogRow[];

/** The patient the detail modal resolves a name from. */
export const prescriptionCustomers = [
  {
    id: 'c1',
    name: 'أحمد سمير',
    phone: '01000000000',
    loyalty_points: 24,
    is_active: true,
    has_national_id: true,
    has_insurance_number: false,
  },
  {
    id: 'c2',
    name: 'منى عبد الحميد',
    phone: '01111111111',
    loyalty_points: 3,
    is_active: true,
    has_national_id: false,
    has_insurance_number: true,
  },
] satisfies CustomerSummary[];

/** The catalogue answer the create form's item search reads. */
export const prescriptionMedSearch = [
  { id: 'm1', trade_name: 'Amoxicillin 500mg', trade_name_ar: 'أموكسيسيلين ٥٠٠ مجم' },
  { id: 'm2', trade_name: 'Paracetamol 500mg', trade_name_ar: 'باراسيتامول ٥٠٠ مجم' },
  { id: 'm3', trade_name: 'Tramadol 50mg', trade_name_ar: 'ترامادول ٥٠ مجم' },
] satisfies MedOption[];

/**
 * One medication's packaging, for the item the create form adds. Two sellable levels so the
 * packaging select has a choice, and one that is not sellable so the default-sale rule is
 * exercised rather than assumed.
 */
export const prescriptionMedicationDetail = {
  id: 'm2',
  trade_name: 'Paracetamol 500mg',
  trade_name_ar: 'باراسيتامول ٥٠٠ مجم',
  scientific_name: 'Paracetamol',
  manufacturer: 'مصر للادوية',
  drug_class: 'analgesic',
  route: 'oral',
  requires_prescription: false,
  controlled_substance: false,
  storage_conditions: null,
  eda_registration_no: 'EG-1234',
  gtin: null,
  is_active: true,
  packaging: [
    {
      id: 'pk2',
      level: 1,
      unit_id: 'un1',
      name_ar: 'علبة ٢٠ قرص',
      qty_in_parent: null,
      selling_price: '25.00',
      is_sellable: true,
      is_default_sale: true,
    },
    {
      id: 'pk2b',
      level: 0,
      unit_id: 'un2',
      name_ar: 'قرص',
      qty_in_parent: '20',
      selling_price: '1.50',
      is_sellable: true,
      is_default_sale: false,
    },
  ],
  barcodes: [],
};
