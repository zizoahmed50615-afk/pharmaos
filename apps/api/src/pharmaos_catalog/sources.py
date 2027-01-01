"""سجل المصادر: كل مصدر يُعرَّف مرة، ويُسجَّل في ref.source عند كل تشغيل.

سجل المصادر هو قلب الصيانة (خطة المصادر §4.1): الرابط، البصمة، تاريخ السحب،
عدد الصفوف، نسخة المحلّل. مفيش قيمة بتتكتب في الكتالوج من غير صف سجل.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

EDA_OTC = {
    "source_id": "eda_otc_list_2026_02",
    "title": "قائمة الأدوية غير الوصفية – فبراير 2026 (EDA Non-Prescription Medication List)",
    "publisher": "EDA",
    "document_id": "otc-list-11-3-2026.pdf",
    "source_url": "https://edaegypt.gov.eg/media/pdzgaksr/otc-list-11-3-2026.pdf",
    "published_at": "2026-02-01",
    "licence": "unknown",
    "licence_url": "https://edaegypt.gov.eg/media/ldmfmgky/guide-line-eda-website-publishing_2026.pdf",
    # الشروط ساكتة: لا ترخيص منشور ولا منع منشور. القراءة الآمنة في خطة
    # المصادر §2.2: الحقائق مسموحة، وإعادة النشر الجماعي موقوفة حتى موافقة
    # مكتوبة. لذلك القيمة permission_pending لا unknown.
    "rights_basis": "permission_pending",
    "notes_ar": (
        "قائمة رسمية مجانية بصيغة PDF. لا تحمل رقم تسجيل ولا باركود ولا اسمًا "
        "عربيًا، وتحمل الاسم التجاري والمادة الفعالة والشكل والتركيز والعبوة. "
        "الحقوق: لا بند ترخيص في دليل نشر EDA 2026، ولا بند منع؛ الصفوف تُعلَّم "
        "permission_pending ولا تدخل إصدارًا منشورًا قبل موافقة مكتوبة."
    ),
    "parser_version": "otc-1.0.0",
    "evidence_kind": "document",
}

PHARMACY_INVENTORY = {
    "source_id": "pharmacy_inventory_pass5",
    "title": "تصدير مخزون الصيدلية (PharmaOS_Inventory_Import_pass5)",
    "publisher": "first_party",
    "document_id": "PharmaOS_Inventory_Import_pass5-fc26b205.xlsx",
    "source_url": None,
    "published_at": None,
    "licence": "first_party",
    "licence_url": None,
    "rights_basis": "first_party_scan",
    "notes_ar": (
        "ملف الصيدلية نفسه: أسماء تجارية عربية وإنجليزية، شركة، تصنيف، طريق، "
        "باركود، سعر. بيانات طرف أول بإذن صاحبها. أعمدة المخزون (دفعة، صلاحية، "
        "كمية) لا تُستورد: هذا تصدير مخزون يُستورد ككتالوج لا كمخزون."
    ),
    "parser_version": "inventory-1.0.0",
    "evidence_kind": "document",
}


EDA_EDDB_MANUAL = {
    "source_id": "eda_eddb_manual_verification",
    "title": "تحقق فردي بشري من صفحات EDDB الرسمية",
    "publisher": "EDA",
    "document_id": None,
    "source_url": "https://www.edaegypt.gov.eg/",
    "published_at": None,
    "licence": "unknown",
    "licence_url": None,
    "rights_basis": "permission_pending",
    "notes_ar": (
        "ليست وثيقة تُنسخ، بل مصدر قرار بشري: صيدلي يفتح صفحة المنتج في EDDB "
        "ويسجّل ما رآه (رقم التسجيل، المادة الفعالة، التاريخ). كل قرار يحمل من "
        "اتخذه وعلى أي أساس. الحقوق كما هي في قائمة EDA: permission_pending."
    ),
    "parser_version": "manual-1.0.0",
    # لا ملف يُبصم ولا وقت تنزيل: الدليل قرار صيدلي، ووقته وفاعله على سجل القرار.
    "evidence_kind": "human_verification",
}


def with_file_facts(source: dict[str, Any], path: str, retrieved_at: str) -> dict[str, Any]:
    """يضيف بصمة الملف وتاريخ السحب إلى صف السجل."""
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return {
        **source,
        "document_sha256": digest,
        "retrieved_at": retrieved_at,
        "licence_checked_at": retrieved_at,
        "review_status": "proposed",
        "row_count": None,
        "dataset_version": None,
    }
