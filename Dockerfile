FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 3000
CMD ["gunicorn", "--workers", "1", "--threads", "2", "--timeout", "45", "--bind", "0.0.0.0:3000", "app:app"]
