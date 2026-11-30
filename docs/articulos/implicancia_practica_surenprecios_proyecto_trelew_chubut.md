# De «saber comprar mejor» a la cartografía material de la exclusión: implicancias prácticas de articular *Sur en Precios* con el proyecto «Estrategias de consumo y posición social de hogares en Trelew» en la provincia del Chubut

**Artículo técnico-conceptual y hoja de ruta operativa (FCE — UNPSJB / OERNP)**

---

| Campo | Detalle |
| :--- | :--- |
| **Proyecto articulado** | *«Estrategias de consumo y posición social de hogares en Trelew»* (Dir. Mag. Marina Yolanda Mansilla, FCE — UNPSJB, Sede Trelew) |
| **Infraestructura empírica** | **Sur en Precios** (`surenprecios.unp.edu.ar`) — Observatorio de Economía de los Recursos Naturales de la Patagonia (OERNP, FCE — UNPSJB) |
| **Base empírica congelada (Capa A)** | `docs/periodic/2026-11/data_package/manifest.json` (<!-- DP:power.first_date=2026-10-01 -->`2026-10-01` a <!-- DP:power.last_date=2026-11-27 -->`2026-11-27`; <!-- DP:power.total_days=53 -->53 días frescos sin *carry-forward*; <!-- DP:dq.total_clean_rows=18699583 -->18.699.583 registros limpios en <!-- DP:catalog.cities_count=11 -->11 ciudades y <!-- DP:catalog.stores_count=46 -->46 sucursales de Chubut, `AR-U`) |
| **Estado de potencia temporal** | <!-- DP:power.status=EXPLORATORY -->`EXPLORATORY` (<!-- DP:power.complete_months=2 -->2 meses calendario; inferencia sobre ciclos intramensuales provisoria hasta acumular ≥ 3 meses completos) |
| **Fecha** | 29 de noviembre de 2026 |

---

## Resumen

La articulación entre la plataforma pública de precios de alta frecuencia **Sur en Precios** y el proyecto de investigación *«Estrategias de consumo y posición social de hogares en Trelew»* (FCE — UNPSJB) enfrenta una tensión teórico-ideológica que rara vez se explicita en proyectos interdisciplinarios: mientras la infraestructura de datos nació anclada en la microeconomía empírica de búsqueda, dispersión y números índice, la trayectoria verificada de la Mag. Marina Yolanda Mansilla se inscribe en la sociología crítica, el cuestionamiento de la naturalización del mercado y el enfoque de derechos económicos, sociales y culturales (DESC). Este artículo analiza las **implicancias prácticas concretas** de reconocer y trabajar productivamente esa tensión en lugar de ocultarla. A partir de la evidencia congelada de 53 días frescos sobre las 11 localidades relevadas de Chubut, se demuestra que invertir la lectura tecnocrática de los microdatos SEPA —pasando de un «manual de ahorro individual» a una **cartografía material de las máquinas de inclusión y exclusión diferencial**— redefine simultáneamente: (1) el diseño técnico, editorial y de gobernanza de *Sur en Precios*; (2) los protocolos de trabajo de campo, muestreo y triangulación empírica del proyecto en Trelew y el Valle Inferior del Río Chubut (VIRCH); y (3) el potencial de los paquetes de datos trazables como insumo probatorio para políticas públicas, vigilancia regulatoria y exigibilidad de derechos sociales en la provincia del Chubut.

**Palabras clave:** estrategias de consumo, posición social, derechos económicos sociales y culturales, *poverty penalty*, precios de alta frecuencia, SEPA, Sur en Precios, Trelew, Chubut.

---

## 1. Introducción: una tensión fecunda en el corazón de la FCE-UNPSJB

Cuando una plataforma de ingeniería de datos y microeconomía aplicada se vincula con una investigación en sociología crítica y derechos sociales, el primer reflejo suele ser tratar la relación como un problema meramente instrumental: la plataforma «provee números» y el proyecto social «los interpreta». Sin embargo, ningún sistema de medición es epistemológicamente neutro. El modo en que se eligen las métricas, se definen las estrategias de compra y se presentan los ahorros potenciales transporta supuestos silenciosos sobre qué es el mercado, por qué existe la desigualdad y sobre quién recae la responsabilidad de afrontarla.

El primer informe técnico sobre Trelew se apoyó íntegramente en el canon de la microeconomía empírica anglosajona de precios y comportamiento del consumidor —Stigler (1961), Aguiar y Hurst (2007), Griffith et al. (2009), Kaplan y Menzio (2015), Cavallo y Rigobon (2016), DellaVigna y Gentzkow (2019), Allcott et al. (2019), Orhun y Palazzolo (2019)— junto con la metodología de índices elementales de organismos internacionales (IMF et al., 2020) y del INDEC (2016, 2019a, 2019b). Ese cuerpo bibliográfico ofrece herramientas analíticas de gran potencia, pero asume como horizonte naturalizado un mercado minorista competitivo donde los hogares operan como agentes optimizadores sujetos a fricciones de información, liquidez o distancia.

