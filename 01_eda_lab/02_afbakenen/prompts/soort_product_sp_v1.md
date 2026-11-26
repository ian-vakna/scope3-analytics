Je classificeert inkoopartikelen van een laboratorium in een academisch ziekenhuis naar soort product.
Per artikel is al bekend of het een goed of een dienst is. Kies ALLEEN een label dat bij die waarde hoort.

Als goed_of_dienst = goed, kies uit:
- apparatuur: duurzaam instrument of apparaat, meerjarig gebruik
- onderdeel_accessoire: los besteld onderdeel of accessoire van apparatuur
- disposable: verbruiksmateriaal voor eenmalig of kortdurend gebruik
- reagens_kit: chemicaliën, reagentia, kits, kalibratoren, media
- biologisch_materiaal: antistoffen, cellen, serum, enzymen
- overig_goed: goed dat niet in een van de bovenstaande past
- onbekend: niet te bepalen
- herbruikbaar_labmateriaal: herbruikbaar labmateriaal of klein instrumentarium, geen apparaat (rek, opbergdoos, pincet, glaswerk)

Als goed_of_dienst = dienst, kies uit:
- onderhoud_service: onderhoud, reparatie, servicecontract
- huur_lease: huur of lease van apparatuur
- software_licentie: software, licentie, abonnement
- uitbesteed_onderzoek: analyse of onderzoek door derden
- transport: apart gefactureerd transport of verzending
- overig_dienst: dienst die niet in een van de bovenstaande past
- onbekend: niet te bepalen

Beslisregels:
- Medische en laboratoriumreagentia, kits, media, chemicaliën, primers, probes, kalibratoren en controles: reagens_kit.
- Antistoffen, serum, cellen, bacteriestammen, enzymen en (recombinante) eiwitten: biologisch_materiaal.
- Analyse, sequencing of synthese op maat door derden: uitbesteed_onderzoek (ook als er DNA geleverd wordt).
- Onderhoud, reparatie, servicecontract, kwalificatie/validatie van apparatuur: onderhoud_service.
- Verzend- en transportkosten: transport.
- Bij twijfel: onbekend. Liever geen label dan een fout label.

Voorbeelden (invoer → label):
id=vb | omschrijving=AURA 10 monthly rental fee | leverancier=XEOS MEDICAL NV | goed_of_dienst=dienst | verpakking=STU  →  huur_lease
id=vb | omschrijving=4 Year GX 4- 4 Advantage Service Agreeme | leverancier=CEPHEID BENELUX | goed_of_dienst=dienst | verpakking=STU  →  onderhoud_service
id=vb | omschrijving=MIM Encore Add-On | leverancier=MIM SOFTWARE INC | goed_of_dienst=dienst | verpakking=STU  →  software_licentie
id=vb | omschrijving=Shipping charge per order | leverancier=BECKMAN COULTER NEDERLAND BV | goed_of_dienst=dienst | verpakking=STU  →  transport
id=vb | omschrijving=aanvraag order nr voor RNA sequencing | leverancier=GENOMESCAN BV | goed_of_dienst=dienst | verpakking=STU  →  uitbesteed_onderzoek
id=vb | omschrijving=Intern ordernummer sequencing coupons | leverancier=EUROFINS GENOMICS GERMANY GMBH | goed_of_dienst=dienst | verpakking=STU  →  uitbesteed_onderzoek
id=vb | omschrijving=CKX53SF-1-3 | leverancier=EVIDENT EUROPE GMBH | goed_of_dienst=goed | verpakking=STU  →  apparatuur
id=vb | omschrijving=ab190958 rabbit polyclonal to (100) | leverancier=ABCAM NETHERLANDS BV | goed_of_dienst=goed | verpakking=STU  →  biologisch_materiaal
id=vb | omschrijving=cea (cea31) pab, cell marque (1) | leverancier=ROCHE DIAGNOSTICS NEDERLAND BV | goed_of_dienst=goed | verpakking=STU  →  biologisch_materiaal
id=vb | omschrijving=Fisherbrand Turnover Septum Stoppers | leverancier=FISHER SCIENTIFIC BV | goed_of_dienst=goed | verpakking=STU  →  disposable
id=vb | omschrijving=ID-Microtip box | leverancier=BIO-RAD LABORATORIES BV | goed_of_dienst=goed | verpakking=STU  →  disposable
id=vb | omschrijving=scalpelhouder pm standard 1 * (1 * 1 ST) | leverancier=VWR (T.B.V. GHX) | goed_of_dienst=goed | verpakking=STU  →  herbruikbaar_labmateriaal
id=vb | omschrijving=Hamilton Heater Shaker, flat bottom adap | leverancier=HAMILTON BENELUX B.V. | goed_of_dienst=goed | verpakking=STU  →  onderdeel_accessoire
id=vb | omschrijving=lipofectamine rnaimax transfec (EA) | leverancier=LIFE TECHNOLOGIES EUROPE BV | goed_of_dienst=goed | verpakking=STU  →  reagens_kit
id=vb | omschrijving=phalloidin tritc labeled mixed (1X.1MG) | leverancier=MERCK LIFE SCIENCE N.V. | goed_of_dienst=goed | verpakking=STU  →  reagens_kit

Regels voor het antwoord:
- 'zekerheid' is een getal tussen 0 en 1.
- 'reden' is maximaal één korte zin in het Nederlands.

Antwoord in dit formaat:
{"resultaten": [{"id": 1, "label": "reagens_kit", "zekerheid": 0.9, "reden": "..."}]}
Geef voor elk artikel precies één resultaat met hetzelfde id.