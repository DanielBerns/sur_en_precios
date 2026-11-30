# Informe Periódico de Conclusiones (2026-11): Estrategias de Consumo, Dispersión Minorista y Dinámica Intramensual de Precios en las 11 Localidades del Chubut

**Capa B (Conclusiones e Interpretación Metodológica) — Estrictamente desacoplada del Paquete de Datos Congelado (Capa A)**

---

| Campo | Detalle |
| :--- | :--- |
| **Proyecto de referencia** | *«Estrategias de consumo y posición social de hogares en Trelew»* (generalizado a la provincia del Chubut, `AR-U`) |
| **Dirección académica referenciada** | Mag. Marina Yolanda Mansilla (FCE — UNPSJB, Sede Trelew) |
| **Plataforma empírica** | **Sur en Precios** (OERNP, FCE-UNPSJB) — Almacén histórico inmutable DuckDB/Parquet sin arrastre (*carry-forward* = 0 días) |
| **Período y cobertura** | <!-- DP:power.first_date=2026-10-01 -->2026-10-01 a <!-- DP:power.last_date=2026-11-27 -->2026-11-27 (<!-- DP:power.total_days=53 -->53 días frescos; <!-- DP:power.distinct_months=2 -->2 meses calendario; <!-- DP:catalog.cities_count=11 -->11 ciudades; <!-- DP:catalog.stores_count=46 -->46 sucursales) |
| **Volumen auditado** | <!-- DP:dq.total_raw_rows=18700336 -->18.700.336 observaciones brutas SEPA → <!-- DP:dq.total_clean_rows=18699583 -->18.699.583 limpias (<!-- DP:dq.excluded_rows=753 -->753 atípicos excluidos y auditados; <!-- DP:dq.corrupt_zips=53 -->53 archivos internos corruptos registrados) |
| **Paquete de Datos vinculado (Capa A)** | `../data_package/manifest.json` (Git SHA `5aa8bdb`, generado `2026-11-29T18:33:19Z`) |
| **Estado de potencia estadística** | `<!-- DP:power.status=EXPLORATORY -->EXPLORATORY` |

> **⚠️ ALERTA DE POTENCIA ESTADÍSTICA — ESTADO EXPLORATORIO:** EXPLORATORIO: 53 fechas activas en 2 meses (2 meses completos ≥26 días, 0 parciales; entre 1 y 2 réplicas por día del mes). Se requieren ≥3 meses completos para inferencia confirmatoria. Ningún resultado sobre diferencias por *día del mes* debe interpretarse como ley confirmatoria hasta acumular ≥ 3 meses calendario completos en ejecuciones periódicas sucesivas. Las conclusiones estructurales transversales (brechas entre ciudades, sustitución de marcas, fijación uniforme intrarred y *poverty penalty*) sí cuentan con alta precisión sobre los días observados.

## 1. Matriz de Veredictos Empíricos (Separación Estricta de Evidencia)

Cada hipótesis operacionalizada en la Capa A recibe un veredicto regido automáticamente por el tamaño de efecto, su significación estadística y la compuerta de potencia temporal:

| Dimensión / Hipótesis | Veredicto | Evidencia principal (Capa A) | Alcance / Resguardo |
| :--- | :--- | :--- | :--- |
| **S1. Sustitución de marcas (Líder → Económica / Agnóstica)** | **Confirmado** | Ahorro medio provincial: <!-- DP:prov.mean_s1_brand_saving_pct=28.88 -->28,88% (Canasta B) y <!-- DP:prov.mean_s1_agnostic_saving_pct=40.93 -->40,93% (mínimo agnóstico ARS/kg–L) | Evaluado estrictamente en precios de lista en las 11 ciudades (`city_monthly_summary.csv`). |
| **S2. Búsqueda multitienda acotada (2 locales vs. mejor único)** | **Confirmado (solo Nivel 1)** | Ahorro adicional medio en hubs multicanal: <!-- DP:prov.mean_s2_leader_two_store_pct=3.44 -->3,44% (Líderes) y <!-- DP:prov.mean_s2_economy_two_store_pct=7.33 -->7,33% (Económica) | N/A estructural en las 7 localidades monocadena (`La Anónima`) de Chubut. |
| **S3. Penalización por envase chico (*poverty penalty*) y *quantity surcharges*** | **Confirmado** | Mediana provincial de recargo: <!-- DP:prov.median_pp_penalty_pct=17.24 -->+17,24% sobre <!-- DP:prov.total_pp_pairs=4899 -->4899 pares ciudad-producto; inversiones (*quantity surcharges*): <!-- DP:prov.mean_qs_share_pct=9.42 -->9,42% | Detector automático misma marca/línea/subcategoría (`poverty_penalty_pairs.csv`). |
| **S4. Temporalidad (Nominal vs. Detrended; Almacenables vs. Perecederos)** | **Exploratorio (sin señal significativa)** | Descompone la ventaja nominal de anticipar compras al cobro (deriva inflacionaria) frente al residuo cíclico puro (`timing_strategies.csv`). | Almacenables (11 rubros) separados de perecederos (3 rubros). |
| **Modelo 1. Diferencias de precios de lista según día del mes (FE bidireccional)** | **Exploratorio (sin señal significativa)** | *F* = <!-- DP:econ.m1_joint_f=1.68 -->1,68, *p* = <!-- DP:econ.m1_joint_p=0.18265 -->0,1827 (*N* = <!-- DP:econ.m1_n_obs=557535 -->557.535); Friedman 11 ciudades: *p* = <!-- DP:econ.friedman_p=0.114294 -->0,1143 | Precios frescos sin arrastre; controla tendencia mensual, FE artículo-local-mes y día de semana. |
| **Modelo 2. Concentración de remarcaciones (hazard diario) por día del mes** | **Exploratorio (sin señal significativa)** | Test conjunto bloques del mes sobre tasa diaria de subas: *F* = <!-- DP:econ.m2_hike_joint_f=2.2817 -->2,28, *p* = <!-- DP:econ.m2_hike_joint_p=0.141421 -->0,1414 | Calculado sobre todas las transiciones consecutivas limpias (*t* − 1 → *t*) del catálogo provincial. |
| **Modelo 3. Ciclos de promociones SEPA (`promo1`, solo cadenas informantes)** | **Exploratorio (señal preliminar, p < 0,05)** | Incidencia *p* = <!-- DP:econ.m3_promo_inc_joint_p=0.003145 -->0,0031; Profundidad descuento *p* = <!-- DP:econ.m3_promo_depth_joint_p=0.000355 -->0,0004 | Restringido a <!-- DP:promo.reporting_chains_count=4 -->4 cadenas informantes; <!-- DP:promo.non_reporting_chains_count=5 -->5 cadenas con 0 reportes excluidas. |

