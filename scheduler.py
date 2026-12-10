from apscheduler.schedulers.background import BackgroundScheduler

from models import db
from services.booking import expire_holds


def start_scheduler(app):
    def job():
        with app.app_context():
            try:
                count = expire_holds()
                if count:
                    app.logger.info("Expired %s held booking(s)", count)
            except Exception:
                db.session.rollback()
                app.logger.exception("Expiry job failed")
            finally:
                db.session.remove()

    scheduler = BackgroundScheduler(daemon=True)
    scheduler.add_job(job, "interval", seconds=30, id="expire_holds",
                      max_instances=1, coalesce=True)
    scheduler.start()
    return scheduler