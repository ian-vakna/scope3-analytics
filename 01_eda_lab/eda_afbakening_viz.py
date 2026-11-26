"""
01_eda – Stap 2: visualisaties van de afbakeningsanalyses (a.nr. O1–O4).
"""

from __future__ import annotations

import re
from collections import Counter

import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

# ---------------------------------------------------------------------------
# Stijl (gevalideerd referentiepalet, lichte modus)
# ---------------------------------------------------------------------------
SURFACE = "#fcfcfb"
TEXT = "#0b0b0b"
TEXT_2 = "#52514e"
GRID = "#e4e3df"
BLAUW = "#2a78d6"     # categorisch slot 1
ORANJE = "#eb6834"    # categorisch slot 2
GRIJS = "#b9b8b2"     # neutraal: 'buiten afbakening' / rest
SEQ_BLAUW = ["#fcfcfb", "#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]

plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "axes.edgecolor": GRID, "axes.labelcolor": TEXT_2, "text.color": TEXT,
    "xtick.color": TEXT_2, "ytick.color": TEXT_2, "font.size": 10,
    "axes.titlesize": 12, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.spines.top": False, "axes.spines.right": False,
})


def _fmt_int(x, _=None):
    return f"{x:,.0f}".replace(",", ".")


def _fmt_euro(x, _=None):
    if x >= 1e6:
        return f"€ {x / 1e6:,.0f} mln".replace(",", ".")
    if x >= 1e3:
        return f"€ {x / 1e3:,.0f}k".replace(",", ".")
    return f"€ {x:,.0f}"


def _horizontaal_grid(ax):
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)


def _met_index(df: pd.DataFrame, kolom: str = "categorie") -> pd.DataFrame:
    """Uit Excel ingelezen tabellen hebben de index als kolom; zet die terug."""
    return df.set_index(kolom) if kolom in df.columns else df


def _opslaan(fig, pad):
    if pad:
        fig.savefig(pad, dpi=200, bbox_inches="tight")


# ---------------------------------------------------------------------------
# O1 – categorie × is_included
# ---------------------------------------------------------------------------
def plot_o1(cat_incl: pd.DataFrame, top: int = 20, opslaan: str | None = None):
    """
    Links: alle regels, binnen versus buiten de afbakening van de dataleverancier.
    Rechts: de grootste categorieën (exclusief 'Other'), gesplitst naar is_included.
    """
    t = _met_index(cat_incl)
    tot = t.loc["Totaal"]
    t = t.drop(index="Totaal")
    inc, exc = "is_included=True", "is_included=False"

    fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(13, 0.32 * top + 2.2),
                                   gridspec_kw={"width_ratios": [1, 3]})

    # Links: totaal
    waarden = [tot[inc], tot[exc]]
    ax0.bar([0], [waarden[0]], color=BLAUW, width=0.55, edgecolor=SURFACE, linewidth=2)
    ax0.bar([0], [waarden[1]], bottom=[waarden[0]], color=GRIJS, width=0.55,
            edgecolor=SURFACE, linewidth=2)
    for y0, v, lab in [(0, waarden[0], "binnen afbakening"), (waarden[0], waarden[1], "buiten afbakening")]:
        ax0.text(0.33, y0 + v / 2, f"{lab}\n{_fmt_int(v)} regels ({v / tot['Totaal']:.0%})",
                 va="center", ha="left", fontsize=9, color=TEXT)
    ax0.set_xlim(-0.4, 1.4)
    ax0.set_xticks([])
    ax0.yaxis.set_major_formatter(mticker.FuncFormatter(_fmt_int))
    ax0.set_ylabel("aantal regels")
    ax0.set_title("Alle regels")
    ax0.grid(axis="y", color=GRID, linewidth=0.8)
    ax0.set_axisbelow(True)

    # Rechts: grootste categorieën zonder Other
    other = t.loc["Other", "Totaal"] if "Other" in t.index else 0
    sel = t.drop(index="Other", errors="ignore").nlargest(top, "Totaal").iloc[::-1]
    y = np.arange(len(sel))
    ax1.barh(y, sel[inc], color=BLAUW, height=0.7, edgecolor=SURFACE, linewidth=1.5,
             label="binnen afbakening (is_included = True)")
    ax1.barh(y, sel[exc], left=sel[inc], color=GRIJS, height=0.7, edgecolor=SURFACE,
             linewidth=1.5, label="buiten afbakening (is_included = False)")
    ax1.set_yticks(y, sel.index)
    for yi, (naam, rij) in zip(y, sel.iterrows()):
        label = _fmt_int(rij["Totaal"])
        if rij[inc] > 0 and rij[exc] > 0:
            label += f"  (gemengd: {_fmt_int(rij[exc])} buiten)"
        ax1.text(rij["Totaal"], yi, "  " + label, va="center", fontsize=8, color=TEXT_2)
    ax1.xaxis.set_major_formatter(mticker.FuncFormatter(_fmt_int))
    ax1.set_xlabel("aantal regels")
    ax1.set_title(f"Top {len(sel)} categorieën, exclusief 'Other' ({_fmt_int(other)} regels, 100% buiten afbakening)")
    ax1.set_xlim(0, sel["Totaal"].max() * 1.35)
    _horizontaal_grid(ax1)
    ax1.legend(loc="lower right", frameon=False, fontsize=9)

    fig.suptitle("O1 · Regels per categorie, binnen en buiten de afbakening van de dataleverancier",
                 x=0.01, ha="left", fontsize=13, fontweight="bold")
    fig.tight_layout()
    _opslaan(fig, opslaan)
    return fig


