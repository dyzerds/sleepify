# Upstream image only ships linux/amd64 and linux/arm64, hence the arch list in config.yaml.
FROM ghcr.io/devgianlu/go-librespot:v0.10.7
RUN apk add --no-cache pulseaudio-utils
COPY run.sh /run.sh
CMD ["/bin/sh", "/run.sh"]
