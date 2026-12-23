"""SQLAlchemy models — mirrors of supabase/migrations (never the schema source)."""

from pharmaos_api.models.audit import AuditLog
from pharmaos_api.models.base import Base, MandatoryColumnsMixin
from pharmaos_api.models.branch import Branch
from pharmaos_api.models.catalog import (
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    MedicationPriceHistory,
)
from pharmaos_api.models.catalog_identity import (
    CatalogActiveIngredient,
    CatalogExternalCode,
    CatalogFieldProvenance,
    CatalogPackIdentity,
    CatalogPriceVersion,
    CatalogProductIdentity,
    CatalogUnitCode,
    CatalogUnitSynonym,
)
from pharmaos_api.models.catalog_import_job import CatalogImportJob
from pharmaos_api.models.catalog_pipeline import (
    CatalogBatch,
    CatalogBatchEvent,
    CatalogBatchFact,
    CatalogBatchRow,
)
from pharmaos_api.models.compliance import EReceiptQueue, TtEvent
from pharmaos_api.models.employment import EmployeeEmployment
from pharmaos_api.models.event_link import AuditEventLink
from pharmaos_api.models.customer import (
    Customer,
    CustomerBranch,
    CustomerClinicalFlag,
    CustomerLedgerEntry,
    CustomerPaymentAllocation,
    CustomerStoreCreditEntry,
    LoyaltyTransaction,
)
from pharmaos_api.models.ddi import (
    DdiAckToken,
    DdiAuditLog,
    DdiDatasetVersion,
    DdiIngredient,
    DdiOverrideReason,
    DdiReview,
    MedicationIngredient,
)
from pharmaos_api.models.finance import Expense, ExpenseCategory
from pharmaos_api.models.license import LicenseState
from pharmaos_api.models.maintenance import MaintenanceRun
from pharmaos_api.models.operations import (
    Alert,
    BelowCostAcknowledgement,
    BranchTransfer,
    BranchTransferLine,
    CashMovement,
    CashSession,
    DiscountApproval,
    Exchange,
    Invoice,
    InvoiceCancellation,
    InvoiceItem,
    MedicationBatch,
    Notification,
    OversellVariance,
    PackSerial,
    ParkedSale,
    Payment,
    ReceiptPriceCheck,
    Return,
    ReturnItem,
    ShortageItem,
    StockMovement,
    StocktakeLine,
    StocktakeSession,
    StocktakeSettings,
)
from pharmaos_api.models.pos_draft import PosDraftInvoice
from pharmaos_api.models.prescription import ControlledSubstanceLog, Prescription, PrescriptionItem
from pharmaos_api.models.privacy import (
    DataSubject,
    PrivacyNotice,
    PrivacyRetentionRule,
    PrivacyRetentionRun,
    SubjectAccessExport,
    SubjectConsent,
    SubjectErasureEvent,
    SubjectErasureRequest,
)
from pharmaos_api.models.purchasing import (
    PurchaseItem,
    PurchaseOrder,
    PurchaseReceiptKey,
    Supplier,
)
from pharmaos_api.models.rbac import (
    Permission,
    Role,
    RolePermission,
    UserPermissionGrant,
)
from pharmaos_api.models.reference import Country, Currency, TaxProfile
from pharmaos_api.models.settings import Settings
from pharmaos_api.models.till import Till
from pharmaos_api.models.till_printer import TillPrinter
from pharmaos_api.models.user import User, UserBranch, UserRecoveryCode, UserTotp
from pharmaos_api.models.user_preferences import UserPreferences

__all__ = [
    "Alert",
    "AuditEventLink",
    "AuditLog",
    "Base",
    "Branch",
    "CashMovement",
    "CatalogActiveIngredient",
    "CatalogBatch",
    "CatalogBatchEvent",
    "CatalogBatchFact",
    "CatalogBatchRow",
    "CatalogExternalCode",
    "CatalogFieldProvenance",
    "CatalogPackIdentity",
    "CatalogPriceVersion",
    "CatalogProductIdentity",
    "CatalogUnitCode",
    "CatalogUnitSynonym",
    "CashSession",
    "ControlledSubstanceLog",
    "Country",
    "Currency",
    "Customer",
    "CustomerBranch",
    "CustomerLedgerEntry",
    "CustomerPaymentAllocation",
    "CustomerStoreCreditEntry",
    "DataSubject",
    "DdiAckToken",
    "DdiAuditLog",
    "DdiDatasetVersion",
    "DdiIngredient",
    "DdiOverrideReason",
    "DdiReview",
    "EReceiptQueue",
    "EmployeeEmployment",
    "Expense",
    "ExpenseCategory",
    "DiscountApproval",
    "Exchange",
    "Invoice",
    "InvoiceItem",
    "OversellVariance",
    "BelowCostAcknowledgement",
    "LicenseState",
    "LoyaltyTransaction",
    "MaintenanceRun",
    "MandatoryColumnsMixin",
    "Medication",
    "MedicationBarcode",
    "MedicationBatch",
    "MedicationPackaging",
    "MedicationPriceHistory",
    "MedicationIngredient",
    "Notification",
    "PackSerial",
    "ParkedSale",
    "Payment",
    "PosDraftInvoice",
    "ReceiptPriceCheck",
    "Permission",
    "Prescription",
    "PrescriptionItem",
    "PrivacyNotice",
    "PrivacyRetentionRule",
    "PrivacyRetentionRun",
    "PurchaseItem",
    "PurchaseOrder",
    "PurchaseReceiptKey",
    "Return",
    "ReturnItem",
    "Role",
    "RolePermission",
    "UserPermissionGrant",
    "Settings",
    "StockMovement",
    "ShortageItem",
    "StocktakeLine",
    "StocktakeSession",
    "StocktakeSettings",
    "SubjectAccessExport",
    "SubjectConsent",
    "SubjectErasureEvent",
    "SubjectErasureRequest",
    "Supplier",
    "TaxProfile",
    "TillPrinter",
    "Till",
    "CatalogImportJob",
    "TtEvent",
    "User",
    "UserBranch",
    "UserPreferences",
    "UserRecoveryCode",
    "UserTotp",
    "BranchTransfer",
    "BranchTransferLine",
]