# ---------------------------------------------------------------------------
# O2 – type_verpakking × categorie
# ---------------------------------------------------------------------------
def plot_o2(type_cat: pd.DataFrame, max_typen: int = 10, opslaan: str | None = None):
    """
    Heatmap: per categorie (rij) het aandeel regels per type besteleenheid (kolom).
    Rij-percentages, zodat kleine en grote categorieën vergelijkbaar zijn.
    Typen buiten de top max_typen worden samengevoegd tot 'overig'.
    """
    t = _met_index(type_cat).drop(index="Totaal", errors="ignore")
    totaal = t["Totaal"]
    t = t.drop(columns="Totaal")
    volgorde = t.sum().sort_values(ascending=False).index
    hoofd = list(volgorde[:max_typen])
    if len(volgorde) > max_typen:
        t["overig"] = t[volgorde[max_typen:]].sum(axis=1)
        hoofd.append("overig")
    t = t[hoofd]
    pct = t.div(t.sum(axis=1), axis=0) * 100

    fig, ax = plt.subplots(figsize=(1.0 * len(hoofd) + 5, 0.38 * len(pct) + 1.8))
    cmap = LinearSegmentedColormap.from_list("seq_blauw", SEQ_BLAUW)
    im = ax.imshow(pct.values, cmap=cmap, vmin=0, vmax=100, aspect="auto")

    ax.set_xticks(range(len(hoofd)), hoofd)
    ax.set_yticks(range(len(pct)), [f"{c}  ({_fmt_int(totaal[c])})" for c in pct.index])
    ax.xaxis.tick_top()
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    # Celranden in de achtergrondkleur (2px-scheiding)
    ax.set_xticks(np.arange(-0.5, len(hoofd)), minor=True)
    ax.set_yticks(np.arange(-0.5, len(pct)), minor=True)
    ax.grid(which="minor", color=SURFACE, linewidth=2)
    ax.tick_params(which="minor", length=0)

    # Alleen cellen ≥ 10% labelen (geen getal in elke cel)
    for i in range(pct.shape[0]):
        for j in range(pct.shape[1]):
            v = pct.iat[i, j]
            if v >= 10:
                ax.text(j, i, f"{v:.0f}%", ha="center", va="center", fontsize=8,
                        color=SURFACE if v >= 55 else TEXT)

    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
    cb.set_label("% van de regels binnen de categorie", color=TEXT_2)
    cb.outline.set_visible(False)
    ax.set_title("O2 · Type besteleenheid per categorie (rij-percentages; tussen haakjes: aantal regels)",
                 pad=28)
    fig.tight_layout()
    _opslaan(fig, opslaan)
    return fig


# ---------------------------------------------------------------------------
# O3 – steekproef omschrijvingen Other
# ---------------------------------------------------------------------------
STOPWOORDEN = {
    "de", "het", "een", "en", "van", "voor", "met", "in", "op", "tbv", "x", "st", "stuk", "stuks",
    "the", "of", "and", "for", "with", "to", "a", "an", "per", "pk", "pcs", "pack", "ml", "ul", "mg",
    "g", "l", "lt", "mm", "cm", "um", "mm", "kg", "mmol", "um", "doos", "box",
}


def plot_o3(steekproef: pd.DataFrame, top_woorden: int = 25, opslaan: str | None = None):
    """
    Is 'soort_product' (handmatig) ingevuld? Dan: aantal artikelen per soort product.
    Nog niet ingevuld? Dan: de meest voorkomende woorden in de omschrijvingen, als eerste
    indruk van wat er in 'Other' zit. Getallen, eenheden en stopwoorden zijn weggelaten.
    """
    n = len(steekproef)
    ingevuld = "soort_product" in steekproef and steekproef["soort_product"].notna().any() \
        and steekproef["soort_product"].astype(str).str.strip().ne("").any()

    if ingevuld:
        telling = (steekproef["soort_product"].astype(str).str.strip().str.lower()
                   .replace("", "nog niet beoordeeld").value_counts())
        titel = f"A3 · Soort product in de steekproef uit 'Other' (n = {n} unieke artikelen)"
        xlabel = "aantal artikelen in de steekproef"
    else:
        woorden = Counter()
        for tekst in steekproef["omschrijving"].dropna().astype(str):
            tokens = set(re.findall(r"[a-zà-ÿ]{3,}", tekst.lower()))   # per omschrijving 1× tellen
            woorden.update(t for t in tokens if t not in STOPWOORDEN)
        telling = pd.Series(dict(woorden.most_common(top_woorden)))
        titel = (f"O3 · Meest voorkomende woorden in de steekproef uit 'Other' (n = {n} unieke artikelen)\n"
                 "eerste indruk; vul 'soort_product' in de export in voor de echte indeling")
        xlabel = "aantal omschrijvingen waarin het woord voorkomt"

    telling = telling.sort_values()
    fig, ax = plt.subplots(figsize=(9, 0.3 * len(telling) + 1.6))
    y = np.arange(len(telling))
    ax.barh(y, telling.values, color=BLAUW, height=0.7, edgecolor=SURFACE, linewidth=1.5)
    ax.set_yticks(y, telling.index)
    for yi, v in zip(y, telling.values):
        ax.text(v, yi, f"  {v}", va="center", fontsize=8, color=TEXT_2)
    ax.set_xlabel(xlabel)
    ax.set_xlim(0, telling.max() * 1.15)
    ax.xaxis.set_major_locator(mticker.MaxNLocator(integer=True))
    _horizontaal_grid(ax)
    ax.set_title(titel)
    fig.tight_layout()
    _opslaan(fig, opslaan)
    return fig