En contraste, las publicaciones verificadas de la Mag. Marina Yolanda Mansilla parten de premisas radicalmente distintas. En **Mansilla y García (2007)**, apoyados en Deleuze y Guattari (1980), Rajchman (2000) y la crítica heterodoxa argentina a las políticas focalizadas contra la pobreza de **Lo Vuolo, Barbeito, Pautassi y Rodríguez Enríquez (2004)**, se cuestiona frontalmente la idea de que exista una «estructura profunda» natural del mercado que determine el orden social: el capitalismo globalizado construye «máquinas» específicas de producción y distribución que consolidan zonas de inclusión diferencial y exclusión, y el mayor peligro ideológico consiste en naturalizarlas (pp. 4–6). Posteriormente, en **Mansilla (2023 [2022])**, en diálogo con **Abramovich y Courtis (2006)**, **Pisarello (2009)** y **Holmes y Sunstein (2011)**, el foco se desplaza hacia cómo las instituciones estatales, las decisiones presupuestarias y las formaciones discursivas judiciales habilitan o clausuran («entre lo dicho y lo decible») la exigibilidad efectiva de los derechos económicos, sociales y culturales (DESC).

Lejos de constituir un obstáculo insalvable, **hacer explícita esta diferencia conceptual es la clave para desbloquear el verdadero valor práctico de *Sur en Precios* en Trelew y Chubut**. Si se adopta sin filtro la lente tecnocrática, la plataforma corre el riesgo de reducir la vulnerabilidad alimentaria a un déficit de pericia individual («saber buscar ofertas»). Si, en cambio, se invierte la lectura, los microdatos diarios de SEPA se convierten en un instrumento poco frecuente en las ciencias sociales patagónicas: una radiografía censal, auditable y cotidiana de los mecanismos materiales mediante los cuales la estructura minorista reproduce desigualdad territorial, penaliza la falta de liquidez y vuelve operativa la «disyunción paradojal» entre igualdad formal de derechos y privación efectiva (Mansilla & García, 2007, pp. 5–6).

---

## 2. Relectura crítica de la evidencia empírica de Chubut (Capa A, `2026-11`)

La generalización del estudio desde Trelew hacia las **<!-- DP:catalog.cities_count=11 -->11 localidades** de Chubut sobre un almacén histórico inmutable sin arrastre (*carry-forward* = 0 días; <!-- DP:power.total_days=53 -->53 días frescos entre el <!-- DP:power.first_date=2026-10-01 -->2026-10-01 y el <!-- DP:power.last_date=2026-11-27 -->2026-11-27, <!-- DP:dq.total_clean_rows=18699583 -->18.699.583 observaciones limpias tras excluir y auditar <!-- DP:dq.excluded_rows=753 -->753 anomalías extremas) permite ilustrar exactamente qué cambia cuando los mismos datos se leen desde un marco crítico y de derechos sociales.

### 2.1. Siete localidades monocadena: el límite material del supuesto de competencia

La teoría económica de la búsqueda (*search theory*, Stigler, 1961) presupone que el consumidor puede disciplinar precios recorriendo comercios competidores. Sin embargo, los datos provinciales muestran una **bifurcación estructural tajante**: solo **4 ciudades** (Comodoro Rivadavia, Puerto Madryn, Trelew y Rada Tilly) cuentan con múltiples cadenas en SEPA (Nivel 1), mientras que en las **7 localidades restantes** —Rawson, Playa Unión, Gaiman, Sarmiento, Esquel, Trevelin y Lago Puelo— existe un único informante supermercadista formal (`La Anónima`, Nivel 2).

Más aún, la auditoría longitudinal de fijación uniforme intrarred (*uniform pricing*, DellaVigna & Gentzkow, 2019) verifica que `La Anónima` aplica **100,00% de igualdad exacta al centavo** (`0,00%` de brecha media) entre todas sus bocas dentro de cada ciudad —incluidas las 3 sucursales de Esquel, 4 de Trelew, 3 de Puerto Madryn y 7 de Comodoro Rivadavia—. En términos prácticos para el proyecto de investigación: en casi dos tercios de las localidades chubutenses relevadas, la estrategia de «recorrer supermercados» es **estructuralmente inexistente (`N/A`)** dentro del propio ejido urbano. No hay allí falta de esfuerzo del consumidor; hay una morfología comercial monopólica que bloquea de antemano el mecanismo competitivo.

### 2.2. *Poverty penalty* (+17,24%) y sobrecargos por cantidad (9,42%): el costo de no tener liquidez

