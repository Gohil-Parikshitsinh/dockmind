FROM python:3.11-slim

WORKDIR /app

# Install dependencies first so this layer is cached across code-only changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Non-root user for running the app.
RUN useradd --create-home --shell /usr/sbin/nologin appuser

COPY . .

RUN chown -R appuser:appuser /app
USER appuser

ENV PORT=8000
EXPOSE 8000

# Shell form so ${PORT:-8000} is expanded by the shell at container start
# (exec-form CMD does not perform environment variable substitution).
CMD uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8000}
