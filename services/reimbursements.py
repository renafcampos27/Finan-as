"""A reimbursement wallet links evidence; it never manufactures cash income."""

from __future__ import annotations

from datetime import date
from typing import Any


class ReimbursementsService:
    def __init__(self, repo: Any) -> None:
        self.repo = repo

    def create(self, transaction_id: int, amount: Any, **details: Any) -> int:
        return self.repo.create_reimbursement_claim(transaction_id, amount, **details)

    def link(self, claim_id: int, transaction_id: int, amount: Any) -> int:
        return self.repo.link_reimbursement_receipt(claim_id, transaction_id, amount)

    def unlink(self, receipt_id: int) -> None:
        self.repo.unlink_reimbursement_receipt(receipt_id)

    def delete(self, claim_id: int) -> None:
        self.repo.delete_reimbursement_claim(claim_id)

    def list_claims(self, *, as_of: date | str | None = None) -> list[dict[str, Any]]:
        return self.repo.reimbursement_claims(as_of=as_of)

    def pending(self, as_of: date | str | None = None) -> list[dict[str, Any]]:
        """Read-only administrative items; discovering them performs no writes."""
        claims = self.list_claims(as_of=as_of)
        return [
            dict(
                row,
                origin="reimbursements",
                transaction_id=row["source_transaction_id"],
                deadline=row["due_date"],
                target="movements",
                overdue=bool(row["due_date"] and row["due_date"] < row["as_of"]),
                detail="Recebimento parcial"
                if row["state"] == "partial"
                else "A aguardar recebimento",
            )
            for row in claims
            if row["state"] != "received"
        ]

    def by_person(self) -> list[dict[str, Any]]:
        """What is still missing, added up for each person."""
        people: dict[str, dict[str, Any]] = {}
        for claim in self.pending():
            name = str(claim["counterpart"] or claim["label"]).strip()
            person = people.setdefault(
                name.casefold(), {"name": name, "amount": 0.0, "labels": [], "claims": []}
            )
            person["amount"] += claim["outstanding_amount"]
            person["labels"].append(str(claim["label"]))
            person["claims"].append(claim)
        return sorted(people.values(), key=lambda person: -person["amount"])

    def known_people(self) -> list[str]:
        names = {str(c["counterpart"] or "").strip() for c in self.list_claims()}
        return sorted((name for name in names if name), key=str.casefold)

    def settle(self, name: str, journal: Any, day: date | None = None) -> int:
        """Record the money a person gave back; return how many debts it closed."""
        person = next(
            (p for p in self.by_person() if p["name"].casefold() == name.casefold()), None
        )
        if person is None:
            return 0
        paid_on = (day or date.today()).isoformat()

        def receive() -> list[int]:
            created = []
            for claim in person["claims"]:
                movement = self.repo.add_transaction_with_meta(
                    paid_on,
                    f"{person['name']} · {claim['label']}",
                    claim["outstanding_amount"],
                    "Rendimentos",
                    claim["source_account"] or "Conta principal",
                    "",
                    payment_date=paid_on,
                    purchase_date=paid_on,
                    commit=False,
                )
                self.repo.link_reimbursement_receipt(
                    claim["id"], movement, claim["outstanding_amount"], commit=False
                )
                created.append(movement)
            return created

        journal.run_with_created_transactions(
            receive,
            label=f"Recebido de {person['name']}",
            action_type="reimbursement",
            delete_linked_occurrences=True,
        )
        return len(person["claims"])

    def source(self, transaction_id: int) -> dict[str, Any]:
        return self.repo.reimbursement_source(transaction_id)

    def receipt_candidates(self, query: str = "") -> list[dict[str, Any]]:
        return self.repo.reimbursement_receipt_candidates(query)