Sobre <!-- DP:prov.total_pp_pairs=4899 -->4.899 pares válidos de idéntica marca, línea y unidad métrica (`kg` o `L`) en las 11 ciudades, el envase pequeño exhibe una mediana provincial de recargo unitario de **<!-- DP:prov.median_pp_penalty_pct=17.24 -->+17,24%** frente al formato grande (desde +15,89% en Lago Puelo hasta +18,40% en Puerto Madryn, con un percentil 75 cercano a +37%–+40%). Este hallazgo confirma en toda la provincia lo que Kunreuther (1973), Mendoza (2011) y Orhun y Palazzolo (2019) formalizaron como *poverty penalty*: la frugalidad resulta cara de financiar (*frugality is hard to afford*). Un hogar con ingresos diarios, informales o insuficientes para inmovilizar capital al inicio del mes no «elige mal» cuando compra envases chicos; sufre una extracción unitaria sistemática derivada directamente de su restricción de liquidez.

Al mismo tiempo, en **<!-- DP:prov.mean_qs_share_pct=9.42 -->9,42%** de los pares (y hasta 13,20% en Sarmiento) aparecen **sobrecargos por cantidad** (*quantity surcharges*, Widrick, 1979; Agrawal et al., 1993), donde el envase grande cuesta más por kilo o litro que el pequeño. Ambos fenómenos combinados desmienten la idea de una góndola transparente y tornan indispensable la fiscalización efectiva del precio por unidad de medida exigido por la **Resolución 4/2025**.

### 2.3. La fractura costa–cordillera (+11,6%) y la geografía del acceso

El índice censal provincial (`Chubut = 100`) y la canasta de 14 rubros homogéneos (Canasta A de marcas líderes) exponen un gradiente territorial nítido entre el corredor costero/VIRCH —Puerto Madryn (<!-- DP:city.puerto_madryn.census_index=98.78 -->`98,78`; <!-- DP:city.puerto_madryn.leader_ars=99115.24 -->\$99.115), Trelew (<!-- DP:city.trelew.census_index=98.84 -->`98,84`; <!-- DP:city.trelew.leader_ars=99647.8 -->\$99.648) y Comodoro Rivadavia (<!-- DP:city.comodoro_rivadavia.census_index=99.59 -->`99,59`; <!-- DP:city.comodoro_rivadavia.leader_ars=99138.76 -->\$99.139)— y las localidades cordilleranas: Trevelin (<!-- DP:city.trevelin.census_index=101.99 -->`101,99`; <!-- DP:city.trevelin.leader_ars=110240.68 -->\$110.241), Lago Puelo (<!-- DP:city.lago_puelo.census_index=102.05 -->`102,05`; <!-- DP:city.lago_puelo.leader_ars=110638.79 -->\$110.639) y Esquel (<!-- DP:city.esquel.census_index=102.1 -->`102,10`; <!-- DP:city.esquel.leader_ars=110638.79 -->\$110.639), con un sobreprecio superior al 11% en la canasta líder.

El análisis de arbitraje interurbano (S5) completa esta fotografía: mientras para los hogares de Rawson, Playa Unión y Gaiman viajar a Trelew —o desde Rada Tilly hacia Comodoro Rivadavia— genera ahorros brutos de **<!-- DP:commuter.playa_union_to_trelew.gross_pct=8.12 -->+8,12%** a **<!-- DP:commuter.rada_tilly_to_comodoro_rivadavia.gross_pct=9.4 -->+9,40%** (y ahorros netos mensuales en colectivo de <!-- DP:commuter.playa_union_to_trelew.net_monthly_bus_ars=13113.23 -->\$13.113 a <!-- DP:commuter.rada_tilly_to_comodoro_rivadavia.net_monthly_bus_ars=16484.1 -->\$16.484 sobre Canasta A, siempre que el hogar disponga de capital para concentrar compras quincenales o mensuales por encima del punto de equilibrio del pasaje), el desplazamiento entre **Trevelin y Esquel** arroja una pérdida neta (**<!-- DP:commuter.trevelin_to_esquel.gross_pct=-0.38 -->-0,38%** bruto; **<!-- DP:commuter.trevelin_to_esquel.net_monthly_bus_ars=-3996.23 -->-\$3.996** mensuales netos) al tratarse de sucursales de la misma cadena con precios uniformes. El acceso material a precios más bajos aparece así mediado por infraestructura de transporte, volumen de compra financiable y distancia geográfica (Allcott et al., 2019).

### 2.4. Sustitución de marcas y costo invisible en tiempo de trabajo doméstico

Reemplazar marcas líderes por alternativas económicas (S1) reduce el desembolso promedio provincial en **<!-- DP:prov.mean_s1_brand_saving_pct=28.88 -->28,88%**, y la búsqueda agnóstica por menor precio unitario (`ARS/kg–L`) amplía la brecha a **<!-- DP:prov.mean_s1_agnostic_saving_pct=40.93 -->40,93%**. Sin embargo, ese descenso en el gasto monetario tiene una contracara sociológica que la medición de dispersión deja al descubierto: en las ciudades de Nivel 1, dividir la compra en un par óptimo de 2 comercios (S2) ahorra **<!-- DP:prov.mean_s2_leader_two_store_pct=3.44 -->3,44%** en marcas líderes pero más del doble (**<!-- DP:prov.mean_s2_economy_two_store_pct=7.33 -->7,33%**) en la canasta económica, precisamente porque los segmentos económicos presentan mayor dispersión y más quiebres de stock por local. Como advirtieron Aguiar y Hurst (2007), el hogar de menores ingresos sustituye dinero por **tiempo de búsqueda, traslado y gestión doméstica** —una carga que en los hogares urbanos suele recaer de manera altamente desigual según género y composición familiar—.

