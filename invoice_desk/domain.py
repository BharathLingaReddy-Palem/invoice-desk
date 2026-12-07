import re
from datetime import date
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, field_validator


FIELDS = ("vendor_name", "invoice_date", "total_amount", "tax_amount")
MAX_CENTS = 999_999_999_999
REASONS = {
    "TOTAL_MISSING": "Total amount is missing or unreadable.",
    "DATE_IN_FUTURE": "Invoice date is after today's business date.",
    "EXTRACTION_UNAVAILABLE": "Automatic extraction could not be completed.",
    "VENDOR_MISSING": "Vendor name is missing or unreadable.",
    "DATE_MISSING": "Invoice date is missing, unreadable, or ambiguous.",
    "TAX_MISSING": "Tax amount is missing or unreadable. Enter zero only when confirmed.",
}


class InvoiceFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_name: str | None = None
    invoice_date: date | None = None
    total_amount: str | None = None
    tax_amount: str | None = None

    @field_validator("vendor_name")
    @classmethod
    def vendor(cls, value):
        if value is None:
            return None
        value = " ".join(value.split())
        if len(value) > 180:
            raise ValueError("Vendor name must be at most 180 characters")
        return value or None

    @field_validator("invoice_date", mode="before")
    @classmethod
    def iso_date(cls, value):
        if value is None or type(value) is date:
            return value
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Use an invoice date in YYYY-MM-DD format")
        return date.fromisoformat(value)

    @field_validator("total_amount", "tax_amount", mode="before")
    @classmethod
    def money(cls, value):
        if value is None:
            return None
        if not re.fullmatch(r"\d{1,10}(?:\.\d{1,2})?", str(value)):
            raise ValueError("Enter a nonnegative amount with up to two decimal places")
        try:
            amount = Decimal(str(value))
        except InvalidOperation as exc:
            raise ValueError("Invalid amount") from exc
        if amount * 100 > MAX_CENTS:
            raise ValueError("Amount exceeds the supported range")
        return format(amount, ".2f")

    def sql_values(self):
        return (
            self.vendor_name,
            self.invoice_date.isoformat() if self.invoice_date else None,
            int(Decimal(self.total_amount) * 100) if self.total_amount is not None else None,
            int(Decimal(self.tax_amount) * 100) if self.tax_amount is not None else None,
        )

    @classmethod
    def from_extraction(cls, values):
        normalized = {}
        for field in FIELDS:
            try:
                candidate = cls.model_validate({field: values.get(field)})
                normalized[field] = getattr(candidate, field)
            except ValueError:
                normalized[field] = None
        return cls(**normalized)

    def review_reasons(self, today, extraction_failed=False):
        reasons = []
        if self.total_amount is None:
            reasons.append("TOTAL_MISSING")
        if self.invoice_date and self.invoice_date > today:
            reasons.append("DATE_IN_FUTURE")
        if extraction_failed:
            reasons.append("EXTRACTION_UNAVAILABLE")
        if self.vendor_name is None:
            reasons.append("VENDOR_MISSING")
        if self.invoice_date is None:
            reasons.append("DATE_MISSING")
        if self.tax_amount is None:
            reasons.append("TAX_MISSING")
        return reasons