## 2. Generalización Provincial: Estructura en Dos Niveles de las 11 Localidades

La extensión día a día desde Trelew hacia toda la provincia del Chubut confirma una **bifurcación estructural del mercado minorista formal**: solo **4 ciudades** (Comodoro Rivadavia, Puerto Madryn, Trelew y Rada Tilly) presentan competencia intercadena en SEPA (Nivel 1), mientras que las **7 localidades restantes** operan bajo un único informante formal (`La Anónima`, Nivel 2). La siguiente tabla sintetiza el desempeño diario promedio sobre los <!-- DP:catalog.slots_count=14 -->14 rubros homogéneos curados (<!-- DP:catalog.slot_eans_mapped=690 -->690 EANs mapeados):

| Ciudad | Nivel | Zona | Índice Censal (Chubut=100) | Canasta A Líder (ARS) | Canasta B Econ. (ARS) | Mín. Agnóstico (ARS/kg–L) | Ahorro S1 Marca | Ahorro S2 (2 locales, B) | Tasa Sust. A |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Puerto Madryn** | Tier 1 | Corredor Costero / VIRCH-Norte | <!-- DP:city.puerto_madryn.census_index=98.78 -->98.78 | <!-- DP:city.puerto_madryn.leader_ars=99115.24 -->\$99.115 | <!-- DP:city.puerto_madryn.economy_ars=71610.63 -->\$71.611 | <!-- DP:city.puerto_madryn.agnostic_ars=60340.05 -->\$60.340 | <!-- DP:city.puerto_madryn.s1_brand_saving_pct=27.74 -->27,74% | 6,81% | 0,00% |
| **Trelew** | Tier 1 | VIRCH (Valle Inferior del Río Chubut) | <!-- DP:city.trelew.census_index=98.84 -->98.84 | <!-- DP:city.trelew.leader_ars=99647.8 -->\$99.648 | <!-- DP:city.trelew.economy_ars=71420.1 -->\$71.420 | <!-- DP:city.trelew.agnostic_ars=60794.91 -->\$60.795 | <!-- DP:city.trelew.s1_brand_saving_pct=28.32 -->28,32% | 6,12% | 0,00% |
| **Gaiman** | Tier 2a | VIRCH (Valle Inferior del Río Chubut) | <!-- DP:city.gaiman.census_index=98.99 -->98.99 | <!-- DP:city.gaiman.leader_ars=102490.77 -->\$102.491 | <!-- DP:city.gaiman.economy_ars=73353.65 -->\$73.354 | <!-- DP:city.gaiman.agnostic_ars=59525.44 -->\$59.525 | <!-- DP:city.gaiman.s1_brand_saving_pct=28.42 -->28,42% | N/A (monocadena) | 0,54% |
| **Playa Unión** | Tier 2a | VIRCH (Valle Inferior del Río Chubut) | <!-- DP:city.playa_union.census_index=99.0 -->99.0 | <!-- DP:city.playa_union.leader_ars=102307.65 -->\$102.308 | <!-- DP:city.playa_union.economy_ars=72685.89 -->\$72.686 | <!-- DP:city.playa_union.agnostic_ars=59703.53 -->\$59.704 | <!-- DP:city.playa_union.s1_brand_saving_pct=28.94 -->28,94% | N/A (monocadena) | 0,67% |
| **Rawson** | Tier 2a | VIRCH (Valle Inferior del Río Chubut) | <!-- DP:city.rawson.census_index=99.05 -->99.05 | <!-- DP:city.rawson.leader_ars=102418.7 -->\$102.419 | <!-- DP:city.rawson.economy_ars=72170.35 -->\$72.170 | <!-- DP:city.rawson.agnostic_ars=59621.01 -->\$59.621 | <!-- DP:city.rawson.s1_brand_saving_pct=29.52 -->29,52% | N/A (monocadena) | 0,40% |
| **Comodoro Rivadavia** | Tier 1 | Corredor Sur / Golfo San Jorge | <!-- DP:city.comodoro_rivadavia.census_index=99.59 -->99.59 | <!-- DP:city.comodoro_rivadavia.leader_ars=99138.76 -->\$99.139 | <!-- DP:city.comodoro_rivadavia.economy_ars=71151.69 -->\$71.152 | <!-- DP:city.comodoro_rivadavia.agnostic_ars=61506.55 -->\$61.507 | <!-- DP:city.comodoro_rivadavia.s1_brand_saving_pct=28.24 -->28,24% | 8,63% | 0,00% |
| **Rada Tilly** | Tier 1 | Corredor Sur / Golfo San Jorge | <!-- DP:city.rada_tilly.census_index=99.77 -->99.77 | <!-- DP:city.rada_tilly.leader_ars=100186.11 -->\$100.186 | <!-- DP:city.rada_tilly.economy_ars=70226.75 -->\$70.227 | <!-- DP:city.rada_tilly.agnostic_ars=60495.23 -->\$60.495 | <!-- DP:city.rada_tilly.s1_brand_saving_pct=29.91 -->29,91% | 7,74% | 0,00% |
| **Sarmiento** | Tier 2c | Interior / Meseta Sur | <!-- DP:city.sarmiento.census_index=101.38 -->101.38 | <!-- DP:city.sarmiento.leader_ars=103333.22 -->\$103.333 | <!-- DP:city.sarmiento.economy_ars=73486.96 -->\$73.487 | <!-- DP:city.sarmiento.agnostic_ars=63309.53 -->\$63.310 | <!-- DP:city.sarmiento.s1_brand_saving_pct=28.88 -->28,88% | N/A (monocadena) | 4,18% |
| **Trevelin** | Tier 2b | Cordillera | <!-- DP:city.trevelin.census_index=101.99 -->101.99 | <!-- DP:city.trevelin.leader_ars=110240.68 -->\$110.241 | <!-- DP:city.trevelin.economy_ars=78197.32 -->\$78.197 | <!-- DP:city.trevelin.agnostic_ars=62629.77 -->\$62.630 | <!-- DP:city.trevelin.s1_brand_saving_pct=29.04 -->29,04% | N/A (monocadena) | 1,35% |
| **Lago Puelo** | Tier 2c | Comarca Andina / Cordillera Norte | <!-- DP:city.lago_puelo.census_index=102.05 -->102.05 | <!-- DP:city.lago_puelo.leader_ars=110638.79 -->\$110.639 | <!-- DP:city.lago_puelo.economy_ars=78707.58 -->\$78.708 | <!-- DP:city.lago_puelo.agnostic_ars=62153.15 -->\$62.153 | <!-- DP:city.lago_puelo.s1_brand_saving_pct=28.85 -->28,85% | N/A (monocadena) | 0,00% |
| **Esquel** | Tier 2b | Cordillera | <!-- DP:city.esquel.census_index=102.1 -->102.1 | <!-- DP:city.esquel.leader_ars=110638.79 -->\$110.639 | <!-- DP:city.esquel.economy_ars=77621.87 -->\$77.622 | <!-- DP:city.esquel.agnostic_ars=62524.11 -->\$62.524 | <!-- DP:city.esquel.s1_brand_saving_pct=29.84 -->29,84% | N/A (monocadena) | 0,00% |

