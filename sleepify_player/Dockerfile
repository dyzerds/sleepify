# Debian (glibc) because Soloist is a glibc binary; trixie ships glibc 2.41, the version Spotify names for Raspberry Pi OS.
FROM debian:trixie-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl jq libatomic1 pulseaudio-utils \
 && rm -rf /var/lib/apt/lists/*
COPY run.sh /run.sh
CMD ["/bin/sh", "/run.sh"]
