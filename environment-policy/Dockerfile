FROM node:24-alpine@sha256:d8d97e479cdc64f052f81f129362168717c59783ade8dcc1abd22e1cca8dbd7c
WORKDIR /app
RUN npm install --no-save --ignore-scripts --omit=dev js-yaml@5.4.2
COPY cli.mjs routing.js whitelist.txt ./
COPY stock.mjs prepare-stock.mjs render-stock.mjs chrome-bridge.py chrome-policy.py host-setup.py global_whitelist.py desktop_backend.py desktop_models.py browser_probe.py hud.py hud_environment.py hud_style.py hud_overview.py orbit.png core_http.py install-desktop.py na-hud.pyw na-monitor.pyw verge-hud.bat startup_recovery.py README.md ./
COPY monitor ./monitor
USER 1000:1000
ENTRYPOINT ["node", "/app/cli.mjs"]
CMD []