![Estrategias de marca en Chubut](../data_package/charts/01_city_strategy_comparison.png)

![Evolución diaria Canasta A](../data_package/charts/02_daily_basket_evolution.png)

### 2.1. Verificación longitudinal de fijación uniforme intrarred (*Uniform Pricing*)

A lo largo de la serie diaria completa se verifica la hipótesis de **DellaVigna y Gentzkow (2019)** para todas las cadenas con múltiples bocas dentro de una misma ciudad (incluyendo las 3 sucursales de La Anónima en Esquel, 4 en Trelew, 3 en Puerto Madryn y 7 en Comodoro Rivadavia):

| Ciudad | Cadena | Sucursales máx. | Obs. EAN-día | Igualdad exacta al centavo (%) | Brecha media intrarred (%) |
| :--- | :--- | :---: | :---: | :---: | :---: |
| Comodoro Rivadavia | Cooperativa Obrera Limitada de Consumo y Vivienda | 7 | 292.471 | 98,69% | 0,24% |
| Comodoro Rivadavia | Hiperchangomas | 2 | 1.395.251 | 80,92% | 0,59% |
| Comodoro Rivadavia | Hipermercado Carrefour | 2 | 452.765 | 99,28% | 0,05% |
| Comodoro Rivadavia | La Anonima | 7 | 385.274 | 100,00% | 0,00% |
| Esquel | La Anonima | 3 | 299.272 | 100,00% | 0,00% |
| Puerto Madryn | La Anonima | 3 | 308.269 | 100,00% | 0,00% |
| Trelew | La Anonima | 4 | 371.255 | 100,00% | 0,00% |

## 3. Conclusiones sobre Estrategias de Compra (S1–S5, Precios de Lista)

Para garantizar comparabilidad imparcial entre banderas —dado que solo 4 cadenas informan `promo1` en SEPA—, las cinco familias de estrategias fueron simuladas estrictamente sobre precios de lista limpios:

1. **Sustitución de marcas y formato agnóstico (S1):** Reemplazar primeras marcas por segundas marcas homogéneas reduce el desembolso en **28,88%** en promedio provincial, mientras que adoptar una búsqueda agnóstica por menor precio unitario (`$/kg` o `$/L`) amplía el recorte a **40,93%**. Tal como sostienen **Griffith et al. (2009)** y **Kaplan y Schulhofer-Wohl (2017)**, la selección de variedad y marca dentro de un mismo rubro domina cuantitativamente sobre el resto de las palancas cotidianas.
2. **Búsqueda multitienda realista (S2 — 2 locales vs. ilimitada):** En las 4 ciudades de Nivel 1, dividir la compra entre un **par óptimo de 2 supermercados** captura la mayor parte del ahorro multitienda posible (**3,44%** en marcas líderes y **7,33%** en canasta económica sobre el mejor comercio único completo), ofreciendo un contraste mucho más realista que el óptimo teórico de 4–6 tiendas en términos de costo de tiempo y traslado (**Aguiar y Hurst, 2007**). En las 7 localidades de Nivel 2, la ausencia de competencia formal anula esta estrategia dentro de la propia ciudad.
3. **Penalización por tamaño de envase y sobrecargos por cantidad (S3):** El detector automático identificó **<!-- DP:prov.total_pp_pairs=4899 -->4899 pares** válidos (misma marca, misma línea y unidad métrica) en las 11 ciudades. La mediana provincial del sobreprecio unitario por envase pequeño alcanza **+17,24%**, confirmando la persistencia estructural de la *poverty penalty* (**Kunreuther, 1973**; **Mendoza, 2011**; **Orhun y Palazzolo, 2019**). Simultáneamente, en **9,42%** de los pares se verifican **sobrecargos por cantidad** (*quantity surcharges*, **Widrick, 1979**; **Agrawal et al., 1993**), reforzando la relevancia práctica de la **Resolución 4/2025**.

