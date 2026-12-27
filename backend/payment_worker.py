"""Reconcile Razorpay orders independently of email and push delivery."""
import time

from . import main as api
from .payments import reconcile


def main():
    # The API initializes the database before Compose starts this worker.
    while True:
        reconcile(api)
        time.sleep(30)


if __name__ == "__main__":
    main()
