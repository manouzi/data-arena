"""Calendrier du monde simulé : jours ouvrés, jours de livraison, jours fériés, fuseau horaire.

Conventions internes du moteur :
- le temps est compté en **minutes locales** depuis le début de la simulation (00:00 du premier jour) ;
- un jour d'index ``d`` couvre les minutes ``[d*1440, (d+1)*1440)`` ;
- les horodatages UTC ne sont calculés qu'à l'écriture des tables (heure d'été/hiver du pays fictif).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np


def easter(year: int) -> dt.date:
    """Date de Pâques (algorithme grégorien anonyme)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month = (h + l_ - 7 * m + 114) // 31
    day = ((h + l_ - 7 * m + 114) % 31) + 1
    return dt.date(year, month, day)


def _last_sunday(year: int, month: int) -> dt.date:
    d = dt.date(year, month + 1, 1) - dt.timedelta(days=1) if month < 12 else dt.date(year, 12, 31)
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


@dataclass
class Calendar:
    """Calendrier vectorisé sur l'horizon simulé."""

    start: dt.date
    n_days: int
    dates: np.ndarray          # datetime64[D]
    dow: np.ndarray            # 0 = lundi … 6 = dimanche
    is_holiday: np.ndarray     # bool
    holiday_name: list         # str | None par jour
    is_working: np.ndarray     # lun–ven hors fériés (promesses, expéditions B2B)
    is_delivery: np.ndarray    # lun–sam hors fériés (tournées de livraison)
    is_saturday_open: np.ndarray  # samedi ouvert (équipe du matin réduite)
    utc_offset_min: np.ndarray    # décalage local − UTC (minutes) de chaque jour, à 12:00 locale
    next_working: np.ndarray      # index du premier jour ouvré >= d (n_days si aucun)
    working_rank: np.ndarray      # rang cumulé des jours ouvrés (jour ouvré k -> k)
    working_days_idx: np.ndarray  # index des jours ouvrés
    delivery_rank: np.ndarray
    delivery_days_idx: np.ndarray
    month_index: np.ndarray       # 0..n_mois-1
    months: list                  # "YYYY-MM"

    @classmethod
    def build(cls, start: str | dt.date, end: str | dt.date, holidays: list[dict], tz: dict) -> "Calendar":
        s = dt.date.fromisoformat(str(start))
        e = dt.date.fromisoformat(str(end))
        # marge de 40 jours après la fin : promesses et livraisons au-delà de l'horizon
        n = (e - s).days + 1 + 40
        dates = np.arange(np.datetime64(s, "D"), np.datetime64(s, "D") + np.timedelta64(n, "D"))
        dow = ((dates.astype(np.int64) + 3) % 7).astype(np.int8)  # 1970-01-01 = jeudi
        hol = np.zeros(n, dtype=bool)
        names: list = [None] * n
        years = range(s.year, (s + dt.timedelta(days=n)).year + 1)
        for y in years:
            for h in holidays:
                if "md" in h:
                    mm, dd = map(int, h["md"].split("-"))
                    day = dt.date(y, mm, dd)
                else:
                    day = easter(y) + dt.timedelta(days=int(h["easter_offset"]))
                i = (day - s).days
                if 0 <= i < n:
                    hol[i] = True
                    names[i] = h["name"]
        is_working = (dow < 5) & ~hol
        is_delivery = (dow < 6) & ~hol
        is_sat = (dow == 5) & ~hol
        # fuseau : heure d'hiver / heure d'été (dernier dimanche de mars -> dernier dimanche d'octobre)
        off = np.full(n, tz.get("std_offset_min", 60), dtype=np.int64)
        for y in years:
            a = np.datetime64(_last_sunday(y, 3))
            b = np.datetime64(_last_sunday(y, 10))
            off[(dates >= a) & (dates < b)] = tz.get("dst_offset_min", 120)
        nw = np.full(n + 1, n, dtype=np.int64)
        for i in range(n - 1, -1, -1):
            nw[i] = i if is_working[i] else nw[i + 1]
        wr = np.cumsum(is_working) - 1
        dr = np.cumsum(is_delivery) - 1
        ym = dates.astype("datetime64[M]")
        m0 = ym[0]
        midx = (ym - m0).astype(np.int64)
        months = [str(m0 + np.timedelta64(k, "M")) for k in range(int(midx[-1]) + 1)]
        return cls(s, n, dates, dow, hol, names, is_working, is_delivery, is_sat, off, nw[:n],
                   wr, np.flatnonzero(is_working), dr, np.flatnonzero(is_delivery), midx, months)

    def day_of(self, date: str | dt.date) -> int:
        return (dt.date.fromisoformat(str(date)) - self.start).days

    def add_working_days(self, day_idx: np.ndarray, k: np.ndarray | int) -> np.ndarray:
        """Jour ouvré situé k jours ouvrés après ``day_idx`` (supposé ouvré)."""
        r = self.working_rank[day_idx] + k
        r = np.clip(r, 0, len(self.working_days_idx) - 1)
        return self.working_days_idx[r]

    def add_delivery_days(self, day_idx: np.ndarray, k: np.ndarray | int) -> np.ndarray:
        """Jour de livraison situé k jours de livraison après ``day_idx`` (k >= 1).

        Si ``day_idx`` n'est pas un jour de livraison, le premier jour de livraison suivant compte pour 1.
        """
        base = self.delivery_rank[day_idx]  # rang du dernier jour de livraison <= day_idx
        r = np.clip(base + k, 0, len(self.delivery_days_idx) - 1)
        return self.delivery_days_idx[r]
