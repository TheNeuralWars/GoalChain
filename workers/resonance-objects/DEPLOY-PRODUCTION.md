# Plan de despliegue a producción — Resonance Objects (Fase 0)

**Estado: plan, no ejecutado.** Preparado el 2-ene-2027 con lecturas de la configuración actual. No autoriza merge ni despliegue.

## 1. Requisitos previos

1. Revisión del commit final y OK explícito de Nico para mergear y desplegar la Fase 0. La tienda sigue cerrada: sin checkout ni venta hasta resolver partita IVA y L18–L23.
2. Ejecutar todos los tests del pipeline, del Worker y del sitio sobre el commit aprobado.
3. Decidir si se publican los mockups locales actuales o se espera a los reales. Printful exige una tienda para generar mockups; crearla necesita otro OK de Nico.
4. Corregir o aceptar la fecha preexistente "6 April 2027". El público no debe ver nombres de proveedores.
5. Antes de crear productos reales en Printful, convertir `thumbnail` y las URL de archivos del payload de publicación en URL absolutas de `https://goalworld.fun`: hoy el Worker envía las rutas relativas de `mockup_url`.
6. Registrar el estado actual: rutas de Cloudflare, commit servido por el sitio y, si ya existe el Worker de producción, su versión actual (`wrangler deployments list`).

## 2. Cómo se sirve hoy goalworld.fun

- Zona Cloudflare `goalworld.fun`, ID `8fcc72481ac6c8c4495ee342ed8c89bf`, plan Free, cuenta de Cloudflare del sitio. Los registros de `goalworld.fun` y `www.goalworld.fun` son CNAME proxificados hacia un Cloudflare Tunnel de la VPS.
- El sitio estático está en `/data/apps/GoalChain/_site_public` y se publica con `scripts/deploy_goalworld_site.sh`.
- `www.goalworld.fun` redirige con 301 a `goalworld.fun`.
- Ya existe la ruta `goalworld.fun/api/waitlist*` hacia `goalworld-waitlist`; no hay que modificarla.
- Hoy `/api/objects/health` y `/admin` responden 404 en el origen.

## 3. Crear la D1 de producción y aplicar migraciones

Desde `workers/resonance-objects/`:

```bash
wrangler d1 create goalworld-resonance-objects-production
```

Guardar el `database_id` devuelto en un archivo separado `workers/resonance-objects/wrangler.production.toml` (el `wrangler.toml` actual debe seguir siendo solo preview). No copiar datos de votos del preview. La ronda nueva empieza vacía de votos y propuestas.

Después de crear ese archivo:

```bash
wrangler d1 migrations apply goalworld-resonance-objects-production --remote --config wrangler.production.toml
wrangler d1 migrations list    goalworld-resonance-objects-production --remote --config wrangler.production.toml
python3 ../../scripts/resonance_merch/pipeline.py export-sql --out seed.sql
wrangler d1 execute goalworld-resonance-objects-production --remote --config wrangler.production.toml --file seed.sql
```

Las migraciones se aplican sobre una base vacía, en orden: `0000_initial.sql` y luego `0001_neutral_provider_column.sql`. No ejecutar `schema.sql` antes. Verificar 8 candidatos en estado `voting`, 0 votos y la columna `provider_sync_id`. Guardar el bookmark de Time Travel: `wrangler d1 time-travel info goalworld-resonance-objects-production --config wrangler.production.toml`.

## 4. Worker y rutas

Configuración prevista, inicialmente **sin** `routes`:

```toml
name = "goalworld-resonance-objects-production"
main = "src/index.mjs"
compatibility_date = "2026-12-01"
workers_dev = false
preview_urls = false

[vars]
PHASE_0_NO_CHECKOUT = "true"
ROUND_ID = "round-01"
TURNSTILE_SITE_KEY = "<site key del widget de producción>"

[[d1_databases]]
binding = "DB"
database_name = "goalworld-resonance-objects-production"
database_id = "<database_id de producción>"
migrations_dir = "migrations"
```

No incluir el binding `ASSETS`: el sitio estático lo sigue sirviendo la VPS.

Orden:

1. `wrangler deploy --dry-run --config wrangler.production.toml`.
2. Desplegar el Worker sin rutas con `wrangler deploy --config wrangler.production.toml`.
3. Cargar todos los secretos obligatorios (sección 5).
4. Agregar las rutas de abajo al mismo archivo y volver a desplegar. Las rutas son del mismo origen, así que el JavaScript actual con `/api/objects/...` funciona sin cambios ni CORS.

