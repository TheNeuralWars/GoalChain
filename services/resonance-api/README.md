# GoalWorld — The Resonance Public API (Bloque B5)

API de Pulso, Duelos Ciegos A/B (Elo `K=24`), Pronósticos Brier (`0–100 %`), Dailies de Sala de Montaje, Auditoría Determinista (`canon-kit` + Rúbrica de Voz a `$0` LLM) y Compilación de `Shot Cards` (`shot_schema_v2.json`).

- **Estado:** en rama `resonance-b5/api-pulso-elo-brier`, `REVIEW: pending` (sin merge a `main` ni redespliegue hasta aprobación de par).
- **Anti-abuso:**
  - Turnstile obligatorio fail-closed en todos los `POST` mutantes (`TURNSTILE_SECRET_KEY`, `TURNSTILE_SITE_KEY`; solo deshabilitable en tests con `TURNSTILE_DISABLE_FOR_TESTS=true`).
  - Rate limit atómico de doble capa: `BoundedRateLimiter` LRU en RAM (`maxBuckets=4096`) + `AtomicSqliteRateLimiter` en tabla `rate_limits` de SQLite WAL con poda acotada (`maxRateLimitRows=16384`).
  - Tope de body `16 KiB` (`HTTP 413`), cero IPs crudas en disco (`HMAC-SHA256` con salt `0600`), `$0` gasto LLM en endpoints públicos y `/v1/test/fund` ausente (`404`).

## Ejecutar tests

```bash
npm test
```
