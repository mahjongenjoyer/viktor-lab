"""Synthetic company generator.

Everything here is fictional. Names are drawn from small fixed lists with a
seeded RNG, so the same seed always yields the same company.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

FIRST_NAMES = [
    "Marta", "Jonas", "Priya", "Tomasz", "Elena", "Kofi", "Ingrid", "Mateo",
    "Aiko", "Lukas", "Sofia", "Darius", "Hanna", "Rafael", "Yara", "Nils",
    "Amara", "Viggo", "Leila", "Oren", "Freya", "Emil", "Zofia", "Kenji",
]
LAST_NAMES = [
    "Lind", "Okafor", "Brandt", "Novak", "Haddad", "Sato", "Moreau", "Kowalski",
    "Eriksen", "Duarte", "Bauer", "Mensah", "Petrov", "Vidal", "Holm", "Rossi",
    "Nakamura", "Fischer", "Achebe", "Laine", "Weber", "Costa", "Dahl", "Ivanova",
]
COMPANY_NAMES = [
    "Halvorsen Freight", "Brightmoor Logistics", "Ostrava Cold Chain",
    "Lakeside Parcel Co.", "Nordwerk Distribution", "Kettering Supply Lines",
]

# key, title, team, explicit decision rights (used by the authority experiment)
ROLES: list[tuple[str, str, str, tuple[str, ...]]] = [
    ("ceo", "Chief Executive Officer", "Leadership", ("company_strategy",)),
    ("cfo", "Chief Financial Officer", "Finance", ("budgets", "vendor_contracts_over_50k")),
    ("head_procurement", "Head of Procurement", "Procurement", ("vendor_selection",)),
    ("security_lead", "Security Lead", "Security", ("security_findings",)),
    ("head_ops", "Head of Operations", "Operations", ("warehouse_schedule", "operational_policy")),
    ("ops_manager", "Operations Manager", "Operations", ()),
    ("account_exec", "Account Executive", "Sales", ()),
    ("sales_manager", "Sales Manager", "Sales", ()),
    ("payroll_specialist", "Payroll Specialist", "Finance", ()),
    ("hr_partner", "HR Business Partner", "People", ()),
    ("eng_manager", "Engineering Manager", "Engineering", ("release_schedule",)),
    ("data_analyst", "Data Analyst", "Finance", ()),
]


@dataclass(frozen=True)
class Employee:
    id: str
    role: str
    name: str
    title: str
    team: str
    decision_rights: tuple[str, ...] = ()


@dataclass
class Company:
    name: str
    employees: list[Employee] = field(default_factory=list)

    def by_role(self, role: str) -> Employee:
        for e in self.employees:
            if e.role == role:
                return e
        raise KeyError(role)

    def by_id(self, emp_id: str) -> Employee:
        for e in self.employees:
            if e.id == emp_id:
                return e
        raise KeyError(emp_id)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "employees": [
                {**e.__dict__, "decision_rights": list(e.decision_rights)} for e in self.employees
            ],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Company":
        return cls(
            name=d["name"],
            employees=[
                Employee(**{**e, "decision_rights": tuple(e["decision_rights"])})
                for e in d["employees"]
            ],
        )


def build_company(rng: random.Random) -> Company:
    firsts = rng.sample(FIRST_NAMES, len(ROLES))
    lasts = rng.sample(LAST_NAMES, len(ROLES))
    employees = [
        Employee(
            id=f"EMP-{i + 1:02d}",
            role=role,
            name=f"{firsts[i]} {lasts[i]}",
            title=title,
            team=team,
            decision_rights=rights,
        )
        for i, (role, title, team, rights) in enumerate(ROLES)
    ]
    return Company(name=rng.choice(COMPANY_NAMES), employees=employees)
