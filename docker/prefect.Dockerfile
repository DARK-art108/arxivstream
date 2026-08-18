FROM prefecthq/prefect:3-python3.12
USER root
WORKDIR /opt/arxivstream
COPY pyproject.toml README.md ./
COPY src ./src
COPY prefect ./prefect
RUN pip install --no-cache-dir ".[models,orchestration]"
USER prefect