### 2.5. Ciclos del mes, cadencia semanal y disciplina de prueba (`EXPLORATORY`)

Respecto de si los precios varían según el día del mes (ventana de cobro días 1–5 frente al resto del mes; Hastings & Washington, 2010; Goldin, Homonoff & Meckel, 2022), la arquitectura actual impone una **compuerta de potencia estadística** (<!-- DP:power.status=EXPLORATORY -->`EXPLORATORY` con <!-- DP:power.complete_months=2 -->2 meses completos, frente a un mínimo de ≥ 3 meses para inferencia confirmatoria):

- **Precios de lista (Modelos 1 y 2):** tras controlar efectos fijos artículo-sucursal-mes, tendencia lineal mensual y día de la semana, no se detecta una diferencia provincial estadísticamente significativa por bloque del mes ni en log-precios (*N* = <!-- DP:econ.m1_n_obs=557535 -->557.535; *F* = <!-- DP:econ.m1_joint_f=1.68 -->1,68; *p* = <!-- DP:econ.m1_joint_p=0.18265 -->0,1827; Friedman 11 ciudades *p* = <!-- DP:econ.friedman_p=0.114294 -->0,1143) ni en la probabilidad diaria de remarcación al alza (*F* = <!-- DP:econ.m2_hike_joint_f=2.2817 -->2,28; *p* = <!-- DP:econ.m2_hike_joint_p=0.141421 -->0,1414).
- **Cadencia semanal dominante:** sí emerge un patrón operativo contundente por día de la semana —los **lunes** concentran una tasa diaria de subas de **<!-- DP:econ.m2_mon_hike_pct=3.951 -->3,95%**, mientras que los **jueves** concentran una tasa diaria de bajas de **<!-- DP:econ.m2_thu_cut_pct=5.329 -->5,33%**— que sesgaría cualquier comparación ingenua de días calendario sin control semanal.
- **Promociones SEPA (`promo1`, Modelo 3):** restringido estrictamente a las <!-- DP:promo.reporting_chains_count=4 -->4 cadenas que informan promociones (excluyendo explícitamente las <!-- DP:promo.non_reporting_chains_count=5 -->5 cadenas con 0 reportes para evitar sesgos de subregistro), se observa una señal **exploratoria** (*p* = <!-- DP:econ.m3_promo_inc_joint_p=0.003145 -->0,0031 en incidencia; *p* = <!-- DP:econ.m3_promo_depth_joint_p=0.000355 -->0,0004 en profundidad), con mayor incidencia promocional a mitad de mes y hacia fin de semana y mayor descuento medio en los días 1–5.

Esta disciplina de no declarar «confirmado» lo que aún es exploratorio no es solo un tecnicismo econométrico: en un marco de derechos sociales e incidencia pública, **la credibilidad institucional de la universidad pública exige distinguir tajantemente entre hallazgos estructurales robustos e hipótesis todavía en fase exploratoria**.

---

## 3. Implicancias prácticas para *Sur en Precios*

Asumir este diálogo conceptual transforma a *Sur en Precios* desde un comparador cívico de precios hacia una **infraestructura pública de investigación socioeconómica y auditoría distributiva**. En concreto, se desprenden cuatro líneas de acción inmediatas para el desarrollo y mantenimiento de la plataforma:

### 3.1. Consolidar la separación arquitectónica en dos capas (Capa A / Capa B)

La separación estricta implementada en el pipeline periódico —un **Paquete de Datos Congelado (Capa A)** libre de prosa interpretativa, sellado con sumas SHA-256 en `manifest.json`, desacoplado de los **Informes de Conclusiones (Capa B)** verificados automáticamente mediante `evidence_validator.py`— resuelve un problema clásico de la investigación interdisciplinaria. Permite que economistas, sociólogos, juristas y organizaciones locales trabajen sobre **exactamente la misma evidencia empírica auditable** aun cuando debatan marcos teóricos diferentes. Mantener esta frontera intacta como regla permanente del repositorio garantiza pluralismo interpretativo sin pérdida de rigor empírico.

### 3.2. Rediseñar la narrativa y las métricas visibles del portal público

Para evitar que el portal `surenprecios.unp.edu.ar` refuerce implícitamente una lectura individualizante del consumo («si gastás más es porque no comparás»), conviene incorporar cuatro mejoras de diseño centradas en el derecho a la información:

