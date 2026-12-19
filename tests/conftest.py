import os

# Switch off the simulated failures and delays before the app is imported,
# so that the tests are fast and deterministic.
os.environ["FAILURE_RATE"] = "0"
os.environ["SLOW_MIN_SECONDS"] = "0"
os.environ["SLOW_MAX_SECONDS"] = "0"