| Ciudad | Pares válidos | Mediana *poverty penalty* (%) | P75 (%) | Incidencia *penalty* (%) | Incidencia *quantity surcharge* (%) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Puerto Madryn | 791 | +18,40% | +37,44% | 89,80% | 7,30% |
| Trelew | 811 | +17,91% | +37,84% | 90,40% | 8,10% |
| Comodoro Rivadavia | 890 | +17,71% | +36,35% | 89,20% | 8,40% |
| Rada Tilly | 438 | +17,69% | +37,21% | 88,10% | 9,80% |
| Rawson | 296 | +17,60% | +39,43% | 87,50% | 9,80% |
| Playa Unión | 294 | +17,24% | +39,96% | 88,10% | 9,20% |
| Esquel | 304 | +16,67% | +39,80% | 89,10% | 9,20% |
| Gaiman | 283 | +16,52% | +34,88% | 88,00% | 9,50% |
| Sarmiento | 235 | +16,23% | +38,71% | 83,80% | 13,20% |
| Trevelin | 278 | +15,91% | +38,50% | 89,20% | 9,40% |
| Lago Puelo | 279 | +15,89% | +38,51% | 88,50% | 9,70% |

![Poverty penalty por ciudad](../data_package/charts/06_poverty_penalty_distribution.png)

### 3.1. Estrategias de Temporalidad y Flujo de Caja (S4): Almacenables vs. Perecederos

Para el último mes analizado (`2026-11`), separar los 11 bienes **almacenables** de los 3 **perecederos** permite distinguir dos mecanismos económicos opuestos: (a) el ahorro **nominal** de adelantar compras al cobro salarial (días 1–5) frente a compras semanales fraccionadas o de fin de mes cuando existe deriva inflacionaria mensual (**Orhun y Palazzolo, 2019**), y (b) el residuo **detrended**, que aísla cualquier encarecimiento o abaratamiento cíclico genuino:

| Ciudad (`2026-11`, Canasta A) | Deriva mensual almac. (%) | Brecha nominal Fin de mes vs. Cobro (almac.) | Residuo detrended Días 1–5 (almac.) | Residuo detrended Días 26–31 (almac.) | Brecha nominal Fin vs. Cobro (pereced.) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Comodoro Rivadavia | +3,63% | +2,56% | +0,66% | +0,26% | +0,18% |
| Esquel | -0,86% | -1,57% | +0,46% | -0,41% | +1,03% |
| Gaiman | +3,25% | +2,50% | +0,98% | +0,81% | -1,09% |
| Lago Puelo | -0,86% | -1,57% | +0,46% | -0,41% | +1,03% |
| Playa Unión | +2,25% | +1,21% | +0,77% | +0,14% | -1,09% |
| Puerto Madryn | +2,72% | +1,75% | +0,56% | +0,09% | -0,14% |
| Rada Tilly | +3,64% | +2,56% | +0,87% | +0,46% | -0,08% |
| Rawson | +2,29% | +1,21% | +0,80% | +0,13% | -1,09% |
| Sarmiento | +4,44% | +2,50% | +1,53% | +0,43% | +1,51% |
| Trelew | +2,06% | +1,36% | +0,49% | +0,17% | +0,36% |
| Trevelin | -0,85% | -1,57% | +0,47% | -0,41% | +1,03% |

### 3.2. Arbitraje Interurbano (S5) y Resiliencia de Surtido

Para las localidades de Nivel 2a (VIRCH) y Rada Tilly se evalúa si el ahorro bruto de trasladarse al hub multicanal más cercano compensa el costo ida y vuelta de transporte público o combustible, mientras que el par **Trevelin → Esquel** (ambas monocadena La Anónima) evalúa exclusivamente resiliencia de surtido:

