# syntax=docker/dockerfile:1
# Sao lưu + khôi phục DB (DB-04). Dùng ĐÚNG image của DB để pg_dump / pg_restore và extension
# timescaledb cùng phiên bản với server.
# Nguồn: gold_trading@72b7dd2 ops/backup/Dockerfile (bỏ DB Keycloak).
FROM timescale/timescaledb:2.17.2-pg16
COPY --chmod=0755 backup.sh restore.sh common.sh /usr/local/bin/ct/
ENTRYPOINT ["/usr/local/bin/ct/backup.sh"]
CMD ["loop"]
