"""
Celery application factory.

Creates a Celery instance that shares Flask's application context,
allowing tasks to access the database, config, and extensions.

Usage:
    # Import in tasks:
    from app.celery_app import celery_app

    # Start worker:
    celery -A app.celery_app:celery_app worker --loglevel=info

    # Start beat:
    celery -A app.celery_app:celery_app beat --loglevel=info
"""

import logging

from celery import Celery, Task

logger = logging.getLogger("women_safety.celery")

celery_app = Celery("women_safety")


def init_celery(app=None):
    """
    Configure Celery with the Flask app context.

    This must be called after create_app() so that tasks
    execute inside the Flask application context and can
    access db, config, etc.

    Args:
        app: Flask application instance. If None, creates one.

    Returns:
        Configured Celery instance.
    """
    if app is None:
        from app import create_app
        app = create_app()

    # Load Celery-specific config
    celery_app.config_from_object("config.celery_config")

    # Auto-discover tasks in app/tasks/
    celery_app.autodiscover_tasks(["app.tasks"])

    # Make every task run inside the Flask app context
    class FlaskTask(Task):
        """Base task that pushes the Flask app context."""

        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)

    celery_app.Task = FlaskTask

    # Store reference for later use
    app.extensions["celery"] = celery_app

    logger.info(
        "Celery initialized: broker=%s, backend=%s",
        celery_app.conf.broker_url,
        celery_app.conf.result_backend,
    )

    return celery_app
