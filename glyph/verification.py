from __future__ import annotations

from dataclasses import dataclass

from .capabilities import CapabilityKind, CapabilityModel
from .schema import IR_SCHEMA_VERSION, VERIFICATION_REPORT_SCHEMA


@dataclass(frozen=True)
class VerificationItem:
    subject: str
    axis: str
    classes: tuple[str, ...]
    statement: str
    line: int | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "subject": self.subject,
            "axis": self.axis,
            "classes": list(self.classes),
            "statement": self.statement,
            "line": self.line,
        }


@dataclass(frozen=True)
class VerificationReport:
    items: tuple[VerificationItem, ...]

    @classmethod
    def empty(cls) -> "VerificationReport":
        return cls(())

    def to_dict(self) -> dict[str, object]:
        counts: dict[str, int] = {}
        for item in self.items:
            for verification_class in item.classes:
                counts[verification_class] = counts.get(verification_class, 0) + 1
        return {
            "schema": VERIFICATION_REPORT_SCHEMA,
            "version": IR_SCHEMA_VERSION,
            "summary": counts,
            "items": [item.to_dict() for item in self.items],
        }


def build_verification_report(
    capabilities: CapabilityModel,
) -> VerificationReport:
    items: list[VerificationItem] = []

    for resource in capabilities.resources:
        items.append(
            VerificationItem(
                resource.name,
                "resource",
                ("static",),
                "state membership and capability-qualified use are checked",
                resource.line,
            )
        )
        items.append(
            VerificationItem(
                resource.name,
                "resource",
                ("trusted",),
                "physical allocation, release, and driver behavior remain Host obligations",
                resource.line,
            )
        )

    for function in capabilities.functions:
        if any(
            parameter.type.capability is not CapabilityKind.PLAIN
            for parameter in function.params
        ):
            items.append(
                VerificationItem(
                    function.name,
                    "capability",
                    ("static",),
                    "move, borrow, and resource obligations are checked",
                    function.line,
                )
            )

    return VerificationReport(tuple(items))
