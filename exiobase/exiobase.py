import pymrio

exio = pymrio.parse_exiobase3(path="IOT_2024_pxp.zip")


# print(exio.meta)                 # versie en herkomst
# print(exio.get_regions())
# print(exio.get_sectors())
# exts = exio.air_emissions
# for naam in exts:
#     print(naam)
# print(exio.unit.head())          # monetaire eenheid (M.EUR)

exio.calc_all()

# 1. Zoek de GHG-rij (de naam verschilt per versie)
print(exio.get_extensions())
ghg_rows = [r for r in exio.impact.M.index if "GWP100" in r]
print(ghg_rows)
ghg = ghg_rows[0]                       # controleer of dit de juiste is

M_ghg = exio.impact.M.loc[ghg]         # kg CO2e per miljoen EUR, index (region, sector)

# 2. Inkoopmix van de NL-zorgsector
zorg = [s for s in exio.get_sectors() if "Health" in s]
print(zorg)                             # meestal 'Health and social work services (85)'
inkoop = exio.Z[("NL", zorg[0])]        # wat NL-zorg koopt, per (regio, product)

aandeel = inkoop / inkoop.groupby(level="sector").transform("sum")

# 3. Gewogen emissiefactor per product, omgerekend naar kg CO2e per EUR
ef = (M_ghg * aandeel).groupby(level="sector").sum() / 1e6
ef = ef.dropna().sort_values(ascending=False)

# Alleen producten die de zorg echt inkoopt, met hun inkoopvolume
volume = inkoop.groupby(level="sector").sum()
resultaat = pd.DataFrame({"kgCO2e_per_EUR": ef, "inkoop_MEUR": volume})
resultaat = resultaat[resultaat.inkoop_MEUR > 0].sort_values("inkoop_MEUR", ascending=False)
print(resultaat.head(30))
resultaat.to_excel("EF_zorg_NL_2022.xlsx")