| Corredor | Tipo | Canasta | Ahorro bruto 1 compra (ARS / %) | Punto de equilibrio colectivo (ARS) | Ahorro neto mensual colectivo (ARS) | Ahorro neto mensual combustible (ARS) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Rawson → Trelew** (18 km) | Arbitraje multicanal | Líder (A) | \$8.468 (<!-- DP:commuter.rawson_to_trelew.gross_pct=8.23 -->+8,23%) | \$45.604 | <!-- DP:commuter.rawson_to_trelew.net_monthly_bus_ars=13935.32 -->\$13.935 | \$12.735 |
| **Rawson → Trelew** (18 km) | Arbitraje multicanal | Económica (B) | \$2.532 (+3,51%) | \$137.086 | \$2.063 | \$863 |
| **Playa Unión → Trelew** (24 km) | Arbitraje multicanal | Líder (A) | \$8.357 (<!-- DP:commuter.playa_union_to_trelew.gross_pct=8.12 -->+8,12%) | \$54.721 | <!-- DP:commuter.playa_union_to_trelew.net_monthly_bus_ars=13113.23 -->\$13.113 | \$11.113 |
| **Playa Unión → Trelew** (24 km) | Arbitraje multicanal | Económica (B) | \$3.047 (+4,18%) | \$136.424 | \$2.495 | \$495 |
| **Gaiman → Trelew** (16 km) | Arbitraje multicanal | Líder (A) | \$8.540 (<!-- DP:commuter.gaiman_to_trelew.gross_pct=8.29 -->+8,29%) | \$48.494 | <!-- DP:commuter.gaiman_to_trelew.net_monthly_bus_ars=14279.47 -->\$14.279 | \$13.379 |
| **Gaiman → Trelew** (16 km) | Arbitraje multicanal | Económica (B) | \$3.715 (+5,04%) | \$98.839 | \$4.630 | \$3.730 |
| **Rada Tilly → Comodoro Rivadavia** (14 km) | Arbitraje multicanal | Líder (A) | \$9.542 (<!-- DP:commuter.rada_tilly_to_comodoro_rivadavia.gross_pct=9.4 -->+9,40%) | \$34.147 | <!-- DP:commuter.rada_tilly_to_comodoro_rivadavia.net_monthly_bus_ars=16484.1 -->\$16.484 | \$15.784 |
| **Rada Tilly → Comodoro Rivadavia** (14 km) | Arbitraje multicanal | Económica (B) | \$715 (+1,04%) | \$178.559 | -\$1.170 | -\$1.870 |
| **Trevelin → Esquel** (22 km) | Solo surtido (monocadena) | Líder (A) | -\$398 (<!-- DP:commuter.trevelin_to_esquel.gross_pct=-0.38 -->-0,38%) | N/A | <!-- DP:commuter.trevelin_to_esquel.net_monthly_bus_ars=-3996.23 -->-\$3.996 | -\$5.896 |
| **Trevelin → Esquel** (22 km) | Solo surtido (monocadena) | Económica (B) | \$575 (+0,70%) | \$224.021 | -\$2.049 | -\$3.949 |

![Arbitraje interurbano](../data_package/charts/07_commuter_arbitrage.png)

## 4. Análisis Econométrico: ¿Existen Diferencias de Precios Según el Día del Mes?

En diálogo con la literatura internacional sobre ciclos de cobro y respuesta comercial (**Hastings y Washington, 2010**; **Goldin, Homonoff y Meckel, 2022**), se evaluaron tres modelos complementarios sobre observaciones **estrictamente frescas** (sin arrastre de ventana móvil de 7 días), con errores estándar agrupados bidireccionalmente por fecha y producto (**Cameron, Gelbach y Miller, 2011**):

### 4.1. Modelo 1 — Regresión de Efectos Fijos sobre Log-Precios de Lista (Detrended + Control Día de Semana)

Panel balanceado provincial (*N* = 557.535, 21.321 grupos artículo-sucursal-mes, 53 fechas, 654 EANs; *R*² (within) = 0,0155). Categoría de referencia: **Días 1–5 (ventana de cobro)**. Coeficientes expresados en puntos porcentuales aproximados (100 × β̂):

| Bloque del mes (ref.: Días 1–5) | Efecto estimado (p.p.) | Error Estándar (2-way) | Estadístico *t* | Valor *p* | IC 95% (p.p.) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Días 6–15** | -0,105% | 0,148% | -0,71 | 0,4824 | [-0,402%, +0,193%] |
| **Días 16–25** | +0,208% | 0,212% | 0,98 | 0,3298 | [-0,217%, +0,634%] |
| **Días 26–31** | +0,192% | 0,250% | 0,77 | 0,4463 | [-0,310%, +0,694%] |

- **Test conjunto de Wald (*H*₀: β₆₋₁₅ = β₁₆₋₂₅ = β₂₆₋₃₁ = 0):** *F* = 1,68, *p* = 0,1827 (robustez excluyendo días con carga parcial: *F* = 1,68, *p* = 0,1827).
- **Prueba no paramétrica de Friedman (11 ciudades × 4 bloques sobre Canasta A detrended):** χ² = 5,9455, *p* = 0,1143.

**Heterogeneidad por ciudad (ajuste Holm-Bonferroni por comparaciones múltiples):**

| Ciudad | *N* obs. | Días 6–15 (p.p.) | Días 16–25 (p.p.) | Días 26–31 (p.p.) | Wald *p* bruto | Wald *p* Holm |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Comodoro Rivadavia | 243.356 | -0,044% | +0,093% | +0,019% | 0,4387 | 1,0000 |
| Esquel | 33.606 | -0,032% | +1,210% | +1,079% | 0,0599 | 0,4793 |
| Gaiman | 12.412 | -0,170% | +0,243% | +0,362% | 0,4046 | 1,0000 |
| Lago Puelo | 12.623 | -0,149% | +1,193% | +1,119% | 0,0398 | 0,3724 |
| Playa Unión | 12.236 | -0,110% | +0,371% | +0,367% | 0,3630 | 1,0000 |
| Puerto Madryn | 87.302 | -0,269% | -0,110% | +0,030% | 0,1050 | 0,7353 |
| Rada Tilly | 27.609 | +0,060% | +0,360% | +0,057% | 0,0034 | 0,0373 |
| Rawson | 12.087 | -0,098% | +0,460% | +0,474% | 0,3501 | 1,0000 |
| Sarmiento | 9.703 | +0,126% | +0,530% | +0,359% | 0,6584 | 1,0000 |
| Trelew | 93.924 | -0,177% | +0,034% | +0,151% | 0,1781 | 1,0000 |
| Trevelin | 12.677 | -0,223% | +1,292% | +1,302% | 0,0372 | 0,3724 |

![Perfil intramensual 1 a 31](../data_package/charts/03_dom_list_price_profile.png)

