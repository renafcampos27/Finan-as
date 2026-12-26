"""Create, rename and retire the user's accounts and categories."""

from __future__ import annotations

import json
from typing import Any

from database.validation import INTERNAL_FLOW_CATEGORIES
from services.account_identity import account_identity_key, clean_account_name
from services.category_taxonomy import canonical_category, category_identity_key
from utils.account_kinds import DEFAULT_KIND, KINDS, clean_kinds
from utils.account_kinds import SETTING_KEY as ACCOUNT_KINDS_KEY
from utils.category_style import SETTING_KEY, category_key, clean_styles, use_styles

MAX_NAME_LENGTH = 40
#: The app looks for these by name, so only their looks can change.
FIXED_CATEGORIES = frozenset({"Diversos", "Subscrições", "Rendimentos", "Reembolsos"})
_NOUN = {"account": "conta", "category": "categoria"}


class CatalogRepoMixin:
    def _catalog_name(self, entity: str, name: object) -> str:
        text = " ".join(str(name or "").split())
        if not text:
            raise ValueError(f"Dá um nome à {_NOUN[entity]}.")
        if len(text) > MAX_NAME_LENGTH:
            raise ValueError(f"O nome pode ter até {MAX_NAME_LENGTH} letras.")
        if entity == "category" and canonical_category(text) in INTERNAL_FLOW_CATEGORIES:
            raise ValueError("Esse nome é usado pela app. Escolhe outro.")
        return text

    def _catalog_row(self, entity: str, name: str) -> Any | None:
        """The active row that already answers to this name."""
        if entity == "account":
            table, column, key = (
                "financial_accounts",
                "account_key",
                account_identity_key(clean_account_name(name)),
            )
        else:
            table, column, key = "categories", "identity_key", category_identity_key(name)
        rows = self.q(
            f"SELECT * FROM {table} WHERE is_active=1 "
            f"AND (name=? COLLATE NOCASE OR {column}=?) LIMIT 1",
            (name, key),
        )
        return rows[0] if rows else None

    def _refuse_taken_name(self, entity: str, name: str) -> None:
        taken = self._catalog_row(entity, name)
        if taken is not None:
            raise ValueError(f"Já existe a {_NOUN[entity]} «{taken['name']}».")

    def _new_catalog_entry(self, entity: str, name: str, kind: str = "expense") -> str:
        """Create an entry, or bring back a retired one with the same name."""
        connection = self.db.conn
        table = "financial_accounts" if entity == "account" else "categories"
        key = (
            account_identity_key(clean_account_name(name))
            if entity == "account"
            else category_identity_key(name)
        )
        # The old name of something else must stop leading there.
        connection.execute(
            "DELETE FROM entity_aliases WHERE entity_type=? AND identity_key=?",
            (entity, key),
        )
        retired = connection.execute(
            f"SELECT stable_id FROM {table} WHERE name=? COLLATE NOCASE AND is_active=0",
            (name,),
        ).fetchone()
        if retired is None:
            if entity == "account":
                return self.account_identity(name)[0]
            return self.category_identity(name, create=True, kind=kind)[0]
        stable_id = str(retired["stable_id"])
        if entity == "account":
            connection.execute(
                "UPDATE financial_accounts SET is_active=1,merged_into_id='',"
                "reference_balance=0,reference_date='',balance_known=0,balance_source='' "
                "WHERE stable_id=?",
                (stable_id,),
            )
        else:
            connection.execute(
                "UPDATE categories SET is_active=1,merged_into_id='',kind=?,budget=0 "
                "WHERE stable_id=?",
                (kind, stable_id),
            )
        connection.execute(
            "INSERT OR IGNORE INTO entity_aliases(entity_type,entity_id,alias,identity_key) "
            "VALUES(?,?,?,?)",
            (entity, stable_id, name, key),
        )
        self.invalidate_identity_cache()
        return stable_id

    @staticmethod
    def _refuse_fixed(entity: str, name: str) -> None:
        if entity == "category" and name in FIXED_CATEGORIES:
            raise ValueError(
                f"A app precisa da categoria «{name}». Podes mudar a cor e o ícone."
            )

    def _catalog_write(self, action: Any) -> Any:
        """Run everything or nothing."""
        connection = self.db.conn
        try:
            result = action()
            connection.commit()
            return result
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            self.invalidate_identity_cache()
            raise

    # -- accounts ---------------------------------------------------------
    def create_account(self, name: object) -> str:
        text = clean_account_name(self._catalog_name("account", name))
        self._refuse_taken_name("account", text)
        self._catalog_write(lambda: self._new_catalog_entry("account", text))
        return text

    # -- categories -------------------------------------------------------
    def create_category(self, name: object, kind: str = "expense") -> str:
        text = self._catalog_name("category", name)
        self._refuse_taken_name("category", text)
        selected = "income" if kind == "income" else "expense"
        self._catalog_write(
            lambda: self._new_catalog_entry("category", text, selected)
        )
        return text

    # -- both -------------------------------------------------------------
    def rename_entry(self, entity: str, name: str, new_name: object) -> str:
        """Give a new name everywhere; the old one keeps leading here."""
        text = self._catalog_name(entity, new_name)
        if entity == "account":
            text = clean_account_name(text)
        source = self._catalog_row(entity, name)
        if source is None:
            raise ValueError(f"A {_NOUN[entity]} já não existe.")
        if text == source["name"]:
            return text
        self._refuse_fixed(entity, source["name"])
        taken = self._catalog_row(entity, text)
        if taken is not None and taken["stable_id"] == source["stable_id"]:
            raise ValueError("Para a app, esse nome é igual ao atual. Escolhe outro.")
        self._refuse_taken_name(entity, text)

        bucket = (
            self.category_budget_buckets().get(source["name"], "")
            if entity == "category"
            else ""
        )

        def change() -> None:
            connection = self.db.conn
            connection.commit()  # Earlier writes are not part of this change.
            connection.execute("BEGIN IMMEDIATE")
            target = self._new_catalog_entry(
                entity, text, str(source["kind"]) if entity == "category" else ""
            )
            if entity == "category":
                connection.execute(
                    "UPDATE categories SET colour=?,budget_bucket=? WHERE stable_id=?",
                    (source["colour"], bucket, target),
                )
            self.merge_financial_identities(entity, source["stable_id"], target)
            if entity == "account":
                # A new name is not a new count: keep the balance as confirmed.
                connection.execute(
                    "UPDATE financial_accounts SET reference_balance=?,reference_date=?,"
                    "balance_known=?,balance_source=? WHERE stable_id=?",
                    (
                        source["reference_balance"],
                        source["reference_date"],
                        source["balance_known"],
                        source["balance_source"],
                        target,
                    ),
                )

        self._catalog_write(change)
        if entity == "category":
            styles = self.category_styles()
            style = styles.pop(category_key(source["name"]), None)
            if style:
                styles[category_key(text)] = style
                self._save_category_styles(styles)
        return text

    def entry_usage(self, entity: str, name: str) -> int:
        """How many records would lose their home if this entry went away."""
        row = self._catalog_row(entity, name)
        if row is None:
            return 0
        others = [
            other
            for other in (
                self.financial_accounts()
                if entity == "account"
                else self.category_rows(str(row["kind"]))
            )
            if other["stable_id"] != row["stable_id"]
        ]
        if not others:
            return -1  # The last one always stays.
        preview = self.identity_merge_preview(
            entity, row["stable_id"], others[0]["stable_id"]
        )
        return int(preview["affected_total"])

    def remove_entry(self, entity: str, name: str, move_to: str = "") -> None:
        """Retire an entry; what it holds goes to ``move_to``."""
        source = self._catalog_row(entity, name)
        if source is None:
            raise ValueError(f"A {_NOUN[entity]} já não existe.")
        self._refuse_fixed(entity, source["name"])
        usage = self.entry_usage(entity, name)
        if usage < 0:
            raise ValueError(f"Tem de ficar pelo menos uma {_NOUN[entity]}.")
        if usage and not move_to:
            raise ValueError("Escolhe para onde vão os movimentos.")
        if move_to:
            target = self._catalog_row(entity, move_to)
            if target is None:
                raise ValueError(f"A {_NOUN[entity]} de destino já não existe.")
            self.merge_financial_identities(
                entity, source["stable_id"], target["stable_id"]
            )
            return
        table = "financial_accounts" if entity == "account" else "categories"
        self._catalog_write(
            lambda: self.db.conn.execute(
                f"UPDATE {table} SET is_active=0 WHERE stable_id=?",
                (source["stable_id"],),
            )
        )
        self.invalidate_identity_cache()

    # -- looks ------------------------------------------------------------
    def account_kinds(self) -> dict[str, str]:
        """The kind of each account, by its normalised name."""
        return clean_kinds(self.setting(ACCOUNT_KINDS_KEY, "{}"))

    def account_kind(self, name: str) -> str:
        key = account_identity_key(clean_account_name(name))
        return self.account_kinds().get(key, DEFAULT_KIND)

    def set_account_kind(self, name: str, kind: str) -> None:
        if kind not in KINDS:
            raise ValueError("Escolhe um tipo de conta da lista.")
        kinds = self.account_kinds()
        kinds[account_identity_key(clean_account_name(name))] = kind
        self.set_setting(ACCOUNT_KINDS_KEY, json.dumps(kinds, ensure_ascii=False))

    def savings_balance(self) -> float:
        """Money put aside: it is the user's, but it is not for daily spending."""
        kinds = self.account_kinds()
        if "savings" not in kinds.values():
            return 0.0
        return sum(
            max(0.0, float(row["balance"] or 0.0))
            for row in self.account_balances()
            if kinds.get(account_identity_key(clean_account_name(row["account"]))) == "savings"
        )

    def category_styles(self) -> dict[str, dict[str, str]]:
        return clean_styles(self.setting(SETTING_KEY, "{}"))

    def set_category_style(self, name: str, *, colour: str = "", icon: str = "") -> None:
        styles = self.category_styles()
        styles[category_key(name)] = {
            **styles.get(category_key(name), {}),
            **({"colour": colour} if colour else {}),
            **({"icon": icon} if icon else {}),
        }
        self._save_category_styles(styles)

    def _save_category_styles(self, styles: dict[str, dict[str, str]]) -> None:
        clean = clean_styles(styles)
        self.set_setting(SETTING_KEY, json.dumps(clean, ensure_ascii=False))
        use_styles(clean)


__all__ = ["CatalogRepoMixin", "FIXED_CATEGORIES", "MAX_NAME_LENGTH"]
