"""Classification rules mapping keywords and patterns to categories and tags."""

from __future__ import annotations

from typing import List, Tuple

# Classification rules: (Department, Subcategory, list of regex patterns)
# Checked in order; the first match determines the article's category.
# Priority order:
#   1. Non-food (Electro/Automotor, Mascotas, Bebé, Limpieza, Perfumería)
#   2. Beverages (Vinos, Cervezas, Jugos, Gaseosas, Aguas, Infusiones, Licores)
#   3. Prepared/packaged foods (Golosinas, Snacks, Desayuno, Condimentos,
#      Conservas, Pastas Secas/Salsas, Pastas Frescas, Congelados)
#   4. Dairy, Bakery, Meats, Produce, Oils & Pantry staples
CLASSIFICATION_RULES: List[Tuple[str, str, List[str]]] = [
    # ------------------------------------------------------------------
    # 1. Non-food (checked first so colors/scents like "oliva", "limon",
    #    "aceite moto", "asado" knives never leak into food categories)
    # ------------------------------------------------------------------
    (
        "Electro, Bazar y Hogar",
        "Telefonía e Informática",
        [
            r"\b(celular|cel\s+moto|smartphone|motorola|notebook|laptop|tablet|teclado|mouse|funda celular)\b",
        ],
    ),
    (
        "Electro, Bazar y Hogar",
        "TV, Audio y Video",
        [
            r"\b(smart tv|televisor|auricular|auriculares|parlante|microfono|soporte tv)\b",
        ],
    ),
    (
        "Electro, Bazar y Hogar",
        "Electrodomésticos y Climatización",
        [
            r"\b(aire acondicionado|ventilador|calefactor|caloventor|pava electrica|microondas|tostadora|cafetera|licuadora|heladera)\b",
        ],
    ),
    (
        "Electro, Bazar y Hogar",
        "Automotor y Lubricantes",
        [
            r"\baceite\b.*\b(moto|motos|motor|2t|4t|20w50|10w40|15w40|5w30|lubricante|cadenas?|motogulf|bardahl|castrol|mobil|elf|gulf)\b",
            r"\b(motogulf|lubricante\s+wx|aceite\s+lubricante|aceite\s+para\s+cadenas)\b",
        ],
    ),
    (
        "Electro, Bazar y Hogar",
        "Bazar, Iluminación y Ferretería",
        [
            r"\b(juego de cuchillos|cuchillo|cuchillos|tenedor|cubiertos|lampara led|lampara|foco|pilas|linterna|vajilla|vaso|vasos|plato|platos|olla|sarten|termo|mate\s+de)\b",
        ],
    ),
    # Mascotas (before meats/canned so pet food with "carne"/"pollo" stays here)
    (
        "Mascotas",
        "Alimento para Perros",
        [
            r"\b(?:alimento|comida|pouch|sobre)\s+para\s+perro(?:s)?\b",
            r"\b(dog chow|pedigree|pro plan perro|purina perro|eukanuba|dogui|raza perro|hueso para perro|pet'?s?\s*class)\b",
        ],
    ),
    (
        "Mascotas",
        "Alimento para Gatos",
        [
            r"\b(?:alimento|comida|pouch|sobre)\s+para\s+gat(?:o|os|ito|itos)\b",
            r"\b(cat chow|whiskas|pro plan gato|purina gato|felix|gati|piedras sanitarias)\b",
        ],
    ),
    (
        "Mascotas",
        "Cuidado y Accesorios",
        [
            r"\b(shampoo para perros|pipeta|collar antipulgas|correa perro|arena para gato)\b",
        ],
    ),
    # Bebé y Maternidad (before bakery/oils so "Pan Prem Babysec" and baby oil stay here)
    (
        "Bebé y Maternidad",
        "Pañales y Toallitas",
        [
            r"\b(pañal|panal|pañales|panales|pampers|huggies|babysec|toallitas humedas)\b",
        ],
    ),
    (
        "Bebé y Maternidad",
        "Higiene y Cuidado Infantil",
        [
            r"\b(oleo calcareo|chupete|chupetes|mamadera|mamaderas|mordillo|shampoo bebe|colonia bebe|johnsons?\s+baby|my\s+baby)\b",
            r"\baceite\b.*\b(bebe|baby|hora de sue)\b",
        ],
    ),
    # Limpieza (before Frutas/Aceites so lemon detergent and aroma oils stay here)
    (
        "Limpieza",
        "Cuidado de la Ropa",
        [
            r"\b(?:jabon|detergente)\b.*\bropa\b",
            r"\b(jabon en polvo|jabon liquido|jabon de lavar en pan|suavizante|quitamanchas|apresto|granby|ala matic|skip|ariel)\b",
        ],
    ),
    (
        "Limpieza",
        "Limpieza de Cocina y Vajilla",
        [
            r"\b(detergente|det\s+ultra|lavavajilla|lavavajillas|magistral|desengrasante|limpiador cremoso|abrillantador para lavavajilla|esponja|fibra esponja)\b",
        ],
    ),
    (
        "Limpieza",
        "Limpieza de Baño y Desinfección",
        [
            r"\b(lavandina|desinfectante|limpiador para bano|canasta inodoro|pastilla inodoro)\b",
        ],
    ),
    (
        "Limpieza",
        "Limpiadores de Pisos y Superficies",
        [
            r"\b(limpiador de pisos|limpiador liquido|cera para pisos|lustramuebles|limpiavidrios|multiuso)\b",
        ],
    ),
    (
        "Limpieza",
        "Papeles y Bolsas de Residuos",
        [
            r"\b(papel higienico|rollo de cocina|servilletas|bolsas de residuos|bolsa de residuo|bolsas para freezer)\b",
        ],
    ),
    (
        "Limpieza",
        "Insecticidas y Aromatizantes",
        [
            r"\b(insecticida|repelente|espirales|aromatizante|aromatizador|absorbe humedad|desodorante de ambiente|citronella|hornillo)\b",
            r"\baceite\s+(?:aromatizante|aromatico|para\s+hornillo)\b",
            r"\b(patagonia candles|organic spa|glade)\b",
        ],
    ),
    # Perfumería y Cuidado Personal (before Aceites/Frutas so olive shampoo & body oil stay here)
    (
        "Perfumería y Cuidado Personal",
        "Cuidado Capilar",
        [
            r"\b(shampoo|acondicionador|tratamiento capilar|enjuague capilar|crema para peinar|mascara capilar|coloracion|tintura|fijador|activador|gel capilar)\b",
        ],
    ),
    (
        "Perfumería y Cuidado Personal",
        "Cuidado Bucal",
        [
            r"\b(crema dental|pasta dental|cepillo dental|enjuague bucal|hilo dental|protesis dental|adhesivo en polvo para protesis)\b",
        ],
    ),
    (
        "Perfumería y Cuidado Personal",
        "Jabones y Baño",
        [
            r"\b(jabon de tocador|jabon de glicerina|jabon en pan|gel de ducha|sales de bano|jabon liquido corporal)\b",
        ],
    ),
    (
        "Perfumería y Cuidado Personal",
        "Desodorantes",
        [
            r"\b(desodorante|antitranspirante|bodyspray|body splash)\b",
        ],
    ),
    (
        "Perfumería y Cuidado Personal",
        "Cuidado Facial y Corporal",
        [
            r"\b(crema corporal|crema facial|protector solar|agua micelar|locion|autobronceante|bronceador|esmalte|labial|brillo para unas|base fortalecedora)\b",
            r"\baceite\b.*\b(bronceador|corporal|facial|esencial|algabo|almendras|rosa mosqueta)\b",
        ],
    ),
    (
        "Perfumería y Cuidado Personal",
        "Protección Femenina e Higiene Adulto",
        [
            r"\b(toallas femeninas|protectores diarios|tampones|toalla femenina|protector diario)\b",
        ],
    ),
    (
        "Perfumería y Cuidado Personal",
        "Afeitado y Depilación",
        [
            r"\b(espuma de afeitar|maquina de afeitar|repuesto de afeitar|cera depilatoria|crema depilatoria)\b",
        ],
    ),
    # ------------------------------------------------------------------
    # 2. Bebidas (before Frutas so orange/apple juices never match Frutas)
    # ------------------------------------------------------------------
    (
        "Bebidas",
        "Vinos Tintos",
        [
            r"\bvino.*(tinto|malbec|cabernet|syrah|merlot|bonarda|pinot|varietal|cosecha|blend)\b",
            r"\b(malbec|cabernet sauvignon|syrah|bonarda|pinot noir)\b",
            r"\bvino tinto\b",
        ],
    ),
    (
        "Bebidas",
        "Vinos Blancos y Rosados",
        [
            r"\bvino.*(blanco|rosado|rose|chardonnay|sauvignon blanc|torrontes|chenin|semillon)\b",
            r"\b(chardonnay|sauvignon blanc|torrontes)\b",
            r"\bvino blanco\b",
            r"\bvino rosado\b",
        ],
    ),
    (
        "Bebidas",
        "Espumantes y Champagnes",
        [
            r"\b(champagne|espumante|espumoso|extra brut|brut nature|frizze|sidra)\b",
        ],
    ),
    (
        "Bebidas",
        "Cervezas",
        [
            r"\b(cerveza|cervezas|ipa|apa|stout|lager|ale|porron|chopp)\b",
        ],
    ),
    (
        "Bebidas",
        "Gaseosas",
        [
            r"\b(gaseosa|gaseosas|coca cola|pepsi|sprite|fanta|seven up|7up|tonica|pomelo gaseosa|lima limon|guarana)\b",
        ],
    ),
    (
        "Bebidas",
        "Aguas y Aguas Saborizadas",
        [
            r"\bagua\s+(?:mineral|saborizada|de mesa|sin gas|con gas)\b",
            r"\b(soda|agua con gas|agua sin gas|agua mineral)\b",
        ],
    ),
    (
        "Bebidas",
        "Jugos e Isotónicas",
        [
            r"\b(jugo|jugos|citric|pura fruta|baggio|cepita|isotonica|gatorade|powerade|speed|monster|red bull|nectar)\b",
        ],
    ),
    (
        "Bebidas",
        "Infusiones",
        [
            r"\b(cafe|te |te en|yerba|yerba mate|mate cocido|saquitos|infusion|capsulas dolce gusto|capsulas de cafe)\b",
        ],
    ),
    (
        "Bebidas",
        "Bebidas Blancas y Licores",
        [
            r"\b(whisky|whiskey|fernet|aperitivo|vodka|gin|ron|licor|licores|tequila|vermouth|vermut|gancia|campari|amargo|anivario branca)\b",
        ],
    ),
    # ------------------------------------------------------------------
    # 3. Prepared & Packaged Foods (before raw Dairy/Meat/Produce)
    # ------------------------------------------------------------------
    (
        "Almacén",
        "Chocolates y Golosinas",
        [
            r"\b(chocolate|chocolates|choco|bombon|bombones|alfajor|alfajores|caramelo|caramelos|chupetin|chupetines|chicle|chicles|turron|gomitas|confites|kinder|mogul|fizz|huevo\s+de\s+(?:chocolate|pascua))\b",
        ],
    ),
    (
        "Almacén",
        "Galletitas y Snacks",
        [
            r"\b(galletita|galletitas|bizcocho|bizcochos|cracker|crackers|papa(?:s)?\s+frita(?:s)?|lays|pehuamar|cheetos|gauchitas|quento|pita chips|discos de arroz|palitos salados|mani |mani salado|nachos|tostadas|grisines|snack|snacks)\b",
        ],
    ),
    (
        "Almacén",
        "Desayuno y Merienda",
        [
            r"\b(mermelada|mermeladas|dulce de leche|dulce de batata|dulce de membrillo|miel|cereal|cereales|nestum|avena|cacao|barrita de cereal|barra de cereal)\b",
        ],
    ),
    (
        "Almacén",
        "Condimentos y Aderezos",
        [
            r"\b(saborizador|sopa\s+de|sopa\s+|sal\b|sal fina|sal gruesa|pimienta|oregano|provenzal|pimenton|chimichurri|aji molido|adobo|mayonesa|ketchup|mostaza|aderezo|aderezos|caldo|caldos|especias)\b",
        ],
    ),
    (
        "Almacén",
        "Conservas y Enlatados",
        [
            r"\b(atun|caballa|sardina|sardinas|picadillo|choclo\s+en|palmito|palmitos|durazno en almibar|anana en almibar|conserva|en conserva|en lata)\b",
        ],
    ),
    (
        "Almacén",
        "Pastas Secas y Salsas",
        [
            r"\b(fideo|fideos|fid\s+(?:spag|tall|most|cod|guis)|spaghetti|tallarines|mostachol|mostacholes|tirabuzon|tirabuzones|guisero|penne|coditos|salsa|tuco|pure de tomate|tomate triturado|pure de papas?)\b",
        ],
    ),
    (
        "Lácteos y Frescos",
        "Pastas Frescas y Tapas",
        [
            r"\b(tapa(?:s)?\s+(?:para|de)\s+(?:empanada|tarta)|raviol(?:es)?|noquis|ñoquis|sorrentinos|capelet(?:is|tini)?|cappellet(?:tis|tini)?|fideos frescos)\b",
        ],
    ),
    # Congelados (before raw meats/produce/bakery)
    (
        "Congelados",
        "Helados y Postres",
        [
            r"\b(helado|helados|freddo|bombones helados|pote helado|palito helado)\b",
        ],
    ),
    (
        "Congelados",
        "Comidas Preparadas y Rebozados",
        [
            r"\b(hamburguesa|hamburguesas|medallones?\s+de\s+carne|patitas\s+de\s+pollo|\bpatitas\b|nuggets|milanesas?\s+(?:rebozadas?|de\s+soja|congeladas?)|bocaditos\s+(?:de\s+)?(?:pollo|merluza|rebozados)|pizza congelada|pan\s+.*congelad[oa]|papa(?:s)?\s+(?:baston|prefrit|noisette|mc\s*cain|supercongelad))\b",
        ],
    ),
    (
        "Congelados",
        "Verduras Congeladas",
        [
            r"\b(?:cebolla|espinaca|acelga|choclo|arveja|brocoli|zapallo|zanahoria|verdura|vegetal(?:es)?|mix\s+verdura).*\bcongelad[oa]s?\b",
            r"\bcongelad[oa]s?\b.*\b(?:cebolla|espinaca|acelga|choclo|arveja|brocoli|verdura|vegetal(?:es)?)\b",
        ],
    ),
    # ------------------------------------------------------------------
    # 4. Dairy, Eggs, Bakery, Meats, Produce & Core Pantry
    # ------------------------------------------------------------------
    (
        "Lácteos y Frescos",
        "Mantecas y Cremas",
        [
            r"\b(manteca|crema de leche|margarina)\b",
        ],
    ),
    (
        "Lácteos y Frescos",
        "Huevos",
        [
            r"\b(huevos?\s+(?:blancos?|bl\b|de\s+color|color|c\b|frescos?|grandes?|medianos?|chicos?|extra|libres?|organicos?|de\s+campo|en\s+maple|maple))\b",
            r"^(?:huevos?\b)(?!.*(?:chocolate|pascua|sorpresa|flan|fideo|pasta))",
        ],
    ),
    (
        "Lácteos y Frescos",
        "Leches",
        [
            r"\bleche\b",
        ],
    ),
    (
        "Lácteos y Frescos",
        "Yogures",
        [
            r"\b(yogur|yogures|yogur entero|yogur descremado|yogur bebible|yogur firme)\b",
        ],
    ),
    (
        "Lácteos y Frescos",
        "Quesos",
        [
            r"\b(queso|quesos|mozzarella|muzzarella|cremoso|reggianito|sardo|dambo|parmesano|roquefort|gouda|brie|fontina|pategras|cheddar|casancrem|finlandia|port salut)\b",
        ],
    ),
    (
        "Lácteos y Frescos",
        "Fiambres y Embutidos",
        [
            r"\b(jamon|salame|salchicha|salchichas|paleta cocida|mortadela|panceta|longaniza|leberwurst|morcilla|chorizo)\b",
            r"\b(bondiola\s+(?:feteada|fiambreria|envasada)|lomo\s+(?:cocido|horneado|feteado|ahumado|cerdo\s+hierb))\b",
        ],
    ),
    # Panadería y Confitería
    (
        "Panadería y Confitería",
        "Facturas, Budines y Tortas",
        [
            r"\b(budin|budines|magdalena|magdalenas|medialunas|facturas|bizcochuelo|torta|pan dulce|panettone)\b",
        ],
    ),
    (
        "Panadería y Confitería",
        "Panificados",
        [
            r"\b(pan\s+(?:frances|lactal|de molde|de mesa|blanco|salvado|integral|multigranos?|masa madre|artesano|tradicional|molde|para pancho|para hamburguesa|arabe|baguette|casero)|pan rallado|pan rall\b|rebozador)\b",
        ],
    ),
    # Carnes y Pescados
    (
        "Carnes y Pescados",
        "Pollo y Granja",
        [
            r"\b(pollo|pechuga de pollo|pata muslo|alitas de pollo|supremas?\s+de\s+pollo|menudos de pollo|pollo entero)\b",
        ],
    ),
    (
        "Carnes y Pescados",
        "Carne de Cerdo",
        [
            r"\b(carne de cerdo|cerdo|pechito de cerdo|costillitas de cerdo|carre de cerdo|solomillo de cerdo|matambrito|bondiola)\b",
        ],
    ),
    (
        "Carnes y Pescados",
        "Carne Vacuna",
        [
            r"\b(carne vacuna|carne picada|carne molida|picada\s+(?:especial|comun|de\s+novillo|de\s+vaca|magra|de\b)|novillo|novillito|ternera|asado|tapa de asado|peceto|nalga|cuadril|colita de cuadril|bife|matambre|entrecot|bola de lomo|roast beef|osobuco)\b",
            r"(?:^|\b(?:corte|carne|novillo|ternera)\s+)vacio\b",
            r"\bvacio\s+(?:x\s*kg|kg|de\s+novillo|de\s+ternera|envasado)\b",
            r"\blomo\s+(?:vacuno|de\s+novillo|de\s+ternera|x\s*kg)\b",
        ],
    ),
    (
        "Carnes y Pescados",
        "Pescados y Mariscos",
        [
            r"\b(merluza|salmon|salmón|camaron|camarones|langostino|langostinos|calamar|calamares|mejillon|mejillones|filet de merluza)\b",
        ],
    ),
    # Almacén core pantry (before generic Frutas/Verduras so oils/grains/flours match cleanly)
    (
        "Almacén",
        "Aceites y Vinagres",
        [
            r"\b(aceite|aceites|oliva|girasol|canola|vinagre|aceto|aceto balsamico)\b",
        ],
    ),
    (
        "Almacén",
        "Arroz y Legumbres",
        [
            r"\b(arroz|lenteja|lentejas|garbanzo|garbanzos|arveja|arvejas|poroto|porotos)\b",
        ],
    ),
    (
        "Almacén",
        "Azúcar, Harinas y Repostería",
        [
            r"\b(azucar|edulcorante|harina|harinas|levadura|polvo para hornear|premezcla|gelatina|postre en polvo|flan)\b",
        ],
    ),
    # Frutas y Verduras (now protected from dish soap, jam, juice, chips, sauces, frozen)
    (
        "Frutas y Verduras",
        "Frutas",
        [
            r"\b(manzana|manzanas|banana|bananas|naranja|naranjas|mandarina|mandarinas|limon|limones|frutilla|frutillas|pera|peras|uva|uvas|durazno|duraznos|palta|paltas|kiwi|melon|sandia|pomelo|ciruela|cereza|arandano|arandanos|anana|mango)\b",
        ],
    ),
    (
        "Frutas y Verduras",
        "Verduras y Hortalizas",
        [
            r"\b(papa|papas|cebolla|cebollas|tomate|tomates|zanahoria|zanahorias|lechuga|acelga|espinaca|zapallo|calabaza|morron|morrones|ajo|alcaucil|berenjena|batata|remolacha|pepino|apio|brocoli|coliflor|repollo|rucula|radicheta|perejil|puerro|verdeo|choclo)\b",
        ],
    ),
    # Catch-all frozen items (e.g. frozen berries/fruits)
    (
        "Congelados",
        "Congelados General",
        [
            r"\bcongelad[oa]s?\b",
        ],
    ),
]