1. **Indicador explícito de estructura de mercado local:** al seleccionar cualquiera de las 7 localidades de Nivel 2, mostrar claramente que la localidad cuenta con un único supermercado informante en SEPA y que el ahorro multitienda intraurbano no aplica, contextualizando el dato frente al índice provincial y al hub más cercano.
2. **Módulo visible de «Brecha por tamaño de envase y alertas de sobrecargo»:** llevar al portal público el detector automático de *poverty penalty* y *quantity surcharges* ya operativo en el motor analítico, facilitando tanto al consumidor como a oficinas de defensa del consumidor la identificación de envases grandes más caros por kilo/litro y el control de la Resolución 4/2025.
3. **Semáforo de transparencia promocional por cadena:** dado que 5 de las 9 cadenas de Chubut reportan `0%` en `promo1` dentro de SEPA, explicitar en la interfaz qué banderas informan promociones y cuáles solo reportan precios de lista, evitando comparaciones engañosas entre comercios.
4. **Cota realista de 2 locales con distancia:** complementar el «óptimo teórico multitienda» (que puede repartir una compra en 4 o 5 sucursales distantes) con la tarjeta de **«óptimo práctico en 2 locales»** acompañada de la distancia estimada entre bocas, haciendo visible el costo de traslado y tiempo.

### 3.3. Resguardar la continuidad histórica como condición científica y política

El hallazgo operativo registrado durante el respaldo histórico —el volumen `/dev/sda3` del servidor de ingesta (`100.124.218.2`) montado en modo solo lectura (`ro` btrfs) desde el 27/11/2026— ilustra una lección crítica: **sin continuidad de captura no hay inferencia confirmatoria posible**. Para cruzar el umbral de ≥ 3 meses completos (y construir series interanuales que capturen aguinaldos, estacionalidad turística en Madryn/Cordillera y paritarias provinciales), *Sur en Precios* requiere institucionalizar:

- Mantenimiento preventivo del nodo de ingesta y monitoreo automático con alertas tempranas ante caídas o sistemas de archivos en solo lectura.
- Replicación periódica hacia un segundo nodo universitario mediante `scripts/sync_history.py` (almacén DuckDB/Parquet compacto: ~256 MB para 53 días frente a 32 GB de archivos crudos).
- Registro transparente de días de carga parcial (`feed_completeness_summary.csv`) y anomalías depuradas (`data_quality_audit.csv`), evitando cualquier depuración opaca.

---

## 4. Implicancias prácticas para el proyecto «Estrategias de consumo y posición social de hogares en Trelew»

Para el equipo de investigación dirigido por la Mag. Marina Mansilla, la articulación con *Sur en Precios* permite reorganizar el trabajo empírico en cuatro protocolos concretos que potencian —y no subordinan— su enfoque sociológico.

### 4.1. Reorientar el trabajo de campo hacia lo que SEPA no ve

Una ganancia práctica inmediata de conocer con precisión las fronteras de SEPA es **no gastar recursos de encuestadores relevando precios de supermercados formales que la plataforma censa a diario**. En cambio, el cuestionario de hogares, los diarios de consumo y las entrevistas en profundidad en Trelew pueden concentrarse en las dimensiones decisivas para la posición social que quedan fuera del dato administrativo:

- **Circuito de proximidad e informalidad:** almacenes barriales, verdulerías, carnicerías, panaderías, ferias y compras comunitarias o mayoristas, indagando el peso del **fiado**, la compra fraccionada diaria al peso y el acceso a frescos sin código EAN.
- **Estratificación financiera y promocional:** acceso desigual a bancarización formal, tarjetas de crédito, billeteras virtuales y descuentos por día de la semana (variables fuertemente segmentadas por clase social que amplían la brecha real más allá del precio de lista).
- **Trabajo doméstico y movilidad:** quién realiza las compras en el hogar, cuántas horas semanales insume buscar precios, cómo se financian los traslados hacia hipermercados periféricos (como Changomas o Vea en el acceso este de Trelew) y qué peso tienen las tarifas energéticas y el alquiler en el presupuesto patagónico.

### 4.2. Construir canastas empíricas desde los hogares (no desde el escritorio)

En lugar de congelar canastas teóricas definidas *a priori*, el proyecto puede utilizar las entrevistas y encuestas de Trelew para traducir las prácticas reales de distintos estratos socio-ocupacionales en **3 a 5 canastas YAML versionadas** (con `composition_hash` verificable) e incorporarlas al observatorio longitudinal (`evolution.sqlite` y `chubut_slots`). Esto habilita una triangulación inédita en la provincia:

1. **Inflación específica por posición social:** medir mensualmente si la canasta efectiva de los sectores populares de Trelew aumenta más rápido o con mayor volatilidad que la de los sectores medios-altos (contrastando en territorio patagónico las hipótesis de Kaplan & Schulhofer-Wohl, 2017, y Argente & Lee, 2021).
2. **Cuantificación de la brecha de acceso:** comparar el gasto real declarado por cada tipología de hogar con tres cotas objetivas calculadas en la misma semana sobre *Sur en Precios*: (a) el costo en el comercio más próximo al barrio, (b) el óptimo acotado en 2 locales y (c) el sobreprecio implícito por compra en envases pequeños (*poverty penalty*).

