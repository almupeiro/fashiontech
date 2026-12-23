# Guía de etiquetado

Hoja: `evals/labels/to_label.csv` (ábrela con Excel). Rellena tres columnas por fila; `notes` es opcional.
Lee **solo el título y el texto de la hoja**. No abras el enlace: el modelo etiquetó con ese mismo
título y resumen del RSS, no con el artículo completo, y la comparación es justa si los dos veis lo mismo.
Si el texto no basta para decidir, pon tu mejor opción y escribe `texto insuficiente` en `notes`.
Son las mismas reglas que sigue el modelo (`tagging/schema.py`): así comparamos con la misma vara.

**No mires las etiquetas del modelo mientras etiquetas.** Si las ves, tenderás a darle la razón.

## `is_fashion`: `si` o `no`

`si` si la noticia trata principalmente de moda:

- ropa, calzado, complementos, joyería, relojes, textiles;
- el negocio de la moda: marcas, tiendas, resultados, directivos.

Casos especiales:

- **Belleza y perfume:** solo cuentan si la marca es de moda (un perfume de Dior sí; una crema de una marca de cosmética, no).
- **Colaboración con una marca que no es de moda:** cuenta solo si el producto es de moda (unas zapatillas con un videojuego sí; un coche con un diseñador, no).
- **Inmobiliario e inversión** (venta de un centro comercial, un fondo que compra locales): `no`, salvo que la noticia trate sobre todo de marcas o tiendas de moda concretas ("Zara abrirá en el centro"). `news_type` sigue siendo `business`, y en `brands` no van ni el banco ni el fondo.
- **Siempre `no`:** tecnología, coches, juguetes, videojuegos, comida, viajes, arte o entretenimiento.

## `news_type`: una sola de estas palabras, tal cual

| Valor | Cuándo |
| --- | --- |
| `launch` | Un producto, colección o *drop* nuevo |
| `collaboration` | Dos o más marcas, o una marca y una persona, trabajando juntas. **Gana a `launch`**: si se lanza una colaboración, es `collaboration` |
| `sale` | Descuentos, promociones, reventa o subastas |
| `runway` | Desfiles y semanas de la moda |
| `business` | Resultados, financiación, compras de empresas, aperturas de tiendas, directivos, estrategia |
| `other` | Cualquier otra cosa |

**La alfombra roja no es `runway`.** `runway` son solo desfiles y semanas de la moda. Lo que llevan los famosos en una gala o los repasos históricos son `other`, salvo que la noticia trate de una pieza nueva presentada allí (`launch`).

Si dudas entre dos, elige la que describe **lo principal** de la noticia y apunta la duda en `notes`.

## `brands`: marcas separadas por comas

- **Incluye:** marcas, firmas, casas de diseñadores y tiendas **nombradas explícitamente** en el título o el texto. Por ejemplo: `Nike, Adidas, Louis Vuitton`.
- **Los grupos también cuentan:** grupos de lujo (LVMH, Kering, Richemont, Tapestry) y grupos de distribución o de licencias (Frasers Group, Authentic Brands Group, Inditex). Si se nombran el grupo y su marca (Kering y Gucci), pon los dos.
- **No incluyas** el medio que publica la noticia (FashionUnited, Hypebeast, WWD, Highsnobiety).
- **No incluyas personas**, aunque sean diseñadoras, salvo que su nombre sea también el de la marca (`Rick Owens`, por ejemplo).
- **No incluyas** fondos, inversores ni empresas que no sean de moda (Sycamore Partners, un banco), ni instituciones, federaciones, asociaciones, museos, ferias o eventos (Fédération de la Haute Couture, Pitti Uomo).
- **Excepción, colaboraciones:** una empresa que no es de moda sí cuenta si firma un producto de moda con una marca (FAO Schwarz en la cápsula de Moncler).
- **Submarcas y líneas:** pon la marca madre (`adidas Originals` → `adidas`, `Nike SB` → `Nike`). Las que se venden como marca propia se quedan tal cual (`Jordan`, `Converse`).
- Usa la forma habitual del nombre. Las mayúsculas no importan para la comparación.
- Si no se nombra ninguna marca, deja la celda vacía.

## `notes` (opcional)

Dudas, casos raros o "el texto no basta". Nos servirá al revisar los desacuerdos con el modelo.

## Al terminar

Guarda el fichero con el mismo nombre y formato (CSV). Si Excel pregunta, elige "Mantener formato actual".
