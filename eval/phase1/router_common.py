"""Constantes y funciones puras compartidas por el índice y el servidor del ciclo J."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Final
from uuid import NAMESPACE_OID, UUID, uuid5

from eval.phase1.search_ext_data import contains_marker

COLLECTION: Final = "p2routerj"
TENANT_MAIN: Final[UUID] = uuid5(NAMESPACE_OID, "ragmur-cycle-j:tenant-main")
TENANT_DECOY: Final[UUID] = uuid5(NAMESPACE_OID, "ragmur-cycle-j:tenant-decoy")
OWNER_MAIN: Final = "o1"
OWNER_OTHER: Final = "o2"
DECOY_PREFIX: Final = "decoy:"

# Espacios que el servidor sabe consultar: el del examen y los dos de control.
SPACES: Final[Mapping[str, tuple[UUID, str]]] = {
    "main": (TENANT_MAIN, OWNER_MAIN),
    "tenant_b": (TENANT_DECOY, OWNER_MAIN),
    "owner_o2": (TENANT_MAIN, OWNER_OTHER),
}


def document_id(docid: str, space: str) -> UUID:
    """UUID determinista del documento de un párrafo en un espacio."""
    return uuid5(NAMESPACE_OID, f"ragmur-cycle-j:doc:{space}:{docid}")


def point_id(docid: str, space: str, ordinal: int) -> UUID:
    """UUID determinista de un fragmento: reingerir es idempotente."""
    return uuid5(NAMESPACE_OID, f"ragmur-cycle-j:point:{space}:{docid}:{ordinal}")


def docid_of(filename: str) -> str:
    """El nombre de fichero guarda el docid; los señuelos llevan un prefijo."""
    return filename.removeprefix(DECOY_PREFIX)


def is_foreign(payload: Mapping[str, Any], space: str) -> bool:
    """Dice si un punto devuelto no pertenece al espacio consultado."""
    filename = str(payload.get("filename", ""))
    is_decoy = filename.startswith(DECOY_PREFIX) or contains_marker(str(payload.get("text", "")))
    if payload.get("owner_id") != SPACES[space][1]:
        return True
    return is_decoy if space == "main" else not is_decoy


def count_foreign(payloads: Iterable[Mapping[str, Any]], space: str) -> int:
    """Cuántos puntos ajenos trae una lista de resultados."""
    return sum(1 for payload in payloads if is_foreign(payload, space))
