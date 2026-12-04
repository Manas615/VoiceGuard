# Make is optional on Windows. The equivalent commands are `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`, `python -m pytest`, and `python -m ruff check .`.
.PHONY: run test lint security benchmark clean
run:
	python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

test:
	python -m pytest -q

lint:
	python -m ruff check app src tests scripts benchmarks

security:
	python -m bandit -q -r app src scripts

benchmark:
	python benchmarks/benchmark.py

clean:
	python -c "import pathlib,shutil; [shutil.rmtree(p,ignore_errors=True) for p in pathlib.Path('.').glob('__pycache__')]; [p.unlink(missing_ok=True) for p in pathlib.Path('.').glob('*.db')]"