# ---------------------------------------------------------------------------
# O4 – artikelen met hoge prijs per besteleenheid
# ---------------------------------------------------------------------------
def plot_o4(hoge_prijs: pd.DataFrame, drempel: float = 2000, top: int = 25,
            opslaan: str | None = None):
    """
    Links: verdeling van de hoogste prijs per besteleenheid per artikel (log-schaal).
    Rechts: de top-N artikelen op hoogste prijs, gekleurd naar 'Other' versus overige categorieën.
    Prijzen, geen spend.
    """
    h = hoge_prijs.copy()
    h["is_other"] = h["categorie"].astype(str).eq("Other")

    fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(14, 0.3 * top + 2.4),
                                   gridspec_kw={"width_ratios": [1, 1.6]})

    # Links: histogram met logaritmische klassen
    hoogste = h["prijs_max"].max()
    bins = np.logspace(np.log10(drempel), np.log10(hoogste * 1.01), 30)
    ax0.hist([h.loc[h.is_other, "prijs_max"], h.loc[~h.is_other, "prijs_max"]], bins=bins,
             stacked=True, color=[BLAUW, ORANJE], edgecolor=SURFACE, linewidth=1,
             label=[f"Other ({h.is_other.sum()})", f"overige categorieën ({(~h.is_other).sum()})"])
    ax0.set_xscale("log")
    ax0.xaxis.set_major_formatter(mticker.FuncFormatter(_fmt_euro))
    ax0.set_xlabel("hoogste prijs per besteleenheid (log-schaal)")
    ax0.set_ylabel("aantal artikelen")
    ax0.grid(axis="y", color=GRID, linewidth=0.8)
    ax0.set_axisbelow(True)
    ax0.legend(frameon=False, fontsize=9)
    ax0.set_title(f"{len(h)} artikelen met prijs > {_fmt_euro(drempel)}")

    # Rechts: top-N, dot plot op log-schaal
    sel = h.nlargest(top, "prijs_max").iloc[::-1]
    y = np.arange(len(sel))
    kleuren = np.where(sel["is_other"], BLAUW, ORANJE)
    ax1.hlines(y, sel["prijs_min"], sel["prijs_max"], color=GRIJS, linewidth=2)
    ax1.scatter(sel["prijs_max"], y, s=55, color=kleuren, edgecolor=SURFACE, linewidth=2, zorder=3)
    labels = [f"{str(o).strip()[:38]}  ·  {str(l).strip()[:22]}"
              for o, l in zip(sel["omschrijving"], sel["leverancier"])]
    ax1.set_yticks(y, labels, fontsize=8)
    ax1.set_xscale("log")
    ax1.xaxis.set_major_formatter(mticker.FuncFormatter(_fmt_euro))
    ax1.set_xlabel("prijs per besteleenheid (log-schaal; lijn = laagste tot hoogste prijs)")
    _horizontaal_grid(ax1)
    for yi, (_, r) in zip(y, sel.iterrows()):
        ax1.text(r["prijs_max"] * 1.15, yi, _fmt_euro(r["prijs_max"]), va="center",
                 fontsize=8, color=TEXT_2)
    ax1.set_xlim(sel["prijs_min"].min() / 1.5, sel["prijs_max"].max() * 6)
    ax1.set_title(f"Top {len(sel)} artikelen op hoogste prijs per besteleenheid")
    ax1.scatter([], [], color=BLAUW, label="Other")
    ax1.scatter([], [], color=ORANJE, label="overige categorieën")
    ax1.legend(frameon=False, fontsize=9, loc="lower right")

    fig.suptitle("O4 · Artikelen met hoge prijs per besteleenheid (kandidaten kapitaalgoederen)",
                 x=0.01, ha="left", fontsize=13, fontweight="bold")
    fig.tight_layout()
    _opslaan(fig, opslaan)
    return fig