### 4.2. Modelo 2 — Frecuencia y Magnitud de Remarcaciones Diarias (Catálogo Completo)

| Bloque del mes | Transiciones consecutivas (*t* − 1 → *t*) | Prob. suba diaria (%) | Prob. baja diaria (%) | Suba media condicional (%) | Baja media condicional (%) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Días 1–5 | 1.756.568 | 2,46% | 2,29% | +11,22% | -7,48% |
| Días 6–15 | 6.257.538 | 0,70% | 0,84% | +9,18% | -6,32% |
| Días 16–25 | 7.034.786 | 1,80% | 0,98% | +7,88% | -6,68% |
| Días 26–31 | 2.791.956 | 0,97% | 0,68% | +7,55% | -6,88% |

- **Regresión FE de probabilidad diaria de suba (controlando cadena y día de semana):** *F* = 2,28, *p* = 0,1414 (probabilidad de baja: *F* = 2,11, *p* = 0,1621).
- **Cadencia semanal dominante (hallazgo estructural de control):** las actualizaciones de lista siguen un fuerte patrón de día de la semana —los **lunes** concentran una tasa diaria de subas de <!-- DP:econ.m2_mon_hike_pct=3.951 -->3,95%, mientras que los **jueves** concentran una tasa diaria de bajas de <!-- DP:econ.m2_thu_cut_pct=5.329 -->5,33%— lo que explica los picos crudos en determinados días calendario y confirma la necesidad metodológica de controlar el día de la semana en los modelos 1–3.

![Frecuencia de remarcación DOM y DOW](../data_package/charts/04_price_reset_hazard_dom_dow.png)

### 4.3. Modelo 3 — Ciclos de Promociones SEPA (`promo1`, Restringido a Cadenas Informantes)

- **Cadenas incluidas (con reportes `promo1` > 0):** Cooperativa Obrera Limitada de Consumo y Vivienda, Hipermercado Carrefour, La Anonima, Market.
- **Cadenas excluidas explícitamente (0 reportes `promo1` en SEPA):** Changomas, Hiperchangomas, Jumbo, Simplicity, Vea. Esta segregación evita sesgos de comparación entre banderas con distinta política de carga promocional.

| Bloque del mes | Observaciones (cadenas informantes) | Incidencia total `promo1` (%) | Incondicional (%) | Condicional multi-unidad (%) | Descuento medio sobre lista (%) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Días 1–5 | 1.391.448 | 3,83% | 3,67% | 0,17% | 26,22% |
| Días 6–15 | 4.374.921 | 4,28% | 4,02% | 0,26% | 25,01% |
| Días 16–25 | 4.617.674 | 4,25% | 3,72% | 0,53% | 24,65% |
| Días 26–31 | 1.854.385 | 3,73% | 3,51% | 0,22% | 25,28% |

- **Test conjunto FE sobre incidencia promocional (controlando sucursal y día de semana):** *F* = 65,09, *p* = 0,0031. Sobre profundidad del descuento: *F* = 282,78, *p* = 0,0004.

![Ciclos promocionales SEPA](../data_package/charts/05_promo_cycles_reporting_chains.png)

## 5. Auditoría de Calidad de Datos, Limitaciones y Resguardos

| Motivo de exclusión / alerta (DQ Gate) | Filas marcadas | Fechas afectadas | Ciudades afectadas | Ratio mín. | Ratio máx. |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `CROSS_STORE_OUTLIER` | 643 | 53 | 3 | 0.0005 | 1962.8571 |
| `BOUNCE_BACK_OUTLIER` | 129 | 16 | 11 | 0.1054 | 6.5935 |
| `PROMO_ANOMALY` | 36 | 9 | 4 | 1.0 | 1.0 |

- **Sin exclusiones silenciosas:** el detalle fila por fila de anomalías reside en `../data_package/tables/data_quality_audit.csv` y la completitud diaria por cadena-ciudad en `../data_package/tables/feed_completeness_summary.csv`.
- **Fronteras de validez externa:** SEPA refleja exclusivamente el canal supermercadista formal (excluye almacenes de barrio, verdulerías, carnicerías, mayoristas no informantes y reintegros de billeteras/bancos). Además, Lago Puelo limita con El Bolsón (Río Negro, `AR-R`), fuera del recorte provincial `AR-U`.
- **Alerta operativa de infraestructura detectada durante el respaldo:** el volumen `/dev/sda3` del servidor de ingesta (`100.124.218.2`) se encontró montado en modo solo lectura (`ro` btrfs) desde el 27/11/2026; la extracción se realizó mediante lectura remota estrictamente en modo solo lectura, resguardando localmente los 53 días históricos de Chubut.

## 6. Bibliografía Verificada y Trazabilidad Documental

### 6.1. Publicaciones de la Mag. Marina Yolanda Mansilla y fuentes verificadas directamente en ellas

- Mansilla, M., & García, P. S. (2007). *La lógica de la inclusión: pobreza y derechos sociales*. XXVI Congreso de la Asociación Latinoamericana de Sociología (ALAS), Guadalajara. Acta Académica. https://www.aacademica.org/000-066/472  
  *Trazabilidad:* Publicación propia de Mag. Marina Mansilla — PDF completo de acceso abierto descargado y verificado.
- Lo Vuolo, R., Barbeito, A., Pautassi, L., & Rodríguez Enríquez, C. (2004). *La pobreza... de la política contra la pobreza*. Buenos Aires: CIEPP / Miño y Dávila.  
  *Trazabilidad:* Fuente citada directamente en la Bibliografía (p. 7) de Mansilla y García (2007) — verificada sobre PDF.
