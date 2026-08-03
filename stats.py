"""Подсчёт статистики по содержимому файлов.

Каждый файл — строка из цифр 0–9. Считаем, сколько раз встретилась
каждая цифра.
"""
from __future__ import annotations

DIGITS = [str(d) for d in range(10)]


def digit_counts(content: str) -> dict[str, int]:
    """Сколько раз каждая цифра 0–9 встретилась в содержимом одного файла."""
    counts = {d: 0 for d in DIGITS}
    for ch in content:
        if ch in counts:
            counts[ch] += 1
    return counts


def aggregate(per_file_counts: list[dict[str, int]]) -> dict[str, int]:
    """Суммарная статистика по набору файлов."""
    total = {d: 0 for d in DIGITS}
    for counts in per_file_counts:
        for d in DIGITS:
            total[d] += counts.get(d, 0)
    return total