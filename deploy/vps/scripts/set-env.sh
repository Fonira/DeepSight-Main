#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════════════════
# DeepSight — saisir ou changer des clés d'API dans .env.production
#
# Depuis le PC (PowerShell), une seule commande :
#   ssh -t -i $env:USERPROFILE\.ssh\id_vps deploy@62.83.136.156 "/opt/deepsight/repo/deploy/vps/scripts/set-env.sh BRAVE_SEARCH_API_KEY OPENALEX_API_KEY"
#
# Pour chaque variable, la valeur est demandée sans s'afficher : elle ne passe
# ni par l'écran, ni par l'historique, ni par la conversation avec Claude.
# La ligne NOM=... est remplacée (ou ajoutée) dans .env.production ; une
# entrée vide laisse la valeur actuelle. Si quelque chose a changé, seule l'API
# est recréée pour relire le fichier (base, Redis et site restent en place),
# puis le script attend qu'elle soit en bonne santé.
# ═══════════════════════════════════════════════════════════════════════════════
set -euo pipefail

REPO_DIR="${REPO_DIR:-/opt/deepsight/repo}"
ENV_FILE="$REPO_DIR/.env.production"
COMPOSE=(docker compose --env-file "$ENV_FILE" -f "$REPO_DIR/deploy/vps/docker-compose.yml")

log() { printf '\n==> %s\n' "$*"; }
die() {
  printf '\nErreur : %s\n' "$*" >&2
  exit 1
}

[[ $# -ge 1 ]] || die "usage : set-env.sh NOM_VARIABLE [NOM_VARIABLE ...]"
[[ -f "$ENV_FILE" ]] || die "$ENV_FILE introuvable"
[[ -t 0 ]] || die "lance le script avec « ssh -t » : la saisie masquée a besoin d'un terminal"

for name in "$@"; do
  [[ "$name" =~ ^[A-Z][A-Z0-9_]{1,63}$ ]] || die "nom de variable refusé : $name"
done

changed=0
for name in "$@"; do
  read -rsp "Valeur de $name (rien ne s'affiche ; Entrée seule = inchangée) : " value
  echo
  # Un copier-coller depuis Windows peut ajouter un retour chariot ou des espaces.
  value="${value//$'\r'/}"
  value="${value#"${value%%[![:space:]]*}"}"
  value="${value%"${value##*[![:space:]]}"}"
  if [[ -z "$value" ]]; then
    echo "   $name : inchangée"
    continue
  fi

  # Réécriture en bash pur : la valeur ne passe dans aucune commande externe
  # (invisible dans « ps ») et n'a besoin d'aucun échappement.
  tmp="$(mktemp "$ENV_FILE.XXXXXX")"
  found=0
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" == "$name="* ]]; then
      if [[ $found -eq 0 ]]; then
        printf '%s=%s\n' "$name" "$value"
        found=1
      fi
    else
      printf '%s\n' "$line"
    fi
  done <"$ENV_FILE" >"$tmp"
  if [[ $found -eq 0 ]]; then
    printf '%s=%s\n' "$name" "$value" >>"$tmp"
  fi
  chmod 600 "$tmp"
  mv -f "$tmp" "$ENV_FILE"
  echo "   $name : enregistrée (${#value} caractères)"
  changed=1
done
unset value

if [[ $changed -eq 0 ]]; then
  log "Rien n'a changé : l'API n'est pas redémarrée"
  exit 0
fi

log "Recréation de l'API pour charger les nouvelles valeurs"
"${COMPOSE[@]}" up -d --no-deps --force-recreate backend

log "Attente de l'API (jusqu'à 3 min)"
status="starting"
for _ in $(seq 1 36); do
  status="$(docker inspect -f '{{.State.Health.Status}}' repo-backend-1 2>/dev/null || echo absent)"
  [[ "$status" == "healthy" ]] && break
  sleep 5
done

if [[ "$status" != "healthy" ]]; then
  docker logs repo-backend-1 --tail 60 2>&1 || true
  die "l'API n'est pas en bonne santé (état : $status). Logs ci-dessus."
fi

log "API en bonne santé. Ce qu'elle a chargé au démarrage :"
docker logs repo-backend-1 2>&1 | grep -E "Web Search \(Brave|OpenAlex key|Public data only" | tail -3 || true
