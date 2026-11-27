FROM python:3.12-slim AS build
WORKDIR /opt/app
RUN python -m pip install --no-cache-dir uv==0.13.10
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-editable --python /usr/local/bin/python

FROM python:3.12-slim AS runtime
WORKDIR /opt/app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=build /opt/app/.venv /opt/app/.venv
COPY examples/weekly.json /opt/app/examples/weekly.json
USER 10001:10001
ENTRYPOINT ["/opt/app/.venv/bin/multi-agent"]
CMD ["demo"]