```toml
routes = [
  { pattern = "goalworld.fun/api/objects", zone_id = "8fcc72481ac6c8c4495ee342ed8c89bf" },
  { pattern = "goalworld.fun/api/objects/*", zone_id = "8fcc72481ac6c8c4495ee342ed8c89bf" },
  { pattern = "goalworld.fun/admin", zone_id = "8fcc72481ac6c8c4495ee342ed8c89bf" },
  { pattern = "goalworld.fun/admin/*", zone_id = "8fcc72481ac6c8c4495ee342ed8c89bf" }
]
```

Todo el resto del dominio sigue hacia la VPS. Opcionalmente, proteger `/admin` y `/api/objects/admin/*` con Cloudflare Access para el correo de Nico, sin quitar la autenticación Bearer.

Para aplicar también la CSP a la página estática de producción, hay dos opciones: agregar la misma cabecera en el servidor web de la VPS (respeta la restricción de no tocar `/etc` sin autorización), o agregar rutas para `goalworld.fun/resonance*` que reenvíen la respuesta del origen. Este Worker todavía no implementa ese reenvío: hoy, sin `ASSETS`, una ruta fuera de la API devuelve 404. Esa segunda opción requiere código adicional. Como alternativa mínima, se puede añadir una `Content-Security-Policy` mediante `<meta>` al HTML generado, pero eso tampoco cubre todas las directivas.

## 5. Secretos y Turnstile

Crear un widget Turnstile gratuito separado para `goalworld.fun`. Cargar cada secreto con `wrangler secret put <NOMBRE> --config wrangler.production.toml`, leyendo desde un archivo protegido, nunca desde argumentos de línea de comandos.

| Nombre | Uso |
|---|---|
| `ADMIN_TOKEN` | Obligatorio. Nuevo valor aleatorio, distinto del preview. |
| `VOTER_SALT` | Obligatorio. Nuevo valor aleatorio, distinto del preview. No rotarlo durante una ronda sin plan, porque cambiaría la identidad de los votantes. |
| `TURNSTILE_SECRET_KEY` | Obligatorio. Secreto del widget de producción. |
| `PRINTFUL_API_KEY` | Opcional mientras no haya tienda. Sin esta clave, publicar solo registra un borrador simulado. |
| `PRINTFUL_STORE_ID` | Opcional, solo si Nico aprueba una tienda y se usa el token de nivel de cuenta. |

`TURNSTILE_SITE_KEY` es una variable pública. **No configurar nunca** `TURNSTILE_DISABLE_FOR_TESTS` en producción.

## 6. Publicar el sitio y verificar

1. Verificar el Worker: `/api/objects/health` en Fase 0, `/api/objects/candidates` con 8 candidatos públicos, sin datos del proveedor, OPTIONS 204 y `/admin` sin CORS.
2. Publicar el sitio desde el commit aprobado:
   - `./scripts/deploy_goalworld_site.sh --dry-run --ref <ref>`
   - `./scripts/deploy_goalworld_site.sh --ref <ref>` (el valor por defecto es `origin/main`).
3. Comprobar `/resonance`, `/assets/js/resonance.js` y las 8 imágenes; que no haya panel de admin en la página pública; que la consola no muestre errores de CSP; que un voto sin Turnstile sea rechazado y que `/api/waitlist` siga funcionando.

## 7. Rollback

1. **Cortar el acceso:** eliminar únicamente las cuatro rutas nuevas de `goalworld-resonance-objects-production` en Cloudflare (Workers Routes) o mediante la API `/zones/8fcc72481ac6c8c4495ee342ed8c89bf/workers/routes/<route_id>`. No tocar `goalworld.fun/api/waitlist*`. Verificar la lista de rutas después, porque quitar rutas del archivo de configuración puede no eliminar las existentes.
2. **Restaurar el sitio:** `./scripts/deploy_goalworld_site.sh rollback --backup /data/work/goalworld-site-backups/<target>/<stamp>.tar.gz`. El rollback restaura archivos sobrescritos; los archivos nuevos (por ejemplo `/assets/js/resonance.js` y los mockups) pueden quedar sin uso. No borrarlos sin OK de Nico.
3. **Volver a una versión anterior del Worker**, si ya había otra versión de producción: `wrangler rollback <VERSION_ID> --config wrangler.production.toml`.
4. **Base de datos:** el rollback del Worker no revierte D1. Crear un respaldo antes de cada migración futura (`wrangler d1 export`) y preferir migraciones compatibles con la versión anterior. Si fuera imprescindible restaurar datos, usar `wrangler d1 time-travel restore goalworld-resonance-objects-production --bookmark=<bookmark> --config wrangler.production.toml`, solo con OK de Nico, porque descarta los cambios posteriores.
5. Tras un rollback inicial, conservar la D1, el Worker y el widget sin rutas hasta que Nico decida archivarlos o eliminarlos. Si se filtró un secreto, rotarlo.
6. Repetir las verificaciones de `/resonance`, `/` y `/api/waitlist`.
