# Base image pinned by version AND digest, so every build uses exactly the same Python.
# The code uses only the Python standard library: there are no other dependencies to pin.
FROM python:3.12.7-slim@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY src/ src/
COPY tests/ tests/
COPY data/ data/

# The build fails if any unit, edge-case or invariant test fails.
RUN python -m unittest discover -s tests

# Run the benchmark: all scenarios, the tournament and the sample CSV replay.
CMD ["python", "src/main.py"]
