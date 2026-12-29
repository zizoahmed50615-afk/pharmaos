/**
 * Error-code registry (CLAUDE.md: packages/shared/errors.ts).
 * Append-only — codes are added, never modified.
 *
 * The API returns these stable codes; the UI translates them per locale
 * (t(`errors.${code}`)). Kept identical to apps/api/.../errors.py.
 */

export const ERROR_CODES = {
  STOCK_INSUFFICIENT: 'E-STK-001', // المخزون غير كافٍ
  BATCH_EXPIRED: 'E-STK-002', // الدفعة منتهية/محجورة
  STOCKTAKE_INVALID_STATE: 'E-STK-003', // حالة جلسة جرد لا تسمح بالعملية
  STOCKTAKE_APPROVAL_RACE: 'E-STK-004', // تعارض تزامن أثناء الاعتماد — أعد المحاولة
  SHORTAGE_DUPLICATE: 'E-SRT-001', // الصنف مفتوح بالفعل في النواقص لنفس النوع
  SHORTAGE_INVALID_STATE: 'E-SRT-002', // حالة صنف نواقص لا تسمح بالعملية
  // المرتجع يُردّ من حيث جاء المال: فاتورة كارت مردودة نقداً تُخرج نقداً من درج لم يملأه ذلك البيع
  RETURN_TENDER_MISMATCH: 'E-RET-001',
  VALIDATION_FAILED: 'E-VAL-001',
  // نص يحتوي محارف تحكم لا يمكن طباعتها
  UNPRINTABLE_TEXT: 'E-VAL-002',
  UNAUTHORIZED: 'E-AUTH-001',
  PERMISSION_DENIED: 'E-AUTH-002',
  ACCOUNT_LOCKED: 'E-AUTH-003', // قفل بعد محاولات فاشلة متكررة
  CSRF_FAILED: 'E-AUTH-004',
  RATE_LIMITED: 'E-AUTH-005',
  // حساب بلا فرع مُسنَد: ليس منعاً، بل إسناد ناقص
  NO_BRANCH_ASSIGNED: 'E-AUTH-006',
  SUBJECT_NOT_FOUND: 'E-PRV-001',
  SUBJECT_ALREADY_ERASED: 'E-PRV-002',
  CONSENT_ALREADY_RECORDED: 'E-PRV-003',
  CONSENT_NOT_FOUND: 'E-PRV-004',
  NOTICE_VERSION_UNKNOWN: 'E-PRV-005',
  DEVICE_DISK_UNENCRYPTED: 'E-PRV-006', // القرص غير مشفّر: البيع متوقف والقراءة والتصدير يعملان
  ERASURE_NEEDS_CROSS_BRANCH_AUTHORITY: 'E-PRV-007', // محو عميل يشترك بين فروع يحتاج صلاحية المالك
  USERNAME_TAKEN: 'E-USR-001',
  BARCODE_TAKEN: 'E-CAT-001',
  TRADE_NAME_TAKEN: 'E-CAT-002',
  // WAVE 3 / slice 1 — identity/packaging/price separation + catalog pipeline
  GTIN_INVALID: 'E-CAT-003',
  CATALOG_BATCH_STAGE: 'E-CAT-004',
  CATALOG_IDENTITY_MISMATCH: 'E-CAT-005',
  CATALOG_PRICE_MANAGED: 'E-CAT-006',
  CATALOG_BATCH_TRANSITION: 'E-CAT-007',
  CATALOG_BATCH_DUPLICATE_SOURCE: 'E-CAT-008',
  CATALOG_FACT_NOT_REVIEWABLE: 'E-CAT-009',
  CATALOG_BATCH_ROLLBACK_CONFLICT: 'E-CAT-010',
  // WAVE 3 / slice 3 — مسار مراجعة الصفوف المحجوزة في الكاتلوج
  CATALOG_QUARANTINE_DECIDED: 'E-CAT-011',
  CATALOG_QUARANTINE_STILL_HELD: 'E-CAT-012',
  CATALOG_QUARANTINE_ALREADY_IN_CATALOG: 'E-CAT-013',
  CATALOG_QUARANTINE_NO_MATCH: 'E-CAT-014',
  CATALOG_IMPORT_BUSY: 'E-CAT-015', // استيراد كتالوج آخر قيد التشغيل على هذا الجهاز
  CATALOG_IMPORT_RETRY_NOT_ALLOWED: 'E-CAT-016', // لا يمكن إعادة هذه المحاولة
  CATALOG_IMPORT_INTERRUPTED: 'E-CAT-017', // توقف الاستيراد قبل أن يكتمل
  CATALOG_IMPORT_FAILED: 'E-CAT-018', // فشل استيراد الكتالوج
  // THE PRICE THAT SELLS BELOW COST. It was added to errors.py and not here, so the desktop and
  // the web could not name it and fell back to the general sentence - which is the drift this
  // mirror exists to forbid. A code without a word is a code nobody can explain.
  PRICE_BELOW_COST: 'E-CAT-019', // سعر أقل من التكلفة
  ERECEIPT_REJECTED: 'E-ETA-001',
  TT_REPORT_FAILED: 'E-TT-001',
  PACK_SERIAL_DUPLICATE: 'E-TT-002', // تسلسل عبوة مكرر (منتج غير ممتثل — قرار 804)
  PACK_SERIAL_MISMATCH: 'E-TT-003', // تسلسل ممسوح ليس من دفعة مصروفة في هذا البيع
  SYNC_CONFLICT: 'E-SYN-001',
  // A SALE'S TOTAL MOVED between the quote and the pay press. Split out of E-SYN-001 because the
  // till answers E-SYN-001 with «أعد إتمام البيع» and a retry with the new total is the one thing
  // that must not happen to a figure the customer has already been told.
  PRICE_CHANGED: 'E-PRC-001', // الإجمالي اتغير بعد ما السلة اتحسبت — راجع السعر مع العميل
  // سعر بتاريخ مستقبلي يتغيّر الآن: هذا المنتج يسعّر الآن ولا يدعم جدولة الأسعار
  PRICE_EFFECTIVE_IN_FUTURE: 'E-PRC-002',
  PRINTER_NOT_CONFIGURED: 'E-PRN-001', // لا توجد طابعة مهيأة على الجهاز
  PRINTER_UNREACHABLE: 'E-PRN-002', // تعذر الوصول لطابعة الإيصالات
  PAPER_NOT_THERMAL: 'E-PRN-003', // مقاس الورق ليس 80mm حرارياً
  SESSION_ALREADY_OPEN: 'E-CSH-001', // لدى الكاشير جلسة مفتوحة بالفعل
  SESSION_NOT_OPEN: 'E-CSH-002', // الجلسة ليست مفتوحة
  CASH_MOVEMENT_EXCEEDS_DRAWER: 'E-CSH-003', // الدرج لا يحوي هذا المبلغ
  CASH_MOVEMENT_REASON_INVALID: 'E-CSH-004', // السبب لا يناسب حركة النقد
  // 17 Dec: a sale belongs to a drawer and to a person. The till clears this one
  // itself, in one step, from the sale screen.
  SESSION_REQUIRED_FOR_SALE: 'E-CSH-005', // لا توجد وردية مفتوحة، فلا يمكن تسجيل البيع
  SESSION_AMBIGUOUS_FOR_SALE: 'E-CSH-006', // أكثر من وردية مفتوحة ولا يمكن تحديد الدرج
  CLOSE_DISCREPANCY_REASON_REQUIRED: 'E-CSH-007', // فرق الدرج يحتاج سببًا مكتوبًا قبل الإقفال
  // دفع المورد نقدًا يخرج من الدرج، فلا بد من وردية مفتوحة
  SUPPLIER_PAYMENT_NEEDS_A_DRAWER: 'E-CSH-008',
  // بند خطة الشراء اتُّخذ فيه قرار بالفعل، والقرار لا يُستبدل
  PLAN_LINE_ALREADY_DECIDED: 'E-PLN-001',
  // المصروف عُكس بالفعل، والعكس مسجَّل في الدفتر — صحّح المصروف المصحَّح بدلًا منه
  EXPENSE_ALREADY_REVERSED: 'E-EXP-001',
  EXCHANGE_NOT_ALLOWED: 'E-EXC-001', // الفاتورة لم تُسدد على الكاشير — استخدم مرتجعًا وبيعًا جديدًا
  EXCHANGE_EMPTY: 'E-EXC-002', // الاستبدال يحتاج أصنافًا مرتجعة وأصنافًا بديلة
  EXCHANGE_DIFFERENCE_UNSETTLED: 'E-EXC-003', // فرق الاستبدال يجب تسويته
  PARKED_SALE_NOT_OPEN: 'E-PRK-001', // البيع المعلّق لم يعد مفتوحًا
  PARKED_SALE_EMPTY: 'E-PRK-002', // التعليق يحتاج سطرًا واحدًا على الأقل
  PRESCRIPTION_REQUIRED: 'E-RX-001', // الدواء يتطلب وصفة ولم تُربط
  PRESCRIPTION_EXCEEDED: 'E-RX-002', // الكمية تتجاوز المتبقي من الوصفة
  PRESCRIPTION_INVALID: 'E-RX-003', // بند الوصفة غير مطابق لهذا الصنف
  CONTROLLED_DISPENSE_REQUIRES_PHARMACIST: 'E-RX-004', // المواد المراقبة تُصرف بصيدلاني فقط
  NOT_FOUND: 'E-GEN-001', // مسار/مورد غير موجود (404/405) — مغلف موحد حتى هنا
  BACKUP_KEY_EXPORT_REQUIRED: 'E-SET-001', // يجب حفظ مفتاح النسخ خارج الجهاز قبل إنهاء الإعداد
  SETUP_NOT_READY: 'E-SET-002', // الإعداد لم يكتمل بعد — أكمل الخطوات المفتوحة أولاً
  BACKUP_FAILED: 'E-BKP-001',
  BACKUP_BUSY: 'E-BKP-002',
  BACKUP_INVALID: 'E-BKP-003',
  BACKUP_RESTORE_REAUTH: 'E-BKP-004',
  MAINTENANCE_ACTIVE: 'E-BKP-005',
  BACKUP_RESTORE_FAILED: 'E-BKP-006',
  BACKUP_RESTORE_ROLLED_BACK: 'E-BKP-007',
  // مفتاح التكرار مطلوب حتى لا ينشئ إعادة المحاولة سجلاً ثانياً
  IDEMPOTENCY_KEY_REQUIRED: 'E-IDM-001',
  UNEXPECTED: 'E-SYS-001',
  // P4-M1 (licensing) — mirrors errors.py; statuses/HTTP mapping in the gate (M2)
  // per docs/phase4-execution-plan-licensing.md §7.
  LICENSE_REQUIRED: 'E-LIC-001', // مطلوب تفعيل الترخيص
  LICENSE_READ_ONLY: 'E-LIC-002', // انتهت فترة السماح — وضع القراءة فقط
  LICENSE_INVALID_SIGNATURE: 'E-LIC-003', // ملف الترخيص غير صالح (توقيع/بنية)
  LICENSE_DEVICE_MISMATCH: 'E-LIC-004', // الترخيص مربوط بجهاز آخر
  LICENSE_EXPIRED: 'E-LIC-005', // الترخيص منتهي
  LICENSE_TAMPER_DETECTED: 'E-LIC-006', // فشل فحص السلامة — تواصل مع الدعم
  LICENSE_STATE_ERROR: 'E-LIC-007', // حالة الترخيص غير متاحة مؤقتاً — إعادة محاولة
  LICENSE_KEY_LOST: 'E-LIC-008', // مفتاح الترخيص مفقود من الجهاز — استعادته أو الدعم
  LICENSE_KEYSTORE_UNAVAILABLE: 'E-LIC-009', // مفاتيح أمان الجهاز غير متاحة — استعادتها أولاً
  LICENSE_REVOKED: 'E-LIC-010', // الترخيص ملغى — البرنامج في وضع القراءة فقط
  LICENSE_HWID_UNAVAILABLE: 'E-LIC-011', // تعذر قراءة كود الجهاز — باورشل غير موجود على هذا الجهاز
  LICENSE_CLOCK_AHEAD: 'E-LIC-012', // ساعة الجهاز متقدمة على سجل الترخيص، رخّص بتاريخ آخر تفعيل أو بعده
  LICENSE_STATE_UNKNOWN: 'E-LIC-014', // حالة ترخيص لا يعرفها هذا الإصدار، تواصل مع الدعم
  DDI_ACK_REQUIRED: 'E-DDI-001', // مطلوب إقرار التداخلات الدوائية قبل إتمام البيع
  DDI_ACK_MISMATCH: 'E-DDI-002', // تغيّرت السلة بعد الإقرار — أعد فحص التداخلات
  DDI_PERMISSION_DENIED: 'E-DDI-003', // لا تملك صلاحية إقرار التداخلات الدوائية
  DDI_CHECK_FAILED: 'E-DDI-004', // تعذر إكمال فحص التداخلات
  DDI_REAUTH_FAILED: 'E-DDI-005', // فشلت إعادة المصادقة لإقرار التداخل
  DDI_ACK_INVALID: 'E-DDI-006', // توكن الإقرار غير صالح أو منتهي أو مستخدم
  DDI_REAUTH_LOCKED: 'E-DDI-007', // تم تجاوز حد محاولات إعادة المصادقة الفاشلة
  CREDIT_CUSTOMER_REQUIRED: 'E-CRD-001', // البيع الآجل يتطلب عميلًا
  CREDIT_NOT_ALLOWED: 'E-CRD-002', // الآجل غير مفعّل لهذا العميل
  CREDIT_LIMIT_EXCEEDED: 'E-CRD-003', // البيع يتجاوز الحد الائتماني
  COLLECTION_EXCEEDS_BALANCE: 'E-CRD-004', // التحصيل أكبر من رصيد العميل
  STORE_CREDIT_CUSTOMER_REQUIRED: 'E-CRD-005', // رصيد المتجر يتطلب عميلًا
  STORE_CREDIT_INSUFFICIENT: 'E-CRD-006', // رصيد المتجر لا يكفي
  DISCOUNT_APPROVAL_REQUIRED: 'E-DSC-001', // الخصم يحتاج اعتماد مدير
  DISCOUNT_APPROVAL_INVALID: 'E-DSC-002', // اعتماد الخصم غير صالح أو منتهٍ أو مستخدم
  DISCOUNT_APPROVER_NOT_AUTHORIZED: 'E-DSC-003', // المعتمِد لا يملك صلاحية اعتماد الخصم
  // UI slice (2026-12-10) — the registry was 13 codes behind errors.py, which
  // the API has been returning since waves 1-2 and the mobile round. Append
  // only: nothing above is redefined. Pinned to errors.py by
  // apps/web/src/lib/api-errors.test.ts.
  STOCKTAKE_RECOUNT_REQUIRED: 'E-STK-005', // سطور الجرد تحتاج إعادة عد قبل الاعتماد
  DISCOUNT_LIMIT_EXCEEDED: 'E-POS-001', // الخصم يتجاوز الحد المسموح — يحتاج اعتماد مدير
  // 2026-12-22 — FOUR LANDINGS ADDED CODES TO errors.py WITHOUT THIS MIRROR, and the parity gate
  // found all eight at sweep time rather than at landing time. Appended, nothing above redefined:
  // the customers work (E-CUS-001..004), the temporary-password gate (E-AUTH-007), the below-cost
  // rule (E-POS-002, E-POS-003) and stock transfers (E-TRF-001).
  CUSTOMER_DUPLICATE: 'E-CUS-001', // عميل بنفس رقم الهاتف أو الرقم القومي موجود بالفعل
  CUSTOMER_KEY_UNAVAILABLE: 'E-CUS-002', // تعذر الوصول إلى مفتاح تشفير بيانات العملاء
  CUSTOMER_STALE: 'E-CUS-003', // تغيّر سجل العميل منذ فتحه — أعد تحميله
  CUSTOMER_ERASED: 'E-CUS-004', // هذا الحساب مُحي بناءً على طلب صاحبه
  PASSWORD_CHANGE_REQUIRED: 'E-AUTH-007', // كلمة المرور مؤقتة — غيّرها قبل المتابعة
  SALE_BELOW_COST_ACK_REQUIRED: 'E-POS-002', // البيع أقل من التكلفة — اعتمد السطر قبل إتمام البيع
  SALE_BELOW_COST_REFUSED: 'E-POS-003', // البيع بأقل من التكلفة مرفوض لصلاحيتك
  TRANSFER_INVALID_STATE: 'E-TRF-001', // التحويل ليس في حالة تسمح بهذا الإجراء
  DB_UNAVAILABLE: 'E-SYS-002', // قاعدة البيانات لا تستجيب — العملية لم تُسجَّل
  DEVICE_BUSY: 'E-SYS-003', // الجهاز مشغول الآن ولم تُسجَّل العملية — أعد المحاولة بعد لحظات
  MOB_TOKEN_EXPIRED: 'E-MOB-001', // انتهت جلسة الهاتف
  MOB_PROOF_REJECTED: 'E-MOB-002', // رفض الجهاز إثبات الهاتف
  MOB_DEVICE_NOT_APPROVED: 'E-MOB-003', // الهاتف في انتظار الموافقة
  MOB_DEVICE_REVOKED: 'E-MOB-004', // الهاتف ملغى — أعد الربط
  MOB_NO_ACCESS: 'E-MOB-005', // الحساب غير مسموح له بتطبيق الهاتف
  MOB_BRANCH_REQUIRED: 'E-MOB-006', // اختر الفرع
  MOB_APP_OUTDATED: 'E-MOB-007', // إصدار التطبيق قديم
  MOB_PAIRING_INVALID: 'E-MOB-008', // رمز الربط غير صحيح أو منتهٍ
  MOB_REAPPROVAL_REQUIRED: 'E-MOB-009', // استُعيدت نسخة احتياطية — أعد اعتماد الهاتف
  MOB_REAPPROVAL_CODE_INVALID: 'E-MOB-010', // رمز إعادة الاعتماد غير صالح
  // multi-till: the edge could not be made to match the registry, so nothing
  // was saved (the 409 on the last active till carries this code too)
  TILL_GATEWAY_FAILED: 'E-TIL-001',
  TILL_ADDRESS_TAKEN: 'E-TIL-002',
  TAX_REGISTRATION_INVALID: 'E-VAL-003',
  ETA_QR_REQUIRED: 'E-VAL-004',
  ETA_SUBMISSION_UNAVAILABLE: 'E-VAL-005',
  ETA_SYSTEM_UNAVAILABLE: 'E-VAL-006',
  ERECEIPT_REFERENCE_MISSING: 'E-ETA-002',
  ERECEIPT_NOT_REISSUABLE: 'E-ETA-003', // لا يُعاد إصدار إلا إيصال حكمت السلطة بأنه غير صالح
  ERECEIPT_REAUTH_FAILED: 'E-ETA-004', // كلمة المرور غير صحيحة
  ERECEIPT_REAUTH_THROTTLED: 'E-ETA-005', // محاولات كلمة مرور فاشلة كثيرة
  ERECEIPT_PERMISSION_DENIED: 'E-ETA-006', // إصدار بديل يحتاج صلاحية الامتثال
  // The three the roles screen and the stock ceilings raise. They existed in errors.py and not here, so the
  // desktop shell and the web client could not name them: the screen fell back to the general sentence while
  // the API knew exactly what had happened. Found by test_error_code_registry_parity, which is the only check
  // that compares the two registries as SETS.
  STOCK_CEILING_BELOW_TRIGGER: 'E-STK-006',
  STOCK_REORDER_BELOW_SAFETY: 'E-STK-007',
  // الشاشة والرف مختلفان على نفس الرصيد: الشاشة تقول موجود والكاشير لا يستطيع البيع
  STOCK_RECORDS_DISAGREE: 'E-STK-008',
  // المنتج لم يُستلم في هذا الفرع بعد: لا مخزون لبيعه حتى تُسجَّل التوريدة
  STOCK_NOT_RECEIVED: 'E-STK-009',
  // A retry of a stocktake approval that already landed: the approval stands and nothing moved twice.
  STOCKTAKE_ALREADY_APPROVED: 'E-STK-010',
  // A pack's worth at this unit price costs more than the pack's own price. The database has said
  // E-PACK-003 since 20261223001400; the API answered 500 until 28 Dec 2026.
  PACK_UNIT_PRICE_ABOVE_CAP: 'E-PACK-003',
} as const;

export type ErrorCode = (typeof ERROR_CODES)[keyof typeof ERROR_CODES];

/** Unified API response shape (CLAUDE.md). */
export interface ApiResponse<T> {
  success: boolean;
  data?: T;
  error?: {
    code: string; // from the registry — the UI translates
    message: string; // request-language fallback text
    details?: unknown; // structured context; display only selected fields via localized formatters
  };
  meta?: {
    page: number;
    total: number;
    per_page: number;
  };
}