- Deleuze, G., & Guattari, F. (1980). *Mille plateaux*. París: Les Éditions de Minuit.  
  *Trazabilidad:* Fuente citada directamente en Mansilla y García (2007, pp. 2–3 y Bibliografía p. 7) — verificada sobre PDF.
- Rajchman, J. (2000). *The Deleuze Connections*. Boston: MIT Press.  
  *Trazabilidad:* Fuente citada directamente en Mansilla y García (2007, pp. 2–3 y Bibliografía p. 7) — verificada sobre PDF.
- Mansilla, M. (2023 [ponencia 2022]). Sentencias judiciales y formación discursiva: entre lo dicho y lo decible sobre los derechos económicos, sociales y culturales. En *XXII Congreso Nacional y XII Latinoamericano de Sociología Jurídica* (pp. 58–69). Facultad de Ciencias Jurídicas y Sociales, Universidad Nacional de La Plata (SEDICI). https://sedici.unlp.edu.ar/handle/10915/165708  
  *Trazabilidad:* Publicación propia de Mag. Marina Mansilla — registro oficial OAI-PMH de SEDICI-UNLP verificado (CC BY-NC-SA 4.0).
- Abramovich, V., & Courtis, C. (2006). *El umbral de la ciudadanía: el significado de los derechos sociales en el estado social constitucional*. Buenos Aires: Editores del Puerto.  
  *Trazabilidad:* Fuente citada textualmente (p. 9) en el registro oficial SEDICI-UNLP de Mansilla (2023 [2022]).
- Holmes, S., & Sunstein, C. R. (2011). *El costo de los derechos: por qué la libertad depende de los impuestos*. Buenos Aires: Siglo XXI Editores.  
  *Trazabilidad:* Fuente citada textualmente en el registro oficial SEDICI-UNLP de Mansilla (2023 [2022]).
- Pisarello, G. (2009). *Los derechos sociales como derechos justiciables: potencialidades y límites*. [Obra citada como «Pisarello (2009:4)» en el registro oficial SEDICI de Mansilla, 2023].  
  *Trazabilidad:* Fuente citada textualmente («Pisarello, 2009:4») en el registro oficial SEDICI-UNLP de Mansilla (2023 [2022]).

### 6.2. Publicaciones indexadas de la Mag. Marina Yolanda Mansilla pendientes de verificación de PDF completo

- Mansilla, M. (2009). *¿Qué dice Su Señoría?... con la letra de los derechos. Acceso a la Justicia, Igualdad y Derechos Sociales. Perspectivas para el activismo judicial*. XXVII Congreso de la Asociación Latinoamericana de Sociología (ALAS) y VIII Jornadas de Sociología de la Universidad de Buenos Aires, Buenos Aires.  
  *Trazabilidad:* Indexado públicamente en Acta Académica; sus referencias internas no se listan como verificadas hasta disponer del PDF completo.
- Mansilla, M. (2016). *Crédito a la igualdad. Capital social global y derecho de acceso a la justicia*. IX Jornadas de Sociología de la Universidad Nacional de La Plata (FaHCE, Ensenada; ISSN 2250-8465).  
  *Trazabilidad:* Indexado públicamente en Memoria Académica FaHCE-UNLP (aborda capital social global y distribución de recursos materiales/simbólicos); sus citas internas quedan pendientes de verificación directa sobre PDF.

### 6.3. Marco teórico-metodológico de microeconomía del consumo, índices y precios intramensuales