# Facet tag rules to extract orthogonal attributes
FACET_TAG_RULES: List[Tuple[str, List[str]]] = [
    ("sin tacc", [r"\b(?:sin\s+tacc|libre\s+de\s+gluten|gluten\s+free)\b"]),
    (
        "diet / light",
        [r"\b(?:light|diet|dietetica|reducido en calorias|cero azucar|sin azucar)\b"],
    ),
    ("descremada", [r"\bdescremad[ao]s?\b"]),
    ("entera", [r"\benter[ao]s?\b"]),
    ("extra virgen", [r"\bextra\s+virgen\b"]),
    ("sin gas", [r"\bsin\s+gas\b"]),
    ("con gas", [r"\bcon\s+gas\b"]),
    ("malbec", [r"\bmalbec\b"]),
    ("cabernet", [r"\bcabernet(?:\s+sauvignon)?\b"]),
    ("chardonnay", [r"\bchardonnay\b"]),
    ("torrontes", [r"\btorrontes\b"]),
    ("doypack", [r"\bdoypack\b"]),
    ("recargable", [r"\b(?:recargable|repuesto)\b"]),
    ("lavanda", [r"\blavanda\b"]),
    ("limon", [r"\blimon\b"]),
    ("frutilla", [r"\bfrutilla\b"]),
    ("vainilla", [r"\bvainilla\b"]),
    ("chocolate", [r"\bchocolate\b"]),
]
