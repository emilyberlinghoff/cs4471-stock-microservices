FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 BIND_HOST=0.0.0.0
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY common/ common/
USER 10001:10001

FROM base AS registry
COPY registry/ registry/
CMD ["python", "-m", "registry.app"]

FROM base AS consumer
COPY consumer/ consumer/
EXPOSE 8080
CMD ["python", "-m", "consumer.app"]

FROM base AS stock
USER root
ARG SERVICE
ARG PORT
COPY services/${SERVICE}/requirements.txt /tmp/service-requirements.txt
RUN pip install --no-cache-dir -r /tmp/service-requirements.txt
COPY services/__init__.py services/
COPY services/${SERVICE}/ services/${SERVICE}/
ENV SERVICE_MODULE=services.${SERVICE}.app PORT=${PORT}
EXPOSE ${PORT}
USER 10001:10001
CMD ["sh", "-c", "exec python -m \"$SERVICE_MODULE\""]
