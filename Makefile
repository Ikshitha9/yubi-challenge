IMAGE = yubi-market-maker

# One command: build the container (runs all tests) and run the benchmark.
run:
	docker build -t $(IMAGE) .
	docker run --rm $(IMAGE)

# Run the test suite with verbose output.
test:
	docker build -t $(IMAGE) .
	docker run --rm $(IMAGE) python -m unittest discover -s tests -v

.PHONY: run test
