FROM python:3.11-slim

WORKDIR /app

# Переменные окружения для Python
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV PIP_NO_CACHE_DIR=1
ENV PIP_DISABLE_PIP_VERSION_CHECK=1

# Устанавливаем системные зависимости для PostgreSQL и компиляции
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    make \
    postgresql-client \
    libpq-dev \
    python3-dev && \
    rm -rf /var/lib/apt/lists/*

# Копируем requirements.txt
COPY requirements.txt .

# Обновляем pip и устанавливаем wheel для компиляции
RUN pip install --upgrade pip setuptools wheel

# Устанавливаем Python зависимости
RUN pip install --no-cache-dir -r requirements.txt

# Копируем весь проект
COPY . .

# Проверяем что psycopg2 установлен
RUN python -c "import psycopg2; print('✅ psycopg2 установлен:', psycopg2.__version__)"

# Запускаем бота
CMD ["python", "bot.py"]