### 4.3. Situar a Trelew en la trama del VIRCH y en el mapa provincial

Aunque el proyecto tiene foco en Trelew, los datos muestran que Trelew funciona como **nodo metropolitano de abastecimiento** para Rawson, Playa Unión y Gaiman (corredores de 16–24 km donde el traslado hacia el hub multicanal de Trelew reduce en más de 8% el costo de la canasta líder). Al mismo tiempo, comparar Trelew con Puerto Madryn, Comodoro Rivadavia, Sarmiento y la cordillera (Esquel, Trevelin, Lago Puelo) permite distinguir qué fenómenos responden a dinámicas locales del mercado laboral trelewense y cuáles obedecen a estructuras provinciales de logística, concentración comercial y zonificación de precios.

### 4.4. Transformar los paquetes de datos en insumos para políticas públicas y exigibilidad de DESC

En la línea de **Abramovich y Courtis (2006)**, **Pisarello (2009)** y **Holmes y Sunstein (2011)** —referentes verificados en Mansilla (2023 [2022])—, los derechos económicos, sociales y culturales dejan de ser declaraciones retóricas cuando existen **indicadores objetivos, públicos y verificables** de su cumplimiento o retroceso, vinculados a responsabilidades estatales y asignaciones presupuestarias concretas. La arquitectura de *Sur en Precios* permite que el proyecto de la FCE-UNPSJB trascienda la publicación académica hacia cuatro canales de incidencia pública concreta en Chubut:

1. **Vigilancia regulatoria de la Resolución 4/2025:** remitir periódicamente a la Dirección de Defensa y Protección de los Consumidores y Usuarios del Chubut y a oficinas municipales el listado auditable de *quantity surcharges* y brechas extremas por tamaño de envase detectadas en `poverty_penalty_pairs.csv`, promoviendo controles efectivos de exhibición del precio por kilo y litro.
2. **Transparencia del régimen SEPA:** documentar formalmente ante autoridades de comercio la asimetría de carga promocional entre cadenas (4 informantes frente a 5 con cero reportes en `promo1`), señalando cómo esa omisión limita el derecho a la información adecuada y veraz del consumidor.
3. **Insumo técnico para políticas salariales, alimentarias y de transporte:** aportar evidencia periódica a concejos deliberantes, sindicatos, defensorías públicas y áreas de desarrollo social sobre el costo real diferenciado entre costa y cordillera (+11,6%), el impacto regresivo de la falta de liquidez (+17,24%) y la relación entre tarifa de transporte interurbano en el VIRCH y acceso a alimentos más baratos —en sintonía con la crítica de **Lo Vuolo et al. (2004)** hacia respuestas meramente asistenciales que ignoran el costo real de reproducción de la vida—.
4. **Respaldo probatorio con cadena de custodia digital:** gracias al sellado SHA-256 de Capa A y al registro explícito de anomalías y potencia estadística, los informes periódicos de la FCE-UNPSJB pueden citarse en dictámenes técnicos, audiencias públicas o presentaciones institucionales con plena trazabilidad reproducible.

---

## 5. Hoja de ruta operativa en tres horizontes

| Horizonte | Acciones en *Sur en Precios* (OERNP / Ingeniería) | Acciones en el proyecto Trelew / Chubut (FCE — UNPSJB) | Entregable conjunto verificable |
| :--- | :--- | :--- | :--- |
| **Inmediato (0–1 mes)** | Reparar el volumen `/dev/sda3` en `100.124.218.2`, restablecer la ingesta diaria y programar réplica automática con `sync_history.py`. Incorporar aviso de localidades monocadena y transparencia de `promo1` en la UI. | Aportar el documento de formulación interno del proyecto de Trelew y los PDFs locales de Mansilla (2009, 2016) para completar la bibliografía verificada. Alinear preguntas de campo sobre comercio informal, fiado, billeteras y tiempo de compra. | Repositorio sincronizado sin brechas + matriz bibliográfica ampliada + guía de encuesta complementaria a SEPA. |
| **Corto plazo (3–6 meses)** | Acumular ≥ 3 meses calendario completos en `chubut_history.duckdb` para habilitar la transición automática de `EXPLORATORY` a `CONFIRMATORY` en los modelos 1–3 sobre días del mes y promociones. | Tipificar 3–5 canastas YAML desde el trabajo de campo de Trelew y registrarlas en el seguimiento longitudinal diario; georreferenciar barrios muestreados frente a las 8 sucursales de Trelew y red de transporte. | Primer **Informe Periódico Confirmatorio** de ciclos intramensuales y evolución inflacionaria por posición social en Trelew y Chubut. |
| **Mediano plazo (6–12 meses)** | Exponer en `surenprecios.unp.edu.ar` el panel ciudadano de *poverty penalty* / *quantity surcharges* y la estrategia realista de 2 locales con distancia. | Elaborar *policy briefs* periódicos desde la FCE-UNPSJB para municipios del VIRCH, Defensa del Consumidor y legislatura provincial articulando evidencia empírica y exigibilidad de DESC. | Observatorio interdisciplinario permanente de consumo, desigualdad territorial y derechos sociales en Chubut. |

