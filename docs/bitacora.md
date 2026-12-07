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
- **Secretos fuera del código:** si una API key llega a GitHub, aunque se borre después queda en el historial y hay que darla por comprometida. Los bots buscan claves en los repos públicos en cuestión de minutos.
