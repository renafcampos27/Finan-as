"""Hide the names of people in bank descriptions before they leave the device."""

from __future__ import annotations

import re
import unicodedata

HIDDEN_COUNTERPARTY = "[contraparte oculta]"
HIDDEN_NAME = "[nome oculto]"

# How Portuguese banks start a transfer line. What follows is who paid or
# received, unless it is a shop that the app already knows.
_TRANSFER_LEAD = re.compile(
    r"""(?ix)
    \b(?P<lead>
        MB\s?WAY | TRF | TRANSF(?:ER)? | TRANSFER[ÊE]NCIAS? | SEPA | DEB\s+DIR
        | ENVIADO | RECEBIDO | DESTINAT[ÁA]RIO | BENEFICI[ÁA]RIO | ORDENANTE
    )\b[.:+]*
    (?P<qualifiers>(?:\s+(?:
        TRF | TRANSF(?:ER[ÊE]NCIA)? | SEPA | DD | DIRECT\s+DEBIT | CR[ÉE]D(?:ITO)?
        | D[ÉE]B(?:ITO)? | IMEDIATA | INST(?:ANT[ÂA]NEA)? | BANC[ÁA]RIA | ENVIAD[OA]
        | RECEBID[OA] | P/ | PARA | A | DE | DO | DA | POR | FAVOR
    )[.:+/]*)*)
    \s+(?P<name>[^\W\d_][^\W\d_.'’-]*(?:[ \t]+(?!(?:e|com|nif|niss|cc|bi|iban
        |ordenante|destinat[áa]rio|benefici[áa]rio)\b)[^\W\d_][^\W\d_.'’-]*\.?)*)
    """
)
_TITLED_NAME = re.compile(
    r"(?<!\w)(?:Sr|Sra|Sr\.ª|Dr|Dra|Eng|Prof|D)\.?ª?\s+"
    r"[A-ZÀ-Ý][^\W\d_]+(?:\s+(?:d[aeo]s?\s+)?[A-ZÀ-Ý][^\W\d_]+)*"
)
_WORD = r"[^\W\d_]{2,}"
_FIRST_NAMES = frozenset(
    """
    adriana afonso agostinho albano alberto alda alexandra alexandre alfredo alice amelia
    ana anabela andre andreia angela anibal antonia antonio armando armindo artur augusto
    barbara beatriz bernardo bianca bruna bruno candida carina carla carlos carlota carolina
    catarina cecilia celeste celia cesar clara claudia claudio conceicao cristiana cristiano
    cristina custodio daniel daniela david debora diana dinis diogo domingos duarte edgar
    eduarda eduardo elisa elsa emilia emilio ernesto estela eugenia eva fabio fatima
    fernanda fernando filipa filipe filomena florbela francisca francisco frederico
    gabriel gabriela goncalo graca guilherme gustavo helder helena henrique hugo humberto
    ines iris isabel ivo jaime joana joao joaquim joel jorge jose julia juliana julio
    laura leandro leonardo leonor leticia lidia liliana lucas lucia luciana lucinda luis
    luisa lurdes madalena mafalda manuel manuela marcelo marcia marco marcos margarida
    maria mariana mario marisa marta martim mateus matilde mauro micaela miguel monica
    natalia nelson norberto nuno octavio odete olga olivia orlando oscar patricia paula
    paulo pedro rafael rafaela raquel raul renata renato ricardo rita roberto rodrigo
    rogerio rosa rosario ruben rui salvador samuel sandra santiago sara sebastiao sergio
    silvia simao sofia sonia susana tania telma teresa tiago tomas valter vanessa vasco
    vera vicente victor vitor xavier zelia
    """.split()
)
_FULL_NAME = re.compile(
    rf"(?<!\w)(?P<first>{_WORD})(?P<rest>(?:\s+(?:d[aeo]s?\s+|e\s+)?{_WORD}){{1,5}})"
)
# Transfers between the user's own money name no one.
_OWN_MONEY = frozenset(
    "interna internas propria proprias conta contas entre poupanca objetivo objetivos".split()
)


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def _known_business(text: str) -> bool:
    from services.imports import _DEFAULT_CATEGORY_TERMS

    plain = f" {_plain(text)} "
    return any(f" {_plain(term)}" in plain for term, _category in _DEFAULT_CATEGORY_TERMS)


def _mask_transfer(match: re.Match[str]) -> str:
    name = match.group("name")
    words = set(_plain(name).split())
    if words & _OWN_MONEY or _known_business(name):
        return match.group(0)
    return HIDDEN_COUNTERPARTY


def _mask_full_name(match: re.Match[str]) -> str:
    if _plain(match.group("first")) not in _FIRST_NAMES:
        return match.group(0)
    if _known_business(match.group(0)):
        return match.group(0)
    return HIDDEN_NAME


def mask_person_names(text: str) -> str:
    """Hide transfer counterparties, titled names and full Portuguese names.

    A first name on its own is kept: it identifies nobody outside the family.
    """
    text = _TRANSFER_LEAD.sub(_mask_transfer, text)
    text = _TITLED_NAME.sub(HIDDEN_NAME, text)
    # The scan restarts at every word, so a name after other words is found.
    position = 0
    while (match := _FULL_NAME.search(text, position)) is not None:
        replacement = _mask_full_name(match)
        if replacement == match.group(0):
            position = match.end("first")
            continue
        text = text[: match.start()] + replacement + text[match.end() :]
        position = match.start() + len(replacement)
    return text


__all__ = ["HIDDEN_COUNTERPARTY", "HIDDEN_NAME", "mask_person_names"]
