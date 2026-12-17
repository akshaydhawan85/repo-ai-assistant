FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/* \
 && useradd -m app
WORKDIR /app
COPY assistant ./assistant
COPY web ./web
USER app
ENV HOST=0.0.0.0 PORT=8000 ASSISTANT_ALLOWED_ROOTS=/repos
EXPOSE 8000
# Non-loopback bind requires ASSISTANT_TOKEN; pass it at run time.
CMD ["python", "-m", "assistant"]
