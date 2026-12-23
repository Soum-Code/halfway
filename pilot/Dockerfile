FROM node:24-slim AS node
FROM halfway
USER root
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && mkdir /srv/pkgs; chown app /srv
ARG LIST=pilot/install.txt
COPY pilot/install.sh $LIST /opt/
USER app
RUN tr -d '\r' </opt/install.txt | xargs -P 8 -n 1 sh /opt/install.sh; rm -rf ~/.npm
