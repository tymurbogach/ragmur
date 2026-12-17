#!/usr/bin/env bash
# Abre la pantalla de Ragmur desde el portátil. Uso: deploy/ui/open.sh [host-ssh]
# La pantalla solo escucha dentro de Skynet: este script abre un túnel SSH y el navegador.
set -euo pipefail
host="${1:-skynet}"
url="http://localhost:8200/"
if ! curl -fs -m 3 -o /dev/null "$url"; then
  ssh -f -N -o ExitOnForwardFailure=yes -o ConnectTimeout=10 -L 8200:127.0.0.1:8200 "$host" || {
    echo "No llego a $host. ¿Está Skynet encendido?" >&2
    exit 1
  }
fi
if ! curl -fs -m 5 -o /dev/null "$url"; then
  echo "Llego a $host, pero la pantalla no responde. ¿Está Ragmur encendido?" >&2
  exit 1
fi
xdg-open "$url"
