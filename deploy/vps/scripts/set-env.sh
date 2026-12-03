#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════════════════
# DeepSight — saisir ou changer des variables dans .env.production / .env.frontend
#
# Depuis le PC (PowerShell), une seule commande :
#   ssh -t -i $env:USERPROFILE\.ssh\id_vps deploy@62.83.136.156 "/opt/deepsight/repo/deploy/vps/scripts/set-env.sh BRAVE_SEARCH_API_KEY OPENALEX_API_KEY"
#
# Deux formes d'argument, mélangeables :
#   NOM          la valeur est demandée sans s'afficher : elle ne passe ni par
#                l'écran, ni par l'historique, ni par la conversation avec
#                Claude. Pour les SECRETS. Entrée seule = valeur inchangée.
#   NOM=valeur   valeur publique écrite telle quelle (ID client, true/false…).
#                Jamais pour un secret : elle reste dans l'historique du PC.
#
# Les noms VITE_* vont dans .env.frontend (lus au build du site), les autres
# dans .env.production. Ensuite :
#   - si une variable VITE_* a changé → deploy.sh (rebuild du site + de l'API) ;
#   - sinon, si l'API est concernée → seule l'API est recréée (base, Redis et
#     site restent en place), puis le script attend qu'elle soit en bonne santé.
# ═══════════════════════════════════════════════════════════════════════════════
set -euo pipefail

REPO_DIR="${REPO_DIR:-/opt/deepsight/repo}"
ENV_FILE="$REPO_DIR/.env.production"
FRONT_ENV_FILE="$REPO_DIR/.env.frontend"
COMPOSE=(docker compose --env-file "$ENV_FILE" -f "$REPO_DIR/deploy/vps/docker-compose.yml")

log() { printf '\n==> %s\n' "$*"; }
die() {
  printf '\nErreur : %s\n' "$*" >&2
  exit 1
}

[[ $# -ge 1 ]] || die "usage : set-env.sh NOM [NOM=valeur ...]"
[[ -f "$ENV_FILE" ]] || die "$ENV_FILE introuvable"

needs_tty=0
for arg in "$@"; do
  name="${arg%%=*}"
  [[ "$name" =~ ^[A-Z][A-Z0-9_]{1,63}$ ]] || die "nom de variable refusé : $name"
  if [[ "$arg" == *=* ]]; then
    value="${arg#*=}"
    [[ "$value" != *$'\n'* && "$value" != *$'\r'* ]] || die "valeur sur plusieurs lignes refusée : $name"
  else
    needs_tty=1
  fi
  if [[ "$name" == VITE_* ]]; then
    [[ -f "$FRONT_ENV_FILE" ]] || die "$FRONT_ENV_FILE introuvable"
  fi
done
if [[ $needs_tty -eq 1 && ! -t 0 ]]; then
  die "lance le script avec « ssh -t » : la saisie masquée a besoin d'un terminal"
fi

# Remplace (ou ajoute) NOM=valeur dans un fichier, en bash pur : la valeur ne
# passe dans aucune commande externe (invisible dans « ps ») et n'a besoin
# d'aucun échappement.
write_var() {
  local file="$1" name="$2" value="$3" tmp line found=0
  tmp="$(mktemp "$file.XXXXXX")"
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" == "$name="* ]]; then
      if [[ $found -eq 0 ]]; then
        printf '%s=%s\n' "$name" "$value"
        found=1
      fi
    else
      printf '%s\n' "$line"
    fi
  done <"$file" >"$tmp"
  if [[ $found -eq 0 ]]; then
    printf '%s=%s\n' "$name" "$value" >>"$tmp"
  fi
  chmod 600 "$tmp"
  mv -f "$tmp" "$file"
}

current_value() {
  local file="$1" name="$2" line
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" == "$name="* ]]; then
      printf '%s' "${line#*=}"
      return 0
    fi
  done <"$file"
  return 0
}

backend_changed=0
frontend_changed=0
for arg in "$@"; do
  name="${arg%%=*}"
  if [[ "$arg" == *=* ]]; then
    value="${arg#*=}"
    secret=0
  else
    read -rsp "Valeur de $name (rien ne s'affiche ; Entrée seule = inchangée) : " value
    echo
    secret=1
  fi
  # Un copier-coller depuis Windows peut ajouter un retour chariot ou des espaces.
  value="${value//$'\r'/}"
  value="${value#"${value%%[![:space:]]*}"}"
  value="${value%"${value##*[![:space:]]}"}"
  if [[ -z "$value" ]]; then
    echo "   $name : inchangée"
    continue
  fi

  if [[ "$name" == VITE_* ]]; then
    file="$FRONT_ENV_FILE"
  else
    file="$ENV_FILE"
  fi
  if [[ "$(current_value "$file" "$name")" == "$value" ]]; then
    echo "   $name : déjà à jour"
    continue
  fi

  write_var "$file" "$name" "$value"
  if [[ $secret -eq 1 ]]; then
    echo "   $name : enregistrée (${#value} caractères)"
  else
    echo "   $name : enregistrée ($value)"
  fi
  if [[ "$name" == VITE_* ]]; then
    frontend_changed=1
  else
    backend_changed=1
  fi
done
unset value

if [[ $frontend_changed -eq 1 ]]; then
  log "Variables du site modifiées : rebuild complet (site + API) avec deploy.sh"
  exec "$REPO_DIR/deploy/vps/scripts/deploy.sh"
fi

if [[ $backend_changed -eq 0 ]]; then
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
docker logs repo-backend-1 2>&1 |
  grep -E "Google OAuth|Facebook Login|Email:|Web Search \(Brave|OpenAlex key|Public data only" | tail -6 || true
