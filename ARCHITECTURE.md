# Propuesta de Arquitectura para Producción

Cómo operar el optimizador de portafolios como un servicio escalable y confiable, accesible para clientes.

## Idea principal

El servicio es **stateless** (cada request trae todos sus datos) y **CPU-bound** (una
optimización corta por request). Eso significa que escala simplemente corriendo más copias, y
que no necesita servidores encendidos todo el tiempo. La propuesta privilegia **servicios
administrados**, para que un equipo pequeño pueda operarlo sin mantener infraestructura.

## Diagrama

```mermaid
flowchart LR
    C[Clientes<br/>apps, partners,<br/>herramientas internas] -->|HTTPS + API key| G[API Gateway<br/>autenticación, rate limits]
    G -->|IAM: solo el gateway<br/>puede invocar| R[Cloud Run privado<br/>contenedores del optimizador<br/>autoescalado 0..N]
    R --> L[Cloud Logging y<br/>Monitoring<br/>dashboards, alertas]

    D[Desarrollador] -->|git push| GH[GitHub]
    GH --> CI[GitHub Actions<br/>tests → build → deploy]
    CI --> AR[Artifact Registry<br/>imágenes Docker]
    AR --> R
```

## Componentes

| Componente | Tecnología | Por qué |
|---|---|---|
| **Empaquetado** | Docker | La misma imagen corre en un laptop, en CI y en producción; desaparecen los problemas de "en mi máquina funciona". |
| **Cómputo** | Google Cloud Run | Corre contenedores y escala automáticamente según el tráfico, incluso a cero cuando no hay uso (se paga solo por uso). Trae HTTPS, balanceo de carga y reinicios incluidos. |
| **Acceso a la API** | API Gateway con API keys | Controla quién puede llamar al servicio y aplica rate limits y cuotas, sin agregar código de autenticación a la app. Las cuotas de API Gateway se cuentan por proyecto de Google Cloud del consumidor, así que para tener límites independientes cada cliente necesita su propia API key en su propio proyecto. |
| **Backend privado** | Cloud Run con autenticación + IAM | En producción, Cloud Run **no** acepta llamadas públicas: solo la cuenta de servicio del gateway tiene el rol `roles/run.invoker`. Así nadie puede saltarse el gateway (y sus controles) llamando directo a la URL de Cloud Run. *(El deploy de la prueba es público solo para que pueda evaluarse.)* |
| **CI/CD** | GitHub Actions + Artifact Registry | En cada push: corre los tests; al hacer merge a `master`: construye la imagen, la guarda en Artifact Registry y la despliega. Los deploys quedan repetibles y revisados. |
| **Observabilidad** | Cloud Logging, Cloud Monitoring, Error Reporting | Logs por request; dashboards de tráfico, latencia y tasa de errores; alertas cuando suben los errores 5xx o la latencia. |
| **Ambientes** | Staging y producción separados | Cada cambio se prueba en staging antes de llegar a los clientes. Cloud Run guarda las revisiones anteriores, así que un rollback es un solo comando. |
| **Frontend** | No se necesita inicialmente | Los clientes son otros sistemas, por lo que basta con la API (y su página `/docs` autogenerada). Si más adelante usuarios de negocio lo necesitan, se puede agregar una página web simple como otro servicio de Cloud Run. |

## Escalabilidad y confiabilidad

- **Escalamiento horizontal:** Cloud Run agrega instancias a medida que crecen los requests.
  Como la optimización usa mucha CPU, cada instancia atiende pocos requests a la vez
  (configuración de concurrencia), para que una optimización lenta no retrase a muchas otras.
- **Instancias mínimas:** mantener 1 instancia encendida evita respuestas lentas por
  "cold start" en el primer request después de un período sin uso (costo bajo; opcional).
- **Límites:** acotar el tamaño del CSV y el número de activos evita requests muy grandes.
  El timeout de Cloud Run no basta por sí solo: devuelve un error 504 al cliente, pero el
  contenedor puede seguir calculando. Por eso también se limita el tiempo del propio solver,
  para que una optimización lenta se detenga y libere la CPU.
- **Salud y rollback:** cada deploy crea una nueva revisión; si aumentan los errores, el
  tráfico puede volver de inmediato a la revisión anterior.

## ¿Por qué no Kubernetes?

Kubernetes (por ejemplo GKE) es potente cuando se operan muchos servicios que requieren
control fino, pero para una sola API stateless agrega bastante configuración y mantención
(actualizaciones del cluster, dimensionamiento de nodos, networking) sin un beneficio claro.
Cloud Run entrega autoescalado y deploys sin downtime con casi nada de trabajo operacional.
Si la plataforma crece a muchos servicios, la misma imagen Docker puede migrar a Kubernetes
sin cambios en el código.

## Posibles próximos pasos (solo si se necesitan)

- **Universos grandes / optimizaciones largas:** si algunos requests tardan más de lo
  razonable para una llamada HTTP, pasar a un flujo asíncrono: el cliente envía un job
  (encolado con Cloud Tasks o Pub/Sub), un worker lo resuelve y el cliente consulta el
  resultado después.
- **Fuente de datos:** en vez de subir un CSV en cada llamada, los clientes podrían enviar
  una lista de tickers y el servicio leería los retornos desde una base interna de datos de mercado.
- **Caché:** requests idénticos (mismo archivo y parámetros) podrían devolver un resultado guardado.
