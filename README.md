# 🛡️ SafeGuard — Women Safety Smart Alert System

Real-time SOS alert system with AI-powered risk scoring, designed to protect women in critical moments.

![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![Flask](https://img.shields.io/badge/Flask-3.1-green)
![License](https://img.shields.io/badge/License-MIT-yellow)

---

## 🚀 Features

| Feature | Description |
|---|---|
| **One-Tap SOS** | Large, animated SOS button with GPS geolocation |
| **AI Risk Scoring** | 5-factor engine: time-of-day, frequency, location history, recency, speed anomaly |
| **Real-Time Dashboard** | Admin view with OpenStreetMap, filters, 30s auto-refresh |
| **Auto-Escalation** | Unacknowledged alerts escalate through 3 levels automatically |
| **Emergency Notifications** | Celery tasks fan-out SMS/email to emergency contacts |
| **Audit Trail** | Every state transition logged immutably |
| **Production Security** | CSP, HSTS, XSS protection, rate limiting, JWT auth |

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────┐
│                    Client Layer                          │
│   Jinja2 + Bootstrap 5.3 (dark theme) + Leaflet.js      │
└──────────────────────┬──────────────────────────────────┘
                       │ HTTP/REST
┌──────────────────────▼──────────────────────────────────┐
│                   Flask Application                      │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌───────────┐  │
│  │ Auth BP  │ │ Alert BP │ │ Views BP │ │Session BP │  │
│  └────┬─────┘ └────┬─────┘ └──────────┘ └───────────┘  │
│       │             │                                    │
│  ┌────▼─────┐ ┌─────▼──────┐ ┌──────────────────────┐  │
│  │Auth Svc  │ │Alert Svc   │ │  Risk Scoring Engine │  │
│  └────┬─────┘ └─────┬──────┘ └──────────┬───────────┘  │
│       │             │                    │               │
│  ┌────▼─────────────▼────────────────────▼───────────┐  │
│  │              SQLAlchemy ORM                        │  │
│  │   User │ Alert │ AlertLog │ RiskScore │ Location   │  │
│  └───────────────────────────────────────────────────┘  │
└──────────────────────┬──────────────────────────────────┘
                       │
        ┌──────────────┼──────────────┐
        ▼              ▼              ▼
   ┌─────────┐   ┌─────────┐   ┌──────────┐
   │ SQLite/ │   │  Redis  │   │  Celery  │
   │ Postgres│   │  Cache  │   │  Workers │
   └─────────┘   └─────────┘   └──────────┘
```

---

## 📂 Project Structure

```
women-safety-alert/
├── app/
│   ├── __init__.py           # Flask app factory
│   ├── celery_app.py         # Celery factory
│   ├── extensions.py         # DB, JWT, bcrypt, Redis, etc.
│   ├── blueprints/
│   │   ├── auth.py           # /api/auth/* (register, login, refresh, me)
│   │   ├── alert.py          # /api/alert/* (trigger, active, history, ack, resolve)
│   │   ├── views.py          # HTML pages (/, /login, /dashboard, /admin)
│   │   └── session.py        # JWT-to-session bridge
│   ├── models/
│   │   ├── user.py           # User model
│   │   ├── alert.py          # Alert, AlertLog, AlertEscalation
│   │   ├── location.py       # LocationPing (GPS tracking)
│   │   └── risk.py           # RiskScore
│   ├── services/
│   │   ├── __init__.py       # Auth services
│   │   ├── alert_service.py  # Alert lifecycle + Redis cache
│   │   └── risk_engine.py    # 5-factor risk scoring engine
│   ├── tasks/
│   │   ├── alert_tasks.py    # Async processing, notifications, escalation
│   │   ├── risk_tasks.py     # Periodic risk recalculation
│   │   └── cleanup_tasks.py  # Data retention + cache cleanup
│   ├── middleware/
│   │   └── security.py       # CSP, HSTS, XSS headers, request logging
│   ├── templates/            # Jinja2 templates
│   │   ├── base.html
│   │   ├── index.html
│   │   ├── auth/login.html
│   │   ├── auth/register.html
│   │   ├── user/dashboard.html
│   │   └── admin/dashboard.html
│   ├── static/
│   │   ├── css/app.css       # Custom dark theme CSS
│   │   └── js/               # auth.js, sos.js, admin.js
│   └── utils/                # Validation helpers
├── config/
│   ├── settings.py           # Dev/Test/Prod config classes
│   ├── logging_config.py     # Structured logging with rotation
│   └── celery_config.py      # Broker, queues, Beat schedule
├── tests/
│   ├── conftest.py           # Pytest fixtures
│   └── integration/
│       ├── test_auth_flow.py
│       ├── test_alert_flow.py
│       └── test_edge_cases.py
├── run.py                    # App entry point
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

---

## 🛠️ Local Setup

### Prerequisites

- Python 3.10+
- Redis Server (optional — app works without it)

### 1. Clone & Install

```bash
git clone <repository-url>
cd women-safety-alert

# Create virtual environment
python -m venv venv

# Activate
# Windows:
venv\Scripts\activate
# Linux/Mac:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Configure Environment

```bash
cp .env.example .env
# Edit .env with your settings (SECRET_KEY, JWT_SECRET_KEY)
```

### 3. Initialize Database

```bash
flask --app run init-db
```

### 4. Run Development Server

```bash
flask --app run run --port 5000
# Visit http://localhost:5000
```

### 5. Run Celery (optional — requires Redis)

```bash
# Start Redis (Docker)
docker run -d --name redis -p 6379:6379 redis:7-alpine

# Start Celery worker + beat
celery -A app.celery_app:celery_app worker --beat --loglevel=info -Q critical,default,low
```

### 6. Run Tests

```bash
pytest tests/ -v --tb=short

# With coverage
pytest tests/ --cov=app --cov-report=term-missing
```

---

## 🔌 API Documentation

### Authentication

| Method | Endpoint | Description | Auth |
|---|---|---|---|
| `POST` | `/api/auth/register` | Create account | ❌ |
| `POST` | `/api/auth/login` | Get JWT tokens | ❌ |
| `POST` | `/api/auth/refresh` | Refresh access token | 🔑 Refresh |
| `GET` | `/api/auth/me` | Get profile | 🔑 Access |

### Alerts

| Method | Endpoint | Description | Auth |
|---|---|---|---|
| `POST` | `/api/alert` | Trigger SOS alert | 🔑 Access |
| `GET` | `/api/alert/active` | List active alerts | 🔑 Access |
| `GET` | `/api/alert/history` | User's alert history | 🔑 Access |
| `GET` | `/api/alert/<alert_id>` | Alert details | 🔑 Access |
| `PATCH` | `/api/alert/<alert_id>/acknowledge` | Acknowledge | 🔑 Access |
| `PATCH` | `/api/alert/<alert_id>/resolve` | Resolve/dismiss | 🔑 Access |

### Example: Trigger SOS

**Request:**
```bash
curl -X POST http://localhost:5000/api/alert \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "latitude": 28.6139,
    "longitude": 77.2090,
    "description": "Emergency near metro station",
    "alert_type": "sos"
  }'
```

**Response (201):**
```json
{
  "success": true,
  "message": "Alert triggered. Help is on the way.",
  "data": {
    "alert": {
      "alert_id": "ALT-3F8A9B2C1D0E",
      "status": "triggered",
      "severity": "medium",
      "latitude": 28.6139,
      "longitude": 77.209,
      "risk_score": {
        "score": 32,
        "severity": "medium",
        "factors": { "...": "..." }
      }
    }
  }
}
```

### Example: Register

```bash
curl -X POST http://localhost:5000/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Priya Sharma",
    "email": "priya@example.com",
    "password": "SecureP@ss1"
  }'
```

---

## 🧮 Risk Scoring Engine

| Factor | Weight | Description |
|---|---|---|
| Time of Day | 0.25 | 1-2 AM = 100, 10 AM = 10 |
| Alert Frequency | 0.25 | Alerts in past 24h |
| Location History | 0.25 | Haversine distance from usual area |
| Alert Age | 0.15 | Time since last alert |
| Speed Anomaly | 0.10 | Movement speed from GPS pings |

**Severity mapping:** 0-29 = Low, 30-54 = Medium, 55-79 = High, 80-100 = Critical

---

## 🚀 Production Deployment (Linux VPS)

### 1. Server Setup

```bash
# Ubuntu/Debian
sudo apt update && sudo apt install -y python3.10 python3.10-venv python3-pip \
    redis-server nginx postgresql

# Enable Redis
sudo systemctl enable redis-server
sudo systemctl start redis-server
```

### 2. Database (PostgreSQL)

```bash
sudo -u postgres createuser wsafety_user -P
sudo -u postgres createdb women_safety -O wsafety_user
```

### 3. Application Setup

```bash
cd /opt
sudo mkdir women-safety && sudo chown $USER:$USER women-safety
cd women-safety

git clone <repository-url> .
python3.10 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 4. Production .env

```bash
cp .env.example .env
# Edit with production values:
```

```ini
FLASK_ENV=production
FLASK_DEBUG=0
SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_hex(32))")
JWT_SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_hex(32))")
DATABASE_URL=postgresql://wsafety_user:PASSWORD@localhost:5432/women_safety
REDIS_URL=redis://localhost:6379/0
CELERY_BROKER_URL=redis://localhost:6379/0
CELERY_RESULT_BACKEND=redis://localhost:6379/1
RATELIMIT_STORAGE_URI=redis://localhost:6379/3
LOG_LEVEL=INFO
```

### 5. Initialize Database

```bash
flask --app run init-db
```

### 6. Gunicorn (WSGI Server)

Create `/etc/systemd/system/women-safety.service`:

```ini
[Unit]
Description=Women Safety Alert System
After=network.target redis.service postgresql.service

[Service]
User=www-data
Group=www-data
WorkingDirectory=/opt/women-safety
Environment="PATH=/opt/women-safety/venv/bin"
EnvironmentFile=/opt/women-safety/.env
ExecStart=/opt/women-safety/venv/bin/gunicorn \
    --bind 127.0.0.1:8000 \
    --workers 4 \
    --timeout 120 \
    --access-logfile logs/access.log \
    --error-logfile logs/error.log \
    "run:app"
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable women-safety
sudo systemctl start women-safety
```

### 7. Celery Worker Service

Create `/etc/systemd/system/women-safety-celery.service`:

```ini
[Unit]
Description=Women Safety Celery Worker
After=network.target redis.service

[Service]
User=www-data
Group=www-data
WorkingDirectory=/opt/women-safety
Environment="PATH=/opt/women-safety/venv/bin"
EnvironmentFile=/opt/women-safety/.env
ExecStart=/opt/women-safety/venv/bin/celery \
    -A app.celery_app:celery_app worker \
    --beat \
    --loglevel=info \
    -Q critical,default,low \
    --logfile=logs/celery.log
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable women-safety-celery
sudo systemctl start women-safety-celery
```

### 8. Nginx Reverse Proxy

Create `/etc/nginx/sites-available/women-safety`:

```nginx
server {
    listen 80;
    server_name your-domain.com;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Request-ID $request_id;
    }

    location /static/ {
        alias /opt/women-safety/app/static/;
        expires 30d;
        add_header Cache-Control "public, immutable";
    }
}
```

```bash
sudo ln -s /etc/nginx/sites-available/women-safety /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

### 9. SSL (Let's Encrypt)

```bash
sudo apt install certbot python3-certbot-nginx
sudo certbot --nginx -d your-domain.com
```

---

## 🧪 Testing

```bash
# Run all tests
pytest tests/ -v

# With coverage report
pytest tests/ --cov=app --cov-report=html
open htmlcov/index.html

# Run specific test file
pytest tests/integration/test_alert_flow.py -v

# Run edge-case tests
pytest tests/integration/test_edge_cases.py -v
```

---

## 📜 License

MIT License — see [LICENSE](LICENSE) for details.