- Agrawal, J., Grimm, P. E., & Srinivasan, N. (1993). Quantity surcharges on groceries. *The Journal of Consumer Affairs*, *27*(2), 335–356. https://doi.org/10.1111/j.1745-6606.1993.tb00752.x
- Aguiar, M., & Hurst, E. (2007). Life-cycle prices and production. *American Economic Review*, *97*(5), 1533–1559. https://doi.org/10.1257/aer.97.5.1533
- Allcott, H., Diamond, R., Dubé, J.-P., Handbury, J., Rahkovsky, I., & Schnell, M. (2019). Food deserts and the causes of nutritional inequality. *The Quarterly Journal of Economics*, *134*(4), 1793–1844. https://doi.org/10.1093/qje/qjz015
- Argente, D., & Lee, M. (2021). Cost of living inequality during the Great Recession. *Journal of the European Economic Association*, *19*(2), 913–952. https://doi.org/10.1093/jeea/jvaa018
- Cameron, A. C., Gelbach, J. B., & Miller, D. L. (2011). Robust inference with multiway clustering. *Journal of Business & Economic Statistics*, *29*(2), 238–249. https://doi.org/10.1198/jbes.2010.07136
- Cavallo, A. (2017). Are online and offline prices similar? Evidence from large multi-channel retailers. *American Economic Review*, *107*(1), 283–303. https://doi.org/10.1257/aer.20160542
- Cavallo, A., & Rigobon, R. (2016). The Billion Prices Project: Using online prices for measurement and research. *Journal of Economic Perspectives*, *30*(2), 151–178. https://doi.org/10.1257/jep.30.2.151
- DellaVigna, S., & Gentzkow, M. (2019). Uniform pricing in U.S. retail chains. *The Quarterly Journal of Economics*, *134*(4), 2011–2084. https://doi.org/10.1093/qje/qjz019
- Engel, E. (1857). Die Productions- und Consumtionsverhältnisse des Königreichs Sachsen. *Zeitschrift des Statistischen Bureaus des Königlich Sächsischen Ministeriums des Innern*, (8–9), 1–54.
- Goldin, J., Homonoff, T., & Meckel, K. (2022). Issuance and incidence: SNAP benefit cycles and grocery prices. *American Economic Journal: Economic Policy*, *14*(1), 152–178. https://doi.org/10.1257/pol.20190777
- Griffith, R., Leibtag, E., Leicester, A., & Nevo, A. (2009). Consumer shopping behavior: How much do consumers save? *Journal of Economic Perspectives*, *23*(2), 99–120. https://doi.org/10.1257/jep.23.2.99
- Hastings, J., & Washington, E. (2010). The first of the month effect: Consumer behavior and store responses. *American Economic Journal: Economic Policy*, *2*(2), 142–162. https://doi.org/10.1257/pol.2.2.142
- Houthakker, H. S. (1957). An international comparison of household expenditure patterns, commemorating the centenary of Engel's Law. *Econometrica*, *25*(4), 532–551. https://doi.org/10.2307/1905382
- Instituto Nacional de Estadística y Censos. (2016). *La medición de la pobreza y la indigencia en la Argentina* (Metodología INDEC N° 22). INDEC. https://www.indec.gob.ar/ftp/cuadros/sociedad/EPH_metodologia_22_pobreza.pdf
- Instituto Nacional de Estadística y Censos. (2019a). *Encuesta Nacional de Gastos de los Hogares 2017-2018: Informe de gastos* (ISBN 978-950-896-563-9). INDEC.
- Instituto Nacional de Estadística y Censos. (2019b). *Metodología del Índice de precios al consumidor (IPC). Base diciembre 2016=100* (Metodología INDEC N° 32; ISBN 978-950-896-558-5). INDEC.
- International Monetary Fund, International Labour Organization, Organisation for Economic Co-operation and Development, Statistical Office of the European Union, United Nations Economic Commission for Europe, & World Bank. (2020). *Consumer price index manual: Concepts and methods*. International Monetary Fund. https://doi.org/10.5089/9781484354841.069
- Jaravel, X. (2019). The unequal gains from product innovations: Evidence from the U.S. retail sector. *The Quarterly Journal of Economics*, *134*(2), 715–783. https://doi.org/10.1093/qje/qjy031
- Kaplan, G., & Menzio, G. (2015). The morphology of price dispersion. *International Economic Review*, *56*(4), 1165–1206. https://doi.org/10.1111/iere.12134
- Kaplan, G., & Schulhofer-Wohl, S. (2017). Inflation at the household level. *Journal of Monetary Economics*, *91*, 19–38. https://doi.org/10.1016/j.jmoneco.2017.08.002
- Kunreuther, H. (1973). Why the poor may pay more for food: Theoretical and empirical evidence. *The Journal of Business*, *46*(3), 368–383. https://doi.org/10.1086/295546
- Mendoza, R. U. (2011). Why do the poor pay more? Exploring the poverty penalty concept. *Journal of International Development*, *23*(1), 1–28. https://doi.org/10.1002/jid.1504
- Orhun, A. Y., & Palazzolo, M. (2019). Frugality is hard to afford. *Journal of Marketing Research*, *56*(1), 1–17. https://doi.org/10.1177/0022243718821660
- Secretaría de Comercio. (2016, 15 de febrero). *Resolución 12/2016: Créase el Sistema Electrónico de Publicidad de Precios Argentinos (SEPA)*. Boletín Oficial de la República Argentina, N° 33.316.
- Secretaría de Industria y Comercio. (2025, enero). *Resolución 4/2025: Exhibición de precios y precio por unidad de medida (deroga Resolución 7/2002)*. Boletín Oficial de la República Argentina.
- Sorensen, A. T. (2000). Equilibrium price dispersion in retail markets for prescription drugs. *Journal of Political Economy*, *108*(4), 833–862. https://doi.org/10.1086/316103
- Stigler, G. J. (1961). The economics of information. *Journal of Political Economy*, *69*(3), 213–225. https://doi.org/10.1086/258464
- Widrick, S. M. (1979). Measurement of incidents of quantity surcharge among selected grocery products. *The Journal of Consumer Affairs*, *13*(1), 99–107. https://doi.org/10.1111/j.1745-6606.1979.tb00131.x

### 6.4. Registro explícito de brechas bibliográficas pendientes de provisión local

- Proyecto de investigación FCE-UNPSJB (Sede Trelew) «Estrategias de consumo y posición social de hogares en Trelew» (Dir. Mag. Marina Yolanda Mansilla): el documento de formulación y su lista bibliográfica interna no se encuentran publicados en texto completo de acceso abierto en línea; sus fuentes específicas quedan registradas como pendientes de provisión documental local para evitar atribuciones no verificadas.
- Antecedente UNPSJB Sede Trelew «¿Comemos lo que queremos o comemos lo que podemos? Estrategias de consumo alimentario de los hogares en situación de pobreza de la ciudad de Trelew» (Dir. Lic. Stella Maris Miguel, con participación de Mag. Marina Mansilla) y programas analíticos de cátedra de Sociología (FCE/FHCS-UNPSJB): pendientes de verificación directa sobre documentos institucionales locales.
- Ponencias públicamente indexadas de Mag. Marina Mansilla cuyo texto completo PDF no pudo recuperarse directamente en esta corrida (Mansilla, 2009 en ALAS/UBA y Mansilla, 2016 en IX Jornadas de Sociología UNLP): sus citas internas (p. ej., referencias a Pierre Bourdieu o teorías de la justicia) no se incorporan como citas secundarias hasta verificar el PDF original.

> **Nota de verificación autoral:** Advertencia de homonimia documental: durante la auditoría bibliográfica se detectó la existencia de un investigador homónimo, Héctor Mansilla (Universidad Nacional de Córdoba / UNVM, autor de «Consumos culturales, clases y reproducción social», ALAS 2009). Sus publicaciones fueron explícitamente excluidas para evitar confusiones con la obra de la Mag. Marina Yolanda Mansilla (UNPSJB, Sede Trelew).
