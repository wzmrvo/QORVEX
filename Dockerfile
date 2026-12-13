FROM python:3.13-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY qorvex_core ./qorvex_core
COPY ["00 - Core", "./00 - Core"]
COPY ["01 - Memory", "./01 - Memory"]
COPY ["06 - Integrations", "./06 - Integrations"]

EXPOSE 8000

CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
