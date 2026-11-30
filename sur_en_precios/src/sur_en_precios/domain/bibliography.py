"""Verified 4-group academic bibliography registry with strict provenance labels.

Enforces zero-hallucination citation discipline for works by Mag. Marina Yolanda
Mansilla, sources directly verified inside her readable open-access texts, the
empirical microeconomics & intra-month pricing canon, and an explicit registry
of unverified local documents (plus homonym disambiguation).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

__all__ = [
    "BibliographyEntry",
    "GROUP1_MANSILLA_PRIMARY_VERIFIED",
    "GROUP2_MANSILLA_INDEXED_PENDING_PDF",
    "GROUP3_MICROECONOMICS_AND_INTRA_MONTH_CANON",
    "GROUP4_UNVERIFIED_LOCAL_GAPS_ES",
    "HOMONYM_WARNING_ES",
]


@dataclass(frozen=True)
class BibliographyEntry:
    cite_key: str
    apa_reference: str
    provenance_note_es: str


GROUP1_MANSILLA_PRIMARY_VERIFIED: Tuple[BibliographyEntry, ...] = (
    BibliographyEntry(
        cite_key="mansilla_garcia_2007",
        apa_reference=(
            "Mansilla, M., & García, P. S. (2007). *La lógica de la inclusión: pobreza y "
            "derechos sociales*. XXVI Congreso de la Asociación Latinoamericana de Sociología "
            "(ALAS), Guadalajara. Acta Académica. https://www.aacademica.org/000-066/472"
        ),
        provenance_note_es="Publicación propia de Mag. Marina Mansilla — PDF completo de acceso abierto descargado y verificado.",
    ),
    BibliographyEntry(
        cite_key="lo_vuolo_2004",
        apa_reference=(
            "Lo Vuolo, R., Barbeito, A., Pautassi, L., & Rodríguez Enríquez, C. (2004). "
            "*La pobreza... de la política contra la pobreza*. Buenos Aires: CIEPP / Miño y Dávila."
        ),
        provenance_note_es="Fuente citada directamente en la Bibliografía (p. 7) de Mansilla y García (2007) — verificada sobre PDF.",
    ),
    BibliographyEntry(
        cite_key="deleuze_guattari_1980",
        apa_reference=(
            "Deleuze, G., & Guattari, F. (1980). *Mille plateaux*. París: Les Éditions de Minuit."
        ),
        provenance_note_es="Fuente citada directamente en Mansilla y García (2007, pp. 2–3 y Bibliografía p. 7) — verificada sobre PDF.",
    ),
    BibliographyEntry(
        cite_key="rajchman_2000",
        apa_reference=(
            "Rajchman, J. (2000). *The Deleuze Connections*. Boston: MIT Press."
        ),
        provenance_note_es="Fuente citada directamente en Mansilla y García (2007, pp. 2–3 y Bibliografía p. 7) — verificada sobre PDF.",
    ),
    BibliographyEntry(
        cite_key="mansilla_2023",
        apa_reference=(
            "Mansilla, M. (2023 [ponencia 2022]). Sentencias judiciales y formación discursiva: "
            "entre lo dicho y lo decible sobre los derechos económicos, sociales y culturales. En "
            "*XXII Congreso Nacional y XII Latinoamericano de Sociología Jurídica* (pp. 58–69). "
            "Facultad de Ciencias Jurídicas y Sociales, Universidad Nacional de La Plata (SEDICI). "
            "https://sedici.unlp.edu.ar/handle/10915/165708"
        ),
        provenance_note_es="Publicación propia de Mag. Marina Mansilla — registro oficial OAI-PMH de SEDICI-UNLP verificado (CC BY-NC-SA 4.0).",
    ),
    BibliographyEntry(
        cite_key="abramovich_courtis_2006",
        apa_reference=(
            "Abramovich, V., & Courtis, C. (2006). *El umbral de la ciudadanía: el significado "
            "de los derechos sociales en el estado social constitucional*. Buenos Aires: Editores del Puerto."
        ),
        provenance_note_es="Fuente citada textualmente (p. 9) en el registro oficial SEDICI-UNLP de Mansilla (2023 [2022]).",
    ),
    BibliographyEntry(
        cite_key="holmes_sunstein_2011",
        apa_reference=(
            "Holmes, S., & Sunstein, C. R. (2011). *El costo de los derechos: por qué la libertad "
            "depende de los impuestos*. Buenos Aires: Siglo XXI Editores."
        ),
        provenance_note_es="Fuente citada textualmente en el registro oficial SEDICI-UNLP de Mansilla (2023 [2022]).",
    ),
    BibliographyEntry(
        cite_key="pisarello_2009",
        apa_reference=(
            "Pisarello, G. (2009). *Los derechos sociales como derechos justiciables: potencialidades "
            "y límites*. [Obra citada como «Pisarello (2009:4)» en el registro oficial SEDICI de Mansilla, 2023]."
        ),
        provenance_note_es="Fuente citada textualmente («Pisarello, 2009:4») en el registro oficial SEDICI-UNLP de Mansilla (2023 [2022]).",
    ),
)

GROUP2_MANSILLA_INDEXED_PENDING_PDF: Tuple[BibliographyEntry, ...] = (
    BibliographyEntry(
        cite_key="mansilla_2009",
        apa_reference=(
            "Mansilla, M. (2009). *¿Qué dice Su Señoría?... con la letra de los derechos. Acceso a "
            "la Justicia, Igualdad y Derechos Sociales. Perspectivas para el activismo judicial*. "
            "XXVII Congreso de la Asociación Latinoamericana de Sociología (ALAS) y VIII Jornadas "
            "de Sociología de la Universidad de Buenos Aires, Buenos Aires."
        ),
        provenance_note_es="Indexado públicamente en Acta Académica; sus referencias internas no se listan como verificadas hasta disponer del PDF completo.",
    ),
    BibliographyEntry(
        cite_key="mansilla_2016",
        apa_reference=(
            "Mansilla, M. (2016). *Crédito a la igualdad. Capital social global y derecho de acceso "
            "a la justicia*. IX Jornadas de Sociología de la Universidad Nacional de La Plata "
            "(FaHCE, Ensenada; ISSN 2250-8465)."
        ),
        provenance_note_es=(
            "Indexado públicamente en Memoria Académica FaHCE-UNLP (aborda capital social global y "
            "distribución de recursos materiales/simbólicos); sus citas internas quedan pendientes de verificación directa sobre PDF."
        ),
    ),
)

GROUP3_MICROECONOMICS_AND_INTRA_MONTH_CANON: Tuple[BibliographyEntry, ...] = (
    BibliographyEntry(
        cite_key="agrawal_1993",
        apa_reference="Agrawal, J., Grimm, P. E., & Srinivasan, N. (1993). Quantity surcharges on groceries. *The Journal of Consumer Affairs*, *27*(2), 335–356. https://doi.org/10.1111/j.1745-6606.1993.tb00752.x",
        provenance_note_es="Literatura empírica verificada (sobrecargos por cantidad).",
    ),
    BibliographyEntry(
        cite_key="aguiar_hurst_2007",
        apa_reference="Aguiar, M., & Hurst, E. (2007). Life-cycle prices and production. *American Economic Review*, *97*(5), 1533–1559. https://doi.org/10.1257/aer.97.5.1533",
        provenance_note_es="Literatura empírica verificada (intensidad de búsqueda y tiempo doméstico).",
    ),
    BibliographyEntry(
        cite_key="allcott_2019",
        apa_reference="Allcott, H., Diamond, R., Dubé, J.-P., Handbury, J., Rahkovsky, I., & Schnell, M. (2019). Food deserts and the causes of nutritional inequality. *The Quarterly Journal of Economics*, *134*(4), 1793–1844. https://doi.org/10.1093/qje/qjz015",
        provenance_note_es="Literatura empírica verificada (geografía del acceso alimentario).",
    ),
    BibliographyEntry(
        cite_key="argente_lee_2021",
        apa_reference="Argente, D., & Lee, M. (2021). Cost of living inequality during the Great Recession. *Journal of the European Economic Association*, *19*(2), 913–952. https://doi.org/10.1093/jeea/jvaa018",
        provenance_note_es="Literatura empírica verificada (desigualdad inflacionaria por estrato).",
    ),
    BibliographyEntry(
        cite_key="cameron_2011",
        apa_reference="Cameron, A. C., Gelbach, J. B., & Miller, D. L. (2011). Robust inference with multiway clustering. *Journal of Business & Economic Statistics*, *29*(2), 238–249. https://doi.org/10.1198/jbes.2010.07136",
        provenance_note_es="Referencia econométrica de errores estándar agrupados bidireccionales (fecha × artículo).",
    ),
    BibliographyEntry(
        cite_key="cavallo_2017",
        apa_reference="Cavallo, A. (2017). Are online and offline prices similar? Evidence from large multi-channel retailers. *American Economic Review*, *107*(1), 283–303. https://doi.org/10.1257/aer.20160542",
        provenance_note_es="Literatura empírica verificada (validez de precios digitales minoristas, incluida Argentina).",
    ),
    BibliographyEntry(
        cite_key="cavallo_rigobon_2016",
        apa_reference="Cavallo, A., & Rigobon, R. (2016). The Billion Prices Project: Using online prices for measurement and research. *Journal of Economic Perspectives*, *30*(2), 151–178. https://doi.org/10.1257/jep.30.2.151",
        provenance_note_es="Literatura empírica verificada (precios de alta frecuencia).",
    ),
    BibliographyEntry(
        cite_key="dellavigna_gentzkow_2019",
        apa_reference="DellaVigna, S., & Gentzkow, M. (2019). Uniform pricing in U.S. retail chains. *The Quarterly Journal of Economics*, *134*(4), 2011–2084. https://doi.org/10.1093/qje/qjz019",
        provenance_note_es="Literatura empírica verificada (fijación uniforme intrarred).",
    ),
    BibliographyEntry(
        cite_key="engel_1857",
        apa_reference="Engel, E. (1857). Die Productions- und Consumtionsverhältnisse des Königreichs Sachsen. *Zeitschrift des Statistischen Bureaus des Königlich Sächsischen Ministeriums des Innern*, (8–9), 1–54.",
        provenance_note_es="Referencia clásica de estructura del gasto doméstico.",
    ),
    BibliographyEntry(
        cite_key="goldin_2022",
        apa_reference="Goldin, J., Homonoff, T., & Meckel, K. (2022). Issuance and incidence: SNAP benefit cycles and grocery prices. *American Economic Journal: Economic Policy*, *14*(1), 152–178. https://doi.org/10.1257/pol.20190777",
        provenance_note_es="DOI verificado vía Crossref (ciclos intramensuales de cobro y precios de supermercados).",
    ),
    BibliographyEntry(
        cite_key="griffith_2009",
        apa_reference="Griffith, R., Leibtag, E., Leicester, A., & Nevo, A. (2009). Consumer shopping behavior: How much do consumers save? *Journal of Economic Perspectives*, *23*(2), 99–120. https://doi.org/10.1257/jep.23.2.99",
        provenance_note_es="Literatura empírica verificada (cuantificación de estrategias de compra).",
    ),
    BibliographyEntry(
        cite_key="hastings_washington_2010",
        apa_reference="Hastings, J., & Washington, E. (2010). The first of the month effect: Consumer behavior and store responses. *American Economic Journal: Economic Policy*, *2*(2), 142–162. https://doi.org/10.1257/pol.2.2.142",
        provenance_note_es="DOI verificado vía Crossref (efecto primer día del mes y respuesta de precios minoristas).",
    ),
    BibliographyEntry(
        cite_key="houthakker_1957",
        apa_reference="Houthakker, H. S. (1957). An international comparison of household expenditure patterns, commemorating the centenary of Engel's Law. *Econometrica*, *25*(4), 532–551. https://doi.org/10.2307/1905382",
        provenance_note_es="Literatura empírica verificada.",
    ),
    BibliographyEntry(
        cite_key="indec_2016",
        apa_reference="Instituto Nacional de Estadística y Censos. (2016). *La medición de la pobreza y la indigencia en la Argentina* (Metodología INDEC N° 22). INDEC. https://www.indec.gob.ar/ftp/cuadros/sociedad/EPH_metodologia_22_pobreza.pdf",
        provenance_note_es="Marco estadístico oficial argentino.",
    ),
    BibliographyEntry(
        cite_key="indec_2019a",
        apa_reference="Instituto Nacional de Estadística y Censos. (2019a). *Encuesta Nacional de Gastos de los Hogares 2017-2018: Informe de gastos* (ISBN 978-950-896-563-9). INDEC.",
        provenance_note_es="Marco estadístico oficial argentino (ENGHo).",
    ),
    BibliographyEntry(
        cite_key="indec_2019b",
        apa_reference="Instituto Nacional de Estadística y Censos. (2019b). *Metodología del Índice de precios al consumidor (IPC). Base diciembre 2016=100* (Metodología INDEC N° 32; ISBN 978-950-896-558-5). INDEC.",
        provenance_note_es="Marco estadístico oficial argentino (IPC).",
    ),
    BibliographyEntry(
        cite_key="imf_2020",
        apa_reference="International Monetary Fund, International Labour Organization, Organisation for Economic Co-operation and Development, Statistical Office of the European Union, United Nations Economic Commission for Europe, & World Bank. (2020). *Consumer price index manual: Concepts and methods*. International Monetary Fund. https://doi.org/10.5089/9781484354841.069",
        provenance_note_es="Estándar internacional de índices elementales (índice de Jevons / media geométrica).",
    ),
    BibliographyEntry(
        cite_key="jaravel_2019",
        apa_reference="Jaravel, X. (2019). The unequal gains from product innovations: Evidence from the U.S. retail sector. *The Quarterly Journal of Economics*, *134*(2), 715–783. https://doi.org/10.1093/qje/qjy031",
        provenance_note_es="Literatura empírica verificada.",
    ),
    BibliographyEntry(
        cite_key="kaplan_menzio_2015",
        apa_reference="Kaplan, G., & Menzio, G. (2015). The morphology of price dispersion. *International Economic Review*, *56*(4), 1165–1206. https://doi.org/10.1111/iere.12134",
        provenance_note_es="Literatura empírica verificada (morfología de la dispersión de precios).",
    ),
    BibliographyEntry(
        cite_key="kaplan_schulhofer_2017",
        apa_reference="Kaplan, G., & Schulhofer-Wohl, S. (2017). Inflation at the household level. *Journal of Monetary Economics*, *91*, 19–38. https://doi.org/10.1016/j.jmoneco.2017.08.002",
        provenance_note_es="Literatura empírica verificada (inflación heterogénea a nivel hogar).",
    ),
    BibliographyEntry(
        cite_key="kunreuther_1973",
        apa_reference="Kunreuther, H. (1973). Why the poor may pay more for food: Theoretical and empirical evidence. *The Journal of Business*, *46*(3), 368–383. https://doi.org/10.1086/295546",
        provenance_note_es="Literatura empírica verificada (penalización por tamaño de envase).",
    ),
    BibliographyEntry(
        cite_key="mendoza_2011",
        apa_reference="Mendoza, R. U. (2011). Why do the poor pay more? Exploring the poverty penalty concept. *Journal of International Development*, *23*(1), 1–28. https://doi.org/10.1002/jid.1504",
        provenance_note_es="Literatura empírica verificada (*poverty penalty*).",
    ),
    BibliographyEntry(
        cite_key="orhun_palazzolo_2019",
        apa_reference="Orhun, A. Y., & Palazzolo, M. (2019). Frugality is hard to afford. *Journal of Marketing Research*, *56*(1), 1–17. https://doi.org/10.1177/0022243718821660",
        provenance_note_es="Literatura empírica verificada (restricción de liquidez, compra por volumen y temporalidad).",
    ),
    BibliographyEntry(
        cite_key="res_12_2016",
        apa_reference="Secretaría de Comercio. (2016, 15 de febrero). *Resolución 12/2016: Créase el Sistema Electrónico de Publicidad de Precios Argentinos (SEPA)*. Boletín Oficial de la República Argentina, N° 33.316.",
        provenance_note_es="Normativa oficial argentina (SEPA).",
    ),
    BibliographyEntry(
        cite_key="res_4_2025",
        apa_reference="Secretaría de Industria y Comercio. (2025, enero). *Resolución 4/2025: Exhibición de precios y precio por unidad de medida (deroga Resolución 7/2002)*. Boletín Oficial de la República Argentina.",
        provenance_note_es="Normativa oficial argentina (precio por unidad de medida).",
    ),
    BibliographyEntry(
        cite_key="sorensen_2000",
        apa_reference="Sorensen, A. T. (2000). Equilibrium price dispersion in retail markets for prescription drugs. *Journal of Political Economy*, *108*(4), 833–862. https://doi.org/10.1086/316103",
        provenance_note_es="Literatura empírica verificada.",
    ),
    BibliographyEntry(
        cite_key="stigler_1961",
        apa_reference="Stigler, G. J. (1961). The economics of information. *Journal of Political Economy*, *69*(3), 213–225. https://doi.org/10.1086/258464",
        provenance_note_es="Referencia clásica de búsqueda de precios.",
    ),
    BibliographyEntry(
        cite_key="widrick_1979",
        apa_reference="Widrick, S. M. (1979). Measurement of incidents of quantity surcharge among selected grocery products. *The Journal of Consumer Affairs*, *13*(1), 99–107. https://doi.org/10.1111/j.1745-6606.1979.tb00131.x",
        provenance_note_es="Literatura empírica verificada (sobrecargos por cantidad).",
    ),
)

GROUP4_UNVERIFIED_LOCAL_GAPS_ES: Tuple[str, ...] = (
    "Proyecto de investigación FCE-UNPSJB (Sede Trelew) «Estrategias de consumo y posición social de hogares en Trelew» (Dir. Mag. Marina Yolanda Mansilla): el documento de formulación y su lista bibliográfica interna no se encuentran publicados en texto completo de acceso abierto en línea; sus fuentes específicas quedan registradas como pendientes de provisión documental local para evitar atribuciones no verificadas.",
    "Antecedente UNPSJB Sede Trelew «¿Comemos lo que queremos o comemos lo que podemos? Estrategias de consumo alimentario de los hogares en situación de pobreza de la ciudad de Trelew» (Dir. Lic. Stella Maris Miguel, con participación de Mag. Marina Mansilla) y programas analíticos de cátedra de Sociología (FCE/FHCS-UNPSJB): pendientes de verificación directa sobre documentos institucionales locales.",
    "Ponencias públicamente indexadas de Mag. Marina Mansilla cuyo texto completo PDF no pudo recuperarse directamente en esta corrida (Mansilla, 2009 en ALAS/UBA y Mansilla, 2016 en IX Jornadas de Sociología UNLP): sus citas internas (p. ej., referencias a Pierre Bourdieu o teorías de la justicia) no se incorporan como citas secundarias hasta verificar el PDF original.",
)

HOMONYM_WARNING_ES: str = (
    "Advertencia de homonimia documental: durante la auditoría bibliográfica se detectó la "
    "existencia de un investigador homónimo, Héctor Mansilla (Universidad Nacional de Córdoba / "
    "UNVM, autor de «Consumos culturales, clases y reproducción social», ALAS 2009). Sus "
    "publicaciones fueron explícitamente excluidas para evitar confusiones con la obra de la "
    "Mag. Marina Yolanda Mansilla (UNPSJB, Sede Trelew)."
)
