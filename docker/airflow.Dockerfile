FROM apache/airflow:2.10.5-python3.12
USER root
WORKDIR /opt/arxivstream
COPY src ./src
COPY airflow/dags /opt/airflow/dags
COPY airflow/requirements.txt ./airflow/requirements.txt
COPY docker/airflow-entrypoint.sh ./docker/airflow-entrypoint.sh
RUN chmod 0555 ./docker/airflow-entrypoint.sh
USER airflow
RUN pip install --no-cache-dir \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-2.10.5/constraints-3.12.txt" \
    -r airflow/requirements.txt

ENV PYTHONPATH=/opt/arxivstream/src
