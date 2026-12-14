# API de Optimización de Portafolios

Servicio REST en Python que recibe los retornos diarios de un conjunto de activos y entrega
los **pesos del portafolio óptimo**, dado un nivel máximo de riesgo y un peso máximo por activo.

**Servicio desplegado:** `https://fintual-optimizacion-portafolios-117364908109.us-central1.run.app/optimize-portfolio`
**Documentación interactiva:** https://fintual-optimizacion-portafolios-117364908109.us-central1.run.app/docs

```bash
curl -X POST https://fintual-optimizacion-portafolios-117364908109.us-central1.run.app/optimize-portfolio \
  -H "Content-Type: multipart/form-data" \
  -F "file=@data/returns.csv" \
  -F "risk_level=0.15" \
  -F "max_weight=0.15"
```

```json
{
  "optimal_portfolio": {
    "SPY US Equity": 0.15,
    "FTEC US Equity": 0.107212,
    "KOMP US Equity": 0.0,
    "QQQM US Equity": 0.15,
    "SOXX US Equity": 0.0,
    "FLCH US Equity": 0.0,
    "VUG US Equity": 0.15,
    "IAUM US Equity": 0.15,
    "FLIN US Equity": 0.15,
    "XLY US Equity": 0.103454,
    "BIL US Equity": 0.039334,
    "CEMB US Equity": 0.0
  }
}
```

---

## Método de optimización: media-varianza de Markowitz

### El problema que se resuelve

A partir de los retornos diarios se estima, para cada activo:

- **Retorno esperado** `μ`: promedio de los retornos diarios × 252 (días hábiles de trading al año).
- **Matriz de covarianza** `Σ`: covarianza de los retornos diarios × 252. Captura la
  volatilidad de cada activo *y* cómo se mueven entre ellos, que es lo que hace funcionar la
  diversificación.

Luego se buscan los pesos `w` que:

```
maximizan   μ · w                      (retorno anual esperado del portafolio)
sujeto a    √(wᵀ Σ w) ≤ risk_level     (volatilidad anualizada ≤ risk_level)
            0 ≤ wᵢ ≤ max_weight        (solo posiciones largas, con tope por activo)
            Σ wᵢ = 1                   (100% invertido)
```

La restricción de volatilidad se implementa como `wᵀ Σ w ≤ risk_level²` (en términos de varianza).

### Por qué este método

- **Calza directamente con los inputs de la API.** El enunciado pide un nivel *máximo* de
  riesgo y un peso *máximo* por activo; ambos se convierten en restricciones explícitas. El
  objetivo es el natural: el mayor retorno esperado dentro de esos límites.
- **Es el modelo estándar y es interpretable.** Cada pieza (media, covarianza, restricciones)
  es fácil de explicar y de verificar.
