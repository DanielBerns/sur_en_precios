# Uso de *Sur en Precios* como infraestructura empírica de alta frecuencia para el proyecto «Estrategias de consumo y posición social de hogares en Trelew»

**Propuesta técnico-metodológica, guía operativa multinivel y caso demostrativo con datos actualizados del mercado minorista de Trelew y Chubut (Versión 1)**

---

| Campo | Detalle |
| :--- | :--- |
| **Proyecto destinatario** | *«Estrategias de consumo y posición social de hogares en Trelew»* |
| **Dirección del proyecto** | Lic. Marina Yolanda Mansilla |
| **Unidad académica** | Facultad de Ciencias Económicas (FCE) — Universidad Nacional de la Patagonia San Juan Bosco (UNPSJB), Sede Trelew |
| **Plataforma articulada** | **Sur en Precios** ([https://surenprecios.unp.edu.ar/](https://surenprecios.unp.edu.ar/)) — Observatorio de Economía de los Recursos Naturales de la Patagonia (OERNP, FCE-UNPSJB) |
| **Corte empírico vigente** | Catálogo regional sincronizado `public.sqlite` (ventana móvil **20–26/11/2026**, validado contra `surenprecios.unp.edu.ar` al **26/11/2026**); serie longitudinal `evolution.sqlite` (**28 corridas diarias**, **26/10–26/11/2026**); consultas ejecutadas mediante el servidor MCP local `sur-en-precios-mcp` |
| **Versión y fecha** | Versión 1 (datos actualizados) — 27 de noviembre de 2026 |

---

## Resumen ejecutivo

El estudio riguroso de las estrategias de consumo de los hogares y su relación con la posición social en ciudades intermedias patagónicas como Trelew requiere contrastar las prácticas declaradas por las unidades domésticas con la **estructura efectiva de precios, surtido y dispersión comercial** que ofrece el entorno minorista local. Si bien las estadísticas oficiales —como el Índice de Precios al Consumidor (IPC) regional y la valorización mensual de la Canasta Básica Alimentaria (CBA) y Total (CBT)— brindan un marco macroeconómico indispensable, su grado de agregación impide observar fenómenos determinantes en la economía cotidiana de distintos estratos socioeconómicos: la sustitución entre marcas, la dispersión intraurbana entre sucursales, el costo unitario diferencial según tamaño de envase (*poverty penalty*) y la divergencia inflacionaria entre canastas específicas.

El presente documento propone una hoja de ruta técnico-metodológica para incorporar **Sur en Precios** —plataforma pública de código abierto desarrollada en el marco del Observatorio de Economía de los Recursos Naturales de la Patagonia (FCE-UNPSJB) sobre los datos abiertos diarios del Sistema Electrónico de Publicidad de Precios Argentinos (SEPA, *Precios Claros*)— como infraestructura empírica de apoyo al proyecto *«Estrategias de consumo y posición social de hogares en Trelew»*, dirigido por la Lic. Marina Yolanda Mansilla. La propuesta se apoya estrictamente en las **capacidades actualmente operativas** del sistema, estructurando su adopción en tres niveles progresivos: (1) uso operativo sin programación mediante el portal web y exportación JSON/YAML; (2) seguimiento longitudinal reproducible vía consola (`CLI`) y base histórica `evolution.sqlite`; y (3) análisis cuantitativo avanzado mediante el servidor local de Protocolo de Contexto de Modelo (`MCP`, `sur-en-precios-mcp`) y consultas SQLite en modo de solo lectura.

Para demostrar su potencial analítico, todos los ejercicios empíricos de esta **Versión 1** fueron ejecutados sobre las bases actualizadas del servidor de ingesta de la UNPSJB al **26 de noviembre de 2026** (ventana móvil **20–26/11/2026**, con **42.603 EANs únicos activos** en las 8 sucursales geolocalizadas de Trelew y **370.551 observaciones** en 11 localidades de Chubut) y la serie histórica real de **28 fechas diarias** en `evolution.sqlite` (**26/10–26/11/2026**), verificando en vivo el funcionamiento del servidor MCP local con paridad exacta al peso frente al portal público [surenprecios.unp.edu.ar](https://surenprecios.unp.edu.ar/). Los hallazgos principales son:

1. **Sustitución de marcas y asimetría de dispersión (26/11/2026):** entre dos canastas de 10 bienes esenciales con idénticas cantidades físicas, pasar de marcas líderes (**\$69.863** ARS de referencia) a alternativas económicas (**\$51.129** ARS) reduce el gasto en **26,8% (\$18.734)**. Sin embargo, la canasta económica presenta casi el doble de dispersión intraurbana (**29,94%** frente a **16,91%**) y menor disponibilidad simultánea en un solo local (4/8 sucursales completas frente a 6/8), elevando el retorno de la búsqueda multitienda al **10,06% (\$5.110)** frente al **1,21% (\$789)** en marcas líderes. La brecha combinada entre compra única tradicional en primeras marcas (**\$71.252**) y óptimo multitienda en alternativas económicas (**\$45.710**) alcanza **\$25.542 (-35,8%)**.
2. **Penalización por tamaño de envase (*poverty penalty*) e inversiones puntuales (26/11/2026):** en 12 de 13 pares verificados de idéntica marca y línea en Trelew mediante el servidor MCP (`get_article_price_stats`), el envase pequeño resultó más costoso por unidad de medida (`$/kg` o `$/L`), con recargos de hasta **+83,1%** en arroz largo fino, **+79,5%** en shampoo, **+64,3%** en mayonesa, **+56,5%** en leche en polvo y **+48,6%** en manteca. A la vez, el sistema detectó un sobrecargo por cantidad (*quantity surcharge*) en aceite de girasol Cocinero (`-9,3%` más barato por litro en 900 ml que en 1,5 L).
3. **Fijación uniforme intrarred, serie longitudinal real y gradiente provincial:** en el catálogo vigente de Trelew (`42.603` EANs), las 4 sucursales de La Anónima exhiben fijación prácticamente uniforme (`100,20–100,34` sobre el índice ciudad y totales idénticos en ambas canastas), mientras Changomas (`28.443` EANs, 66,8% del surtido urbano) e Hipermercado Carrefour (`15.760` EANs, índice `97,53` y liderazgo en 60,3% de los productos comparables) concentran el mayor volumen. En `evolution.sqlite` (`26/10–26/11/2026`), las herramientas MCP verificaron tanto la descomposición real de impulsores de inflación en Comodoro Rivadavia (`+1,94%`) y Rada Tilly (`+4,72%`) como el bloqueo automático de sesgos por quiebre de stock en Trelew (`comparable_with_prev = False`). Finalmente, la evaluación de las 11 ciudades de Chubut evidencia una zonificación tarifaria nítida entre el corredor costero-VIRCH (Trelew y Puerto Madryn) y la cordillera (`+2,8% a +3,0%` en el índice censal y `+22,5%` en la canasta de 6 líderes en Esquel, Trevelin y Lago Puelo).

**Palabras clave:** estrategias de consumo, posición social, dispersión de precios, *poverty penalty*, precios de alta frecuencia, SEPA, MCP, Trelew, Chubut.

---

## 1. Introducción y pertinencia institucional

Comprender cómo los hogares de Trelew organizan sus decisiones de abastecimiento en función de su inserción socioeconómica plantea un desafío metodológico clásico en la economía aplicada: articular la **dimensión de demanda** (ingresos, composición familiar, hábitos, restricciones de tiempo y movilidad relevados mediante encuestas o entrevistas) con la **dimensión de oferta minorista** (precios efectivos, variedad disponible, estructura de envases y distribución territorial de comercios). Cuando el análisis de campo carece de microdatos locales de precios actualizados, las estimaciones del esfuerzo presupuestario de cada estrato suelen descansar en índices agregados que promedian realidades heterogéneas y ocultan mecanismos concretos de ajuste doméstico.

En la Facultad de Ciencias Económicas (FCE) de la Universidad Nacional de la Patagonia San Juan Bosco (UNPSJB) existe actualmente una oportunidad directa de sinergia intra-institucional. El proyecto de investigación *«Estrategias de consumo y posición social de hogares en Trelew»*, dirigido por la **Lic. Marina Yolanda Mansilla**, puede apoyarse sin costos de licenciamiento ni infraestructura adicional en **Sur en Precios** ([https://surenprecios.unp.edu.ar/](https://surenprecios.unp.edu.ar/)), plataforma pública desarrollada dentro de la propia FCE-UNPSJB a través del Observatorio de Economía de los Recursos Naturales de la Patagonia (OERNP). El sistema cosecha, limpia, clasifica taxonómicamente y analiza a diario los archivos abiertos oficiales del Sistema Electrónico de Publicidad de Precios Argentinos (SEPA, *Precios Claros*) para la provincia del Chubut (`AR-U`), abarcando **11 localidades**, **9 cadenas comerciales** y las **8 sucursales** de supermercados que informan en Trelew.

El objetivo de esta **Versión 1** es presentar al equipo de investigación una **propuesta técnico-metodológica inmediatamente utilizable**, ceñida estrictamente a las funcionalidades vigentes de *Sur en Precios* y respaldada en su totalidad por las bases actualizadas al **26 de noviembre de 2026** y por pruebas efectivas de su servidor MCP local. En consecuencia, el reporte: (a) fundamenta el vínculo entre los datos que produce la plataforma y la literatura económica sobre consumo, costo de vida, dispersión de precios y accesibilidad espacial; (b) detalla una guía operativa en tres niveles adaptada a distintos perfiles técnicos del equipo; (c) demuestra empíricamente su aplicación sobre datos vigentes de Trelew y las 11 ciudades de Chubut; (d) sugiere protocolos de integración con el trabajo de campo del proyecto; y (e) explicita con rigor las limitaciones metodológicas de la fuente SEPA y los resguardos necesarios para preservar la validez de las inferencias.

---

## 2. Marco teórico-metodológico y anclaje bibliográfico

La pertinencia científica de integrar *Sur en Precios* en un proyecto de Ciencias Económicas sobre estrategias de consumo y posición social se sustenta en tres cuerpos de literatura convergentes: (1) economía del consumo y heterogeneidad del costo de vida; (2) medición de precios de alta frecuencia y metodología de índices; y (3) economía de la búsqueda, dispersión minorista y geografía urbana del abastecimiento.

### 2.1. Economía del consumo, estratificación del gasto y heterogeneidad inflacionaria

Desde la formulación original de la ley de Engel (Engel, 1857) y su validación comparada internacional (Houthakker, 1957), la economía empírica establece que la proporción del ingreso destinada a alimentos y bienes de primera necesidad decrece a medida que aumenta el bienestar material del hogar. En la Argentina, la Encuesta Nacional de Gastos de los Hogares (ENGHo) 2017–2018 confirma fuertes asimetrías en la estructura de gasto entre quintiles de ingresos y regiones estadísticas, incluyendo la región Patagonia (Instituto Nacional de Estadística y Censos [INDEC], 2019a), base empírica a partir de la cual se construyen las ponderaciones del consumo y la relación entre Canasta Básica Alimentaria (CBA) y Canasta Básica Total (CBT) mediante el coeficiente de Engel (INDEC, 2016).

Sin embargo, la literatura microeconómica reciente basada en datos de escáner y registros detallados de compra demuestra que la desigualdad en el costo de vida no obedece únicamente a diferencias en las ponderaciones entre grandes rubros. **Kaplan y Schulhofer-Wohl (2017)** analizaron la inflación a nivel de hogar individual y comprobaron que la mayor parte de la heterogeneidad inflacionaria proviene de **variaciones en los precios efectivamente pagados por categorías similares de bienes**, asociadas a la selección de marcas, presentaciones y comercios dentro de una misma ciudad. En la misma línea, **Argente y Lee (2021)** documentaron que, durante episodios recesivos, los hogares de menores ingresos experimentan tasas de inflación significativamente mayores que los de altos ingresos debido a una menor capacidad de sustituir hacia variedades más económicas y a dinámicas de precios diferenciadas entre productos de gama baja y alta. Por su parte, **Jaravel (2019)** evidenció que la innovación comercial y la entrada de nuevas variedades se concentran desproporcionadamente en segmentos de mayor poder adquisitivo, amplificando brechas persistentes en la evolución del costo de vida por estrato.

Un segundo mecanismo estructural que vincula posición social y precios minoristas es la denominada **«penalización de la pobreza» (*poverty penalty*)**. **Kunreuther (1973)** formalizó teórica y empíricamente por qué los hogares de menores ingresos terminan pagando un mayor precio por unidad física de alimento: las restricciones presupuestarias de corto plazo y la limitada capacidad de almacenamiento impiden afrontar el desembolso inicial de envases grandes o familiares, forzando la compra frecuente de formatos pequeños. **Mendoza (2011)** sistematizó este concepto como una prima de precio enfrentada por sectores vulnerables derivada de restricciones de liquidez, acceso comercial y escala de compra. Con microdatos de panel de hogares, **Orhun y Palazzolo (2019)** demostraron bajo el sugestivo título *«Frugality Is Hard to Afford»* que la restricción de liquidez reduce sustancialmente la probabilidad de aprovechar descuentos por volumen (*bulk buying*) y rebajas temporales en bienes almacenables, generando pérdidas acumuladas que agravan la desigualdad real del consumo.

Al mismo tiempo, la literatura sobre comportamiento del consumidor advierte que la relación entre tamaño de envase y precio unitario no es monotónica en todos los productos. **Widrick (1979)** y **Agrawal et al. (1993)** documentaron la existencia recurrente de **sobrecargos por cantidad (*quantity surcharges*)**, situaciones en las que una presentación mayor exhibe un precio por kilogramo o litro superior al envase más pequeño de la misma marca. En el plano regulatorio argentino, esta problemática motiva la obligatoriedad de exhibir el **precio por unidad de medida** (`$/kg`, `$/L`, `$/m`) en góndola —históricamente regida por la Resolución 7/2002 y ratificada y actualizada por la **Resolución 4/2025** de la Secretaría de Industria y Comercio (2025)—. La normalización automática de precios unitarios que ejecuta *Sur en Precios* permite operacionalizar ambas hipótesis (penalización por envase chico e inversiones por cantidad) de forma sistemática sobre las góndolas de Trelew.

### 2.2. Precios de alta frecuencia, datos abiertos SEPA y metodología de índices

Durante la última década, la disponibilidad masiva de precios digitales y registros administrativos diarios transformó la medición empírica de la inflación y la microeconomía de precios. **Cavallo y Rigobon (2016)** mostraron mediante el *Billion Prices Project* que los datos de alta frecuencia permiten construir índices diarios, estudiar la rigidez nominal y analizar dinámicas de precios relativos a nivel de código de barras (EAN/GTIN) que los relevamientos muestrales tradicionales no alcanzan a desagregar. Asimismo, **Cavallo (2017)** verificó en diez países —incluida la Argentina— un elevado grado de coincidencia entre los precios publicados por grandes cadenas multicanal y los precios observados presencialmente en sucursales físicas, validando el uso riguroso de bases digitales para investigación aplicada cuando se explicitan sus márgenes de diferencia (en especial promociones locales).

En la Argentina, la creación del **Sistema Electrónico de Publicidad de Precios Argentinos (SEPA)** mediante la **Resolución 12/2016** de la Secretaría de Comercio (2016) estableció la obligación para las empresas de supermercados y cadenas minoristas de informar diariamente sus precios de venta por sucursal y por producto identificado mediante código EAN, originando el conjunto de datos abiertos *Precios Claros*. Mientras el IPC nacional del INDEC (2019b) ofrece la referencia oficial agregada para la región Patagonia a partir de un diseño muestral mensual de 39 aglomerados urbanos, la base SEPA —procesada y estructurada por *Sur en Precios*— aporta un complemento microeconómico censal sobre el canal supermercadista formal en ciudades específicas como Trelew.

Desde el punto de vista de la teoría de números índice, *Sur en Precios* adopta como indicador central de tendencia el **Precio de Referencia**, definido como la **media geométrica** de los precios positivos observados para un código EAN en las $n$ sucursales activas de una ciudad:

$$P_{\text{ref}}(e, c) = \exp\!\left(\frac{1}{n}\sum_{i=1}^{n}\ln P_{e,i}\right) = \left(\prod_{i=1}^{n} P_{e,i}\right)^{1/n}$$

Esta especificación es directamente coherente con el **índice elemental de Jevons** (razón de medias geométricas), recomendado explícitamente como estándar preferente para agregaciones elementales sin ponderaciones de gasto por el *Consumer Price Index Manual: Concepts and Methods* elaborado conjuntamente por el Fondo Monetario Internacional, la Organización Internacional del Trabajo, la OCDE, Eurostat, la UNECE y el Banco Mundial (International Monetary Fund [IMF] et al., 2020). A diferencia de la media aritmética (índice de Dutot o de Carli), la media geométrica satisface propiedades axiomáticas fundamentales —invarianza a escala, reversibilidad temporal y transitividad—, resulta menos vulnerable a sesgos por valores atípicos extremos en una sucursal y captura implícitamente un grado unitario de elasticidad de sustitución entre puntos de venta (IMF et al., 2020).

### 2.3. Búsqueda de precios, dispersión comercial y geografía urbana del consumo

La persistencia de precios distintos para un producto físicamente idéntico (mismo EAN) dentro de un mismo mercado local constituye el punto de partida de la economía de la información inaugurada por **Stigler (1961)**. Debido a que obtener información de precios y trasladarse entre establecimientos insume tiempo y dinero, los consumidores ejecutan estrategias de búsqueda acotadas que sostienen equilibrios con dispersión positiva, fenómeno ampliamente verificado en mercados minoristas modernos (**Sorensen, 2000**; **Kaplan y Menzio, 2015**).

Para una investigación sobre *estrategias de consumo y posición social*, la dispersión de precios cobra especial relevancia cuando se la analiza junto a la **asignación doméstica del tiempo**. **Aguiar y Hurst (2007)** demostraron que los hogares sustituyen sistemáticamente gasto monetario por tiempo dedicado a buscar mejores precios (*shopping intensity*) y producción doméstica, de modo que dos familias con igual gasto nominal pueden alcanzar niveles de consumo real distintos según su disponibilidad de tiempo y costo de oportunidad laboral. Complementariamente, **Griffith et al. (2009)** cuantificaron en el Reino Unido los ahorros efectivos derivados de cuatro estrategias observables: comprar en oferta, comprar en formatos grandes, elegir cadenas más económicas y sustituir hacia marcas económicas o propias, mostrando que la combinación de estrategias varía sistemáticamente según el estrato socioeconómico y la estructura del hogar.

Finalmente, la dimensión espacial introduce dos hallazgos clave para interpretar el mapa comercial de Trelew y Chubut. Por un lado, **DellaVigna y Gentzkow (2019)** demostraron que las grandes cadenas minoristas tienden a aplicar **fijación uniforme de precios (*uniform pricing*)** entre todas sus sucursales de una misma zona, independientemente de las diferencias de ingreso del barrio donde se ubica cada local; esto implica que la desigualdad espacial del acceso a mejores precios depende menos de la discriminación de precios dentro de una misma cadena y más de **qué cadenas y formatos están físicamente accesibles** en cada sector de la ciudad o en cada localidad de la provincia. Por otro lado, **Allcott et al. (2019)** analizaron los determinantes espaciales de la desigualdad en el acceso alimentario, subrayando la interacción entre la geografía de la oferta minorista (hipermercados periféricos vs. comercios de proximidad), los costos de transporte y las restricciones de la demanda.

---

## 3. Arquitectura y capacidades actuales de *Sur en Precios* para la investigación

**Sur en Precios** está diseñado bajo una **arquitectura hexagonal (puertos y adaptadores)** que separa el núcleo de lógica económica y estadística (`sur_en_precios.domain`) de los mecanismos de ingesta, almacenamiento y presentación (`adapters`, `web`, `tools` y `mcp`). El sistema procesa los archivos comprimidos diarios del conjunto oficial SEPA (`datos.produccion.gob.ar/dataset/sepa-precios`), filtra las sucursales de la provincia del Chubut (`AR-U`), estandariza descripciones comerciales, extrae marcas y presentaciones métricas (`g`, `kg`, `ml`, `L`, `u`), clasifica los productos en una taxonomía de **12 departamentos y 69 subcategorías** y mantiene una arquitectura de bases SQLite desacopladas (`public.sqlite`, `evolution.sqlite`, `user_data.sqlite` y `control.sqlite`).

```mermaid
flowchart LR
    SEPA["SEPA Precios Claros<br/>(Archivos diarios CSV | )"] --> Harvest["Ingesta y ETL Regional AR-U<br/>(Limpieza, EAN, Taxonomía, $/kg-L)"]
    Harvest --> PubDB[("public.sqlite<br/>Ventana móvil 7 días (20–26/11)<br/>42.603 EANs Trelew · 11 localidades")]
    PubDB --> Sync["Sincronización Red/Green<br/>(Sin caída de servicio)"]
    Sync --> Portal["Nivel 1: Portal Web Público<br/>surenprecios.unp.edu.ar<br/>Buscador · Canastas · Optimizador JSON"]
    PubDB --> EvoEval["Evaluador Longitudinal<br/>run_basket_evolution<br/>(Canastas YAML + composition_hash)"]
    EvoEval --> EvoDB[("evolution.sqlite<br/>Serie histórica permanente<br/>28 fechas (26/10–26/11/2026)")]
    EvoDB --> CLI["Nivel 2: Reportes CLI y HTML<br/>CSV / JSON · Tendencias · Rankings"]
    PubDB --> MCP["Nivel 3: Servidor MCP (14 tools)<br/>y SQLite Read-Only (Python/QGIS)"]
    EvoDB --> MCP
```

Dos decisiones técnicas actualmente implementadas resultan particularmente valiosas para la investigación académica:

1. **Separación entre catálogo operativo y serie histórica permanente:** `public.sqlite` mantiene una **ventana móvil de 7 días** deduplicada al último precio observado por par `(ean, store_code)` (al **26/11/2026**, abarca el período `2026-11-20` a `2026-11-26` con `85.347` artículos catalogados y `370.551` observaciones activas en Chubut), mientras que `evolution.sqlite` es una **base longitudinal permanente** —gestionada con migraciones Alembic y nunca borrada— que acumula diariamente los totales mínimo, de referencia y máximo, los comercios líderes, la dispersión y el detalle artículo por artículo (`evolution_daily_items`).
2. **Privacidad por diseño (*zero-PII*) y canastas desacopladas por EAN:** el portal público no recopila correos electrónicos, teléfonos ni datos personales identificables; las cuentas utilizan exclusivamente un nombre seudónimo y contraseña con hash Bcrypt. Cada artículo dentro de una canasta se vincula mediante su código de barras estándar **EAN** y admite cantidades enteras (`quantity`) y ponderadores fraccionarios (`numerator`/`denominator`), garantizando continuidad frente a las actualizaciones diarias del catálogo.

La **Tabla 1** mapea las dimensiones analíticas del proyecto de investigación con los componentes vigentes en *Sur en Precios*.

| Dimensión del proyecto de investigación | Indicador económico operativo | Módulo / Capacidad actual en *Sur en Precios* | Nivel de uso |
| :--- | :--- | :--- | :--- |
| **Sustitución de marcas según estrato** | Brecha de gasto entre canastas de marcas líderes y alternativas económicas con igual cantidad física | Armado de canastas en `/baskets` o `/optimize` + exportación YAML / JSON (`BasketYamlService`, `BasketOptimizerService`) | Nivel 1 y 2 |
| **Estrategia de búsqueda multitienda (*shopping around*)** | Ahorro monetario y % entre mejor/peor supermercado único y asignación óptima artículo por artículo | `BasketOptimizerService` (`/optimize`, `optimize_basket` en MCP, `evolution_daily_summaries`) | Nivel 1, 2 y 3 |
| **Penalización por envase pequeño (*poverty penalty*)** | Precio normalizado por kilogramo, litro o unidad (`$/kg`, `$/L`, `$/u`) entre formatos chicos y grandes | `calculate_unit_price` almacenado en `DailyPrice.unit_price`, visible en `/optimize`, JSON y `get_article_price_stats` (MCP) | Nivel 1 y 3 |
| **Dispersión de precios intraurbana** | Brecha porcentual $(P_{\max}-P_{\min})/P_{\min}\times 100$ y coeficiente de variación (`stddev / mean`) | `PriceMetricsCalculator` (`DailyProductMetric`), ficha `/article/<EAN>` y `get_article_price_stats` (MCP) | Nivel 1 y 3 |
| **Geografía comercial y accesibilidad urbana** | Coordenadas geográficas, surtido activo por boca y nivel de precios relativo por cadena/sucursal | Tabla `points_of_sale` (`latitude`, `longitude`, `address`, `brand_name`) y `list_stores` (MCP) | Nivel 1 y 3 |
| **Inflación heterogénea e impulsores por ítem** | Variación temporal protegida por `composition_hash` y contribución en puntos porcentuales por artículo | `evolution.sqlite`, `build_trend`, `calculate_inflation_drivers` (`run_basket_evolution` y MCP) | Nivel 2 y 3 |
| **Posición relativa de Trelew en Chubut** | Brecha porcentual de costo de canasta y ranking de las 11 localidades frente a la media geométrica provincial | `compare_cities` (`run_basket_evolution --report compare`, `compare_cities_basket` y `optimize_basket` en MCP) | Nivel 1, 2 y 3 |

---

## 4. Guía operativa multinivel: cómo usar *Sur en Precios* en el proyecto

Para contemplar la diversidad de perfiles dentro de un equipo universitario de Ciencias Económicas, se propone una adopción escalonada en **tres niveles progresivos**, todos respaldados y verificados sobre la implementación actual del sistema.

### 4.1. Nivel 1: Uso operativo sin programación (Portal web y reportes JSON/YAML)

Este nivel requiere únicamente un navegador web ingresando en [https://surenprecios.unp.edu.ar/](https://surenprecios.unp.edu.ar/) y permite al equipo realizar exploraciones, validar canastas y descargar matrices de precios sin escribir código.

1. **Exploración del catálogo local (`/productos` y `/departments`):**
   - Seleccionar **`Trelew`** en el selector de localidades (11 ciudades de Chubut).
   - Filtrar por texto libre (búsqueda flexible o exacta), marca, rango de precios o navegar la taxonomía de **12 departamentos y 69 subcategorías**.
   - Al ingresar a cualquier artículo (`/article/<EAN>?city=Trelew`), el portal presenta el **Precio Mínimo**, el **Precio de Referencia** (media geométrica SEPA), el **Precio Máximo**, la **Dispersión (%)**, el ahorro potencial y la tabla desagregada por comercio y sucursal en Trelew.
2. **Optimización directa sin registro y descarga de microdatos JSON (`/optimize`):**
   - Sin necesidad de iniciar sesión, la sección **Optimizar Precios** admite seleccionar ciudad (`Trelew`), fecha de catálogo (por defecto la más reciente, p. ej. `2026-11-26`) e ingresar una lista de códigos EAN separados por coma o espacio.
   - El sistema devuelve las tarjetas **Comercio Único** y **Multi-Comercio Óptimo** (con ahorro en ARS y %), la tabla detallada con precio unitario (`$/kg` o `$/L`) y las matrices de comercios completos y parciales.
   - El botón **«Descargar Reporte JSON»** (`?format=json`) genera un archivo estructurado (`reporte_precios_Trelew_<fecha>.json`) archivable directamente como respaldo documental de cada relevamiento.
3. **Gestión colaborativa de canastas tipificadas (`/auth/register` y `/baskets`):**
   - Creando una cuenta seudónima del proyecto (*zero-PII*), el equipo puede administrar canastas estratificadas, ajustar cantidades enteras y ponderadores fraccionarios (`numerator`/`denominator`), exportar/importar archivos **YAML** y publicar canastas mediante enlace UUID compartible sin inicio de sesión.

> **Nota técnica de uso del portal:** En la vista individual de producto (`/article/<EAN>`), el portal en producción muestra actualmente la etiqueta `/ g` en algunos artículos expresados en gramos, mientras que el optimizador (`/optimize`), el archivo JSON descargable y el servidor MCP local reportan correctamente el precio normalizado por kilogramo (`/ kg`). Para cálculos de precio unitario en investigación se recomienda utilizar los valores de `/optimize`, el JSON exportado o el servidor MCP.

### 4.2. Nivel 2: Seguimiento longitudinal reproducible (CLI y `evolution.sqlite`)

Para medir la **evolución inflacionaria diferencial entre estratos** a lo largo de meses o años —superando la ventana móvil de 7 días de `public.sqlite`—, el equipo puede incorporar sus canastas YAML al flujo diario de `evolution.sqlite` en el servidor de ingesta de la UNPSJB (o en una estación sincronizada).

1. **Definición y validación de canastas en formato YAML:** cada canasta se almacena en `data/baskets/` siguiendo el esquema `version: "1.0"` validado por `BasketYamlService`. El siguiente archivo corresponde a la **Canasta B (Alternativas Económicas de Trelew)** empleada en la Sección 5, validada sin advertencias contra el catálogo vigente (`composition_hash: dfb2e34324886f85`):

```yaml
# Sur en Precios — Canasta de Investigación (Trelew)
version: "1.0"
basket:
  name: "Canasta Alimentaria y Limpieza — Perfil Alternativas Económicas (Trelew)"
  uuid: "f1a2b3c4-7e8f-4a9b-8c0d-202611260002"
  is_public: true
  created_at: "2026-11-26T00:00:00+00:00"
  items:
    - ean: "7798338290028"
      quantity: 4
      selected: true
      numerator: 1
      denominator: 1
      name: "Leche Entera Larga Vida Tres Niñas 1 L"
    - ean: "7798316700808"
      quantity: 2
      selected: true
      numerator: 1
      denominator: 1
      name: "Aceite de Girasol Legítimo 900 ml"
    - ean: "7790070320285"
      quantity: 4
      selected: true
      numerator: 1
      denominator: 1
      name: "Fideos Spaghetti Fortificados Favorita 500 g"
    - ean: "7791120031557"
      quantity: 2
      selected: true
      numerator: 1
      denominator: 1
      name: "Arroz Largo Fino 00000 Molinos Ala 1 kg"
    - ean: "7790199000013"
      quantity: 2
      selected: true
      numerator: 1
      denominator: 1
      name: "Harina de Trigo 000 Morixe 1 kg"
    - ean: "7790580146115"
      quantity: 3
      selected: true
      numerator: 1
      denominator: 1
      name: "Puré de Tomate Arcor 520 g"
    - ean: "7790070509055"
      quantity: 1
      selected: true
      numerator: 1
      denominator: 1
      name: "Yerba Mate Tradicional Cruz de Malta 1 kg"
    - ean: "7798085370080"
      quantity: 2
      selected: true
      numerator: 1
      denominator: 1
      name: "Manteca Primer Premio 200 g"
    - ean: "7791905023203"
      quantity: 2
      selected: true
      numerator: 1
      denominator: 1
      name: "Lavandina Común Odex 1 L"
    - ean: "7791290794283"
      quantity: 1
      selected: true
      numerator: 1
      denominator: 1
      name: "Detergente Líquido Ultra Limón Ala 500 ml"
```

2. **Evaluación diaria e idempotente:** la ejecución automatizada de `run_daily_update` (o manual mediante `run_basket_evolution`) evalúa todas las canastas del directorio sobre el catálogo regional y persiste los resúmenes diarios y precios por ítem en `evolution.sqlite`:

```bash
# Evaluar las canastas YAML del proyecto sobre el catálogo regional vigente
uv run python -m sur_en_precios.tools.run_basket_evolution --evaluate --region AR-U

# Consultar serie temporal, brecha entre ciudades de Chubut y ranking de sucursales
uv run python -m sur_en_precios.tools.run_basket_evolution --report trend --basket <clave> --city Trelew
uv run python -m sur_en_precios.tools.run_basket_evolution --report compare --basket <clave>
uv run python -m sur_en_precios.tools.run_basket_evolution --report stores --basket <clave> --city Trelew

# Exportar series a CSV (resúmenes diarios o detalle por artículo) y generar tablero HTML
uv run python -m sur_en_precios.tools.run_basket_evolution --export csv --level items --city Trelew --output trelew_items.csv
uv run python -m sur_en_precios.tools.run_basket_evolution --html --open
```

3. **Salvaguarda de comparabilidad longitudinal (`composition_hash` e `is_complete`):** la función `build_trend` solo calcula variaciones porcentuales entre dos fechas cuando coinciden tanto el `composition_hash` (huella SHA-256 truncada de los EANs, cantidades y ponderadores) como el número de artículos encontrados (`matched_items_count`). Como se comprueba empíricamente en la Sección 5.4 con la serie real de `evolution.sqlite`, esta salvaguarda bloquea automáticamente caídas artificiales del costo causadas por faltantes temporarios de stock.

### 4.3. Nivel 3: Análisis cuantitativo avanzado y validación práctica del servidor MCP local

Para la fase de análisis cuantitativo, cruces espaciales o exploración asistida por modelos de lenguaje, *Sur en Precios* incluye dos interfaces técnicas de solo lectura listas para usar:

- **Servidor local MCP (`sur-en-precios-mcp` v0.1.0):** adaptador estrictamente **read-only** sobre transporte `stdio` (`uv run sur-en-precios-mcp --workdir ~/Info/sur_en_precios`) que expone **14 herramientas** (`get_catalog_status`, `list_departments`, `list_stores`, `search_articles`, `suggest_brands`, `get_article_price_stats`, `list_baskets`, `get_basket_details`, `optimize_basket`, `list_tracked_baskets`, `get_basket_trend`, `compare_cities_basket`, `rank_basket_stores`, `get_inflation_drivers`), **3 recursos** (2 estáticos —`surenprecios://catalog/status` y `surenprecios://catalog/departments`— más 1 plantilla parametrizada para canastas públicas) y **2 prompts analíticos** (`plan_weekly_shopping` y `analyze_basket_inflation`).
- **Verificación experimental en esta Versión 1:** previo a la redacción del informe se ejecutó una sesión real de cliente MCP sobre `stdio` contra las bases sincronizadas (`public.sqlite` 123,4 MB, `evolution.sqlite` 704,5 KB y `user_data.sqlite` 36,9 KB, todas con `PRAGMA integrity_check = ok`). La batería completa —inventario de herramientas/recursos/prompts, estado del catálogo, optimización de Canastas A y B en Trelew, optimización de la canasta de 6 ítems en las 11 ciudades de Chubut, consulta de estadísticas de los 26 EANs de los pares de envases y analítica longitudinal de `evolution.sqlite`— se completó en **5,92 segundos** con **paridad exacta al peso** respecto de las consultas en vivo en [surenprecios.unp.edu.ar](https://surenprecios.unp.edu.ar/).
- **Acceso programático SQLite en modo solo lectura (`mode=ro`):** tanto `public.sqlite` (`articles`, `brands`, `categories`, `points_of_sale`, `daily_prices`, `daily_product_metrics`) como `evolution.sqlite` (`evolution_baskets`, `evolution_daily_summaries`, `evolution_daily_items`) pueden leerse directamente desde Python (SQLAlchemy 2.0 / Pandas / Polars), R o QGIS para cruces con encuestas de hogares y capas censales usando las coordenadas `latitude` y `longitude` de `points_of_sale`.

---

## 5. Caso demostrativo empírico con datos actualizados de Trelew y Chubut

Todos los resultados de esta sección provienen exclusivamente de las **bases vigentes sincronizadas del servidor de ingesta de la UNPSJB al 26 de noviembre de 2026** y de consultas ejecutadas mediante el servidor MCP local `sur-en-precios-mcp`, en total concordancia con el portal público [surenprecios.unp.edu.ar](https://surenprecios.unp.edu.ar/):

- **Corte transversal vigente (`public.sqlite`, ventana móvil `20–26/11/2026`):** `85.347` artículos catalogados, `47.677` EANs con precio activo y `370.551` observaciones de precios en 11 localidades y 9 cadenas de Chubut (`AR-U`); en Trelew, **42.603 EANs únicos activos** (`78.431` observaciones) distribuidos en 8 sucursales geolocalizadas.
- **Corte longitudinal permanente (`evolution.sqlite`, `26/10–26/11/2026`):** **28 corridas diarias** acumuladas sobre la canasta de referencia registrada en el servidor (`Aceites comestibles`, `08d08b75-d35b-4026-b4bf-ac568784cfc5`).

### 5.1. Radiografía comercial, surtido y dispersión intraurbana en Trelew (20–26/11/2026)

El mercado supermercadista formal de Trelew relevado por SEPA comprende **8 sucursales geolocalizadas pertenecientes a 5 banderas comerciales** (La Anónima con 4 bocas, Carrefour con 2 formatos —Hipermercado y Market—, Changomas y Vea). La **Tabla 2** sintetiza su ubicación, distancia lineal al área céntrica (nodo de 9 de Julio 194, a una cuadra de Plaza Independencia), amplitud de surtido vigente e índice relativo de precios sobre los artículos comparables.

| Código SEPA | Cadena y sucursal | Dirección | Coordenadas (Lat, Lon) | Dist. centro (km) | Surtido activo (EANs)* | Índice de precios (Ciudad=100)* | Liderazgo precio mín. (%)* |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `10-1-162` | Hipermercado Carrefour — Trelew | Soberanía Nacional 140 | -43,2575, -65,3055 | 0,75 | 15.760 | **97,53** | **60,3%** |
| `10-2-146` | Carrefour Market — Trelew II | 9 de Julio 194 | -43,2514, -65,3096 | 0,00 | 6.353 | 98,66 | 51,0% |
| `2-1-134` | La Anónima — Trelew 25 de Mayo | 25 de Mayo 1151 | -43,2565, -65,3217 | 1,14 | 3.112 | 100,20 | 47,9% |
| `2-1-044` | La Anónima — Autoserv. 3 Trelew | Pellegrini 1694 | -43,2680, -65,2984 | 2,05 | 4.495 | 100,24 | 46,6% |
| `2-1-012` | La Anónima — Trelew (Centro) | Belgrano 154 | -43,2470, -65,3107 | 0,50 | 7.334 | 100,34 | 44,2% |
| `2-1-016` | La Anónima — Trelew Fontana | H. Yrigoyen 1650 | -43,2621, -65,2935 | 1,76 | 7.249 | 100,34 | 44,1% |
| `11-2-1042` | Changomas — Trelew | Av. Eva Perón 719 | -43,2493, -65,2908 | 1,54 | **28.443** | 101,25 | 26,0% |
| `9-1-752` | Vea — Trelew | Ruta N° 7 y Av. Perón | -43,2648, -65,2797 | 2,84 | 5.685 | 101,55 | 21,3% |

*\*Nota metodológica:* Surtido activo e índice relativo calculados sobre el corte censal vigente de Trelew (`public.sqlite`, 20–26/11/2026; 42.603 EANs únicos con precio positivo). El índice relativo corresponde al promedio geométrico de las razones $P_{e,s}/P_{\text{ref}}(e)$ sobre artículos presentes en $\ge 4$ sucursales de Trelew (excluyendo 3 anomalías extremas $>500\%$; $n$ entre 2.781 y 5.378 EANs comunes por boca). La suma de porcentajes de liderazgo supera 100% por empates en precio mínimo entre sucursales.

Tres patrones estructurales relevantes para el análisis socioespacial emergen de la **Tabla 2**:

1. **Confirmación empírica de fijación uniforme intrarred (*uniform pricing*):** las 4 sucursales de La Anónima —ubicadas en entornos urbanos diferenciados (centro en Belgrano 154, eje oeste en 25 de Mayo 1151, eje sur-este en H. Yrigoyen 1650 y Pellegrini 1694)— exhiben un índice relativo prácticamente idéntico (`100,20` a `100,34`, con igualdad exacta al centésimo `100,34` entre Belgrano y Fontana) y arrojan totales exactos al peso en ambas canastas estratificadas. Este resultado corrobora en Trelew el hallazgo de **DellaVigna y Gentzkow (2019)**: la principal variación de precios no se origina entre barrios atendidos por una misma cadena, sino **entre cadenas competidoras**.
2. **Asimetría de surtido y posicionamiento competitivo:** Changomas concentra el catálogo más extenso de la ciudad (`28.443` EANs, **66,8%** de los artículos activos en Trelew), seguido por Hipermercado Carrefour (`15.760` EANs), mientras las bocas de proximidad operan con entre `3.112` y `7.334` artículos. En nivel de precios de lista, Hipermercado Carrefour lidera la competitividad (`97,53`, ofreciendo el menor precio en 60,3% de los productos comparables), seguido por Carrefour Market (`98,66`), frente a Changomas (`101,25`) y Vea (`101,55`, localizado a 2,84 km del centro sobre el acceso este por Ruta 7).
3. **Dispersión intraurbana persistente por departamento:** sobre los `42.603` EANs activos de Trelew, `28.884` figuran en una única boca, `13.716` están presentes en 2 o más sucursales (excluidas 3 anomalías $>500\%$), `5.770` en 4 o más sucursales y `523` simultáneamente en las 8 sucursales. En el núcleo de mayor comparabilidad ($n \ge 4$, `5.770` EANs), la brecha porcentual $(P_{\max}-P_{\min})/P_{\min}$ exhibe una **mediana de 6,81%**, una **media de 10,31%**, un percentil 75 de **12,93%** y un percentil 90 de **21,89%**, con **11,8% de los artículos superando el 20% de diferencia** y **2,4% superando el 50%** en la misma semana. Por departamento ($n \ge 2$), las medianas más elevadas se observan en *Electro, Bazar y Hogar* (`7,17%`), *Mascotas* (`4,78%`), *Limpieza* (`4,26%`), *Bebé y Maternidad* (`4,16%`) y *Perfumería y Cuidado Personal* (`4,00%`), seguidas por *Bebidas* (`3,63%`), *Almacén* (`3,31%`) y *Lácteos y Frescos* (`3,01%`), en sintonía con la morfología empírica de **Kaplan y Menzio (2015)**.

### 5.2. Canastas estratificadas en Trelew (26/11/2026 vía MCP): sustitución de marcas vs. búsqueda multitienda

Para operacionalizar cómo interactúan la **sustitución de marcas** y la **búsqueda multitienda (*shopping around*)**, se evaluaron mediante la herramienta `optimize_basket` del servidor MCP local sobre la base vigente (`26/11/2026`) dos canastas paralelas de **10 rubros de consumo masivo** con **idénticas cantidades físicas** (4 L de leche larga vida entera, 1,8 L de aceite de girasol, 2 kg de fideos spaghetti, 2 kg de arroz largo fino, 2 kg de harina 000, 1,56 kg de puré de tomate, 1 kg de yerba mate, 400 g de manteca, 2 L de lavandina y 500 ml de detergente lavavajilla):

- **Canasta A — Perfil Marcas Líderes** (`composition_hash: 3d505931b6467ba4`).
- **Canasta B — Perfil Alternativas Económicas / Segundas Marcas** (`composition_hash: dfb2e34324886f85`).

La **Tabla 3** detalla los resultados artículo por artículo, verificados de manera idéntica tanto en `sur-en-precios-mcp` como en [surenprecios.unp.edu.ar](https://surenprecios.unp.edu.ar/).

| Rubro (Cant. física) | Canasta A: Marca Líder (EAN) | Mín. / Ref. / Máx. A (ARS) | Disp. A | Canasta B: Alternativa Económica (EAN) | Mín. / Ref. / Máx. B (ARS) | Disp. B |
| :--- | :--- | :---: | :---: | :--- | :---: | :---: |
| **Leche larga vida** (4 × 1 L) | La Serenísima Clásica 3% (`7790742363008`) | \$3.190 / \$3.389 / \$3.500 | 9,7% | Tres Niñas Entera (`7798338290028`) | \$2.415 / \$2.849 / \$3.050 | 26,3% |
| **Aceite girasol** (2 × 900 ml) | Natura (`7790272001005`) | \$4.719 / \$4.855 / \$4.950 | 4,9% | Legítimo (`7798316700808`) | \$3.900 / \$4.184 / \$4.749 | 21,8% |
| **Fideos spaghetti** (4 × 500 g) | Matarazzo N°3 (`7790070336309`) | \$2.190 / \$2.381 / \$2.550 | 16,4% | Favorita Fortif. (`7790070320285`) | \$1.025 / \$1.296 / \$1.400 | 36,6% |
| **Arroz largo fino** (2 × 1 kg) | Gallo (`7790070431448`) | \$2.799 / \$2.990 / \$3.149 | 12,5% | Molinos Ala 00000 (`7791120031557`) | \$1.300 / \$1.525 / \$2.469 | **89,9%** |
| **Harina 000** (2 × 1 kg) | Cañuelas Fortif. (`7792180139320`) | \$1.110 / \$1.308 / \$1.419 | 27,8% | Morixe (`7790199000013`) | \$940 / \$1.000 / \$1.249 | 32,9% |
| **Puré de tomate** (3 × 520 g) | La Campagnola Salsati (`7793360000157`) | \$1.590 / \$1.649 / \$1.719 | 8,1% | Arcor (`7790580146115`) | \$850 / \$920 / \$1.379 | **62,2%** |
| **Yerba mate** (1 × 1 kg) | Playadito Suave (`7793704000928`) | \$4.990 / \$5.057 / \$5.100 | 2,2% | Cruz de Malta Trad. (`7790070509055`) | \$3.390 / \$4.137 / \$5.790 | **70,8%** |
| **Manteca** (2 × 200 g) | La Serenísima (`7793940054006`) | \$3.845 / \$4.749 / \$6.089 | **58,4%** | Primer Premio (`7798085370080`) | \$3.400 / \$3.585 / \$3.799 | 11,7% |
| **Lavandina** (2 × 1 L) | Ayudín (`7793253003715`) | \$2.069 / \$2.243 / \$2.300 | 11,2% | Odex Común (`7791905023203`) | \$1.450 / \$1.454 / \$1.469 | 1,3% |
| **Detergente** (1 × 500 ml) | Cif Bioactive Lima (`7791290794115`) | \$3.890 / \$4.489 / \$4.850 | 24,7% | Ala Ultra Limón (`7791290794283`) | \$4.030 / \$4.156 / \$4.200 | 4,2% |
| **TOTAL PONDERADO** | **10 artículos (23 envases)** | **\$64.254 / \$69.863 / \$75.121** | **16,91%** | **10 artículos (23 envases)** | **\$45.710 / \$51.129 / \$59.397** | **29,94%** |

*Fuente:* Elaboración propia mediante el servidor MCP local `sur-en-precios-mcp` (`optimize_basket`) sobre `public.sqlite` sincronizado al `2026-11-26` (paridad 100% verificada contra `https://surenprecios.unp.edu.ar/optimize`). Precios unitarios por envase en ARS enteros; totales ponderados por cantidad física.

Al agregar el gasto por estrategia de compra en las 8 sucursales de Trelew (**Tabla 4**), emergen implicancias analíticas directas para el estudio de la posición social y la economía doméstica:

| Indicador de estrategia de compra (Trelew, 26/11/2026) | Canasta A (Marcas Líderes) | Canasta B (Alternativas Económicas) | Diferencia (B vs. A) |
| :--- | :---: | :---: | :---: |
| **Óptimo multitienda (`multi_store_optimal_total`)** | \$64.254 | **\$45.710** | -\$18.544 (-28,9%) |
| **Total de referencia — Media geométrica** | \$69.863 | **\$51.129** | -\$18.734 (-26,8%) |
| **Techo multitienda (suma de máximos)** | \$75.121 | \$59.397 | -\$15.724 (-20,9%) |
| **Dispersión total de canasta (`(Máx − Mín) / Mín`)** | **16,91%** | **29,94%** | +13,03 p.p. |
| **Sucursales con 100% de disponibilidad (sobre 8)** | 6 / 8 | 4 / 8 | -2 sucursales |
| **Mejor comercio único completo (`best_single_store`)** | \$65.043 *(Hiper Carrefour)* | \$50.820 *(La Anónima ×4)* | -\$14.223 (-21,9%) |
| **Segundo / Peor comercio único completo** | \$66.470 *(Vea)* / \$71.252 *(La Anónima ×4)* | \$50.820 *(La Anónima ×4)* | — |
| **Ahorro multitienda vs. mejor comercio único completo** | **\$789 (1,21%)** | **\$5.110 (10,06%)** | **+8,85 p.p.** |
| **Ahorro multitienda vs. compra única en La Anónima** | **\$6.998 (9,82%)** | **\$5.110 (10,06%)** | Similar (~10%) |

*Nota sobre comercios parciales (26/11/2026):* En Canasta A, Changomas (\$62.861, 9/10) no registró Fideos Matarazzo N°3 y Carrefour Market (\$65.182, 9/10) no registró Arroz Gallo 1 kg. En Canasta B, Hipermercado Carrefour alcanzó \$44.355 en 9/10 ítems (faltando únicamente Lavandina Odex 1 L) y Vea \$50.590 en 9/10 (mismo faltante), mientras Carrefour Market (\$39.310) y Changomas (\$48.799) cubrieron 8/10 artículos.

Cuatro conclusiones substantivas se desprenden de las **Tablas 3 y 4**:

- **La sustitución de marcas constituye la principal palanca de reducción del gasto:** evaluada a precio de referencia, reemplazar marcas líderes por alternativas económicas con igual volumen físico ahorra **\$18.734 (-26,8%)** en una sola compra quincenal básica.
- **Asimetría estructural en la dispersión y en el retorno de la búsqueda:** los bienes de la canasta económica exhiben una dispersión casi doble (**29,94%** vs. **16,91%**), impulsada por brechas extremas en arroz Molinos Ala (`89,9%`), yerba Cruz de Malta (`70,8%`) y puré de tomate Arcor (`62,2%`). Además, en marcas líderes concurrir únicamente a Hipermercado Carrefour (\$65.043) captura casi todo el ahorro posible (solo \$789 o 1,21% sobre el óptimo multitienda), mientras que en alternativas económicas ningún local reúne simultáneamente los 10 artículos al menor precio: dividir la compra entre Hipermercado Carrefour y La Anónima genera **\$5.110 (10,06%)** de ahorro frente al único operador completo, ilustrando la sustitución entre tiempo de búsqueda y gasto monetario (**Aguiar y Hurst, 2007**; **Griffith et al., 2009**).
- **Uniformidad intrarred exacta:** en el corte vigente del `26/11/2026`, las cuatro sucursales de La Anónima en Trelew arrojaron exactamente **\$71.252** en Canasta A y **\$50.820** en Canasta B.
- **Brecha estratégica acumulada:** un hogar que efectúa una compra única de primeras marcas en su boca tradicional (**\$71.252**) desembolsa **\$25.542 más (+55,9%, o un ahorro inverso de -35,8%)** que un hogar que combina sustitución de marcas y búsqueda multitienda (**\$45.710**) por los mismos kilogramos y litros.

### 5.3. Evidencia empírica de «poverty penalty» por tamaño de envase en Trelew (26/11/2026)

Para testear localmente la hipótesis de **Kunreuther (1973)**, **Mendoza (2011)** y **Orhun y Palazzolo (2019)** —y verificar posibles inversiones de precios por cantidad (**Widrick, 1979**; **Agrawal et al., 1993**)— se consultaron mediante la herramienta MCP `get_article_price_stats` (**26/11/2026**) **13 pares verificados de idéntica marca y línea** en Trelew, comparando el desembolso inicial y el precio por unidad de medida (`$/kg` o `$/L`) sobre el precio de referencia y sobre el mínimo urbano (**Tabla 5**).

| Producto (Marca y línea) | Envase chico (EAN) | Envase grande (EAN) | Ref. chico / grande (ARS) | Ratio desembolso | Precio unit. ref. chico vs. grande | Recargo unit. envase chico (Ref.) | Recargo unit. (Mín.) |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Arroz Largo Fino Molinos Ala** | 500 g (`7791120031564`) | 1 kg (`7791120031557`) | \$1.396 / \$1.525 | ×1,09 | \$2.792 vs. \$1.525 /kg | **+83,1%** | +69,2% |
| **Shampoo Sedal Ceramidas** | 190 ml (`7791293045658`) | 650 ml (`7791293045795`) | \$4.544 / \$8.659 | ×1,91 | \$23.916 vs. \$13.322 /L | **+79,5%** | **+121,2%** |
| **Mayonesa Hellmann's Clásica** | 237 g (`7794000006065`) | 950 g (`7794000006058`) | \$1.970 / \$4.807 | ×2,44 | \$8.312 vs. \$5.060 /kg | **+64,3%** | +71,8% |
| **Leche en Polvo La Lechera** | 400 g (`8445290702302`) | 800 g (`8445290702234`) | \$9.776 / \$12.495 | ×1,28 | \$24.440 vs. \$15.619 /kg | **+56,5%** | +57,6% |
| **Manteca La Serenísima** | 100 g (`7793940052002`) | 200 g (`7793940054006`) | \$3.529 / \$4.749 | ×1,35 | \$35.290 vs. \$23.745 /kg | **+48,6%** | +64,8% |
| **Arroz Largo Fino Lucchetti** | 500 g (`7790070431493`) | 1 kg (`7790070431486`) | \$1.438 / \$2.237 | ×1,56 | \$2.876 vs. \$2.237 /kg | **+28,6%** | +26,9% |
| **Yerba Mate Amanda Suave** | 500 g (`7792710006436`) | 1 kg (`7792710006443`) | \$3.337 / \$5.498 | ×1,65 | \$6.674 vs. \$5.498 /kg | **+21,4%** | +9,3% |
| **Manteca Tonadita** | 100 g (`7798060850019`) | 200 g (`7798060850026`) | \$2.670 / \$4.553 | ×1,71 | \$26.700 vs. \$22.765 /kg | **+17,3%** | +20,9% |
| **Aceite de Girasol Natura** | 900 ml (`7790272001005`) | 1,5 L (`7790272001029`) | \$4.855 / \$6.954 | ×1,43 | \$5.394 vs. \$4.636 /L | **+16,4%** | +15,8% |
| **Crema Dental Colgate Triple Acc.** | 90 g (`7509546686523`) | 180 g (`7509546686509`) | \$4.673 / \$8.667 | ×1,85 | \$51.922 vs. \$48.150 /kg | +7,8% | -2,7% |
| **Lavandina Común Odex** | 1 L (`7791905023203`) | 2 L (`7791905023210`) | \$1.454 / \$2.750 | ×1,89 | \$1.454 vs. \$1.375 /L | +5,7% | +5,5% |
| **Yerba Mate Playadito Suave** | 500 g (`7793704000911`) | 1 kg (`7793704000928`) | \$2.607 / \$5.057 | ×1,94 | \$5.214 vs. \$5.057 /kg | +3,1% | -0,2% |
| **Aceite Girasol Cocinero** *(Inversión)* | 900 ml (`7790070012050`) | 1,5 L (`7790060023684`) | \$4.151 / \$7.626 | ×1,84 | \$4.612 vs. \$5.084 /L | **-9,3%** | **-10,9%** |

*Fuente:* Elaboración propia mediante el servidor MCP local `sur-en-precios-mcp` (`get_article_price_stats`) sobre `public.sqlite` sincronizado al `2026-11-26` (Trelew). El ratio de desembolso indica cuántas veces mayor es el gasto inicial necesario para adquirir el envase grande frente al chico.

Los datos de la **Tabla 5** resultan altamente reveladores para el estudio de estrategias domésticas:

- En alimentos básicos y cuidado personal, un hogar con liquidez restringida que compra formatos pequeños enfrenta penalizaciones unitarias de entre **+48,6% y +83,1%** en arroz Molinos Ala, shampoo Sedal, mayonesa Hellmann's, leche en polvo La Lechera y manteca La Serenísima. En leche en polvo La Lechera, afrontar un desembolso inicial apenas 28% superior (\$12.495 vs. \$9.776) duplica el contenido y reduce el precio por kilogramo de \$24.440 a \$15.619 (-36,1%).
- En sentido inverso, la detección de un **sobrecargo por cantidad (*quantity surcharge*)** en Aceite de Girasol Cocinero —donde comprar 900 ml resulta **9,3% más económico por litro** que 1,5 L— confirma que la heurística «envase grande = más barato» admite excepciones frecuentes y valida la utilidad de monitorear `unit_price` en línea con la Resolución 4/2025.

### 5.4. Seguimiento longitudinal real en `evolution.sqlite` (26/10–26/11/2026 vía MCP)

A diferencia de las simulaciones sobre cortes aislados, la base permanente `evolution.sqlite` sincronizada del servidor de la UNPSJB permite auditar **28 corridas diarias consecutivas** entre el **26 de octubre y el 26 de noviembre de 2026** sobre la canasta testigo actualmente configurada (`Aceites comestibles`, clave `08d08b75-d35b-4026-b4bf-ac568784cfc5`, `composition_hash: d8ed94da2f37aae5`, 13 ítems), consultada en su totalidad mediante las herramientas MCP `list_tracked_baskets`, `get_basket_trend` y `get_inflation_drivers`.

Este relevamiento real de un mes arroja **dos resultados complementarios de gran valor metodológico** (**Tabla 6**):

1. **Descomposición exacta de la inflación acumulada donde la cobertura es estable (Comodoro Rivadavia y Rada Tilly):** en **Comodoro Rivadavia** (6/13 artículos presentes de forma ininterrumpida en las 28 fechas), el costo de referencia pasó de **\$64.694** (`26/10`) a **\$65.950** (`07/11`, manteniéndose constante hasta el `26/11`), registrando una variación acumulada de **+1,94% (+\$1.256)**. La herramienta `get_inflation_drivers` descompone exactamente ese incremento: tres aceites de girasol explican el 100% de la suba (Aceite Girasol Legítimo 3 L: **+4,84%**, `+0,93 p.p.`; Aceite Cooperativa 900 ml ×2: **+5,67%**, `+0,70 p.p.`; Aceite Cooperativa 1,5 L: **+3,23%**, `+0,31 p.p.`), mientras las tres presentaciones de aceite de canola Carrefour permanecieron inmóviles (`0,00%`). En **Rada Tilly** —donde solo los tres artículos de Cooperativa Obrera tienen presencia continua (3/13)— el mismo ajuste del `07/11` elevó el subtotal de **\$26.624 a \$27.880 (+4,72%)**, mientras en **Puerto Madryn** (3/13 de Carrefour) permaneció en **\$38.070 (0,00%)**.
2. **Validación en vivo del blindaje contra sesgos de cobertura en Trelew:** en **Trelew**, la canasta testigo incluía marcas propias de Cooperativa Obrera (sin bocas SEPA en la ciudad) y productos de baja distribución, por lo que inició el `26/10` con solo **3/13 ítems** (\$38.070, los tres aceites de canola Carrefour). Entre el **31/10 y el 10/11**, uno de esos tres artículos dejó de informarse en Trelew (`matched_items` cayó de `3/13` a `2/13`, y el total nominal descendió de \$38.070 a \$25.380), reincorporándose el **11/11** (`3/13`, \$38.070). En ambas fechas de transición (`31/10` y `11/11`), `build_trend` activó automáticamente la bandera `comparable_with_prev = False` y omitió el cálculo de `change_prev_pct`, **evitando una falsa caída inflacionaria de -33,3% seguida de una falsa suba de +50,0%**.

| Ciudad / Componente (Serie `evolution.sqlite`, 28 fechas: 26/10 → 26/11/2026) | Cobertura (ítems) | Inicial 26/10 (ARS) | Final 26/11 (ARS) | Variación (%) | Aporte / Estado de comparabilidad |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Comodoro Rivadavia — Subtotal monitoreado** | 6 / 13 *(estable)* | \$64.694 | \$65.950 | **+1,94%** | Serie 100% comparable (salto el 07/11) |
| ↳ *Impulsor 1:* Aceite Girasol Legítimo 3 L (`7798316700822`, ×1) | — | \$12.390 | \$12.990 | +4,84% | **+0,93 p.p.** (+\$600) |
| ↳ *Impulsor 2:* Aceite Girasol Cooperativa 900 ml (`7791102068199`, ×2) | — | \$4.022 | \$4.250 | +5,67% | **+0,70 p.p.** (+\$456 en línea ×2) |
| ↳ *Impulsor 3:* Aceite Girasol Cooperativa 1,5 L (`7791102068205`, ×1) | — | \$6.190 | \$6.390 | +3,23% | **+0,31 p.p.** (+\$200) |
| ↳ *Sin variación:* 3 variedades Aceite Canola Carrefour 500 ml | — | \$12.690 c/u | \$12.690 c/u | 0,00% | 0,00 p.p. (\$0) |
| **Rada Tilly — Subtotal monitoreado** | 3 / 13 *(estable)* | \$26.624 | \$27.880 | **+4,72%** | Serie 100% comparable (+\$1.256) |
| **Puerto Madryn — Subtotal monitoreado** | 3 / 13 *(estable)* | \$38.070 | \$38.070 | 0,00% | Serie 100% comparable (\$0) |
| **Trelew — Subtotal monitoreado** | 3/13 → 2/13 → 3/13 | \$38.070 | \$38.070 | 0,00%* | Quiebres **31/10** (\$25.380) y **11/11** bloqueados (`comparable_with_prev=False`) |

*Fuente:* Elaboración propia mediante el servidor MCP local `sur-en-precios-mcp` (`get_basket_trend` y `get_inflation_drivers`) sobre `evolution.sqlite` sincronizado al `26/11/2026`. \*En Trelew el precio de los tres artículos disponibles el 26/10 y el 26/11 no varió (`0,00%`), y la caída transitoria por quiebre de stock fue correctamente aislada por el motor de comparabilidad.

**Lección operativa directa para el proyecto de la FCE-UNPSJB:** el contraste entre `canasta_1.yaml` (diseñada con marcas propias de cadenas no presentes en toda la provincia, con `0` sucursales completas en las 11 ciudades) y las **Canastas A y B de Trelew** (Sección 5.2, con 10/10 artículos presentes y 4 a 6 sucursales completas en la ciudad) demuestra que incorporar los archivos YAML diseñados específicamente para Trelew en `data/baskets/` desde el inicio del proyecto habilitará series longitudinales limpias, continuas y libres de sesgos de cobertura en `evolution.sqlite`.

### 5.5. Comparación intrarregional en Chubut: las 11 localidades en el corte vigente (20–26/11/2026)

Para situar el costo de vida minorista de Trelew dentro de toda la provincia del Chubut, la **Tabla 7** reúne —para las **11 localidades completas**— dos mediciones ejecutadas sobre el mismo corte vigente (`20–26/11/2026`): (a) el índice censal provincial sobre todos los EANs presentes en $\ge 4$ ciudades (`public.sqlite`, $n$ entre `4.824` y `8.456` artículos por ciudad); y (b) la optimización mediante el servidor MCP (`optimize_basket`) de la **canasta testigo de 6 productos de marcas líderes** (Aceite Natura 900 ml, Fideos Matarazzo 500 g, Arroz Gallo 1 kg, Harina Cañuelas 1 kg, Puré Arcor 520 g y Yerba Playadito 1 kg).

| Localidad (Chubut, AR-U) | Sucursales SEPA | Índice censal regional (Chubut=100)* | Brecha censal vs. Trelew* | Canasta 6 ítems (26/11): Mejor comercio único | Óptimo multitienda (26/11) | Ahorro multitienda (26/11) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Puerto Madryn** | 8 | **98,94** | -0,06% | \$17.240 *(Vea)* | \$16.658 | \$582 (3,38%) |
| **Trelew** | **8** | **99,00** | **0,00% (base)** | **\$16.723** *(Hiper Carrefour)* | **\$16.658** | \$65 (0,39%) |
| **Gaiman** | 1 | 99,07 | +0,18% | \$17.688 *(La Anónima)* | \$17.688 | \$0 (0,00%) |
| **Playa Unión** | 1 | 99,09 | +0,22% | \$17.688 *(La Anónima)* | \$17.688 | \$0 (0,00%) |
| **Rawson** | 1 | 99,16 | +0,24% | *Incompleta (5/6: \$15.250, La Anónima)* | \$15.250 *(5/6)* | \$0 (0,00%) |
| **Comodoro Rivadavia** | 19 | 99,71 | +0,72% | \$16.723 *(Hiper Carrefour)* | \$16.669 | \$54 (0,32%) |
| **Rada Tilly** | 2 | 99,84 | +0,86% | \$17.488 *(La Anónima)* | \$17.325 | \$163 (0,93%) |
| **Sarmiento** | 1 | 101,15 | +2,25% | \$17.538 *(La Anónima)* | \$17.538 | \$0 (0,00%) |
| **Trevelin** | 1 | 101,70 | +2,83% | **\$20.488** *(La Anónima)* | **\$20.488** | \$0 (0,00%) |
| **Esquel** | 3 | 101,79 | **+2,92%** | **\$20.488** *(La Anónima ×3)* | **\$20.488** | \$0 (0,00%) |
| **Lago Puelo** | 1 | 101,79 | +2,95% | **\$20.488** *(La Anónima)* | **\$20.488** | \$0 (0,00%) |

*\*Nota:* Índice censal calculado sobre `public.sqlite` vigente (`20–26/11/2026`) como razón geométrica frente a la media provincial de EANs presentes en $\ge 4$ ciudades ($n$ entre `4.824` y `8.456` EANs por ciudad). La canasta de 6 ítems corresponde a llamadas directas a `optimize_basket` del servidor MCP local sobre el corte del `26/11/2026` (Rawson registró 5/6 ítems por ausencia de Fideos Matarazzo 500 g ese día).

La radiografía completa de las 11 localidades revela **dos regularidades económicas sumamente nítidas**:

- **Gradiente geográfico-competitivo y zonificación tarifaria de cadena:** mientras el corredor costero-VIRCH (**Puerto Madryn y Trelew**) encabeza los menores niveles de precios de Chubut, las localidades del interior y la cordillera (**Sarmiento, Trevelin, Esquel y Lago Puelo**) soportan un sobreprecio estructural promedio de **+2,25% a +2,95%** en todo el catálogo comparable. Más aún, la canasta de 6 líderes desnuda una **zonificación tarifaria exacta** dentro del operador regional predominante (La Anónima): **\$17.688** en todo el VIRCH (Trelew, Gaiman y Playa Unión), **\$17.488** en el corredor sur (Comodoro Rivadavia y Rada Tilly), **\$17.538** en Sarmiento y **\$20.488** exactos en toda la zona cordillerana (Esquel, Trevelin y Lago Puelo — **+22,5%** por encima del mejor comercio de Trelew, explicada principalmente por Yerba Playadito 1 kg a \$7.700 frente a \$5.057 de referencia en Trelew).
- **Competencia multicanal vs. monopolio formal en localidades vecinas:** en Trelew, Puerto Madryn y Comodoro Rivadavia la presencia simultánea de múltiples cadenas habilita márgenes de ahorro por comparación y presión competitiva sobre precios de lista; en cambio, en localidades de un solo operador SEPA (Gaiman, Playa Unión, Rawson, Sarmiento, Trevelin y Lago Puelo) el ahorro multitienda formal es **\$0**, lo que explica tanto la mayor vulnerabilidad ante faltantes puntuales (como en Rawson, 5/6) como la atracción de compras del VIRCH hacia los hipermercados de Trelew.

---

## 6. Propuesta de diseño integrado con el trabajo de campo del proyecto

Con las herramientas actuales de *Sur en Precios*, el equipo dirigido por la Lic. Marina Yolanda Mansilla puede articular un protocolo mixto de cuatro fases a lo largo del ciclo de investigación:

1. **Fase 1 — Tipificación empírica de canastas por posición social:** a partir de la encuesta de hogares, diarios de compras o grupos focales aplicados en Trelew, traducir los patrones de abastecimiento observados en distintos estratos socio-ocupacionales o deciles de ingreso en **3 a 5 canastas YAML versionadas** (p. ej., *Canasta Estrato Popular — Formatos Económicos/Chicos*, *Canasta Estrato Medio — Mixta*, *Canasta Estrato Medio-Alto — Primeras Marcas*), utilizando ponderadores fraccionarios (`numerator`/`denominator`) para reflejar frecuencias de reposición reales y verificando su cobertura multicanal en Trelew antes de congelar el `composition_hash`.
2. **Fase 2 — Medición de brechas entre costo teórico, proximidad y gasto efectivo:** para cada hogar o tipología de hogar, contrastar el gasto reportado en campo con tres cotas objetivas calculadas mediante `optimize_basket` (portal web o MCP) en la misma semana del relevamiento: (a) el **óptimo multitienda** (`multi_store_optimal_total`), (b) el costo en el **supermercado más cercano al barrio de residencia** (cruzando `points_of_sale`), y (c) el **valor de referencia ciudad** (media geométrica). Esta triangulación permite cuantificar cuánto ahorran efectivamente las estrategias activas de búsqueda y qué penalización implícita soportan los hogares con restricciones de movilidad o liquidez.
3. **Fase 3 — Análisis espacial de accesibilidad comercial en Trelew:** exportar la tabla `points_of_sale` de `public.sqlite` (con las coordenadas verificadas de las 8 sucursales) hacia QGIS o Python/GeoPandas para superponerla con radios censales del Censo Nacional 2022, red de transporte público urbano y barrios muestreados por el proyecto, evaluando si el ahorro potencial multitienda (\$5.110 en Canasta B) compensa el costo monetario y de tiempo de traslado desde sectores periféricos hacia los hipermercados arteriales.
4. **Fase 4 — Observatorio longitudinal del proyecto (`evolution.sqlite`):** incorporar los archivos YAML definitivos del proyecto en `data/baskets/` del servidor de ingesta de la UNPSJB para acumular series diarias ininterrumpidas durante toda la vigencia de la investigación, habilitando informes trimestrales automáticos (`run_basket_evolution --html` / `--export csv` y consultas asistidas por `sur-en-precios-mcp`) sobre inflación específica por estrato, rotación de liderazgos comerciales y principales impulsores del gasto familiar en Trelew.

---

## 7. Alcances, limitaciones metodológicas y resguardos de validez

El uso científico riguroso de *Sur en Precios* exige explicitar con transparencia las fronteras actuales de la fuente SEPA y de la implementación vigente, evitando sobredimensionar inferencias:

1. **Sesgo de cobertura hacia el canal supermercadista formal:** el régimen SEPA (Resolución 12/2016) comprende únicamente a grandes cadenas y supermercados obligados a reportar. Quedan excluidos **almacenes de barrio, autoservicios independientes, verdulerías, carnicerías, panaderías artesanales, ferias barriales y canales mayoristas no informantes**, que ocupan un lugar central en las estrategias de consumo de sectores populares y medios-bajos de Trelew (fiado, fraccionamiento al peso, compras diarias). Por ello, *Sur en Precios* debe emplearse como **marco de referencia del canal formal**, complementado en campo con relevamientos puntuales de comercios de proximidad.
2. **Precios de lista frente a precios netos promocionales y medios de pago:** actualmente, el proceso ETL de *Sur en Precios* (`ProcessAndPublishRegionUseCase`) ingesta el campo `productos_precio_lista` (redondeado a peso entero) y no incorpora las columnas promocionales opcionales de SEPA (`promo1`, `promo2`) ni descuentos bancarios, billeteras virtuales (MODO, Mercado Pago, reintegros bancarios por día de la semana) o programas de fidelización. Dado que aprovechar promociones bancarias requiere bancarización formal y liquidez —una variable fuertemente estratificada por posición social—, el precio de lista constituye una **cota superior conservadora** y la encuesta de hogares debe indagar específicamente el acceso a descuentos financieros.
3. **Mayor representatividad en bienes envasados con código EAN:** el sistema ofrece cobertura exhaustiva en almacén (`30.416` EANs en Trelew), bebidas (`3.054`), lácteos envasados (`1.933`), perfumería (`1.737`) y limpieza (`1.028`), pero presenta menor estandarización en frescos a granel (carnes, frutas y verduras sin EAN uniforme) y no abarca servicios urbanos ni tarifas públicas (energía eléctrica, gas natural en clima patagónico, alquileres, transporte), cuyo peso en el presupuesto familiar debe integrarse mediante fuentes complementarias (INDEC, entes reguladores y encuesta propia).
4. **Persistencia temporal diferenciada:** dado que `public.sqlite` conserva exclusivamente una ventana móvil de 7 días para optimizar el desempeño web, **ningún análisis longitudinal debe depender únicamente del catálogo público**. Toda canasta destinada a seguimiento intertemporal requiere su registro temprano en `evolution.sqlite` o el archivado sistemático de los reportes JSON descargados de `/optimize?format=json`.
5. **Control de calidad de metadatos de origen:** ocasionalmente los archivos fuente de SEPA presentan anomalías de carga (en el corte censal vigente del 20–26/11/2026 se detectaron 3 EANs en Trelew con dispersiones $>500\%$ por probables errores de carga de bulto/unidad) o unidades heterogéneas (`uni`, `ea`, `m`, `pck`). Se recomienda aplicar filtros explícitos de depuración —como el umbral empleado en la Sección 5.1— y validar los EANs de cada canasta antes de iniciar la serie histórica.

---

## 8. Referencias bibliográficas

Agrawal, J., Grimm, P. E., & Srinivasan, N. (1993). Quantity surcharges on groceries. *The Journal of Consumer Affairs*, *27*(2), 335–356. https://doi.org/10.1111/j.1745-6606.1993.tb00752.x

Aguiar, M., & Hurst, E. (2007). Life-cycle prices and production. *American Economic Review*, *97*(5), 1533–1559. https://doi.org/10.1257/aer.97.5.1533

Allcott, H., Diamond, R., Dubé, J.-P., Handbury, J., Rahkovsky, I., & Schnell, M. (2019). Food deserts and the causes of nutritional inequality. *The Quarterly Journal of Economics*, *134*(4), 1793–1844. https://doi.org/10.1093/qje/qjz015

Argente, D., & Lee, M. (2021). Cost of living inequality during the Great Recession. *Journal of the European Economic Association*, *19*(2), 913–952. https://doi.org/10.1093/jeea/jvaa018

Cavallo, A. (2017). Are online and offline prices similar? Evidence from large multi-channel retailers. *American Economic Review*, *107*(1), 283–303. https://doi.org/10.1257/aer.20160542

Cavallo, A., & Rigobon, R. (2016). The Billion Prices Project: Using online prices for measurement and research. *Journal of Economic Perspectives*, *30*(2), 151–178. https://doi.org/10.1257/jep.30.2.151

DellaVigna, S., & Gentzkow, M. (2019). Uniform pricing in U.S. retail chains. *The Quarterly Journal of Economics*, *134*(4), 2011–2084. https://doi.org/10.1093/qje/qjz019

Engel, E. (1857). Die Productions- und Consumtionsverhältnisse des Königreichs Sachsen. *Zeitschrift des Statistischen Bureaus des Königlich Sächsischen Ministeriums des Innern*, (8–9), 1–54.

Griffith, R., Leibtag, E., Leicester, A., & Nevo, A. (2009). Consumer shopping behavior: How much do consumers save? *Journal of Economic Perspectives*, *23*(2), 99–120. https://doi.org/10.1257/jep.23.2.99

Houthakker, H. S. (1957). An international comparison of household expenditure patterns, commemorating the centenary of Engel's Law. *Econometrica*, *25*(4), 532–551. https://doi.org/10.2307/1905382

Instituto Nacional de Estadística y Censos. (2016). *La medición de la pobreza y la indigencia en la Argentina* (Metodología INDEC N° 22). INDEC. https://www.indec.gob.ar/ftp/cuadros/sociedad/EPH_metodologia_22_pobreza.pdf

Instituto Nacional de Estadística y Censos. (2019a). *Encuesta Nacional de Gastos de los Hogares 2017-2018: Informe de gastos* (ISBN 978-950-896-563-9). INDEC.

Instituto Nacional de Estadística y Censos. (2019b). *Metodología del Índice de precios al consumidor (IPC). Base diciembre 2016=100* (Metodología INDEC N° 32; ISBN 978-950-896-558-5). INDEC.

International Monetary Fund, International Labour Organization, Organisation for Economic Co-operation and Development, Statistical Office of the European Union, United Nations Economic Commission for Europe, & World Bank. (2020). *Consumer price index manual: Concepts and methods*. International Monetary Fund. https://doi.org/10.5089/9781484354841.069

Jaravel, X. (2019). The unequal gains from product innovations: Evidence from the U.S. retail sector. *The Quarterly Journal of Economics*, *134*(2), 715–783. https://doi.org/10.1093/qje/qjy031

Kaplan, G., & Menzio, G. (2015). The morphology of price dispersion. *International Economic Review*, *56*(4), 1165–1206. https://doi.org/10.1111/iere.12134

Kaplan, G., & Schulhofer-Wohl, S. (2017). Inflation at the household level. *Journal of Monetary Economics*, *91*, 19–38. https://doi.org/10.1016/j.jmoneco.2017.08.002

Kunreuther, H. (1973). Why the poor may pay more for food: Theoretical and empirical evidence. *The Journal of Business*, *46*(3), 368–383. https://doi.org/10.1086/295546

Mendoza, R. U. (2011). Why do the poor pay more? Exploring the poverty penalty concept. *Journal of International Development*, *23*(1), 1–28. https://doi.org/10.1002/jid.1504

Orhun, A. Y., & Palazzolo, M. (2019). Frugality is hard to afford. *Journal of Marketing Research*, *56*(1), 1–17. https://doi.org/10.1177/0022243718821660

Secretaría de Comercio. (2016, 15 de febrero). *Resolución 12/2016: Créase el Sistema Electrónico de Publicidad de Precios Argentinos (SEPA)*. Boletín Oficial de la República Argentina, N° 33.316.

Secretaría de Industria y Comercio. (2025, enero). *Resolución 4/2025: Exhibición de precios y precio por unidad de medida (deroga Resolución 7/2002)*. Boletín Oficial de la República Argentina.

Sorensen, A. T. (2000). Equilibrium price dispersion in retail markets for prescription drugs. *Journal of Political Economy*, *108*(4), 833–862. https://doi.org/10.1086/316103

Stigler, G. J. (1961). The economics of information. *Journal of Political Economy*, *69*(3), 213–225. https://doi.org/10.1086/258464

Widrick, S. M. (1979). Measurement of incidents of quantity surcharge among selected grocery products. *The Journal of Consumer Affairs*, *13*(1), 99–107. https://doi.org/10.1111/j.1745-6606.1979.tb00131.x
