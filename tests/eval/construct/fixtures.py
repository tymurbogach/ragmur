"""Corpus inventado para los tests de Q01 (ningún dato real)."""

from __future__ import annotations


def paragraph(number: int) -> str:
    """Un párrafo inventado con años, días con mes y cantidades.

    Cada valor tiene en el párrafo otro del mismo subtipo y la misma unidad (y,
    en las fechas, el mismo año) para poder intercambiarlo.
    """
    neighbours = f"{1200 + 10 * number:,}".replace(",", ".")
    later = f"{2400 + 10 * number:,}".replace(",", ".")
    return (
        f"La villa inventada de Ribanova {number} se fundó en {1700 + number} junto al río. "
        f"En {1750 + number} tenía {neighbours} vecinos y {12 + number} molinos de agua "
        "en la orilla. "
        f"Hacia {1790 + number} tenía {later} vecinos y {30 + number} molinos. "
        f"El {1 + number % 27} de mayo de {1801 + number} un incendio destruyó {40 + number} "
        "casas del barrio viejo. "
        f"El {1 + number % 27} de junio de {1801 + number} se levantaron {20 + number} casas. "
        f"El {2 + number % 25} de agosto de {1830 + number} llegaron {300 + number} colonos "
        "y tres familias nobles. "
        f"El {2 + number % 25} de marzo de {1830 + number} se fueron {120 + number} colonos "
        "y cinco familias."
    )


def articles(count: int) -> list[tuple[str, list[str]]]:
    """(título, párrafos) de artículos inventados."""
    return [
        (f"Villa inventada {number}", [paragraph(number), "Texto corto sin valores."])
        for number in range(count)
    ]