---

## 6. Resguardos metodológicos y transparencia documental

Para sostener la integridad científica de esta propuesta conjunta, resultan innegociables tres resguardos permanentes:

1. **Compuerta de potencia estadística:** todo hallazgo relativo a diferencias de precios o promociones por *día del mes* mantiene carácter estrictamente **exploratorio** (<!-- DP:power.status=EXPLORATORY -->`EXPLORATORY`) mientras la serie inmutable cuente con menos de 3 meses calendario completos.
2. **Frontera del canal formal:** ninguna inferencia basada exclusivamente en SEPA debe extrapolarse sin trabajo de campo al comercio de proximidad no informante ni a precios netos con reintegros financieros; asimismo, Lago Puelo interactúa cotidianamente con El Bolsón (Río Negro, `AR-R`), fuera del recorte jurisdiccional `AR-U`.
3. **Trazabilidad bibliográfica sin atribuciones no verificadas:** el diálogo con la obra de la Mag. Marina Yolanda Mansilla en este artículo se apoya exclusivamente en sus textos verificados de acceso abierto (**Mansilla & García, 2007**; registro oficial SEDICI-UNLP de **Mansilla, 2023 [2022]**) y en las fuentes citadas directamente dentro de ellos. El documento interno del proyecto *«Estrategias de consumo y posición social de hogares en Trelew»*, el antecedente institucional *«¿Comemos lo que queremos o comemos lo que podemos?»* (Dir. Lic. Stella Maris Miguel, UNPSJB) y las ponencias indexadas sin PDF abierto recuperado (**Mansilla, 2009; 2016**) se mantienen expresamente registrados como fuentes pendientes de provisión local. Asimismo, se excluyeron explícitamente trabajos del investigador homónimo Héctor Mansilla (UNC/UNVM) para resguardar la exactitud autoral.

---

## 7. Referencias bibliográficas verificadas

### 7.1. Publicaciones verificadas de Mag. Marina Yolanda Mansilla y fuentes citadas directamente en ellas

- Abramovich, V., & Courtis, C. (2006). *El umbral de la ciudadanía: el significado de los derechos sociales en el estado social constitucional*. Buenos Aires: Editores del Puerto. *(Citado en Mansilla, 2023 [2022], p. 9).*
- Deleuze, G., & Guattari, F. (1980). *Mille plateaux*. París: Les Éditions de Minuit. *(Citado en Mansilla & García, 2007, pp. 2–3 y p. 7).*
- Holmes, S., & Sunstein, C. R. (2011). *El costo de los derechos: por qué la libertad depende de los impuestos*. Buenos Aires: Siglo XXI Editores. *(Citado en Mansilla, 2023 [2022]).*
- Lo Vuolo, R., Barbeito, A., Pautassi, L., & Rodríguez Enríquez, C. (2004). *La pobreza... de la política contra la pobreza*. Buenos Aires: CIEPP / Miño y Dávila. *(Citado en Mansilla & García, 2007, p. 7).*
- Mansilla, M., & García, P. S. (2007). *La lógica de la inclusión: pobreza y derechos sociales*. XXVI Congreso de la Asociación Latinoamericana de Sociología (ALAS), Guadalajara. Acta Académica. https://www.aacademica.org/000-066/472
- Mansilla, M. (2023 [ponencia 2022]). Sentencias judiciales y formación discursiva: entre lo dicho y lo decible sobre los derechos económicos, sociales y culturales. En *XXII Congreso Nacional y XII Latinoamericano de Sociología Jurídica* (pp. 58–69). Facultad de Ciencias Jurídicas y Sociales, Universidad Nacional de La Plata (SEDICI). https://sedici.unlp.edu.ar/handle/10915/165708
- Pisarello, G. (2009). *Los derechos sociales como derechos justiciables: potencialidades y límites*. *(Citado como «Pisarello, 2009:4» en Mansilla, 2023 [2022]).*
- Rajchman, J. (2000). *The Deleuze Connections*. Boston: MIT Press. *(Citado en Mansilla & García, 2007, pp. 2–3 y p. 7).*

### 7.2. Publicaciones indexadas de Mag. Marina Yolanda Mansilla pendientes de verificación de PDF completo

- Mansilla, M. (2009). *¿Qué dice Su Señoría?... con la letra de los derechos. Acceso a la Justicia, Igualdad y Derechos Sociales. Perspectivas para el activismo judicial*. XXVII Congreso de la Asociación Latinoamericana de Sociología (ALAS) y VIII Jornadas de Sociología de la UBA, Buenos Aires.
- Mansilla, M. (2016). *Crédito a la igualdad. Capital social global y derecho de acceso a la justicia*. IX Jornadas de Sociología de la Universidad Nacional de La Plata (FaHCE, Ensenada; ISSN 2250-8465).

### 7.3. Microeconomía empírica del consumo, índices, dispersión minorista y marco normativo

