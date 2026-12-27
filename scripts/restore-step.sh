#!/bin/bash
# One step of the restore check (INFRA-DR-005), for common-restore-check and for the local gate.
# It makes the dump and restores it with the commands of README.md, and compares every table.
#   bash scripts/restore-step.sh stores|source|backup|scratch|restore|counts|cleanup
# BACKUP_DIR is the folder of the dump. STACK is source or scratch, each a database of its own.
set -euo pipefail

CURRENT_TREE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export CURRENT_TREE
cd "${CURRENT_TREE}"
SOURCE=moneta_restore_source
SCRATCH=moneta_restore_scratch

# step DATABASE COMMAND: a step of the migration check on a database of this one.
step() {
	DATABASE_URL="postgresql+psycopg://moneta:moneta@127.0.0.1:54329/$1" \
		bash "${CURRENT_TREE}/scripts/migration-step.sh" "$2"
}

server() {
	docker compose -f "${CURRENT_TREE}/docker-compose.test.yml" exec -T postgres "$@"
}

case "${1:-}" in
stores)
	echo database
	;;
source)
	step "${SOURCE}" setup >&2
	step "${SOURCE}" upgrade >&2
	step "${SOURCE}" seed >&2
	;;
backup)
	mkdir -p "${BACKUP_DIR}"
	server pg_dump -Fc --no-owner -U moneta "${SOURCE}" >"${BACKUP_DIR}/database.dump"
	;;
scratch)
	step "${SCRATCH}" reset >&2
	;;
restore)
	server pg_restore --no-owner --clean --if-exists --exit-on-error -U moneta -d "${SCRATCH}" <"${BACKUP_DIR}/database.dump"
	;;
counts)
	[[ "${STACK}" == source ]] && name="${SOURCE}" || name="${SCRATCH}"
	printf '{"database": %s}\n' "$(step "${name}" counts)"
	;;
cleanup)
	server psql -q -U moneta -d postgres -c "DROP DATABASE IF EXISTS ${SOURCE}" -c "DROP DATABASE IF EXISTS ${SCRATCH}"
	;;
*)
	echo "usage: restore-step.sh stores|source|backup|scratch|restore|counts|cleanup" >&2
	exit 2
	;;
esac