- **Es convexo, por lo que la solución es el óptimo global.** Se resuelve con
  [cvxpy](https://www.cvxpy.org/), cuyo código se lee casi igual que la formulación de
  arriba, lo que facilita revisarlo.

Alternativas consideradas: **mínima varianza** ignora los retornos esperados (más robusto,
pero no usa `risk_level` como límite); **Black-Litterman** requiere visiones de mercado o
pesos de equilibrio que el input no entrega; **CVaR (Uryasev)** captura mejor el riesgo de
cola, pero es más difícil de interpretar y explicar. Media-varianza es lo que mejor se ajusta
a los inputs dados.

### Definición de parámetros

| Parámetro | Significado | Ejemplo |
|---|---|---|
| `risk_level` | **Volatilidad anualizada** máxima, en decimal (0 < valor ≤ 10) | `0.15` = 15% |
| `max_weight` | Peso máximo por activo, en decimal (0 < valor ≤ 1) | `0.15` = 15% |

**Sobre el ejemplo `risk_level=1.0`:** interpretado como volatilidad anualizada, 1.0 = 100%,
mayor que la de cualquier activo de la muestra (el más volátil, SOXX, tiene ~37%). Por lo
tanto la restricción de riesgo no se activa y el resultado es simplemente el portafolio de
mayor retorno con el tope de 15%. Con los datos de ejemplo y `max_weight=0.15`, solo los
valores entre ~0.095 y ~0.20 cambian el resultado:

| `risk_level` | Retorno esperado | Volatilidad | Principales posiciones |
|---|---|---|---|
| 1.0 (o ≥ 0.20) | 24,7% | 20,0% | ETFs de tecnología/crecimiento, semiconductores, oro |
| 0.15 | 21,6% | 15,0% | Sale SOXX, entra India (FLIN) y algo de T-bills (BIL) |
| 0.12 | 18,2% | 12,0% | Más T-bills, empieza a entrar deuda emergente (CEMB) |
| 0.10 | 15,6% | 10,0% | T-bills y deuda emergente en el tope |
| 0.05 | — | — | **422**: la volatilidad mínima alcanzable es 9,49% |

Mientras menor es el riesgo permitido, más se mueve el portafolio hacia activos de baja volatilidad.

### Supuestos

- **Solo posiciones largas** (sin venta corta) y **100% invertido** (los pesos suman 1).
- **252 días hábiles** al año para anualizar.
- **Los retornos pasados estiman los futuros.** Solo se usan los días en que todos los activos tienen datos.

### Limitaciones

- **Los retornos esperados a partir de promedios históricos son ruidosos.** Dos años de datos
  son un predictor débil, y media-varianza tiende a concentrarse en los activos que justo
  rindieron bien (por ejemplo, semiconductores en 2023–2025). Es la principal debilidad del método.
- **Los datos de ejemplo parecen ser solo retornos de precio.** BIL (T-bills) muestra ~0% de
  retorno, mientras que los T-bills rindieron ~5% en ese período, lo que sugiere que no
  incluyen los dividendos/distribuciones.
- Posibles mejoras: shrinkage de la covarianza (Ledoit-Wolf), estimaciones de retorno más
  robustas (Black-Litterman o promedios con ponderación exponencial), o una medida de riesgo
  de cola como CVaR.

---

## Formato de entrada y validaciones

El CSV tiene una columna de fecha seguida de una columna por ticker; cada celda es el retorno
de ese día en decimal (`-0.0067` = -0,67%), como en el archivo de ejemplo entregado (`data/returns.csv`). Se eliminan
las filas vacías (por ejemplo, el primer día, que no tiene retorno) y solo se usan los días en
que todos los activos tienen valor.

Los casos de validación descritos a continuación devuelven **HTTP 422** con un mensaje
explicativo (cada uno tiene un test en `tests/test_api.py`):

- `risk_level` o `max_weight` faltantes, no numéricos, fuera de rango, `inf` o `nan`.
- `max_weight × número_de_activos < 1` (los pesos no alcanzan a sumar 100%).
- `risk_level` menor que la volatilidad mínima alcanzable (el mensaje incluye ese mínimo).
- CSV mal formado: valores no numéricos o infinitos, tickers duplicados o sin nombre,
  menos de dos días de datos, archivo ilegible.

---

## Ejecución local

Requiere [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                    # crea el entorno e instala dependencias
uv run uvicorn app.main:app --reload       # levanta la API en http://localhost:8000
uv run pytest                              # corre los tests
```

Abre http://localhost:8000/docs para probar el endpoint desde el navegador.

## Estructura del proyecto

```
data/
  returns.csv    # retornos diarios de ejemplo entregados en el enunciado
app/
  main.py        # endpoint REST: lee los inputs, llama al optimizador y devuelve JSON
  optimizer.py   # lectura del CSV, estadísticas y problema de optimización
tests/
  test_api.py    # ejemplo del enunciado, verificación de restricciones y casos de input inválido
Dockerfile       # imagen de contenedor usada para el deploy (Cloud Run)
ARCHITECTURE.md  # Pregunta 2: propuesta de arquitectura para producción
```

## Deploy

El servicio se despliega en **Google Cloud Run** con deploy continuo desde este repositorio:
Cloud Build construye la imagen a partir del `Dockerfile` en cada push a `master` y Cloud Run
publica la nueva versión. El servicio usa acceso público para que pueda probarse sin
credenciales.

Para probar la imagen localmente:

```bash
docker build -t portfolio-optimizer .
docker run -p 8080:8080 portfolio-optimizer   # API en http://localhost:8080
```