- Agrawal, J., Grimm, P. E., & Srinivasan, N. (1993). Quantity surcharges on groceries. *The Journal of Consumer Affairs*, *27*(2), 335–356. https://doi.org/10.1111/j.1745-6606.1993.tb00752.x
- Aguiar, M., & Hurst, E. (2007). Life-cycle prices and production. *American Economic Review*, *97*(5), 1533–1559. https://doi.org/10.1257/aer.97.5.1533
- Allcott, H., Diamond, R., Dubé, J.-P., Handbury, J., Rahkovsky, I., & Schnell, M. (2019). Food deserts and the causes of nutritional inequality. *The Quarterly Journal of Economics*, *134*(4), 1793–1844. https://doi.org/10.1093/qje/qjz015
- Argente, D., & Lee, M. (2021). Cost of living inequality during the Great Recession. *Journal of the European Economic Association*, *19*(2), 913–952. https://doi.org/10.1093/jeea/jvaa018
- Cavallo, A., & Rigobon, R. (2016). The Billion Prices Project: Using online prices for measurement and research. *Journal of Economic Perspectives*, *30*(2), 151–178. https://doi.org/10.1257/jep.30.2.151
- DellaVigna, S., & Gentzkow, M. (2019). Uniform pricing in U.S. retail chains. *The Quarterly Journal of Economics*, *134*(4), 2011–2084. https://doi.org/10.1093/qje/qjz019
- Goldin, J., Homonoff, T., & Meckel, K. (2022). Issuance and incidence: SNAP benefit cycles and grocery prices. *American Economic Journal: Economic Policy*, *14*(1), 152–178. https://doi.org/10.1257/pol.20190777
- Griffith, R., Leibtag, E., Leicester, A., & Nevo, A. (2009). Consumer shopping behavior: How much do consumers save? *Journal of Economic Perspectives*, *23*(2), 99–120. https://doi.org/10.1257/jep.23.2.99
- Hastings, J., & Washington, E. (2010). The first of the month effect: Consumer behavior and store responses. *American Economic Journal: Economic Policy*, *2*(2), 142–162. https://doi.org/10.1257/pol.2.2.142
- Instituto Nacional de Estadística y Censos. (2016). *La medición de la pobreza y la indigencia en la Argentina* (Metodología INDEC N° 22). INDEC. https://www.indec.gob.ar/ftp/cuadros/sociedad/EPH_metodologia_22_pobreza.pdf
- Instituto Nacional de Estadística y Censos. (2019a). *Encuesta Nacional de Gastos de los Hogares 2017-2018: Informe de gastos* (ISBN 978-950-896-563-9). INDEC.
- Instituto Nacional de Estadística y Censos. (2019b). *Metodología del Índice de precios al consumidor (IPC). Base diciembre 2016=100* (Metodología INDEC N° 32; ISBN 978-950-896-558-5). INDEC.
- International Monetary Fund, International Labour Organization, Organisation for Economic Co-operation and Development, Statistical Office of the European Union, United Nations Economic Commission for Europe, & World Bank. (2020). *Consumer price index manual: Concepts and methods*. International Monetary Fund. https://doi.org/10.5089/9781484354841.069
- Kaplan, G., & Menzio, G. (2015). The morphology of price dispersion. *International Economic Review*, *56*(4), 1165–1206. https://doi.org/10.1111/iere.12134
- Kaplan, G., & Schulhofer-Wohl, S. (2017). Inflation at the household level. *Journal of Monetary Economics*, *91*, 19–38. https://doi.org/10.1016/j.jmoneco.2017.08.002
- Kunreuther, H. (1973). Why the poor may pay more for food: Theoretical and empirical evidence. *The Journal of Business*, *46*(3), 368–383. https://doi.org/10.1086/295546
- Mendoza, R. U. (2011). Why do the poor pay more? Exploring the poverty penalty concept. *Journal of International Development*, *23*(1), 1–28. https://doi.org/10.1002/jid.1504
- Orhun, A. Y., & Palazzolo, M. (2019). Frugality is hard to afford. *Journal of Marketing Research*, *56*(1), 1–17. https://doi.org/10.1177/0022243718821660
- Secretaría de Comercio. (2016, 15 de febrero). *Resolución 12/2016: Créase el Sistema Electrónico de Publicidad de Precios Argentinos (SEPA)*. Boletín Oficial de la República Argentina, N° 33.316.
- Secretaría de Industria y Comercio. (2025, enero). *Resolución 4/2025: Exhibición de precios y precio por unidad de medida (deroga Resolución 7/2002)*. Boletín Oficial de la República Argentina.
- Stigler, G. J. (1961). The economics of information. *Journal of Political Economy*, *69*(3), 213–225. https://doi.org/10.1086/258464
- Widrick, S. M. (1979). Measurement of incidents of quantity surcharge among selected grocery products. *The Journal of Consumer Affairs*, *13*(1), 99–107. https://doi.org/10.1111/j.1745-6606.1979.tb00131.x
