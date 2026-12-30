# The browser every opsbox tool opens a page in (install/pins.sh, browser_image; docs/ADR/K010):
# Microsoft's Playwright image by the digest pinned in install/pins.lock (image-browser), and its Python
# package by the sha256 of each wheel (browser-requirements.lock). Nothing else is downloaded.
FROM mcr.microsoft.com/playwright/python:v1.66.1-noble@sha256:1d5f6a9023d01cfbde83df74ac04bd7993bdde2ca3533ae78d1d06db8a2bc9f2
COPY browser-requirements.lock /tmp/browser-requirements.lock
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r /tmp/browser-requirements.lock
