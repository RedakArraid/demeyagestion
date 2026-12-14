FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN addgroup --system app && adduser --system --ingroup app app && mkdir -p media staticfiles && chown -R app:app /app
USER app
RUN DJANGO_DEBUG=1 python manage.py collectstatic --noinput
EXPOSE 8000
CMD ["gunicorn","demeyagestion.wsgi:application","--bind","0.0.0.0:8000","--workers","2","--timeout","60","--access-logfile","-","--error-logfile","-"]
