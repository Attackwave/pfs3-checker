# pfs3-checker in a container: the emulator, amitools and a browser for the
# PDF. The Kickstart ROM, the Workbench disk and the package under test are
# not part of the image; they are mounted (see README.md).
#
#   docker build -t pfs3-checker .
#   docker run --rm -v "$PWD/roms:/app/roms:ro" -v "$PWD/workbench:/app/workbench:ro" \
#       -v "$PWD/packages:/app/packages:ro" -v "$PWD/output:/app/output" \
#       -v "$PWD/images:/app/images" \
#       pfs3-checker --check-all
FROM debian:trixie-slim

ARG AMIBERRY_VERSION=8.5.0
# "latest", or a tag such as v2.11.0 for an image that builds the same twice
ARG M68K_VERSION=latest
ARG TARGETARCH
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-pip ca-certificates curl unzip lhasa chromium fonts-dejavu-core \
    && curl -fsSL -o /tmp/amiberry.zip \
        "https://github.com/BlitterStudio/amiberry/releases/download/v${AMIBERRY_VERSION}/amiberry-v${AMIBERRY_VERSION}-debian-trixie-${TARGETARCH}.zip" \
    && unzip -q /tmp/amiberry.zip -d /tmp/amiberry \
    && apt-get install -y --no-install-recommends /tmp/amiberry/*.deb \
    && pip3 install --no-cache-dir --break-system-packages amitools \
    && rm -rf /tmp/amiberry /tmp/amiberry.zip /var/lib/apt/lists/*

# the emulator and the browser refuse to run as root
RUN useradd --create-home checker
WORKDIR /app
COPY --chown=checker . /app
RUN ./pfs3-checker.py --install-tools "${M68K_VERSION}" \
    && mkdir -p work output images && chown -R checker work output images tools
USER checker
ENTRYPOINT ["./pfs3-checker.py"]
CMD ["--check-requirements"]
