FROM docker.io/searxng/searxng:2026.12.20-7338ddb46
COPY --chown=977:977 settings.yml /etc/searxng/settings.yml
COPY gateway.py /opt/repertorio/gateway.py
ENV GRANIAN_HOST=127.0.0.1 GRANIAN_PORT=8080 SEARXNG_PORT=8080 GRANIAN_WORKERS=1 GRANIAN_BLOCKING_THREADS=2
EXPOSE 10000
ENTRYPOINT ["/usr/local/searxng/.venv/bin/python", "/opt/repertorio/gateway.py"]
