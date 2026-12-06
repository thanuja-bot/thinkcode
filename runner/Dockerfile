FROM python:3.12-slim

WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir \
    "fastapi>=0.115.0,<1.0.0" \
    "uvicorn[standard]>=0.32.0,<1.0.0" \
    "pydantic>=2.10.0,<3.0.0" \
    "docker>=7.1.0,<8.0.0"

COPY runner /srv/runner

EXPOSE 8001
CMD ["uvicorn", "runner.main:app", "--host", "0.0.0.0", "--port", "8001"]
