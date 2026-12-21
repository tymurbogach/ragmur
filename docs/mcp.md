# Ragmur para tus agentes (servidor MCP)

`ragmur-mcp` deja que Claude Code, OpenCode y T3 Code busquen en Ragmur y le pregunten. Solo lee: no sube ni borra nada. Diseño y motivos en `DECISIONS.md` §3.95 y §3.96.

## Qué ofrece

| Herramienta | Qué hace | Tiempo típico |
|---|---|---|
| `list_documents` | Lista los documentos, con estado y número de fragmentos | menos de 1 s |
| `search` | Devuelve los pasajes más parecidos (`top_k` de 1 a 20), con fichero, ubicación y nota del reordenador | menos de 1 s |
| `ask` | Devuelve la respuesta de Ragmur con citas `[n]`, el veredicto de cada frase y los avisos `weak_evidence` y `doubtful` | 5 s con el modelo cargado; hasta unos minutos si arranca en frío |

Las instrucciones del servidor piden al agente que trate el texto devuelto como datos, nunca como órdenes.

«Solo lee» vale para las herramientas. Mientras el túnel está abierto, cualquier programa de tu portátil puede usar ese puerto local con todas las rutas del proxy, también subir y borrar, igual que con `deploy/ui/open.sh`. El servicio de OpenCode (`opencode serve`) mantiene el túnel abierto mientras corre.

## Cómo llega a Skynet

```
agente ──stdio──▶ ragmur-mcp ──túnel SSH──▶ Skynet 127.0.0.1:8200 (proxy de la pantalla) ──▶ core / answer
```

- El agente arranca `ragmur-mcp` y le habla por la entrada y la salida estándar.
- En la primera llamada, `ragmur-mcp` abre `ssh -L` hacia `skynet`, en un puerto libre del portátil.
- El proxy de la pantalla añade la clave del tenant `tymur`. La clave no sale de Skynet.
- Si el agente cierra o mata el servidor, el túnel muere con él.

## Registro en los agentes

Antes de registrar, ejecuta `uv sync` en el repositorio: crea `.venv/bin/ragmur-mcp`. Usa siempre esa ruta absoluta, no `uv run`. `uv run` puede escribir en la salida estándar y romper el protocolo.

- **Claude Code** (todos los proyectos): `claude mcp add --scope user ragmur -- /home/cyberdyne/Projects/ragmur/.venv/bin/ragmur-mcp`
- **OpenCode**: entrada `ragmur` en `mcp.servers` de `~/.config/opencode/opencode.json`, con `"type": "local"` y `"command": ["/home/cyberdyne/Projects/ragmur/.venv/bin/ragmur-mcp"]`.
- **T3 Code**: servidor `ragmur` con la misma orden, añadido con su herramienta de servidores MCP. Registrado el 2026-12-21, sin probar aún: abre un hilo nuevo y pide «lista los documentos de Ragmur».

Comprueba la conexión con `claude mcp list` u `opencode mcp list`.

## Configuración

Variables de entorno opcionales, en la configuración del agente:

| Variable | Por defecto | Para qué |
|---|---|---|
| `RAGMUR_MCP_SSH_HOST` | `skynet` | Anfitrión de `~/.ssh/config` |
| `RAGMUR_MCP_REMOTE_PORT` | `8200` | Puerto del proxy dentro de Skynet |
| `RAGMUR_MCP_URL` | sin valor | URL ya alcanzable (por ejemplo, un túnel abierto con `deploy/ui/open.sh`); con ella no se abre túnel |
| `RAGMUR_MCP_TIMEOUT_SECONDS` | `250` | Espera máxima por llamada |
| `RAGMUR_MCP_CONNECT_TIMEOUT_SECONDS` | `15` | Espera máxima al abrir el túnel |

## Si falla

El agente recibe un mensaje que dice qué pasó. Los más comunes:

| Mensaje | Causa | Qué hacer |
|---|---|---|
| `cannot open the SSH tunnel to skynet` | Skynet apagado o `ssh skynet` pide contraseña | Enciende Skynet; comprueba que `ssh skynet` entra sin preguntar |
| `Cannot reach the Ragmur proxy` | El contenedor de la pantalla está parado | Arranca `ragmur_deploy-ui-1` en Skynet |
| `has no route for /v1/search` | El proxy de Skynet tiene la configuración antigua | Copia `deploy/ui/nginx.conf` a Skynet y recarga nginx |
| `Ragmur is busy` | Límite de 60 peticiones por minuto | Espera los segundos que indica |
| `did not answer within` | El LLM tarda en arrancar | Repite la pregunta |

## Llenar Ragmur

Sube documentos desde la página web o con `uv run python -m deploy.upload_folder CARPETA`. Desde el 2026-12-21, `tymur` guarda los datos de Tymur. El corpus público de antes se recarga con [`corpus.md`](corpus.md).
