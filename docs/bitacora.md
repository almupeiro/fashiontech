# Bitácora del proyecto Fashion Brief

Diario de lo que vamos construyendo: qué se hizo, por qué y cómo se prueba. Sirve para poder explicar cada pieza sin mirar el código.

Formato de cada paso:

- **Qué:** lo que se ha hecho.
- **Por qué:** la decisión y las alternativas descartadas.
- **Cómo probarlo:** comandos para comprobar que funciona.
- **Conceptos:** lo que conviene saber explicar.

---

## Hito 1: repositorio, entorno y comprobación de feeds

### Decisiones previas

| Decisión | Motivo |
| --- | --- |
| Python 3.13 en vez de 3.11 | El `.venv` ya estaba creado con 3.13 y todas las librerías del stack lo soportan. No compensa recrearlo. |
| `venv` + `pip` en vez de `uv` | `uv` no está instalado y `venv` ya funciona. `uv` es más rápido, pero no aporta nada importante a un proyecto de este tamaño. |
| FashionNetwork fuera de las fuentes | Su RSS devuelve **403** (prohibido) a los clientes automáticos. Si un medio bloquea los bots, respetamos esa decisión en vez de saltarla haciéndonos pasar por un navegador. |
| DeepSeek en vez de Claude como LLM | Ya había saldo, es muy barato y tiene lo que necesitamos: salida JSON y *tool calling*. Ver la sección siguiente. |
| Modelos de Hugging Face solo como baseline opcional | Un clasificador pequeño solo resuelve `news_type`. Las marcas, las prendas, la región y el resumen necesitan un modelo generativo. Sí sirve para comparar en la evaluación: "el clasificador acierta X %, el LLM Y %". |

### Elección del LLM: DeepSeek

Según la documentación de DeepSeek (consultada el 7 dic 2026):

| Modelo | Uso en el proyecto | Precio por 1M de tokens (hora pico) |
| --- | --- | --- |
| `deepseek-flash` | Etiquetar artículos (tarea repetitiva) | entrada 0,30 $ (0,006 $ si está en caché), salida 1,20 $ |
| `deepseek-v4-pro` | Agente y boletín (razonar y redactar) | entrada 1,32 $, salida 3,96 $ |

Fuera de la hora pico, el precio es la mitad. La hora pico es de lunes a viernes, de 01:00 a 04:00 y de 06:00 a 10:00 UTC.

