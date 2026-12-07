# SPDX-License-Identifier: LGPL-3.0-or-later
"""ASCII number labels shared by diagnostics and benchmark tables."""


def number_label(value: float, spec: str = "") -> str:
    formatted = format(value, f",{spec}")
    digits = formatted.partition(".")[0].replace(",", "").lstrip("+-")
    return formatted.replace(",", " " if len(digits) >= 5 else "")


def count_label(count: int | None) -> str:
    return number_label(count) if count is not None else "-"
