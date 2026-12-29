/**
 * Fixtures for the pos surfaces, split out of `harness/fixtures.ts` on 2026-12-19.
 *
 * THE `satisfies` ON AN ENTRY IS THE GUARD, NOT DECORATION. Three times in one night a fixture
 * invented a value the domain does not have - payment_method 'bank' where the domain has
 * 'bank_transfer', readiness status 'ok' where ReadinessStatus is 'verified' | 'pending' | 'failed' |
 * 'warning' - and each time the screen rendered the raw i18n key and the frame looked like a product
 * defect until the type was read. A `satisfies <ApiType>` makes tsc reject those before a capture
 * exists. Entries are converted as they are touched; the ones without it are still unchecked, and that
 * is the remaining work in this file rather than a claim that it is done.
 *
 * THE SPLIT'S RULE: this file holds this family's routes and nothing else. A route another page also
 * reads belongs in the family that owns its shape, and `fixtures.ts` is the import list - the same
 * shape as `harness/states/<page>.mjs`. A key that lands in two files silently wins in the spread, so
 * `check:fixtures-queue` counts the sum against the total.
 */
import type { EreceiptReadiness, PosSearchItem } from '@/lib/api';

export const posFixtures: Record<string, unknown> = {
  '/api/v1/pos/invoices/inv-exc-1/receipt': {
    success: true,
    data: {
      invoice_id: 'inv-exc-1',
      invoice_number: 'INV-20260713-0001',
      payments: [{ method: 'cash', amount: '123.50' }],
    },
  },
  '/api/v1/pos/ereceipt-readiness': {
    success: true,
    data: {
      enrolled: true,
      ready: false,
      missing: [
        'seller block, branch صيدلية النور: eta_branch_code (seller.branchCode)',
        'seller block, branch صيدلية النور: eta_activity_code (seller.activityCode)',
        'seller block, branch صيدلية النور: eta_address_governate (seller.branchAddress.governate)',
        'seller block, branch صيدلية النور: eta_address_region_city (seller.branchAddress.regionCity)',
        'seller block, branch صيدلية النور: eta_address_street (seller.branchAddress.street)',
        'seller block, branch صيدلية النور: eta_address_building_number (seller.branchAddress.buildingNumber)',
      ],
    } satisfies EreceiptReadiness,
  },
  '/api/v1/medications': {
    success: true,
    data: [
      {
        id: 'm1',
        selling_packaging_id: null,
        shelf_location: null,
        // on_hand, price and barcode are what GET /medications now returns
        // for a branch (verified in tests/test_catalog_list_overlay.py).
        requires_serial: false,
        on_hand: '12',
        selling_price: '35.00',
        primary_barcode: '6221034100112',
        trade_name: 'Amoxicillin 500',
        trade_name_ar: 'أموكسيسيلين 500 مجم',
        scientific_name: 'Amoxicillin',
        manufacturer: 'مصر للمستحضرات الطبية',
        dosage_form: 'كبسولات',
        strength: '500mg',
        route: 'oral',
        drug_class: 'Penicillin',
        gtin: '06221034100112',
        eda_registration_no: 'EG-1024-2019',
        storage_conditions: 'Store below 25°C',
        provenance: 'imported',
        is_medicine: true,
        is_active: true,
        requires_prescription: true,
        controlled_substance: false,
        received: true,
        never_received: false,
      },
      {
        id: 'm2',
        selling_packaging_id: null,
        shelf_location: null,
        // on_hand, price and barcode are what GET /medications now returns
        // for a branch (verified in tests/test_catalog_list_overlay.py).
        requires_serial: false,
        on_hand: '5',
        selling_price: '98.50',
        primary_barcode: '6221034100228',
        trade_name: 'Augmentin 1 g',
        trade_name_ar: 'أوجمنتين 1 جم',
        scientific_name: 'Amoxicillin + Clavulanic acid',
        manufacturer: 'جلاكسو سميث كلاين',
        dosage_form: 'أقراص',
        strength: '1g',
        route: 'oral',
        drug_class: 'Penicillin',
        gtin: '06221034100228',
        eda_registration_no: 'EG-2210-2020',
        storage_conditions: 'Store below 25°C',
        provenance: 'imported',
        is_medicine: true,
        is_active: true,
        requires_prescription: true,
        controlled_substance: false,
        received: true,
        never_received: false,
      },
      {
        // S4 heavy: a real pack name of 79 characters, the length that made a row
        // 168px tall at 390 before the clipping policy changed. A state matrix that
        // has no long name cannot test the cut.
        id: 'm4',
        selling_packaging_id: null,
        shelf_location: null,
        requires_serial: false,
        on_hand: '9',
        selling_price: '184.00',
        primary_barcode: '6221034100441',
        trade_name: 'Ventolin inhaler 100 mcg',
        trade_name_ar:
          'فنتولين بخاخ 100 ميكروجرام للاستنشاق عن طريق الفم مع غطاء واقٍ للاستخدام اليومي',
        scientific_name: 'Salbutamol',
        manufacturer: 'جلاكسو سميث كلاين',
        dosage_form: 'بخاخ',
        strength: '100mcg',
        route: 'inhalation',
        drug_class: 'Bronchodilator',
        gtin: '06221034100441',
        eda_registration_no: 'EG-2210-2024',
        storage_conditions: 'Store below 25°C',
        provenance: 'imported',
        is_medicine: true,
        is_active: true,
        requires_prescription: true,
        controlled_substance: false,
        received: true,
        never_received: false,
      },
      {
        id: 'm3',
        selling_packaging_id: null,
        shelf_location: null,
        // on_hand, price and barcode are what GET /medications now returns
        // for a branch (verified in tests/test_catalog_list_overlay.py).
        requires_serial: false,
        on_hand: '0',
        selling_price: '12.75',
        primary_barcode: '6221034100334',
        trade_name: 'Paracetamol 500',
        trade_name_ar: 'باراسيتامول 500 مجم',
        scientific_name: 'Paracetamol',
        manufacturer: 'الإسكندرية للصناعات الدوائية',
        dosage_form: 'أقراص',
        strength: '500mg',
        route: 'oral',
        drug_class: 'Analgesic',
        gtin: null,
        eda_registration_no: null,
        storage_conditions: null,
        provenance: 'imported',
        is_medicine: true,
        is_active: true,
        requires_prescription: false,
        controlled_substance: false,
        received: true,
        never_received: false,
      },
      {
        id: 'm4',
        selling_packaging_id: null,
        shelf_location: null,
        // on_hand, price and barcode are what GET /medications now returns
        // for a branch (verified in tests/test_catalog_list_overlay.py).
        requires_serial: false,
        on_hand: '7',
        selling_price: '24.00',
        primary_barcode: '6221034100440',
        trade_name: 'Congestal',
        trade_name_ar: 'كونجستال',
        scientific_name: 'Paracetamol + Pseudoephedrine',
        manufacturer: 'نوفارتس',
        dosage_form: 'أقراص',
        strength: '500mg',
        route: 'oral',
        drug_class: 'Analgesic',
        gtin: null,
        eda_registration_no: null,
        storage_conditions: null,
        provenance: 'imported',
        is_medicine: true,
        is_active: true,
        requires_prescription: false,
        controlled_substance: false,
        received: true,
        never_received: false,
      },
      {
        id: 'm5',
        selling_packaging_id: null,
        shelf_location: null,
        // on_hand, price and barcode are what GET /medications now returns
        // for a branch (verified in tests/test_catalog_list_overlay.py).
        requires_serial: false,
        on_hand: '3',
        selling_price: '45.50',
        primary_barcode: '6221034100556',
        trade_name: 'Tramadol 50',
        trade_name_ar: 'ترامادول 50 مجم',
        scientific_name: 'Tramadol',
        manufacturer: 'مينا فارم',
        dosage_form: 'كبسولات',
        strength: '50mg',
        route: 'oral',
        drug_class: 'Analgesic',
        gtin: null,
        eda_registration_no: null,
        storage_conditions: null,
        provenance: 'imported',
        is_medicine: true,
        is_active: true,
        requires_prescription: true,
        controlled_substance: true,
        received: true,
        never_received: false,
      },
      {
        id: 'm6',
        selling_packaging_id: null,
        shelf_location: null,
        // on_hand, price and barcode are what GET /medications now returns
        // for a branch (verified in tests/test_catalog_list_overlay.py).
        requires_serial: false,
        on_hand: '18',
        selling_price: '62.00',
        primary_barcode: '6221034100662',
        trade_name: 'Vitamin D 5000',
        trade_name_ar: 'فيتامين د 5000 وحدة',
        scientific_name: 'Cholecalciferol',
        manufacturer: 'أمون للصناعات الدوائية',
        dosage_form: 'كبسولات',
        strength: '5000IU',
        route: 'oral',
        drug_class: 'Analgesic',
        gtin: null,
        eda_registration_no: null,
        storage_conditions: null,
        provenance: 'imported',
        is_medicine: true,
        is_active: true,
        requires_prescription: false,
        controlled_substance: false,
        received: true,
        never_received: false,
      },
      {
        id: 'm7',
        selling_packaging_id: null,
        shelf_location: null,
        // on_hand, price and barcode are what GET /medications now returns
        // for a branch (verified in tests/test_catalog_list_overlay.py).
        requires_serial: false,
        on_hand: '26',
        selling_price: '18.25',
        primary_barcode: '6221034100778',
        trade_name: 'Metformin 850',
        trade_name_ar: 'ميتفورمين 850 مجم',
        scientific_name: 'Metformin',
        manufacturer: 'ممفيس للصناعات الدوائية',
        dosage_form: 'أقراص',
        strength: '850mg',
        route: 'oral',
        drug_class: 'Analgesic',
        gtin: null,
        eda_registration_no: null,
        storage_conditions: null,
        provenance: 'imported',
        is_medicine: true,
        is_active: true,
        requires_prescription: true,
        controlled_substance: false,
        received: true,
        never_received: false,
      },
      {
        id: 'm8',
        selling_packaging_id: null,
        shelf_location: null,
        // on_hand, price and barcode are what GET /medications now returns
        // for a branch (verified in tests/test_catalog_list_overlay.py).
        requires_serial: false,
        on_hand: '2',
        selling_price: '185.00',
        primary_barcode: '6221034100884',
        trade_name: 'Insulin Lantus',
        trade_name_ar: 'إنسولين لانتوس',
        scientific_name: 'Insulin glargine',
        manufacturer: 'سانوفي',
        dosage_form: 'أقلام',
        strength: '100IU/ml',
        route: 'oral',
        drug_class: 'Analgesic',
        gtin: null,
        eda_registration_no: null,
        storage_conditions: null,
        provenance: 'imported',
        is_medicine: true,
        is_active: true,
        requires_prescription: true,
        controlled_substance: false,
        received: true,
        never_received: false,
      },
    ],
  },
  // The inventory list. Values are the shapes the API returns (InventoryRow), not the
  // shapes a column would like: quantities and prices are strings, and a row with no
  // shelf slot carries null rather than an empty string, because the page distinguishes
  // the two.
  '/api/v1/pos/search': {
    success: true,
    data: [
      {
        medication_id: 'm1',
        trade_name: 'أموكسيسيلين 500',
        trade_name_ar: 'أموكسيسيلين 500',
        scientific_name: 'Amoxicillin',
        strength: '500mg',
        price: '35.00',
        cached_quantity: '12',
        available_quantity: '12',
        shelf_location: 'A1',
        match: 'exact',
      },
      {
        medication_id: 'm2',
        trade_name: 'أوجمنتين 1 جم',
        trade_name_ar: 'أوجمنتين 1 جم',
        scientific_name: 'Amoxicillin + Clavulanic acid',
        strength: '1g',
        price: '98.50',
        cached_quantity: '0',
        available_quantity: '0',
        shelf_location: 'B4',
        match: 'substring',
      },
      // The row the catalogue cannot describe: no strength and no INN on file. It
      // is here on purpose, because the empty case is the one that fails silently -
      // a row that shows nothing must be visibly a row with nothing to say, not a
      // row whose field never arrived.
      {
        medication_id: 'm3',
        trade_name: 'كونكور 5 مجم',
        trade_name_ar: 'كونكور 5 مجم',
        scientific_name: null,
        strength: null,
        price: '42.00',
        cached_quantity: '0',
        available_quantity: '0',
        shelf_location: null,
        match: 'fuzzy',
      },
      // THE LINE THE LEDGER CAN SAY SOMETHING SPECIFIC ABOUT. The shelf holds twelve packs
      // and none of them may be sold, which is the case the row's sentence exists for. Without
      // a result here no capture could ever show that sentence, and a fixture that cannot
      // reach a state proves nothing about it.
      {
        medication_id: 'm4',
        trade_name: 'زيثروماكس 500',
        trade_name_ar: 'زيثروماكس 500',
        scientific_name: 'Azithromycin',
        strength: '500mg',
        price: '120.00',
        cached_quantity: '12',
        available_quantity: '0',
        shelf_location: 'C2',
        match: 'substring',
      },
      // A SECOND reason, so one frame can show that the row's sentence follows the reason
      // rather than repeating one hardcoded line. Two reasons, two actions.
      {
        medication_id: 'm5',
        trade_name: 'فلاجيل 500',
        trade_name_ar: 'فلاجيل 500',
        scientific_name: 'Metronidazole',
        strength: '500mg',
        price: '60.00',
        cached_quantity: '9',
        available_quantity: '0',
        shelf_location: 'D1',
        match: 'substring',
      },
    ],
  } satisfies { success: true; data: PosSearchItem[] },
  // Alternatives for the out-of-stock line. The shape is the route's own
  // (source, basis, items, counts, note), invented rows, so a capture shows the
  // sheet with real content rather than an empty state.
  // The detail the sale screen reads before it adds a line. Without it the click
  // on a search result throws on `detail.packaging` and the cart stays empty -
  // which is what the first attempt at this capture showed.
  // Branch stock for the lines on the sale. The screen merges this into its own
  // stock map, and the map is what decides whether a line is short: without the
  // fixture the merge is handed null and the page has no stock at all.
  // `counted` and `unusable` are SIBLINGS of `data`, exactly as the endpoint sends them -
  // not records, not a richer shape than the API. m1 is counted and sellable, m2 is counted
  // with stock on the shelf that cannot be sold (the expired batch named), and m3 has never
  // been counted, so its zero is an assumption and not a finding.
  // Three states, and `counted` twice: once with the date a stocktake took the figure and once
  // with null, which is the ordinary case - a figure derived from receipts and sales. A fixture
  // that showed only one of the two would leave the screen unchecked in the other, and the date
  // carries the API's own format, offset included, so no captured page is shown a shape the
  // server does not send.
  '/api/v1/pos/stock': {
    success: true,
    data: {
      m1: { state: 'counted', quantity: '12', counted_at: '2026-12-01T09:30:00+00:00' },
      m2: { state: 'counted', quantity: '7', counted_at: null },
      m3: { state: 'never_counted' },
      m4: {
        state: 'unsellable',
        quantity: '0',
        counted_at: null,
        unusable: { reason: 'expired', batch_number: 'EXP-2291', expiry_date: '2026-11-09' },
      },
      m5: {
        state: 'unsellable',
        quantity: '0',
        counted_at: null,
        unusable: { reason: 'quarantined', batch_number: 'QTN-4471', expiry_date: '2027-04-30' },
      },
      // THE TWO IDS THE PAGE ACTUALLY RENDERS. Since the search override (returns-fixtures.ts:459)
      // answers /api/v1/pos/search with m-augmentin and m-para, every rendered POS line carried an id
      // this map did not speak - so computeStockIssues took its `entry === undefined` branch and the
      // line was "unknown", which is not "insufficient" and offers no alternatives control. Two
      // vocabularies in one fixture made a state look unreachable when it was only mis-keyed.
      // m-augmentin is counted and sellable: the exchange lane prices it as a replacement, so a short
      // figure here would move that lane's frames. m-para is counted at zero, and that is the
      // insufficient line the alternatives row drives.
      'm-augmentin': { state: 'counted', quantity: '12', counted_at: '2026-12-01T09:30:00+00:00' },
      'm-para': { state: 'counted', quantity: '0', counted_at: '2026-12-01T09:30:00+00:00' },
    },
  },
  // The stored count beside the sellable one (20261218000100): m2 is SHORT on the shelf
  // (sellable 0) and the ledger has already gone negative on it, which is the state the
  // POS has to say out loud instead of letting "available: 0" stand for the count.
  '/api/v1/pos/stock-ledger': {
    success: true,
    data: [
      { medication_id: 'm1', on_hand: '12' },
      { medication_id: 'm2', on_hand: '-1' },
      { medication_id: 'm3', on_hand: '0' },
      // The stored counts for the ids the page renders, so the ledger and the map speak the same two
      // ids the search answers with. m-para is the shelf that is short: sellable 0, and the count says
      // so too, which is the case the row's sentence exists for.
      { medication_id: 'm-augmentin', on_hand: '12' },
      { medication_id: 'm-para', on_hand: '0' },
    ],
  },
  '/api/v1/medications/m2': {
    success: true,
    data: {
      id: 'm2',
      trade_name: 'Augmentin 1g',
      trade_name_ar: 'أوجمنتين 1 جم',
      scientific_name: 'Amoxicillin + Clavulanic acid',
      manufacturer: 'GSK',
      drug_class: null,
      route: 'فموي',
      requires_prescription: true,
      controlled_substance: false,
      storage_conditions: null,
      eda_registration_no: null,
      gtin: null,
      is_active: true,
      packaging: [
        {
          id: 'p2',
          level: 1,
          unit_id: 'u-box',
          name_ar: 'علبة',
          qty_in_parent: null,
          is_sellable: true,
          selling_price: '98.50',
          is_default_sale: true,
          price_source: 'manual',
        },
      ],
      barcodes: [],
    },
  },
  '/api/v1/medications/m1': {
    success: true,
    data: {
      id: 'm1',
      trade_name: 'Panadol 500mg',
      trade_name_ar: 'بانادول 500 مجم',
      scientific_name: 'Amoxicillin',
      manufacturer: 'GSK',
      drug_class: null,
      route: 'فموي',
      requires_prescription: false,
      controlled_substance: false,
      storage_conditions: null,
      eda_registration_no: null,
      gtin: null,
      is_active: true,
      packaging: [
        {
          id: 'p-m1',
          level: 1,
          unit_id: 'u-box',
          name_ar: 'علبة',
          qty_in_parent: null,
          is_sellable: true,
          selling_price: '12.50',
          is_default_sale: true,
          price_source: 'manual',
        },
      ],
      barcodes: [],
    },
  },
  '/api/v1/medications/m3': {
    success: true,
    data: {
      id: 'm3',
      trade_name: 'Concor 5mg',
      trade_name_ar: 'كونكور 5 مجم',
      scientific_name: 'Amoxicillin',
      manufacturer: 'GSK',
      drug_class: null,
      route: 'فموي',
      requires_prescription: false,
      controlled_substance: false,
      storage_conditions: null,
      eda_registration_no: null,
      gtin: null,
      is_active: true,
      packaging: [
        {
          id: 'p-m3',
          level: 1,
          unit_id: 'u-box',
          name_ar: 'علبة',
          qty_in_parent: null,
          is_sellable: true,
          selling_price: '85.75',
          is_default_sale: true,
          price_source: 'manual',
        },
      ],
      barcodes: [],
    },
  },
  // The unsellable line's own detail: the row the cashier adds from. It exists so the
  // cart can hold a line whose shelf is full of packs none of which may be sold - the case
  // the row's sentence is for - and so a capture can reach it.
  '/api/v1/medications/m4': {
    success: true,
    data: {
      id: 'm4',
      trade_name: 'Zithromax 500mg',
      trade_name_ar: 'زيثروماكس 500 مجم',
      scientific_name: 'Azithromycin',
      manufacturer: 'Pfizer',
      drug_class: null,
      route: 'فموي',
      requires_prescription: true,
      controlled_substance: false,
      storage_conditions: null,
      eda_registration_no: null,
      gtin: null,
      is_active: true,
      packaging: [
        {
          id: 'p-m4',
          level: 1,
          unit_id: 'u-box',
          name_ar: 'علبة',
          qty_in_parent: null,
          is_sellable: true,
          selling_price: '120.00',
          is_default_sale: true,
          price_source: 'manual',
        },
      ],
      barcodes: [],
    },
  },
  '/api/v1/medications/m5': {
    success: true,
    data: {
      id: 'm5',
      trade_name: 'Flagyl 500mg',
      trade_name_ar: 'فلاجيل 500 مجم',
      scientific_name: 'Metronidazole',
      manufacturer: 'Sanofi',
      drug_class: null,
      route: 'فموي',
      requires_prescription: true,
      controlled_substance: false,
      storage_conditions: null,
      eda_registration_no: null,
      gtin: null,
      is_active: true,
      packaging: [
        {
          id: 'p-m5',
          level: 1,
          unit_id: 'u-box',
          name_ar: 'علبة',
          qty_in_parent: null,
          is_sellable: true,
          selling_price: '60.00',
          is_default_sale: true,
          price_source: 'manual',
        },
      ],
      barcodes: [],
    },
  },
  // THE HEAVY CART'S FIRST ROW IS m1, AND ONLY m2 HAD AN ANSWER. The alternatives sheet opened on
  // m1, asked a question the harness could not answer, and sat in a pending state that rendered as
  // 560px of empty white - which a seat read, correctly, as a sheet that names four alternatives and
  // lists none. A fixture that exists for one medication and not the one the pack clicks is a frame
  // that cannot show the state it is named after.
  '/api/v1/catalog/medications/m1/alternatives': {
    success: true,
    data: {
      source: {
        medication_id: 'm1',
        name: 'باراسيتامول 500 مجم 20 قرص',
        trade_name: 'Paracetamol 500mg',
        scientific_name: 'Paracetamol',
        strength: '500mg',
        dosage_form: 'أقراص',
        route: 'فموي',
      },
      // THE SUBSTANCE IS NOT LINKED FOR THIS ITEM, AND THE ANSWER SAYS SO. The fixture used to answer
      // 'scientific_name' with paracetamol packs, which is a lie the sheet then drew as a
      // substitution - and a seat read it as one. The items stay in the answer on purpose: the
      // screen must ignore them when the basis is 'none', and a frame that shows an empty sheet
      // with these items in the payload is the proof that it does.
      basis: 'none',
      items: [
        {
          medication_id: 'm2',
          name: 'باراسيتامول 500 مجم 20 قرص',
          trade_name: 'Paracetamol 500mg',
          scientific_name: 'Paracetamol',
          strength: '500mg',
          dosage_form: 'أقراص',
          route: 'فموي',
          manufacturer: 'EIPICO',
          on_hand: '48',
          selling_price: '12.50',
          match: 'same_strength',
          requires_warning: false,
          warning: null,
          strength_distance: 0,
        },
        {
          medication_id: 'm3',
          name: 'باراسيتامول 250 مجم 20 قرص',
          trade_name: 'Paracetamol 250mg',
          scientific_name: 'Paracetamol',
          strength: '250mg',
          dosage_form: 'أقراص',
          route: 'فموي',
          manufacturer: 'Nile',
          on_hand: '30',
          selling_price: '9.00',
          match: 'strength_differs',
          requires_warning: true,
          warning:
            'تحذير: القوة مختلفة — البديل 250 مجم والصنف المطلوب 500 مجم. ليست بديلاً مباشراً.',
          strength_distance: 0.5,
        },
        {
          medication_id: 'm4',
          name: 'باراسيتامول 1 جم 10 أقراص',
          trade_name: 'Paracetamol 1g',
          scientific_name: 'Paracetamol',
          strength: '1g',
          dosage_form: 'أقراص',
          route: 'فموي',
          manufacturer: 'GSK',
          on_hand: '12',
          selling_price: '22.00',
          match: 'strength_differs',
          requires_warning: true,
          warning: 'تحذير: القوة مختلفة — البديل 1 جم والصنف المطلوب 500 مجم. ليست بديلاً مباشراً.',
          strength_distance: 1,
        },
      ],
    },
  },
  '/api/v1/catalog/medications/m2/alternatives': {
    success: true,
    data: {
      source: {
        medication_id: 'm2',
        name: 'أوجمنتين 1 جم',
        trade_name: 'Augmentin 1g',
        scientific_name: 'Amoxicillin + Clavulanic acid',
        strength: '1g',
        dosage_form: 'أقراص',
        route: 'فموي',
      },
      basis: 'scientific_name',
      items: [
        {
          medication_id: 'm3',
          name: 'أوجمنتين 625 مجم',
          trade_name: 'Augmentin 625mg',
          scientific_name: 'Amoxicillin + Clavulanic acid',
          strength: '625mg',
          dosage_form: 'أقراص',
          route: 'فموي',
          manufacturer: 'GSK',
          on_hand: '24',
          selling_price: '76.50',
          match: 'strength_differs',
          requires_warning: true,
          warning: 'تحذير: القوة مختلفة — البديل 625mg والصنف المطلوب 1g. ليست بديلاً مباشراً.',
          strength_distance: 0.375,
        },
        {
          medication_id: 'm4',
          name: 'أموكسيسيلين 500',
          trade_name: 'Amoxicillin 500',
          scientific_name: 'Amoxicillin + Clavulanic acid',
          strength: '500mg',
          dosage_form: 'كبسولات',
          route: 'فموي',
          manufacturer: 'EIPICO',
          on_hand: '0',
          selling_price: '35.00',
          match: 'strength_differs',
          requires_warning: true,
          warning: 'تحذير: القوة مختلفة — البديل 500mg والصنف المطلوب 1g. ليست بديلاً مباشراً.',
          strength_distance: 0.5,
        },
      ],
      counts: {
        same_strength_and_form: 0,
        form_differs: 0,
        strength_unknown: 0,
        strength_differs: 2,
      },
      note: 'البدائل اقتراح، والقرار النهائي للصيدلي بعد مراجعة الجرعة والعلبة.',
    },
  },

  // ---- Purchases: supplier orders, the last of wave 1's five money routes ------------------
  //
  // Orders against the two suppliers already above (s1, s2), so the list shows more than one status.
  // Every order's total is its subtotal plus its tax, and the orders sum to 21,657.50 -
  // purchases-fixture.test.ts holds both facts, because a purchase total is a number the pharmacy
  // commits money to. The sum was 6,957.50 when the fixture carried two orders; it grew with the
  // rows and the pin in that test moved with it.
};