- **API compatible con OpenAI.** DeepSeek acepta las mismas peticiones que la API de OpenAI, así que se usa con la librería `openai` de Python cambiando solo `base_url`. Muchos proveedores, incluidos los modelos locales, exponen esta misma interfaz.
- **Independiente del proveedor.** La clave, la URL y los nombres de los modelos van en `.env` (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL_TAGGING`, `LLM_MODEL_BRIEF`). Cambiar a Claude u OpenAI es cambiar la configuración, no el código.
- **Modelo pequeño para lo repetitivo, grande para redactar.** Es el argumento de coste: no se paga el modelo caro por una tarea que el barato hace bien.
- **Detalles para el hito 2:**
  - El modo de "pensamiento" está activado por defecto. Para etiquetar lo desactivaremos, porque son tokens extra que no aportan nada.
  - En modo JSON, el prompt tiene que incluir la palabra "json" y un ejemplo del formato.
  - Si el JSON no es válido, la API puede devolver contenido en blanco, así que hay que tratar ese caso.
- **Privacidad.** DeepSeek procesa los datos en China. Aquí no importa, porque son noticias públicas sin datos personales. En una empresa europea habría que revisar el RGPD antes de enviarle datos internos.
- **Dependencias.** `anthropic` y `langchain-anthropic` salen de `requirements.txt` y entra `openai`. La librería de LangChain para el agente se elegirá en el hito 4.

Primera prueba manual de los feeds candidatos (7 dic 2026):

| Medio | URL | Resultado |
| --- | --- | --- |
| WWD | `https://wwd.com/feed/` | 200, 10 artículos |
| Hypebeast | `https://hypebeast.com/feed` | 200, 20 artículos |
| Highsnobiety | `https://www.highsnobiety.com/feed/` | 301 (redirección), 7 artículos, XML con algún defecto |
| FashionUnited | `https://fashionunited.com/rss-news` | 200, 100 artículos |
| FashionNetwork | varias URLs | 403 |

### Paso 1: estructura de carpetas y `.env.example`

**Qué:**

- Carpetas `ingest/`, `tagging/`, `agent/` y `app/`, cada una con un `__init__.py` vacío.
- Carpetas `dbt/` y `evals/`, cada una con un `.gitkeep` vacío.
- Carpeta `docs/` con esta bitácora.
- Fichero `.env.example` con las variables que necesita el proyecto, sin valores secretos.

**Por qué:**

- **Una carpeta por pieza de la arquitectura.** Cada pieza (ingesta, etiquetado, dbt, agente, interfaz) vive aparte. Si una falla, las demás siguen funcionando y es fácil saber dónde mirar.
- **`__init__.py`** convierte la carpeta en un *paquete* de Python, y así se puede importar código entre piezas. Por ejemplo, el agente podrá hacer `from tagging.schema import ArticleTags`.
- **`.gitkeep`**: Git no guarda carpetas vacías, solo ficheros. `dbt/` y `evals/` no son código Python, así que no llevan `__init__.py`. Un fichero vacío llamado `.gitkeep` hace que Git suba la carpeta. El nombre es una convención, no una función de Git.
- **`.env.example` frente a `.env`:**
  - `.env` guarda los secretos de verdad (la API key) y está en `.gitignore`, así que nunca se sube.
  - `.env.example` es la plantilla que sí se sube. Le dice a quien clone el repo qué variables tiene que rellenar, sin enseñar ningún valor.
  - El código leerá las variables con `python-dotenv`.
- **`DUCKDB_PATH` como variable** en vez de escrita en el código: así se puede usar otro fichero (por ejemplo, uno de pruebas) sin tocar nada.

**Cómo probarlo** (PowerShell, desde la raíz del repo):

```powershell
Get-ChildItem -Recurse -Force -File ingest, tagging, agent, app, dbt, evals   # cada carpeta tiene su fichero
Copy-Item .env.example .env                                                   # crea tu .env local
git status                                                                    # .env NO debe aparecer
git check-ignore -v .env                                                      # dice qué regla de .gitignore lo ignora
```

Después, abre `.env` y pega tu API key después de `ANTHROPIC_API_KEY=`, sin comillas ni espacios.

**Conceptos:**

- **Entorno virtual (`.venv`):** una instalación de Python aislada para este proyecto. Las versiones de las librerías no chocan con las de otros proyectos. Se activa con `.venv\Scripts\Activate.ps1`.
- **Para qué sirve la API key del LLM:** permite que el código llame al modelo por programa. En el hito 1 no se usa. Hace falta en tres sitios:
  - `tagging/` (hito 2): `deepseek-flash` etiqueta cada artículo y devuelve JSON.
  - `agent/` (hito 4): `deepseek-v4-pro` decide qué herramienta usar y responde.
  - Boletín (hito 5): `deepseek-v4-pro` redacta el resumen semanal.

  Las APIs de los LLM se pagan por tokens y aparte de cualquier suscripción de chat. Conviene poner un límite de gasto en la consola del proveedor.
- **Secretos fuera del código:** si una API key llega a GitHub, aunque se borre después queda en el historial y hay que darla por comprometida. Los bots buscan claves en los repos públicos en cuestión de minutos.

### Paso 2: script que comprueba los feeds RSS

**Qué:**

- `ingest/sources.py`: la lista de feeds (`FEEDS`), el User-Agent y el *timeout*. Es el único sitio donde se definen las fuentes.
- `ingest/check_feeds.py`: descarga cada feed y muestra una tabla con el estado HTTP, el número de artículos, cuántos están completos (título, enlace y fecha), cuántos traen resumen y la fecha del más reciente.

Resultado (7 dic 2026): **4 de 4 feeds activos son usables**.

| Feed | HTTP | Artículos | Nota |
| --- | --- | --- | --- |
| FashionUnited | 200 | 100 | |
| WWD | 200 | 10 | |
| Hypebeast | 200 | 20 | trae el texto completo: no lo guardaremos |
| Highsnobiety | 200 | 7 | redirigía de `/feed/` a `/feeds/rss`; ya usamos la URL final. Trae el texto completo |
| FashionNetwork | 403 | 0 | desactivado (`enabled: False`) |

**Por qué:**

- **Fuentes en un módulo aparte.** `check_feeds.py` y el pipeline de dlt del hito 2 importarán la misma lista. Si cambia una URL, se cambia en un solo sitio. FashionNetwork sigue en la lista con `enabled: False` y un comentario, para que la decisión quede documentada en el código.
- **Descargar con `requests` y no con `feedparser`.** `feedparser` puede descargar el feed él solo, pero entonces no se le puede poner *timeout*: si un servidor no responde, el script se queda colgado. Separando los dos pasos, `requests` se encarga de la parte HTTP (*timeout*, estado, redirecciones) y `feedparser` solo de leer el XML. Es una separación típica de integraciones: transporte por un lado, formato por otro.
- **User-Agent honesto:** `fashion-brief/0.1 (personal project; RSS reader)`. Nos identificamos como lo que somos.
- **"Usable" = al menos un artículo con título, enlace y fecha.** Son los campos mínimos para el pipeline. Sin fecha no podríamos agrupar por semana en dbt.
- **Avisar del texto completo.** Hypebeast y Highsnobiety mandan el artículo entero en el campo `content`. Por respeto a los derechos de los medios solo guardaremos el resumen (`summary`), y el boletín enlazará a la fuente original.

**Cómo probarlo** (con el entorno activado, desde la raíz del repo):

```powershell
.venv\Scripts\Activate.ps1
python -m ingest.check_feeds          # solo los feeds activos
python -m ingest.check_feeds --all    # incluye FashionNetwork, debe salir 403
```

**Conceptos:**

- **`python -m ingest.check_feeds` en vez de `python ingest/check_feeds.py`.** Con `-m`, Python ejecuta el módulo como parte del paquete `ingest`, y así funciona `from ingest.sources import ...`. Por eso hacían falta los `__init__.py` del paso 1.
- **Códigos HTTP:** 200 = OK; 301 = movido permanentemente (redirección); 403 = prohibido (el servidor te entiende pero no te deja); 404 = no existe; 429 = demasiadas peticiones; 5xx = error del servidor.
- **Timeout:** el tiempo máximo que esperamos una respuesta. Sin él, un servidor que no contesta bloquea todo el proceso. Es lo primero que se pone en cualquier integración.
- **`bozo`:** así llama `feedparser` a un XML con defectos. A menudo recupera los artículos igualmente, así que lo mostramos como aviso, no como error.
- **RSS:** un XML estándar que los medios publican precisamente para que lo lean programas. Por eso no hace falta *scraping* (extraer datos del HTML de la web).

**Lección al día siguiente:** dos días después, Highsnobiety tenía 14 artículos en vez de 7, y WWD seguía con 10. Un feed RSS no es un archivo: solo muestra los N artículos más recientes. Para tener historia hay que ejecutar el pipeline con regularidad y acumular sin duplicar, es decir, hacer una **carga incremental**.

---

## Hito 2: pipeline de dlt y etiquetado de los primeros 50 artículos

Tres pasos:

1. Pipeline de dlt (RSS → DuckDB).
2. Esquema Pydantic `ArticleTags`.
3. Etiquetado con DeepSeek.

### Paso 1: pipeline de dlt de RSS a DuckDB

**Qué:**

- `ingest/rss.py`: funciones compartidas para descargar un feed (`download`, `fetch_entries`) y convertir cada entrada en una fila (`entry_to_article`). `check_feeds.py` ahora también usa `download`.
- `ingest/pipeline.py`: el resource de dlt `articles` y el pipeline que lo carga en DuckDB. Al terminar muestra cuántas filas hay por medio.
- `.dlt/config.toml`: la configuración de dlt. Desactiva la telemetría.
- Resultado: la tabla **`raw.articles`** en `data/fashion_brief.duckdb`, con 150 artículos en la primera carga.

Columnas de `raw.articles`:

| Columna | Qué es |
| --- | --- |
| `article_id` | Clave primaria: los primeros 16 caracteres del hash SHA-256 del enlace normalizado |
| `source` | Medio (FashionUnited, WWD...) |
| `title` | Título |
| `link` | Enlace normalizado, sin `utm_*` ni `#fragmento` |
| `published_at` | Fecha de publicación en UTC |
| `summary` | Resumen en texto plano, de 1.000 caracteres como máximo |
| `last_seen_at` | Última vez que el artículo apareció en el feed |
| `_dlt_load_id`, `_dlt_id` | Columnas que añade dlt: a qué carga pertenece cada fila y un id interno |

**Por qué:**

- **Los conceptos de dlt:**
  - Un **resource** es una función que va entregando filas con `yield`.
  - Un **pipeline** une el resource con un **destino** (DuckDB) y un **dataset** (el esquema `raw`).
  - dlt infiere los tipos de las columnas, crea la tabla y lleva un registro de cada carga en sus tablas internas (`raw._dlt_loads`...).
- **`write_disposition="merge"` + `primary_key="article_id"`.** Con `append` cada ejecución duplicaría los artículos. Con `replace` se perdería la historia que el feed ya no muestra. `merge` inserta los nuevos y actualiza los existentes: el pipeline es **idempotente**, así que ejecutarlo una vez o diez da el mismo resultado.
- **Por qué no el cursor incremental de dlt.** Solo cargaría lo posterior a la última fecha vista, y un artículo publicado tarde con fecha antigua se perdería. Con el merge por clave no se pierde nada, y con este volumen (unos cientos de filas) el coste de reescribir es nulo.
- **Clave = hash del enlace normalizado.** El enlace es lo único que todos los feeds traen siempre, y es lo que el boletín citará. Al normalizarlo, el mismo artículo con `?utm_source=...` no cuenta como otro. El hash da un id corto y de longitud fija, más cómodo para unir tablas en dbt.
- **`last_seen_at` y no `ingested_at`.** Con `merge`, cada ejecución reescribe la fila, así que la columna guarda la última vez que vimos el artículo, no la primera. El nombre dice lo que contiene de verdad. Para saber qué artículos faltan por etiquetar no usaremos fechas, sino un cruce con la tabla de etiquetas.
- **Limpiar el resumen al cargarlo.** En ELT lo normal es cargar en bruto y transformar en dbt. Aquí hacemos una excepción:
  - guardar solo un resumen corto, sin el artículo completo, es una **condición de uso** de los medios, no lógica de negocio;
  - el etiquetado lee esta tabla antes de que exista dbt.
- **Un feed que falla no tumba la carga.** Cada feed va en su propio `try/except`: se registra un aviso y se sigue con el siguiente.
- **Telemetría de dlt desactivada.** Por defecto, dlt envía estadísticas anónimas de uso a sus desarrolladores. En un proyecto de empresa conviene decidirlo de forma explícita.

**Cómo probarlo:**

```powershell
python -m ingest.pipeline     # primera carga: tabla por medio y total
python -m ingest.pipeline     # segunda carga: el TOTAL debe ser el mismo (idempotencia)
```

Para explorar los datos a mano, en Python:

```python
import duckdb
con = duckdb.connect("data/fashion_brief.duckdb", read_only=True)
con.sql("select source, title, published_at from raw.articles order by published_at desc limit 10").show()
con.sql("select * from raw._dlt_loads").show()   # historial de cargas de dlt
```

**Problemas encontrados:**

- **DuckDB 2.0 quitó `.fetchone()` de las consultas.** El propio error decía qué usar en su lugar: `.fetchall()`. Lección: leer el mensaje de error entero antes de buscar en Google.
- **FashionUnited tenía 111 filas cuando su feed trae 100.** Sospechamos que eran duplicados, pero los 111 títulos y enlaces son distintos. Su servidor no devuelve siempre exactamente los mismos 100 artículos, y el `merge` acumuló los distintos que vio. Es el comportamiento que queríamos. Lección: ante un número raro, comprobar con una consulta antes de suponer un bug.
- **El total subió de 157 a 163 entre dos ejecuciones separadas por 20 segundos** (14:00:30 y 14:00:50). Hubo dos causas:
  - WWD publicó dos artículos programados a las 14:00:00 en punto.
  - La primera descarga de FashionUnited recibió una **copia antigua en caché**: su artículo más reciente era de las 10:38, igual que por la mañana. En la segunda, el más reciente era de las 13:34. Los feeds se sirven a través de una **CDN** (servidores que guardan copias de la web), y cada copia puede tener una antigüedad distinta.

  En los dos casos, el `merge` solo añadió los artículos nuevos: filas, títulos y enlaces distintos coinciden. Lección: un feed RSS es una ventana que se mueve y que a veces llega con retraso, así que el pipeline tiene que tolerar ambas cosas.
- **Ruido en los resúmenes de FashionUnited:** empiezan con el pie de foto ("Credits: Unsplash..."). No molesta para etiquetar. Si hace falta, se limpia en dbt (hito 3).

**Conceptos:**

- **ELT frente a ETL:** en ETL se transforma antes de cargar; en ELT se carga en bruto y se transforma dentro del almacén (con dbt). dlt hace la "E" y la "L"; dbt hará la "T".
- **Idempotencia:** una operación es idempotente si repetirla no cambia el resultado. Es clave en integraciones porque los procesos fallan y se relanzan: relanzar no debe duplicar datos.
- **Upsert:** "update or insert", lo que hace `merge`. Si la clave existe, actualiza la fila; si no, la inserta.
- **Hash:** una función que convierte un texto en una cadena de longitud fija. El mismo texto da siempre el mismo hash, así que sirve como identificador estable.

### Paso 2: esquema Pydantic `ArticleTags`

**Qué:**

- `tagging/schema.py`: el modelo `ArticleTags`, que define y valida el JSON que debe devolver el LLM.
- `tests/test_schema.py`: 14 tests que comprueban el esquema con JSON escrito a mano, sin llamar al LLM.
- `pytest.ini`: hace que los tests se ejecuten desde la raíz y puedan importar `tagging`.

**Por qué, campo a campo:**

| Campo | Decisión | Motivo |
| --- | --- | --- |
| `brands` | Se quitan espacios y repetidas (sin distinguir mayúsculas), pero **se mantiene cómo lo escribe el modelo** | "adidas", "COS" o "Acne Studios" tienen su forma propia. Pasarlas a minúsculas las estropearía en el boletín. Para agrupar en dbt se usará `lower(brand)` |
| `news_type` | `Literal` con 6 valores y la definición de cada uno en la descripción | Sin definiciones, el modelo duda entre categorías. Regla: si dos marcas colaboran, es `collaboration` aunque se lance un producto |
| `garments`, `colours`, `materials` | Minúsculas, singular, en inglés y sin repetidas | Así "Black" y "black" cuentan como lo mismo en los `GROUP BY`. El singular se le pide al modelo, porque convertir plurales con código es poco fiable |
| `region` | Texto libre o `None`. "", "null", "unknown" y "N/A" pasan a `None` | Una lista cerrada daría datos más limpios, pero obliga a decidir ahora todas las regiones. Si salen variantes ("US", "USA"), se cierra |
| `summary_en` | Obligatorio, de 1 a 300 caracteres | Una frase, sin que el modelo se enrolle |

- **`Field(description=...)` en todos los campos.** Las descripciones se enviarán al modelo como instrucciones del formato. Así el esquema documenta el código y a la vez guía al LLM, con una única fuente de verdad.
- **Tolerante con lo inofensivo, estricto con lo que rompe datos.**
  - Una lista que llega como `null` se convierte en `[]`, y las claves de más se ignoran (`extra="ignore"`). Son fallos típicos de los LLM y no merece pagar un reintento por ellos.
  - Un `news_type` fuera de la lista o un `summary_en` que falta o es demasiado largo dan error, y ese error dispara el reintento del paso 3.
- **Validadores en dos fases.**
  - Los `mode="before"` se ejecutan antes de comprobar el tipo y arreglan la entrada (`null` → `[]`).
  - Los normales se ejecutan después, sobre datos ya válidos, y los limpian.

**Cómo probarlo:**

```powershell
python -m pytest -v     # 14 tests en verde
```

**Conceptos:**

- **Salida estructurada:** pedir al LLM un formato fijo (JSON con campos concretos) en vez de texto libre, para que otro programa pueda usar la respuesta. Validarla con Pydantic convierte "el modelo suele hacerlo bien" en "si no lo hace bien, lo sabemos".
- **`Literal`:** un tipo que solo admite unos valores concretos. Es el equivalente a una lista cerrada de categorías.
- **Tests unitarios:** comprueban piezas pequeñas con datos controlados. Aquí permiten verificar la validación sin gastar dinero en llamadas al LLM.

### Paso 3: etiquetado con DeepSeek

**Qué:**

- `tagging/llm.py`: lee la configuración de `.env` y falla con un mensaje claro si falta alguna variable. Además crea el cliente `openai` apuntando a DeepSeek y estima el coste de cada llamada.
- `tagging/tag_articles.py`: elige los artículos sin etiquetar, llama al modelo, valida con `ArticleTags`, reintenta una vez si hace falta y guarda el resultado.
- Dos tablas nuevas en el esquema `tagging` de DuckDB:
  - `article_tags`: las etiquetas, los tokens, el coste, el número de intentos y la respuesta en bruto.
  - `tag_failures`: los artículos que fallaron dos veces, con el error.

**Por qué:**

- **Prompt con una parte fija y otra variable.**
  - El mensaje de sistema es idéntico para todos los artículos: papel del modelo, reglas, esquema JSON y un ejemplo.
  - El mensaje de usuario solo lleva medio, título y resumen.
  - DeepSeek guarda en caché el principio repetido de las peticiones, y la parte en caché cuesta unas 50 veces menos (0,006 $ frente a 0,30 $ por millón).
- **El esquema JSON se genera desde Pydantic** (`ArticleTags.model_json_schema()`). Las descripciones de `schema.py` llegan al modelo sin copiarlas a mano, así que hay una sola fuente de verdad.
- **Parámetros:**
  - modo JSON (`response_format`);
  - `temperature=0`, para que la salida sea lo más estable posible, cosa que importa para la evaluación;
  - **pensamiento apagado** (`extra_body={"thinking": {"type": "disabled"}}`). En DeepSeek viene activado por defecto, y etiquetar no necesita razonar.
- **Dos tipos de reintento:**
  - **Errores de red, 429 y 5xx:** los reintenta la propia librería `openai`, con espera creciente (`max_retries=3`, `timeout=60`).
  - **Errores de contenido** (respuesta en blanco, JSON roto o datos que no cumplen el esquema): un reintento en el que **se le enseña al modelo su respuesta y el error de validación** para que lo corrija. Es más eficaz que repetir la misma pregunta.
  - Si la clave es incorrecta (`AuthenticationError`), se para todo: fallaría con todos los artículos.
- **Escribir con DuckDB directamente y no con dlt.** dlt convertiría cada lista en una tabla hija, y eso complica el modelo sin aportar nada. DuckDB guarda listas como columnas (`varchar[]`), y la tabla con una fila por etiqueta la hará dbt.
- **Idempotente.** Solo se etiquetan los artículos que todavía no están en `article_tags` (`not exists`), así que relanzar no vuelve a pagar por los ya hechos.
- **Guardar la respuesta en bruto** (`raw_response`) para poder auditar qué dijo el modelo exactamente.
- **Coste estimado con precios de hora pico.** Es una estimación conservadora: fuera de la hora pico, el precio es la mitad.

**Primera prueba con 3 artículos:** los 3 bien a la primera. 2.680 tokens de entrada, 43 % de ellos de caché, y 0,0009 $.

| Artículo | Bien | Mejorable |
| --- | --- | --- |
| DC Shoes × Sony Pictures | `collaboration`, las dos marcas | — |
| VERDY × Dover Street Market | `collaboration`, aunque se lanza una colección (la regla acordada) | Añade "Vick" y "Visty", que son personajes y no marcas. Una marca llegó con comillas: `'Girls Don't Cry'` |
| Spinnova, parkas | Materiales poco habituales (fibra de algas, conchas de ostra) | Pone "leather" cuando el artículo habla de una *alternativa* al cuero |

- **Caché en la práctica.** La primera llamada no tenía nada en caché. En la segunda, 640 de sus 821 tokens de entrada salieron de caché: el mensaje de sistema.
- **Las comillas eran un fallo de formato, y se arreglan con código.** El validador de marcas ahora quita las comillas que rodean el nombre, y hay un test con el caso real.
- **"Vick" y "leather" son fallos de criterio y no se arreglan con código:** es lo que medirá la evaluación del hito 6.

**Ejecución con 50 artículos (11 dic 2026):**

| Métrica | Valor |
| --- | --- |
| Etiquetados | 50 de 50 (más los 3 de la prueba) |
| Fallos | 0. Los 53 válidos al primer intento |
| Tokens de entrada | 47.276, el **70 % desde caché** |
| Tokens de salida | 4.568 |
| Coste estimado | **0,01 $** (unos 0,0002 $ por artículo) |

Reparto de `news_type`: collaboration 21, business 12, other 13, launch 6, sale 1. Hallazgos para los hitos siguientes:

- **Hypebeast trae mucho que no es moda:** 8 de sus 24 artículos son `other` (Apple, Mercedes-Benz, LEGO, resorts, auriculares). Hay que decidir cómo filtrarlo para el boletín, en dbt o con un campo nuevo en el esquema.
- **La misma noticia aparece en dos medios con etiquetas distintas.** El "revenge dress" de Lady Di subastado en Sotheby's sale como `sale` en FashionUnited y como `other` en Hypebeast. Esto revela dos cosas:
  - nuestra deduplicación por enlace no detecta la misma noticia en medios distintos;
  - la definición de `sale` ("discounts, promotions or resale") es ambigua para una subasta.
- **Algunos resúmenes son muy cortos:** 7 de los 14 de WWD tienen menos de 120 caracteres, y en FashionUnited a veces solo queda el pie de foto. Con poco texto, el modelo tiene poco con lo que trabajar.
- **Las líneas `HTTP Request` de la salida** no venían de `httpx`, sino de `httpx2`, el cliente HTTP que usa la versión 3 de `openai`. Ahora se silencian los dos.

**Cómo probarlo:**

```powershell
python -m tagging.tag_articles --dry-run     # ver el prompt exacto, sin llamar a la API
python -m tagging.tag_articles --limit 3     # prueba pequeña
python -m tagging.tag_articles               # hasta 50 artículos sin etiquetar
```

**Conceptos:**

- **Prompt caching:** el proveedor reutiliza el cálculo del principio de un prompt que ya ha visto. Por eso el contenido fijo va primero y lo variable al final.
- **Temperature:** controla cuánto azar hay al elegir cada palabra. Con 0, el modelo elige casi siempre la más probable.
- **Backoff exponencial:** esperar cada vez más entre reintentos (1 s, 2 s, 4 s...) para no saturar un servidor que ya va mal.
- **Fallo de formato frente a fallo de criterio:** el primero se arregla con validación y código; el segundo se mide con una evaluación y se mejora con el prompt o con otro modelo.

### Paso 4: campo `is_fashion` y versión del esquema

**Qué:**

- Campo nuevo y obligatorio, `is_fashion: bool`, en `ArticleTags`.
- La definición de `sale` incluye ahora las subastas.
- `SCHEMA_VERSION = 2` en `schema.py`, y una columna `schema_version` en `tagging.article_tags`. El script vuelve a etiquetar las filas de versiones anteriores.
- La tabla gana las columnas `is_fashion` y `schema_version` con `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, sin perder datos.

**Por qué:**

- **El problema:** 8 de los 24 artículos de Hypebeast no eran de moda (Apple, Mercedes-Benz, LEGO, resorts), y no deben aparecer en el boletín.
- **Opción descartada: filtrar `news_type = 'other'` en dbt.** Es gratis, pero mezcla dos preguntas distintas:
  - `news_type` dice qué tipo de noticia es; `is_fashion` dice si es de moda.
  - Un lanzamiento de Apple es `launch`, así que el filtro lo dejaría pasar.
  - Una noticia de moda poco común puede acabar en `other`, así que el filtro la tiraría.
- **Opción elegida: un campo propio, `is_fashion`.** Es más preciso y volver a etiquetarlo todo cuesta unos céntimos.
- **Qué cuenta como moda:**
  - ropa, calzado, complementos, joyería, relojes, textiles y el negocio de la moda;
  - belleza y perfumes, solo si la marca es de moda;
  - una colaboración con una marca de fuera, solo si el producto es de moda (LEGO × F1 no; Moncler × FAO Schwarz sí).
- **Obligatorio y sin valor por defecto.** Si el modelo no contesta, es un error y se reintenta. Un `False` por defecto escondería que el modelo se saltó la pregunta. Hay un test para esto.
- **Subastas como `sale`.** La misma noticia (el vestido de Lady Di en Sotheby's) salió como `sale` en un medio y como `other` en otro, porque la definición era ambigua.
- **Versionar el esquema en vez de borrar la tabla.** Cada fila guarda con qué versión se etiquetó. Al cambiar el esquema o el prompt se sube el número, y solo se vuelve a etiquetar lo antiguo. Es más seguro que borrar, deja rastro de qué versión produjo cada etiqueta y es lo habitual en producción cuando cambia un prompt.
- **`INSERT` con los nombres de las columnas.** `ALTER TABLE` añade las columnas nuevas al final. Un `INSERT ... VALUES` que depende del orden metería valores en la columna equivocada sin dar ningún error.

**Cómo probarlo:**

```powershell
python -m pytest -q                                 # 16 tests en verde
python -m tagging.tag_articles --dry-run --limit 500   # cuántos artículos faltan por etiquetar con v2
python -m tagging.tag_articles --limit 500             # etiquetarlos todos (231, unos 5 céntimos)
```

**Conceptos:**

- **Migración de esquema:** cambiar la estructura de una tabla que ya tiene datos sin perderlos. Aquí, con `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, que además se puede ejecutar varias veces sin problema.
- **Versionado de prompts y esquemas:** guardar con cada resultado la versión que lo produjo. Permite volver a procesar solo lo afectado y comparar la calidad entre versiones.

**Resultado del nuevo etiquetado (231 artículos, versión 2):** 0 fallos y $0.044 en total.

| Medio | Moda | No moda |
| --- | --- | --- |
| FashionUnited | 135 | 8 |
| Hypebeast | 22 | 22 |
| WWD | 17 | 7 |
| Highsnobiety | 14 | 6 |

La mitad de Hypebeast no es moda, lo que confirma que el campo era necesario.

## Hito 3: transformar con dbt

dbt toma las tablas en bruto (`raw.articles`, `tagging.article_tags`) y construye con SQL tablas limpias y listas para consultar. Cada modelo es un `SELECT` en un fichero `.sql`, y dbt resuelve en qué orden construirlos.

### Paso 1: proyecto dbt, fuentes y staging

**Qué:**

| Fichero | Para qué |
| --- | --- |
| `dbt/dbt_project.yml` | Configuración: staging como vista en el esquema `staging`, marts como tabla en `marts`; la variable `tag_schema_version` |
| `dbt/profiles.yml` | Dónde está la base de datos (el `DUCKDB_PATH`, o `data/fashion_brief.duckdb` si no está definido) |
| `dbt/macros/generate_schema_name.sql` | Que los esquemas se llamen `staging` y `marts`, no `analytics_staging` |
| `models/staging/_sources.yml` | Declara las tablas de origen, con tests y control de frescura |
| `models/staging/stg_articles.sql` | 1 fila por artículo, fechas en UTC y semana de publicación |
| `models/staging/stg_article_tags.sql` | 1 fila por artículo etiquetado, solo con la versión actual del esquema |
| `models/staging/_staging.yml` | Tests de los modelos de staging |

**Por qué:**

- **Capas staging → marts:**
  - staging limpia y renombra, una tabla de origen por modelo;
  - marts responde preguntas de negocio.
  - Si cambia una fuente, solo hay que tocar su modelo de staging.
- **Staging como vista y marts como tabla:**
  - una vista no ocupa espacio y siempre lee los datos frescos;
  - una tabla responde rápido, y es lo que consultarán el agente y Streamlit.
- **Fuentes declaradas con `source()`, no con el nombre de la tabla escrito a mano:** dbt conoce así el linaje completo, de la fuente al mart, y puede probar las fuentes.
- **Control de frescura:**
  - avisa si `last_seen_at` lleva más de 24 h sin moverse y da error a las 72 h;
  - es la primera alarma de que la ingesta ha dejado de funcionar.
- **Fechas en UTC.** DuckDB muestra `timestamptz` en la zona horaria del ordenador (Europe/Madrid aquí). Sin pasar a UTC, un artículo del domingo a las 23:30 podría caer en semanas distintas según dónde se ejecute.
- **Solo la versión actual del esquema en staging.** Las filas antiguas no tienen `is_fashion`. La versión está en una variable de dbt (`tag_schema_version`) y debe coincidir con `SCHEMA_VERSION` en Python. Que el número esté en dos sitios es una limitación conocida.
- **No limpiamos el "Credits: ..." de FashionUnited en SQL.**
  - Afecta a 55 resúmenes con forma `"Credits: Monos In Pictures Monos has teamed up..."`.
  - Nada marca dónde acaba el pie de foto y empieza el texto, así que una regex cortaría frases buenas.
  - Para mostrar texto limpio ya tenemos `summary_en`, generado por el LLM.
- **`profiles.yml` dentro del repo.** Normalmente vive en `~/.dbt/` porque lleva contraseñas, pero DuckDB es un fichero local y no hay ninguna.
- **`.user.yml` en `.gitignore`:** es un identificador anónimo que dbt crea por su cuenta.
- **dbt Core 1.12.** dbt anuncia la versión 2, pero tenemos instalada la 1.12 con `dbt-duckdb` 1.11, que funciona. Cambiar de versión no aporta nada al proyecto.

**Tests (15, todos en verde):**

- `article_id` único y no nulo, en las fuentes y en staging.
- `source` solo con los medios conocidos.
- `news_type` solo con los 6 valores del esquema Pydantic.
- `is_fashion` y `published_week` no nulos.
- `relationships`: toda etiqueta apunta a un artículo que existe en `stg_articles`.

**Cómo probarlo:**

```powershell
dbt build --project-dir dbt --profiles-dir dbt             # construye los modelos y pasa los tests
dbt source freshness --project-dir dbt --profiles-dir dbt  # ¿la ingesta está al día?
```

Y para ver el resultado:

```powershell
python -c "import duckdb; c = duckdb.connect('data/fashion_brief.duckdb', read_only=True); print(c.sql('select published_week, count(*) from staging.stg_articles group by 1 order by 1'))"
```

**Conceptos:**

- **Modelo de dbt:** un `SELECT` guardado en un fichero. dbt lo convierte en vista o tabla y lo construye en el orden correcto.
- **`ref()` y `source()`:** cómo un modelo nombra a otro modelo o a una tabla de origen. Con ellos dbt dibuja el grafo de dependencias (DAG).
- **Materialización:** cómo se guarda un modelo, como vista, tabla o incremental.
- **Test de datos:** una consulta que busca filas que incumplen una regla. Si devuelve alguna, el test falla. `dbt build` construye y prueba en orden: si falla un test, no se construye lo que depende de él.
- **Freshness:** comprobar cuánto hace que llegó el último dato de una fuente.

### Paso 2: marts (`fct_articles`, `fct_article_tags`, `weekly_brand_summary`)

**Qué:**

| Modelo | Grano (qué es una fila) | Filas ahora |
| --- | --- | --- |
| `fct_articles` | 1 artículo etiquetado, con sus etiquetas (incluye los que no son de moda) | 231 |
| `fct_article_tags` | 1 artículo y 1 etiqueta (marca, prenda, color o material) | 803 |
| `weekly_brand_summary` | 1 semana, marca y tipo de noticia, solo moda | 352 |

Además, `tests/assert_weekly_summary_reconciles.sql`, un test propio (ver más abajo).

**Por qué:**

- **`fct_articles`, un modelo que no estaba en el plan.** El agente del hito 4 necesitará consultar artículos enteros (título, enlace, resumen), no solo etiquetas sueltas. Guarda también los que no son de moda, con `is_fashion = false`. Filtrar es decisión de cada consumidor, y así se puede auditar lo que se descartó.
- **`fct_article_tags`: de listas a filas** (con `unnest`):
  - Con listas, "¿cuántos artículos mencionan Nike?" necesita funciones de listas.
  - Con una fila por etiqueta es un `GROUP BY` normal, que entiende cualquiera y cualquier herramienta.
  - Las cuatro clases de etiqueta van en la misma tabla con una columna `tag_type`, en vez de cuatro tablas casi iguales.
- **`tag_key = lower(trim(valor))` para agrupar y `tag_value` para mostrar.** Funciona en los datos: `Puma`/`PUMA` y `Adidas`/`adidas` quedan agrupadas.
- **Nombre visible de la marca: la grafía más usada en todas las semanas.**
  - Así una marca se escribe igual todas las semanas.
  - Los empates se resuelven por orden alfabético, para que el resultado no cambie de una ejecución a otra (determinista).
- **Grano semana × marca × tipo de noticia.** El boletín cuenta "Nike: 3 lanzamientos y 2 colaboraciones". Si se quiere el total por marca, basta con sumar. Además guarda en qué medios salió (`sources`) y los `article_ids`, para que el agente pueda citar los artículos.
- **Claves sustitutas** (`article_tag_id`, `weekly_brand_id`) que juntan las columnas del grano. Sirven para comprobar el grano con un simple test `unique`, sin instalar el paquete `dbt_utils`.
- **Test de conciliación.** La suma de `article_count` del resumen tiene que coincidir con el número de pares (artículo de moda, marca) del detalle. Si un `JOIN` pierde o duplica filas, este test lo detecta; los tests de columna no lo verían.

**Lo que se ve en los datos (semana del 7 de diciembre):**

- Las primeras marcas son Nike (10 artículos), Adidas (8), LVMH y Louis Vuitton (4).
- **Christina Stambolian sale con 3 artículos de tipo `sale`.** Es la diseñadora del vestido de Lady Di subastado, contado por tres medios. Aquí se ve la limitación conocida: la misma noticia en varios medios cuenta varias veces.
- **Cola larga:** 432 menciones de marca y 360 marcas distintas. La mayoría sale una sola vez.
- **LVMH y Louis Vuitton son marcas separadas.** El modelo no sabe qué marca pertenece a qué grupo; para eso haría falta una tabla de jerarquía de marcas.
- **32 artículos de moda no tienen ninguna marca** (por ejemplo, las estadísticas de precios de consumo). No aparecen en `weekly_brand_summary`, pero sí en `fct_articles`.

**Cómo probarlo:**

```powershell
dbt build --project-dir dbt --profiles-dir dbt     # 34 de 34 en verde
python scripts/query.py "select brand, sum(article_count) n from marts.weekly_brand_summary where published_week = '2026-12-07' group by 1 order by 2 desc, 1 limit 10"
```

**Conceptos:**

- **Grano:** qué representa exactamente una fila. Es lo primero que se decide en un modelo, y casi todos los errores de "las cifras no cuadran" son errores de grano.
- **Tabla de hechos (`fct_`):** registra sucesos (un artículo, una mención) y se agrega con `GROUP BY`.
- **Unpivot / `unnest`:** convertir columnas o listas en filas.
- **Clave sustituta:** un identificador construido a partir de las columnas del grano.
- **Test singular:** un `.sql` propio en `tests/` que devuelve filas cuando algo va mal. Los tests genéricos (`unique`, `not_null`) comprueban columnas; los singulares, reglas de negocio.
- **Conciliación:** comprobar que un total sale igual calculado por dos caminos.

**Problema encontrado:** el comando `python -c "...\"...\""` fallaba. PowerShell 5.1 estropea las comillas dobles escapadas que se pasan a un programa externo. La solución es `scripts/query.py`, que recibe la consulta SQL como un solo argumento y la ejecuta en modo solo lectura. Dentro de la consulta solo se usan comillas simples.

## Hito 4: agente con LangGraph

**El objetivo:** hacerle una pregunta en inglés y que el agente escriba SQL sobre las tablas de dbt, lo ejecute, lea el resultado y conteste citando los artículos. Si su SQL falla, lee el error y lo corrige.

**Decisiones del hito (aprobadas antes de escribir código):**

| Decisión | Elección | Por qué |
| --- | --- | --- |
| Cómo se monta el agente | Grafo de LangGraph escrito a mano (nodo modelo, nodo herramientas y una arista condicional), no `create_react_agent` | Unas 30 líneas, y así se entiende y se puede explicar el bucle del agente |
| Conexión con el LLM | `langchain-openai` apuntando a la URL de DeepSeek | Es la misma API compatible con OpenAI que en el etiquetado |
| Modelo | `deepseek-v4-pro`, sin modo *thinking* para empezar | Escribir SQL es más difícil que etiquetar. Sin *thinking* es más barato y el historial con herramientas es más sencillo |
| Qué sabe de las tablas | Columnas leídas de DuckDB al arrancar, notas escritas a mano y la última semana con datos | Así las columnas no se desfasan; las notas explican lo que las columnas no dicen; la semana da sentido a "esta semana" |
| Límite | Unas 10 vueltas como máximo | Un agente en bucle gasta dinero sin fin |
| Uso | `python -m agent.ask "pregunta"`, que muestra cada SQL, los tokens y el coste | Para comprobar que no se inventa nada |

### Paso 1: la herramienta `query_warehouse` (sin LLM)

**Qué:** `agent/warehouse.py` con:

- `check_sql()`: acepta exactamente una sentencia `SELECT`;
- `run_query()`: la ejecuta y devuelve el resultado o el error como texto;
- `python -m agent.warehouse "select ..."`: muestra exactamente lo que verá el agente.

Y `tests/test_warehouse.py`, con 23 tests sobre una base de datos temporal, nunca la real.

**Por qué: tres barreras, porque el SQL lo escribe un modelo**

1. **Conexión de solo lectura** (`read_only=True`). Es la garantía de verdad: aunque el modelo escriba un `DELETE`, DuckDB no lo ejecuta.
2. **Sin acceso externo** (`enable_external_access=False`). **Hallazgo importante:** con la configuración por defecto, un `SELECT` inocente puede leer ficheros del disco.
   - Lo comprobé con `read_text('requirements.txt')`, y funcionaba.
   - Si alguien consiguiera que el modelo ejecutara `select * from read_text('.env')` (por ejemplo, con texto escondido en un artículo, lo que se llama *prompt injection*), la clave de la API acabaría en la respuesta y se enviaría al proveedor del LLM.
   - Con esta opción, DuckDB lo bloquea, y no se puede volver a activar mientras la base de datos está abierta.
   - Solo lectura no lo evita, porque leer un fichero no es escribir en la base de datos.
3. **Solo un `SELECT`, comprobado con el analizador de DuckDB** (`duckdb.extract_statements`), no con expresiones regulares.
   - Clasifica bien los casos difíciles: `select ';'` es una sola sentencia, y `select 1; drop table x` son dos.
   - `DESCRIBE` cuenta como `SELECT`, lo que viene bien para que el agente mire una tabla.
   - Esta barrera no añade seguridad sobre las otras dos, pero da al modelo un error claro.

**Otras decisiones:**

- **Los errores se devuelven como texto, no se lanzan.** El agente los lee y corrige. Por ejemplo, si escribe mal una columna, DuckDB contesta: `Referenced column "titel" not found... Candidate bindings: "title"`. Esa pista basta para que el modelo se corrija.
- **50 filas como máximo, con aviso.** Se pide una fila de más (`limit(51)`) para saber si hay más resultados. El aviso dice "agrega o añade LIMIT", para que el modelo sepa que no lo ha visto todo y no conteste como si sí.
- **Celdas de más de 300 caracteres recortadas**, para que un resumen largo no se coma el contexto.
- **Formato con barras** (`col | col`): ocupa pocos tokens y se lee bien en la terminal.
- **Una conexión nueva por consulta.** Abrir DuckDB es instantáneo, y así el agente no deja la base de datos bloqueada mientras dbt o la ingesta quieren escribir.

**Problema encontrado:** DuckDB 2.0 tampoco tiene `fetchmany()` en las relaciones (como pasó con `fetchone()` en el hito 2). Se usa `relation.limit(n).fetchall()`.

**Lo que no cubre (limitación conocida):** no hay tiempo máximo por consulta. Un SQL muy caro, como un producto cartesiano enorme, podría tardar mucho. Con nuestro tamaño de datos no importa; en producción habría que cortarlo con `con.interrupt()` desde un temporizador.

**Cómo probarlo:**

```powershell
python -m pytest -q                         # 39 tests en verde (16 de esquema + 23 de la herramienta)
python -m agent.warehouse "select brand, news_type, article_count from marts.weekly_brand_summary order by article_count desc limit 5"
python -m agent.warehouse "delete from marts.fct_articles"                 # Query rejected
python -m agent.warehouse "select content from read_text('requirements.txt')"   # Permission Error
python -m agent.warehouse "select titel from marts.fct_articles"           # error con pista: "title"
```

**Conceptos:**

- **Herramienta (*tool*):** una función que el modelo puede pedir que se ejecute. El modelo no la ejecuta: devuelve "quiero llamar a X con estos argumentos", nuestro código la ejecuta y le devuelve el resultado.
- **Defensa en profundidad:** varias barreras independientes, para que si falla una sigan las demás.
- **Prompt injection:** texto metido en los datos (por ejemplo, en un artículo) que intenta dar órdenes al modelo. Por eso las herramientas deben ser seguras aunque el modelo obedezca a quien no debe.
- **Mínimo privilegio:** dar a cada componente solo los permisos que necesita. El agente solo necesita leer las tablas.

### Paso 2: el grafo y el comando `agent.ask`

**Qué:**

| Fichero | Qué hace |
| --- | --- |
| `agent/prompt.py` | Construye el prompt de sistema: columnas de los marts (leídas de DuckDB), notas a mano sobre qué significan, reglas y cobertura de los datos |
| `agent/graph.py` | La herramienta `query_warehouse` para LangChain, el modelo y el grafo |
| `agent/ask.py` | Comando de terminal: muestra cada SQL y su resultado resumido, la respuesta, los tokens y el coste |
| `tagging/llm.py` | `load_config()` acepta la lista de variables que hacen falta (el agente necesita `LLM_MODEL_BRIEF`) |
| `requirements.txt` | Se añade `langchain-openai` (1.8.9); `openai` sigue en la 3.65 |

**El grafo:**

```
START -> model --(¿pide herramientas?)--sí--> tools -> model -> ...
                 |
                 +--no--> END
```

- **Estado: `MessagesState`,** la lista de mensajes de la conversación. Cada nodo devuelve mensajes nuevos y LangGraph los añade al final.
- **Nodo `model`:** llama al LLM con el prompt de sistema delante de los mensajes. El LLM devuelve una respuesta o una petición de herramienta (`tool_calls`).
- **Nodo `tools`, escrito a mano:** ejecuta cada `tool_call` y devuelve un `ToolMessage` con el mismo `tool_call_id`. Así el modelo sabe qué resultado corresponde a qué petición.
- **Arista condicional `route_after_model`:** si el último mensaje pide herramientas va a `tools`; si no, termina.
- **`recursion_limit = 21`:** cada vuelta modelo → herramienta son 2 pasos, así que caben unas 10 consultas. Si se pasa, salta `GraphRecursionError` y el comando avisa en vez de seguir gastando.

**Por qué:**

- **`bind_tools()`** envía al modelo, en cada llamada, el esquema JSON de la herramienta. El modelo lo construye a partir de la firma (`sql: str`) y del docstring. **El docstring es documentación para el modelo**, no solo para personas.
- **La ruta de la base de datos llega a la herramienta por un cierre (`make_tools(db_path)`)**, no como argumento. El modelo solo controla el SQL, no qué fichero se abre.
- **Columnas leídas de DuckDB al arrancar.** Si un modelo de dbt cambia, el prompt se actualiza solo. Las notas a mano explican lo que el nombre de una columna no dice: que `tag_key` va en minúsculas, que el resumen semanal solo tiene moda, o que la misma noticia puede contarse varias veces.
- **La parte que cambia (cobertura y última semana) va al final del prompt**, para no romper la caché del principio.
- **Error mío encontrado al revisar el prompt:** las notas hablaban de una columna `summary` que `fct_articles` no tiene. Un prompt que describe columnas inexistentes hace que el modelo escriba SQL que falla. Es una razón más para generar la parte de columnas automáticamente.
- **Tokens desde `response_metadata["token_usage"]`,** que es lo que devuelve la API tal cual. DeepSeek da los aciertos de caché en `prompt_cache_hit_tokens`, un campo propio, así que se lee ese y, si no existe, el estándar de OpenAI.
- **`stream_mode="updates"`:** el grafo emite lo que añade cada nodo en cuanto termina, y así se ve el SQL según ocurre.

**Primera prueba** ("Which brands got the most coverage in the latest week?"):

- Una consulta correcta sobre `weekly_brand_summary`: la suma por marca, filtrada por la última semana y ordenada.
- Respuesta: Nike 10, Adidas 8, LVMH 4, Louis Vuitton 4... Coincide con nuestra consulta a mano.
- 2 llamadas al LLM, 2.315 tokens de entrada (50 % de caché, porque la segunda llamada reutiliza el principio de la primera), 216 de salida, **$0.0024**.
- **Detalle para el paso 3:** hay muchas marcas empatadas a 3 y el `LIMIT 10` corta en mitad del empate. El modelo no lo menciona.

**Problema encontrado:** un `SyntaxWarning` por una `\` dentro del diagrama del docstring, que Python intentaba leer como secuencia de escape. Lo arreglé cambiando el dibujo.

**Cómo probarlo:**

```powershell
pip install -r requirements.txt      # instala langchain-openai
python -m agent.ask "Which brands got the most coverage in the latest week?"
```

**Conceptos:**

- **Bucle del agente (ReAct):** el modelo razona, pide una acción (herramienta), observa el resultado y repite hasta poder contestar.
- **Tool calling:** el modelo no ejecuta nada. Devuelve un JSON con el nombre de la herramienta y sus argumentos, y es nuestro código quien decide ejecutarlo.
- **Estado del grafo:** los datos que pasan de un nodo a otro. Aquí, la lista de mensajes.
- **Arista condicional:** una función que, según el estado, decide a qué nodo se va después.

**Segunda prueba, en español** ("¿Qué marcas han sido más relevantes esta semana pasada?"). Encontró dos cosas:

- **Autocorrección real.** El modelo escribió `COUNT(DISTINCT source)` sobre `weekly_brand_summary`, que no tiene esa columna. DuckDB contestó `Candidate bindings: "sources", "source_count"...` y el modelo rehízo la consulta en el siguiente intento. Es justo para lo que devolvemos los errores como texto.
- **Una respuesta incorrecta: "Nike, 6 fuentes".** Solo tenemos 4 medios, y Nike salió en 3.
  - **La causa:** el modelo hizo `SUM(source_count)`. `weekly_brand_summary` tiene una fila por marca y tipo de noticia, así que si Hypebeast publicó un lanzamiento y una noticia de negocio de Nike, cuenta en las dos filas.
  - **La lección:** un recuento de valores distintos (`COUNT(DISTINCT)`) no se puede sumar entre filas.
  - **El arreglo:** una nota en el prompt ("nunca sumes `source_count`; para fuentes distintas usa `fct_article_tags` con `COUNT(DISTINCT source)`").
  - Esto se apunta como pregunta de evaluación: el error sale de la estructura de la tabla y puede volver.
- **Empates.** Con `LIMIT 10`, en cada ejecución aparecían marcas distintas de las que tienen 3 artículos. Una regla nueva en el prompt pide desempatar por nombre y avisar si el corte cae en mitad de un empate. En la siguiente ejecución, el agente amplió la lista hasta incluir todos los empatados.
- **Lo comprobé a mano** con `scripts/query.py`, y de paso cometí el error que `tag_key` evita: al agrupar por `tag_value` salían `Adidas` (4) y `adidas` (4) por separado, cuando son 8 artículos de la misma marca.

**Coste:** entre $0.001 y $0.0035 por pregunta, con 2 o 3 llamadas al LLM. La caché llega al 92-94 % cuando se repite la misma pregunta, porque el prompt de sistema es idéntico.

### Paso 3: evaluación del agente con respuestas conocidas

**Qué:**

| Fichero | Qué hace |
| --- | --- |
| `agent/runner.py` | `run_agent()` ejecuta el agente sobre una pregunta y devuelve un `AgentResult` (respuesta, SQL, tokens, coste). Lo usan `ask.py` y la evaluación |
| `evals/checks.py` | Comprobaciones automáticas: un nombre y un número en la misma línea, y enlaces (ninguno inventado y porcentaje de los esperados que aparecen) |
| `evals/agent_questions.py` | 4 preguntas. Para cada una, la respuesta correcta se calcula con SQL escrito a mano y se compara con la del agente. Guarda todo en `evals/results/agent_<fecha>.json` |
| `tests/test_checks.py` | 8 tests de las propias comprobaciones |

**Las preguntas:**

| # | Pregunta | Qué pone a prueba | Cómo se comprueba |
| --- | --- | --- | --- |
| 1 | Marcas con más cobertura en la última semana | Agregar y entender "última semana" | Las marcas por encima del empate en el 5.º puesto, con su número exacto |
| 2 | Todas las colaboraciones de la semana, con enlace | Filtrar, completitud y no inventar | Ningún enlace inventado y al menos el 90 % de los esperados |
| 3 | Artículos que no son de moda, por medio | **Trampa:** el resumen semanal solo tiene moda | Los 4 números exactos |
| 4 | En cuántos medios distintos salió Nike | **Trampa:** el error de "6 fuentes" | El número exacto (3) |

**Por qué:**

- **La verdad se calcula con SQL en el momento, no se escribe a mano.** Cuando entren artículos nuevos, las respuestas correctas cambian y la evaluación sigue valiendo.
- **Solo se comprueba automáticamente lo que no es ambiguo:** números junto a nombres y enlaces. Si la redacción es buena, lo decide una persona leyendo el JSON.
- **En la pregunta 1 solo cuentan las marcas por encima del empate.** Las que empatan a 3 pueden aparecer o no según dónde corte el agente, y eso no es un error.
- **Los checks tienen sus propios tests.** Un check que se equivoca da PASS falsos. Encontré uno al revisarlo, antes de usarlo: con `number=1`, la expresión regular aceptaba "10". Ahora un test lo comprueba.
- **Comprobar los enlaces detecta las invenciones.** Un enlace que no está en la base de datos es casi seguro inventado. Es la alucinación más dañina en un boletín.
- **El resultado se guarda en JSON** (respuesta, SQL, coste). Así se puede comparar entre versiones del prompt y revisar a mano.

**Resultado (12 de diciembre de 2026): 4 de 4, $0.016 en total.**

| # | Resultado | Detalle | Consultas | Coste |
| --- | --- | --- | --- | --- |
| 1 | PASS | Los 4 valores correctos (Nike 10, Adidas 8, LVMH 4, Louis Vuitton 4) | 2 | $0.0025 |
| 2 | PASS | 33 de 33 enlaces y 0 inventados | 1 | $0.0119 |
| 3 | PASS | Los 4 números correctos, usando `fct_articles` | 1 | $0.0009 |
| 4 | PASS | 3 medios, con `COUNT(DISTINCT source)` sobre `fct_article_tags` | 1 | $0.0009 |

**Lo que los checks no ven (revisión a mano del JSON):**

- **Pregunta 1: el modelo repite un error de columna.** Primero intentó `COUNT(DISTINCT source)` sobre `weekly_brand_summary`, la misma columna inexistente que en la prueba en español. Se corrigió solo, pero gasta una llamada de más. La nota del prompt dice qué no hacer, pero el modelo sigue queriendo esa columna.
- **Pregunta 1: una afirmación que no sale de los datos.** "Louis Vuitton is an LVMH-owned brand, so their combined coverage would be 8 articles."
  - Es cierto que LVMH es dueño de Louis Vuitton, pero lo sabe el modelo, no nuestras tablas.
  - El 8 está mal: un artículo que menciona a las dos marcas cuenta dos veces.
  - El prompt ya dice "no inventes números", y aun así pasa. Es el tipo de error que, en el boletín del hito 5, tendrá que revisar una persona.
- **Pregunta 2: el coste depende de la salida.** 33 enlaces son muchos tokens de salida, que son los más caros. Por eso cuesta 10 veces más que las demás.
- **Pregunta 2: errores del etiquetado, no del agente.** Algunos artículos marcados como `collaboration` son dudosos (un parka "made with Spinnova fibre" es más un lanzamiento con un proveedor). El agente filtra bien; la etiqueta de origen es discutible. Esto se mide en la evaluación del etiquetado del hito 6.

**Cómo probarlo:**

```powershell
python -m pytest -q                      # 47 tests en verde
python -m evals.agent_questions          # 4 preguntas, unos 1,6 céntimos
python -m evals.agent_questions --only 4 # una sola pregunta
```

**Conceptos:**

- **Evaluación con respuestas conocidas (*golden answers*):** comparar la salida del agente con un resultado calculado de forma independiente.
- **Regresión:** algo que funcionaba y deja de funcionar tras un cambio. Volver a ejecutar la evaluación tras cada cambio del prompt lo detecta.
- **Recall (exhaustividad):** de lo que debería aparecer, cuánto aparece. Aquí, enlaces citados entre enlaces esperados.
- **Alucinación:** contenido que el modelo presenta como cierto sin que venga de los datos. Los enlaces se pueden comprobar automáticamente; las afirmaciones en texto libre, no siempre.

**Segunda ejecución (13 de diciembre de 2026): otra vez 4 de 4, $0.012.** En esta ocasión la pregunta 1 acertó a la primera (1 consulta en vez de 2). El modelo no se comporta igual en cada ejecución ni con `temperature=0`. Por eso una sola ejecución verde no demuestra nada y conviene repetir.

**Problema encontrado: un corte de red tumbaba toda la evaluación.**

- La primera vez que se ejecutó, el ordenador no tenía wifi. El error fue `getaddrinfo failed`: no se pudo resolver `api.deepseek.com`.
- El cliente reintentó 3 veces y luego lanzó la excepción. Esa excepción paró el programa y se perdieron los resultados de las demás preguntas.
- **Arreglo en la evaluación:** cada pregunta va dentro de un `try`.
  - Un `APIError` (red o proveedor) se apunta como `ERROR` y se sigue con la siguiente pregunta. El JSON se guarda igualmente.
  - Un `AuthenticationError` sí para todo, porque una clave mala falla en todas las preguntas.
- **Arreglo en `agent.ask`:** un mensaje de una línea según el tipo de error (clave rechazada, sin conexión, error del proveedor) en vez de 150 líneas de traceback.
- **Comprobado simulando el corte** con `LLM_BASE_URL=https://no-such-host.invalid` solo para esa ejecución: la evaluación mostró `ERROR` y guardó el JSON, y `ask` mostró el mensaje claro.
- **La distinción importante:** un `ERROR` (no se pudo ejecutar) no es un `FAIL` (el agente se equivocó). Mezclarlos falsearía la medida de calidad.

**Resultados en el repo:** los JSON de `evals/results/` se suben. Son la prueba de que el agente se evaluó y permiten comparar entre versiones del prompt. Solo contienen titulares y enlaces públicos.

## Hito 5: tabla `runs`, búsqueda y boletín semanal

### Decisiones del hito (aprobadas antes de escribir código)

#### El boletín se genera con datos fijos y una sola llamada al LLM, no con el agente

La idea original era que el agente del hito 4 redactara el boletín: darle una instrucción tipo "escribe el boletín de esta semana" y dejarle decidir qué consultar. Se cambia por una cadena fija de dos pasos:

1. **Un script reúne los datos con consultas SQL fijas:** top de marcas, colaboraciones, lanzamientos y noticias de negocio de la semana, cada una con su enlace.
2. **Una sola llamada a `deepseek-v4-pro`** redacta el boletín a partir de esos datos y nada más.

**Por qué:**

- **El boletín es una tarea fija.** Todas las semanas se necesitan las mismas secciones. Un agente sirve cuando no se sabe de antemano qué pasos hay que dar, como en una pregunta abierta. Aquí sí se sabe, así que dejar que el modelo decida qué consultar solo añade variación sin aportar nada.
- **Reproducible.** Con consultas fijas, dos ejecuciones sobre los mismos datos parten de la misma información. Con el agente, una semana puede consultar las colaboraciones y la siguiente olvidarlas. Lo vimos en el hito 4: la misma pregunta usó 1 consulta en una ejecución y 2 en otra.
- **Comprobable.** Como sabemos exactamente qué enlaces le pasamos, se puede verificar que **cada enlace del boletín está en esa lista**. Si aparece uno que no le dimos, es inventado y el boletín se marca como fallido. Con el agente, la lista de enlaces "válidos" dependería de lo que hubiera consultado.
- **Más barato y predecible.** Una llamada en vez de un bucle de 2 a 10 llamadas, cada una reenviando todo el historial. El coste por boletín se conoce de antemano.
- **Más fácil de depurar.** Si el boletín sale mal, se separa enseguida si el problema está en los datos (la consulta) o en la redacción (el prompt). Con el agente, ambas cosas van mezcladas en un bucle.
- **Qué se pierde:** flexibilidad. El agente podría encontrar algo inesperado ("esta semana hay muchas noticias de Dinamarca"). Se compensa así: las preguntas abiertas siguen yendo al agente, y la búsqueda `search_articles` le da otra forma de explorar.
- **Regla general:** usar un flujo fijo cuando los pasos se conocen y un agente cuando no. Un flujo fijo con LLM en algunos pasos suele ser más fiable que un agente libre para tareas que se repiten.

**Lo que no resuelve:** el modelo puede seguir añadiendo conocimiento propio, como el "LV es de LVMH" del hito 4. Las instrucciones lo prohíben, la comprobación de enlaces detecta los inventados, y el boletín termina con "Draft: review before sending", porque una persona lo revisa antes de enviarlo.

#### Otras decisiones del hito

| Decisión | Elección | Por qué |
| --- | --- | --- |
| Registro de ejecuciones | Tabla `ops.runs` en el mismo DuckDB: tipo, inicio, fin, estado, modelo, llamadas, tokens, coste, error y detalles en JSON | Saber cuánto cuesta y cuánto falla cada parte. La ingesta no se registra aquí porque dlt ya guarda su historial en `_dlt_loads` |
| Búsqueda | BM25 (extensión FTS de DuckDB) sobre el título y `summary_en`, con el índice reconstruido en el `dbt build` | Para temas que no son etiquetas ("sostenibilidad"). Sin embeddings, porque con 231 artículos no compensan |
| Seguridad de la búsqueda | Cargar la extensión, luego cortar el acceso externo y luego bloquear la configuración (`lock_configuration`) | Con el acceso externo cortado no se puede cargar la extensión. En este orden sí, y después no se puede deshacer. Comprobado sobre una copia temporal de la base de datos |

### Paso 1: la tabla `ops.runs`

**Qué:**

| Fichero | Qué hace |
| --- | --- |
| `ops/runs.py` | `track_run()`: un bloque `with` que registra la ejecución al terminar, vaya bien o mal. `python -m ops.runs` muestra las últimas ejecuciones y los totales por tipo |
| `tests/test_runs.py` | 6 tests sobre una base de datos temporal |
| `tagging/tag_articles.py` | Registra cada tanda como `tag`: llamadas, tokens, coste, artículos etiquetados y fallidos |
| `agent/ask.py` | Registra cada pregunta como `agent_question`: la pregunta, el SQL ejecutado y si contestó |
| `evals/agent_questions.py` | Registra cada evaluación como `eval`: aciertos, errores y el nombre del JSON de resultados |

**Columnas:** `run_id`, `run_type`, `started_at`, `finished_at`, `duration_s`, `status`, `model`, `llm_calls`, `prompt_tokens`, `cached_tokens`, `completion_tokens`, `cost_usd`, `error`, y `details` en formato JSON.

**Por qué:**

- **Un gestor de contexto (`with`), no llamadas sueltas a "guardar".** El registro se escribe en el `finally`, así que se guarda también cuando hay una excepción, y es la ejecución fallida la que más interesa tener apuntada. Después, la excepción se vuelve a lanzar: registrar no oculta errores.
- **Cuatro estados:**
  - `ok`;
  - `partial`: se ejecutó pero algo no terminó, por ejemplo artículos que no se pudieron etiquetar, o una pregunta de la evaluación que no pudo correr;
  - `error`: hubo una excepción;
  - `interrupted`: Ctrl+C.
- **El estado dice si se pudo ejecutar, no si el resultado es bueno.** Una evaluación que corre entera y saca un FAIL tiene estado `ok`, con los aciertos en `details`. Al principio lo puse mal (FAIL → `partial`) y lo corregí: es la misma distinción entre ERROR y FAIL del hito 4. Mezclar salud y calidad haría que una alerta de "ejecuciones fallidas" saltara cuando el agente se equivoca, y no cuando el sistema está roto.
- **Un fallo al registrar no rompe el trabajo.** Si DuckDB está bloqueado por otro proceso, se muestra un aviso y el trabajo sigue. El registro es secundario. Hay un test para esto.
- **Una conexión de escritura corta para cada registro.** DuckDB solo deja escribir a un proceso a la vez. En producción, esta tabla iría en Postgres o en una herramienta de observabilidad (LangSmith, Langfuse), que además guardan cada llamada al LLM.
- **`details` en JSON:** cada tipo de ejecución guarda cosas distintas (la pregunta y el SQL; los etiquetados y fallidos; los aciertos). Una columna JSON evita una tabla por tipo. Las columnas que se suman y se filtran (tokens, coste, estado) sí van por separado.
- **El `--dry-run` no registra nada,** porque no llama a la API.
- **Limitación:** si `run_agent` falla a mitad de camino, los tokens gastados antes del fallo no se suman, porque el resultado parcial se pierde con la excepción. La ejecución queda registrada como `error`, pero con un coste algo menor del real.

**Prueba real:** "How many fashion articles did each source publish in the latest week?" → 2 llamadas, 90 % de caché, $0.0010, 3,1 segundos, registrada como `agent_question` con estado `ok`.

**Cómo probarlo:**

```powershell
python -m pytest -q                  # 53 tests en verde
python -m agent.ask "How many fashion articles did each source publish in the latest week?"
python -m ops.runs                   # últimas ejecuciones y totales por tipo
```

**Conceptos:**

- **Observabilidad:** poder responder qué ha pasado, cuánto ha costado y qué ha fallado sin tener que reproducirlo.
- **Gestor de contexto:** un objeto que ejecuta código al entrar y al salir de un bloque `with`, también cuando sale por una excepción.
- **Salud frente a calidad:** "¿se ejecutó?" y "¿acertó?" son métricas distintas, con alertas distintas.

### Paso 2: búsqueda `search_articles`

**Qué:**

| Fichero | Qué hace |
| --- | --- |
| `dbt/models/marts/article_search.sql` | Tabla con el texto que se puede buscar (título y `summary_en`). Su post-hook construye el índice BM25 |
| `dbt/profiles.yml` | `extensions: [fts]`: dbt instala y carga la extensión de búsqueda |
| `agent/search.py` | `search_articles()`: hasta 10 artículos con puntuación, semana, medio, título, enlace y resumen. `python -m agent.search "palabras"` muestra lo que verá el agente |
| `agent/graph.py` | Segunda herramienta del agente, con un docstring que explica cuándo usarla |
| `agent/prompt.py` | Explica las dos herramientas y cuándo usar cada una. Regla nueva: no añadir datos de conocimiento propio |
| `agent/runner.py` | Registra qué herramienta se usó en cada paso (`[SQL]` o `[SEARCH]`) |
| `tests/test_search.py` | 6 tests con un índice propio en una base de datos temporal |
| `evals/agent_questions.py` | Pregunta 5: artículos sobre CEOs, un tema que no es una columna |

**Por qué:**

- **Para qué sirve una búsqueda si ya hay SQL:** las etiquetas solo cubren marcas, prendas, colores, materiales y tipo de noticia. "¿Qué se ha dicho de los CEOs?" o "¿hay noticias de sostenibilidad?" no tienen columna.
- **BM25:** puntúa más alto los artículos que contienen las palabras buscadas, sobre todo si son palabras poco frecuentes en el resto de artículos y aparecen en textos cortos. Es el ranking clásico de los buscadores.
- **El índice se construye en dbt (post-hook), no a mano.** Un índice de búsqueda no se actualiza solo cuando cambian los datos. Construyéndolo después de crear la tabla, cada `dbt build` lo deja al día.
- **El modelo envía palabras, no SQL, y van como parámetro (`?`).** Lo que escriba el modelo nunca forma parte del SQL. Comprobado: buscar `x'); drop table marts.fct_articles; --` solo busca esas palabras.
- **La conexión sigue igual de cerrada que en `query_warehouse`, pero en otro orden:**
  1. Cargar la extensión `fts`. Con el acceso externo cortado, DuckDB no puede cargarla, porque cargar una extensión es leer un fichero.
  2. Cortar el acceso externo.
  3. `lock_configuration = true`, para que nada pueda volver a activarlo.
  - Un test comprueba que, después, `read_text` y cualquier `SET` fallan.
- **`only_fashion=True` por defecto,** igual que el resto del agente.
- **El docstring de la herramienta avisa de que busca palabras, no significados,** para que el modelo pruebe sinónimos si no encuentra nada.
- **La tabla `article_search` no aparece en la lista de columnas del prompt.** Duplica `fct_articles` y solo la usa la búsqueda: mostrarla haría el prompt más largo sin aportar nada.

**Limitación encontrada al probarlo: BM25 busca palabras, no significados.**

- Buscando "sustainability recycled" salen 2 artículos, pero no el de Miu Miu y Wrangler sobre vaqueros *upcycled*.
- Para BM25, "recycled" y "upcycled" son palabras distintas.
- Una búsqueda por embeddings (vectores de significado) sí los relacionaría. Es la mejora natural si hubiera más datos o más tiempo, y se puede combinar con BM25 (búsqueda híbrida).

**Evaluación: 5 de 5, $0.019.**

| # | Herramienta usada | Resultado |
| --- | --- | --- |
| 1 | SQL | PASS, y esta vez sin el comentario "LV es de LVMH" (efecto de la regla nueva, aunque una ejecución no lo demuestra) |
| 2 | SQL | PASS: 33 de 33 enlaces |
| 3 | SQL | PASS |
| 4 | SQL | PASS |
| 5 | SEARCH "CEO" | PASS: 4 de 4 enlaces y 0 inventados |

**Sobre la pregunta 5:** también se podía responder con SQL y `ILIKE '%CEO%'`. No demuestra que la búsqueda sea imprescindible, pero sí que el agente elige la herramienta adecuada para un tema que no es una columna.

**Cómo probarlo:**

```powershell
dbt build --project-dir dbt --profiles-dir dbt     # 37 de 37, incluido el índice
python -m agent.search "sustainability recycled"
python -m agent.ask "Are there any articles about store openings this week?"
python -m pytest -q                                # 59 tests
python -m evals.agent_questions                    # 5 preguntas, unos 2 céntimos
```

**Conceptos:**

- **Búsqueda de texto completo (*full-text search*):** un índice que permite encontrar documentos por las palabras que contienen, sin leerlos todos.
- **BM25:** fórmula de ranking que tiene en cuenta cuántas veces aparece una palabra, lo rara que es en el conjunto de documentos y la longitud del texto.
- **Stemming:** reducir las palabras a su raíz ("recycled" → "recycl") para que coincidan sus variantes. No relaciona palabras distintas con significado parecido.
- **Búsqueda semántica:** buscar por significado con embeddings. **Búsqueda híbrida:** combinar las dos.
- **Consulta parametrizada:** pasar los valores aparte del texto SQL (`?`), para que nunca se interpreten como código. Es la defensa estándar contra la inyección SQL.

**Prueba de la usuaria:** "Are there any articles about store openings this week?"

- El agente pidió **dos búsquedas a la vez en una sola llamada** (`store opening` y `opens store`). Usó sinónimos, como le pide el docstring, y una herramienta puede recibir varias peticiones en paralelo en el mismo turno. Por eso fueron 2 llamadas al LLM y no 3.
- Encontró 9 aperturas de la última semana. Dejó fuera la de Miista porque es de la semana anterior, y lo explicó.
- Costó $0.0058, más que una pregunta normal: los resultados de búsqueda traen resúmenes y enlaces, así que son más tokens de entrada.

### Paso 3: el boletín semanal

**Qué:**

| Fichero | Qué hace |
| --- | --- |
| `brief/compose.py` | Todo menos la llamada al LLM: reunir los datos de la semana, construir el prompt, validar el borrador y renderizar el Markdown final. Son funciones puras, que se prueban sin la API |
| `brief/weekly.py` | Comando: `python -m brief.weekly [--week AAAA-MM-DD] [--dry-run]`. Una llamada a `deepseek-v4-pro`, validación, un reintento y registro en `ops.runs` |
| `tests/test_brief.py` | 11 tests de validación y renderizado |
| `briefs/2026-12-07.md` | El primer boletín real |

**Cómo funciona:**

1. **Datos fijos (SQL):** todos los artículos de moda de la semana, ordenados por tipo; artículos por medio; top de marcas sin cortar empates; y las prendas, colores y materiales más mencionados.
2. **Cada artículo lleva una referencia corta**, por ejemplo `[A12] (collaboration | Hypebeast | brands: Nike) Título. Resumen.`
3. **El modelo escribe 4 secciones fijas** (Top stories, Collaborations and launches, Business and retail, What to watch) y cita las referencias, nunca los enlaces.
4. **Validación del borrador:**
   - están las 4 secciones;
   - todas las referencias existen;
   - no hay ninguna URL;
   - cada viñeta cita al menos un artículo, y las de "What to watch" al menos dos;
   - la longitud es razonable;
   - el texto no se ha cortado por el límite de tokens.
5. **Si falla la validación,** se le enseña al modelo su borrador y la lista de problemas, y se reintenta una vez. Si vuelve a fallar, **no se guarda nada**: el estado queda como `error` en `ops.runs`, con el borrador rechazado en `details`.
6. **El código monta el fichero final:** título, totales, el borrador con las referencias convertidas en enlaces (`[A3, A17]` → `([FashionUnited](url), [WWD](url))`), la tabla de marcas y un pie que dice "Draft: review before sending", con el modelo, la fecha y el coste.

**Por qué (además de la decisión de no usar el agente, explicada al principio del hito):**

- **El modelo nunca escribe enlaces.** Cita `[A12]` y el código pone el enlace. Así, **un enlace inventado es imposible por construcción**, en vez de algo que hay que detectar después. Es más fuerte que la comprobación del hito 4, que solo podía decir si un enlace existía en la base de datos.
- **Las cifras las pone el código.** Los totales y la tabla de marcas salen de SQL. El modelo puede equivocarse redactando, pero no en los números de la cabecera.
- **Las reglas importantes se comprueban en el código, no solo se piden en el prompt.** El primer boletín válido tenía en "What to watch" una viñeta con un solo artículo, aunque el prompt pedía dos. El validador no lo miraba. Ahora sí, y el boletín siguiente tenía patrones de verdad (polarización del lujo, presión sobre el calzado, IA en las operaciones) en vez de una anécdota suelta.
- **`temperature=0.3`:** un poco de variedad al redactar. Los hechos vienen de la entrada, así que no es arriesgado.
- **Salida en inglés y en Markdown:** el equipo de una marca danesa trabaja en inglés, y el Markdown se lee igual en GitHub, en Streamlit o en un correo.

**Problemas encontrados por el camino:**

1. **Primer intento: rechazado dos veces por largo** (781 y 758 "palabras", con un límite de 600). Hubo dos causas:
   - **Mi recuento estaba inflado:** contaba las referencias (`[A3,` `A17]`) como palabras. Ahora se quitan antes de contar. Un test lo detectó además: la referencia quitada dejaba el punto suelto y se contaba como palabra.
   - **A los modelos se les da mal contar palabras.** "Recorta a 600" apenas funcionó en el reintento (de 781 a 758). Lo que sí controlan es la estructura: de 3 a 5 noticias destacadas, como mucho 6 viñetas por sección y una o dos frases por viñeta. Con eso salió a la primera, con 505 palabras.
   - **Lo bueno:** la validación funcionó como debía. No se guardó un boletín que no cumplía, y el fallo quedó en `ops.runs` ($0.026, 2 llamadas).
2. **La regla de "What to watch"** solo estaba en el prompt (explicado arriba).

**Resultado:**

| Ejecución | Resultado | Palabras | Artículos citados | Coste |
| --- | --- | --- | --- | --- |
| 1 | Rechazado tras reintentar (largo) | 781 → 758 | 36 | $0.0264 |
| 2 | Válido | 505 | 31 | $0.0194 |
| 3 (con la regla de "What to watch") | Válido | 464 | 31 | **$0.0039** (100 % de caché) |

- **Caché:** la tercera ejecución tenía la misma entrada que la segunda, así que todo el prompt salió de caché y costó 5 veces menos. Lo normal es un boletín a la semana con datos nuevos, unos 2 céntimos.
- **Lo mejor del boletín:** juntó los 3 artículos del vestido de Lady Di en una sola noticia y **señaló que los medios dan precios distintos** ($5.8M frente a $7.2M). Es justo lo que haría una persona.
- **Lo que hay que revisar a mano:** las interpretaciones de "What to watch" ("Luxury is polarising"). Están apoyadas en artículos citados, pero son conclusiones del modelo. Por eso el pie dice "Draft: review before sending".

**Cómo probarlo:**

```powershell
python -m pytest -q                       # 70 tests en verde
python -m brief.weekly --dry-run          # ver el prompt exacto, sin llamar a la API
python -m brief.weekly                    # generar briefs/<semana>.md (unos 2 céntimos)
python -m ops.runs                        # ver los boletines (también el fallido)
```

**Conceptos:**

- **Pipeline frente a agente:** un flujo fijo en el que el LLM es un paso más, frente a un bucle en el que el LLM decide los pasos.
- **Grounding con referencias:** el modelo trabaja con identificadores de fuentes, y el código resuelve esos identificadores a datos reales. Es lo que hacen los sistemas de citas en RAG.
- **Validar y reintentar con el error (*self-correction*):** se le enseña al modelo qué falla en su salida. Funciona con la estructura (secciones, referencias) y mucho peor con contar.
- **Restricción en el prompt frente a restricción en el código:** lo que solo se pide puede incumplirse sin que nadie lo vea; lo que se comprueba, no.

## Hito 6: API, página web, evaluación del etiquetado y README

### Decisión: una API con FastAPI en vez de Streamlit

El plan original decía "una app de Streamlit para hacer preguntas y leer el boletín". Se cambia por **una API HTTP (FastAPI) y una página web sencilla que es solo un cliente de esa API**.

**Por qué:**

- **El sistema tiene que poder usarlo otro sistema, no solo una persona.** Con Streamlit, la lógica y la interfaz van juntas en un script y nadie más puede llamar al agente. Con una API, el agente, la búsqueda, el boletín y los costes son endpoints con un contrato claro (entradas y salidas validadas con Pydantic). Cualquier cliente puede usarlos:
  - la página web de este proyecto;
  - un bot de Slack o Teams que publique el boletín cada lunes;
  - un sistema interno (PIM, herramienta de merchandising) que llame a `/api/ask`;
  - un cron que llame a `POST /api/briefs`.
- **Añadir un canal no toca el núcleo.** Para mandar el boletín a Slack basta un cliente más que llame a la API. El agente, el boletín y las validaciones no cambian. Es separar responsabilidades: el núcleo hace el trabajo, y la API es la frontera por la que se integran los demás.
- **Documentación y pruebas gratis.** FastAPI genera `/docs` (OpenAPI) a partir del código y de los modelos de Pydantic. Ahí cualquiera ve qué recibe y qué devuelve cada endpoint y puede probarlo sin leer el código.
- **Es lo que se valora en un puesto de integraciones:** diseñar contratos, validar entradas, gestionar errores (códigos HTTP), autenticación, streaming y concurrencia.
- **Por qué no las alternativas:**
  - **Streamlit, Gradio o NiceGUI:** son buenos para prototipos de datos, pero mezclan interfaz y lógica, y no dejan nada que otro sistema pueda usar.
  - **React:** sería una interfaz más vistosa, pero exige Node y mucho código de frontend que no aporta al objetivo del proyecto. Una página con HTML, CSS y JavaScript sin frameworks basta para enseñar la API.

### Paso 1: la API

**Qué:**

| Endpoint | Qué hace | ¿Llama al LLM? |
| --- | --- | --- |
| `GET /api/health` | ¿Está viva? Última semana con datos, artículos, última ingesta. Sin clave | No |
| `POST /api/ask` | Pregunta al agente y espera la respuesta completa | Sí, unos $0.001-0.01 |
| `POST /api/ask/stream` | Lo mismo, pero envía los pasos del agente según ocurren (Server-Sent Events) | Sí |
| `GET /api/search?q=` | Búsqueda BM25 | No |
| `GET /api/briefs`, `GET /api/briefs/{semana}` | Lista de boletines y un boletín en Markdown | No |
| `POST /api/briefs` | Genera el boletín de una semana | Sí, unos $0.02 |
| `GET /api/runs` | Últimas ejecuciones y totales de `ops.runs` | No |

Ficheros:

- `app/api.py`: la API.
- `app/__main__.py`: `python -m app` arranca el servidor en `127.0.0.1:8000`.
- `tests/test_api.py`: 9 tests.

**Cambios en el código existente, para que la API lo reutilice en vez de copiarlo:**

- `agent/runner.py`: `iter_agent()` es un generador que emite eventos (`tool_call`, `tool_result`, `answer`, `done`). `run_agent()` (CLI y evaluación) lo consume entero; el streaming los reenvía al navegador.
- `agent/search.py`: `search_rows()` devuelve filas (para la API en JSON), y `search_articles()` las formatea como texto para el agente.
- `brief/weekly.py`: `generate_brief()` es una función que lanza `BriefError` con un tipo (`no_data`, `unreachable`, `invalid`). La API traduce cada tipo a un código HTTP (404, 502, 422). El comando de terminal es ahora un envoltorio pequeño.

**Por qué:**

- **Streaming con Server-Sent Events (SSE).** Una pregunta tarda entre 3 y 10 segundos. Enseñar "buscando…" y "ejecutando SQL…" según ocurre hace que la espera se entienda, y deja ver lo que hace el agente. SSE es más sencillo que WebSockets: el servidor envía y el navegador escucha, que es justo lo que hace falta.
- **Validación en la entrada:** pregunta de entre 1 y 500 caracteres, búsqueda de hasta 200, `limit` entre 1 y 50, semana con formato de fecha. Una petición mala recibe un 422 **antes** de llamar al LLM, así que no cuesta nada. Un test lo comprueba sustituyendo el LLM por una función que falla si alguien la llama.
- **Errores del proveedor → 502** con un mensaje claro: clave rechazada, sin conexión o error del proveedor. Nunca se devuelve el traceback.
- **Clave de API opcional (`APP_API_KEY`).** Sin ella, la API queda abierta, que es lo cómodo en local. Con ella, todo menos `/health` exige la cabecera `X-API-Key`.
  - Importa porque `/ask` y `POST /briefs` **gastan dinero**: una API abierta en una red es una tarjeta de crédito abierta.
  - La clave se compara con `secrets.compare_digest`, que tarda lo mismo acierte o falle, para no dar pistas por tiempos de respuesta.
- **Solo escucha en `127.0.0.1`,** así que no es accesible desde otras máquinas de la red.
- **Cada petición registra su ejecución en `ops.runs`** con `source: api` o `api-stream`. Si el navegador se cierra a mitad de un streaming, se registra como `interrupted` ("client disconnected").

**Problema encontrado antes de que ocurriera: conexiones a DuckDB en paralelo.**

- Una API atiende varias peticiones a la vez, en hilos distintos.
- Lo comprobé con un script: DuckDB **no deja abrir el mismo fichero dos veces en un mismo proceso con configuraciones distintas a la vez**. Las combinaciones solo lectura + búsqueda y solo lectura + escritura daban error; solo lectura + solo lectura iba bien.
- Nuestro código abre el fichero de tres formas: solo lectura sin acceso externo (SQL del agente), solo lectura con la extensión de búsqueda, y escritura (`ops.runs`).
- En la terminal nunca coinciden. En la API, una pregunta y una búsqueda simultáneas habrían fallado de vez en cuando, que es el peor tipo de fallo porque es difícil de reproducir.
- **Solución:** `ops/db.py` define un cerrojo (`DB_LOCK`) que se toma al abrir cualquier conexión. Cada conexión dura milisegundos y las llamadas al LLM, que son lo lento, quedan fuera del cerrojo.
- **En producción** la solución sería un almacén que admita varios escritores (Postgres, o un warehouse como BigQuery o Snowflake) en vez de un fichero DuckDB.

**Prueba real (servidor arrancado y llamadas desde fuera):**

- `/api/health` → 231 artículos, última semana 2026-12-07.
- `/docs` → 200.
- `/api/search?q=store opening` → Sunspel, Hatstore, Pacsun.
- `POST /api/ask` "Which materials were mentioned most in the latest week?" → leather 10, denim 5, cotton 4…, $0.0017.
- `POST /api/ask/stream` con `curl` → llegan los eventos `tool_call` (SEARCH "AI artificial intelligence"), `tool_result`, `answer` y `done`, en ese orden.

**Otros cambios:**

- `requirements.txt`: fuera `streamlit` y `pandas` (ningún fichero los usaba), dentro `fastapi` y `uvicorn`.
- `.env.example`: nueva variable `APP_API_KEY`, opcional.

**Cómo probarlo:**

```powershell
pip install -r requirements.txt
python -m pytest -q              # 79 tests
python -m app                    # deja esta terminal abierta
```

Y en el navegador:

- http://127.0.0.1:8000/docs: documentación interactiva. Prueba `GET /api/search` ("Try it out") y `POST /api/ask`.
- http://127.0.0.1:8000/api/health

**Conceptos:**

- **API REST:** recursos (boletines, ejecuciones) a los que se accede con métodos HTTP: `GET` para leer y `POST` para crear o ejecutar.
- **OpenAPI:** una descripción estándar de una API, de la que salen la documentación y los clientes automáticos.
- **Server-Sent Events:** una conexión HTTP que el servidor mantiene abierta para ir enviando eventos.
- **Códigos HTTP:** 200 bien, 201 creado, 401 sin autorización, 404 no existe, 422 entrada no válida, 502 falló un servicio del que dependemos, 503 no disponible.
- **Condición de carrera:** un fallo que solo ocurre cuando dos cosas pasan a la vez, en un orden concreto. Un cerrojo (*lock*) lo evita haciendo que esperen su turno.

**Sobre la clave de API:** está implementada pero desactivada (`APP_API_KEY` vacío), porque la API solo escucha en el propio ordenador. **Mejora para producción:** si se despliega en un servidor, activar la clave (o un login de verdad con OAuth/SSO de la empresa), servir solo por HTTPS y poner un límite de peticiones por minuto en `/ask` y `POST /briefs`, que son los que gastan.

**`/docs` frente a la página web:** `/docs` es la vista de quien integra otro sistema (qué recibe y qué devuelve cada endpoint). La página web del paso 2 es la vista de quien lee el boletín y hace preguntas. Las dos usan la misma API.

### Paso 2: la página web

**Qué:** `app/static/` (`index.html`, `style.css`, `app.js`), servida por la misma API en http://127.0.0.1:8000. Tiene cuatro pestañas:

| Pestaña | Qué hace | Endpoint |
| --- | --- | --- |
| Ask | Escribes una pregunta (o pulsas un ejemplo) y ves los pasos del agente en directo: "Searching the articles for…", "Querying the data" (con el SQL desplegable) y luego la respuesta formateada, con llamadas, tokens y coste | `POST /api/ask/stream` |
| Weekly brief | Selector de semana y boletín formateado. Botón para escribir el de esta semana, que pide confirmación porque cuesta unos 2 céntimos | `GET/POST /api/briefs` |
| Search | Búsqueda BM25, con resultados en tarjetas (medio, tipo, semana, título enlazado, resumen) | `GET /api/search` |
| Costs | Cuatro cifras clave (gasto total, coste medio por pregunta y por boletín, ejecuciones que no salieron bien) y una tabla de las últimas ejecuciones | `GET /api/runs` |

Arriba, un indicador de estado con los artículos, la última semana y la última ingesta (`/api/health`).

**Diseño:**

- **Tipografía:** *Fraunces* (serif editorial, como la de las revistas de moda) para los títulos y *DM Sans* para el texto. Se cargan de Google Fonts. Sin conexión, el navegador usa Georgia y la fuente del sistema.
- **Colores:** fondo rosa muy suave (`#fcf6fa`), texto ciruela oscuro (`#2b1631`), acentos rosa frambuesa (`#d6457f`) y orquídea (`#7b3fa0`), y una cabecera con degradado de rosa a lila.
- **Estados con icono y texto, no solo con color** (✓ OK, ✕ Error, ! Partial), para que se entiendan también con daltonismo.
- **Costes sin gráficos:** cuatro cifras clave bastan; un gráfico no aportaría nada con tan pocos datos.

**Por qué así:**

- **HTML, CSS y JavaScript sin frameworks ni compilación.** Son tres ficheros que sirve FastAPI, sin Node, npm ni React. La página es solo un cliente de la API.
- **El texto del LLM no se mete en la página tal cual.** Es texto que no controlamos: un artículo podría llevar HTML o JavaScript malicioso que el modelo repitiera en su respuesta, y mostrarlo directamente lo ejecutaría en el navegador. Esto se llama XSS. Por eso `app.js` tiene su propio renderizador de Markdown:
  1. **Primero escapa todo** (`<` pasa a ser `&lt;`...).
  2. Después convierte solo un subconjunto de Markdown: encabezados, listas, negrita, cursiva, tablas y separadores.
  3. **Solo acepta enlaces `http(s)://`**, nunca `javascript:`. Se abren en otra pestaña con `rel="noopener noreferrer"`.
  - El SQL y los resultados se insertan con `textContent`, que nunca interpreta HTML.
- **Server-Sent Events leídos con `fetch`.** El `EventSource` del navegador solo admite `GET`, y la pregunta va en un `POST`, así que `app.js` lee el flujo a trozos y separa los eventos por líneas en blanco.
- **Confirmación sin ventanas emergentes.** El botón de escribir el boletín cambia a "Confirm · about $0.02" durante 5 segundos. No usa `confirm()`, que bloquea la página.
- **Si la API tuviera clave, la página la pediría** y la guardaría solo en ese navegador (`localStorage`).

**Cambio en la API:** `/api/runs` devuelve ahora un campo `detail` legible según el tipo de ejecución:

- la pregunta;
- "Week of …" para un boletín;
- "5 of 5 questions passed" para una evaluación;
- "N articles tagged, M failed" para un etiquetado;
- o el mensaje de error si lo hubo.

**Revisión visual:** hice capturas de las pestañas con Edge en modo *headless* (`msedge --headless --screenshot`) antes de dártela. Así encontré que en la tabla de costes se partían en dos líneas la fecha, el tipo y la duración, y que los boletines y evaluaciones no tenían detalle. Las dos cosas están corregidas.

**Cómo probarlo:**

```powershell
python -m app
```

Abre http://127.0.0.1:8000. Haz una pregunta en Ask y mira los pasos, lee el boletín, busca "store opening" y mira los costes.

**Conceptos:**

- **XSS (Cross-Site Scripting):** que un texto controlado por otro acabe ejecutándose como código en tu página. Se evita escapando antes de mostrar.
- **Cliente fino:** una interfaz sin lógica de negocio propia, que solo llama a la API y muestra lo que recibe.
- **Accesibilidad:** que la información no dependa solo del color, que haya foco visible al navegar con el teclado y que las pestañas tengan roles ARIA.

### Paso 3: portada "This week" con gráficos y fotos

**Qué:** una pestaña nueva, **This week**, que es ahora la portada. Tiene:

- **Cabecera tipo moodboard:** un collage de 4 fotos, el título y cuatro cifras de la semana (artículos de moda, marca con más cobertura, color de la semana y material principal).
- **The week in colour:** una franja donde cada color ocupa un ancho proporcional a sus artículos, y debajo una muestra por color con su nombre y su número. Se dibujan con el color real (negro como negro, burdeos como burdeos) gracias a un diccionario de los 34 nombres de color que ha etiquetado el modelo.
- **Brands with the most coverage:** barras horizontales.
- **Materials** y **Garments:** dos rankings pequeños, uno al lado del otro.
- **What kind of news:** cuántos artículos de cada tipo (negocio, colaboraciones, lanzamientos…).
- Al pasar el ratón sale el número exacto y su porcentaje sobre la semana. **Al hacer clic en una barra o un color se abre la búsqueda con esa palabra:** el gráfico sirve de entrada a los artículos.
- Selector de semana.

Ficheros:

- `GET /api/trends?week=`: endpoint nuevo en `app/api.py`. Solo SQL, sin LLM, así que es gratis.
- `app/static/img/`: las fotos, `photos.json` (fichero, autor, enlace y texto alternativo) y `CREDITS.md`.
- 3 tests nuevos en `tests/test_api.py`.

**Por qué así:**

- **Gráficos de "esta semana" y no de tendencias en el tiempo.** Solo hay dos semanas de datos, y la primera tiene 23 artículos porque la recogida empezó un jueves. Una línea de tendencia con dos puntos, uno de ellos incompleto, diría que todo "sube un 700 %". Sería un gráfico bonito y falso. Cuando haya 3 o 4 semanas completas, el siguiente paso es añadir "frente a la semana pasada" a cada ranking. Si la semana elegida tiene menos de 50 artículos, la página lo avisa.
- **Contar artículos, no menciones:** `count(distinct article_id)`. Si un artículo dice "black" tres veces, cuenta una. Es la misma regla que en el agente y en el boletín, y un test lo comprueba.
- **Empates:** se muestra el top 10 más los empatados con el último puesto, con un máximo de 15 filas para que un empate de 20 marcas no desborde el gráfico. El pie lo dice: "Top 14 of 299 brands; ties share a place". Así nunca se esconde en silencio una marca que tiene los mismos artículos que otra que sí aparece.
- **Reglas de visualización aplicadas:**
  - Barras horizontales: los nombres de marca son largos y así se leen sin girarlos.
  - Todas parten de cero.
  - Un solo color (orquídea) porque es una sola serie: el color no significa nada aquí, la longitud sí.
  - El valor aparece escrito al final de cada barra.
  - En la paleta, el color es el dato, pero siempre va acompañado de su nombre y su número, para que se entienda con daltonismo.
  - Los colores claros (white, off-white, cream) llevan un borde fino para no desaparecer sobre el fondo blanco.
  - Cada gráfico tiene un pie que explica qué se cuenta y sobre qué total.
- **Accesibilidad:** cada barra es un botón con `aria-label` ("Nike: 10 articles (6% of the week)"), se puede recorrer con el teclado y el tooltip también aparece al enfocarla.
- **Sin librerías de gráficos:** son `div` con ancho proporcional. Para barras y franjas basta, no añade dependencias y cada píxel se controla con el CSS del resto de la página.

**Las fotos, y por qué no de Pinterest:**

- Las fotos de Pinterest (y las de los propios artículos) tienen derechos de sus autores o de los medios. Publicarlas en una web y en un repositorio público sería usarlas sin permiso. Para una empresa de moda los derechos de imagen son un tema serio.
- Usé **Unsplash con el filtro de licencia libre**. Comprobé en la página de cada foto que pone "Free to use under the Unsplash License" y que no es Unsplash+ (de pago).
- Descarté candidatas en las que se veía el logo de una marca (un bolso de Prada, otro de Jacquemus), porque la portada no debe parecer que promociona a nadie.
- Las elegí por paleta: rosa, crema y nude, a juego con la web.
- Están descargadas a 700-900 px de ancho, unos 500 KB en total, para que la página cargue rápido.
- Los créditos aparecen al pie de la portada y en `img/CREDITS.md`, con el aviso "Mood images only, not from the articles", para que nadie piense que son fotos de las noticias.

**Revisión visual:**

- Hice capturas con Edge en modo headless, en escritorio y en móvil.
- En móvil, Edge headless no deja ventanas de menos de unos 500 px, así que la captura salía cortada. La repetí metiendo la página en un `iframe` de 390 px y se vio que la maquetación sí cabe. Lo único que fallaba eran las pestañas, que se partían en dos líneas ("This / week"); ahora van en una línea y se desplazan de lado si no caben.

**Cómo probarlo:**

```powershell
python -m pytest -q      # 82 tests
python -m app            # si ya tenías el servidor abierto, ciérralo con Ctrl+C y vuelve a abrirlo
```

Abre http://127.0.0.1:8000. Pasa el ratón por los colores y las barras, haz clic en "Nike" o en "black" y cambia de semana.

**Conceptos:**

- **Honestidad en visualización:** un gráfico puede mentir sin que haya un solo dato falso, por ejemplo mostrando una tendencia con dos puntos o cortando un eje. Las decisiones de forma también forman parte del análisis.
- **Licencias de imágenes:** que una foto esté en internet no da permiso para usarla. Unsplash y Pexels tienen licencias que permiten el uso; Pinterest no da ese permiso.
- **Texto alternativo (`alt`):** la descripción de una imagen para lectores de pantalla.

**Rediseño: de "app generada" a revista impresa.** Tras ver la primera versión, la usuaria dijo que la web "lucía muy AI generated", y tenía razón. Tenía los tics típicos de las interfaces generadas: degradado de rosa a lila en la cabecera, tarjetas flotantes con esquinas redondeadas y sombra, botones en forma de píldora y con degradado, e iconos decorativos (✦ ▦ ⌕). El nuevo diseño imita una revista de moda impresa:

- **Papel y tinta:** fondo crema (`#f5efe4`), texto casi negro cálido, y el rosa y el morado solo como acentos de tinta. Sin degradados.
- **Cabecera de portada:** línea de edición ("Vol. I · No. 50 · December 2026", donde el número es la semana ISO), el título grande en Fraunces con *Brief* en cursiva rosa, un subtítulo en cursiva y la navegación entre una línea simple y una doble.
- **Secciones separadas por filetes** (líneas finas) en vez de tarjetas, y numeradas como en una revista: 01, 02…
- **Botones rectangulares** con texto en versalitas. Los ejemplos de preguntas son texto en cursiva subrayado, no píldoras.
- **Los pasos del agente** llevan etiquetas de texto ("Search", "Data") en vez de iconos.
- **El boletín** se compone como un artículo, con ancho de columna limitado para que las líneas sean cómodas de leer.

**Imágenes, segunda versión.** Las fotos de stock de la primera versión no gustaron. A la usuaria le gusta el estilo "fashion aesthetic" de Pinterest, pero esas imágenes no se pueden usar: que una foto sea pública no da permiso para publicarla, y citar al autor no sustituye a la licencia. Se buscaron imágenes con ese espíritu y con licencia libre:

- **Seis bocetos originales de Marie-Louise Carven (1949-1952)** del Palais Galliera, el museo de la moda de París, publicados por Europeana con licencia de dominio público (CC0).
- **Una foto de 1973 de Documerica** (proyecto fotográfico de la agencia medioambiental de EE. UU.): gente con abrigos de los 70 bajando del ferry de Staten Island.
- **Una ilustración a tinta de Tatiana Zhukova** (Unsplash).

Se muestran como **recortes pegados en un moodboard**: con marco de papel, ligeramente girados, con una tira de cinta adhesiva y un pie escrito ("Magnolia, 1949"). Se recolocan al pasar el ratón. Créditos y licencias en `app/static/img/CREDITS.md` y al pie de la página.

Se descartaron fotos en las que se leía una marca (Vogue, Prada, Jacquemus, el logo del fondo de una pasarela).

### Paso 4: evaluación del etiquetado (1/2: la hoja)

**Qué:** comparar las etiquetas del modelo con las de una persona en 30 artículos. Esas etiquetas humanas son el *gold standard*. Se evalúan `is_fashion`, `news_type` y `brands`.

**Decisiones:**

- **Solo tres campos.** `is_fashion` decide qué entra en el boletín y en los gráficos, `news_type` decide la sección, y `brands` alimenta los rankings, el agente y el boletín. Colores, materiales y región aparecen poco y alargarían el etiquetado.
- **A ciegas.** La hoja tiene el título y el texto original del medio, nunca las etiquetas ni el resumen del modelo. Si quien etiqueta ve la respuesta del modelo, tiende a darle la razón (*sesgo de anclaje*) y la evaluación sale inflada.
- **Muestra aleatoria estratificada por medio:** cada medio aporta su parte proporcional de los 30 (18 FashionUnited, 6 Hypebeast, 3 WWD, 3 Highsnobiety).
  - El reparto usa el *método del mayor resto*: primero la parte entera de cada uno, y los que sobran para los decimales más altos.
  - **Semilla fija:** siempre salen los mismos 30 artículos.
  - **No se elige según lo que dijo el modelo.** Por ejemplo, "5 de cada tipo de noticia" mediría sobre una muestra que el propio modelo ha elegido.
- **La misma información que el modelo:** se etiqueta solo con el título y el resumen del RSS, sin abrir el artículo. El modelo etiquetó con eso mismo (`tagging/tag_articles.py`), así que leer el artículo completo daría ventaja a la persona y no mediría al modelo. Surgió porque FashionUnited pide suscripción para leer los artículos. Cuando el texto no basta, se anota `texto insuficiente` y luego se ve si esos casos explican desacuerdos.
- **Hueco encontrado al etiquetar: ¿los grupos (LVMH, Kering) son marcas?** La definición de `brands` en el esquema habla de "brands, labels, designers' houses or retailers" y no menciona los grupos. El modelo los incluye (LVMH y Kering salen en el ranking), pero por intuición, no por regla. Se decide que **sí cuentan**: para seguir la cobertura de la moda, una compra de Kering es una noticia sobre Kering. La guía lo dice explícitamente. **Mejora pendiente:** añadirlo a la descripción del campo en `tagging/schema.py` (versión 3 del esquema), para que la regla no dependa de la intuición del modelo. Es lo que debe hacer una evaluación: sacar a la luz ambigüedades de la especificación, no solo errores del modelo.
- **La misma vara de medir:** `evals/labelling_guide.md` repite en español las definiciones que el modelo tiene en `tagging/schema.py`.
- **La hoja no se sube a GitHub** (`evals/labels/` está en `.gitignore`), porque contiene texto de los medios. Al repo solo irán las etiquetas.
- **CSV con `;` y BOM:** así el Excel en español lo abre directamente en columnas y con los acentos bien.
- **El script se niega a sobrescribir la hoja si ya existe,** para que una segunda ejecución no borre una hora de trabajo a mano.
- **Descartado:** comparar con un clasificador *zero-shot* de Hugging Face. Exige instalar PyTorch (unos 2 GB) para un resultado secundario. Queda como idea futura.

**Ficheros:**

- `evals/tagging_sample.py`
- `evals/labelling_guide.md`
- `tests/test_tagging_sample.py` (3 tests)

**Cómo probarlo:**

```powershell
python -m evals.tagging_sample   # crea evals/labels/to_label.csv; la segunda vez se niega a sobrescribirlo
python -m pytest -q              # 85 tests
```

**Conceptos:**

- **Gold standard:** etiquetas de referencia hechas por personas, contra las que se mide un modelo.
- **Muestreo estratificado:** muestrear dentro de cada grupo, para que la muestra tenga las mismas proporciones que la población.
- **Sesgo de anclaje:** la primera cifra o respuesta que ves condiciona tu juicio.

### Paso 4: evaluación del etiquetado (2/2: la comparación)

**Qué:** `evals/tagging_eval.py` compara las 30 etiquetas hechas a mano con las del modelo. Guarda las etiquetas (sin el texto de los medios) en `evals/tagging_gold.csv`, que sí va al repo. Imprime y guarda un JSON en `evals/results/tagging_<fecha>.json` con las métricas y la lista de desacuerdos.

**Decisiones:**

- **`is_fashion` se mide sobre los 30 artículos.** `news_type` y `brands`, solo sobre los que la persona marcó como moda, que es lo que usa el boletín. En una noticia de LEGO no se etiquetaron marcas, así que contarlas castigaría al modelo injustamente.
- **Intervalo de Wilson al 95%.** Con 30 casos, "30/30" no significa 100%: significa "probablemente más del 89%". Wilson funciona bien con muestras pequeñas y no se sale de [0, 1], a diferencia de la fórmula de p ± 1,96·error típico.
- **Referencia de la clase mayoritaria:** el acierto que tendría alguien que siempre responde la etiqueta más frecuente. Un 86% solo impresiona si esa referencia está muy por debajo (aquí, entre el 27% y el 36%).
- **Marcas con precisión y recall micro:** se juntan todos los pares (artículo, marca) y se cuentan los aciertos. La precisión dice cuántas de las marcas del modelo son correctas; el recall, cuántas de las humanas encuentra.
- **Normalización de nombres antes de comparar:** minúsculas, sin puntos ni símbolos, `&` = "and", y sin "Group" al final. Así "J.Crew" = "JCrew", "66°North" = "66north" y "Tendam Group" = "Tendam". "adidas Originals" frente a "adidas" se deja como desacuerdo, porque es una sub-línea y no la misma etiqueta.
- **El script no adivina:** si a una noticia de moda le falta `news_type` o hay un valor desconocido, se para y dice en qué fila.

**Resultados, en dos pasadas:**

| | Primera pasada | Tras revisar |
| --- | --- | --- |
| `is_fashion` (30) | 30/30 = 100% (IC 89–100%) | 30/30 = 100% (IC 89–100%) |
| `news_type` (22 de moda) | 19/22 = 86% (IC 67–95%) | 22/22 = 100% (IC 85–100%) |
| `brands`: precisión / recall / F1 | 73% / 91% / 81% | 86% / 95% / 90% |
| Referencia `news_type` | "siempre collaboration" 27% | "siempre business" 36% |

**La revisión, y por qué se informan las dos pasadas.** Se revisaron los 9 desacuerdos de la primera pasada con la guía en la mano:

- **Errores humanos, que se corrigieron en la hoja:**
  - Las marcas del diseñador Alexander van Slobbe (Orson plus Bodil, So, Hacked By_) y las tiendas Macy's y Bloomingdale's se habían pasado por alto.
  - Stitch Fix ("Q1 revenue falls") es `business`, porque son resultados.
  - Snipes ("to Open South Bronx Flagship") es `business`, porque es una apertura de tienda.
  - Polonia (precios de ropa y calzado) se decidió `business`.
- **Errores del modelo** (siguen en la segunda pasada):
  - Mete como marcas a un fondo (Sycamore Partners), a una empresa que no es de moda (Upbound Group), a un inversor (2PointZero), a un museo (The Hip Hop Museum) y a una persona (Jasper Morrison).
  - No detecta Giuseppe Buccinnà.
  - Su punto débil es la **precisión en marcas**: confunde "empresa nombrada" con "marca de moda".

Revisar solo los desacuerdos sesga el resultado a favor del modelo: las coincidencias no se revisan y también podrían ser errores compartidos. Por eso se publican las dos cifras: la primera pasada es el límite inferior honesto y la segunda, la medición tras adjudicar.

**Mejoras pendientes (esquema v3):**

- En la descripción de `brands` en `tagging/schema.py`: incluir los grupos y excluir fondos, bancos, inversores, instituciones y personas.
- Después, volver a etiquetar y repetir esta evaluación.

**Ficheros:**

- `evals/tagging_eval.py`
- `evals/tagging_gold.csv`
- `evals/results/tagging_20261213T193555Z.json` (primera pasada)
- `evals/results/tagging_20261213T193922Z.json` (tras revisar)
- `tests/test_tagging_eval.py` (6 tests)

**Cómo probarlo:**

```powershell
python -m evals.tagging_eval   # sin la hoja local, lee evals/tagging_gold.csv
python -m pytest -q
```

**Conceptos:**

- **Intervalo de Wilson:** intervalo de confianza para una proporción, fiable con muestras pequeñas y con proporciones cercanas a 0 o a 1.
- **Precisión y recall:** la precisión mide cuánto de lo que dice el modelo es correcto; el recall, cuánto de lo correcto encuentra.
- **Adjudicación:** revisar los desacuerdos para decidir quién tenía razón. Mejora las etiquetas, pero si solo se revisan los desacuerdos, favorece al modelo.

### Paso 5: README con diagrama de arquitectura

**Qué:** `README.md` en la raíz, en inglés como el código y el PLAN. Es lo primero que ve quien abre el repositorio en GitHub.

**Decisiones:**

- **El diagrama en Mermaid, no en imagen.** GitHub dibuja los bloques `mermaid` directamente. Es texto: se versiona con git, los cambios se ven en el diff y no se queda desfasado como una imagen exportada.
- **El diagrama sigue el recorrido de los datos:** feeds → ingesta → tagging → dbt → DuckDB → agente, boletín y API → página. Las llamadas al LLM van con línea discontinua, y todas acaban en `ops.runs`: se ve de un vistazo qué cuesta dinero y dónde queda registrado.
- **Orden pensado para alguien con dos minutos:** qué es, el diagrama, una tabla por etapa, los resultados con cifras, las decisiones de diseño, cómo ejecutarlo y las limitaciones. Los detalles están en el PLAN y en esta bitácora, a los que el README enlaza.
- **Cifras con su contexto:** la evaluación del etiquetado aparece con las dos pasadas, el intervalo y la referencia de la clase mayoritaria, igual que en el Paso 4. El punto débil (la precisión en marcas) se dice en el README, no se esconde.
- **Limitaciones explícitas:** solo resúmenes del RSS, dos semanas de datos, DuckDB con un solo escritor. También qué cambiaría en un despliegue compartido: Postgres o un warehouse, un orquestador y autenticación.

**Cómo probarlo:** en VS Code, abre `README.md` y pulsa `Ctrl+Shift+V` (vista previa). El diagrama Mermaid puede necesitar la extensión "Markdown Preview Mermaid Support". En GitHub se ve sin hacer nada, después del push.

---

## Hito 7: de proyecto a producto

El objetivo es que el sistema funcione solo, aguante fallos de red y mejore lo que midió la evaluación. Hay tres fases:

- **A.** Datos al día.
- **B.** Que "Ask" no se cuelgue.
- **C.** Las mejoras pendientes: esquema v3 de marcas, tope de gasto, agrupar noticias en historias.

### El problema que lo dispara: ocho días sin datos

El 20 de diciembre la web seguía enseñando la semana del 7. Desde el 12 nadie había ejecutado el pipeline, porque todo se lanzaba a mano. Al mirar qué conservaban los feeds ese día:

| Feed | Artículos | Llega hasta |
| --- | --- | --- |
| FashionUnited | 100 | 14 dic (6 días) |
| WWD | 10 | ~1 día |
| Hypebeast | 20 | ~15 horas |
| Highsnobiety | 10 | ~1 día |

Se recuperó casi toda la semana del 14 de FashionUnited (140 artículos en total, etiquetados por $0.027). Lo que WWD, Hypebeast y Highsnobiety publicaron entre el 12 y el 19 **se perdió**: un feed RSS es una ventana que se mueve, no un archivo. Es la confirmación práctica de la lección del hito 1, y la razón de automatizar.

**¿Cada cuánto hay que refrescar?**

| Qué | Cada cuánto | Por qué |
| --- | --- | --- |
| Ingesta + etiquetado + dbt | Cada 4 horas | El feed más corto guarda unas 15-24 horas. Cada 4 horas deja margen aunque falle una ejecución |
| Boletín | Una vez por semana cerrada | Resume de lunes a domingo, así que se escribe el lunes, cuando la semana ha terminado |
| Web | Por defecto, la última semana completa | La semana en curso está a medias (fase A, paso 3) |

### Paso 1: un solo comando, `python -m ops.refresh`

**Qué:**

- `ops/refresh.py` encadena ingesta → etiquetado → `dbt build` y, si toca, el boletín.
- `tests/test_refresh.py` tiene 4 tests.

**Decisiones:**

- **Cada paso es el mismo comando que se escribe a mano, en su propio proceso** (`subprocess`). Se comporta igual que en la terminal, cada paso registra su propia fila en `ops.runs` y dbt, que es un programa aparte, no necesita trato especial. El refresco se registra también, como `refresh`, con el resultado de cada paso.
- **Coste 0 en la fila `refresh`.** El etiquetado y el boletín ya registran su coste. Sumarlo también aquí lo contaría dos veces.
- **Si un paso falla, se paran los siguientes.** Un boletín sobre tablas viejas no merece pagarse.
- **Sin reintentos.** Todos los pasos son idempotentes: la siguiente ejecución programada recupera lo que faltó. Es la ventaja de haber diseñado así la ingesta y el etiquetado desde el principio.
- **El boletín se escribe "cuando falta", no "los lunes".** Es para la última semana completa (lunes a domingo), si tiene artículos de moda y si `briefs/<semana>.md` no existe. Si el portátil estaba apagado el lunes, se escribe el martes. Y no se repite, porque el fichero ya existe.
- **Un tiempo máximo de 30 minutos por paso.** Un paso colgado no puede bloquear las siguientes ejecuciones.
- **Log en `logs/refresh.log`.** Una tarea programada no tiene consola; el fichero es la única forma de ver qué pasó. `logs/` ya estaba en `.gitignore`.
- **Código de salida 1 si falla algo.** El Programador de tareas de Windows lo muestra como ejecución fallida.

**Cómo probarlo:**

```powershell
python -m ops.refresh      # unos 15 s si no hay nada nuevo
Get-Content logs\refresh.log -Tail 20
python -m ops.runs         # aparece una fila "refresh"
python -m pytest -q        # 95 tests
```

**Conceptos:**

- **Orquestación:** decidir el orden de los pasos, qué pasa si uno falla y cuándo se ejecuta cada uno. Aquí lo hace un script; en producción, una herramienta como Airflow, Dagster o Prefect.
- **Idempotencia como estrategia de recuperación:** si repetir un paso no hace daño, recuperarse de un fallo es tan simple como volver a ejecutarlo.

### Paso 2: programarlo cada 6 horas (solución provisional)

**Qué:** `scripts/schedule_refresh.ps1` crea en el Programador de tareas de Windows la tarea "Fashion Brief refresh", que lanza `python -m ops.refresh` a las 02:00, 08:00, 14:00 y 20:00. Con `-Remove`, la borra.

**Decisiones:**

- **Cada 6 horas, no cada 4.** Al principio se propuso cada 4, y la pregunta fue si eso no gastaría mucho. No, porque **la frecuencia no cambia el coste**:
  - la ingesta y dbt son gratis;
  - cada artículo se etiqueta una sola vez, cuando aparece por primera vez;
  - 50 artículos al día cuestan lo mismo en 6 tandas que en una, unos $0.01 al día.

  Lo que limita es lo contrario, no perder artículos. El feed más corto (Hypebeast) guarda unas 15 horas. Cada 6 horas, aunque falle una ejecución (12 horas), no se pierde nada; cada 12, sí.
- **Recuperar las ejecuciones perdidas** (`-StartWhenAvailable`): si el portátil estaba suspendido a la hora prevista, se ejecuta en cuanto se pueda.
- **Nunca dos a la vez** (`-MultipleInstances IgnoreNew`). DuckDB solo admite un proceso escribiendo.
- **Solo con la sesión iniciada** (`-LogonType Interactive`). No se guarda la contraseña de Windows, que es lo prudente en un portátil de empresa. La contrapartida: con la sesión cerrada o el portátil apagado, no se ejecuta.
- **Sin ventanas:** `pythonw.exe` no abre consola, y cada paso se lanza con `CREATE_NO_WINDOW`. Sin esto, cada 6 horas aparecerían ventanas negras.
- **El script está en el repo:** la tarea se puede volver a crear igual en otro ordenador, y se ve qué hace sin abrir el Programador de tareas.
- **Es provisional.** Con el portátil apagado seguirá habiendo huecos. La solución de verdad es un servidor pequeño siempre encendido (un VPS de 4-6 € al mes) con el mismo `ops.refresh` lanzado por `cron`. El script no cambia, solo quién lo lanza.

**Comprobado:** lanzada a mano con `Start-ScheduledTask`, resultado 0 y el log completo en `logs/refresh.log`.

**Cómo probarlo:**

```powershell
Get-ScheduledTaskInfo -TaskName "Fashion Brief refresh"   # LastTaskResult 0 = bien; NextRunTime
Start-ScheduledTask -TaskName "Fashion Brief refresh"     # lanzarla ahora
Get-Content logs\refresh.log -Tail 20
```

**Conceptos:**

- **Programador de tareas de Windows:** el equivalente de `cron` en Linux.
- **Código de salida:** 0 significa "bien" y cualquier otro número, "error". El Programador de tareas lo muestra en `LastTaskResult`.

### Paso 3: la web sabe qué semana es y cómo de frescos son los datos

**Qué:**

- **API.** `/api/trends` marca cada semana como completa o no (`complete`) y elige por sí misma la semana por defecto. `/api/health` devuelve `hours_since_ingest`.
- **Página.**
  - La semana en curso sale como "in progress" en el selector y como "so far" en la cabecera, con un aviso: "the counts cover Monday to today".
  - La cabecera dice "updated 3 h ago". Si pasan más de 24 horas, se pone en rojo: "is the scheduled refresh running?".
- 3 tests nuevos (97 en total).

**Decisiones:**

- **Qué semana se abre por defecto:** la más reciente que esté completa o que, aun en curso, tenga al menos 50 artículos de moda.
  - El lunes la semana nueva tiene un puñado de artículos, así que la página abre en la anterior.
  - Hacia el miércoles ya tiene bastantes y pasa a ser la de por defecto.
  - Cambia lo que se propuso al principio del hito ("siempre la última completa"). El domingo 20 eso habría vuelto a enseñar la semana del 7, que era justo la queja. Una semana en curso con 129 artículos sí dice algo, siempre que se avise de que está a medias.
- **El umbral de 50 es el mismo que ya avisaba de "semana con pocos artículos".** Un solo criterio de "suficiente" en toda la página.
- **"Completa" la calcula la API, no la página,** con una función `today()` que los tests pueden sustituir. Así se prueban un lunes y un jueves sin esperar a que lo sean.
- **La antigüedad de los datos también la calcula la API** (`now()` en DuckDB). El reloj del navegador puede estar mal. Y la API es el contrato: otro cliente, como un bot de Slack, puede usar el mismo dato para avisar.
- **El aviso rojo sugiere la causa probable.** "Updated 3 days ago" solo informa; "is the scheduled refresh running?" dice qué revisar.

**Problema encontrado al mirar la captura:** con los datos nuevos, Beige, Khaki, Olive y Plum salían con un gris de relleno. La tabla de colores era una lista fija, y el modelo nombra los colores libremente ("tomato red", "earth brown", "soft pink": 65 nombres distintos). Ahora:

- la tabla tiene los colores de moda más comunes;
- si un nombre no está, se usa el color básico que contenga, empezando por la última palabra ("tomato red" → rojo, "blue-green" → verde);
- si ni así, la muestra sale **rayada**, para que nunca pase por un gris de verdad.

Es el mismo principio de los gráficos honestos: un color inventado es un dato falso.

**Cómo probarlo:** reinicia `python -m app` y abre la web.

- Sale la semana del 14, "so far", con el aviso.
- En el selector, la del 14 pone "in progress" y la del 7 no.
- Arriba pone "updated … ago" en gris.

**Conceptos:**

- **Frescura de los datos (*data freshness*):** cuánto hace que llegó el último dato. Es lo primero que debe ver quien usa un dashboard, porque unos datos viejos con buena pinta engañan.
- **Inyectar el reloj:** no llamar a `date.today()` en medio del código, sino a una función que los tests pueden sustituir. Es la forma estándar de probar código que depende de la fecha.

**Problemas encontrados al probarlo la usuaria:**

0. **El verdadero intermediario: el túnel de VS Code.** La usuaria abría la app con `Ctrl+clic` en la pestaña **Ports** de VS Code. En VS Code local eso crea un *dev tunnel* (`code-tunnel.exe`) que pasa por los servidores de Microsoft, en vez de ir a `http://127.0.0.1:8000`. Esto explica a la vez tres cosas:
   - **las IPs públicas con `:0` del log.** Eran su propia IP vista desde internet, reenviada en `X-Forwarded-For`, y por eso cambió al pasar de la oficina a casa;
   - **las respuestas en streaming de "Ask" que se colgaban** al cruzar internet;
   - **la página vieja.** Es otro origen, con su propia caché.

   El primer diagnóstico culpaba a FortiClient, que estaba instalado. Era una buena sospecha, pero equivocada: lo que lo resolvió fue comparar los dos caminos (por `127.0.0.1` todo iba bien, por Ports no). Además, mientras el puerto esté reenviado, **la app es accesible desde internet**, y `APP_API_KEY` está vacío. **Regla:** abrir siempre con `http://127.0.0.1:8000` y quitar el reenvío en Ports.
1. **Su navegador seguía usando el `app.js` viejo.** La semana del 14 sí salía (la elige la API), pero nada de lo que hace la página: ni "in progress", ni "updated … ago", ni los colores nuevos.
   - **Causa:** el servidor no enviaba la cabecera `Cache-Control`, y sin ella el navegador decide por su cuenta cuánto tiempo guardar un fichero.
   - **Arreglo:** un *middleware* añade `Cache-Control: no-cache` a la página y a sus ficheros. Significa "pregunta siempre antes de usar tu copia". Si el fichero no ha cambiado, el servidor contesta un 304 vacío gracias al `ETag`, así que no cuesta casi nada.
   - Las respuestas de `/api/` no se tocan.
   - Hay que recargar una vez con `Ctrl+F5`, porque la copia vieja no llevaba esa cabecera.
2. **El boletín seguía siendo el del 7, y era correcto:** el de la semana del 14 no puede existir hasta que la semana acabe. Pero parecía una página sin actualizar. Ahora la pestaña lo explica: "The brief for the week of 14 Dec will be written when the week ends, on Monday 21 Dec".
3. **El botón "Write this week's brief" habría escrito el boletín de una semana a medias.** Además, como el refresco programado solo escribe el boletín si falta el fichero, nunca se habría escrito el de la semana completa.
   - **Arreglo:** el botón pasa a ser "Write last week's brief". La API escribe por defecto el de la última semana completa y rechaza con un 422 una semana que no ha terminado, antes de llamar al LLM.
   - El comando `python -m brief.weekly --week` sigue permitiéndolo, para pruebas a mano.
4. **Detalle de zona horaria:** para escribir "Monday 21 Dec" no vale `toISOString().slice(0, 10)`. En España, la medianoche del lunes 21 es todavía el domingo 20 a las 23:00 en UTC, y saldría "20 Dec".

**Conceptos:**

- **Caché HTTP:** `no-cache` no significa "no guardar", sino "guardar, pero comprobar antes de usarlo". `no-store` es "no guardar nunca". El `ETag` es la huella del fichero con la que el servidor responde "no ha cambiado" (304).

**Colores (22 dic):** al cargar 74 noticias nuevas aparecieron 9 colores que la página no conocía: taupe, ecru, vermilion, coffee, "new slate", "dark obsidian"… Se añadieron, junto con unos 20 colores habituales en moda (mint, coral, mustard, terracotta…), para que cada semana nueva no traiga muestras rayadas. Para comprobarlo hay un script que aplica la misma lógica que `colourHex` a todos los colores del almacén: 76 de 76 tienen color. **Límite conocido:** la lista es manual. A largo plazo, lo robusto sería que el LLM devuelva también un color básico normalizado al etiquetar (en el esquema v3).

**El refresco falló el 21 y el 22, y no escribió el boletín:** la tarea se lanzaba nada más despertar el portátil, antes de que se conectara la Wi-Fi. No se pudo resolver ningún nombre (ni las 4 webs de noticias ni DeepSeek). Además, la descarga decía "ok" aunque hubieran fallado las 4 fuentes. Se recuperó lanzando el refresco a mano: 74 noticias y el boletín de la semana del 14.

**Arreglo (tres capas, de fuera a dentro):**

| Capa | Qué hace | Dónde |
| --- | --- | --- |
| **Windows** | La tarea tiene `-RunOnlyIfNetworkAvailable`: si no hay red, Windows no la lanza | `scripts/schedule_refresh.ps1` (vuelta a registrar) |
| **Refresco** | Antes del primer paso espera a poder resolver `api.deepseek.com`, como máximo 3 minutos, comprobando cada 10 s. Si no llega la red, termina como fallo sin ejecutar nada, y la siguiente ejecución lo recupera | `ops/refresh.py` (`wait_for_network`) |
| **Descarga** | Si fallan **todas** las fuentes, termina con error ("is there a network connection?"). Si falla solo una, se sigue con las demás, como antes | `ingest/pipeline.py` (`all_feeds_failed`) |

**¿Por qué tres capas, si la primera debería bastar?** Windows considera que "hay red" en cuanto hay un adaptador conectado, aunque el DNS todavía no funcione (o la Wi-Fi esté en el portal de un hotel). La segunda capa comprueba lo que de verdad necesitamos: resolver un nombre. La tercera evita que un fallo total vuelva a pasar desapercibido como "ok".

**Concepto: fallar ruidosamente.** Un proceso automático que se equivoca en silencio es peor que uno que falla: el fallo se ve en el log y en el programador de tareas, y el silencio solo se descubre cuando faltan datos.

**Tests:** 6 nuevos (108 en total): la espera termina en cuanto vuelve la red, se rinde al llegar al límite, y la descarga solo falla si no responde ninguna fuente. **Comprobado:** se volvió a registrar la tarea y se lanzó desde el programador; resultado 0.

### Fase B: que "Ask" funcione también a través de un túnel

**El contexto:** la usuaria quiere seguir usando el reenvío de puertos de VS Code (un *dev tunnel*) para abrir la app desde otros dispositivos. La visibilidad es **Private**: solo entra quien inicia sesión con su cuenta. Así que el objetivo no es evitar el túnel, sino que la app funcione bien a través de él. Es el caso real de cualquier integración: entre el cliente y el servidor casi siempre hay algo (un proxy, un balanceador, un CDN).

**Qué y por qué:**

| Cambio | Dónde | Por qué |
| --- | --- | --- |
| **Tiempo máximo por consulta SQL** (20 s): un `threading.Timer` llama a `con.interrupt()` | `agent/warehouse.py` | Una consulta carísima del modelo, como un producto cartesiano enorme, retenía `DB_LOCK` y congelaba toda la API. Ahora se corta, y el agente recibe un texto que le dice cómo abaratarla. Era la limitación conocida del hito 4 |
| **Latido:** el agente corre en un hilo; si pasan 10 s sin eventos, se envía `: ping` | `app/api.py` (`with_heartbeat`) | Entre dos pasos el modelo puede pensar 10-20 s en silencio, y un túnel o proxy puede dar por muerta una conexión callada. Las líneas que empiezan por `:` son comentarios del estándar SSE: el cliente las ignora |
| **`: connected` nada más empezar** | `app/api.py` | Algunos intermediarios no pasan nada hasta recibir los primeros bytes. Así la conexión arranca de inmediato |
| **`Cache-Control: no-transform` y `X-Accel-Buffering: no`** | `app/api.py` | Piden a los intermediarios que no compriman ni retengan la respuesta hasta el final. Comprimir o almacenar un stream rompe el "en directo" |
| **Vigilancia del silencio en la página:** 45 s sin recibir nada (ni latidos) → cortar | `app.js` | Con un latido cada 10 s, 45 s de silencio significan que la conexión está rota, no que el modelo piense |
| **Plan B sin streaming:** si el stream se rompe antes de la respuesta, se repite la pregunta en `POST /api/ask` | `app.js` | Una respuesta normal, de una pieza, pasa mejor por cualquier intermediario. Se pierden los pasos en directo, pero llega la respuesta. Se avisa de ello en pantalla |
| **No repetir si el servidor dijo que no** (4xx: falta la clave, pregunta inválida) | `app.js` | Repetir no cambiaría nada y gastaría una llamada |
| **Errores legibles:** el motivo se lee como texto aunque el cuerpo venga vacío o no sea JSON | `app.js` | Antes, un 502 vacío de un intermediario daba "Unexpected end of JSON input". Ahora: "Server error (502)", "It took too long…" o "Could not reach the server…" |
| **`max_tokens=4000`** en cada respuesta del agente | `agent/graph.py` | Era el límite de gasto que faltaba. Listar 33 colaboraciones con enlaces usó unos 2.100 tokens, así que hay margen |

**El coste del plan B:** si el stream se rompe después de que el servidor haya empezado, la primera ejecución sigue en el servidor hasta acabar, y el plan B lanza otra. En el peor caso se paga dos veces una pregunta (unos 0,1-1 céntimo). Es aceptable a cambio de recibir la respuesta. Las dos quedan en `ops.runs`.

**Seguridad con el túnel:** con el puerto reenviado, la app es accesible desde internet para quien tenga acceso al túnel. Se recomienda poner `APP_API_KEY` en `.env` como segunda barrera: la página pide la clave una vez y la recuerda en cada navegador. La clave la genera y la guarda la usuaria; no pasa por el código ni por el repo.

**Tests:** 4 nuevos (102 en total):

- una consulta de 10.000 millones de filas se corta a los 0,5 s y las rápidas no se ven afectadas;
- el stream envía `: connected`, latidos mientras el agente está callado y las cabeceras nuevas;
- un error dentro del agente llega al servidor y no se pierde en el hilo.

**Comprobado con el agente real:** el stream llega con `: connected` y los pasos (8 s); el plan B responde en 3 s.

**Cómo probarlo:**

1. Reinicia el servidor.
2. Abre la app por la dirección del túnel y pulsa `Ctrl+F5` una vez.
3. Haz varias preguntas seguidas.
4. En la pestaña Network del navegador (`F12`), la petición `stream` debe mostrar los eventos llegando.

**Conceptos:**

- **Heartbeat (latido):** un mensaje vacío periódico que solo demuestra que la conexión sigue viva.
- **Degradación elegante (*graceful degradation*):** si la versión buena (en directo) falla, se ofrece una más simple (de una pieza) en vez de un error.
- **4xx frente a 5xx:** 4xx es "tu petición está mal", y repetirla no sirve; 5xx o un corte es "algo falló por el camino", y repetirla puede funcionar.

### Nueva identidad: The AItelier, rosa rojizo y gráficas en pestañas

**Por qué:** existe una cuenta de Instagram y Substack, *The Data Fashion Brief*, de otra analista de datos. Tiene un nombre casi igual y una estética muy parecida (tipografía serif y rosa). Fue casualidad, pero había que cambiar de identidad para que no pareciera una copia.

**Cómo se eligió el nombre:**

- Se buscó cada candidato en la web antes de proponerlo, para no repetir el problema. Se descartaron los ya ocupados (*Haute Data*, *Sample Size*, *The Couture Code*…) y los que se parecían a marcas conocidas (*Couture Circuit*, por CuteCircuit).
- Criterios de la usuaria:
  - aire de periódico o newsletter ("The…"), porque acabará siendo una;
  - que grite moda **y** IA;
  - con personalidad, sin limitarse al forecasting, que el mercado ya cubre.
- **The AItelier:** el *atelier* del diseñador con "AI" dentro de la palabra, y se pronuncia igual. Es un nombre provisional ("por ahora").
- **Riesgo conocido:** existen estudios y apps llamados "Atelier AI". No se llaman igual, pero el terreno está concurrido. Hay que comprobar en Instagram que el usuario esté libre antes de abrir cuenta.

**Qué cambió:**

| Cambio | Detalle |
| --- | --- |
| **El nombre, en un solo sitio** | `ops/brand.py` (`APP_NAME` y `APP_NAME_ACCENT`). La API lo da en `/api/health` y la página lo pinta: título, logo y pie. También lo usan el título de la API y el de cada boletín. Para el próximo cambio de nombre se tocan esas dos líneas, el README y la tarea programada |
| **El logo** | "The *AI*telier": la parte resaltada (`APP_NAME_ACCENT`) va en cursiva y en el color de acento, para que se vea el juego de palabras |
| **Color de acento** | Del rosa frambuesa `#b8396f` a un rosa rojizo, `#c8324a`. Contraste de 4,6:1 sobre el papel, suficiente para enlaces (el mínimo es 4,5). Se probaron también fucsia (5,1) y salmón (3,1, demasiado claro para texto) |
| **Fuente** | Se probó Bodoni Moda, pero se mantuvo **Fraunces** |
| **Gráficas** | Las cuatro gráficas de barras (marcas, materiales, prendas y tipo de noticia), antes apiladas, son ahora una sección, "02 · What got covered", con pestañas. Se dibujan todas al cargar, así que cambiar es instantáneo, y la pestaña elegida se mantiene al cambiar de semana. Siguen el patrón accesible de pestañas: `role="tab"`, `aria-selected` y flechas del teclado. Usan la clase `subtab` para no mezclarse con las pestañas principales |
| **Lema** | "Fashion news, read by AI", igual que en el README |
| **Tarea programada** | Renombrada a "The AItelier refresh", con la misma configuración. La vieja se borró |
| **Boletines guardados** | Se cambió solo su primera línea (el título) |

**Tests:** 1 nuevo (109 en total): el nombre de `/api/health` y el título de la API salen de la constante. El test del boletín también usa la constante, en vez del nombre escrito a mano.

## Hito 8 (Fase C): esquema v3 de marcas

### Paso 1: la regla nueva, el reetiquetado y la primera medida

**Los fallos de v2** en la evaluación (30 noticias): 6 falsos positivos y 2 falsos negativos en marcas.

- **Fondos e inversores:** Sycamore Partners, 2PointZero, Upbound Group.
- **Instituciones:** The Hip Hop Museum. En la portada, además, la Fédération de la Haute Couture.
- **Personas:** Jasper Morrison, diseñador industrial.
- **Submarcas en vez de la marca madre:** adidas Originals.

**Decisiones de la usuaria:**

- **Grupos sí** (Kering, LVMH, Tendam).
- **No:** fondos, inversores, instituciones, eventos y personas sin marca de moda propia.
- **Colaboraciones:** una empresa que no es de moda cuenta si firma un producto de moda.
- **Submarcas → marca madre** (adidas Originals → adidas), salvo las que se venden como marca propia (Jordan, Converse).

**Qué se cambió:**

| Cambio | Dónde | Por qué |
| --- | --- | --- |
| Descripción del campo `brands` con las reglas y ejemplos; `SCHEMA_VERSION = 3` | `tagging/schema.py` | La descripción es la instrucción que lee el modelo |
| **Test** de que la versión de Python y la de dbt coinciden | `tests/test_schema.py` | Estaban en dos sitios sin que nada avisara de un desajuste: si se desincronizan, la app enseña etiquetas viejas o ninguna. El test falló en cuanto se subió Python a v3 y dbt seguía en v2, que es justo lo que debe hacer |
| **Tabla de archivo** `tagging.article_tags_archive`: antes de etiquetar con una versión nueva, se copian allí las filas de versiones anteriores, una sola vez | `tagging/tag_articles.py` | La tabla guarda una fila por noticia, así que reetiquetar **sobrescribía** v2 y no se podía comparar. Sirve para cualquier cambio de esquema futuro |
| **Conjunto de validación (holdout)**: 20 noticias nuevas, sin ninguna de las 30 anteriores | `evals/tagging_sample.py --set holdout` | Ver abajo |
| La evaluación admite `--set` y `--schema-version` (lee las etiquetas actuales y las archivadas) | `evals/tagging_eval.py` | Para comparar v2 con v3 sobre las mismas noticias sin tocar la app |
| Reglas nuevas en la guía de etiquetado | `evals/labelling_guide.md` | La persona que etiqueta y el modelo tienen que seguir la misma definición |

**Orden para que la app no se quedara sin datos:**

1. Generar la hoja del holdout **antes** de reetiquetar, para que nadie viera lo que dice v3.
2. Medir v2.
3. Reetiquetar: mientras tanto, dbt seguía en v2.
4. Activar v3 en dbt y reconstruir.

La app no tuvo ningún hueco: lee los marts, que son tablas y solo cambian al ejecutar `dbt build`. Se reetiquetaron 503 noticias en 9 minutos, por **0,096 $**, sin fallos (un reintento por un JSON mal formado).

**Resultados sobre las 30 noticias de siempre:**

| | v2 | v3 |
| --- | --- | --- |
| Marcas: precisión | 86 % (6 falsos positivos) | **100 %** (0) |
| Marcas: cobertura (*recall*) | 95 % | 95 % |
| `news_type` | 22/22 | 20/22 |
| `is_fashion` | 30/30 | 30/30 |

En todo el almacén, v3 tiene 761 menciones de marcas (v2: 938) y 513 marcas distintas (v2: 675). Han desaparecido todas las dudosas de v2: 1686 Partners, Mithaq Capital, RBC Capital Markets, Sycamore Partners, la Fédération, Kunstmuseum Den Haag, The Hip Hop Museum y adidas Originals.

**Cómo leerlo, con honestidad:**

- **La precisión del 100 % es optimista:** las reglas se escribieron mirando los errores de estas mismas 30 noticias. Por eso existe el holdout: 20 noticias que la usuaria etiqueta a ciegas. Esa será la cifra que vale.
- **`news_type` empeora en 2 noticias sin que se tocara su regla.** Es la **variabilidad del modelo**: al volver a preguntar, los casos ambiguos pueden cambiar. Uno de ellos es el de los precios en Polonia, que ya marcaste como dudoso. Con 22 noticias, 2 cambios están dentro del intervalo de confianza (72-98 %). **Lección:** una sola ejecución tiene ruido; para afirmar una mejora pequeña habría que repetir varias veces o usar más noticias.
- **Siguen faltando 2 marcas:**
  - *U.S. Ski & Snowboard*: el colaborador que no es de moda, al que la regla nueva sí incluye; el modelo no aplicó la excepción;
  - *Giuseppe Buccinnà*: un diseñador con marca propia.

### Paso 2: la medida honesta, sobre 20 noticias nuevas

La usuaria etiquetó a ciegas las 20 noticias del holdout. Al revisar los desacuerdos aparecieron fallos en los dos lados, igual que con la primera hoja, y se corrigieron 9 celdas de la hoja con su aprobación:

- dos despistes al copiar ("How" y "Brand", la primera palabra del título, en vez de las marcas);
- marcas nombradas en el texto que faltaban (Ugg, Prada, Monique Lhuillier, Christina Stambolian, Valentino, Fevvers);
- dos nombres escritos de otra forma (Air Jordan → Jordan, MoMA → MoMA Design Store);
- dos `news_type`: la subasta del vestido de Diana es `sale`, y la estrategia de los minoristas para el Ramadán es `business`.

| Holdout, 20 noticias | v2 | v3 |
| --- | --- | --- |
| Marcas: precisión, hoja original | 42 % (19 falsos positivos) | 48 % (15) |
| Marcas: precisión, hoja corregida | 79 % (7) | **90 %** (3) |
| Marcas: cobertura, hoja corregida | 96 % | 96 % |
| `news_type`, hoja corregida | 17/19 | 18/19 |
| `is_fashion` | 20/20 | 20/20 |

**Lo que se puede afirmar:** v3 quita cuatro falsos positivos (Moncler Grenoble, PETA, Sqim y Sotheby's) sin perder ninguna marca. La mejora sale con la hoja original y con la corregida.

**Lo que no se puede afirmar:**

- **Que la precisión sea exactamente el 90 %.** Son 26 aciertos de 29 marcas. El intervalo del 95 % va aproximadamente del 74 al 96 %, y el de v2 del 62 al 89 %: se solapan.
- **Que la hoja corregida sea del todo imparcial.** Las correcciones se hicieron después de ver las respuestas del modelo y mirando solo los desacuerdos, así que favorecen al modelo. Lo que se les escapa a los dos a la vez no sale. Hay un ejemplo: la noticia de los premios PETA nombra a Frasers, y no está ni en la hoja ni en las etiquetas de v3. La cobertura real será algo menor que el 96 %.
- **Que este conjunto sirva para la próxima versión.** Ya se han visto sus errores: para medir una v4 harán falta noticias nuevas.

**Errores que le quedan a v3:** Klarna (empresa de pagos, no firma un producto de moda) y Pottery Barn Kids / Pottery Barn Teen (debería juntarlas en Pottery Barn). No se cambia la regla por dos casos sueltos.

**Copia de seguridad:** la hoja original está en `evals/labels/to_label_holdout_original.csv`, solo en local. Los resultados con las dos versiones de la hoja están en `evals/results/`.

### Paso 3: tope de gasto diario y límite de preguntas

**Qué hace:** antes de llamar al LLM se suma el coste de hoy en `ops.runs`. Si llega a `DAILY_BUDGET_USD` (en `.env`; 0,50 $ por defecto), no se llama. Vale igual para la web, la terminal, el refresco programado y la evaluación del agente, porque todos comparten esa tabla.

| Dónde | Qué pasa al llegar al tope |
| --- | --- |
| "Ask" y el botón del boletín | Error 429 con el motivo. La página lo enseña y no reintenta |
| Etiquetado | Se comprueba **antes de cada noticia**. Lo ya etiquetado se guarda y el resto queda para la siguiente ejecución (estado `partial`) |
| Boletín del refresco | No se escribe; se reintenta en la siguiente ejecución |
| Evaluación del agente | Se comprueba antes de cada pregunta |

**Tres agujeros que había que cerrar para que el tope fuera de verdad:**

1. **Modelo sin precio conocido:** su coste se apuntaba como 0, así que el tope nunca habría saltado al cambiar de modelo. Ahora se rechaza la llamada y se dice qué falta.
2. **Pregunta interrumpida o fallida:** se apuntaba con coste 0. Ahora el agente entrega su resultado desde el principio (evento `start`) y lo va rellenando, así que se registra lo gastado hasta el corte. Además, si se cierra la pestaña, el agente para en el siguiente paso en vez de terminar para nadie.
3. **Valor mal escrito en `.env`:** da error, no gasto ilimitado. Se acepta la coma decimal ("0,50").

**Límite de preguntas:** 10 por minuto **entre todos**, no por visitante. Detrás de un túnel, la IP del visitante es una cabecera que cualquiera puede escribir, y lo que se protege, el saldo, también es de todos.

**Cambiar de modelo o de tope:**

1. `LLM_MODEL_TAGGING` o `LLM_MODEL_BRIEF` en `.env`.
2. Si el modelo no está en `PRICES_USD_PER_M` (`tagging/llm.py`), añadir su precio.
3. `DAILY_BUDGET_USD` en `.env`, si hace falta más.
4. Reiniciar la app. El refresco programado lo lee solo en cada ejecución.

**Límites conocidos:**

- El tope se puede pasar un poco: lo que ya ha empezado se termina, y dos preguntas a la vez pueden pasar juntas la comprobación.
- Si se cierra la pestaña, la llamada al modelo que esté en curso en ese momento no se registra. Tampoco lo gastado por una pregunta de terminal que falle a medias.
- El coste es una estimación con los precios de hora punta. El límite definitivo es el saldo de la cuenta del proveedor.

**Tests:** 19 nuevos (130 en total). **Comprobado** con el agente real: con el tope a 0,50 $ responde; con el tope a 0,10 $ y 0,11 $ ya gastados, devuelve 429 sin llamar al modelo.

**Al probarlo: la pestaña "Costs" salía en blanco.** El servidor estaba bien y un navegador limpio la pintaba entera, también al pedir los costes por la misma conexión que una pregunta. La página solo puede quedarse en blanco si la respuesta no llega nunca. Lo más probable es el túnel de VS Code, que estaba activo, pero no está confirmado.

- **El fallo nuestro:** las lecturas no tenían tiempo máximo ni mensaje de carga, así que una petición colgada dejaba la pestaña vacía sin explicación.
- **Arreglo** (`fetchRead` en `app.js`, para todas las lecturas): "Loading…" en Costs, corte a los 10 s y un reintento. Al cortar se descarta la conexión atascada, y el reintento sale por otra. Si falla, se explica.
- **Solo se reintentan las lecturas (GET).** Repetir un POST podría pagar dos veces la misma pregunta.
- **Comprobado** con un servidor de prueba que deja peticiones sin contestar: si se cuelga una, se recupera sola; si se cuelgan las dos, sale el mensaje.

**Las preguntas se colgaban por el túnel (504).** El log del servidor lo aclaró: por el túnel llegaban todas las lecturas (GET) y **ninguna pregunta (POST)**.

- **Hipótesis:** Uvicorn cierra sin avisar las conexiones con 5 s de inactividad. Si el túnel reutiliza una ya cerrada, puede repetir un GET, pero no un POST, porque podría ejecutarse dos veces. Explicaría que la primera pregunta funcionara y la segunda, tras un rato leyendo, no.
- **Reproducido en local:** un cliente que reutiliza la conexión a los 6 s pierde el POST (`ConnectionAbortedError`).
- **Arreglo:** el servidor envía `Connection: close` en todas las respuestas, así que cada petición abre una conexión nueva. El coste es abrir una conexión por petición, asumible en una app de uso personal.
- **En la página:** si en 15 s no llega el primer byte, se pasa al plan B (antes, 45 s). Un 504 se explica con palabras y propone abrir `http://127.0.0.1:8000`.
- **Confirmado por la usuaria a través del túnel** (23 dic): dos preguntas seguidas, con una pausa entre ellas, responden bien.

### Paso 4: ¿merece la pena agrupar la misma noticia? Medir antes de construir

**El problema supuesto:** si varios artículos cuentan el mismo hecho, sus marcas suman varias veces en el ranking.

**Cómo se midió (gratis, sin LLM):** se compararon los 453 artículos de moda con los publicados hasta 3-4 días antes o después, por las palabras de título y resumen (TF-IDF). Después se leyeron las parejas candidatas: las más parecidas y, por debajo, las que compartían marca o venían de medios distintos.

| | Claros | Generoso (con los "antes y después" de un hecho) |
| --- | --- | --- |
| Historias repetidas | 8 | 11 |
| Artículos sobrantes | 8 de 453 (1,8 %) | 12 (2,6 %) |

**Efecto en el ranking:** el primero y el segundo no cambian ninguna semana. Más abajo sí se mueven puestos, porque la mayoría de las marcas tienen 2 o 3 artículos: Moncler, por ejemplo, pasa de 3 a 2 y sale del top 10.

**Decisión: no construir el agrupador.** Mucho trabajo para un 2 %. Además, el parecido de texto falla justo donde más se repite: las parejas más parecidas eran casi todas de la serie "Fashion pulse: China / Italy / Japan…" de FashionUnited, que es la misma plantilla y no la misma noticia.

**Cuándo volver a medir:** al añadir medios parecidos entre sí, o en las semanas de la moda (enero), cuando todos cubren los mismos desfiles.

**Lo que deforma más el ranking:**

1. **La mezcla de medios.** La semana del 21, Nike tiene 23 artículos y 18 vienen de Hypebeast y Highsnobiety, que publican una noticia por cada zapatilla. Sin ellos sigue primera, pero con 5.
2. **La misma marca con dos nombres:** "Dior" y "Christian Dior" salen como dos marcas.

**Límites de la medida:** las parejas las juzgó una sola lectura, sin segunda opinión, y puede haber alguna repetida con palabras muy distintas que no se viera. Faltan además datos de tres medios entre el 12 y el 19 de diciembre, así que esa semana puede tener más.

### Paso 5: una marca, un nombre; y en cuántos medios sale

**Decisión de la usuaria:** no se construye el agrupador de historias. En su lugar, dos mejoras pequeñas y sin coste.

**1. Nombres unificados.** `dbt/seeds/brand_aliases.csv` es una lista de 24 equivalencias (Christian Dior → Dior, Louboutin → Christian Louboutin, Palace Skateboards → Palace…). Se aplica en `fct_article_tags`, así que la usan el ranking, el boletín y el agente.

- **A mano y no automática:** los nombres parecidos no siempre son la misma marca ("Converse" y "Oniverse").
- **En dbt y no en el etiquetado:** añadir una equivalencia no obliga a volver a etiquetar ni cuesta nada. Las etiquetas originales se conservan en `fct_articles.brands`, y la evaluación sigue midiendo al modelo, no a la lista.
- **Submarcas:** la lista también corrige las que el modelo a veces no junta (Pottery Barn Kids → Pottery Barn).
- **Test nuevo** (`assert_brand_aliases_resolve`): alias en minúsculas, ninguno que apunte a otro alias y ninguno contado por su cuenta.
- **Matiz de Dior:** a veces "Christian Dior" es la sociedad de la familia Arnault y no la firma (los dos artículos de la semana del 21). Se unen igual, por el mismo criterio que Prada Group → Prada.

**2. Número de medios por marca** en "This week": Nike, 23 artículos en 4 medios; adidas, 7 en 2. Distingue lo que comentan todos de lo que repite un medio de nicho. Jordan, con 4 artículos en 4 medios, está más extendida que adidas.

**Concepto: seed de dbt.** Un CSV pequeño y versionado en git que dbt carga como tabla. Sirve para listas mantenidas a mano, no para datos.

**Comprobado:** 131 tests, 42 de dbt en verde, y el agente encuentra "Christian Dior" con el nombre unificado (4, 2 y 4 artículos por semana).

**Palabra corregida:** la página decía "outlets" y la usuaria no lo entendió. En moda, un outlet es una tienda de descuentos. Ahora dice "sources".

**Glosario:** `docs/glossary.md`, enlazado al principio del README. Explica sin tecnicismos cómo leer el ranking y la diferencia entre artículo, medio (*source*), historia y mención, con el término en español. Está en inglés, como el resto del repo público.
