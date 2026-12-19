# Postgres for hosted deploys (Railway): the same image and role script Docker Compose uses.
# PGDATA sits in a subfolder because a mounted volume's root holds lost+found.
FROM postgres:16
ENV PGDATA=/var/lib/postgresql/data/pgdata
COPY init-roles.sh /docker-entrypoint-initdb.d/01-init-roles.sh
