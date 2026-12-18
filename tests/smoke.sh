#!/bin/sh
set -eu
cd "$(dirname "$0")"
cid=$(docker run -d --rm --network none -e SYMFONY__ENV__DOMAIN_NAME=http://localhost "${1:?specify the built Docker image}")
trap 'docker stop "$cid" >/dev/null' EXIT
docker exec "$cid" sh -c 'for i in $(seq 1 90); do
    curl -fs http://localhost/api/info >/dev/null && exit 0
    sleep 1
done
exit 1' || { docker logs --tail 30 "$cid"; exit 1; }
docker exec -i -u nobody "$cid" python3 - < check_image.py
